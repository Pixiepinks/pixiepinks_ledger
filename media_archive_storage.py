"""Private S3 data plane. Never expose object keys or provider URLs to the browser."""
import re
from hashlib import sha256
from urllib.parse import urlsplit

from settings import settings

LIMIT = 16 * 1024 * 1024


class PrivateS3:
    def __init__(self):
        import boto3
        from botocore.config import Config

        endpoint = settings.MEDIA_ARCHIVE_ENDPOINT
        parsed = urlsplit(endpoint)
        if endpoint and (parsed.scheme != "https" or not parsed.hostname or parsed.username
                         or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("Invalid archive endpoint")
        self.bucket = settings.MEDIA_ARCHIVE_BUCKET
        if not all((self.bucket, settings.MEDIA_ARCHIVE_REGION,
                    settings.MEDIA_ARCHIVE_ACCESS_KEY, settings.MEDIA_ARCHIVE_SECRET_KEY)):
            raise ValueError("Archive configuration incomplete")
        self.client = boto3.client(
            "s3", endpoint_url=endpoint or None, region_name=settings.MEDIA_ARCHIVE_REGION,
            aws_access_key_id=settings.MEDIA_ARCHIVE_ACCESS_KEY,
            aws_secret_access_key=settings.MEDIA_ARCHIVE_SECRET_KEY,
            config=Config(signature_version="s3v4", connect_timeout=4, read_timeout=20,
                          retries={"total_max_attempts": 2}, ignore_configured_endpoint_urls=True))
        self.check()

    def check(self):
        flags = self.client.get_public_access_block(Bucket=self.bucket)["PublicAccessBlockConfiguration"]
        if not all(flags.get(k) is True for k in ("BlockPublicAcls", "IgnorePublicAcls",
                                                  "BlockPublicPolicy", "RestrictPublicBuckets")):
            raise ValueError("Bucket privacy controls required")

    def _params(self, key):
        if not re.fullmatch(r"wa/v1/[0-9a-f]{32}", key):
            raise ValueError("Invalid archive key")
        return dict(Bucket=self.bucket, Key=key)

    def put(self, key, data, mime):
        from botocore.exceptions import ClientError
        try:
            self.client.put_object(**self._params(key), Body=data, ContentType=mime,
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
            if response.get("ServerSideEncryption") not in {"AES256", "aws:kms", "aws:kms:dsse"}:
                raise ValueError("Encryption required")
            if not 0 < response["ContentLength"] <= LIMIT:
                raise ValueError("Size rejected")
            return body.read(LIMIT + 1)
        finally:
            body.close()

    def signed_read(self, key):
        # For trusted internal consumers only. CRM playback proxies signed SDK GETs.
        return self.client.generate_presigned_url("get_object", Params=self._params(key),
                                                  ExpiresIn=60, HttpMethod="GET")


def verified(store, key, size, digest):
    data = store.read(key)
    if not 0 < len(data) == size <= LIMIT or sha256(data).hexdigest() != digest:
        raise ValueError("Integrity mismatch")
    return data
