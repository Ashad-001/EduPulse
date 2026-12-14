from pathlib import Path

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import FileSystemStorage


def open_report_csv(field):
    """Open only a regular CSV within the configured private reports directory."""
    name = field.name or ""
    parts = name.split("/")
    if (
        len(parts) != 2 or parts[0] != "reports"
        or not parts[1].lower().endswith(".csv")
        or any(char in name for char in ("\\", ":", "\x00"))
        or not isinstance(field.storage, FileSystemStorage)
    ):
        raise FileNotFoundError
    try:
        root = Path(field.storage.location).resolve()
        path = Path(field.storage.path(name)).resolve(strict=True)
        if path.parent != root / "reports" or not path.is_file():
            raise FileNotFoundError
        return path.open("rb")
    except (OSError, ValueError, RuntimeError, SuspiciousFileOperation):
        raise FileNotFoundError from None
