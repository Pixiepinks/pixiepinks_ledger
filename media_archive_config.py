"""Offline storage configuration and authenticated object envelopes."""
import base64
import json
import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

PREFIX = "WHATSAPP_MEDIA_S3_"
CURRENT = tuple(PREFIX + k for k in ("ENDPOINT_URL", "BUCKET_NAME", "REGION",
                                     "ACCESS_KEY_ID", "SECRET_ACCESS_KEY"))
LEGACY = tuple("MEDIA_ARCHIVE_" + k for k in ("ENDPOINT", "BUCKET", "REGION",
                                               "ACCESS_KEY", "SECRET_KEY"))
RAILWAY = "https://t3.storageapi.dev"
MAGIC = b"WAM1"


def _pairs(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Duplicate key ID")
    return result


class Keyring:
    def __init__(self, active, encoded):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        try:
            values = json.loads(encoded, object_pairs_hook=_pairs)
            if not isinstance(values, dict) or active not in values:
                raise ValueError
            self.keys = {}
            for kid, value in values.items():
                key = base64.b64decode(value, validate=True)
                if len(key) != 32 or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", kid):
                    raise ValueError
                self.keys[kid] = AESGCM(key)
            self.active = active
        except Exception:
            raise ValueError("Invalid archive keyring") from None

    def seal(self, name, data):
        kid = self.active.encode("ascii")
        nonce = os.urandom(12)
        header = MAGIC + bytes([len(kid)]) + kid + nonce
        return header + self.keys[self.active].encrypt(nonce, data, header + name.encode("ascii"))

    def open(self, name, blob):
        if not blob.startswith(MAGIC) or len(blob) < 34 or not 1 <= blob[4] <= 32:
            raise ValueError("Invalid archive envelope")
        end = 5 + blob[4]
        cipher = self.keys.get(blob[5:end].decode("ascii"))
        if cipher is None:
            raise ValueError("Archive key unavailable")
        header = blob[:end + 12]
        return cipher.decrypt(blob[end:end + 12], blob[end + 12:], header + name.encode("ascii"))


@dataclass(repr=False)
class Config:
    provider: str
    endpoint: str
    bucket: str
    region: str
    access: str
    secret: str
    keys: Keyring | None


def resolve(env, report=None):
    info = {} if report is None else report
    try:
        return _resolve(env, info)
    except ValueError as exc:
        # Never copy SDK, parser or environment values to the report.
        codes = {"UNKNOWN_PROVIDER", "CONFLICTING_CONFIGURATION", "INCOMPLETE_CONFIGURATION",
                 "ENDPOINT_OR_REGION", "INVALID_BUCKET", "UNEXPECTED_KEYRING"}
        info["configuration_error"] = str(exc) if str(exc) in codes else "INVALID_KEYRING"
        raise


def _resolve(env, info):
    current, legacy = ([env.get(k, "") for k in fields] for fields in (CURRENT, LEGACY))
    provider = env.get(PREFIX + "PROVIDER", "").strip().lower() or "aws"
    endpoint, bucket, region, access, secret = current if any(current) else legacy
    railway = provider == "railway"
    info.update(provider=provider if provider in ("railway", "aws") else "unknown",
                variable_presence={k: bool(env.get(k)) for k in CURRENT + LEGACY},
                configuration_valid=False, encryption_ready=False,
                endpoint_valid=False, region_compatible=False)
    if provider not in ("railway", "aws"):
        raise ValueError("UNKNOWN_PROVIDER")
    if any(current) and any(legacy) and current != legacy:
        raise ValueError("CONFLICTING_CONFIGURATION")
    try:
        parsed = urlsplit(endpoint)
        valid = (not endpoint or (parsed.scheme == "https" and parsed.hostname
                 and parsed.username is None and parsed.password is None
                 and not parsed.query and not parsed.fragment and parsed.port != 0))
    except ValueError:
        valid = False
    info["endpoint_valid"] = endpoint == RAILWAY if railway else bool(valid and endpoint != RAILWAY)
    info["region_compatible"] = region == "auto" if railway else bool(region and region != "auto")
    if not all(v.strip() and v == v.strip() for v in (bucket, region, access, secret)) or (any(current) and not endpoint):
        raise ValueError("INCOMPLETE_CONFIGURATION")
    if not info["endpoint_valid"] or not info["region_compatible"]:
        raise ValueError("ENDPOINT_OR_REGION")
    if railway and not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise ValueError("INVALID_BUCKET")
    keys = None
    if railway:
        keys = Keyring(env.get("WHATSAPP_MEDIA_S3_KEY_ID"), env.get("WHATSAPP_MEDIA_S3_KEYS"))
    elif env.get("WHATSAPP_MEDIA_S3_KEY_ID") or env.get("WHATSAPP_MEDIA_S3_KEYS"):
        raise ValueError("UNEXPECTED_KEYRING")
    info.update(configuration_valid=True, encryption_ready=True)
    return Config(provider, endpoint, bucket, region, access, secret, keys)
