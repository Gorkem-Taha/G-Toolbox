"""Video downloader endpoints."""

import asyncio
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

import yt_dlp
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from ..config import DOWNLOAD_DIR, PIP_TARGET, logger
from ..dialogs import _open_native_save_dialog
from ..downloads import (
    _build_ytdlp_opts,
    create_download_task,
    get_download_task,
    update_download_task,
)
from ..files import _safe_filename, cleanup_files
from ..media import FFMPEG_DIR, _guess_media_type
from ..net import validate_public_http_url

router = APIRouter()
_YTDLP_UPDATE_LOCK = threading.Lock()


class VideoURLRequest(BaseModel):
    url: str


class VideoDownloadRequest(BaseModel):
    url: str
    format_id: str
    title: str = "video"


def _find_downloaded_file(uid: str, ydl, info) -> Optional[Path]:
    """Locates the finalized downloaded media file, ignoring .part/.ytdl temp artifacts."""
    candidates: list[Path] = []
    if isinstance(info, dict):
        for req in info.get("requested_downloads") or []:
            fp = req.get("filepath")
            if fp:
                p = Path(fp)
                if p.is_file():
                    candidates.append(p)
        try:
            prepared = Path(ydl.prepare_filename(info))
            if prepared.is_file():
                candidates.append(prepared)
        except Exception:
            pass

    for p in sorted(DOWNLOAD_DIR.glob(f"{uid}.*")):
        if not p.is_file():
            continue
        lower_name = p.name.lower()
        if lower_name.endswith((".part", ".ytdl", ".temp")):
            continue
        if p not in candidates:
            candidates.append(p)

    return candidates[0] if candidates else None


@router.post("/fetch-video-info")
async def fetch_video_info(req: VideoURLRequest):
    """Fetches metadata and available resolutions for a validated public video URL."""
    try:
        safe_url = await asyncio.to_thread(validate_public_http_url, req.url)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"success": False, "message": str(exc)})

    try:
        ydl_opts = _build_ytdlp_opts()
        ydl_opts["skip_download"] = True

        def _extract():
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(safe_url, download=False)
                return ydl.sanitize_info(info)

        info = await asyncio.to_thread(_extract)

        available_heights = set()
        for f in info.get("formats", []):
            h = f.get("height")
            vcodec = f.get("vcodec", "none")
            if h and vcodec != "none":
                available_heights.add(h)

        resolution_list = sorted(available_heights, reverse=True)

        duration = info.get("duration", 0)
        dur_str = f"{int(duration // 60)}:{int(duration % 60):02d}" if duration else ""

        return JSONResponse(content={
            "success": True,
            "title": info.get("title", "Unknown"),
            "thumbnail": info.get("thumbnail", ""),
            "duration": dur_str,
            "uploader": info.get("uploader", ""),
            "resolutions": resolution_list,
        })

    except Exception as exc:
        logger.error(f"fetch_video_info error: {exc}")
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": f"Video bilgisi alınamadı: {str(exc)}"},
        )


@router.post("/start-download")
async def start_download(req: VideoDownloadRequest):
    """Initializes background download task for a validated public URL and returns a tracking ID."""
    try:
        safe_url = await asyncio.to_thread(validate_public_http_url, req.url)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"success": False, "message": str(exc)})

    fmt = str(req.format_id or "").strip()
    if fmt == "mp3":
        if not FFMPEG_DIR:
            return JSONResponse(
                status_code=503,
                content={"success": False, "message": "ffmpeg bulunamadı, MP3 dönüştürme yapılamıyor."},
            )
        is_mp3 = True
        format_spec = None
    elif fmt.isascii() and fmt.isdigit():
        height = int(fmt)
        if not (144 <= height <= 4320):
            return JSONResponse(
                status_code=400,
                content={"success": False, "message": "Resolution must be between 144 and 4320."},
            )
        is_mp3 = False
        format_spec = (
            f"best[height={height}][vcodec!=none][acodec!=none]/"
            f"bestvideo[height={height}]+bestaudio/"
            f"best[height<={height}][vcodec!=none][acodec!=none]/"
            f"bestvideo[height<={height}]+bestaudio/best"
        )
    else:
        is_mp3 = False
        format_spec = "best[vcodec!=none][acodec!=none]/bestvideo+bestaudio/best"

    task_id = uuid.uuid4().hex[:12]
    uid = task_id[:8]
    out_template = str(DOWNLOAD_DIR / f"{uid}.%(ext)s")
    ydl_opts = _build_ytdlp_opts(
        task_id=task_id,
        out_template=out_template,
        format_spec=format_spec,
        is_mp3=is_mp3,
    )

    create_download_task(task_id, {
        "created": time.time(),
        "status": "downloading",
        "progress": 0,
        "speed": 0,
        "filename": None,
        "filepath": None,
        "error": None,
    })

    safe_title = re.sub(r"[^\w\s-]", "", req.title or "").strip()
    safe_title = re.sub(r"[-\s]+", "_", safe_title)[:100].strip("_")
    safe_title = Path(_safe_filename(safe_title or "video")).stem[:100] or "video"

    def _do_download():
        try:
            info = None
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                try:
                    info = ydl.extract_info(safe_url, download=True)
                except yt_dlp.utils.MaxDownloadsReached:
                    logger.debug(f"Download task {task_id} hit MaxDownloadsReached after completing file.")
                out_file = _find_downloaded_file(uid, ydl, info)

            if not out_file:
                update_download_task(
                    task_id,
                    status="error",
                    error="İndirilen dosya diskte bulunamadı.",
                )
                return

            ext = out_file.suffix.lstrip(".").lower() or ("mp3" if is_mp3 else "mp4")
            final_filename = _safe_filename(f"{safe_title}.{ext}")

            update_download_task(
                task_id,
                status="done",
                progress=100,
                filename=final_filename,
                filepath=str(out_file),
            )

        except Exception as exc:
            logger.error(f"Download task {task_id} failed: {exc}")
            update_download_task(task_id, status="error", error=str(exc))
            cleanup_files(*DOWNLOAD_DIR.glob(f"{uid}.*"))

    asyncio.get_running_loop().run_in_executor(None, _do_download)

    return JSONResponse(content={
        "success": True,
        "task_id": task_id,
        "message": "İndirme başlatıldı.",
    })


@router.get("/download-status/{task_id}")
async def download_status(task_id: str):
    """Polls the current download status using task ID."""
    task = get_download_task(task_id)
    if not task:
        return JSONResponse(
            status_code=404,
            content={"success": False, "message": "Görev bulunamadı."},
        )

    speed_str = ""
    if task.get("speed"):
        spd = task["speed"]
        if spd > 1_048_576:
            speed_str = f"{spd / 1_048_576:.1f} MB/s"
        elif spd > 1024:
            speed_str = f"{spd / 1024:.0f} KB/s"

    return JSONResponse(content={
        "success": True,
        "status": task["status"],
        "progress": task["progress"],
        "speed": speed_str,
        "filename": task.get("filename"),
        "error": task.get("error"),
    })


class SaveTaskRequest(BaseModel):
    task_id: str
    suggested_name: Optional[str] = None


@router.post("/api/save-task-file")
async def save_task_file(req: SaveTaskRequest):
    """Saves an existing completed task file via native Save As dialog."""
    task = get_download_task(req.task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Görev bulunamadı veya süresi doldu.")

    filepath = task.get("filepath")
    if not filepath or not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="İşlenmiş dosya diskte bulunamadı.")

    filename = req.suggested_name or task.get("filename") or Path(filepath).name
    ext = Path(filepath).suffix

    chosen = await asyncio.to_thread(_open_native_save_dialog, filename, ext)
    if chosen == "CANCELED":
        return JSONResponse(content={"success": False, "canceled": True, "message": "Kaydetme iptal edildi."})
    if not chosen:
        return JSONResponse(content={"success": False, "canceled": False, "native_unsupported": True})

    try:
        await asyncio.to_thread(shutil.copy2, filepath, chosen)
        return JSONResponse(content={
            "success": True,
            "canceled": False,
            "saved_path": str(chosen),
            "filename": Path(chosen).name,
        })
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Dosya kopyalanamadı: {str(e)}")


@router.get("/download-file/{task_id}")
async def download_file(task_id: str):
    """Returns the fully processed file for direct client download."""
    task = get_download_task(task_id)
    if not task:
        return JSONResponse(status_code=404, content={"success": False, "message": "Task not found."})

    if task["status"] != "done":
        return JSONResponse(status_code=400, content={"success": False, "message": "File not ready yet."})

    filepath = task.get("filepath")
    if not filepath or not os.path.exists(filepath):
        return JSONResponse(status_code=404, content={"success": False, "message": "File not found."})

    ext = Path(filepath).suffix.lstrip(".").lower()
    media_type = _guess_media_type(ext)

    return FileResponse(
        path=filepath,
        filename=task["filename"],
        media_type=media_type,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/update-ytdlp")
async def update_ytdlp():
    """Updates yt-dlp to the latest version with concurrency protection."""
    if getattr(sys, "frozen", False):
        return JSONResponse(
            status_code=409,
            content={"success": False, "message": "In-app yt-dlp update is not supported in frozen builds."},
        )

    if not _YTDLP_UPDATE_LOCK.acquire(blocking=False):
        return JSONResponse(
            status_code=409,
            content={"success": False, "message": "A yt-dlp update is already in progress."},
        )

    def _run_update():
        try:
            sub_kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
            cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "--no-input", "yt-dlp"]
            if PIP_TARGET:
                cmd += ["--target", PIP_TARGET]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, **sub_kw)
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
                return {"success": False, "message": "yt-dlp update failed: " + " | ".join(tail)}
            env = dict(os.environ)
            if PIP_TARGET:  # make the freshly installed copy visible to the version check
                env["PYTHONPATH"] = PIP_TARGET + os.pathsep + env.get("PYTHONPATH", "")
            v_proc = subprocess.run(
                [sys.executable, "-m", "yt_dlp", "--version"],
                capture_output=True, text=True, timeout=30, env=env, **sub_kw,
            )
            ver = v_proc.stdout.strip() if v_proc.returncode == 0 else "latest"
            return {
                "success": True,
                "version": ver,
                "restart_required": True,
                "message": f"yt-dlp engine updated to {ver}. Restart G-Toolbox to load the new version.",
            }
        except Exception as e:
            return {"success": False, "message": f"Update failed: {str(e)}"}

    try:
        res = await asyncio.to_thread(_run_update)
    finally:
        _YTDLP_UPDATE_LOCK.release()
    code = 200 if res.get("success") else 500
    return JSONResponse(status_code=code, content=res)
