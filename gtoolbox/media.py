"""ffmpeg / Pillow helpers used by the media tools."""

import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError

from .config import ALL_TARGET_FORMATS, BASE_DIR, logger


# Strict pixel limit to defend against decompression / pixel bombs (~50 MP).
Image.MAX_IMAGE_PIXELS = 50_000_000

MAX_ANIM_FRAMES = 500
MAX_ANIM_TOTAL_PIXELS = 250_000_000


def subprocess_kwargs() -> dict:
    """Platform-safe subprocess kwargs (suppresses console flashes on Windows)."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def _find_ffmpeg() -> Optional[str]:
    """Locates the ffmpeg executable in the system PATH or known local directories."""
    ffmpeg_in_path = shutil.which("ffmpeg")
    if ffmpeg_in_path:
        return str(Path(ffmpeg_in_path).parent)

    known_locations = [
        BASE_DIR / "ffmpeg",
        BASE_DIR / "ffmpeg" / "ffmpeg",
        BASE_DIR / "bin" / "ffmpeg",
        BASE_DIR / "ffmpeg.exe",
        BASE_DIR / "ffmpeg" / "ffmpeg.exe",
        BASE_DIR / "bin" / "ffmpeg.exe",
    ]
    if sys.platform == "win32":
        known_locations.extend([
            Path(r"C:\Program Files\ShareX\ffmpeg.exe"),
            Path(r"C:\Program Files (x86)\ShareX\ffmpeg.exe"),
        ])

    for loc in known_locations:
        if loc.is_file():
            return str(loc.parent)

    return None


FFMPEG_DIR = _find_ffmpeg()


if FFMPEG_DIR:
    path_parts = os.environ.get("PATH", "").split(os.pathsep) if os.environ.get("PATH") else []
    if FFMPEG_DIR not in path_parts:
        os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")
    logger.info(f"✅ ffmpeg found and added to PATH: {FFMPEG_DIR}")
else:
    logger.warning(
        "⚠️ ffmpeg not found! Video download (merge/convert) may not work. "
        "Place ffmpeg in the project directory or add it to PATH."
    )


def _normalize_target_format(raw: str) -> Optional[str]:
    """Returns a whitelisted lowercase extension, or None if not supported."""
    fmt = str(raw or "").strip().lower().lstrip(".")
    return fmt if fmt in ALL_TARGET_FORMATS else None


def ffmpeg_exe(tool: str = "ffmpeg") -> str:
    """Path to ffmpeg/ffprobe: the detected FFMPEG_DIR first, then PATH."""
    if FFMPEG_DIR:
        found = shutil.which(tool, path=FFMPEG_DIR)
        if found:
            return found
    return shutil.which(tool) or tool


# Long media jobs: generous limit so real-world files are not killed mid-way.
MEDIA_JOB_TIMEOUT = 3 * 3600


def ffmpeg_error(proc, label: str) -> RuntimeError:
    """Short, useful error from an ffmpeg run (drops the version banner)."""
    lines = [line for line in (proc.stderr or proc.stdout or "").splitlines() if line.strip()]
    return RuntimeError(f"{label}: " + " | ".join(lines[-4:]) if lines else f"{label} (exit {proc.returncode})")


def probe_sample_rate(path, default: int = 44100) -> int:
    """Returns the first audio stream's sample rate (ffprobe), or `default`."""
    try:
        res = subprocess.run(
            [
                ffmpeg_exe("ffprobe"), "-v", "error", "-select_streams", "a:0",
                "-show_entries", "stream=sample_rate", "-of", "csv=p=0", str(path),
            ],
            capture_output=True, text=True, timeout=60, **subprocess_kwargs(),
        )
        lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        if lines:
            rate = int(lines[0])
            if rate > 0:
                return rate
    except Exception:
        pass
    return default


def has_audio_stream(path) -> bool:
    """Returns True if `path` contains at least one audio stream (defaults to True if ffprobe is unavailable)."""
    ffprobe_bin = ffmpeg_exe("ffprobe")
    if not shutil.which(ffprobe_bin) and not Path(ffprobe_bin).is_file():
        return True
    try:
        res = subprocess.run(
            [
                ffprobe_bin, "-v", "error", "-select_streams", "a",
                "-show_entries", "stream=index", "-of", "csv=p=0", str(path),
            ],
            capture_output=True, text=True, timeout=60, **subprocess_kwargs(),
        )
        if res.returncode != 0:
            return True
        return bool(res.stdout.strip())
    except Exception:
        return True


def atempo_chain(factor: float) -> str:
    """atempo only accepts 0.5-2.0 per instance; chain instances for other factors."""
    val = float(factor)
    if not math.isfinite(val) or val <= 0:
        raise ValueError("Tempo factor must be a positive finite number.")
    val = max(0.125, min(8.0, val))
    parts = []
    while val > 2.0:
        parts.append("atempo=2.0")
        val /= 2.0
    while val < 0.5:
        parts.append("atempo=0.5")
        val /= 0.5
    parts.append(f"atempo={val:.6f}")
    return ",".join(parts)


def speed_pitch_filter(sample_rate: int, tempo: float, pitch: float) -> str:
    """ffmpeg filter giving playback speed `tempo` and pitch factor `pitch`.

    asetrate scales speed *and* pitch by `pitch`; atempo then corrects the speed
    to `tempo`; aresample restores the original sample rate.
    """
    tempo_f = float(tempo)
    pitch_f = float(pitch)
    if not (math.isfinite(tempo_f) and tempo_f > 0):
        raise ValueError("Tempo must be a positive finite number.")
    if not (math.isfinite(pitch_f) and pitch_f > 0):
        raise ValueError("Pitch must be a positive finite number.")
    if not isinstance(sample_rate, int) or sample_rate <= 0:
        raise ValueError("Sample rate must be a positive integer.")

    if abs(pitch_f - 1.0) < 1e-3:
        return atempo_chain(tempo_f)
    new_rate = max(1000, int(round(sample_rate * pitch_f)))
    return f"asetrate={new_rate},aresample={sample_rate},{atempo_chain(tempo_f / pitch_f)}"


def parse_page_ranges(spec: str, total_pages: int) -> list:
    """Parses "1-3, 5, 8-" (open-ended allowed) into sorted 0-based page indexes.

    Raises ValueError with a user-facing message on malformed input.
    """
    if total_pages <= 0:
        raise ValueError("Document has no pages.")
    pages = set()
    for raw in str(spec or "").split(","):
        part = raw.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", part)
        if m:
            if not m.group(1) and not m.group(2):
                raise ValueError(f"Invalid page range: '{part}'")
            start = int(m.group(1)) if m.group(1) else 1
            end = int(m.group(2)) if m.group(2) else total_pages
            if start < 1 or end < 1:
                raise ValueError(f"Page numbers must be >= 1: '{part}'")
            if start > end:
                start, end = end, start
        elif part.isascii() and part.isdigit():
            val = int(part)
            if val < 1 or val > total_pages:
                raise ValueError(f"Page {val} is out of range (1-{total_pages}).")
            start = end = val
        else:
            raise ValueError(f"Invalid page range: '{part}'")
        start, end = max(1, start), min(total_pages, end)
        pages.update(range(start - 1, end))
    if not pages:
        raise ValueError(f"No valid pages selected (document has {total_pages} pages).")
    return sorted(pages)


def _convert_image(src: str, dst: str, fmt: str) -> None:
    """Converts image formats using Pillow safely handling all color modes and closing handles."""
    with Image.open(src) as raw_img:
        try:
            img = ImageOps.exif_transpose(raw_img)
        except Exception:
            img = raw_img.copy()

        fmt_lower = fmt.lower()
        if fmt_lower in ("jpg", "jpeg", "bmp"):
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
        elif fmt_lower == "ico":
            if img.mode in ("RGBA", "P", "LA"):
                img = img.convert("RGBA")
            else:
                img = img.convert("RGB")
            img.thumbnail((256, 256), Image.LANCZOS)
        elif fmt_lower in ("png", "webp"):
            if img.mode == "CMYK":
                img = img.convert("RGB")

        pillow_fmt = {
            "jpg": "JPEG",
            "jpeg": "JPEG",
            "tif": "TIFF",
            "tiff": "TIFF",
        }.get(fmt_lower, fmt_lower.upper())

        img.save(dst, format=pillow_fmt)


def _convert_media(src: str, dst: str) -> None:
    """Converts video and audio media formats via direct ffmpeg subprocess with timeout."""
    cmd = [ffmpeg_exe(), "-hide_banner", "-y", "-i", str(src), str(dst)]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=MEDIA_JOB_TIMEOUT,
        **subprocess_kwargs(),
    )
    if proc.returncode != 0:
        err = ffmpeg_error(proc, "FFmpeg conversion failed")
        logger.error(str(err))
        raise err


def _guess_media_type(ext: str) -> str:
    """Guesses MIME type based on file extension."""
    key = str(ext or "").lower().lstrip(".")
    mapping = {
        "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
        "webp": "image/webp", "bmp": "image/bmp", "gif": "image/gif",
        "tiff": "image/tiff", "tif": "image/tiff", "ico": "image/x-icon",
        "svg": "image/svg+xml",
        "mp4": "video/mp4", "avi": "video/x-msvideo", "mkv": "video/x-matroska",
        "mov": "video/quicktime", "webm": "video/webm", "flv": "video/x-flv",
        "wmv": "video/x-ms-wmv",
        "mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg",
        "flac": "audio/flac", "aac": "audio/aac", "m4a": "audio/mp4",
        "wma": "audio/x-ms-wma",
        "pdf": "application/pdf", "zip": "application/zip",
        "txt": "text/plain", "json": "application/json", "csv": "text/csv",
        "srt": "text/plain", "vtt": "text/vtt",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
    return mapping.get(key, "application/octet-stream")


def format_timestamp(seconds: float) -> str:
    """Formats float seconds into SRT timestamp HH:MM:SS,mmm."""
    total_ms = max(0, int(round(float(seconds) * 1000)))  # round once, then split
    hrs, rem = divmod(total_ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, msecs = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{msecs:03d}"


# Image.info keys that carry no identifying data and are needed to reproduce the
# image faithfully (palette transparency, animation timing, colour profile).
_SAFE_INFO_KEYS = {"transparency", "duration", "loop", "background", "disposal", "dpi", "icc_profile"}
_WRITABLE_STRIP_FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "ICO"}


def _safe_info(info: dict) -> dict:
    return {k: v for k, v in info.items() if k in _SAFE_INFO_KEYS}


def strip_image_metadata(src, dest: Path) -> str:
    """Removes EXIF/GPS/XMP/IPTC/comments/text chunks; returns the Pillow format used.

    Preserves pixels, palette, transparency, animation frames and ICC profile.
    JPEGs are re-saved with their original quantisation tables (quality="keep")
    whenever no rotation is needed, so there is no generational quality loss.
    """
    try:
        img_ctx = Image.open(src)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as e:
        raise ValueError(f"Unsupported or invalid image file: {e}") from e

    with img_ctx as image:
        fmt = (image.format or "PNG").upper()
        if fmt == "MPO":  # iPhone/camera JPEGs with an embedded preview
            fmt = "JPEG"
        if fmt not in _WRITABLE_STRIP_FORMATS:
            raise ValueError(f"Image format '{fmt}' cannot be metadata-stripped directly.")

        n_frames = getattr(image, "n_frames", 1)

        if n_frames > 1 and fmt in ("GIF", "WEBP", "PNG"):
            if n_frames > MAX_ANIM_FRAMES:
                raise ValueError(f"Animated image has too many frames ({n_frames} > {MAX_ANIM_FRAMES}).")
            est_pixels = image.width * image.height * n_frames
            if est_pixels > MAX_ANIM_TOTAL_PIXELS:
                raise ValueError("Animated image exceeds maximum total pixel budget.")

            frames, durations = [], []
            total_pixels = 0
            for frame in ImageSequence.Iterator(image):
                if len(frames) >= MAX_ANIM_FRAMES:
                    raise ValueError(f"Animated image exceeds {MAX_ANIM_FRAMES} frames.")
                total_pixels += frame.width * frame.height
                if total_pixels > MAX_ANIM_TOTAL_PIXELS:
                    raise ValueError("Animated image exceeds maximum total pixel budget.")
                durations.append(frame.info.get("duration", 100))
                f = frame.copy()
                f.info = _safe_info(frame.info)
                frames.append(f)

            if not frames:
                raise ValueError("Image contains no decodable frames.")

            kwargs = {
                "save_all": True,
                "append_images": frames[1:],
                "duration": durations,
                "loop": image.info.get("loop", 0),
            }
            if fmt == "WEBP":
                kwargs["lossless"] = True
            frames[0].save(dest, format=fmt, **kwargs)
            return fmt

        orientation = image.getexif().get(0x0112, 1)
        icc = image.info.get("icc_profile")

        if fmt == "JPEG" and orientation in (1, None):
            image.info = _safe_info(image.info)
            save_kw = {"icc_profile": icc} if icc else {}
            try:
                image.save(dest, format="JPEG", quality="keep", **save_kw)
                return fmt
            except ValueError:
                # Some non-standard/progressive JPEGs do not expose quantization tables for quality="keep".
                clean_fallback = image.convert("RGB") if image.mode not in ("RGB", "L", "CMYK") else image.copy()
                clean_fallback.info = _safe_info(image.info)
                clean_fallback.save(dest, format="JPEG", quality=95, subsampling=0, **save_kw)
                return fmt

        clean = ImageOps.exif_transpose(image)  # bake the orientation into the pixels
        clean.info = _safe_info(image.info)
        kwargs = {"icc_profile": icc} if icc else {}
        if fmt == "JPEG":
            if clean.mode not in ("RGB", "L", "CMYK"):
                clean = clean.convert("RGB")
            kwargs.update(quality=95, subsampling=0)
        elif fmt == "WEBP":
            kwargs["lossless"] = True
        clean.save(dest, format=fmt, **kwargs)
        return fmt
