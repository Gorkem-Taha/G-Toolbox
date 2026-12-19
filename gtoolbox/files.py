"""Upload storage, temp-file cleanup and task progress tracking."""

import asyncio
import gc
import posixpath
import re
import shutil
import sys
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, UploadFile

from .config import DOWNLOAD_DIR, MEDIA_MAX_BYTES, UPLOAD_DIR, logger


_WIN_RESERVED_STEMS = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_FORBIDDEN_FILENAME_RE = re.compile(r'[<>:"/\\|?*%]+')
_FORBIDDEN_ARCNAME_RE = re.compile(r'[<>:"|?*]+')
_CLEAN_SUFFIX_RE = re.compile(r"^\.[A-Za-z0-9]{1,12}$")


def _safe_filename(raw: Optional[str]) -> str:
    """Sanitizes a filename against traversal, control chars, ADS, reserved Windows names and overlong stems."""
    if not raw:
        return uuid.uuid4().hex
    cleaned = _CONTROL_CHARS_RE.sub("", str(raw)).replace("\\", "/")
    name = posixpath.basename(cleaned)
    name = _FORBIDDEN_FILENAME_RE.sub("_", name).strip(" .")
    if not name or name in (".", "..") or name.startswith("."):
        return uuid.uuid4().hex

    # Split extension cleanly (preserve multi-part '.enc' like 'same.txt.enc' if present)
    p = Path(name)
    suffixes = p.suffixes
    clean_suffix = ""
    if suffixes:
        # Keep up to two clean suffixes (e.g. '.txt.enc', '.tar.gz'), else just the last clean one.
        cand = suffixes[-2:] if len(suffixes) >= 2 and suffixes[-1].lower() == ".enc" else suffixes[-1:]
        if all(_CLEAN_SUFFIX_RE.match(s) for s in cand):
            clean_suffix = "".join(cand)
        elif _CLEAN_SUFFIX_RE.match(suffixes[-1]):
            clean_suffix = suffixes[-1]

    stem = name[:-len(clean_suffix)] if clean_suffix else name
    stem = stem.strip(" .")
    if not stem or stem in (".", "..") or stem.startswith("."):
        stem = uuid.uuid4().hex

    # Block Windows reserved device names (e.g. CON, NUL, COM1, LPT1, CON.txt)
    if stem.split(".", 1)[0].upper() in _WIN_RESERVED_STEMS:
        stem = f"_{stem}"

    stem = stem[:120].rstrip(" .")
    if not stem:
        stem = uuid.uuid4().hex

    result = f"{stem}{clean_suffix}"
    if result.startswith("."):
        return uuid.uuid4().hex
    return result


def cleanup_files(*filepaths) -> None:
    """Safely deletes specified files from disk without touching gc or PyTorch."""
    for path in filepaths:
        if not path:
            continue
        try:
            Path(path).unlink(missing_ok=True)
        except Exception as e:
            logger.warning(f"Failed to delete file: {path} - Error: {e}")


def cleanup_files_and_memory(*filepaths) -> None:
    """Safely deletes specified files from disk and triggers gc / CUDA cache cleanup if torch is already loaded."""
    cleanup_files(*filepaths)
    gc.collect()
    torch_mod = sys.modules.get("torch")
    if torch_mod is not None:
        try:
            if torch_mod.cuda.is_available():
                torch_mod.cuda.empty_cache()
                torch_mod.cuda.ipc_collect()
        except Exception:
            pass


_PROGRESS_LOCK = threading.Lock()
_PROGRESS_MAX_ENTRIES = 500
_PROGRESS_TTL_SECONDS = 1800
progress_store: OrderedDict[str, dict] = OrderedDict()


def update_progress(task_id: Optional[str], progress: int, message: str) -> None:
    if not task_id:
        return
    now = time.time()
    cutoff = now - _PROGRESS_TTL_SECONDS
    with _PROGRESS_LOCK:
        # Expire old entries from the front (ordered by last update time)
        while progress_store:
            oldest_key, oldest_val = next(iter(progress_store.items()))
            if oldest_val.get("ts", 0) < cutoff:
                progress_store.pop(oldest_key, None)
            else:
                break
        progress_store[task_id] = {"progress": int(progress), "message": str(message), "ts": now}
        progress_store.move_to_end(task_id)
        while len(progress_store) > _PROGRESS_MAX_ENTRIES:
            progress_store.popitem(last=False)


def get_progress_entry(task_id: str) -> dict:
    """Thread-safe snapshot of a task's progress."""
    now = time.time()
    cutoff = now - _PROGRESS_TTL_SECONDS
    with _PROGRESS_LOCK:
        info = progress_store.get(task_id)
        if not info:
            return {"progress": 0, "message": ""}
        if info.get("ts", 0) < cutoff:
            progress_store.pop(task_id, None)
            return {"progress": 0, "message": ""}
        return {"progress": info.get("progress", 0), "message": info.get("message", "")}


_STALE_DIR_PREFIXES = ("separated_", "update_")


def purge_stale_files(max_age_hours: int = 12) -> None:
    """Safely removes abandoned temporary files and work directories older than max_age_hours."""
    now = time.time()
    cutoff = now - (max_age_hours * 3600)
    purged = 0
    for folder in (UPLOAD_DIR, DOWNLOAD_DIR):
        if not folder.exists():
            continue
        for item in folder.iterdir():
            try:
                if item.is_symlink():
                    continue
                if item.name.startswith("."):
                    continue
                st = item.stat()
                if st.st_mtime >= cutoff:
                    continue
                if item.is_file():
                    item.unlink(missing_ok=True)
                    purged += 1
                elif item.is_dir() and item.name.startswith(_STALE_DIR_PREFIXES):
                    shutil.rmtree(item, ignore_errors=True)
                    purged += 1
            except Exception:
                pass
    if purged > 0:
        logger.info(f"🧹 Disk maintenance: Cleaned up {purged} stale temporary item(s).")


def _path_inside(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def _copy_upload(upload: UploadFile, dest, max_bytes: Optional[int] = MEDIA_MAX_BYTES) -> int:
    """Streams upload content to `dest` enforcing `max_bytes`. Deletes partial file on error or 413."""
    dest_path = Path(dest)
    upload.file.seek(0)
    written = 0
    chunk_size = 1024 * 1024
    try:
        with open(dest_path, "wb") as out:
            while True:
                chunk = upload.file.read(chunk_size)
                if not chunk:
                    break
                written += len(chunk)
                if max_bytes is not None and written > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Uploaded file exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB).",
                    )
                out.write(chunk)
    except BaseException:
        dest_path.unlink(missing_ok=True)
        raise
    return written


async def save_upload(upload: UploadFile, dest, max_bytes: Optional[int] = MEDIA_MAX_BYTES) -> int:
    """Writes an uploaded file to disk without blocking the event loop, enforcing a byte limit."""
    return await asyncio.to_thread(_copy_upload, upload, dest, max_bytes)


def _safe_arcname(raw: Optional[str]) -> str:
    """Relative folder path from the browser, without '..', drive letters, control chars or leading slashes,
    so the vault can never extract outside its folder later (zip-slip)."""
    cleaned = _CONTROL_CHARS_RE.sub("", str(raw or ""))
    parts: list[str] = []
    for raw_seg in re.split(r"[\\/]+", cleaned):
        if not raw_seg:
            continue
        had_drive = bool(re.match(r"^[A-Za-z]:", raw_seg))
        seg = re.sub(r"^[A-Za-z]:+", "", raw_seg)
        seg = _FORBIDDEN_ARCNAME_RE.sub("_", seg)
        if seg in (".", ".."):
            continue
        if not seg:
            if had_drive:
                parts.append("_")
            continue
        parts.append(seg)
    # Final defense-in-depth re-verification: no empty, '.' or '..' segment may remain
    parts = [p for p in parts if p not in ("", ".", "..")]
    return "/".join(parts) or uuid.uuid4().hex
