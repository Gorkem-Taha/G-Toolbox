# G-Toolbox

[![Latest Release](https://img.shields.io/github/v/release/Gorkem-Taha/G-Toolbox?color=2ea043)](https://github.com/Gorkem-Taha/G-Toolbox/releases/latest)
[![Tests](https://img.shields.io/github/actions/workflow/status/Gorkem-Taha/G-Toolbox/tests.yml?branch=main&label=tests)](https://github.com/Gorkem-Taha/G-Toolbox/actions/workflows/tests.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab)](https://www.python.org/downloads/)
[![License: CC BY-NC 4.0](https://img.shields.io/badge/license-CC%20BY--NC%204.0-b91c1c)](LICENSE)

G-Toolbox is a local desktop and web toolkit for media processing, document utilities, file encryption, and on-device AI inference. All processing runs on your own machine—no cloud uploads, accounts, or API keys are required. Optional LAN pairing allows an Android device or mobile browser on the same Wi-Fi network to use the host computer as a backend.

> **License notice:** G-Toolbox is licensed under [CC BY-NC 4.0](LICENSE) (free for personal and educational use; commercial use requires a separate license from the author). Bundled FFmpeg in the Linux AppImage uses an LGPL-2.1+ build. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for component licenses.

![G-Toolbox interface](./static/menu.png?v=2)

## Contents

- [Tools](#tools)
- [Installation](#installation)
- [CLI Options and Environment Variables](#cli-options-and-environment-variables)
- [AI Engines and Hardware](#ai-engines-and-hardware)
- [Security and Privacy Architecture](#security-and-privacy-architecture)
- [Verifying Releases](#verifying-releases)
- [Development and Building](#development-and-building)
- [Troubleshooting](#troubleshooting)
- [License](#license)

---

## Tools

Core media, document, and encryption tools work immediately after installation. AI tools require installing the optional AI runtime from inside the application (or via `requirements-ai.txt`).

| Tool | Capabilities | Engine | Requires AI Runtime |
| :--- | :--- | :--- | :---: |
| **Media Converter** | Image (`png`, `jpg`, `webp`, `bmp`, `gif`, `ico`, `tif`) and audio/video (`mp4`, `mkv`, `webm`, `avi`, `mov`, `mp3`, `wav`, `flac`, `ogg`, `m4a`) conversion | Pillow, FFmpeg | No |
| **Video Downloader** | Video and MP3 extraction from supported sites (single-item mode, size-capped) | yt-dlp, FFmpeg | No |
| **Vault** | AES-256 encryption and decryption for single files or directory archives (`.enc`) | pyAesCrypt (AES Crypt v2) | No |
| **Metadata Cleaner** | Inspects and strips EXIF, GPS, XMP, and comments while preserving pixel data, animation frames, and JPEG quality | Pillow | No |
| **GIF / WebP Maker** | Converts video clips to palette-optimized animated GIF or animated WebP | FFmpeg | No |
| **Subtitle Burner** | Hardcodes `.srt`, `.vtt`, `.ass`, and `.ssa` subtitles (including automatic UTF-8 transcoding for non-UTF-8 files) | FFmpeg (`libass`) | No |
| **PDF Toolkit** | Merges multiple PDFs, extracts page ranges (e.g., `1-3, 5, 8-`), and extracts plain text | pypdf | No |
| **Audio Effects** | Slowed + reverb, nightcore, and custom tempo/pitch chains using probed input sample rates | FFmpeg | No |
| **Noise Cleaner** | Adaptive FFT noise reduction (`afftdn`) with optional voice-band filter for audio and video | FFmpeg | No |
| **Background Remover** | Foreground extraction to transparent PNG | U²-Net (`rembg`) | Yes |
| **Magic Eraser** | Mask-based object, text, and watermark removal | LaMa | Yes |
| **Image Upscaler** | 2× and 4× super-resolution (general photo and anime models), EXIF orientation and alpha preservation | Real-ESRGAN | Yes |
| **Vocal Separator** | Vocals/instrumental split or 4-stem separation packaged as a ZIP | Demucs (`htdemucs`) | Yes |
| **Transcriber** | Speech-to-text output in TXT, SRT, WebVTT, or JSON | faster-whisper | Yes |

---

## Installation

Prebuilt binaries are published on [GitHub Releases](https://github.com/Gorkem-Taha/G-Toolbox/releases/latest) alongside signed `SHA256SUMS` manifests.

### Windows 10 / 11 (x64)

Asset: `G-Toolbox-v<version>-Windows.zip`

1. Extract the archive to a user-writable folder (for example, `Documents\G-Toolbox`). Avoid read-only locations such as `C:\Program Files`.
2. Run `G-Toolbox.exe`. Because the launcher binary is not commercially code-signed, Windows SmartScreen may prompt for confirmation (*More info → Run anyway*).
3. On first launch, the setup wizard downloads a hash-verified portable Python 3.11.9 (amd64) runtime, verifies the 64-bit Visual C++ Redistributable if missing, and installs the exact pinned dependencies from `requirements-desktop.lock`.
   - Selecting *Download AI Engine* during setup installs the Python AI libraries (`torch`, `realesrgan`, `rembg`, `simple-lama-inpainting`, `faster-whisper`, `demucs`). Model weights (~460 MB) are downloaded and hash-verified separately from the in-app AI Setup panel or on first use.
4. A Start Menu shortcut is created automatically.

All runtime data (Python environment, settings, token, uploads, models) stays inside the extracted directory unless `GTOOLBOX_DATA_DIR` is set. To uninstall, delete the folder and remove the Start Menu shortcut (the launcher also writes `HKCU\Software\Microsoft\Windows\CurrentVersion\App Paths\G-Toolbox.exe`).

### Linux (x86_64 AppImage)

Asset: `G-Toolbox-x86_64.AppImage` (requires glibc 2.28 or newer)

The AppImage bundles Python 3.11, all locked core dependencies, and a pinned static LGPL FFmpeg build.

```bash
chmod +x G-Toolbox-x86_64.AppImage
./G-Toolbox-x86_64.AppImage
```

- Launches the local server and opens the interface in your default browser while keeping a lightweight control window open (re-open UI, native Save As dialogs, theme detection, clean shutdown).
- Persistent user data (settings, pairing token, models, optional AI packages) is stored in `~/.local/share/g-toolbox`.
- Built with the static type2 runtime (`libfuse2` is not required). On environments without FUSE (such as minimal containers), run `./G-Toolbox-x86_64.AppImage --appimage-extract-and-run`.
- Delta updates via [AppImageUpdate](https://github.com/AppImageCommunity/AppImageUpdate) are supported through the embedded `.zsync` update info. Note that `.zsync` updates rely on GitHub HTTPS and SHA-1 block hashes without Ed25519 verification; for cryptographically verified updates, download directly from GitHub Releases and check `SHA256SUMS` + `SHA256SUMS.sig`.

### Android Client

Asset: `G-Toolbox.apk` (Android 7.0 / API 24+)

The Android application connects over local Wi-Fi to G-Toolbox running on your PC so heavy media and AI workloads execute on desktop hardware.

1. On the host computer, open **Device Mode** in the top-right corner, enable **LAN Access**, and restart G-Toolbox.
2. Install `G-Toolbox.apk` on your phone (or open the pairing URL directly in a mobile browser).
3. Scan the QR code shown in the host's Device Mode dialog (or paste the pairing URL). Both devices must be on the same local network.

### From Source

Requires Python 3.11+ and `ffmpeg` / `ffprobe` on `PATH`.

```bash
git clone https://github.com/Gorkem-Taha/G-Toolbox.git
cd G-Toolbox
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install --require-hashes -r requirements-desktop.lock

# Native desktop window (pywebview) or control window
python desktop_app.py

# Headless / browser server mode
python main.py
```

To install optional AI dependencies manually:

```bash
pip install -r requirements-ai.txt
```

---

## CLI Options and Environment Variables

### Command-line Flags

| Entry Point | Flag | Description |
| :--- | :--- | :--- |
| `main.py` | `--port <1-65535>` | TCP port to bind (default: `8000`) |
| `main.py`, `desktop_app.py` | `--lan` | Bind to `0.0.0.0` and allow paired LAN clients |
| `main.py`, `desktop_app.py` | `--no-browser` | Start without automatically opening a browser tab |
| `G-Toolbox.exe` (Windows) | `--web`, `-w` | Launch `main.py` in browser/console mode instead of the desktop wrapper; forwards `--port`, `--lan`, and `--no-browser` |

### Environment Variables

| Variable | Purpose |
| :--- | :--- |
| `GTOOLBOX_DATA_DIR` | Overrides the writable directory used for settings, `.gtoolbox_token`, logs, temporary uploads/downloads, and downloaded AI models |
| `GTOOLBOX_PIP_TARGET` | Directory where on-demand AI Python packages are installed (used by the Linux AppImage) |
| `GTOOLBOX_LAN` | Set to `1`, `true`, or `yes` to enable LAN access without passing `--lan` |
| `GTOOLBOX_SIGNING_KEY_PASSWORD` | Passphrase for an encrypted Ed25519 private key when running `scripts/sign_release.py` |

---

## AI Engines and Hardware

The in-app **AI Setup** dialog installs PyTorch and the AI libraries, then downloads and verifies core model weights (~460 MB total). Use **Purge VRAM** to unload cached models from memory and **Delete AI Models** to reclaim disk space.

| Engine | Approximate Model Size | CPU Notes |
| :--- | :--- | :--- |
| Real-ESRGAN (General + Anime) | 67 MB + 18 MB | Supported; slow on high-resolution images |
| LaMa (Magic Eraser) | ~198 MB | Supported |
| U²-Net (Background Remover) | ~176 MB | Fast on modern CPUs |
| faster-whisper (Transcriber) | 75 MB (`tiny`) – ~3 GB (`large-v3`), per selected model | Supported (INT8 quantization) |
| Demucs (`htdemucs`) | Downloaded on first run | Supported (several minutes per track) |

**NVIDIA CUDA acceleration:** Automated setup installs CPU PyTorch for broad compatibility. On systems with an NVIDIA GPU, install a CUDA build of PyTorch—for example, on Windows from the G-Toolbox directory:

```powershell
runtime\python.exe -m pip install --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/cu124
```

Maxwell, Pascal, and GTX 16xx GPUs (compute capability < 7.5) automatically fall back to FP32 in Real-ESRGAN to avoid broken FP16 output.

**Recommended hardware:** 8 GB RAM (16 GB for Demucs) and at least 10 GB free disk space when using AI tools.

---

## Security and Privacy Architecture

- **Loopback-only by default:** The FastAPI server binds strictly to `127.0.0.1` unless LAN access is explicitly enabled.
- **Cross-origin and DNS-rebinding defense:** Requests are validated against `Host`, `Origin`, `Sec-Fetch-Site`, and `Referer` rules; untrusted origins and non-local/public `Host` headers are rejected.
- **Opt-in LAN pairing:** Remote access requires a 256-bit pairing token stored with `0600` permissions (`.gtoolbox_token`), exchanged for an `HttpOnly; SameSite=Strict` cookie and rotatable at any time. The Service Worker never caches pairing query URLs or redirected responses.
- **Host-only administrative routes:** Endpoints that interact with the host OS—native file dialogs, application updates, AI package installation/deletion, VRAM purge, restart-as-admin, and on-demand model downloads—are restricted to loopback requests.
- **Input and resource bounds:** Uploads enforce streaming byte limits, archive paths are sanitized against Zip-Slip (including drive-letter prefixes), image/animation/PDF parsers enforce pixel, frame, and page ceilings, and `yt-dlp` URLs are validated against private, loopback, link-local, and non-HTTP(S) targets to prevent SSRF.
- **Verified downloads and signed updates:** Outbound downloads enforce HTTPS without downgrade redirects. Portable Python and core AI weights are verified against pinned SHA-256 hashes. Windows in-app updates require a valid Ed25519 signature ([release-signing-key.pub.pem](release-signing-key.pub.pem)) over `SHA256SUMS` and verify that the signed manifest version is strictly newer than the installed version (preventing downgrade/rollback attacks).
- **Zero OS tampering:** G-Toolbox never adds Windows Defender exclusions or alters system firewall rules.

To report a vulnerability privately, see [SECURITY.md](SECURITY.md).

---

## Verifying Releases

Every GitHub release includes `SHA256SUMS` and a detached Ed25519 signature `SHA256SUMS.sig` generated with [release-signing-key.pub.pem](release-signing-key.pub.pem).

```bash
# 1. Verify the manifest signature (OpenSSL 3.x)
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin \
  -in SHA256SUMS -sigfile SHA256SUMS.sig

# 2. Verify downloaded release files against the manifest
sha256sum --ignore-missing -c SHA256SUMS
```

---

## Development and Building

### Repository Structure

```text
main.py                        CLI and ASGI entry point (uvicorn main:app)
desktop_app.py                 Desktop launcher (pywebview / Tk control window)
gtoolbox/
  __init__.py                  Single source of truth for __version__
  app.py                       FastAPI assembly, middleware, lifespan, exception handlers
  config.py                    Paths (GTOOLBOX_DATA_DIR), atomic settings, limits
  security.py                  Access guard, Host/Origin checks, pairing token lifecycle
  net.py                       HTTPS-only client, SSRF URL validator, Authenticode check
  files.py                     Filename/archive sanitization, upload limits, cleanup, progress
  media.py                     FFmpeg and Pillow processing primitives
  ai.py                        Model registry (pinned hashes), runtime setup, locked caches
  downloads.py                 yt-dlp task registry and options
  dialogs.py                   Native Save As integration
  updates.py                   Ed25519 manifest verification, anti-rollback, atomic staging
  routers/                     system, media, ai, video, documents, updates
templates/, static/            Offline-first web UI, PWA manifest, Service Worker, vendored assets
launcher/                      Windows x64 launcher (C#, .NET Framework 4.8)
android/                       Android WebView client (Java, Gradle, ProGuard)
packaging/linux/               AppStream metainfo and desktop entry
scripts/                       AppImage/Windows builders, lockfile compiler, release signer, asset vendors
tests/                         pytest test suite (security, supply chain, media, routes, desktop, offline, version)
```

Shared mutable state (loaded AI libraries, model caches, pairing token) is owned by its defining module and accessed via module attributes (e.g., `ai.torch`, `security.ACCESS_TOKEN`) rather than copied with `from ... import ...`.

### Local Verification

```bash
python -m venv .venv
source .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock

# Tests (requires ffmpeg on PATH)
pytest -q

# Static checks
python -m pyflakes gtoolbox main.py desktop_app.py tests scripts/sign_release.py scripts/build_windows_bundle.py
node --check static/js/app.js && node --check static/sw.js
node --check scripts/vendor_fontawesome.mjs && node --check scripts/vendor_fonts.mjs
bash -n scripts/build_appimage.sh scripts/lock_requirements.sh
```

### Rebuilding Assets, Lockfiles, and Packages

```bash
# Rebuild vendored Tailwind CSS, Font Awesome, and fonts
npm ci && npm run build

# Regenerate universal hash-pinned lockfiles (Python 3.11+, requires uv)
scripts/lock_requirements.sh

# Linux AppImage -> dist/G-Toolbox-x86_64.AppImage
scripts/build_appimage.sh

# Windows portable bundle -> dist/G-Toolbox-v<version>-Windows.zip (requires .NET SDK)
python scripts/build_windows_bundle.py

# Android APK (requires JDK 17 and Android SDK)
(cd android && ./gradlew assembleDebug)
```

### Release Workflow

1. Update `__version__` in `gtoolbox/__init__.py` (the single version source read by Python, Android Gradle, and Linux packaging; keep `launcher/G-Toolbox.Launcher.csproj` metadata in sync), commit, and push a `v<version>` tag.
2. The `Release` workflow runs tests, builds Windows, Linux AppImage, and Android artifacts, and publishes a draft release.
3. If `RELEASE_SIGNING_KEY` is kept offline rather than stored as a repository secret, download the draft artifacts locally, run:
   ```bash
   python scripts/sign_release.py <release-artifacts-dir>
   ```
   and upload **both** the regenerated `SHA256SUMS` and `SHA256SUMS.sig` to the draft before publishing. The in-app updater refuses unsigned releases.
4. For release-signed Android APKs in CI, configure `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, and `ANDROID_KEY_PASSWORD`.

---

## Troubleshooting

- **Windows SmartScreen warning:** Expected for unsigned open-source executables. Verify the archive against `SHA256SUMS` + `SHA256SUMS.sig`, then choose *More info → Run anyway*.
- **Windows Smart App Control blocks `torch/lib/c10.dll` (`WinError 4551`):** Core non-AI tools continue working normally; AI tools require allowing unsigned native Python wheels or running in a Windows configuration where Smart App Control is not enforcing blocks on local pip wheels.
- **Linux AppImage fails with FUSE error:** Run with `./G-Toolbox-x86_64.AppImage --appimage-extract-and-run`.
- **Phone cannot reach host over LAN:** Confirm LAN Access is enabled and the host was restarted, both devices are on the same Wi-Fi subnet (no AP client isolation), and your OS firewall permits inbound TCP traffic on the configured port (default `8000`). If the pairing token was rotated, the Android client automatically returns to the pairing screen to scan the new QR code.
- **Source install reports missing FFmpeg:** Install FFmpeg via your system package manager (`apt`, `pacman`, `brew`, `winget`) and ensure both `ffmpeg` and `ffprobe` are on `PATH`.

---

## License

Copyright © [Görkem Taha](https://github.com/Gorkem-Taha). Licensed under [CC BY-NC 4.0](LICENSE).

Third-party libraries, the bundled LGPL-2.1+ FFmpeg build, vendored fonts/icons, and AI model licenses are documented in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Users are solely responsible for complying with applicable laws and website terms of service when downloading media.
