"""Phase 4a/4b: the UI must not depend on any remote host."""
import os
import re
from pathlib import Path

import gtoolbox.ai as gt_ai
import gtoolbox.config as gt_config
import gtoolbox.routers.updates as gt_routers_updates
import gtoolbox.updates as gt_updates

ROOT = Path(__file__).resolve().parents[1]

_REMOTE_ASSET_RE = re.compile(
    r"""(?:src|href)\s*=\s*["'](?:https?:)?//"""
    r"""|@import\s+(?:url\s*\(\s*)?["']?(?:https?:)?//"""
    r"""|url\s*\(\s*["']?(?:https?:)?//""",
    re.IGNORECASE,
)
_QUOTED_REMOTE_URL_RE = re.compile(r"""["'](?:https?:)?//""", re.IGNORECASE)


def test_no_remote_assets_in_ui():
    for rel in (
        "templates/index.html",
        "static/css/style.css",
        "static/vendor/fonts/fonts.css",
        "static/sw.js",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert not _REMOTE_ASSET_RE.search(text), rel

    # Also verify sw.js contains no remote or protocol-relative URL literals (ignoring // comments).
    sw_lines = [
        line.split("//", 1)[0]
        for line in (ROOT / "static/sw.js").read_text(encoding="utf-8").splitlines()
    ]
    sw_code = "\n".join(sw_lines)
    assert not _QUOTED_REMOTE_URL_RE.search(sw_code), "static/sw.js references remote URL"


def test_vendored_assets_exist(local_client):
    html = local_client.get("/").text
    for href in re.findall(r'(?:href|src)="(/static/[^"]+)"', html):
        assert local_client.get(href).status_code == 200, href
    css = (ROOT / "static/vendor/fontawesome/css/all.min.css").read_text(encoding="utf-8")
    for font in set(re.findall(r"\.\./webfonts/([\w.-]+)", css)):
        assert (ROOT / "static/vendor/fontawesome/webfonts" / font).exists(), font


def test_service_worker_served_from_root(local_client):
    r = local_client.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/javascript")
    assert "register('/sw.js')" in local_client.get("/").text
    for asset in re.findall(r"'(/static/[^']+)'", r.text):
        assert local_client.get(asset).status_code == 200, asset


def test_data_dir_separates_writable_state():
    data = os.environ["GTOOLBOX_DATA_DIR"]
    for path in (gt_config.UPLOAD_DIR, gt_config.DOWNLOAD_DIR, gt_config.SETTINGS_PATH, gt_config.TOKEN_PATH):
        assert str(path).startswith(data), path
    assert str(gt_ai.MODEL_REGISTRY["RealESRGAN_x4plus.pth"][1]).startswith(data)


def test_pip_installs_into_target_when_set(monkeypatch, tmp_path):
    seen = {}

    class P:
        returncode = 0

        def communicate(self, timeout=None):
            return "", ""

    monkeypatch.setattr(gt_ai, "PIP_TARGET", str(tmp_path))
    monkeypatch.setattr(gt_ai.subprocess, "Popen", lambda cmd, **kw: seen.setdefault("cmd", cmd) and P())
    gt_ai._run_pip_step(["install", "rembg"], "x", 1)
    assert seen["cmd"][seen["cmd"].index("--target") + 1] == str(tmp_path)


def test_update_refused_on_read_only_install(local_client, monkeypatch):
    monkeypatch.setattr(gt_updates, "install_is_writable", lambda: False)
    monkeypatch.setattr(gt_routers_updates, "install_is_writable", lambda: False)
    r = local_client.post("/apply-update")
    assert r.status_code == 409
