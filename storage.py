"""Neon Object Storage (S3-compatible) helper using boto3 with path-style addressing."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

try:
    import boto3
    from botocore.config import Config
except ImportError:
    boto3 = None
    Config = None

DEFAULT_BUCKET = os.environ.get("NEON_STORAGE_BUCKET", "uploads")


def is_storage_configured() -> bool:
    """Return True when boto3 and all required Neon Object Storage env vars are present."""
    return bool(
        boto3 is not None
        and os.environ.get("AWS_ENDPOINT_URL_S3")
        and os.environ.get("AWS_ACCESS_KEY_ID")
        and os.environ.get("AWS_SECRET_ACCESS_KEY")
        and os.environ.get("AWS_REGION")
    )


def get_s3_client():
    """Build a boto3 S3 client configured for Neon Object Storage (path-style + SigV4)."""
    if not is_storage_configured():
        raise RuntimeError(
            "Neon Object Storage is not configured. Ensure boto3 is installed and "
            "AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, and AWS_REGION are set."
        )
    return boto3.client(
        "s3",
        endpoint_url=os.environ["AWS_ENDPOINT_URL_S3"],
        region_name=os.environ["AWS_REGION"],
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
        ),
    )


def upload_object(
    key: str,
    body: bytes,
    content_type: str = "application/octet-stream",
    bucket: Optional[str] = None,
) -> Dict[str, Any]:
    """Upload bytes to a Neon Object Storage bucket."""
    target_bucket = bucket or DEFAULT_BUCKET
    client = get_s3_client()
    client.put_object(
        Bucket=target_bucket,
        Key=key,
        Body=body,
        ContentType=content_type,
    )
    return {"bucket": target_bucket, "key": key, "size": len(body), "content_type": content_type}


def download_object(key: str, bucket: Optional[str] = None) -> bytes:
    """Download object bytes from a Neon Object Storage bucket."""
    target_bucket = bucket or DEFAULT_BUCKET
    client = get_s3_client()
    resp = client.get_object(Bucket=target_bucket, Key=key)
    return resp["Body"].read()


def delete_object(key: str, bucket: Optional[str] = None) -> None:
    """Delete an object from a Neon Object Storage bucket."""
    target_bucket = bucket or DEFAULT_BUCKET
    client = get_s3_client()
    client.delete_object(Bucket=target_bucket, Key=key)


def get_presigned_url(
    key: str,
    expires_in: int = 3600,
    bucket: Optional[str] = None,
) -> str:
    """Generate a temporary presigned GET URL for a private bucket object."""
    target_bucket = bucket or DEFAULT_BUCKET
    client = get_s3_client()
    return client.generate_presigned_url(
        "get_object",
        Params={"Bucket": target_bucket, "Key": key},
        ExpiresIn=expires_in,
    )


def get_storage_status() -> Dict[str, Any]:
    """Return non-secret configuration status for Neon Object Storage."""
    return {
        "configured": is_storage_configured(),
        "bucket": DEFAULT_BUCKET,
        "region": os.environ.get("AWS_REGION") if is_storage_configured() else None,
    }
