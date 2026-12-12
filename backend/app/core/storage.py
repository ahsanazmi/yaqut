"""S3-compatible object storage with upload validation.

Public bucket: product images, CMS banners, review images (served via public URL/CDN).
Private bucket: internal documents such as supplier invoices (served only through short-lived
presigned URLs to staff).
"""

import hashlib
import io
import uuid
from dataclasses import dataclass
from functools import lru_cache

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError
from PIL import Image, UnidentifiedImageError

from app.core.config import settings
from app.core.errors import ValidationFailed

Image.MAX_IMAGE_PIXELS = 40_000_000  # decompression-bomb guard

ALLOWED_IMAGE_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
PDF_MAGIC = b"%PDF-"


@dataclass
class StoredObject:
    key: str
    content_type: str
    size: int
    sha256: str
    width: int | None = None
    height: int | None = None


@lru_cache
def _client():
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key.get_secret_value(),
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def ensure_buckets() -> None:
    client = _client()
    for bucket in (settings.s3_public_bucket, settings.s3_private_bucket):
        try:
            client.head_bucket(Bucket=bucket)
        except ClientError:
            client.create_bucket(Bucket=bucket)


def public_url(key: str | None) -> str | None:
    if not key:
        return None
    return f"{settings.s3_public_base_url.rstrip('/')}/{key}"


def presigned_private_url(key: str, expires_seconds: int = 300) -> str:
    return _client().generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.s3_private_bucket, "Key": key},
        ExpiresIn=expires_seconds,
    )


def process_image(data: bytes, max_side: int = 2400) -> tuple[bytes, int, int]:
    """Validate by decoding (not by extension/MIME header), strip metadata, re-encode as WebP."""
    if len(data) > settings.max_image_bytes:
        raise ValidationFailed(f"Image exceeds {settings.max_image_bytes // (1024 * 1024)} MB")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.format not in ALLOWED_IMAGE_FORMATS:
                raise ValidationFailed("Only JPEG, PNG or WebP images are allowed")
            probe.verify()
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValidationFailed("File is not a valid image") from exc
    img = img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB")
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, format="WEBP", quality=85, method=4)  # re-encoding drops EXIF/GPS metadata
    return out.getvalue(), img.width, img.height


def upload_public_image(data: bytes, prefix: str) -> StoredObject:
    processed, w, h = process_image(data)
    key = f"{prefix}/{uuid.uuid4().hex}.webp"
    _client().put_object(
        Bucket=settings.s3_public_bucket,
        Key=key,
        Body=processed,
        ContentType="image/webp",
        CacheControl="public, max-age=31536000, immutable",
    )
    return StoredObject(key, "image/webp", len(processed), hashlib.sha256(processed).hexdigest(), w, h)


def upload_private_document(data: bytes, prefix: str) -> StoredObject:
    """KYC documents: PDF or image. Images are re-encoded; PDFs are magic-byte checked."""
    if len(data) > settings.max_document_bytes:
        raise ValidationFailed(f"Document exceeds {settings.max_document_bytes // (1024 * 1024)} MB")
    if data.startswith(PDF_MAGIC):
        body, content_type, ext = data, "application/pdf", "pdf"
    else:
        body, _, _ = process_image(data, max_side=3000)
        content_type, ext = "image/webp", "webp"
    key = f"{prefix}/{uuid.uuid4().hex}.{ext}"
    _client().put_object(Bucket=settings.s3_private_bucket, Key=key, Body=body, ContentType=content_type)
    return StoredObject(key, content_type, len(body), hashlib.sha256(body).hexdigest())


def delete_public(key: str) -> None:
    _client().delete_object(Bucket=settings.s3_public_bucket, Key=key)
