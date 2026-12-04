"""Upload-path helpers."""

from __future__ import annotations

import uuid
from pathlib import Path


def avatar_path(instance, filename: str) -> str:
    """Store avatars under a random name so uploads cannot be guessed/enumerated."""
    extension = Path(filename).suffix.lower()[:10]
    return f"avatars/{uuid.uuid4().hex}{extension}"
