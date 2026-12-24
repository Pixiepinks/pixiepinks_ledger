"""Production credential configuration and login protection; synthetic data only."""
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import crm_auth_security as security
import main
from models import Base, LoginAttemptWindow, User
from settings import Settings
from utils_auth import hash_password, verify_password

PASSWORD = "Synthetic-Admin-Password-42"


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/auth.db", connect_args={"check_same_thread": False, "timeout": 20})
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine)
    engine.dispose()


def test_local_session_key_random_and_not_in_repr(monkeypatch):
    for name in ("RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_ID", "RAILWAY_ENVIRONMENT", "APP_ENV", "SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    one, two = Settings(), Settings()
    assert len(one.SECRET_KEY) >= 32 and one.SECRET_KEY != two.SECRET_KEY
    assert one.SECRET_KEY not in repr(one)


@pytest.mark.parametrize("marker", ["RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_ID", "RAILWAY_ENVIRONMENT", "APP_ENV"])
def test_production_key_required_and_preserved(monkeypatch, marker):
    monkeypatch.setenv(marker, "production")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        Settings()
    monkeypatch.setenv("SECRET_KEY", "too-short")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        Settings()
    key = "synthetic-secret-key-only-for-testing-123456"
    monkeypatch.setenv("SECRET_KEY", key)
    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)
    configured = Settings()
    assert configured.SECRET_KEY == key
    assert key not in repr(configured) and PASSWORD not in repr(configured)


def test_first_admin_requires_password_and_never_overwrites(sessions):
    with sessions() as db:
        with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
            security.ensure_admin(db, None, production=True)
        with pytest.raises(RuntimeError, match="16 characters"):
            security.ensure_admin(db, "too-short", production=True)
        security.ensure_admin(db, None, production=False)
        assert db.query(User).count() == 0
        security.ensure_admin(db, PASSWORD, production=True)
        user = db.query(User).one()
        assert user.role == "ADMIN" and verify_password(PASSWORD, user.password_hash)
        before = (user.password_hash, user.session_version)
        security.ensure_admin(db, "Another-Synthetic-Password-64", production=True)
        security.ensure_admin(db, None, production=True)
        assert (user.password_hash, user.session_version) == before
        assert db.query(User).count() == 1


def test_existing_admin_with_other_username_preserved(sessions):
    with sessions() as db:
        db.add(User(username="owner", role="ADMIN", password_hash=hash_password(PASSWORD), session_version=8))
        db.commit()
        security.ensure_admin(db, None, production=True)
        assert db.query(User).one().username == "owner"
        assert db.query(User).one().session_version == 8


def test_atomic_account_windows_across_sessions(sessions):
    def reserve(_):
        with sessions() as db:
            return security.reserve_login_attempt(db, 1, now=1000)
    with ThreadPoolExecutor(max_workers=12) as pool:
        attempts = list(pool.map(reserve, range(20)))
    assert attempts.count(0) == security.LOGIN_ATTEMPT_LIMIT
    assert all(a == 300 for a in attempts if a)
    with sessions() as db:
        assert security.reserve_login_attempt(db, 2, now=1000) == 0
        assert security.reserve_login_attempt(db, None, now=1000) == 0
        assert security.reserve_login_attempt(db, 1, now=1299) == 1
        assert security.reserve_login_attempt(db, 1, now=1300) == 0
        assert db.query(LoginAttemptWindow).count() == 3


def test_login_route_throttles_and_recovers(sessions, monkeypatch):
    with sessions() as db:
        db.add(User(username="owner", role="ADMIN", password_hash=hash_password(PASSWORD)))
        db.add(User(username="staff-other", role="STAFF", password_hash=hash_password(PASSWORD)))
        db.commit()

    def get_db():
        with sessions() as db:
            yield db

    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, get_db)
    original = security.reserve_login_attempt
    moment = [1000]
    monkeypatch.setattr(security, "reserve_login_attempt", lambda db, uid: original(db, uid, now=moment[0]))
    client = TestClient(main.app, base_url="https://testserver")
    def login(username, password, index=1):
        return client.post("/login", data={"username": username, "password": password, "next": "/"},
                           headers={"X-Forwarded-For": f"192.0.2.{index}"}, follow_redirects=False)

    for index in range(security.LOGIN_ATTEMPT_LIMIT):
        assert "/login?error=Invalid" in login("owner", "wrong", index).headers["location"]
    blocked = login("owner", PASSWORD, 99)
    assert blocked.status_code == 429 and blocked.headers["retry-after"] == "300"
    assert "Too many sign-in attempts" in blocked.text
    assert "owner" not in blocked.text and PASSWORD not in blocked.text
    assert client.get("/", follow_redirects=False).headers["location"].startswith("/login")
    # A different legitimate user isn't locked out by another account.
    assert login("staff-other", PASSWORD).status_code == 303
    moment[0] += 300
    assert login("owner", PASSWORD).status_code == 303
    assert client.get("/", follow_redirects=False).headers["location"] == "/dashboard"
    with sessions() as db:
        assert db.query(LoginAttemptWindow).count() == 0


def test_unknown_names_share_one_bounded_bucket(sessions):
    with sessions() as db:
        for _ in range(security.LOGIN_ATTEMPT_LIMIT):
            assert security.reserve_login_attempt(db, None, now=1000) == 0
        assert security.reserve_login_attempt(db, None, now=1000) == 300
        assert db.query(LoginAttemptWindow).count() == 1
        assert not security.verify_login_password(None, PASSWORD)


def test_production_docs_not_registered():
    env = dict(os.environ, APP_ENV="production", SECRET_KEY="synthetic-session-key-for-test-only-12345")
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-c",
        "import main; paths={r.path for r in main.app.routes}; "
        "assert not paths.intersection({'/docs','/redoc','/openapi.json','/docs/oauth2-redirect'}); "
        "assert '/login' in paths"], cwd=root, env=env, check=True)


def test_postgres_login_window_migration_and_concurrency(monkeypatch):
    """Opt-in disposable PostgreSQL check of the real migration and atomic UPSERT."""
    from uuid import uuid4
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    from sqlalchemy.engine import make_url
    import database

    url = os.getenv("CRM_AUTH_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Disposable PostgreSQL CRM_AUTH_TEST_DATABASE_URL not configured")
    parsed = make_url(url)
    assert parsed.database == "crm_auth_test"
    assert parsed.host in {"localhost", "127.0.0.1"} or (
        parsed.host is None and str(parsed.query.get("host", "")).startswith("/tmp/")
    )
    root = create_engine(url)
    schema = "crm_auth_" + uuid4().hex
    with root.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        User.__table__.create(engine)
        before = hash_password(PASSWORD)
        with engine.begin() as conn:
            conn.execute(User.__table__.insert().values(
                username="existing-owner", role="ADMIN", password_hash=before, session_version=9,
            ))
        monkeypatch.setattr(database, "engine", engine)
        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        command.stamp(cfg, "20261222_75")
        command.upgrade(cfg, "head")
        command.upgrade(cfg, "head")
        sessions = sessionmaker(bind=engine)
        with sessions() as db:
            user = db.query(User).one()
            assert (user.password_hash, user.session_version) == (before, 9)
            uid = user.id
        def reserve(_):
            with sessions() as db:
                return security.reserve_login_attempt(db, uid, now=1000)
        with ThreadPoolExecutor(max_workers=12) as pool:
            result = list(pool.map(reserve, range(20)))
        assert result.count(0) == security.LOGIN_ATTEMPT_LIMIT
        assert all(x == 300 for x in result if x)
        with sessions() as db:
            assert security.reserve_login_attempt(db, uid, now=1300) == 0
            assert db.query(LoginAttemptWindow).one().attempts == 1
    finally:
        engine.dispose()
        with root.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        root.dispose()


def test_additive_migration_preserves_existing_credentials(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect
    import database

    engine = create_engine(f"sqlite:///{tmp_path}/legacy.db")
    try:
        User.__table__.create(engine)
        before = hash_password(PASSWORD)
        with engine.begin() as conn:
            conn.execute(User.__table__.insert().values(
                username="existing-admin", role="ADMIN", password_hash=before, session_version=7,
            ))
        monkeypatch.setattr(database, "engine", engine)
        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        command.stamp(cfg, "20261222_75")
        command.upgrade(cfg, "head")
        command.upgrade(cfg, "head")
        assert inspect(engine).has_table("login_attempt_windows")
        with sessionmaker(bind=engine)() as db:
            user = db.query(User).one()
            assert (user.password_hash, user.session_version) == (before, 7)
            assert security.reserve_login_attempt(db, user.id, now=1000) == 0
    finally:
        engine.dispose()
