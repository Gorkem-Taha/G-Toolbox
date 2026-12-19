"""Route coverage tests for video, system, AI, and update endpoints."""
import hashlib
import io
import os
import time

from PIL import Image

import gtoolbox.ai as gt_ai
import gtoolbox.config as gt_config
import gtoolbox.downloads as gt_downloads
import gtoolbox.files as gt_files
import gtoolbox.routers.ai as gt_routers_ai
import gtoolbox.routers.system as gt_routers_system
import gtoolbox.routers.video as gt_routers_video
import gtoolbox.security as gt_security
import gtoolbox.updates as gt_updates


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 120, 240)).save(buf, "PNG")
    return buf.getvalue()


# ── video.py routes ──────────────────────────────────────────────

def test_fetch_video_info_rejects_ssrf(local_client):
    for bad in ("http://127.0.0.1:8000/secret", "file:///etc/passwd", "ytsearch5:cats"):
        r = local_client.post("/fetch-video-info", json={"url": bad})
        assert r.status_code == 400, (bad, r.text)
        assert r.json()["success"] is False


def test_fetch_video_info_mocked_success(local_client, monkeypatch):
    monkeypatch.setattr(gt_routers_video, "validate_public_http_url", lambda u: u)

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            return {
                "title": "Demo Video",
                "thumbnail": "https://img.example/t.jpg",
                "duration": 125,
                "uploader": "Channel",
                "formats": [
                    {"height": 720, "vcodec": "avc1"},
                    {"height": 1080, "vcodec": "avc1"},
                    {"height": None, "vcodec": "none"},
                ],
            }

        def sanitize_info(self, info):
            return info

    monkeypatch.setattr(gt_routers_video.yt_dlp, "YoutubeDL", FakeYDL)
    r = local_client.post("/fetch-video-info", json={"url": "https://example.com/watch?v=1"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["success"] is True
    assert data["title"] == "Demo Video"
    assert data["duration"] == "2:05"
    assert data["resolutions"] == [1080, 720]


def test_start_download_ssrf_invalid_format_and_missing_ffmpeg(local_client, monkeypatch):
    r_ssrf = local_client.post(
        "/start-download",
        json={"url": "http://169.254.169.254/latest/meta-data/", "format_id": "720"},
    )
    assert r_ssrf.status_code == 400

    monkeypatch.setattr(gt_routers_video, "validate_public_http_url", lambda u: u)
    r_bad_fmt = local_client.post(
        "/start-download",
        json={"url": "https://example.com/watch?v=1", "format_id": "99999"},
    )
    assert r_bad_fmt.status_code == 400

    monkeypatch.setattr(gt_routers_video, "FFMPEG_DIR", None)
    r_no_ff = local_client.post(
        "/start-download",
        json={"url": "https://example.com/watch?v=1", "format_id": "mp3"},
    )
    assert r_no_ff.status_code == 503


def test_download_status_and_file_and_save_task(local_client, tmp_path):
    assert local_client.get("/download-status/does-not-exist").status_code == 404
    assert local_client.get("/download-file/does-not-exist").status_code == 404
    assert local_client.post("/api/save-task-file", json={"task_id": "does-not-exist"}).status_code == 404

    media_file = tmp_path / "clip.mp4"
    media_file.write_bytes(b"fake-mp4-data")
    tid = "task_cov_test_1"
    gt_downloads.create_download_task(tid, {
        "created": time.time(),
        "status": "done",
        "progress": 100,
        "speed": 2 * 1_048_576,
        "filename": "clip.mp4",
        "filepath": str(media_file),
        "error": None,
    })
    try:
        st = local_client.get(f"/download-status/{tid}")
        assert st.status_code == 200
        body = st.json()
        assert body["status"] == "done"
        assert body["progress"] == 100
        assert body["speed"] == "2.0 MB/s"
        assert body["filename"] == "clip.mp4"

        dl = local_client.get(f"/download-file/{tid}")
        assert dl.status_code == 200
        assert dl.content == b"fake-mp4-data"
        assert dl.headers.get("cache-control") == "no-store"
    finally:
        with gt_downloads._TASKS_LOCK:
            gt_downloads._download_tasks.pop(tid, None)


def test_update_ytdlp_lock_contention_returns_409(local_client):
    assert gt_routers_video._YTDLP_UPDATE_LOCK.acquire(blocking=False)
    try:
        r = local_client.post("/update-ytdlp")
        assert r.status_code == 409
    finally:
        gt_routers_video._YTDLP_UPDATE_LOCK.release()


# ── system.py routes ─────────────────────────────────────────────

def test_lan_access_toggle_and_rotate_token(local_client):
    prev_settings = gt_config.load_settings()
    old_token = gt_security.ACCESS_TOKEN
    try:
        r_enable = local_client.post("/api/lan-access", json={"enabled": True, "rotate_token": False})
        assert r_enable.status_code == 200
        assert r_enable.json()["lan_enabled"] is True
        assert gt_config.load_settings().get("lan_access") is True

        r_rot = local_client.post("/api/lan-access", json={"enabled": False, "rotate_token": True})
        assert r_rot.status_code == 200
        assert r_rot.json()["lan_enabled"] is False
        assert gt_security.ACCESS_TOKEN != old_token

        r_info = local_client.get("/api/network-info")
        assert r_info.status_code == 200
        assert "lan_enabled" in r_info.json()
    finally:
        gt_config.save_settings(prev_settings)


def test_progress_endpoint_unknown_and_updated(local_client):
    tid = "prog_cov_test_1"
    try:
        r0 = local_client.get(f"/progress/{tid}")
        assert r0.status_code == 200
        assert r0.json() == {"progress": 0, "message": ""}

        gt_files.update_progress(tid, 65, "Processing...")
        r1 = local_client.get(f"/progress/{tid}")
        assert r1.status_code == 200
        assert r1.json() == {"progress": 65, "message": "Processing..."}
    finally:
        with gt_files._PROGRESS_LOCK:
            gt_files.progress_store.pop(tid, None)


def test_system_status_and_purge_vram_loopback(local_client):
    st = local_client.get("/api/system-status")
    assert st.status_code == 200
    data = st.json()
    assert data["cpu_ram_total_mb"] > 0
    assert "models_cached" in data

    purge = local_client.post("/api/purge-vram")
    assert purge.status_code == 200
    assert purge.json()["success"] is True
    assert "status" in purge.json()


def test_restart_as_admin_non_windows_returns_clean_error(local_client, monkeypatch):
    monkeypatch.setattr(gt_routers_system.sys, "platform", "linux")
    r = local_client.post("/api/restart-as-admin")
    assert r.status_code == 200
    assert r.json()["success"] is False
    assert "windows" in r.json()["message"].lower()


def test_service_worker_route_returns_js_with_no_cache(local_client):
    r = local_client.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/javascript")
    assert r.headers.get("cache-control") == "no-cache"
    assert "CACHE_NAME" in r.text


# ── ai.py routes & integrity cache ───────────────────────────────

def test_non_loopback_denied_403_when_ai_models_not_cached(lan_enabled, remote_client, monkeypatch):
    remote_client.cookies.set(gt_security.TOKEN_COOKIE, gt_security.ACCESS_TOKEN)
    monkeypatch.setattr(gt_routers_ai, "ensure_ai_runtime", lambda force=False: True)
    monkeypatch.setattr(gt_ai, "RealESRGANer", object())
    monkeypatch.setattr(gt_routers_ai, "find_verified_model", lambda name: None)
    monkeypatch.setattr(gt_routers_ai, "is_whisper_model_cached", lambda size: False)

    r_up = remote_client.post(
        "/upscale-image",
        files={"file": ("a.png", _png_bytes(), "image/png")},
        data={"scale": "4", "model_type": "general"},
    )
    assert r_up.status_code == 403

    r_tr = remote_client.post(
        "/transcribe-media",
        files={"file": ("a.mp3", b"ID3fake", "audio/mpeg")},
        data={"model_size": "base", "output_format": "txt"},
    )
    assert r_tr.status_code == 403


def test_transcribe_media_rejects_invalid_model_size(local_client):
    r = local_client.post(
        "/transcribe-media",
        files={"file": ("a.mp3", b"ID3fake", "audio/mpeg")},
        data={"model_size": "../../evil-model", "output_format": "txt"},
    )
    assert r.status_code == 400


def test_delete_ai_models_clears_verified_cache(local_client, monkeypatch, tmp_path):
    fake_model = tmp_path / "u2net.onnx"
    fake_model.write_bytes(b"fake-model-bytes")
    monkeypatch.setattr(gt_ai, "MODEL_REGISTRY", {"u2net.onnx": ("https://example.invalid/u2net.onnx", fake_model, [])})
    gt_ai._VERIFIED_MODEL_FILES.add((str(fake_model.resolve()), 1, 16, 12345))

    r = local_client.post("/api/delete-ai-models")
    assert r.status_code == 200
    assert r.json()["success"] is True
    assert not fake_model.exists()
    assert len(gt_ai._VERIFIED_MODEL_FILES) == 0


def test_verify_model_file_rehashes_when_mtime_changes_with_same_size(monkeypatch, tmp_path):
    model_path = tmp_path / "test_model.bin"
    orig_data = b"AAAA"
    model_path.write_bytes(orig_data)
    monkeypatch.setitem(gt_ai.MODEL_SHA256, "test_model.bin", hashlib.sha256(orig_data).hexdigest())

    try:
        assert gt_ai.verify_model_file(model_path) is True

        # Tamper with identical file size (4 bytes) and advance mtime_ns
        st_before = model_path.stat()
        model_path.write_bytes(b"BBBB")
        os.utime(model_path, ns=(st_before.st_atime_ns, st_before.st_mtime_ns + 5_000_000))

        assert gt_ai.verify_model_file(model_path) is False
    finally:
        with gt_ai._MODEL_LOCK:
            gt_ai._VERIFIED_MODEL_FILES.clear()


# ── updates.py caching ───────────────────────────────────────────

def test_check_update_remote_caches_within_ttl(local_client, monkeypatch):
    calls = []

    def fake_latest():
        calls.append(1)
        return {"tag_name": "v9.9.9"}

    monkeypatch.setattr(gt_updates, "_latest_release", fake_latest)
    with gt_updates._CHECK_CACHE_LOCK:
        prev_data = gt_updates._CHECK_CACHE_DATA
        prev_ts = gt_updates._CHECK_CACHE_TS
        gt_updates._CHECK_CACHE_DATA = None
        gt_updates._CHECK_CACHE_TS = 0.0

    try:
        r1 = local_client.get("/check-update?remote=1")
        r2 = local_client.get("/check-update?remote=1")
        assert r1.status_code == 200 and r2.status_code == 200
        assert r1.json()["latest"] == "9.9.9"
        assert r2.json()["latest"] == "9.9.9"
        assert r1.json()["update_available"] is True
        assert len(calls) == 1
    finally:
        with gt_updates._CHECK_CACHE_LOCK:
            gt_updates._CHECK_CACHE_DATA = prev_data
            gt_updates._CHECK_CACHE_TS = prev_ts
