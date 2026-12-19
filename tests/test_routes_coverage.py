"""Route coverage tests for video, system, AI, and update endpoints."""
import hashlib
import io
import os
import sys
import threading
import time
import types
from pathlib import Path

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
        with gt_ai._VERIFY_CACHE_LOCK:
            gt_ai._VERIFIED_MODEL_FILES.clear()


def test_ai_model_getters_do_not_deadlock_during_verify_model_file(monkeypatch, tmp_path):
    """Regression test: model getters must not self-deadlock on _MODEL_LOCK when verify_model_file runs."""
    u2_file = tmp_path / "u2net.onnx"
    lama_file = tmp_path / "big-lama.pt"
    esrgan_file = tmp_path / "RealESRGAN_x4plus.pth"
    for f, payload in (
        (u2_file, b"fake-u2net-weights"),
        (lama_file, b"fake-lama-weights"),
        (esrgan_file, b"fake-esrgan-weights"),
    ):
        f.write_bytes(payload)
        monkeypatch.setitem(gt_ai.MODEL_SHA256, f.name, hashlib.sha256(payload).hexdigest())
        monkeypatch.setitem(gt_ai.MODEL_REGISTRY, f.name, (f"https://example.invalid/{f.name}", f, []))

    monkeypatch.setattr(gt_ai, "_AI_RUNTIME_CHECKED", True)
    monkeypatch.setattr(gt_ai, "REMBG_AVAILABLE", True)
    monkeypatch.setattr(gt_ai, "rembg_remove", object())
    monkeypatch.setattr(gt_ai, "_REMBG_SESSION", None)
    monkeypatch.setitem(sys.modules, "rembg", types.SimpleNamespace(new_session=lambda name: ("rembg-session", name)))

    monkeypatch.setattr(gt_ai, "LAMA_AVAILABLE", True)
    monkeypatch.setattr(gt_ai, "_LAMA_INSTANCE", None)
    monkeypatch.setattr(gt_ai, "SimpleLama", lambda: ("lama-instance", os.environ.get("LAMA_MODEL")))

    fake_torch = types.SimpleNamespace(
        device=lambda d: d,
        cuda=types.SimpleNamespace(is_available=lambda: False),
    )
    monkeypatch.setattr(gt_ai, "torch", fake_torch)
    monkeypatch.setattr(gt_ai, "RRDBNet", lambda **kw: ("rrdb", kw))
    monkeypatch.setattr(gt_ai, "RealESRGANer", lambda **kw: ("esrgan", kw))
    monkeypatch.setattr(gt_ai, "_UPSCALER_INSTANCES", {})

    monkeypatch.delenv("U2NET_HOME", raising=False)
    monkeypatch.delenv("LAMA_MODEL", raising=False)

    with gt_ai._VERIFY_CACHE_LOCK:
        gt_ai._VERIFIED_MODEL_FILES.clear()

    def _run_with_watchdog(fn, timeout=5.0):
        result = {}
        err = {}

        def _target():
            try:
                result["value"] = fn()
            except BaseException as exc:
                err["exc"] = exc

        t = threading.Thread(target=_target, daemon=True)
        t.start()
        t.join(timeout=timeout)
        assert not t.is_alive(), f"{fn.__name__} deadlocked (exceeded {timeout}s timeout)"
        if "exc" in err:
            raise err["exc"]
        return result["value"]

    try:
        rembg_sess = _run_with_watchdog(gt_ai.get_rembg_session)
        assert rembg_sess == ("rembg-session", "u2net")
        assert _run_with_watchdog(gt_ai.get_rembg_session) is rembg_sess

        lama_inst = _run_with_watchdog(gt_ai.get_lama_model)
        assert lama_inst == ("lama-instance", str(lama_file))
        assert _run_with_watchdog(gt_ai.get_lama_model) is lama_inst

        upscaler = _run_with_watchdog(gt_ai.get_upscaler)
        assert upscaler[0] == "esrgan"
        assert upscaler[1]["model_path"] == str(esrgan_file)
        assert _run_with_watchdog(gt_ai.get_upscaler) is upscaler
    finally:
        with gt_ai._VERIFY_CACHE_LOCK:
            gt_ai._VERIFIED_MODEL_FILES.clear()


def test_ytdlp_opts_uses_playlist_items_and_download_succeeds(local_client, monkeypatch, tmp_path):
    """Regression test: _build_ytdlp_opts must use playlist_items='1' (not max_downloads=1) and preserve completed files."""
    opts = gt_downloads._build_ytdlp_opts(
        task_id="test_tid",
        out_template=str(tmp_path / "abc.%(ext)s"),
        format_spec="best",
    )
    assert opts["noplaylist"] is True
    assert opts["playlist_items"] == "1"
    assert "max_downloads" not in opts
    assert opts["max_filesize"] == gt_downloads.MAX_DOWNLOAD_BYTES

    monkeypatch.setattr(gt_routers_video, "validate_public_http_url", lambda u: u)
    monkeypatch.setattr(gt_routers_video, "DOWNLOAD_DIR", tmp_path)

    def _poll_until_done(task_id: str, timeout: float = 5.0) -> dict:
        deadline = time.monotonic() + timeout
        last = {}
        while time.monotonic() < deadline:
            r = local_client.get(f"/download-status/{task_id}")
            assert r.status_code == 200
            last = r.json()
            if last.get("status") in ("done", "error"):
                return last
            time.sleep(0.05)
        return last

    seen_opts = []

    class FakeSuccessYDL:
        def __init__(self, ydl_opts):
            self.opts = ydl_opts
            seen_opts.append(dict(ydl_opts))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def prepare_filename(self, info):
            return self.opts["outtmpl"].replace("%(ext)s", info.get("ext", "mp4"))

        def extract_info(self, url, download=False):
            out = Path(self.opts["outtmpl"].replace("%(ext)s", "mp4"))
            out.write_bytes(b"mp4-success-bytes")
            return {"ext": "mp4", "requested_downloads": [{"filepath": str(out)}]}

    monkeypatch.setattr(gt_routers_video.yt_dlp, "YoutubeDL", FakeSuccessYDL)
    r1 = local_client.post(
        "/start-download",
        json={"url": "https://example.com/watch?v=ok", "format_id": "720", "title": "My Video"},
    )
    assert r1.status_code == 200
    tid1 = r1.json()["task_id"]
    try:
        st1 = _poll_until_done(tid1)
        assert st1["status"] == "done", st1
        assert seen_opts and seen_opts[-1]["playlist_items"] == "1"
        assert "max_downloads" not in seen_opts[-1]
        dl1 = local_client.get(f"/download-file/{tid1}")
        assert dl1.status_code == 200
        assert dl1.content == b"mp4-success-bytes"
    finally:
        with gt_downloads._TASKS_LOCK:
            gt_downloads._download_tasks.pop(tid1, None)

    class FakeMaxDownloadsYDL(FakeSuccessYDL):
        def extract_info(self, url, download=False):
            out = Path(self.opts["outtmpl"].replace("%(ext)s", "mp4"))
            out.write_bytes(b"mp4-maxdl-bytes")
            raise gt_routers_video.yt_dlp.utils.MaxDownloadsReached()

    monkeypatch.setattr(gt_routers_video.yt_dlp, "YoutubeDL", FakeMaxDownloadsYDL)
    r2 = local_client.post(
        "/start-download",
        json={"url": "https://example.com/watch?v=maxdl", "format_id": "720", "title": "Defense In Depth"},
    )
    assert r2.status_code == 200
    tid2 = r2.json()["task_id"]
    try:
        st2 = _poll_until_done(tid2)
        assert st2["status"] == "done", st2
        dl2 = local_client.get(f"/download-file/{tid2}")
        assert dl2.status_code == 200
        assert dl2.content == b"mp4-maxdl-bytes"
    finally:
        with gt_downloads._TASKS_LOCK:
            gt_downloads._download_tasks.pop(tid2, None)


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
