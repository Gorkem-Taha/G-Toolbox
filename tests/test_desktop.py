"""desktop_app: theme detection, port selection, readiness, and AppImage browser env."""
import os
import socket
import subprocess
import time
import types

import pytest

import desktop_app


@pytest.fixture(autouse=True)
def no_gsettings(monkeypatch, tmp_path):
    monkeypatch.delenv("GTK_THEME", raising=False)
    monkeypatch.setattr(desktop_app.Path, "home", classmethod(lambda cls: tmp_path))

    def fake_run(*a, **kw):
        raise FileNotFoundError("gsettings")
    monkeypatch.setattr(subprocess, "run", fake_run)


def test_light_by_default():
    assert desktop_app._system_prefers_dark() is False


def test_gtk_theme_dark(monkeypatch):
    monkeypatch.setenv("GTK_THEME", "Adwaita:dark")
    assert desktop_app._system_prefers_dark() is True


def test_gnome_color_scheme(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: types.SimpleNamespace(stdout="'prefer-dark'\n"))
    assert desktop_app._system_prefers_dark() is True
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: types.SimpleNamespace(stdout="'default'\n"))
    assert desktop_app._system_prefers_dark() is False


def test_kde_dark_scheme(tmp_path):
    (tmp_path / ".config").mkdir()
    (tmp_path / ".config" / "kdeglobals").write_text("[General]\nColorScheme=BreezeDark\n")
    assert desktop_app._system_prefers_dark() is True


def test_find_available_port_skips_busy_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        busy_port = s.getsockname()[1]
        chosen = desktop_app.find_available_port(start_port=busy_port, max_attempts=5, host="127.0.0.1")
        assert chosen != busy_port
        assert 1 <= chosen <= 65535


def test_find_available_port_ephemeral_fallback(monkeypatch):
    monkeypatch.setattr(desktop_app, "_is_port_available", lambda host, port: False)
    chosen = desktop_app.find_available_port(start_port=8000, max_attempts=3, host="127.0.0.1")
    assert isinstance(chosen, int)
    assert 1024 <= chosen <= 65535


def test_wait_for_server_aborts_immediately_when_thread_dead():
    class DeadThread:
        def is_alive(self):
            return False

    t0 = time.monotonic()
    ok = desktop_app.wait_for_server("http://127.0.0.1:1", timeout=10.0, server_thread=DeadThread())
    elapsed = time.monotonic() - t0
    assert ok is False
    assert elapsed < 1.0


def test_wait_for_server_returns_true_on_http_200(monkeypatch):
    class LiveThread:
        server = types.SimpleNamespace(started=True)

        def is_alive(self):
            return True

    class FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeResp()

    monkeypatch.setattr(desktop_app.urllib.request, "build_opener", lambda *a: FakeOpener())
    assert desktop_app.wait_for_server("http://127.0.0.1:8000", timeout=2.0, server_thread=LiveThread()) is True


def test_sanitized_browser_env_strips_appimage_vars(monkeypatch):
    appdir = "/tmp/.mount_GToolXYZ"
    monkeypatch.setenv("PATH", os.pathsep.join([f"{appdir}/usr/bin", "/usr/bin", f"{appdir}/usr/python/bin"]))
    monkeypatch.setenv("LD_LIBRARY_PATH", os.pathsep.join([f"{appdir}/usr/lib", "/usr/lib"]))
    monkeypatch.setenv("SSL_CERT_FILE", f"{appdir}/usr/lib/cacert.pem")
    monkeypatch.setenv("PYTHONNOUSERSITE", "1")
    monkeypatch.setenv("GTOOLBOX_DATA_DIR", "/tmp/gt-data")

    env = desktop_app._sanitized_browser_env(appdir)
    assert env["PATH"] == "/usr/bin"
    assert env["LD_LIBRARY_PATH"] == "/usr/lib"
    assert "SSL_CERT_FILE" not in env
    assert "PYTHONNOUSERSITE" not in env
    assert "GTOOLBOX_DATA_DIR" not in env

    # System SSL_CERT_FILE outside APPDIR should be kept
    monkeypatch.setenv("SSL_CERT_FILE", "/etc/ssl/certs/ca-certificates.crt")
    env2 = desktop_app._sanitized_browser_env(appdir)
    assert env2["SSL_CERT_FILE"] == "/etc/ssl/certs/ca-certificates.crt"


def test_notify_ready_and_cleanup_ready_flag(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop_app, "LOG_DIR", tmp_path)
    flag = tmp_path / ".gtoolbox_ready"
    assert not flag.exists()

    desktop_app.notify_ready()
    assert flag.is_file()
    assert flag.read_text(encoding="utf-8") == "ready"

    desktop_app.cleanup_ready_flag()
    assert not flag.exists()

    # Idempotent when file is already absent
    desktop_app.cleanup_ready_flag()
    assert not flag.exists()
