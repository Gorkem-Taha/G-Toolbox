"""Media converter, metadata, GIF/WebP, subtitles, audio effects and denoise endpoints."""

import asyncio
import math
import re
import subprocess
import uuid
from pathlib import Path
from typing import Optional

from PIL import ExifTags, Image, UnidentifiedImageError
from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Header, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from ..config import (
    AUDIO_EXTENSIONS,
    DOWNLOAD_DIR,
    IMAGE_EXTENSIONS,
    IMAGE_MAX_BYTES,
    MEDIA_MAX_BYTES,
    MIME_MAP,
    UPLOAD_DIR,
    VIDEO_EXTENSIONS,
    logger,
)
from ..files import _safe_filename, cleanup_files, save_upload, update_progress
from ..media import (
    MEDIA_JOB_TIMEOUT,
    _convert_image,
    _convert_media,
    _guess_media_type,
    _normalize_target_format,
    atempo_chain,
    ffmpeg_error,
    ffmpeg_exe,
    has_audio_stream,
    probe_sample_rate,
    speed_pitch_filter,
    strip_image_metadata,
    subprocess_kwargs,
)

router = APIRouter()

_ASS_COLOR_RE = re.compile(r"^&H[0-9A-Fa-f]{6,8}$")
_FORMAT_EXT_MAP = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
    "GIF": ".gif",
    "BMP": ".bmp",
    "TIFF": ".tiff",
    "ICO": ".ico",
}


def _detect_source_category(ext: str, mime: str) -> Optional[str]:
    """Determines media category primarily from extension, falling back to Content-Type."""
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    return MIME_MAP.get((mime or "").split(";", 1)[0].strip().lower())


def _is_conversion_compatible(src_category: str, target_format: str) -> bool:
    if src_category == "image":
        return target_format in IMAGE_EXTENSIONS
    if src_category == "video":
        return target_format in VIDEO_EXTENSIONS or target_format in AUDIO_EXTENSIONS
    if src_category == "audio":
        return target_format in AUDIO_EXTENSIONS
    return False


def _transcode_subtitle_to_utf8(sub_path: Path) -> None:
    """Ensures subtitle files (including Turkish Windows-1254 / Latin-1) are valid UTF-8 for libass."""
    raw = sub_path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1254", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            sub_path.write_text(text, encoding="utf-8")
            return
        except UnicodeDecodeError:
            continue


@router.post("/convert")
async def convert_file(
    file: UploadFile = File(...),
    target_format: str = Form(...),
    background_tasks: BackgroundTasks = None,
    x_task_id: str = Header(None),
):
    """Handles standard media file conversions."""
    update_progress(x_task_id, 20, "File uploaded, initializing conversion...")
    target_format = _normalize_target_format(target_format)
    if target_format is None:
        return JSONResponse(status_code=400, content={"success": False, "message": "Unsupported target format."})

    uid = uuid.uuid4().hex[:8]
    safe_name = _safe_filename(file.filename)
    ext = Path(safe_name).suffix.lower().lstrip(".")
    category = _detect_source_category(ext, file.content_type or "")

    if not category:
        return JSONResponse(status_code=400, content={"success": False, "message": "Unsupported file type."})
    if not _is_conversion_compatible(category, target_format):
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": f"Cannot convert {category} to '{target_format}'."},
        )

    in_ext = ext or target_format
    src_path = UPLOAD_DIR / f"conv_{uid}.{in_ext}"
    stem = Path(safe_name).stem
    out_name = f"{stem}_{uid}.{target_format}"
    out_path = DOWNLOAD_DIR / f"conv_{uid}.{target_format}"
    max_bytes = IMAGE_MAX_BYTES if category == "image" else MEDIA_MAX_BYTES

    try:
        await save_upload(file, src_path, max_bytes=max_bytes)
        update_progress(x_task_id, 50, "Converting media file...")
        if category == "image":
            await asyncio.to_thread(_convert_image, str(src_path), str(out_path), target_format)
        else:
            await asyncio.to_thread(_convert_media, str(src_path), str(out_path))

        media_type = _guess_media_type(target_format)
        update_progress(x_task_id, 90, "Packaging results...")
        if background_tasks:
            background_tasks.add_task(cleanup_files, src_path, out_path)
        else:
            cleanup_files(src_path)

        update_progress(x_task_id, 100, "Completed!")
        return FileResponse(path=str(out_path), filename=out_name, media_type=media_type)

    except HTTPException:
        cleanup_files(src_path, out_path)
        raise
    except (ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        cleanup_files(src_path, out_path)
        return JSONResponse(status_code=400, content={"success": False, "message": str(exc)})
    except Exception as exc:
        cleanup_files(src_path, out_path)
        return JSONResponse(status_code=500, content={"success": False, "message": f"Conversion error: {str(exc)}"})


@router.post("/convert-universal")
async def convert_universal(
    file: UploadFile = File(...),
    target_format: str = Form(...),
    background_tasks: BackgroundTasks = None,
    x_task_id: str = Header(None),
):
    """Handles universal format conversions across image, audio, and video types."""
    update_progress(x_task_id, 20, "File uploaded, initializing conversion...")
    target_format = _normalize_target_format(target_format)
    if target_format is None:
        return JSONResponse(status_code=400, content={"success": False, "message": "Unsupported target format."})

    uid = uuid.uuid4().hex[:8]
    safe_name = _safe_filename(file.filename)
    ext = Path(safe_name).suffix.lower().lstrip(".")
    category = _detect_source_category(ext, "")

    if not category or not _is_conversion_compatible(category, target_format):
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Unsupported universal conversion route."},
        )

    stem = Path(safe_name).stem
    out_name = f"{stem}_{uid}.{target_format}"
    src_path = UPLOAD_DIR / f"uni_{uid}.{ext}"
    out_path = DOWNLOAD_DIR / f"uni_{uid}.{target_format}"
    max_bytes = IMAGE_MAX_BYTES if category == "image" else MEDIA_MAX_BYTES

    try:
        await save_upload(file, src_path, max_bytes=max_bytes)
        update_progress(x_task_id, 50, "Converting media file...")
        if category == "image":
            await asyncio.to_thread(_convert_image, str(src_path), str(out_path), target_format)
        else:
            await asyncio.to_thread(_convert_media, str(src_path), str(out_path))

        update_progress(x_task_id, 90, "Packaging results...")
        if background_tasks:
            background_tasks.add_task(cleanup_files, src_path, out_path)
        else:
            cleanup_files(src_path)

        update_progress(x_task_id, 100, "Completed!")
        return FileResponse(
            path=str(out_path),
            filename=out_name,
            media_type=_guess_media_type(target_format),
        )

    except HTTPException:
        cleanup_files(src_path, out_path)
        raise
    except (ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        cleanup_files(src_path, out_path)
        return JSONResponse(status_code=400, content={"success": False, "message": str(exc)})
    except Exception as exc:
        cleanup_files(src_path, out_path)
        return JSONResponse(status_code=500, content={"success": False, "message": f"Conversion error: {str(exc)}"})


# ── EXIF & Metadata Inspector / Stripper ──────────────────────────
@router.post("/view-metadata")
async def view_metadata(file: UploadFile = File(...)):
    """Extracts and inspects EXIF metadata tags including GPS coordinates from an image."""
    safe_name = _safe_filename(file.filename)
    src_path = UPLOAD_DIR / f"meta_{uuid.uuid4().hex[:8]}_{safe_name}"

    def _inspect() -> dict:
        with Image.open(src_path) as image:
            exif_data = image.getexif()
            metadata = {}
            max_tags = 200
            max_val_len = 512

            def _fmt_val(v) -> str:
                if isinstance(v, bytes):
                    return f"<binary data: {len(v)} bytes>"
                s = str(v)
                return (s[:max_val_len] + "…") if len(s) > max_val_len else s

            if exif_data:
                for tag_id, value in exif_data.items():
                    if len(metadata) >= max_tags:
                        break
                    tag_name = ExifTags.TAGS.get(tag_id, str(tag_id))
                    metadata[tag_name] = _fmt_val(value)

                # Extract GPSInfo sub-IFD (Pillow 10+)
                try:
                    gps_ifd = exif_data.get_ifd(ExifTags.IFD.GPSInfo)
                    if gps_ifd:
                        for gps_id, val in gps_ifd.items():
                            if len(metadata) >= max_tags:
                                break
                            gps_tag_name = ExifTags.GPSTAGS.get(gps_id, f"GPS_{gps_id}")
                            metadata[f"GPS.{gps_tag_name}"] = _fmt_val(val)
                except Exception:
                    pass

            return {
                "filename": safe_name,
                "format": image.format,
                "size": f"{image.width}x{image.height}",
                "tag_count": len(metadata),
                "tags": metadata,
            }

    try:
        await save_upload(file, src_path, max_bytes=IMAGE_MAX_BYTES)
        result = await asyncio.to_thread(_inspect)
        return JSONResponse(result)
    except HTTPException:
        raise
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": f"Failed to read image metadata: {str(e)}"})
    finally:
        cleanup_files(src_path)


@router.post("/strip-metadata")
async def strip_metadata(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    """Completely strips EXIF, GPS, camera model, and private metadata from an image."""
    uid = uuid.uuid4().hex[:8]
    safe_name = _safe_filename(file.filename)
    src_path = UPLOAD_DIR / f"strip_src_{uid}_{safe_name}"
    dest_path = DOWNLOAD_DIR / f"clean_{uid}_{safe_name}"

    try:
        await save_upload(file, src_path, max_bytes=IMAGE_MAX_BYTES)
        fmt = await asyncio.to_thread(strip_image_metadata, src_path, dest_path)
        cleanup_files(src_path)

        out_ext = _FORMAT_EXT_MAP.get(fmt, Path(safe_name).suffix or ".png")
        out_filename = f"clean_{Path(safe_name).stem}{out_ext}"
        background_tasks.add_task(cleanup_files, dest_path)
        return FileResponse(
            dest_path,
            media_type=Image.MIME.get(fmt, _guess_media_type(out_ext)),
            filename=out_filename,
        )
    except HTTPException:
        cleanup_files(src_path, dest_path)
        raise
    except (ValueError, UnidentifiedImageError, Image.DecompressionBombError) as e:
        cleanup_files(src_path, dest_path)
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
    except Exception as e:
        cleanup_files(src_path, dest_path)
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Strip failed: {str(e)}"})


# ── Video to GIF / WebP Animation ────────────────────────────────
@router.post("/video-to-anim")
async def video_to_anim(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    start_time: str = Form("00:00:00"),
    duration: float = Form(5.0),
    fps: int = Form(15),
    width: int = Form(480),
    anim_format: str = Form("gif"),
    quality: int = Form(80),
    x_task_id: str = Header(None, alias="X-Task-ID"),
):
    """Converts a specific segment of a video to optimized animated GIF or WebP."""
    start_time = str(start_time or "").strip()
    if not re.fullmatch(r"(\d{1,2}:){0,2}\d{1,5}(\.\d{1,3})?", start_time):
        return JSONResponse(
            status_code=400,
            content={"status": "error", "message": "Start time must look like HH:MM:SS, MM:SS or seconds."},
        )
    if not math.isfinite(duration):
        return JSONResponse(status_code=400, content={"status": "error", "message": "Duration must be a valid number."})

    duration = max(0.1, min(60.0, float(duration)))
    fps = max(1, min(60, int(fps)))
    width = max(64, min(1920, int(width)))
    quality = max(1, min(100, int(quality)))

    update_progress(x_task_id, 10, "Uploading video for animation render...")
    uid = uuid.uuid4().hex[:10]
    safe_name = _safe_filename(file.filename)
    in_ext = Path(safe_name).suffix.lower().lstrip(".") or "mp4"
    out_ext = "webp" if str(anim_format).lower() == "webp" else "gif"

    # Neutral internal filenames prevent FFmpeg muxer issues with '%' or special characters.
    input_path = UPLOAD_DIR / f"anim_{uid}.{in_ext}"
    out_path = DOWNLOAD_DIR / f"anim_{uid}.{out_ext}"
    out_filename = f"{Path(safe_name).stem}_anim_{uid[:6]}.{out_ext}"

    def _render():
        try:
            update_progress(x_task_id, 40, f"Rendering high-quality animated {out_ext.upper()} via FFmpeg...")
            ffmpeg_bin = ffmpeg_exe()

            if out_ext == "gif":
                vf = f"fps={fps},scale={width}:-2:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
                cmd = [
                    ffmpeg_bin, "-hide_banner", "-y",
                    "-ss", start_time,
                    "-t", str(duration),
                    "-i", str(input_path),
                    "-vf", vf,
                    str(out_path),
                ]
            else:
                vf = f"fps={fps},scale={width}:-2:flags=lanczos"
                cmd = [
                    ffmpeg_bin, "-hide_banner", "-y",
                    "-ss", start_time,
                    "-t", str(duration),
                    "-i", str(input_path),
                    "-vf", vf,
                    "-vcodec", "libwebp",
                    "-lossless", "0",
                    "-q:v", str(quality),
                    "-loop", "0",
                    "-an",
                    str(out_path),
                ]

            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=MEDIA_JOB_TIMEOUT, **subprocess_kwargs())
            if proc.returncode != 0:
                raise ffmpeg_error(proc, "FFmpeg error")

            update_progress(x_task_id, 100, f"Rendered {out_ext.upper()} successfully!")
            return out_path
        finally:
            cleanup_files(input_path)

    try:
        await save_upload(file, input_path, max_bytes=MEDIA_MAX_BYTES)
        rendered_file = await asyncio.to_thread(_render)
        background_tasks.add_task(cleanup_files, rendered_file)
        media_type = "image/webp" if out_ext == "webp" else "image/gif"
        return FileResponse(rendered_file, media_type=media_type, filename=out_filename)
    except HTTPException:
        cleanup_files(input_path, out_path)
        raise
    except Exception as e:
        cleanup_files(input_path, out_path)
        logger.error(f"Animation conversion failed: {e}")
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})


# ── Video Hardsub Burner ──────────────────────────────────────────
_VIDEO_ENCODER_FALLBACKS = (
    ["-c:v", "libx264", "-preset", "fast", "-crf", "22"],
    ["-c:v", "libopenh264", "-b:v", "2500k"],
    ["-c:v", "mpeg4", "-q:v", "4"],
)


def _is_missing_encoder_error(stderr: str) -> bool:
    low = (stderr or "").lower()
    return (
        "unknown encoder" in low
        or "encoder 'libx264' not found" in low
        or "encoder 'libopenh264' not found" in low
        or "cannot open codec" in low
    )


def _is_subtitle_filter_error(stderr: str) -> bool:
    low = (stderr or "").lower()
    return any(
        needle in low
        for needle in (
            "no such filter: 'subtitles'",
            "error initializing filter 'subtitles'",
            "parsed_subtitles",
            "invalid data found when processing input",
            "unable to parse",
            "libass",
        )
    )


@router.post("/burn-subtitles")
async def burn_subtitles(
    background_tasks: BackgroundTasks,
    video: UploadFile = File(...),
    subtitle: UploadFile = File(...),
    font_size: int = Form(22),
    font_color: str = Form("white"),
    x_task_id: str = Header(None, alias="X-Task-ID"),
):
    """Burns SRT/VTT/ASS/SSA subtitles permanently onto video using FFmpeg (GPL and LGPL compatible)."""
    update_progress(x_task_id, 10, "Uploading video and subtitle files...")
    uid = uuid.uuid4().hex[:8]
    safe_video = _safe_filename(video.filename)
    safe_sub = _safe_filename(subtitle.filename)

    sub_ext = Path(safe_sub).suffix.lower().lstrip(".")
    if sub_ext not in ("srt", "vtt", "ass", "ssa"):
        return JSONResponse(
            status_code=400,
            content={"status": "error", "message": "Subtitle must be .srt, .vtt, .ass or .ssa"},
        )

    vid_ext = Path(safe_video).suffix.lower().lstrip(".") or "mp4"
    video_path = UPLOAD_DIR / f"v_{uid}.{vid_ext}"
    sub_name = f"sub_{uid}.{sub_ext}"
    sub_path = UPLOAD_DIR / sub_name
    out_name = f"{Path(safe_video).stem}_subbed_{uid}.mp4"
    out_path = DOWNLOAD_DIR / f"subbed_{uid}.mp4"

    color_map = {
        "white": "&H00FFFFFF",
        "yellow": "&H0000FFFF",
        "cyan": "&H00FFFF00",
        "green": "&H0000FF00",
    }
    raw_color = str(font_color or "white").strip()
    if raw_color.lower() in color_map:
        color_code = color_map[raw_color.lower()]
    elif _ASS_COLOR_RE.match(raw_color):
        color_code = raw_color.upper()
    else:
        color_code = "&H00FFFFFF"

    font_size = max(8, min(120, int(font_size)))

    def _burn():
        try:
            _transcode_subtitle_to_utf8(sub_path)
            update_progress(x_task_id, 40, "Burning subtitles into video stream...")
            style = f"FontSize={font_size},PrimaryColour={color_code},OutlineColour=&H00000000,BorderStyle=3,Outline=2"
            vf = f"subtitles={sub_name}:force_style='{style}'"
            video_has_audio = has_audio_stream(video_path)

            def _run(vcodec_args, audio_args):
                cmd = [
                    ffmpeg_exe(), "-hide_banner", "-y",
                    "-i", str(video_path.resolve()),
                    "-vf", vf,
                    *vcodec_args,
                    *audio_args,
                    "-movflags", "+faststart",
                    str(out_path.resolve()),
                ]
                return subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=MEDIA_JOB_TIMEOUT,
                    cwd=str(UPLOAD_DIR),
                    **subprocess_kwargs(),
                )

            initial_audio = ["-c:a", "copy"] if video_has_audio else ["-an"]
            last_proc = None

            for idx, vcodec_args in enumerate(_VIDEO_ENCODER_FALLBACKS):
                proc = _run(vcodec_args, initial_audio)
                last_proc = proc
                if proc.returncode == 0:
                    break

                # If encoder itself is unavailable (e.g. LGPL FFmpeg without libx264), try next encoder.
                if _is_missing_encoder_error(proc.stderr) and idx < len(_VIDEO_ENCODER_FALLBACKS) - 1:
                    logger.info(f"Video encoder {vcodec_args[1]} unavailable, trying fallback encoder...")
                    continue

                # If subtitle filter syntax failed, do not waste time re-encoding audio.
                if _is_subtitle_filter_error(proc.stderr):
                    break

                # Otherwise, source audio codec may not fit in MP4 (e.g. Vorbis/Opus): retry with AAC.
                if video_has_audio:
                    proc = _run(vcodec_args, ["-c:a", "aac", "-b:a", "192k"])
                    last_proc = proc
                    if proc.returncode == 0:
                        break
                    if _is_missing_encoder_error(proc.stderr) and idx < len(_VIDEO_ENCODER_FALLBACKS) - 1:
                        continue
                break

            if last_proc is None or last_proc.returncode != 0:
                raise ffmpeg_error(last_proc, "Subtitle burn error")

            update_progress(x_task_id, 100, "Subtitles burned successfully!")
            return out_path
        finally:
            cleanup_files(video_path, sub_path)

    try:
        await save_upload(video, video_path, max_bytes=MEDIA_MAX_BYTES)
        await save_upload(subtitle, sub_path, max_bytes=16 * 1024 * 1024)
        res_file = await asyncio.to_thread(_burn)
        background_tasks.add_task(cleanup_files, res_file)
        return FileResponse(res_file, media_type="video/mp4", filename=out_name)
    except HTTPException:
        cleanup_files(video_path, sub_path, out_path)
        raise
    except Exception as e:
        cleanup_files(video_path, sub_path, out_path)
        logger.error(f"Subtitle burn failed: {e}")
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})


# ── Audio Speed, Pitch & Effects Engine (Slowed+Reverb / Nightcore) ─
@router.post("/audio-effects")
async def audio_effects(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    preset: str = Form("custom"),
    tempo: float = Form(1.0),
    pitch: float = Form(1.0),
    reverb: Optional[str] = Form(None),
    add_reverb: bool = Form(False),
    x_task_id: str = Header(None, alias="X-Task-ID"),
):
    """Applies speed, pitch, nightcore, and slowed+reverb effects to audio."""
    if not (math.isfinite(tempo) and math.isfinite(pitch)):
        return JSONResponse(status_code=400, content={"status": "error", "message": "Tempo and pitch must be finite numbers."})

    update_progress(x_task_id, 10, "Uploading audio for effects processing...")
    safe_name = _safe_filename(file.filename)
    uid = uuid.uuid4().hex[:8]
    in_ext = Path(safe_name).suffix.lower().lstrip(".") or "mp3"
    input_path = UPLOAD_DIR / f"fx_{uid}.{in_ext}"
    out_name = f"{Path(safe_name).stem}_fx_{uid}.mp3"
    out_path = DOWNLOAD_DIR / f"fx_{uid}.mp3"

    enable_reverb = add_reverb or (str(reverb).lower() in ("true", "1", "yes"))

    def _apply_fx():
        try:
            update_progress(x_task_id, 40, "Applying audio effects filter chain...")
            ffmpeg_bin = ffmpeg_exe()

            # Use the real input sample rate (48 kHz is common) instead of assuming 44.1 kHz.
            sr = probe_sample_rate(input_path)
            reverb_filter = "aecho=0.8:0.88:60:0.4"
            filters = []
            if preset == "slowed_reverb":
                filters += [atempo_chain(0.85), reverb_filter]
            elif preset == "nightcore":
                filters.append(speed_pitch_filter(sr, 1.25, 1.25))
            elif preset == "speed_1_5x":
                filters.append(atempo_chain(1.5))
            elif preset == "slow_0_75x":
                filters.append(atempo_chain(0.75))
            else:
                clamped_tempo = max(0.5, min(2.0, float(tempo)))
                clamped_pitch = max(0.5, min(2.0, float(pitch)))
                filters.append(speed_pitch_filter(sr, clamped_tempo, clamped_pitch))
                if enable_reverb:
                    filters.append(reverb_filter)

            af = ",".join(filters) if filters else "atempo=1.0"

            cmd = [
                ffmpeg_bin, "-hide_banner", "-y",
                "-i", str(input_path),
                "-vn",
                "-af", af,
                "-q:a", "2",
                str(out_path),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=MEDIA_JOB_TIMEOUT, **subprocess_kwargs())
            if proc.returncode != 0:
                raise ffmpeg_error(proc, "Audio effect error")

            update_progress(x_task_id, 100, "Audio effects rendered successfully!")
            return out_path
        finally:
            cleanup_files(input_path)

    try:
        await save_upload(file, input_path, max_bytes=MEDIA_MAX_BYTES)
        rendered = await asyncio.to_thread(_apply_fx)
        background_tasks.add_task(cleanup_files, rendered)
        return FileResponse(rendered, media_type="audio/mpeg", filename=out_name)
    except HTTPException:
        cleanup_files(input_path, out_path)
        raise
    except ValueError as e:
        cleanup_files(input_path, out_path)
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
    except Exception as e:
        cleanup_files(input_path, out_path)
        logger.error(f"Audio effects failed: {e}")
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})


# ── AI & Spectral Noise Suppressor ─────────────────────────────────
@router.post("/clean-audio-noise")
async def clean_audio_noise(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    noise_preset: Optional[str] = Form("medium"),
    noise_reduction_db: Optional[float] = Form(None),
    voice_focus: Optional[str] = Form(None),
    x_task_id: str = Header(None, alias="X-Task-ID"),
):
    """Removes background hum, fan noise, and hiss using Adaptive FFT De-Noise."""
    if noise_reduction_db is not None and not math.isfinite(noise_reduction_db):
        return JSONResponse(
            status_code=400,
            content={"status": "error", "message": "noise_reduction_db must be a finite number."},
        )

    update_progress(x_task_id, 10, "Uploading media for noise reduction...")
    safe_name = _safe_filename(file.filename)
    uid = uuid.uuid4().hex[:8]
    ext = Path(safe_name).suffix.lower().lstrip(".")
    is_video = ext in VIDEO_EXTENSIONS
    in_ext = ext or "mp3"
    out_ext = ext if is_video else "mp3"
    input_path = UPLOAD_DIR / f"dn_{uid}.{in_ext}"
    out_name = f"{Path(safe_name).stem}_clean_{uid}.{out_ext}"
    out_path = DOWNLOAD_DIR / f"dn_{uid}.{out_ext}"

    # Calculate afftdn filter string using noise reduction amount `nr=` (0.01..97 dB)
    is_voice_focus = str(voice_focus).lower() in ("true", "1", "yes")
    if noise_reduction_db is not None:
        nr_val = max(0.01, min(97.0, abs(float(noise_reduction_db))))
        denoise_filter = f"afftdn=nr={nr_val:g}:nf=-25:tn=1"
    else:
        preset_filters = {
            "light": "afftdn=nr=8:nf=-25:tn=1",
            "medium": "afftdn=nr=14:nf=-25:tn=1",
            "heavy": "afftdn=nr=24:nf=-25:tn=1",
            "voice_focus": "highpass=f=85,lowpass=f=3800,afftdn=nr=14:nf=-25:tn=1",
        }
        denoise_filter = preset_filters.get(str(noise_preset).lower(), "afftdn=nr=14:nf=-25:tn=1")

    if is_voice_focus and "highpass" not in denoise_filter:
        af = f"highpass=f=85,lowpass=f=3800,{denoise_filter}"
    else:
        af = denoise_filter

    def _denoise():
        try:
            update_progress(x_task_id, 40, "Processing audio with FFT noise suppressor...")
            if is_video and not has_audio_stream(input_path):
                raise ValueError("This video file has no audio stream to denoise.")

            ffmpeg_bin = ffmpeg_exe()
            if is_video:
                # Pick an audio codec the output container can hold (WebM: Opus only).
                audio_codec = {
                    "webm": ["libopus", "-b:a", "160k"],
                    "wmv": ["wmav2", "-b:a", "192k"],
                }.get(out_ext, ["aac", "-b:a", "192k"])
                extra = ["-movflags", "+faststart"] if out_ext == "mp4" else []
                cmd = [
                    ffmpeg_bin, "-hide_banner", "-y",
                    "-i", str(input_path),
                    "-map", "0:v?", "-map", "0:a",
                    "-c:v", "copy",
                    "-af", af,
                    "-c:a", *audio_codec,
                    *extra,
                    str(out_path),
                ]
            else:
                cmd = [
                    ffmpeg_bin, "-hide_banner", "-y",
                    "-i", str(input_path),
                    "-vn",
                    "-af", af,
                    "-q:a", "2",
                    str(out_path),
                ]

            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=MEDIA_JOB_TIMEOUT, **subprocess_kwargs())
            if proc.returncode != 0:
                raise ffmpeg_error(proc, "Denoise error")

            update_progress(x_task_id, 100, "Audio noise cleaned successfully!")
            return out_path
        finally:
            cleanup_files(input_path)

    try:
        await save_upload(file, input_path, max_bytes=MEDIA_MAX_BYTES)
        cleaned = await asyncio.to_thread(_denoise)
        background_tasks.add_task(cleanup_files, cleaned)
        media_type = _guess_media_type(out_ext)
        return FileResponse(cleaned, media_type=media_type, filename=out_name)
    except HTTPException:
        cleanup_files(input_path, out_path)
        raise
    except ValueError as e:
        cleanup_files(input_path, out_path)
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
    except Exception as e:
        cleanup_files(input_path, out_path)
        logger.error(f"Denoising failed: {e}")
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})
