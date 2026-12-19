# Security Policy

## Supported Versions

Only the latest `4.5.x` release receives security fixes.

| Version | Supported |
| :--- | :---: |
| `4.5.x` | Yes |
| `< 4.5` | No |

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report vulnerabilities privately through one of these channels:
- **GitHub Private Vulnerability Reporting** (Security tab → *Report a vulnerability* on `Gorkem-Taha/G-Toolbox`), or
- Direct private email to the maintainer (`gorkemtaha1000@gmail.com`).

Please include:
- A clear description of the vulnerability and its potential impact.
- Step-by-step reproduction instructions or a minimal proof of concept.
- Affected G-Toolbox version, OS/platform (Windows, Linux AppImage, Android, or source), and Python version.

You can expect an initial acknowledgement within **72 hours** and status updates as a fix is prepared and verified. Coordinated disclosure is appreciated until a patched release is available.

## Threat Model & Security Boundaries

G-Toolbox is designed as a **local-first desktop toolkit**:

- **Loopback by default:** The server binds to `127.0.0.1` unless *LAN access* is explicitly enabled. Cross-site browser requests are blocked via `Origin` / `Sec-Fetch-Site` checks, and `Host` headers are validated against loopback/local targets to defend against DNS rebinding.
- **Opt-in LAN pairing:** When LAN access is enabled, remote devices (e.g. the Android client or a phone browser) must authenticate with a pairing token (`HttpOnly` cookie or `X-GToolbox-Token` header), which can be rotated at any time.
- **Host-only operations:** Actions that modify the host machine — native Save As dialogs, in-app updates, AI runtime installation/model deletion, VRAM purge, yt-dlp updates, and process restarts — are restricted to loopback requests only.
- **Supply chain & downloads:** Remote downloads enforce verified HTTPS. Portable Python runtimes, core lockfile dependencies, bundled AppImage components (CPython, LGPL FFmpeg, type2 runtime), and AI model weights are verified against pinned SHA-256 hashes; the Windows VC++ Redistributable installer requires a valid Microsoft Authenticode signature.
- **Out of scope:** G-Toolbox does not defend against an already-compromised local user account with read/write access to the user's own files or process memory.

## Verifying Official Releases (Ed25519)

Every official GitHub Release ships `SHA256SUMS` and an Ed25519 signature `SHA256SUMS.sig`, verifiable against the repository's public key ([`release-signing-key.pub.pem`](release-signing-key.pub.pem)):

```bash
# 1. Verify the Ed25519 signature over SHA256SUMS (OpenSSL 3)
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin \
        -in SHA256SUMS -sigfile SHA256SUMS.sig

# 2. Verify downloaded release artifacts against SHA256SUMS
sha256sum --ignore-missing -c SHA256SUMS
```

The in-app updater refuses any release whose `SHA256SUMS` is missing, unsigned, fails Ed25519 verification, or fails version/rollback validation. Note that AppImageUpdate `.zsync` delta updates rely on unsigned SHA-1 block checksums; for full cryptographic verification, download the AppImage directly from GitHub Releases and verify it with `SHA256SUMS` + `SHA256SUMS.sig`.
