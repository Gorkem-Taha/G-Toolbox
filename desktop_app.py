"""
G-Toolbox — Desktop Native Window Launcher (PyWebView + FastAPI)
Runs the FastAPI server in a background thread and launches a native desktop application window.
"""

import atexit
import logging
from logging.handlers import RotatingFileHandler
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Optional

# Ensure taskbar grouping uses unique AppUserModelID on Windows (prevents python generic icon)
if sys.platform == "win32":
    try:
        import ctypes
        from ctypes import wintypes

        _set_app_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        _set_app_id.argtypes = [wintypes.LPCWSTR]
        _set_app_id.restype = ctypes.c_long
        _set_app_id("gorkem.gtoolbox.studio.v4")
    except Exception:
        pass

# Ensure project root is available on sys.path
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
    if hasattr(sys, "_MEIPASS"):
        sys.path.insert(0, str(sys._MEIPASS))
    sys.path.insert(0, str(APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent
    sys.path.insert(0, str(APP_DIR))


class _StreamToLogger:
    """Minimal writable stream forwarding stdout/stderr to the rotating log handler."""

    encoding = "utf-8"

    def __init__(self, target_logger: logging.Logger, level: int):
        self._logger = target_logger
        self._level = level
        self._buf = ""

    def write(self, message: str) -> int:
        if not message:
            return 0
        self._buf += message
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            line = line.rstrip("\r")
            if line:
                self._logger.log(self._level, line)
        return len(message)

    def flush(self) -> None:
        if self._buf.strip():
            self._logger.log(self._level, self._buf.rstrip("\r\n"))
        self._buf = ""

    def isatty(self) -> bool:
        return False


# Setup file logger so exceptions and diagnostics are recorded on all platforms (including AppImage)
LOG_DIR = Path(os.environ["GTOOLBOX_DATA_DIR"]).expanduser() if os.environ.get("GTOOLBOX_DATA_DIR") else APP_DIR
LOG_DIR.mkdir(parents=True, exist_ok=True)
log_path = LOG_DIR / "desktop.log"

logger = logging.getLogger("gtoolbox.desktop")
logger.setLevel(logging.INFO)
if not logger.handlers:
    try:
        _file_handler = RotatingFileHandler(
            log_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=2,
            encoding="utf-8",
        )
        _file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(_file_handler)
    except Exception:
        pass

if sys.stdout is None:
    sys.stdout = _StreamToLogger(logger, logging.INFO)
if sys.stderr is None:
    sys.stderr = _StreamToLogger(logger, logging.ERROR)

import uvicorn
from gtoolbox import dialogs
from gtoolbox.app import app
from gtoolbox.config import lan_access_enabled
from gtoolbox.routers import system as system_router

# pywebview needs a GUI toolkit binding (WebView2 on Windows, GTK/Qt on Linux).
# Without one (e.g. the AppImage's bundled Python) fall back to the browser.
try:
    import webview
except Exception as _webview_err:  # ImportError or a missing native backend
    webview = None
    _WEBVIEW_ERROR = _webview_err

_LOADED_ICONS: list = []
_ACTIVE_STOP_CALLBACK = None
_ACTIVE_STOP_LOCK = threading.Lock()
_INSTANCE_LOCK_FP = None
_INSTANCE_LOCK_GUARD = threading.Lock()


def _destroy_loaded_icons() -> None:
    """Destroys any Win32 HICON handles allocated during this process."""
    if sys.platform != "win32" or not _LOADED_ICONS:
        return
    try:
        import ctypes
        from ctypes import wintypes

        destroy_icon = ctypes.windll.user32.DestroyIcon
        destroy_icon.argtypes = [wintypes.HICON]
        destroy_icon.restype = wintypes.BOOL
        while _LOADED_ICONS:
            h_icon = _LOADED_ICONS.pop()
            if h_icon:
                destroy_icon(h_icon)
    except Exception:
        pass


atexit.register(_destroy_loaded_icons)


def _is_port_available(host: str, port: int) -> bool:
    """Checks whether TCP port can be bound on host (and 127.0.0.1 when host is 0.0.0.0)."""
    hosts = [host]
    if host == "0.0.0.0":
        hosts.append("127.0.0.1")
    for probe_host in hosts:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((probe_host, port))
            except OSError:
                return False
    return True


def find_available_port(start_port: int = 8000, max_attempts: int = 20, host: str = "127.0.0.1") -> int:
    """Finds an available TCP port starting from start_port, falling back to an OS ephemeral port."""
    for port in range(start_port, start_port + max_attempts):
        if _is_port_available(host, port):
            return port
    # All preferred ports are busy: request an OS-assigned ephemeral port instead of returning an occupied one.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


class ServerThread(threading.Thread):
    """Runs Uvicorn in a background thread."""

    def __init__(self, app, host: str, port: int):
        super().__init__(daemon=True)
        config = uvicorn.Config(
            app=app,
            host=host,
            port=port,
            log_level="warning",
            access_log=False,
        )
        self.server = uvicorn.Server(config)

    def run(self):
        try:
            self.server.run()
        except Exception:
            logger.exception("Uvicorn server thread crashed")

    def stop(self):
        self.server.should_exit = True


def wait_for_server(url: str, timeout: float = 12.0, server_thread: Optional[ServerThread] = None) -> bool:
    """Polls the server until it responds with HTTP 200 or timeout expires.

    Bypasses system proxies, aborts early if server_thread exits, avoids busy-spinning
    on non-200 HTTP statuses, and verifies uvicorn's ``server.started`` flag when available.
    """
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server_thread is not None:
            if not server_thread.is_alive():
                return False
            server_obj = getattr(server_thread, "server", None)
            if server_obj is not None and not getattr(server_obj, "started", False):
                time.sleep(0.15)
                continue
        try:
            req = urllib.request.Request(
                f"{url}/check-update",
                headers={"User-Agent": "GToolboxDesktop/1.0"},
            )
            with opener.open(req, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.15)
    return False


def setup_native_icon(window, window_title: str, ico_path: Path):
    """Safely applies native G-Toolbox icon to Win32 window and taskbar after window is shown."""
    if sys.platform != "win32" or not ico_path.exists():
        return

    def _on_shown():
        def _apply():
            time.sleep(0.4)
            h_icon = None
            applied = False
            try:
                import ctypes
                from ctypes import wintypes

                WM_SETICON = 0x0080
                ICON_SMALL = 0
                ICON_BIG = 1
                IMAGE_ICON = 1
                LR_LOADFROMFILE = 0x0010
                LR_DEFAULTSIZE = 0x0040
                LRESULT = getattr(wintypes, "LRESULT", wintypes.LPARAM)

                user32 = ctypes.windll.user32
                user32.LoadImageW.argtypes = [
                    wintypes.HANDLE,
                    wintypes.LPCWSTR,
                    wintypes.UINT,
                    ctypes.c_int,
                    ctypes.c_int,
                    wintypes.UINT,
                ]
                user32.LoadImageW.restype = wintypes.HANDLE

                user32.FindWindowExW.argtypes = [
                    wintypes.HWND,
                    wintypes.HWND,
                    wintypes.LPCWSTR,
                    wintypes.LPCWSTR,
                ]
                user32.FindWindowExW.restype = wintypes.HWND

                user32.GetWindowThreadProcessId.argtypes = [
                    wintypes.HWND,
                    ctypes.POINTER(wintypes.DWORD),
                ]
                user32.GetWindowThreadProcessId.restype = wintypes.DWORD

                user32.SendMessageW.argtypes = [
                    wintypes.HWND,
                    wintypes.UINT,
                    wintypes.WPARAM,
                    wintypes.LPARAM,
                ]
                user32.SendMessageW.restype = LRESULT

                user32.DestroyIcon.argtypes = [wintypes.HICON]
                user32.DestroyIcon.restype = wintypes.BOOL

                h_icon = user32.LoadImageW(
                    None,
                    str(ico_path.resolve()),
                    IMAGE_ICON,
                    0,
                    0,
                    LR_LOADFROMFILE | LR_DEFAULTSIZE,
                )
                if not h_icon:
                    return

                current_pid = os.getpid()
                for _ in range(20):
                    hwnd = None
                    while True:
                        hwnd = user32.FindWindowExW(None, hwnd, None, window_title)
                        if not hwnd:
                            break
                        pid = wintypes.DWORD(0)
                        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                        if pid.value == current_pid:
                            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_icon)
                            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_icon)
                            _LOADED_ICONS.append(h_icon)
                            applied = True
                            break
                    if applied:
                        break
                    time.sleep(0.2)
            except Exception:
                logger.exception("Failed to apply native Win32 icon")
            finally:
                if h_icon and not applied:
                    try:
                        import ctypes
                        from ctypes import wintypes

                        destroy_icon = ctypes.windll.user32.DestroyIcon
                        destroy_icon.argtypes = [wintypes.HICON]
                        destroy_icon.restype = wintypes.BOOL
                        destroy_icon(h_icon)
                    except Exception:
                        pass

        threading.Thread(target=_apply, daemon=True).start()

    window.events.shown += _on_shown


def _ready_flag_path() -> Path:
    """Writable path for the launcher readiness flag."""
    return LOG_DIR / ".gtoolbox_ready"


def notify_ready():
    """Signals the splash screen launcher that the backend is ready."""
    try:
        _ready_flag_path().write_text("ready", encoding="utf-8")
    except Exception:
        logger.debug("Could not write ready flag", exc_info=True)


def cleanup_ready_flag():
    """Removes the ready flag file if it exists."""
    try:
        ready_flag = _ready_flag_path()
        if ready_flag.exists():
            ready_flag.unlink()
    except Exception:
        pass


def _acquire_instance_lock(retries: int = 6, delay: float = 0.4):
    """Acquires a non-blocking single-instance lock file in LOG_DIR with brief retry for restart handoff.

    Returns the open file handle on success, or None if another instance holds the lock.
    """
    lock_path = LOG_DIR / ".gtoolbox.lock"
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        try:
            fp = open(lock_path, "a+", encoding="utf-8")
        except OSError:
            logger.warning("Could not open instance lock file at %s", lock_path)
            return None
        try:
            if sys.platform == "win32":
                import msvcrt

                fp.seek(0)
                if not fp.read(1):
                    fp.write("0")
                    fp.flush()
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fp.seek(0)
            fp.truncate()
            fp.write(f"{os.getpid()}\n")
            fp.flush()
            return fp
        except OSError:
            try:
                fp.close()
            except Exception:
                pass
            if attempt + 1 < attempts and delay > 0:
                time.sleep(delay)
    return None


def _release_instance_lock(fp) -> None:
    """Releases the single-instance lock file acquired by _acquire_instance_lock."""
    if fp is None:
        return
    try:
        if sys.platform == "win32":
            import msvcrt

            fp.seek(0)
            msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        fp.close()
    except Exception:
        pass


def acquire_instance_lock(retries: int = 6, delay: float = 0.4) -> bool:
    """Acquires and tracks the process-wide single-instance lock."""
    global _INSTANCE_LOCK_FP
    with _INSTANCE_LOCK_GUARD:
        if _INSTANCE_LOCK_FP is not None:
            return True
        fp = _acquire_instance_lock(retries=retries, delay=delay)
        if fp is None:
            return False
        _INSTANCE_LOCK_FP = fp
        return True


def release_instance_lock() -> None:
    """Releases the process-wide single-instance lock if currently held."""
    global _INSTANCE_LOCK_FP
    with _INSTANCE_LOCK_GUARD:
        fp = _INSTANCE_LOCK_FP
        _INSTANCE_LOCK_FP = None
    _release_instance_lock(fp)


def install_save_dialog_hook(window):
    """Routes backend "Save As" requests to pywebview's native dialog."""
    save_mode = getattr(getattr(webview, "FileDialog", None), "SAVE", None)
    if save_mode is None:
        save_mode = getattr(webview, "SAVE_DIALOG", 30)

    def _dialog(initial_filename: str, ext: str):
        file_types = (f"{ext.upper()} (*.{ext})", "All files (*.*)") if ext else ("All files (*.*)",)
        result = window.create_file_dialog(save_mode, save_filename=initial_filename, file_types=file_types)
        if not result:
            return "CANCELED"
        return result[0] if isinstance(result, (list, tuple)) else str(result)

    dialogs.NATIVE_SAVE_DIALOG_HOOK = _dialog


def start_server():
    """Starts the API in a background thread; returns (url, thread)."""
    # Loopback only unless LAN pairing was explicitly enabled.
    bind_host = "0.0.0.0" if lan_access_enabled() else "127.0.0.1"
    port = find_available_port(start_port=8000, host=bind_host)
    server_url = f"http://127.0.0.1:{port}"

    cleanup_ready_flag()
    logger.info("Starting G-Toolbox backend on %s:%d", bind_host, port)
    print(f"[*] Starting G-Toolbox backend on {bind_host}:{port}...")
    server_thread = ServerThread(app, host=bind_host, port=port)
    server_thread.start()

    print("[*] Waiting for backend to initialize...")
    if wait_for_server(server_url, timeout=15.0, server_thread=server_thread):
        notify_ready()  # tells the Windows launcher's splash screen to close
    else:
        logger.error("Backend failed to become ready at %s within timeout.", server_url)
        print("[-] Error: Backend failed to initialize.")
        if not server_thread.is_alive():
            raise RuntimeError(f"G-Toolbox backend exited during startup. See {log_path}")
    return server_url, server_thread


def run_webview(server_url: str) -> bool:
    """Full app in a native window (pywebview). False if no backend could start."""
    window_title = "G-Toolbox — All-in-One Media & AI Studio"
    favicon_path = APP_DIR / "static" / "favicon.ico"
    print("[*] Launching Native Desktop Window (Maximized / Fullscreen)...")
    if sys.platform.startswith("linux"):
        try:
            from gi.repository import GLib  # type: ignore

            GLib.set_prgname("G-Toolbox")
        except Exception:
            pass

    window = webview.create_window(
        title=window_title,
        url=server_url,
        width=1400,
        height=900,
        min_size=(960, 640),
        maximized=True,       # Open window maximized (filling the screen)
        fullscreen=False,     # Can be toggled via UI or F11
        text_select=True,
        zoomable=True,
    )
    setup_native_icon(window, window_title, favicon_path)
    install_save_dialog_hook(window)

    def _stop_webview():
        try:
            window.destroy()
        except Exception:
            pass

    with _ACTIVE_STOP_LOCK:
        global _ACTIVE_STOP_CALLBACK
        _ACTIVE_STOP_CALLBACK = _stop_webview

    try:
        # Edge Chromium (WebView2) on Windows; auto-detect (GTK/Qt/Cocoa) on Linux/macOS
        if sys.platform == "win32":
            webview.start(gui="edgechromium", debug=False)
        else:
            webview.start(debug=False)
        return True
    except Exception as e:
        logger.warning("Native webview failed: %s", e)
        print(f"[*] Native window failed ({e}).")
        return False
    finally:
        dialogs.NATIVE_SAVE_DIALOG_HOOK = None
        with _ACTIVE_STOP_LOCK:
            if _ACTIVE_STOP_CALLBACK is _stop_webview:
                _ACTIVE_STOP_CALLBACK = None


def _sanitized_browser_env(appdir: str) -> dict:
    """Returns a copy of os.environ stripped of AppImage-internal variables."""
    env = dict(os.environ)
    appdir_norm = os.path.normpath(appdir)
    prefix = appdir_norm + os.sep

    def _in_appdir(p: str) -> bool:
        norm = os.path.normpath(p)
        return norm == appdir_norm or norm.startswith(prefix)

    for var in ("PATH", "LD_LIBRARY_PATH"):
        val = env.get(var)
        if val:
            kept = [entry for entry in val.split(os.pathsep) if entry and not _in_appdir(entry)]
            if kept:
                env[var] = os.pathsep.join(kept)
            else:
                env.pop(var, None)

    ssl_cert = env.get("SSL_CERT_FILE")
    if ssl_cert and _in_appdir(ssl_cert):
        env.pop("SSL_CERT_FILE", None)

    for key in ("PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "PYTHONHOME", "PYTHONPATH"):
        env.pop(key, None)

    for key in [k for k in env if k.startswith("GTOOLBOX_")]:
        env.pop(key, None)

    return env


def _open_in_browser(url: str) -> None:
    appdir = os.environ.get("APPDIR")
    if appdir:
        try:
            subprocess.Popen(
                ["xdg-open", url],
                env=_sanitized_browser_env(appdir),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return
        except OSError:
            logger.warning("xdg-open failed under AppImage; falling back to webbrowser", exc_info=True)
    # In a thread: on systems whose only browser is a console one, webbrowser
    # would block the caller until it exits.
    import webbrowser

    threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()


def _system_prefers_dark() -> bool:
    """True if the desktop is set to a dark theme (GNOME/GTK or KDE); light otherwise."""
    if "dark" in os.environ.get("GTK_THEME", "").lower():
        return True
    try:
        out = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            capture_output=True,
            text=True,
            timeout=2,
        ).stdout
        if "dark" in out:
            return True
    except Exception:
        pass
    try:
        import re

        kde = (Path.home() / ".config" / "kdeglobals").read_text(encoding="utf-8", errors="ignore")
        if re.search(r"^ColorScheme=.*dark", kde, re.M | re.I):
            return True
    except Exception:
        pass
    return False


def run_control_window(server_url: str, server_thread: ServerThread, open_browser: bool = True) -> bool:
    """Small native window used when the full webview is unavailable (e.g. the
    Linux AppImage): shows that G-Toolbox is running, opens it in the browser,
    hosts the "Save As" dialog, and stops the server when closed.
    Returns False if no window can be shown (no display / no Tk)."""
    try:
        import queue
        import tkinter as tk
        from tkinter import filedialog

        # WM_CLASS matches StartupWMClass in g-toolbox.desktop
        root = tk.Tk(baseName="g-toolbox", className="G-Toolbox")
    except Exception as e:
        logger.info("No Tk window system available: %s", e)
        print(f"[*] No window system available ({e}).")
        return False

    lang = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "").lower()
    tr = lang.startswith("tr")

    def t(tr_text: str, en_text: str) -> str:
        return tr_text if tr else en_text

    # Light by default; dark only when the desktop is set to dark
    if _system_prefers_dark():
        bg, fg, muted, field, button, button_active = "#0f1117", "#e6edf3", "#8b949e", "#161b22", "#21262d", "#30363d"
        error = "#f85149"
    else:
        bg, fg, muted, field, button, button_active = "#ffffff", "#1f2328", "#59636e", "#f6f8fa", "#eaeef2", "#d0d7de"
        error = "#cf222e"
    accent = "#7c3aed"
    root.title("G-Toolbox")
    root.configure(bg=bg, padx=24, pady=20)
    root.resizable(False, False)
    try:
        icon = tk.PhotoImage(file=str(APP_DIR / "static" / "icon.png"))
        root.iconphoto(True, icon)
    except Exception:
        pass

    tk.Label(
        root,
        text=t("G-Toolbox çalışıyor", "G-Toolbox is running"),
        bg=bg,
        fg=fg,
        font=("TkDefaultFont", 15, "bold"),
    ).pack(anchor="w")
    status = tk.Label(
        root,
        bg=bg,
        fg=muted,
        wraplength=380,
        justify="left",
        text=t(
            "Uygulama tarayıcınızda açılır. Bu pencereyi kapatınca G-Toolbox da kapanır.",
            "The app opens in your web browser. Closing this window stops G-Toolbox.",
        ),
    )
    status.pack(anchor="w", pady=(6, 12))

    address = tk.Entry(
        root,
        width=34,
        relief="flat",
        bg=field,
        fg=fg,
        readonlybackground=field,
        insertbackground=fg,
        highlightthickness=0,
    )
    address.insert(0, server_url)
    address.configure(state="readonly")
    address.pack(anchor="w", fill="x", ipady=6)

    buttons = tk.Frame(root, bg=bg)
    buttons.pack(anchor="w", fill="x", pady=(14, 0))

    # "Save As" requests arrive on server threads; Tk may only be used from this
    # thread, so they are queued here and answered from the event loop.
    requests: "queue.Queue" = queue.Queue()
    alive = [True]

    def _drain_pending_requests():
        while True:
            try:
                _name, _ext, done, answer = requests.get_nowait()
            except queue.Empty:
                break
            answer.setdefault("path", "")
            done.set()

    def quit_app():
        if not alive[0]:
            return
        alive[0] = False
        _drain_pending_requests()
        server_thread.stop()
        try:
            root.destroy()
        except Exception:
            pass

    def _request_quit_from_signal():
        try:
            root.after(0, quit_app)
        except Exception:
            server_thread.stop()

    tk.Button(
        buttons,
        text=t("Tarayıcıda aç", "Open in browser"),
        command=lambda: _open_in_browser(server_url),
        bg=accent,
        fg="white",
        activebackground="#6d28d9",
        activeforeground="white",
        relief="flat",
        padx=14,
        pady=6,
    ).pack(side="left")
    tk.Button(
        buttons,
        text=t("Kapat", "Quit"),
        command=quit_app,
        bg=button,
        fg=fg,
        activebackground=button_active,
        activeforeground=fg,
        relief="flat",
        padx=14,
        pady=6,
    ).pack(side="left", padx=(8, 0))
    root.protocol("WM_DELETE_WINDOW", quit_app)

    def save_dialog_hook(initial_filename: str, ext: str):
        if not alive[0]:
            return "CANCELED"
        done, answer = threading.Event(), {}
        requests.put((initial_filename, ext, done, answer))
        if not done.wait(timeout=900):
            return "CANCELED"
        return answer.get("path") or "CANCELED"

    server_failed = [False]

    def pump():
        try:
            while alive[0]:
                try:
                    name, ext, done, answer = requests.get_nowait()
                except queue.Empty:
                    break
                try:
                    types = ([(ext.upper(), f"*.{ext}")] if ext else []) + [(t("Tüm dosyalar", "All files"), "*")]
                    root.deiconify()
                    root.lift()
                    answer["path"] = filedialog.asksaveasfilename(
                        parent=root,
                        initialfile=name,
                        filetypes=types,
                        defaultextension=f".{ext}" if ext else "",
                    )
                except Exception:
                    logger.exception("Save dialog failed")
                    answer["path"] = ""
                finally:
                    done.set()
            if alive[0] and not server_thread.is_alive() and not server_failed[0]:
                server_failed[0] = True
                status.configure(
                    fg=error,
                    text=t(
                        f"Sunucu durdu. Ayrıntılar: {LOG_DIR / 'desktop.log'}",
                        f"The server stopped. Details: {LOG_DIR / 'desktop.log'}",
                    ),
                )
        except Exception:
            logger.exception("Error in Tk control window pump")
        finally:
            if alive[0]:
                try:
                    root.after(150, pump)
                except Exception:
                    pass

    with _ACTIVE_STOP_LOCK:
        global _ACTIVE_STOP_CALLBACK
        _ACTIVE_STOP_CALLBACK = _request_quit_from_signal

    dialogs.NATIVE_SAVE_DIALOG_HOOK = save_dialog_hook
    root.after(150, pump)
    if open_browser:
        root.after(300, lambda: _open_in_browser(server_url))
    logger.info("Control window shown; app running in browser at %s", server_url)
    print("[*] Control window shown; the app runs in the browser.")
    try:
        root.mainloop()
    finally:
        alive[0] = False
        _drain_pending_requests()
        dialogs.NATIVE_SAVE_DIALOG_HOOK = None
        with _ACTIVE_STOP_LOCK:
            if _ACTIVE_STOP_CALLBACK is _request_quit_from_signal:
                _ACTIVE_STOP_CALLBACK = None
    return True


def _install_signal_handlers(server_thread: ServerThread) -> None:
    """Installs graceful SIGINT/SIGTERM handlers on the main thread."""
    if threading.current_thread() is not threading.main_thread():
        return

    def _handle_signal(signum, _frame):
        server_thread.stop()
        cb = _ACTIVE_STOP_CALLBACK
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sig is not None:
            try:
                signal.signal(sig, _handle_signal)
            except Exception:
                pass


def main():
    open_browser = "--no-browser" not in sys.argv
    if not acquire_instance_lock():
        msg = "Another G-Toolbox instance is already running."
        logger.warning(msg)
        print(f"[*] {msg}")
        return

    system_router.RELEASE_INSTANCE_LOCK_HOOK = release_instance_lock
    system_router.ACQUIRE_INSTANCE_LOCK_HOOK = lambda: acquire_instance_lock(retries=1, delay=0.0)

    server_thread = None
    try:
        server_url, server_thread = start_server()
        _install_signal_handlers(server_thread)
        if webview is not None and run_webview(server_url):
            return
        if webview is None:
            print(f"[*] Native webview unavailable ({_WEBVIEW_ERROR}).")
        if run_control_window(server_url, server_thread, open_browser=open_browser):
            return
        # No window system at all: keep serving, open the browser if possible.
        print(f"[*] G-Toolbox is running at {server_url}")
        if open_browser:
            _open_in_browser(server_url)
        while server_thread.is_alive():
            server_thread.join(timeout=0.5)
    finally:
        print("[*] Shutting down server...")
        cleanup_ready_flag()
        if server_thread is not None:
            server_thread.stop()
            server_thread.join(timeout=5.0)
        system_router.RELEASE_INSTANCE_LOCK_HOOK = None
        system_router.ACQUIRE_INSTANCE_LOCK_HOOK = None
        release_instance_lock()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback

        logger.exception("Unhandled error in desktop_app")
        err_msg = traceback.format_exc()
        try:
            (LOG_DIR / "desktop_error.log").write_text(err_msg, encoding="utf-8")
        except Exception:
            pass
        raise
