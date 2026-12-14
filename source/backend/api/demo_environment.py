"""Fixed-path, explicitly prepared local demo storage."""
import os
import secrets
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

DEMO_SETTINGS = "api.demo_settings"
DEMO_PORT = 8014
DEMO_APPLICATION_ID = 0x4550444D  # EPDM


def _ordinary(path):
    if path.is_symlink():
        raise ImproperlyConfigured("Demo storage cannot use links.")
    if path.exists():
        info = path.stat()
        if getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise ImproperlyConfigured("Demo storage cannot use reparse points.")
        if path.is_file() and info.st_nlink != 1:
            raise ImproperlyConfigured("Demo files cannot use hard links.")
    return path


def demo_paths():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    project = Path(__file__).resolve().parents[2]
    if not local.is_absolute() or not local.is_dir() or local.resolve().is_relative_to(project):
        raise ImproperlyConfigured("An external Windows LOCALAPPDATA directory is required.")
    parent = _ordinary(local / "EduPulse")
    directory = _ordinary(parent / "demo")
    return directory, _ordinary(directory / "edupulse-demo.sqlite3"), _ordinary(directory / "demo.key")


def verify_database(database):
    if not database.is_file():
        raise ImproperlyConfigured("Prepare the dedicated demo database first.")
    try:
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            application_id = connection.execute("PRAGMA application_id").fetchone()[0]
    except sqlite3.Error:
        raise ImproperlyConfigured("The designated file is not a readable demo database.") from None
    if application_id != DEMO_APPLICATION_ID:
        raise ImproperlyConfigured("The designated database has no EduPulse demo marker.")


@contextmanager
def demo_lock(directory):
    # The OS releases this lock when the process exits, including an interrupted
    # server. Keep the file so all processes continue to lock the same object.
    with _ordinary(directory / ".demo.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ImproperlyConfigured("Another demo operation is active. Stop the demo server first.") from None
        yield


def prepare_demo():
    directory, database, key = demo_paths()
    directory.mkdir(parents=True, exist_ok=True)
    with demo_lock(directory):
        if database.exists():
            verify_database(database)
        else:
            with database.open("xb"):
                pass
            with closing(sqlite3.connect(database)) as connection:
                connection.execute(f"PRAGMA application_id = {DEMO_APPLICATION_ID}")
            verify_database(database)
        if not key.exists():
            with key.open("x", encoding="ascii") as stream:
                stream.write(secrets.token_urlsafe(48))
        if len(key.read_text(encoding="ascii")) < 48:
            raise ImproperlyConfigured("The local demo signing key is invalid.")
    return database


def require_demo_target(settings):
    if settings.SETTINGS_MODULE != DEMO_SETTINGS:
        raise ImproperlyConfigured("This command requires --settings=api.demo_settings.")
    directory, database, key = demo_paths()
    config = settings.DATABASES.get("default", {})
    if (set(settings.DATABASES) != {"default"} or config.get("ENGINE") != "django.db.backends.sqlite3"
            or Path(config.get("NAME", "")) != database):
        raise ImproperlyConfigured("Only the fixed isolated SQLite demo target is supported.")
    verify_database(database)
    return directory, database, key


if __name__ == "__main__":
    import sys

    if sys.argv[1:] != ["prepare"]:
        raise SystemExit("Usage: python -B -m api.demo_environment prepare")
    try:
        prepare_demo()
    except (ImproperlyConfigured, OSError) as error:
        raise SystemExit(str(error)) from None
    print("Isolated demo storage is ready.")
