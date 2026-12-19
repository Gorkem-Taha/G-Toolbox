"""Access control: loopback/LAN policy, pairing token, cross-site and DNS-rebinding guards."""

import hmac
import html
import ipaddress
import os
import posixpath
import re
import secrets
import socket
import threading
import urllib.parse
import uuid
from typing import Optional

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .config import TOKEN_PATH, lan_access_enabled, logger


TOKEN_COOKIE = "gt_token"
_TOKEN_LOCK = threading.Lock()


# Endpoints that touch the host desktop, install software, free VRAM or delete data:
# never reachable from another device, even with a valid token.
LOOPBACK_ONLY_PATHS = {
    "/api/save-task-file",
    "/api/save-blob-file",
    "/api/restart-as-admin",
    "/api/open-security-settings",
    "/api/purge-vram",
    "/apply-update",
    "/api/install-ai-models",
    "/api/delete-ai-models",
    "/update-ytdlp",
    "/api/lan-access",
}

_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_IPV6_HOST_RE = re.compile(r"^\[([^\]]+)\](?::(\d{1,5}))?$")
_HOST_PORT_RE = re.compile(r"^([^:\[\]]+)(?::(\d{1,5}))?$")


def _write_token_atomic(tok: str) -> None:
    """Atomically writes the pairing token with 0o600 permissions (no TOCTOU window)."""
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = TOKEN_PATH.parent / f".gtoolbox_token.{uuid.uuid4().hex[:8]}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    mode = 0o600 if os.name == "posix" else 0o666
    fd = None
    try:
        fd = os.open(str(tmp_path), flags, mode)
        with os.fdopen(fd, "wb") as f:
            fd = None
            f.write(tok.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, TOKEN_PATH)
    except Exception:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _load_or_create_token() -> str:
    with _TOKEN_LOCK:
        try:
            tok = TOKEN_PATH.read_text(encoding="utf-8").strip()
            if len(tok) >= 20:
                if os.name == "posix":
                    try:
                        os.chmod(TOKEN_PATH, 0o600)
                    except OSError:
                        pass
                return tok
        except Exception:
            pass
        tok = secrets.token_urlsafe(24)
        try:
            _write_token_atomic(tok)
        except Exception as e:
            logger.warning(f"Could not persist pairing token: {e}")
        return tok


ACCESS_TOKEN = _load_or_create_token()


def rotate_access_token() -> str:
    """Atomically replaces the pairing token; every paired device must pair again."""
    global ACCESS_TOKEN
    with _TOKEN_LOCK:
        tok = secrets.token_urlsafe(24)
        try:
            _write_token_atomic(tok)
        except Exception as e:
            logger.warning(f"Could not persist rotated pairing token: {e}")
        ACCESS_TOKEN = tok
        return ACCESS_TOKEN


def _is_loopback(host: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(host.split("%", 1)[0])
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            return ip_obj.ipv4_mapped.is_loopback
        return ip_obj.is_loopback
    except ValueError:
        return False


def _local_interface_ips() -> set[str]:
    """Returns IP addresses currently assigned to host network interfaces."""
    ips: set[str] = set()
    try:
        import psutil
        for addrs in psutil.net_if_addrs().values():
            for addr in addrs:
                if addr.family in (socket.AF_INET, socket.AF_INET6) and addr.address:
                    ips.add(addr.address.split("%", 1)[0].lower())
    except Exception:
        pass
    return ips


def _host_header_allowed(host_header: str) -> bool:
    """Strictly validates the HTTP Host header against DNS rebinding and malformed host/port syntax."""
    if not host_header or any(c.isspace() or ord(c) < 32 for c in host_header):
        return False

    if host_header.startswith("["):
        m = _IPV6_HOST_RE.match(host_header)
        if not m:
            return False
        hostname, port_str = m.group(1), m.group(2)
        if port_str is not None:
            port = int(port_str)
            if not (1 <= port <= 65535):
                return False
        try:
            ip_obj = ipaddress.IPv6Address(hostname.split("%", 1)[0])
        except ValueError:
            return False
    else:
        m = _HOST_PORT_RE.match(host_header)
        if not m:
            return False
        hostname, port_str = m.group(1), m.group(2)
        if port_str is not None:
            port = int(port_str)
            if not (1 <= port <= 65535):
                return False
        if hostname.lower() == "localhost":
            return True
        try:
            ip_obj = ipaddress.ip_address(hostname)
        except ValueError:
            return False

    if ip_obj.is_loopback:
        return True
    if lan_access_enabled():
        if ip_obj.is_private or ip_obj.is_link_local:
            return True
        if str(ip_obj).lower() in _local_interface_ips():
            return True
    return False


def _normalize_request_path(raw_path: str) -> str:
    """Normalizes URL paths (collapsing duplicate slashes and dot segments) for policy checks."""
    norm = posixpath.normpath(raw_path or "/")
    norm = "/" + norm.lstrip("/")
    return norm.rstrip("/") or "/"


def _token_valid(candidate: Optional[str]) -> bool:
    if not candidate:
        return False
    with _TOKEN_LOCK:
        current = ACCESS_TOKEN
    return hmac.compare_digest(candidate, current)


def _deny(status: int, message: str, request: Request):
    if "text/html" in request.headers.get("accept", ""):
        return HTMLResponse(
            status_code=status,
            content=(
                "<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
                "<title>G-Toolbox</title></head><body style='font-family:sans-serif;background:#0d1117;color:#c9d1d9;padding:30px;'>"
                f"<h2>G-Toolbox</h2><p>{html.escape(message)}</p></body></html>"
            ),
        )
    return JSONResponse(status_code=status, content={"success": False, "message": message})


async def access_guard(request: Request, call_next):
    client_host = request.client.host if request.client else ""
    is_local = _is_loopback(client_host)
    host_header = request.headers.get("host", "")

    if not _host_header_allowed(host_header):
        return _deny(403, "Invalid Host header.", request)

    expected_origin = f"{request.url.scheme}://{host_header}".lower()
    sec_fetch_site = request.headers.get("sec-fetch-site")
    origin = request.headers.get("origin")

    if (sec_fetch_site and sec_fetch_site.strip().lower() == "cross-site") or (
        origin is not None and origin.strip().lower() != expected_origin
    ):
        return _deny(403, "Cross-site requests are not allowed.", request)

    # Fallback CSRF check on mutating requests when both Origin and Sec-Fetch-Site are absent.
    if request.method in _MUTATING_METHODS and origin is None and sec_fetch_site is None:
        referer = request.headers.get("referer")
        if referer:
            parsed_ref = urllib.parse.urlsplit(referer)
            ref_origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}".lower()
            if ref_origin != expected_origin:
                return _deny(403, "Cross-site requests are not allowed.", request)

    if not is_local:
        if not lan_access_enabled():
            return _deny(403, "LAN access is disabled on this G-Toolbox instance.", request)
        norm_path = _normalize_request_path(request.url.path)
        if norm_path in LOOPBACK_ONLY_PATHS:
            return _deny(403, "This action is only available on the host computer.", request)

        query_token = request.query_params.get("token")
        if request.method == "GET" and _token_valid(query_token):
            # Pairing link: store the token in an HttpOnly cookie and always redirect to "/".
            with _TOKEN_LOCK:
                tok = ACCESS_TOKEN
            resp = RedirectResponse(url="/", status_code=303)
            resp.set_cookie(
                TOKEN_COOKIE, tok, max_age=365 * 24 * 3600,
                httponly=True, samesite="strict", path="/",
            )
            return resp

        cookie_token = request.cookies.get(TOKEN_COOKIE)
        header_token = request.headers.get("x-gtoolbox-token")
        if not (_token_valid(cookie_token) or _token_valid(header_token)):
            return _deny(
                401,
                "Pairing required. Open G-Toolbox on your computer, go to the device mode "
                "window and open the pairing link shown there on this device.",
                request,
            )

    return await call_next(request)


def get_lan_ip() -> str:
    """Detects the primary LAN IPv4 address of the host machine (with offline interface fallback)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(1.0)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass

    # Fallback for offline LANs without internet routing
    try:
        import psutil
        fallback_ip = None
        for addrs in psutil.net_if_addrs().values():
            for addr in addrs:
                if addr.family != socket.AF_INET or not addr.address:
                    continue
                try:
                    ip_obj = ipaddress.IPv4Address(addr.address)
                except ValueError:
                    continue
                if ip_obj.is_loopback or ip_obj.is_link_local:
                    continue
                if ip_obj.is_private:
                    return str(ip_obj)
                if fallback_ip is None:
                    fallback_ip = str(ip_obj)
        if fallback_ip:
            return fallback_ip
    except Exception:
        pass

    return "127.0.0.1"
