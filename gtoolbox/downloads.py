"""yt-dlp video download tasks."""

import threading
import time
from typing import Optional

from .config import MAX_DOWNLOAD_BYTES
from .files import cleanup_files
from .media import FFMPEG_DIR


TEMP_MAX_AGE_HOURS = 6
STUCK_DOWNLOAD_MAX_AGE_HOURS = 12
MAX_DOWNLOAD_TASKS = 200

_TASKS_LOCK = threading.Lock()
# In-memory download task tracker
_download_tasks: dict[str, dict] = {}


def create_download_task(task_id: str, data: dict) -> None:
    """Registers a new download task under lock and caps total stored tasks."""
    to_delete: list[str] = []
    with _TASKS_LOCK:
        _download_tasks[task_id] = data
        if len(_download_tasks) > MAX_DOWNLOAD_TASKS:
            # Evict oldest non-downloading entries first
            candidates = sorted(
                ((tid, t) for tid, t in _download_tasks.items() if t.get("status") != "downloading" and tid != task_id),
                key=lambda item: item[1].get("created", 0),
            )
            excess = len(_download_tasks) - MAX_DOWNLOAD_TASKS
            for tid, task in candidates[:excess]:
                _download_tasks.pop(tid, None)
                if task.get("filepath"):
                    to_delete.append(task["filepath"])
    if to_delete:
        cleanup_files(*to_delete)


def get_download_task(task_id: str) -> Optional[dict]:
    """Returns a shallow snapshot of a task dict under lock, or None if missing."""
    with _TASKS_LOCK:
        task = _download_tasks.get(task_id)
        return dict(task) if task is not None else None


def update_download_task(task_id: str, **fields) -> None:
    """Thread-safely updates fields on an existing download task."""
    with _TASKS_LOCK:
        task = _download_tasks.get(task_id)
        if task is not None:
            task.update(fields)


def purge_finished_download_tasks(max_age_hours: int = TEMP_MAX_AGE_HOURS) -> None:
    """Forgets old finished download tasks (and very stale stuck downloads) and deletes their files."""
    now = time.time()
    finished_cutoff = now - max_age_hours * 3600
    stuck_cutoff = now - max(max_age_hours, STUCK_DOWNLOAD_MAX_AGE_HOURS) * 3600
    to_delete: list[str] = []

    with _TASKS_LOCK:
        for tid, task in list(_download_tasks.items()):
            created = task.get("created", 0)
            status = task.get("status")
            expired = (
                (status != "downloading" and created < finished_cutoff)
                or (status == "downloading" and created < stuck_cutoff)
            )
            if expired:
                _download_tasks.pop(tid, None)
                if task.get("filepath"):
                    to_delete.append(task["filepath"])

    if to_delete:
        cleanup_files(*to_delete)


def _ytdlp_progress_hook(task_id: str):
    """Callback function to report yt-dlp download progress thread-safely."""
    def hook(d):
        status = d.get("status")
        with _TASKS_LOCK:
            task = _download_tasks.get(task_id)
            if not task:
                return
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes", 0)
                if total > 0:
                    task["progress"] = min(int((downloaded / total) * 95), 95)
                speed = d.get("speed")
                if speed:
                    task["speed"] = speed
            elif status == "finished":
                task["progress"] = 97  # Download finished, merging/converting
    return hook


def _build_ytdlp_opts(
    task_id: Optional[str] = None,
    out_template: Optional[str] = None,
    format_spec: Optional[str] = None,
    is_mp3: bool = False,
) -> dict:
    """Builds hardened yt-dlp options preventing HTTP 403 Forbidden and playlist/filesize abuse."""
    opts = {
        "noplaylist": True,
        "playlist_items": "1",
        "max_filesize": MAX_DOWNLOAD_BYTES,
        "socket_timeout": 30,
        "retries": 10,
        "fragment_retries": 10,
        "retry_sleep_functions": {"http": lambda n: 2},
        "quiet": False if task_id else True,
        "no_warnings": False,
        "extractor_args": {
            "youtube": {
                "player_client": ["android", "ios", "mweb", "web"],
                "player_skip": ["configs", "webpage"],
            }
        },
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,tr;q=0.8",
            "Sec-Fetch-Mode": "navigate",
        },
    }
    if FFMPEG_DIR:
        opts["ffmpeg_location"] = FFMPEG_DIR
    if task_id:
        opts["progress_hooks"] = [_ytdlp_progress_hook(task_id)]
    if out_template:
        opts["outtmpl"] = out_template

    if is_mp3:
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
    elif format_spec:
        opts["format"] = format_spec
        opts["merge_output_format"] = "mp4"

    return opts
