"""Signed in-app updates (ed25519-signed SHA256SUMS of GitHub releases)."""

import base64
import binascii
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

from .config import APP_VERSION, BASE_DIR, GITHUB_REPO, PIP_TARGET, logger
from .files import _path_inside
from .net import _safe_urlopen, sha256_file


UPDATE_PUBLIC_KEY_B64 = "6Bz9iNc1LkjIO28rz7iiwsS2PhV7mzO+x49VUHL+fAw="
UPDATE_ALLOWED_EXTS = {".py", ".html", ".js", ".css", ".json", ".png", ".ico", ".txt", ".md", ".woff2", ".lock"}
DEPENDENCY_LOCK = "requirements-desktop.lock"
UPDATE_PROTECTED = {"venv", "runtime", "uploads", "downloads", ".git", ".env"}
_UPDATE_PROTECTED_LOWER = {p.lower() for p in UPDATE_PROTECTED}

MAX_UPDATE_ZIP_BYTES = 500 * 1024 * 1024        # 500 MB
MAX_ZIP_ENTRIES = 5000
MAX_ZIP_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024  # 1 GB
_CHECK_CACHE_TTL = 60.0

_UPDATE_LOCK = threading.Lock()
_CHECK_CACHE_LOCK = threading.Lock()
_CHECK_CACHE_TS: float = 0.0
_CHECK_CACHE_DATA: Optional[dict] = None
_SIGNED_VER_RE = re.compile(r"G-Toolbox-v?(\d+\.\d+\.\d+)-", re.IGNORECASE)
_SHA_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+)$")


def _version_tuple(v: str) -> tuple:
    nums = re.findall(r"\d+", str(v))
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def _http_get(url: str, accept: str = "application/octet-stream", timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"G-Toolbox/{APP_VERSION}", "Accept": accept})
    with _safe_urlopen(req, timeout=timeout) as resp:
        return resp.read()


_ORIG_HTTP_GET = _http_get


def _download_zip_to_file(url: str, dest: Path, timeout: int = 300) -> None:
    """Streams the release zip to disk enforcing MAX_UPDATE_ZIP_BYTES."""
    if _http_get is not _ORIG_HTTP_GET:
        data = _http_get(url, timeout=timeout)
        if len(data) > MAX_UPDATE_ZIP_BYTES:
            raise RuntimeError("Update archive exceeds maximum allowed size.")
        dest.write_bytes(data)
        return

    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"G-Toolbox/{APP_VERSION}", "Accept": "application/octet-stream"},
    )
    written = 0
    try:
        with _safe_urlopen(req, timeout=timeout) as resp, open(dest, "wb") as out:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_UPDATE_ZIP_BYTES:
                    raise RuntimeError("Update archive exceeds maximum allowed size.")
                out.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise


def _latest_release() -> dict:
    data = _http_get(
        f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
        accept="application/vnd.github+json",
    )
    return json.loads(data)


def verify_release_manifest(sums: bytes, signature: bytes) -> dict:
    """Verifies SHA256SUMS against the embedded ed25519 key; returns {filename: sha256}."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(UPDATE_PUBLIC_KEY_B64))
    # Raw 64-byte signature, or a base64-encoded one (never strip raw bytes).
    if len(signature) == 64:
        sig = signature
    else:
        try:
            sig = base64.b64decode(signature.strip(), validate=True)
        except (binascii.Error, ValueError) as e:
            raise RuntimeError("Update signature is invalid (malformed encoding).") from e
        if len(sig) != 64:
            raise RuntimeError("Update signature is invalid (unexpected length).")

    try:
        pub.verify(sig, sums)
    except InvalidSignature:
        raise RuntimeError("Update signature is invalid. The release was not signed by the G-Toolbox key.")

    manifest = {}
    for line in sums.decode("utf-8").splitlines():
        m = _SHA_LINE_RE.match(line.strip())
        if m:
            manifest[m.group(2).strip()] = m.group(1).lower()
    return manifest


def safe_extract_zip(zip_path: Path, dest: Path) -> None:
    """Extracts a zip while blocking zip-slip, symlinks, excessive entry counts, and zip bombs."""
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    total_uncompressed = 0

    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise RuntimeError(f"Update archive has too many entries ({len(infos)} > {MAX_ZIP_ENTRIES}).")

        for member in infos:
            # Block symlinks stored in ZIP archives
            unix_mode = (member.external_attr >> 16) & 0o170000
            if stat.S_ISLNK(unix_mode):
                raise RuntimeError(f"Unsafe symlink in update archive: {member.filename}")

            target = (dest / member.filename).resolve()
            if not _path_inside(target, dest):
                raise RuntimeError(f"Unsafe path in update archive: {member.filename}")

        for member in infos:
            target = (dest / member.filename).resolve()
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, open(target, "wb") as out:
                while True:
                    chunk = src.read(256 * 1024)
                    if not chunk:
                        break
                    total_uncompressed += len(chunk)
                    if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                        raise RuntimeError("Update archive exceeds maximum uncompressed size limit.")
                    out.write(chunk)


def install_locked_requirements(lock_file: Path) -> None:
    """pip install --require-hashes -r <lock> into this interpreter (or PIP_TARGET)."""
    if getattr(sys, "frozen", False):
        raise RuntimeError("Cannot install Python packages inside a frozen build.")
    cmd = [
        sys.executable, "-m", "pip", "install", "--require-hashes", "--no-input",
        "--disable-pip-version-check", "-r", str(lock_file),
    ]
    if PIP_TARGET:
        cmd += ["--target", PIP_TARGET, "--upgrade"]
    sub_kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, **sub_kw)
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or proc.stdout or "").strip().splitlines()[-3:])
        raise RuntimeError(f"Dependency update failed: {tail}")


def check_for_update(force: bool = False) -> dict:
    """Checks GitHub for the latest release, caching the result for 60 seconds."""
    global _CHECK_CACHE_TS, _CHECK_CACHE_DATA
    now = time.monotonic()
    with _CHECK_CACHE_LOCK:
        if not force and _CHECK_CACHE_DATA is not None and (now - _CHECK_CACHE_TS) < _CHECK_CACHE_TTL:
            return dict(_CHECK_CACHE_DATA)

    rel = _latest_release()
    latest = str(rel.get("tag_name", "")).lstrip("v")
    result = {
        "status": "ok",
        "current": APP_VERSION,
        "latest": latest,
        "update_available": _version_tuple(latest) > _version_tuple(APP_VERSION),
    }
    with _CHECK_CACHE_LOCK:
        _CHECK_CACHE_TS = time.monotonic()
        _CHECK_CACHE_DATA = dict(result)
    return result


def install_is_writable() -> bool:
    """Verifies BASE_DIR is writable (not AppImage, passes os.access, and succeeds on a real probe file)."""
    if os.environ.get("APPIMAGE"):
        return False
    if not os.access(BASE_DIR, os.W_OK):
        return False
    try:
        with tempfile.NamedTemporaryFile(dir=BASE_DIR, prefix=".gt_probe_", delete=True):
            pass
        return True
    except OSError:
        return False


def _platform_supports_zip_update() -> bool:
    """In-app Windows ZIP updates are only supported on Windows (never AppImage or non-Windows)."""
    return sys.platform == "win32" and not os.environ.get("APPIMAGE")


def _target_has_symlink(target: Path, base: Path) -> bool:
    """Returns True if `target` or any ancestor inside `base` is a symlink."""
    try:
        rel = target.relative_to(base)
    except ValueError:
        return True
    cur = base
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def apply_latest_update(work: Path, progress=lambda pct, msg: None) -> dict:
    """Downloads, verifies and installs the latest signed release with rollback on copy error."""
    rel = _latest_release()
    latest = str(rel.get("tag_name", "")).lstrip("v")
    if _version_tuple(latest) <= _version_tuple(APP_VERSION):
        return {
            "status": "up_to_date",
            "current": APP_VERSION,
            "latest": latest,
            "message": f"G-Toolbox is up to date ({APP_VERSION}).",
        }

    if not _platform_supports_zip_update():
        raise RuntimeError(
            "In-app Windows ZIP updates are not supported on this platform. "
            "Please download the appropriate release for your operating system."
        )

    assets = {a.get("name"): a.get("browser_download_url") for a in rel.get("assets", [])}
    if "SHA256SUMS" not in assets or "SHA256SUMS.sig" not in assets:
        raise RuntimeError("Release has no signed checksum manifest; refusing to update.")

    progress(25, "Verifying release signature...")
    manifest = verify_release_manifest(_http_get(assets["SHA256SUMS"]), _http_get(assets["SHA256SUMS.sig"]))
    zip_name = next((n for n in manifest if n.endswith("-Windows.zip") and n in assets), None)
    if not zip_name:
        raise RuntimeError("Signed manifest does not list an application zip.")

    # Anti-rollback: verify the version inside the SIGNED manifest filename matches `latest` and > APP_VERSION.
    ver_match = _SIGNED_VER_RE.search(zip_name)
    if not ver_match:
        raise RuntimeError(f"Signed release asset name does not include a valid version: {zip_name}")
    signed_ver = ver_match.group(1)
    if _version_tuple(signed_ver) <= _version_tuple(APP_VERSION):
        raise RuntimeError(
            f"Refusing downgrade/replay: signed manifest version ({signed_ver}) is not newer than {APP_VERSION}."
        )
    if _version_tuple(signed_ver) != _version_tuple(latest):
        raise RuntimeError(
            f"Release tag ({latest}) does not match signed manifest version ({signed_ver}); refusing to update."
        )

    progress(40, f"Downloading {zip_name}...")
    work.mkdir(parents=True, exist_ok=True)
    zip_path = work / "update.zip"
    _download_zip_to_file(assets[zip_name], zip_path, timeout=300)
    if sha256_file(zip_path) != manifest[zip_name]:
        raise RuntimeError("Downloaded update does not match the signed checksum.")

    progress(50, "Extracting verified update archive...")
    extract_path = work / "x"
    safe_extract_zip(zip_path, extract_path)
    items = list(extract_path.iterdir())
    root_dir = items[0] if len(items) == 1 and items[0].is_dir() else extract_path

    # New/changed dependencies first (the lock is covered by the signed manifest via
    # the zip hash): if pip fails, the installed code is left untouched.
    new_lock = root_dir / DEPENDENCY_LOCK
    old_lock = BASE_DIR / DEPENDENCY_LOCK
    deps_updated = False
    if new_lock.is_file() and (not old_lock.is_file() or old_lock.read_bytes() != new_lock.read_bytes()):
        progress(60, "Installing updated dependencies...")
        install_locked_requirements(new_lock)
        deps_updated = True

    progress(75, "Applying update...")
    staged: list[tuple[Path, Path]] = []
    for item in root_dir.rglob("*"):
        if not item.is_file() or item.is_symlink():
            continue
        rel_path = item.relative_to(root_dir)
        if any(part.lower() in _UPDATE_PROTECTED_LOWER for part in rel_path.parts):
            continue
        if item.suffix.lower() not in UPDATE_ALLOWED_EXTS:
            continue
        target = BASE_DIR / rel_path
        if _target_has_symlink(target, BASE_DIR):
            raise RuntimeError(f"Refusing to overwrite symlink target: {rel_path}")
        if not _path_inside(target, BASE_DIR):
            raise RuntimeError(f"Refusing to write outside install directory: {rel_path}")
        staged.append((item, target))

    # Backup existing files so a mid-copy failure can roll back cleanly.
    backup_dir = work / "backup"
    backups: list[tuple[Path, Path]] = []
    created_new: list[Path] = []
    copied = 0
    tmp_target: Optional[Path] = None
    try:
        for src, target in staged:
            if target.exists():
                rel = target.relative_to(BASE_DIR)
                bkp = backup_dir / rel
                bkp.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, bkp)
                backups.append((bkp, target))
            else:
                created_new.append(target)

            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_target = target.parent / f".{target.name}.gt_upd_tmp"
            shutil.copy2(src, tmp_target)
            os.replace(tmp_target, target)
            tmp_target = None
            copied += 1
    except Exception as copy_err:
        logger.error(f"Update copy failed mid-way ({copy_err}); attempting rollback...")
        if tmp_target is not None:
            try:
                tmp_target.unlink(missing_ok=True)
            except OSError:
                pass
        for bkp, orig_target in reversed(backups):
            try:
                shutil.copy2(bkp, orig_target)
            except Exception as rb_err:
                logger.warning(f"Rollback restore warning for {orig_target}: {rb_err}")
        for new_path in created_new:
            try:
                new_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise

    return {
        "status": "success",
        "current": APP_VERSION,
        "latest": signed_ver,
        "files": copied,
        "dependencies_updated": deps_updated,
        "message": f"G-Toolbox updated to {signed_ver}. Please restart the application.",
    }
