"""Validation for the existing private image and CSV upload surfaces."""
import csv
import io
import math
import warnings
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from PIL import Image

PHOTO_LIMIT = 5 * 1024 * 1024
CSV_LIMIT = 5 * 1024 * 1024
IMAGE_SUFFIXES = {"JPEG": {"jpg", "jpeg"}, "PNG": {"png"}, "WEBP": {"webp"}}


def validate_photo(upload):
    if upload.size > PHOTO_LIMIT:
        raise ValidationError("Profile photos must be at most 5 MiB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(upload, formats=list(IMAGE_SUFFIXES)) as image:
                kind = image.format
                if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                    raise ValidationError("Use a still image of at most 16 megapixels.")
                image.verify()
            upload.seek(0)
            with Image.open(upload, formats=[kind]) as image:
                image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValidationError("Upload a valid JPEG, PNG or WebP image.") from None
    finally:
        upload.seek(0)
    suffix = upload.name.rpartition(".")[2].lower()
    if suffix not in IMAGE_SUFFIXES[kind]:
        raise ValidationError("The photo filename extension must match its image format.")
    upload.name = f"{uuid4().hex}.{suffix}"
    return upload


def validate_csv(upload, *, required, training=False):
    limit = getattr(settings, "TRAINING_DATASET_MAX_BYTES", CSV_LIMIT) if training else CSV_LIMIT
    if not upload.name.lower().endswith(".csv") or not 0 < upload.size <= limit:
        raise ValidationError(f"Upload a nonempty .csv file of at most {limit} bytes.")
    try:
        raw = upload.read(limit + 1)
        if len(raw) > limit:
            raise ValueError
        content = raw.decode("utf-8-sig")
        if "\x00" in content:
            raise ValueError
        rows = csv.reader(io.StringIO(content, newline=""), strict=True)
        header = next(rows, [])
        if (not 1 <= len(header) <= 64 or any(not field.strip() for field in header)
                or len(set(header)) != len(header) or not set(required).issubset(header)):
            raise ValidationError("CSV headers must be unique, include the required score columns, and number at most 64.")
        indexes = [header.index(field) for field in required]
        count = 0
        for row in rows:
            if not row:
                continue
            count += 1
            if count > 50_000 or len(row) != len(header):
                raise ValueError
            if training:
                values = [float(row[i]) for i in indexes]
                if any(not math.isfinite(value) or not 0 <= value <= 100 for value in values):
                    raise ValueError
        if not count:
            raise ValueError
    except (UnicodeError, csv.Error, ValueError, OverflowError):
        raise ValidationError("Use a valid UTF-8 CSV with consistent rows, at most 50,000 records, and valid required values.") from None
    finally:
        upload.seek(0)
    if training:
        upload.name = f"{uuid4().hex}.csv"
    return upload
