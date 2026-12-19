"""Paths, settings and constants shared by every G-Toolbox module."""

import json
import logging
import os
import sys
import threading
import uuid
from pathlib import Path
from typing import Optional

from fastapi.templating import Jinja2Templates


if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent.parent  # project root (gtoolbox/..)
    RESOURCE_DIR = BASE_DIR


def _ensure_private_dir(path: Path, chmod_existing: bool = True) -> None:
    """Creates a directory with 0o700 permissions on POSIX."""
    if os.name == "posix":
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if chmod_existing:
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass
    else:
        path.mkdir(parents=True, exist_ok=True)


# Writable state (temp files, settings, pairing token, model weights). Defaults to
# the program folder (portable Windows layout); read-only installs such as the
# Linux AppImage point GTOOLBOX_DATA_DIR at a per-user folder instead.
DATA_DIR = Path(os.environ["GTOOLBOX_DATA_DIR"]).expanduser() if os.environ.get("GTOOLBOX_DATA_DIR") else BASE_DIR
_ensure_private_dir(DATA_DIR, chmod_existing=(DATA_DIR.resolve() != BASE_DIR.resolve()))


# Extra, user-writable site-packages for on-demand AI libraries when the bundled
# Python is read-only (AppImage). pip installs there with --target.
# Appended (not prepended) so user packages can never shadow the Python stdlib.
PIP_TARGET = os.environ.get("GTOOLBOX_PIP_TARGET")
if PIP_TARGET:
    _ensure_private_dir(Path(PIP_TARGET), chmod_existing=False)
    if PIP_TARGET not in sys.path:
        sys.path.append(PIP_TARGET)


UPLOAD_DIR = DATA_DIR / "uploads"
DOWNLOAD_DIR = DATA_DIR / "downloads"
_ensure_private_dir(UPLOAD_DIR)
_ensure_private_dir(DOWNLOAD_DIR)


try:
    import certifi
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
except ImportError:
    pass


logger = logging.getLogger("uvicorn.error")
SETTINGS_PATH = DATA_DIR / "gtoolbox_settings.json"
TOKEN_PATH = DATA_DIR / ".gtoolbox_token"

_SETTINGS_LOCK = threading.Lock()
_SETTINGS_CACHE_KEY: Optional[tuple[Path, int, int]] = None
_SETTINGS_CACHE_DATA: dict = {}
_LAN_OVERRIDE: Optional[bool] = None


def load_settings() -> dict:
    """Loads settings JSON with (mtime_ns, size) caching and thread safety."""
    global _SETTINGS_CACHE_KEY, _SETTINGS_CACHE_DATA
    with _SETTINGS_LOCK:
        try:
            st = SETTINGS_PATH.stat()
        except OSError:
            _SETTINGS_CACHE_KEY = None
            _SETTINGS_CACHE_DATA = {}
            return {}
        cache_key = (SETTINGS_PATH, st.st_mtime_ns, st.st_size)
        if _SETTINGS_CACHE_KEY == cache_key:
            return dict(_SETTINGS_CACHE_DATA)
        try:
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        _SETTINGS_CACHE_KEY = cache_key
        _SETTINGS_CACHE_DATA = data
        return dict(data)


def save_settings(settings: dict) -> None:
    """Atomically persists settings JSON with 0o600 permissions on POSIX."""
    global _SETTINGS_CACHE_KEY, _SETTINGS_CACHE_DATA
    payload = json.dumps(settings, indent=2).encode("utf-8")
    with _SETTINGS_LOCK:
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = SETTINGS_PATH.parent / f".{SETTINGS_PATH.name}.{uuid.uuid4().hex[:8]}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        mode = 0o600 if os.name == "posix" else 0o666
        fd = None
        try:
            fd = os.open(str(tmp_path), flags, mode)
            with os.fdopen(fd, "wb") as f:
                fd = None
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, SETTINGS_PATH)
        except Exception:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        _SETTINGS_CACHE_KEY = None
        _SETTINGS_CACHE_DATA = {}


def set_lan_override(enabled: Optional[bool]) -> None:
    """Explicitly overrides LAN mode for the current process (used by main.py)."""
    global _LAN_OVERRIDE
    _LAN_OVERRIDE = enabled


def lan_access_enabled() -> bool:
    """LAN access is enabled by explicit flag, --lan, GTOOLBOX_LAN=1 or the saved setting."""
    if _LAN_OVERRIDE is True:
        return True
    if "--lan" in sys.argv:
        return True
    if os.environ.get("GTOOLBOX_LAN", "").strip().lower() in ("1", "true", "yes"):
        return True
    return bool(load_settings().get("lan_access", False))


STATIC_DIR = None
for s_cand in [RESOURCE_DIR / "static", BASE_DIR / "static", Path.cwd() / "static"]:
    if s_cand.exists():
        STATIC_DIR = s_cand
        break
if STATIC_DIR is None:
    STATIC_DIR = BASE_DIR / "static"
    STATIC_DIR.mkdir(parents=True, exist_ok=True)


TEMPLATES_DIR = None
for t_cand in [RESOURCE_DIR / "templates", BASE_DIR / "templates", Path.cwd() / "templates"]:
    if t_cand.exists():
        TEMPLATES_DIR = t_cand
        break
if TEMPLATES_DIR is None:
    TEMPLATES_DIR = BASE_DIR / "templates"
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)


templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


# ── Upload & download size limits ─────────────────────────────────
IMAGE_MAX_BYTES = 100 * 1024 * 1024        # 100 MB
DOC_MAX_BYTES = 250 * 1024 * 1024          # 250 MB
MEDIA_MAX_BYTES = 2 * 1024 * 1024 * 1024   # 2 GB
MAX_DOWNLOAD_BYTES = 4 * 1024 * 1024 * 1024  # 4 GB


# ── Supported formats ─────────────────────────────────────────────
IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tiff", "tif", "ico"}
VIDEO_EXTENSIONS = {"mp4", "avi", "mkv", "mov", "webm", "flv", "wmv"}
AUDIO_EXTENSIONS = {"mp3", "wav", "ogg", "flac", "aac", "m4a", "wma"}
ALL_TARGET_FORMATS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS | AUDIO_EXTENSIONS

MIME_MAP = {
    # Image
    "image/png": "image", "image/jpeg": "image", "image/webp": "image",
    "image/bmp": "image", "image/gif": "image", "image/tiff": "image",
    "image/x-icon": "image", "image/vnd.microsoft.icon": "image",
    # Video
    "video/mp4": "video", "video/x-msvideo": "video", "video/x-matroska": "video",
    "video/quicktime": "video", "video/webm": "video", "video/x-flv": "video",
    "video/x-ms-wmv": "video",
    # Audio
    "audio/mpeg": "audio", "audio/wav": "audio", "audio/x-wav": "audio",
    "audio/ogg": "audio", "audio/flac": "audio", "audio/aac": "audio",
    "audio/mp4": "audio", "audio/x-m4a": "audio", "audio/x-ms-wma": "audio",
}

from . import __version__  # noqa: E402

APP_VERSION = __version__  # single source: gtoolbox/__init__.py
GITHUB_REPO = "Gorkem-Taha/G-Toolbox"
