"""Page, service worker, pairing, progress, hardware status and host-only actions."""

import asyncio
import os
import sys
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from .. import ai, security
from ..ai import purge_vram_and_models
from ..config import (
    BASE_DIR,
    MEDIA_MAX_BYTES,
    RESOURCE_DIR,
    STATIC_DIR,
    TEMPLATES_DIR,
    lan_access_enabled,
    load_settings,
    logger,
    save_settings,
    templates,
)
from ..dialogs import _open_native_save_dialog
from ..files import _safe_filename, get_progress_entry, save_upload
from ..security import _is_loopback, get_lan_ip, rotate_access_token

router = APIRouter()

# Optional hooks registered by desktop_app.py so restart_as_admin can release
# (and re-acquire on UAC cancel/failure) the desktop single-instance lock.
RELEASE_INSTANCE_LOCK_HOOK = None
ACQUIRE_INSTANCE_LOCK_HOOK = None


@router.get("/api/network-info")
async def get_network_info(request: Request):
    """Returns host LAN network details for easy mobile pairing."""
    host_ip = get_lan_ip()
    port = request.url.port or (443 if request.url.scheme == "https" else 80)
    lan_enabled = lan_access_enabled()
    client_host = request.client.host if request.client else ""
    payload = {
        "lan_ip": host_ip,
        "port": port,
        "lan_enabled": lan_enabled,
        "mobile_url": f"http://{host_ip}:{port}" if lan_enabled else "",
    }
    # Only the host computer gets the pairing link (it contains the secret token).
    if lan_enabled and _is_loopback(client_host):
        payload["pairing_url"] = f"http://{host_ip}:{port}/?token={security.ACCESS_TOKEN}"
    return JSONResponse(payload)


class LanAccessRequest(BaseModel):
    enabled: bool
    rotate_token: bool = False


@router.post("/api/lan-access")
async def set_lan_access(req: LanAccessRequest):
    """Enables/disables LAN (phone) access. Takes effect after restart. Host-only."""
    settings = load_settings()
    settings["lan_access"] = bool(req.enabled)
    save_settings(settings)
    if req.rotate_token:
        rotate_access_token()
    return JSONResponse({
        "success": True,
        "lan_enabled": settings["lan_access"],
        "restart_required": True,
    })


@router.get("/progress/{task_id}")
async def get_progress(task_id: str):
    """Returns the current progress status for a given task ID."""
    return JSONResponse(content=get_progress_entry(task_id))


@router.get("/")
async def index(request: Request):
    """Renders the main application interface."""
    index_candidates = [
        TEMPLATES_DIR / "index.html",
        BASE_DIR / "templates" / "index.html",
        RESOURCE_DIR / "templates" / "index.html",
        BASE_DIR / "index.html",
        Path.cwd() / "templates" / "index.html",
    ]
    for candidate in index_candidates:
        if candidate.exists():
            return FileResponse(str(candidate), media_type="text/html; charset=utf-8")

    try:
        return templates.TemplateResponse(request=request, name="index.html")
    except (TypeError, ValueError):
        try:
            return templates.TemplateResponse(request, "index.html", {"request": request})
        except (TypeError, ValueError):
            return templates.TemplateResponse("index.html", {"request": request})


@router.get("/sw.js")
async def service_worker():
    """Serves the service worker from the site root so its scope is '/'."""
    sw_path = STATIC_DIR / "sw.js"
    if not sw_path.is_file():
        raise HTTPException(status_code=404, detail="Service worker not found.")
    return FileResponse(
        str(sw_path),
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache"},
    )


@router.post("/api/save-blob-file")
async def save_blob_file(
    file: UploadFile = File(...),
    suggested_filename: str = Form("dosya"),
):
    """Saves uploaded blob atomically to user-chosen destination via native Save As dialog."""
    clean_suggested = Path(str(suggested_filename or "").replace("\\", "/")).name or "dosya"
    ext = Path(clean_suggested).suffix or Path(_safe_filename(file.filename)).suffix
    chosen = await asyncio.to_thread(_open_native_save_dialog, clean_suggested, ext)
    if chosen == "CANCELED":
        return JSONResponse(content={"success": False, "canceled": True, "message": "Kaydetme iptal edildi."})
    if not chosen:
        return JSONResponse(content={"success": False, "canceled": False, "native_unsupported": True})

    chosen_path = Path(chosen)
    tmp_path = chosen_path.parent / f".{chosen_path.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        await save_upload(file, tmp_path, max_bytes=MEDIA_MAX_BYTES)
        await asyncio.to_thread(os.replace, tmp_path, chosen_path)
        return JSONResponse(content={
            "success": True,
            "canceled": False,
            "saved_path": str(chosen_path),
            "filename": chosen_path.name,
        })
    except HTTPException:
        tmp_path.unlink(missing_ok=True)
        raise
    except Exception as e:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Dosya yazılamadı: {str(e)}")


@router.post("/api/restart-as-admin")
async def restart_as_admin():
    """Relaunches G-Toolbox as Administrator with UAC confirmation and closes the current instance."""
    if sys.platform != "win32":
        return JSONResponse(content={"success": False, "message": "Only supported on Windows."})
    released_lock = False
    try:
        import ctypes

        base_exe = BASE_DIR / "G-Toolbox.exe"
        target = str(base_exe) if base_exe.exists() else sys.executable
        args = "" if base_exe.exists() else f'"{BASE_DIR / "desktop_app.py"}"'

        release_hook = RELEASE_INSTANCE_LOCK_HOOK
        if callable(release_hook):
            await asyncio.to_thread(release_hook)
            released_lock = True

        ret = await asyncio.to_thread(
            ctypes.windll.shell32.ShellExecuteW,
            None,
            "runas",
            target,
            args,
            str(BASE_DIR),
            1,
        )
        if int(ret) <= 32:
            if released_lock and callable(ACQUIRE_INSTANCE_LOCK_HOOK):
                await asyncio.to_thread(ACQUIRE_INSTANCE_LOCK_HOOK)
            return JSONResponse(
                status_code=400,
                content={"success": False, "message": "Administrator restart was canceled or failed."},
            )

        asyncio.get_running_loop().call_later(1.0, lambda: os._exit(0))
        return JSONResponse(content={"success": True, "message": "Restarting as Administrator..."})
    except Exception as e:
        if released_lock and callable(ACQUIRE_INSTANCE_LOCK_HOOK):
            try:
                await asyncio.to_thread(ACQUIRE_INSTANCE_LOCK_HOOK)
            except Exception:
                pass
        logger.error(f"Restart as admin failed: {e}")
        return JSONResponse(status_code=500, content={"success": False, "message": str(e)})


@router.post("/api/open-security-settings")
async def open_security_settings():
    """Opens Windows Security App & browser control settings."""
    if sys.platform == "win32":
        try:
            await asyncio.to_thread(os.startfile, "windowsdefender://appbrowser")
            return JSONResponse(content={"success": True})
        except Exception as e:
            return JSONResponse(status_code=500, content={"success": False, "message": str(e)})
    return JSONResponse(content={"success": False, "message": "Only supported on Windows."})


def _collect_system_status() -> dict:
    """Collects CPU RAM and GPU VRAM telemetry without importing PyTorch if not already loaded."""
    import psutil

    ram = psutil.virtual_memory()
    with ai._MODEL_LOCK:
        cached = {
            "upscalers": len(ai._UPSCALER_INSTANCES),
            "lama": ai._LAMA_INSTANCE is not None,
            "rembg": ai._REMBG_SESSION is not None,
            "whisper": len(ai._WHISPER_MODELS),
        }

    res = {
        "cpu_ram_total_mb": round(ram.total / (1024 * 1024), 1),
        "cpu_ram_used_mb": round(ram.used / (1024 * 1024), 1),
        "cpu_ram_percent": ram.percent,
        "cuda_available": False,
        "gpu_name": "None",
        "vram_total_mb": 0,
        "vram_allocated_mb": 0,
        "vram_reserved_mb": 0,
        "models_cached": cached,
    }

    torch_mod = sys.modules.get("torch")
    if torch_mod is not None:
        try:
            if torch_mod.cuda.is_available():
                res["cuda_available"] = True
                res["gpu_name"] = torch_mod.cuda.get_device_name(0)
                res["vram_total_mb"] = round(torch_mod.cuda.get_device_properties(0).total_memory / (1024 * 1024), 1)
                res["vram_allocated_mb"] = round(torch_mod.cuda.memory_allocated(0) / (1024 * 1024), 1)
                res["vram_reserved_mb"] = round(torch_mod.cuda.memory_reserved(0) / (1024 * 1024), 1)
        except Exception:
            pass
    return res


@router.get("/api/system-status")
async def get_system_status():
    """Returns GPU VRAM and CPU RAM telemetry."""
    return JSONResponse(await asyncio.to_thread(_collect_system_status))


@router.post("/api/purge-vram")
async def api_purge_vram():
    """Manually purges VRAM and unloads cached AI models."""
    await asyncio.to_thread(purge_vram_and_models)
    status_dict = await asyncio.to_thread(_collect_system_status)
    return JSONResponse({
        "success": True,
        "message": "VRAM and AI models successfully unloaded.",
        "status": status_dict,
    })
