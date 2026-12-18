"""Private archive data plane. No credentials or storage URLs go to the CRM client."""
import re
from hashlib import sha256
from uuid import uuid4

from media_archive_config import resolve
from settings import settings

LIMIT = 16 * 1024 * 1024


class PrivateS3:
    def __init__(self, config=None, *, counter=None):
        import boto3
        from botocore.config import Config

        cfg = config or resolve(vars(settings))
        self.railway = cfg.provider == "railway"
        self.bucket = cfg.bucket
        self.keys = cfg.keys
        if self.railway and not self.keys:
            raise ValueError("Archive encryption required")
        options = {}
        if self.railway:
            options.update(s3={"addressing_style": "virtual"},
                           request_checksum_calculation="when_required",
                           response_checksum_validation="when_required")
        self.client = boto3.client(
            "s3", endpoint_url=cfg.endpoint or None, region_name=cfg.region, verify=True,
            aws_access_key_id=cfg.access, aws_secret_access_key=cfg.secret,
            config=Config(signature_version="s3v4", connect_timeout=4, read_timeout=20,
                          retries={"total_max_attempts": 1 if self.railway else 2},
                          ignore_configured_endpoint_urls=True, **options))
        if counter:
            self.client.meta.events.register("before-send.s3", counter)
        if not self.railway:
            self.check()

    def check(self):
        if self.railway:
            self.client.list_objects_v2(Bucket=self.bucket, MaxKeys=1,
                                        Prefix="wa-diagnostics/" + uuid4().hex + "/")
            return
        flags = self.client.get_public_access_block(Bucket=self.bucket)["PublicAccessBlockConfiguration"]
        if not all(flags.get(k) is True for k in ("BlockPublicAcls", "IgnorePublicAcls",
                                                  "BlockPublicPolicy", "RestrictPublicBuckets")):
            raise ValueError("Bucket privacy controls required")

    def _params(self, key):
        if not re.fullmatch(r"wa/v1/[0-9a-f]{32}", key):
            raise ValueError("Invalid archive key")
        return dict(Bucket=self.bucket, Key=key)

    def candidate(self):
        # One-use capability for a single PUT on stores without conditional writes.
        self._candidate = "wa/v1/" + uuid4().hex
        return self._candidate

    def put(self, key, data, mime):
        from botocore.exceptions import ClientError
        params = self._params(key)
        if not 0 < len(data) <= LIMIT:
            raise ValueError("Size rejected")
        if self.railway:
            if key != getattr(self, "_candidate", None):
                raise ValueError("Fresh upload candidate required")
            self._candidate = None
            self.client.put_object(**params, Body=self.keys.seal(key, data),
                                   ContentType="application/octet-stream")
            return
        try:
            self.client.put_object(**params, Body=data, ContentType=mime,
                                   ServerSideEncryption="AES256", IfNoneMatch="*")
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
            # A previous attempt may have committed before losing its lease.
            # The caller always reads back and verifies the exact bytes.

    def read(self, key):
        response = self.client.get_object(**self._params(key))
        body = response["Body"]
        try:
            if not self.railway and response.get("ServerSideEncryption") not in {"AES256", "aws:kms", "aws:kms:dsse"}:
                raise ValueError("Encryption required")
            maximum = LIMIT + (65 if self.railway else 0)
            if not 0 < response["ContentLength"] <= maximum:
                raise ValueError("Size rejected")
            data = body.read(maximum + 1)
            if len(data) != response["ContentLength"]:
                raise ValueError("Incomplete archive read")
            return self.keys.open(key, data) if self.railway else data
        finally:
            body.close()

    def signed_read(self, key):
        if self.railway:
            raise ValueError("Encrypted objects require CRM playback")
        return self.client.generate_presigned_url("get_object", Params=self._params(key),
                                                  ExpiresIn=60, HttpMethod="GET")


def verified(store, key, size, digest):
    data = store.read(key)
    if not 0 < len(data) == size <= LIMIT or sha256(data).hexdigest() != digest:
        raise ValueError("Integrity mismatch")
    return data
