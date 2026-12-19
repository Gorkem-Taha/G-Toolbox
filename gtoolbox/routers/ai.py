"""AI tool endpoints (background removal, inpainting, upscaling, stems, transcription) and AI setup."""

import asyncio
import re
import shutil
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Header, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .. import ai
from ..ai import (
    WHISPER_ALLOWED_MODELS,
    check_ai_models_status,
    delete_ai_model_files,
    ensure_ai_runtime,
    find_verified_model,
    get_ai_install_progress,
    get_lama_model,
    get_rembg_session,
    get_upscaler,
    get_whisper_model,
    is_demucs_model_cached,
    is_whisper_model_cached,
    purge_vram_and_models,
    start_ai_install,
)
from ..config import DOWNLOAD_DIR, IMAGE_EXTENSIONS, IMAGE_MAX_BYTES, MEDIA_MAX_BYTES, UPLOAD_DIR, logger
from ..files import _safe_filename, cleanup_files, cleanup_files_and_memory, save_upload, update_progress
from ..media import MEDIA_JOB_TIMEOUT, _guess_media_type, ffmpeg_error, format_timestamp, subprocess_kwargs
from ..security import _is_loopback

router = APIRouter()

_AI_IMAGE_MAX_DIM = 4096
_LANG_CODE_RE = re.compile(r"^[a-z]{2,3}(?:-[a-z]{2,4})?$")
_TRANSCRIBE_FORMATS = {"txt", "srt", "vtt", "json"}


def _client_is_local(request: Request) -> bool:
    client_host = request.client.host if request.client else ""
    return _is_loopback(client_host)


@router.post("/remove-background")
async def remove_background(
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    x_task_id: str = Header(None),
):
    """Removes the background from images using the rembg AI model."""
    await asyncio.to_thread(ensure_ai_runtime)
    update_progress(x_task_id, 20, "File uploaded, initializing process...")
    uid = uuid.uuid4().hex[:8]
    safe_name = _safe_filename(file.filename)
    mime = file.content_type or ""
    ext = Path(safe_name).suffix.lower().lstrip(".")
    is_image = mime.startswith("image/") or ext in IMAGE_EXTENSIONS

    if not is_image:
        return JSONResponse(status_code=400, content={"success": False, "message": "Only image files are accepted."})

    if not ai.REMBG_AVAILABLE or ai.rembg_remove is None:
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "Arka plan silme AI motoru (rembg) yüklü değil. Lütfen Ayarlar > AI Kurulumu yapın.",
                "detail": "rembg library is not installed yet. Please complete AI setup.",
            },
        )

    src_path = UPLOAD_DIR / f"bg_{uid}_{safe_name}"
    stem = Path(safe_name).stem
    out_name = f"{stem}_nobg_{uid}.png"
    out_path = DOWNLOAD_DIR / out_name

    try:
        await save_upload(file, src_path, max_bytes=IMAGE_MAX_BYTES)
        update_progress(x_task_id, 50, "AI model is executing. This process relies on CPU and GPU overhead...")

        def process_rembg():
            session = get_rembg_session()
            with Image.open(src_path) as raw_img:
                try:
                    img = ImageOps.exif_transpose(raw_img)
                except Exception:
                    img = raw_img.copy()

                if max(img.width, img.height) > _AI_IMAGE_MAX_DIM:
                    img.thumbnail((_AI_IMAGE_MAX_DIM, _AI_IMAGE_MAX_DIM), Image.LANCZOS)

                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGBA" if ("A" in img.mode or "transparency" in img.info) else "RGB")

                result = ai.rembg_remove(img, session=session)
                if isinstance(result, Image.Image):
                    if result.mode != "RGBA":
                        result = result.convert("RGBA")
                    result.save(str(out_path), format="PNG")
                elif isinstance(result, (bytes, bytearray)):
                    with open(out_path, "wb") as f:
                        f.write(result)
                elif ai.np is not None and isinstance(result, ai.np.ndarray):
                    res_img = Image.fromarray(result)
                    if res_img.mode != "RGBA":
                        res_img = res_img.convert("RGBA")
                    res_img.save(str(out_path), format="PNG")
                else:
                    raise ValueError(f"Unexpected rembg output format: {type(result)}")

        await asyncio.to_thread(process_rembg)

        update_progress(x_task_id, 90, "Packaging results...")
        if background_tasks:
            background_tasks.add_task(cleanup_files_and_memory, src_path, out_path)
        else:
            cleanup_files_and_memory(src_path)

        update_progress(x_task_id, 100, "Completed!")
        return FileResponse(path=str(out_path), filename=out_name, media_type="image/png")

    except HTTPException:
        cleanup_files(src_path, out_path)
        raise
    except (ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        cleanup_files_and_memory(src_path, out_path)
        return JSONResponse(status_code=400, content={"success": False, "message": str(exc), "detail": str(exc)})
    except Exception as exc:
        cleanup_files_and_memory(src_path, out_path)
        logger.error(f"Remove background error: {exc}")
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": f"Background removal error: {str(exc)}", "detail": str(exc)},
        )


@router.post("/magic-erase")
async def magic_erase(
    image: UploadFile = File(...),
    mask: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    x_task_id: str = Header(None),
):
    """Erases specified masked regions from an image using the LaMa inpainting model."""
    await asyncio.to_thread(ensure_ai_runtime)
    update_progress(x_task_id, 20, "File uploaded, initializing process...")
    if not ai.LAMA_AVAILABLE:
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": "simple-lama-inpainting library is not installed yet. Please complete AI setup."},
        )

    uid = uuid.uuid4().hex[:8]
    safe_name = _safe_filename(image.filename)
    img_path = UPLOAD_DIR / f"magic_{uid}_{safe_name}"
    mask_path = UPLOAD_DIR / f"mask_{uid}_{safe_name}"
    stem = Path(safe_name).stem
    out_name = f"{stem}_erased_{uid}.png"
    out_path = DOWNLOAD_DIR / out_name

    try:
        await save_upload(image, img_path, max_bytes=IMAGE_MAX_BYTES)
        await save_upload(mask, mask_path, max_bytes=IMAGE_MAX_BYTES)

        update_progress(x_task_id, 50, "LaMa model is executing over the masked regions...")

        def process_lama():
            lama_model = get_lama_model()
            with Image.open(img_path) as raw_orig:
                try:
                    orig = ImageOps.exif_transpose(raw_orig)
                except Exception:
                    orig = raw_orig.copy()

                if max(orig.width, orig.height) > _AI_IMAGE_MAX_DIM:
                    orig.thumbnail((_AI_IMAGE_MAX_DIM, _AI_IMAGE_MAX_DIM), Image.LANCZOS)

                has_alpha = (
                    orig.mode in ("RGBA", "LA", "PA")
                    or (orig.mode == "P" and "transparency" in orig.info)
                )
                orig_alpha = orig.convert("RGBA").split()[-1] if has_alpha else None
                orig_rgb = orig.convert("RGB")

            with Image.open(mask_path) as raw_mask:
                mask_img = raw_mask.convert("L")
                if mask_img.size != orig_rgb.size:
                    mask_img = mask_img.resize(orig_rgb.size, Image.NEAREST)

            result = lama_model(orig_rgb, mask_img)
            if orig_alpha is not None:
                if result.size != orig_alpha.size:
                    orig_alpha = orig_alpha.resize(result.size, Image.LANCZOS)
                result.putalpha(orig_alpha)
            result.save(out_path, format="PNG")

        await asyncio.to_thread(process_lama)

        update_progress(x_task_id, 90, "Packaging results...")
        if background_tasks:
            background_tasks.add_task(cleanup_files_and_memory, img_path, mask_path, out_path)
        else:
            cleanup_files_and_memory(img_path, mask_path)

        update_progress(x_task_id, 100, "Completed!")
        return FileResponse(path=str(out_path), filename=out_name, media_type="image/png")

    except HTTPException:
        cleanup_files(img_path, mask_path, out_path)
        raise
    except (ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        cleanup_files_and_memory(img_path, mask_path, out_path)
        return JSONResponse(status_code=400, content={"success": False, "message": str(exc)})
    except Exception as exc:
        cleanup_files_and_memory(img_path, mask_path, out_path)
        return JSONResponse(status_code=500, content={"success": False, "message": f"Magic erase error: {str(exc)}"})


# ── AI Image Upscaler Endpoint ──────────────────────────────────
@router.post("/upscale-image")
async def upscale_image(
    request: Request,
    file: UploadFile = File(...),
    scale: int = Form(4),
    model_type: str = Form("general"),
    background_tasks: BackgroundTasks = None,
    x_task_id: str = Header(None),
):
    await asyncio.to_thread(ensure_ai_runtime)
    update_progress(x_task_id, 20, "File uploaded, starting upscale process...")
    if ai.RealESRGANer is None:
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": "realesrgan or PyTorch is not installed yet. Please complete AI setup."},
        )

    m_key = "anime" if "anime" in str(model_type).lower() else "general"
    model_name = "RealESRGAN_x4plus_anime_6B.pth" if m_key == "anime" else "RealESRGAN_x4plus.pth"
    if not _client_is_local(request) and find_verified_model(model_name) is None:
        return JSONResponse(
            status_code=403,
            content={"success": False, "message": "On-demand AI model downloads are only allowed from the host computer."},
        )

    if scale not in (2, 4):
        scale = 4

    uid = uuid.uuid4().hex[:8]
    safe_name = _safe_filename(file.filename)
    stem = Path(safe_name).stem
    ext = Path(safe_name).suffix or ".png"

    src_path = UPLOAD_DIR / f"upscale_{uid}{ext}"
    out_name = f"{stem}_upscaled_{scale}x_{uid}{ext}"
    out_path = DOWNLOAD_DIR / out_name
    final_path: Path = out_path

    try:
        await save_upload(file, src_path, max_bytes=IMAGE_MAX_BYTES)
        update_progress(x_task_id, 50, "Model çalışıyor (Bu işlem biraz sürebilir)...")

        def process_upscale() -> Path:
            nonlocal final_path
            upscaler = get_upscaler(model_type=model_type)

            # Decode with Pillow first (enforces MAX_IMAGE_PIXELS & applies EXIF orientation)
            with Image.open(src_path) as raw_pil:
                pil_img = ImageOps.exif_transpose(raw_pil)
                max_dim = 2048 if scale == 4 else 3840
                if max(pil_img.width, pil_img.height) > max_dim:
                    pil_img.thumbnail((max_dim, max_dim), Image.LANCZOS)

                has_alpha = (
                    pil_img.mode in ("RGBA", "LA", "PA")
                    or (pil_img.mode == "P" and "transparency" in pil_img.info)
                )
                if has_alpha:
                    rgba = pil_img.convert("RGBA")
                    rgba_arr = ai.np.array(rgba)
                    alpha_channel = rgba_arr[:, :, 3]
                    img = ai.cv2.cvtColor(rgba_arr[:, :, :3], ai.cv2.COLOR_RGB2BGR)
                else:
                    rgb = pil_img.convert("RGB")
                    alpha_channel = None
                    img = ai.cv2.cvtColor(ai.np.array(rgb), ai.cv2.COLOR_RGB2BGR)

            try:
                output, _ = upscaler.enhance(img, outscale=scale)
            except Exception as e:
                if "half" in str(e).lower() or "cuda" in str(e).lower():
                    logger.warning(f"Upscale failed with FP16/CUDA error: {e}. Retrying with FP32 fallback...")
                    fallback_upscaler = get_upscaler(model_type=model_type, force_fp32=True)
                    output, _ = fallback_upscaler.enhance(img, outscale=scale)
                else:
                    raise

            if has_alpha and alpha_channel is not None:
                out_h, out_w = output.shape[:2]
                alpha_resized = ai.cv2.resize(alpha_channel, (out_w, out_h), interpolation=ai.cv2.INTER_LANCZOS4)
                if len(output.shape) == 3 and output.shape[2] == 3:
                    output = ai.np.dstack([output, alpha_resized])

            out_ext = ext.lower() if ext.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff") else ".png"
            if has_alpha and out_ext in (".jpg", ".jpeg", ".bmp"):
                out_ext = ".png"
            final_path = out_path.with_suffix(out_ext)

            is_success, buffer = ai.cv2.imencode(out_ext, output)
            if not is_success:
                raise ValueError("Upscaled image could not be encoded.")
            buffer.tofile(str(final_path))
            return final_path

        out_path = await asyncio.to_thread(process_upscale)

        update_progress(x_task_id, 90, "Packaging results...")
        if background_tasks:
            background_tasks.add_task(cleanup_files_and_memory, src_path, out_path)
        else:
            cleanup_files_and_memory(src_path)

        update_progress(x_task_id, 100, "Completed!")
        return FileResponse(
            path=str(out_path),
            filename=out_path.name,
            media_type=_guess_media_type(out_path.suffix.lstrip(".").lower()),
        )
    except HTTPException:
        cleanup_files(src_path, out_path, final_path)
        raise
    except (ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        cleanup_files_and_memory(src_path, out_path, final_path)
        return JSONResponse(status_code=400, content={"success": False, "message": str(exc)})
    except Exception as exc:
        cleanup_files_and_memory(src_path, out_path, final_path)
        return JSONResponse(status_code=500, content={"success": False, "message": f"Upscale error: {str(exc)}"})


@router.get("/api/ai-status")
async def get_ai_status():
    """Returns local AI model presence and installation status."""
    st = await asyncio.to_thread(check_ai_models_status)
    for m in st.get("models", {}).values():
        m.pop("path", None)  # do not expose local file system layout
    st["install_progress"] = get_ai_install_progress()
    return JSONResponse(content=st)


@router.post("/api/install-ai-models")
async def start_install_ai_models():
    """Starts background download of all required AI models."""
    if not start_ai_install():
        return JSONResponse(content={"success": True, "message": "Already downloading."})
    return JSONResponse(content={"success": True, "message": "Model download started."})


@router.post("/api/delete-ai-models")
async def delete_ai_models():
    """Deletes all local AI model weights from disk to free up disk space and flushes RAM/VRAM."""
    def _do_delete():
        purge_vram_and_models()
        return delete_ai_model_files()

    freed_mb, deleted_files = await asyncio.to_thread(_do_delete)
    return JSONResponse(content={
        "success": True,
        "freed_mb": freed_mb,
        "deleted_files": deleted_files,
        "message": f"AI models deleted. {freed_mb} MB disk space freed.",
    })


# ── Demucs Audio Stem Separation ──────────────────────────────────
@router.post("/separate-audio")
async def separate_audio(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    stems: str = Form("vocals"),
    x_task_id: str = Header(None, alias="X-Task-ID"),
):
    """Separates audio into vocals and instrumental (or 4 stems) using Demucs."""
    await asyncio.to_thread(ensure_ai_runtime)
    if not _client_is_local(request) and not is_demucs_model_cached():
        return JSONResponse(
            status_code=403,
            content={"status": "error", "message": "On-demand Demucs model download is only allowed from the host computer."},
        )

    update_progress(x_task_id, 5, "Audio uploaded. Initializing Demucs AI...")
    uid = uuid.uuid4().hex[:10]
    safe_name = _safe_filename(file.filename)
    in_ext = Path(safe_name).suffix.lower().lstrip(".") or "mp3"
    input_path = UPLOAD_DIR / f"demucs_{uid}.{in_ext}"
    out_folder = DOWNLOAD_DIR / f"separated_{uid}"
    zip_filename = f"{Path(safe_name).stem}_separated_stems.zip"
    zip_path = DOWNLOAD_DIR / f"{uid}_{zip_filename}"

    def _process():
        try:
            out_folder.mkdir(parents=True, exist_ok=True)
            update_progress(x_task_id, 25, "Separating audio stems with Demucs neural network...")
            demucs_opts = ["-n", "htdemucs", "--out", str(out_folder)]
            if stems == "vocals":
                demucs_opts.extend(["--two-stems", "vocals"])
            demucs_opts.append(str(input_path))

            in_process_success = False
            in_proc_err = None
            try:
                import demucs.separate
                demucs.separate.main(demucs_opts)
                in_process_success = True
            except (Exception, SystemExit) as err:
                in_proc_err = err
                if isinstance(err, SystemExit) and err.code == 0:
                    in_process_success = True
                else:
                    logger.warning(f"In-process Demucs notice: {err}")

            if not in_process_success:
                if getattr(sys, "frozen", False):
                    py_exe = shutil.which("python") or shutil.which("python3")
                    if not py_exe:
                        raise RuntimeError(f"Demucs failed in-process ({in_proc_err}) and no external Python is available.")
                else:
                    py_exe = sys.executable
                cmd = [py_exe, "-m", "demucs"] + demucs_opts
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=MEDIA_JOB_TIMEOUT, **subprocess_kwargs())
                if proc.returncode != 0:
                    raise ffmpeg_error(proc, "Demucs processing error")

            update_progress(x_task_id, 80, "Compressing separated audio stems into ZIP...")
            htdemucs_dir = out_folder / "htdemucs"
            track_dirs = list(htdemucs_dir.glob("*")) if htdemucs_dir.is_dir() else []
            if not track_dirs:
                raise RuntimeError("No output stems produced by Demucs.")

            target_track_dir = track_dirs[0]
            wav_files = sorted(target_track_dir.glob("*.wav"))
            if not wav_files:
                raise RuntimeError("No .wav stem files were produced by Demucs.")

            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for stem_file in wav_files:
                    zf.write(stem_file, arcname=stem_file.name)

            update_progress(x_task_id, 100, "Audio separation complete!")
            return zip_path
        finally:
            cleanup_files_and_memory(input_path)
            shutil.rmtree(out_folder, ignore_errors=True)

    try:
        await save_upload(file, input_path, max_bytes=MEDIA_MAX_BYTES)
        result_zip = await asyncio.to_thread(_process)
        background_tasks.add_task(cleanup_files_and_memory, result_zip)
        return FileResponse(result_zip, media_type="application/zip", filename=zip_filename)
    except HTTPException:
        cleanup_files(input_path, zip_path)
        shutil.rmtree(out_folder, ignore_errors=True)
        raise
    except Exception as e:
        cleanup_files_and_memory(input_path, zip_path)
        shutil.rmtree(out_folder, ignore_errors=True)
        logger.error(f"Demucs separation failed: {e}")
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})


@router.post("/transcribe-media")
async def transcribe_media(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    output_format: str = Form("txt"),
    language: str = Form("auto"),
    model_size: str = Form("base"),
    x_task_id: str = Header(None, alias="X-Task-ID"),
):
    """Generates transcripts and subtitles from video or audio files using Faster-Whisper."""
    clean_model = str(model_size or "base").lower().strip() or "base"
    if clean_model not in WHISPER_ALLOWED_MODELS:
        return JSONResponse(status_code=400, content={"status": "error", "message": f"Unsupported Whisper model: {clean_model}"})

    clean_lang = str(language or "auto").lower().strip()
    if clean_lang not in ("auto", "") and not _LANG_CODE_RE.match(clean_lang):
        return JSONResponse(status_code=400, content={"status": "error", "message": f"Invalid language code: {clean_lang}"})

    clean_fmt = str(output_format or "txt").lower().strip()
    if clean_fmt not in _TRANSCRIBE_FORMATS:
        return JSONResponse(status_code=400, content={"status": "error", "message": f"Unsupported output format: {clean_fmt}"})

    await asyncio.to_thread(ensure_ai_runtime)
    if not _client_is_local(request) and not is_whisper_model_cached(clean_model):
        return JSONResponse(
            status_code=403,
            content={"status": "error", "message": "On-demand Whisper model downloads are only allowed from the host computer."},
        )

    update_progress(x_task_id, 10, "Loading audio and initializing Faster-Whisper model...")
    uid = uuid.uuid4().hex[:10]
    safe_name = _safe_filename(file.filename)
    in_ext = Path(safe_name).suffix.lower().lstrip(".") or "mp3"
    input_path = UPLOAD_DIR / f"whisper_{uid}.{in_ext}"
    out_path_holder: list[Path] = []

    def _transcribe():
        try:
            update_progress(x_task_id, 30, "Transcribing speech to text...")
            model = get_whisper_model(model_size=clean_model)
            lang_param = None if clean_lang in ("auto", "") else clean_lang

            segments, info = model.transcribe(str(input_path), language=lang_param, beam_size=5)
            detected_lang = (getattr(info, "language", None) or "unknown")
            duration_sec = float(getattr(info, "duration", 0.0) or 0.0)
            update_progress(x_task_id, 75, f"Transcription completed ({detected_lang.upper()}, {duration_sec:.1f}s). Formatting...")

            text_lines = []
            srt_entries = []
            raw_segments = []

            for i, seg in enumerate(segments, start=1):
                clean_text = seg.text.strip()
                text_lines.append(clean_text)
                srt_entries.append(
                    f"{i}\n{format_timestamp(seg.start)} --> {format_timestamp(seg.end)}\n{clean_text}\n"
                )
                raw_segments.append({
                    "id": i,
                    "start": seg.start,
                    "end": seg.end,
                    "text": clean_text,
                })

            if clean_fmt == "json":
                update_progress(x_task_id, 100, "Transcription finished!")
                return {
                    "language": detected_lang,
                    "duration": duration_sec,
                    "full_text": "\n".join(text_lines),
                    "segments": raw_segments,
                }

            base_stem = Path(safe_name).stem
            tag = uid[:8]
            if clean_fmt == "srt":
                out_path = DOWNLOAD_DIR / f"{tag}_{base_stem}_subtitles.srt"
                out_path_holder.append(out_path)
                out_path.write_text("\n".join(srt_entries), encoding="utf-8")
                media_type = "text/plain"
            elif clean_fmt == "vtt":
                out_path = DOWNLOAD_DIR / f"{tag}_{base_stem}_subtitles.vtt"
                out_path_holder.append(out_path)
                cues = [
                    f"{format_timestamp(seg['start']).replace(',', '.')} --> "
                    f"{format_timestamp(seg['end']).replace(',', '.')}\n{seg['text']}\n"
                    for seg in raw_segments
                ]
                out_path.write_text("WEBVTT\n\n" + "\n".join(cues), encoding="utf-8")
                media_type = "text/vtt"
            else:
                out_path = DOWNLOAD_DIR / f"{tag}_{base_stem}_transcript.txt"
                out_path_holder.append(out_path)
                out_path.write_text("\n\n".join(text_lines), encoding="utf-8")
                media_type = "text/plain"

            update_progress(x_task_id, 100, "Transcription finished!")
            return out_path, media_type
        finally:
            cleanup_files_and_memory(input_path)

    try:
        await save_upload(file, input_path, max_bytes=MEDIA_MAX_BYTES)
        res = await asyncio.to_thread(_transcribe)
        if isinstance(res, dict):
            return JSONResponse(res)
        out_path, media_type = res
        background_tasks.add_task(cleanup_files_and_memory, out_path)
        return FileResponse(out_path, media_type=media_type, filename=out_path.name.split("_", 1)[1])
    except HTTPException:
        cleanup_files(input_path, *out_path_holder)
        raise
    except ValueError as e:
        cleanup_files_and_memory(input_path, *out_path_holder)
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
    except Exception as e:
        cleanup_files_and_memory(input_path, *out_path_holder)
        logger.error(f"Transcription failed: {e}")
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})
