"""HTTPS downloads with verification always on; SSRF URL validation; hashing; Authenticode checks."""

import functools
import hashlib
import ipaddress
import os
import socket
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Union

from .config import logger


_ORIG_URLOPEN = urllib.request.urlopen


@functools.lru_cache(maxsize=1)
def _tls_context() -> ssl.SSLContext:
    """Cached verified TLS context. Uses certifi's CA bundle when available (fresh Windows
    installs often lack intermediate CAs), otherwise the system store."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


class _HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuses any HTTP redirect whose target is not https:// (prevents downgrade or file:// redirects)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        scheme = urllib.parse.urlsplit(resolved).scheme.lower()
        if scheme != "https":
            raise urllib.error.URLError(f"Refusing redirect to non-HTTPS URL scheme: {scheme or 'unknown'}")
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _build_https_opener(ctx: ssl.SSLContext) -> urllib.request.OpenerDirector:
    """Constructs an OpenerDirector that ONLY supports https:// (no http://, file://, ftp://)."""
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.UnknownHandler())
    opener.add_handler(urllib.request.HTTPSHandler(context=ctx))
    opener.add_handler(_HttpsOnlyRedirectHandler())
    opener.add_handler(urllib.request.HTTPErrorProcessor())
    opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
    return opener


def _safe_urlopen(req: Union[urllib.request.Request, str], timeout: int = 180):
    """Opens an https:// URL with certificate verification always on and no scheme downgrade."""
    url_str = req.full_url if isinstance(req, urllib.request.Request) else str(req)
    scheme = urllib.parse.urlsplit(url_str).scheme.lower()
    if scheme != "https":
        raise ValueError(f"Only https:// URLs are permitted (got {scheme or 'empty'}).")

    ctx = _tls_context()
    try:
        # Preserve monkeypatchability of urllib.request.urlopen in unit tests while
        # enforcing an HTTPS-only OpenerDirector in normal execution.
        if urllib.request.urlopen is not _ORIG_URLOPEN:
            return urllib.request.urlopen(req, timeout=timeout, context=ctx)
        opener = _build_https_opener(ctx)
        return opener.open(req, timeout=timeout)
    except Exception as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            raise RuntimeError(
                "TLS certificate verification failed. Check the system date/time, antivirus HTTPS "
                "scanning or a proxy intercepting the connection, then try again."
            ) from e
        raise


def _is_blocked_ip(ip_obj: Union[ipaddress.IPv4Address, ipaddress.IPv6Address]) -> bool:
    """Returns True for loopback, private, link-local, multicast, reserved, unspecified or non-global IPs."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return (
        ip_obj.is_loopback
        or ip_obj.is_private
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    )


def validate_public_http_url(url: str) -> str:
    """Validates that `url` is a public http(s) URL safe against SSRF and yt-dlp search prefixes.

    Raises ValueError if the URL is malformed, uses a disallowed scheme, targets a local/private
    hostname, or resolves via DNS to any loopback/private/link-local/reserved IP address.
    """
    cleaned = str(url or "").strip()
    if not cleaned or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ValueError("Invalid URL.")
    if len(cleaned) > 4096:
        raise ValueError("URL is too long.")

    parsed = urllib.parse.urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError("Only http:// and https:// URLs are allowed.")
    if not parsed.netloc:
        raise ValueError("URL must include a hostname.")

    try:
        port = parsed.port
    except ValueError as e:
        raise ValueError("Invalid port in URL.") from e

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("URL must include a valid hostname.")
    if hostname in ("localhost", "ip6-localhost", "ip6-loopback") or hostname.endswith(
        (".localhost", ".local", ".internal")
    ):
        raise ValueError("Local network hostnames are not allowed.")

    # Direct IP literal check
    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_blocked_ip(ip_literal):
            raise ValueError("URLs pointing to loopback or private IP addresses are not allowed.")
        return cleaned

    # DNS resolution check (reject if any returned address is non-public)
    target_port = port or (443 if scheme == "https" else 80)
    try:
        addr_infos = socket.getaddrinfo(hostname, target_port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise ValueError(f"Could not resolve hostname '{hostname}'.") from e

    if not addr_infos:
        raise ValueError(f"Hostname '{hostname}' did not resolve to any address.")

    for _family, _socktype, _proto, _canonname, sockaddr in addr_infos:
        raw_ip = sockaddr[0]
        # Strip IPv6 zone identifier if present (e.g. fe80::1%eth0)
        raw_ip = raw_ip.split("%", 1)[0]
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
        except ValueError:
            raise ValueError("Resolved to an invalid IP address.")
        if _is_blocked_ip(ip_obj):
            raise ValueError("URLs resolving to loopback or private network addresses are not allowed.")

    return cleaned


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def powershell_exe() -> str:
    """Returns the absolute path to Windows PowerShell to avoid PATH hijacking."""
    sys_root = os.environ.get("SystemRoot", r"C:\Windows")
    candidate = Path(sys_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(candidate)


def verify_authenticode_microsoft(exe_path: Path) -> bool:
    """Windows only: True if exe_path has a valid Authenticode signature by Microsoft rooted at a Microsoft CA."""
    if sys.platform != "win32":
        return False
    ps = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:GT_VERIFY_PATH; "
        "if ($s.Status -ne 'Valid' -or -not $s.SignerCertificate) { 'BAD:' + $s.Status; exit 0 } "
        "$subjOk = $s.SignerCertificate.Subject -match '(^|,\\s*)O=(\"?)(Microsoft Corporation)\\2(,|$)'; "
        "$chain = New-Object System.Security.Cryptography.X509Certificates.X509Chain; "
        "$chainOk = $chain.Build($s.SignerCertificate); "
        "$root = if ($chain.ChainElements.Count -gt 0) { $chain.ChainElements[$chain.ChainElements.Count - 1].Certificate } else { $null }; "
        "$rootOk = ($null -ne $root) -and ($root.Subject -match '(^|,\\s*)(CN|O)=.*Microsoft'); "
        "if ($subjOk -and $chainOk -and $rootOk) { 'OK' } else { 'BAD:UNTRUSTED_CHAIN' }"
    )
    try:
        res = subprocess.run(
            [powershell_exe(), "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=60,
            env=dict(os.environ, GT_VERIFY_PATH=str(exe_path)),
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return res.stdout.strip() == "OK"
    except Exception as e:
        logger.warning(f"Signature verification failed to run: {e}")
        return False
