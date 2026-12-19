"""PDF toolkit and AES vault endpoints."""

import asyncio
import uuid
import zipfile
from pathlib import Path
from typing import List, Optional

import pyAesCrypt
from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Header, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from ..config import DOC_MAX_BYTES, DOWNLOAD_DIR, UPLOAD_DIR
from ..files import _safe_arcname, _safe_filename, cleanup_files, save_upload, update_progress
from ..media import _guess_media_type, parse_page_ranges

router = APIRouter()

MAX_DOCUMENT_FILES = 50
MAX_PDF_PAGES = 2000


def _dedupe_arcname(arcname: str, seen_lower: set[str]) -> str:
    """Ensures unique archive member paths (appending _1, _2, ... on collision)."""
    if arcname.lower() not in seen_lower:
        seen_lower.add(arcname.lower())
        return arcname
    p = Path(arcname)
    parent = "" if str(p.parent) == "." else f"{p.parent.as_posix()}/"
    stem, suffix = p.stem, p.suffix
    idx = 1
    while True:
        cand = f"{parent}{stem}_{idx}{suffix}"
        if cand.lower() not in seen_lower:
            seen_lower.add(cand.lower())
            return cand
        idx += 1


@router.post("/encrypt-file")
async def encrypt_file(
    files: List[UploadFile] = File(...),
    password: str = Form(""),
    background_tasks: BackgroundTasks = None,
    x_task_id: str = Header(None),
):
    """Encrypts files or archives them into a secure AES-256 encrypted payload."""
    if not files:
        return JSONResponse(status_code=400, content={"success": False, "message": "No files provided."})
    if len(files) > MAX_DOCUMENT_FILES:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": f"Too many files (maximum {MAX_DOCUMENT_FILES})."},
        )
    if not password:
        return JSONResponse(status_code=400, content={"success": False, "message": "Password must not be empty."})

    update_progress(x_task_id, 20, "Processing and Encrypting data...")
    uid = uuid.uuid4().hex[:8]
    src_path: Optional[Path] = None
    out_path: Optional[Path] = None

    try:
        if len(files) == 1:
            file = files[0]
            safe_name = _safe_filename(file.filename)
            src_path = UPLOAD_DIR / f"enc_{uid}_{safe_name}"
            await save_upload(file, src_path, max_bytes=DOC_MAX_BYTES)
            out_name = f"{safe_name}.enc"
        else:
            safe_name = "vault_archive.zip"
            src_path = UPLOAD_DIR / f"enc_{uid}_{safe_name}"
            update_progress(x_task_id, 30, "Converting folder/multi-files to zip...")

            def _build_zip():
                seen_lower: set[str] = set()
                total_written = 0
                with zipfile.ZipFile(src_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    for f in files:
                        f.file.seek(0)
                        arc = _dedupe_arcname(_safe_arcname(f.filename), seen_lower)
                        with zf.open(arc, "w") as dst:
                            while True:
                                chunk = f.file.read(1024 * 1024)
                                if not chunk:
                                    break
                                total_written += len(chunk)
                                if total_written > DOC_MAX_BYTES:
                                    raise HTTPException(
                                        status_code=413,
                                        detail=f"Total archive size exceeds maximum allowed ({DOC_MAX_BYTES // (1024 * 1024)} MB).",
                                    )
                                dst.write(chunk)

            await asyncio.to_thread(_build_zip)
            out_name = f"{safe_name}.enc"

        # Unique on disk; the user still downloads `out_name`.
        out_path = DOWNLOAD_DIR / f"{uid}_{out_name}"

        update_progress(x_task_id, 50, "Encrypting file (This may take a while)...")
        buffer_size = 64 * 1024

        def do_encrypt():
            pyAesCrypt.encryptFile(str(src_path), str(out_path), password, buffer_size)

        await asyncio.to_thread(do_encrypt)

        update_progress(x_task_id, 90, "Packaging results...")
        if background_tasks:
            background_tasks.add_task(cleanup_files, src_path, out_path)
        else:
            cleanup_files(src_path)

        update_progress(x_task_id, 100, "Completed!")
        return FileResponse(
            path=str(out_path),
            filename=out_name,
            media_type="application/octet-stream",
        )
    except HTTPException:
        cleanup_files(src_path, out_path)
        raise
    except Exception as exc:
        cleanup_files(src_path, out_path)
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": f"Encryption error: {str(exc)}"},
        )


@router.post("/decrypt-file")
async def decrypt_file(
    file: UploadFile = File(...),
    password: str = Form(""),
    background_tasks: BackgroundTasks = None,
    x_task_id: str = Header(None),
):
    """Decrypts an AES-256 encrypted payload and restores original files."""
    if not password:
        return JSONResponse(status_code=400, content={"success": False, "message": "Password must not be empty."})

    update_progress(x_task_id, 20, "File uploaded, initializing decryption...")
    uid = uuid.uuid4().hex[:8]
    safe_name = _safe_filename(file.filename)
    src_path = UPLOAD_DIR / f"dec_{uid}_{safe_name}"

    if safe_name.lower().endswith(".enc"):
        out_name = safe_name[:-4] or f"decrypted_{uid}"
    else:
        out_name = f"decrypted_{safe_name}"

    out_path = DOWNLOAD_DIR / f"{uid}_{out_name}"

    try:
        await save_upload(file, src_path, max_bytes=DOC_MAX_BYTES)
        update_progress(x_task_id, 50, "Decrypting (This may take a while)...")
        buffer_size = 64 * 1024

        def do_decrypt():
            pyAesCrypt.decryptFile(str(src_path), str(out_path), password, buffer_size)

        await asyncio.to_thread(do_decrypt)

        update_progress(x_task_id, 90, "Packaging results...")
        if background_tasks:
            background_tasks.add_task(cleanup_files, src_path, out_path)
        else:
            cleanup_files(src_path)

        update_progress(x_task_id, 100, "Completed!")
        ext = Path(out_name).suffix.lower().lstrip(".")
        media_type = _guess_media_type(ext)

        return FileResponse(
            path=str(out_path),
            filename=out_name,
            media_type=media_type,
        )
    except HTTPException:
        cleanup_files(src_path, out_path)
        raise
    except ValueError:
        cleanup_files(src_path, out_path)
        raise HTTPException(status_code=400, detail="Incorrect password or corrupted file!")
    except Exception as exc:
        cleanup_files(src_path, out_path)
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": f"Decryption failed: {str(exc)}"},
        )


# ── PDF Swiss Army Toolkit ─────────────────────────────────────────
@router.post("/pdf-merge")
async def pdf_merge(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    x_task_id: str = Header(None, alias="X-Task-ID"),
):
    """Merges multiple PDF files in order into a single unified document."""
    if not files:
        return JSONResponse(status_code=400, content={"status": "error", "message": "No PDF files provided."})
    if len(files) > MAX_DOCUMENT_FILES:
        return JSONResponse(
            status_code=400,
            content={"status": "error", "message": f"Too many PDF files (maximum {MAX_DOCUMENT_FILES})."},
        )

    update_progress(x_task_id, 20, "Uploading PDF files for merge...")
    import pypdf
    from pypdf.errors import FileNotDecryptedError, PdfReadError

    uid = uuid.uuid4().hex[:8]
    out_name = f"merged_document_{uid}.pdf"
    out_path = DOWNLOAD_DIR / out_name
    saved_paths: list[Path] = []

    def _do_merge():
        try:
            update_progress(x_task_id, 50, "Merging PDF pages...")
            total_pages = 0
            merger = pypdf.PdfWriter()
            try:
                for sp in saved_paths:
                    with open(sp, "rb") as fh:
                        reader = pypdf.PdfReader(fh)
                        if reader.is_encrypted:
                            raise ValueError(f"Encrypted PDF cannot be merged: {sp.name}")
                        page_count = len(reader.pages)
                        total_pages += page_count
                        if total_pages > MAX_PDF_PAGES:
                            raise ValueError(f"Combined PDF exceeds maximum page limit ({MAX_PDF_PAGES} pages).")
                        for page in reader.pages:
                            merger.add_page(page)
                with open(out_path, "wb") as out_buf:
                    merger.write(out_buf)
            finally:
                merger.close()
            update_progress(x_task_id, 100, "PDFs merged successfully!")
            return out_path
        finally:
            cleanup_files(*saved_paths)

    try:
        for idx, f in enumerate(files):
            p = UPLOAD_DIR / f"pdf_{uid}_{idx}_{_safe_filename(f.filename)}"
            await save_upload(f, p, max_bytes=DOC_MAX_BYTES)
            saved_paths.append(p)

        merged_file = await asyncio.to_thread(_do_merge)
        background_tasks.add_task(cleanup_files, merged_file)
        return FileResponse(merged_file, media_type="application/pdf", filename=out_name)
    except HTTPException:
        cleanup_files(*saved_paths, out_path)
        raise
    except (ValueError, PdfReadError, FileNotDecryptedError) as e:
        cleanup_files(*saved_paths, out_path)
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
    except Exception as e:
        cleanup_files(*saved_paths, out_path)
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Merge failed: {str(e)}"})


@router.post("/pdf-split")
async def pdf_split(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    page_range: Optional[str] = Form(None),
    page_ranges: Optional[str] = Form(None),
    x_task_id: str = Header(None, alias="X-Task-ID"),
):
    """Extracts specified page ranges from a PDF."""
    target_range = page_ranges or page_range or "1-1"
    update_progress(x_task_id, 20, "Uploading PDF for extraction...")
    import pypdf
    from pypdf.errors import FileNotDecryptedError, PdfReadError

    uid = uuid.uuid4().hex[:8]
    safe_name = _safe_filename(file.filename)
    src_path = UPLOAD_DIR / f"split_{uid}_{safe_name}"
    out_name = f"{Path(safe_name).stem}_pages_{uid}.pdf"
    out_path = DOWNLOAD_DIR / out_name

    def _do_split():
        try:
            update_progress(x_task_id, 50, f"Extracting pages ({target_range})...")
            writer = pypdf.PdfWriter()
            try:
                with open(src_path, "rb") as fh:
                    reader = pypdf.PdfReader(fh)
                    if reader.is_encrypted:
                        raise ValueError("Encrypted PDF cannot be split.")
                    total_pages = len(reader.pages)
                    if total_pages > MAX_PDF_PAGES:
                        raise ValueError(f"PDF exceeds maximum page limit ({MAX_PDF_PAGES} pages).")
                    for page_idx in parse_page_ranges(target_range, total_pages):
                        writer.add_page(reader.pages[page_idx])
                with open(out_path, "wb") as out_buf:
                    writer.write(out_buf)
            finally:
                writer.close()

            update_progress(x_task_id, 100, "Pages extracted successfully!")
            return out_path
        finally:
            cleanup_files(src_path)

    try:
        await save_upload(file, src_path, max_bytes=DOC_MAX_BYTES)
        split_file = await asyncio.to_thread(_do_split)
        background_tasks.add_task(cleanup_files, split_file)
        return FileResponse(split_file, media_type="application/pdf", filename=out_name)
    except HTTPException:
        cleanup_files(src_path, out_path)
        raise
    except (ValueError, PdfReadError, FileNotDecryptedError) as e:
        cleanup_files(src_path, out_path)
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
    except Exception as e:
        cleanup_files(src_path, out_path)
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Split failed: {str(e)}"})


@router.post("/pdf-extract-text")
async def pdf_extract_text(
    file: UploadFile = File(...),
    x_task_id: str = Header(None, alias="X-Task-ID"),
):
    """Extracts all readable text content from a PDF file."""
    update_progress(x_task_id, 20, "Uploading PDF for text extraction...")
    import pypdf
    from pypdf.errors import FileNotDecryptedError, PdfReadError

    uid = uuid.uuid4().hex[:8]
    safe_name = _safe_filename(file.filename)
    src_path = UPLOAD_DIR / f"txt_{uid}_{safe_name}"

    def _do_extract():
        try:
            update_progress(x_task_id, 50, "Extracting text content...")
            with open(src_path, "rb") as fh:
                reader = pypdf.PdfReader(fh)
                if reader.is_encrypted:
                    raise ValueError("Encrypted PDF cannot be read.")
                total_pages = len(reader.pages)
                if total_pages > MAX_PDF_PAGES:
                    raise ValueError(f"PDF exceeds maximum page limit ({MAX_PDF_PAGES} pages).")
                full_text = []
                for i, page in enumerate(reader.pages, start=1):
                    txt = page.extract_text() or ""
                    full_text.append(f"--- PAGE {i} ---\n{txt.strip()}\n")

            update_progress(x_task_id, 100, "Text extracted successfully!")
            return {
                "success": True,
                "text": "\n".join(full_text),
                "pages": total_pages,
            }
        finally:
            cleanup_files(src_path)

    try:
        await save_upload(file, src_path, max_bytes=DOC_MAX_BYTES)
        res = await asyncio.to_thread(_do_extract)
        return JSONResponse(content=res)
    except HTTPException:
        cleanup_files(src_path)
        raise
    except (ValueError, PdfReadError, FileNotDecryptedError) as e:
        cleanup_files(src_path)
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
    except Exception as e:
        cleanup_files(src_path)
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Extract failed: {str(e)}"})
