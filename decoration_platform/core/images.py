"""Image upload hygiene: strip metadata, cap dimensions, normalise formats."""

from __future__ import annotations

import logging
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

JPEG_QUALITY = 85


def optimize_image(uploaded_file, *, max_dimension: int = 2400):
    """Return a re-encoded copy of ``uploaded_file`` with metadata removed.

    Animated GIF/WebP files are returned unchanged (flattening them would lose
    the animation). If Pillow cannot process the file, the original is returned
    so an otherwise valid upload is never lost.
    """
    if not uploaded_file:
        return uploaded_file
    try:
        uploaded_file.seek(0)
        image = Image.open(uploaded_file)
        image.load()
        if getattr(image, "is_animated", False):
            return uploaded_file

        image = ImageOps.exif_transpose(image)
        if max_dimension and max(image.size) > max_dimension:
            image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)

        has_alpha = image.mode in ("RGBA", "LA") or (
            image.mode == "P" and "transparency" in image.info
        )
        output = BytesIO()
        stem = Path(uploaded_file.name or "image").stem[:80] or "image"
        if has_alpha:
            image.convert("RGBA").save(output, format="PNG", optimize=True)
            extension = ".png"
        else:
            image.convert("RGB").save(
                output,
                format="JPEG",
                quality=JPEG_QUALITY,
                optimize=True,
                progressive=True,
            )
            extension = ".jpg"
        output.seek(0)
        return ContentFile(output.read(), name=f"{stem}{extension}")
    except Exception:  # noqa: BLE001 - never reject an upload Pillow can't re-encode
        logger.warning("Could not optimise uploaded image %r", getattr(uploaded_file, "name", "?"))
        try:
            uploaded_file.seek(0)
        except Exception:
            pass
        return uploaded_file
