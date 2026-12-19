// ═════════════════════════════════════════════════════════════════
// GLOBAL OPERATING MODE & API ROUTING
// ═════════════════════════════════════════════════════════════════
// Modes: 'pc' (use the G-Toolbox server this page was loaded from) or
// 'local' (client-side Canvas processing where possible).
let currentMode = localStorage.getItem('gtoolbox_mode') || 'pc';
if (currentMode !== 'pc' && currentMode !== 'local') currentMode = 'pc';
localStorage.removeItem('gtoolbox_server_url');

// Escapes text for safe interpolation into HTML templates.
function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, ch => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[ch]));
}

// Extracts a human-readable error message from a failed fetch Response.
async function extractErrorMessage(resp, fallback) {
    try {
        const data = await resp.json();
        return data.message || data.detail || data.error || fallback;
    } catch {
        try {
            const text = (await resp.text()).trim();
            return text || fallback;
        } catch {
            return fallback;
        }
    }
}

// Parses filename from a Content-Disposition response header.
function parseContentDispositionFilename(resp, fallback) {
    const cd = resp.headers.get("content-disposition") || "";
    const starMatch = cd.match(/filename\*\s*=\s*UTF-8''([^;\r\n]+)/i);
    if (starMatch && starMatch[1]) {
        try {
            const decoded = decodeURIComponent(starMatch[1].trim().replace(/^["']|["']$/g, ""));
            if (decoded) return decoded;
        } catch {
            // Fall through to plain filename parsing
        }
    }
    const match = cd.match(/filename\s*=\s*(?:"([^"]+)"|([^;\r\n]+))/i);
    if (match) {
        const name = (match[1] || match[2] || "").trim();
        if (name) return name;
    }
    return fallback;
}

// Validates that an external image/media URL uses http: or https:.
function isSafeHttpUrl(raw) {
    if (!raw || typeof raw !== 'string') return false;
    try {
        const u = new URL(raw, window.location.origin);
        return u.protocol === 'http:' || u.protocol === 'https:';
    } catch {
        return false;
    }
}

// Maps an image MIME type to a clean file extension.
function mimeToImageExt(mime, fallback = 'png') {
    const m = String(mime || '').toLowerCase().split(';')[0].trim();
    const map = {
        'image/png': 'png',
        'image/jpeg': 'jpg',
        'image/webp': 'webp',
        'image/bmp': 'bmp',
        'image/tiff': 'tiff',
        'image/gif': 'gif'
    };
    return map[m] || fallback;
}

// True when this page runs on the computer hosting G-Toolbox (desktop window or
// local browser). Only then may the server open a native "Save As" dialog: from a
// phone it would pop up on the PC instead.
const IS_HOST_PAGE = ['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname);

function getApiBaseUrl() {
    // The API is always same-origin: the server rejects cross-site requests.
    // To use another computer, the page navigates to that server instead.
    return '';
}

// Parses a user-typed server address. Returns a URL object or null.
function parseServerUrl(raw) {
    let value = String(raw || '').trim();
    if (!value) return null;
    if (!/^https?:\/\//i.test(value)) value = 'http://' + value;
    try {
        const u = new URL(value);
        return (u.protocol === 'http:' || u.protocol === 'https:') ? u : null;
    } catch (e) {
        return null;
    }
}

// Navigates to another G-Toolbox server (keeps ?token= pairing links). Returns true if navigating.
function navigateToServer(raw) {
    const u = parseServerUrl(raw);
    if (!u || u.origin === window.location.origin) return false;
    window.location.href = u.href;
    return true;
}

// Copies text to the clipboard, falling back to a hidden textarea + execCommand
// on plain-HTTP LAN origins where navigator.clipboard is unavailable.
function copyTextFallback(text) {
    return new Promise((resolve, reject) => {
        try {
            const ta = document.createElement('textarea');
            ta.value = text;
            ta.setAttribute('readonly', '');
            ta.style.position = 'fixed';
            ta.style.top = '-9999px';
            ta.style.left = '-9999px';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.focus();
            ta.select();
            const ok = document.execCommand('copy');
            document.body.removeChild(ta);
            if (ok) resolve();
            else reject(new Error('Copy command failed'));
        } catch (err) {
            reject(err);
        }
    });
}

function copyToClipboard(text) {
    const value = String(text ?? '');
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        return navigator.clipboard.writeText(value).catch(() => copyTextFallback(value));
    }
    return copyTextFallback(value);
}

const translations = {
    en: {
        app_title: "G-Toolbox | Premium Toolbox",
        app_desc: "Premium multi-purpose media & file processing tool.",
        hero_title: "The Only Place for All Your Files",
        hero_desc: "Process your media, documents, and files locally, securely, and at lightning speed with G-Toolbox. With zero data leak guarantee.",
        menu_converter: "Media Converter",
        desc_converter: "Convert your image, audio, and video files to any format in seconds. No limits, no waiting.",
        menu_bgremover: "Background Remover",
        desc_bgremover: "Flawlessly remove the background of your photos with advanced AI in a single click.",
        menu_videodownloader: "Video Downloader",
        desc_videodownloader: "Download videos from YouTube and other platforms in your desired quality and resolution, watermark-free.",
        menu_magic_eraser: "Magic Eraser",
        desc_magic_eraser: "Professionally erase unwanted objects, people, or text from your images with AI.",
        menu_upscaler: "Resolution Upscaler",
        desc_upscaler: "Make your low-quality photos up to 4X clearer and more detailed with AI.",
        menu_filevault: "Vault Creator",
        desc_filevault: "Create secure locked archives by encrypting your files and folders with military-grade AES-256.",
        menu_separator: "Vocal Separator",
        desc_separator: "Extract vocals and instrumental backing tracks from songs using Demucs AI.",
        menu_transcriber: "AI Transcriber",
        desc_transcriber: "Generate speech-to-text transcripts and SRT subtitles with Faster-Whisper.",
        menu_metadata: "EXIF & Privacy Cleaner",
        desc_metadata: "Inspect and strip GPS tags, camera model, and hidden metadata from photos.",
        menu_animator: "Video to GIF / WebP",
        desc_animator: "Extract video segments into high-quality animated GIFs or lightweight WebP files.",
        menu_subtitles: "Subtitle Burner",
        desc_subtitles: "Burn SRT or VTT subtitles directly into video with custom styling.",
        menu_pdftools: "PDF Toolkit",
        desc_pdftools: "Merge multiple PDFs, extract page ranges, or extract text into TXT.",
        menu_audiofx: "Audio Effects & Speed",
        desc_audiofx: "Slowed+Reverb, Nightcore, speed, tempo, and pitch manipulation.",
        menu_noisecleaner: "Noise Cleaner",
        desc_noisecleaner: "Remove background hiss, fan noise, and hum with adaptive FFT noise filtering.",
        btn_purge_vram: "Purge VRAM",
        btn_ai_models: "AI Models",
        btn_delete_ai_models: "Delete AI Models",
        confirm_delete_ai: "Are you sure you want to delete all local AI model weights from disk to free up space?",
        ai_deleted_msg: "AI models successfully deleted from disk.",
        ai_models_installed_all: "All Models Installed",
        models_installed_ok: "Installed",
        models_missing: "Not Installed",
        models_downloading: "Downloading models...",
        models_ready: "All AI Models Ready!",
        checking: "Checking...",
        loading: "Loading...",
        status_checking: "Checking status...",
        btn_change_server: "Change server",
        btn_rotate_token: "Rotate pairing key",
        btn_restart_admin: "Restart as Administrator",
        btn_open_security: "Open Windows Security",
        upscale_engine_title: "AI Processing Engine",
        upscale_model_photo: "Photo & Realistic",
        upscale_model_anime: "Anime & Digital Art",
        upscale_model_anime_desc: "Fast Anime 6B (Crisp lines)",
        fx_preset_fast_btn: "⚡ 1.25x Fast",
        fx_preset_reset_btn: "🔄 Standard (1.0x)",
        mode_badge_pc: "PC Server",
        mode_badge_local: "Local Device",
        unknown: "Unknown",
        btn_fullscreen: "Fullscreen",
        btn_go_tool: "Go to Tool",
        sidebar_tools: "Tools",
        sidebar_footer: "All files are processed locally",
        welcome_title: "Welcome",
        welcome_subtitle: "Select a tool from the left menu to start",
        global_progress_starting: "Starting process...",
        drop_file_here: "Drop Your File Here",
        drop_or_click: "or click to browse",
        target_format: "Select Target Format",
        search_format_placeholder: "Search target format...",
        btn_start_conversion: "Start Magic Conversion!",
        drop_image_here: "Drop Your Image Here",
        drop_or_click_image: "or click to select",
        brush_size: "Brush:",
        btn_clear: "Clear",
        btn_close: "Close",
        btn_magic_erase: "Erase Magically!",
        select_upscale_ratio: "Select Upscale Ratio",
        hd_quality: "HD Quality - Fast process",
        "4k_quality": "4K Quality - Maximum detail",
        upscale_processing: "AI is increasing pixels and sharpening...",
        process_takes_time: "This process may take a while",
        btn_start_upscale: "Start Magic Upscaling!",
        drop_bg_image: "Drag the image you want to remove the background from",
        drop_or_click_image_bg: "or click to select an image",
        badge_image: "Image",
        preview_original: "Original",
        preview_result: "Result",
        ai_processing: "AI is Processing...",
        removing_bg: "Removing background",
        btn_remove_bg: "Magic Remove Background",
        badge_ai_powered: "AI Powered",
        badge_transparent_png: "Transparent PNG Output",
        badge_auto_download: "Auto Download",
        video_link_placeholder: "Paste video link (YouTube, etc.)...",
        btn_fetch_info: "Fetch Info",
        fetching_video_info: "Fetching Video Info...",
        select_resolution: "Select Resolution",
        btn_start_download: "Start Download",
        video_processing: "Video is downloading and processing...",
        process_minutes: "This process may take a few minutes",
        badge_youtube_support: "YouTube Supported",
        badge_mp3_convert: "MP3 Conversion",
        badge_high_quality: "High Quality",
        vault_title: "Vault Creator (AES-256)",
        vault_desc: "Lock or decrypt your files via military-grade encryption.",
        vault_mode_file: "Select File",
        vault_mode_dir: "Select Folder",
        vault_drop_text: "Drop your files or folders here",
        vault_drop_click: "or click to select",
        btn_vault_clear: "Clear Selection",
        vault_pwd_placeholder: "Set / enter a secure password",
        btn_vault_encrypt: "Encrypt File",
        btn_vault_decrypt: "Unlock (Decrypt)",
        btn_sync_update: "🔄 Update System (Sync)",
        update_success_title: "Update Complete!",
        update_success_desc: "Please close the black screen (terminal) and restart the application for the changes to take effect.",

        // Tools 7-14 UI Keys
        separation_mode: "Separation Mode",
        separator_drop_title: "Drop Audio or Video File Here",
        separator_drop_sub: "or click to browse (MP3, WAV, MP4, etc.)",
        separator_2stems: "🎤 2 Stem (Vocals + Backing Track)",
        separator_4stems: "🥁 4 Stem (Vocals, Drums, Bass, Other)",
        btn_separate_stems: "Separate Vocals & Music",

        transcriber_drop_title: "Drop Media to Transcribe",
        transcriber_drop_sub: "Select audio or video file",
        transcriber_output_format: "Output Format",
        transcriber_format_txt: "📄 Plain Text (.txt)",
        transcriber_format_srt: "🎬 Subtitles with Timestamps (.srt)",
        transcriber_format_vtt: "🌐 WebVTT Subtitles (.vtt)",
        transcriber_format_json: "🔍 Structured JSON (.json)",
        transcriber_lang_label: "Language Selection",
        transcriber_lang_auto: "🌐 Auto Detect (Auto)",
        transcriber_btn_apply: "Generate Transcript / Subtitles",
        transcriber_preview: "Preview:",
        btn_copy: "Copy",

        metadata_drop_title: "Drop Photo to Strip Privacy Metadata",
        metadata_drop_sub: "Supports JPG, PNG, WebP, and TIFF",
        metadata_btn_inspect: "Scan Tags",
        metadata_btn_strip: "Reset EXIF & Download",
        metadata_detected_title: "Detected Metadata:",

        anim_drop_title: "Drop Video to Convert into Animation",
        anim_drop_sub: "Supports MP4, MOV, MKV, WebM",
        anim_label_start: "Start (sec / 00:00:00)",
        anim_label_duration: "Duration (seconds)",
        anim_label_fps: "FPS (Frame Rate)",
        anim_label_width: "Width (px)",
        anim_btn_gif: "🎞️ High Quality GIF",
        anim_btn_webp: "🚀 Optimized WebP (Smaller)",
        anim_btn_apply: "Generate Animation & Download",

        sub_title_video: "1. Select Video File",
        sub_video_types: "MP4, MKV, MOV, WebM",
        sub_title_sub: "2. Subtitle File (.srt, .vtt)",
        sub_sub_types: "SRT, VTT, or ASS",
        sub_fontsize_label: "Font Size",
        sub_fontcolor_label: "Font Color",
        sub_opt_small: "Small (18px)",
        sub_opt_standard: "Standard / Normal (24px)",
        sub_opt_large: "Large (32px)",
        sub_opt_xlarge: "Extra Large (40px)",
        sub_color_white: "⚪ White (Classic)",
        sub_color_yellow: "🟡 Yellow (Cinematic)",
        sub_color_cyan: "🔵 Cyan",
        sub_color_green: "🟢 Light Green",
        sub_apply_btn: "Burn Subtitles & Download",

        pdf_tab_merge: "Merge",
        pdf_tab_split: "Split",
        pdf_tab_text: "Extract Text",
        pdf_merge_drop_title: "Drop PDFs to Merge",
        pdf_merge_drop_sub: "Select multiple PDFs (Order is preserved)",
        pdf_merge_btn: "Merge All PDFs into Single File",
        pdf_split_drop_title: "Drop PDF File to Split",
        pdf_split_drop_sub: "Select a single PDF file",
        pdf_split_label: "Pages / Ranges to Extract:",
        pdf_split_placeholder: "e.g. 1-3, 5, 8-10 or just 2-4",
        pdf_split_hint: "Ranges can be comma separated. E.g.: '1-5' (first 5 pages) or '1,3,7'.",
        pdf_split_btn: "Extract Selected Pages as New PDF",
        pdf_text_drop_title: "Drop PDF to Extract Text",
        pdf_text_drop_sub: "All page text is converted into digital TXT format",
        pdf_text_btn: "Extract Text from PDF",
        pdf_text_preview: "Extracted Text Preview:",
        btn_download_txt: ".txt Download",

        fx_drop_title: "Drop Audio or Video to Apply Effects",
        fx_drop_sub: "Supports MP3, WAV, FLAC, M4A, MP4",
        fx_presets_label: "Quick Presets",
        fx_tempo_label: "Tempo / Speed:",
        fx_pitch_label: "Pitch:",
        fx_reverb_title: "Echo & Reverb Effect",
        fx_reverb_desc: "Adds spatial depth and cinematic acoustic ambience",
        fx_apply_btn: "Generate Audio with Effects & Download",
        fx_slow: "Slow",
        fx_fast: "Fast",
        fx_deep: "Deep",
        fx_high: "High",

        noise_drop_title: "Drop Media to Clean Noise",
        noise_drop_sub: "Cleans mic hiss, fan noise, and background hum",
        noise_strength_label: "Noise Reduction Strength:",
        noise_voice_focus_title: "Voice Focus & Clarity",
        noise_voice_focus_desc: "Cuts deep rumble and emphasizes speech frequencies",
        noise_apply_btn: "Clean Noise & Download",
        noise_light: "Light",
        noise_balanced: "Balanced",
        noise_heavy: "Heavy Filter",

        // Device Mode Modal
        device_modal_title: "Operating Mode & Mobile Link",
        device_modal_subtitle: "Mobile device and desktop connection configuration",
        badge_recommended: "Recommended",
        badge_offline: "Offline",
        mode_pc_title: "PC Server",
        mode_pc_desc: "Processes AI Upscaling, 4K video, and FFmpeg on your PC's GPU.",
        mode_local_title: "Local Device",
        mode_local_desc: "Uses mobile browser CPU. Basic media tools work even when PC is off.",
        label_pc_url: "PC Server URL (LAN / Wi-Fi or Tunnel):",
        btn_test_conn: "Test",
        title_mobile_qr: "To Open on Mobile Phone:",
        desc_mobile_qr: "Type this address in your phone browser on the same Wi-Fi:",
        title_local_active: "Phone CPU Active",
        desc_local_active: "Images are processed directly in your mobile browser (HTML5 Canvas). No server or internet needed.",
        cap_img_convert: "Image Format Conversion",
        cap_img_compress: "Image Compression",
        cap_exif_clean: "EXIF Cleaning",
        cap_heavy_ai: "Heavy AI (Requires PC)",
        btn_save_apply: "Save & Apply",

        // Dynamic messages
        processing: "Processing...",
        completed: "Completed!",
        failed: "Failed!",
        toast_success: "Success!",
        toast_error: "Error!",
        toast_info: "Info",
        toast_warning: "Warning",
        connecting: "Connecting...",
        poll_failed: "Progress poll failed",
        unsupported_format: "This file format is not supported yet.",
        no_format_found: "No such format found.",
        file_ready_select_target: "file loaded! Select a target format.",
        converting: "Converting...",
        conversion_failed: "Conversion failed.",
        conversion_success: "Conversion Successful!",
        local_convert_done: "[Local Device] Conversion complete:",
        image_load_failed: "Image could not be loaded.",
        image_encode_failed: "Image could not be encoded.",
        bg_removed_done: "Background removed successfully!",
        fetch_info_first: "Please fetch video info first.",
        stems_done: "Separation complete!",
        stems_downloaded: "Separated tracks downloaded:",
        stems_failed: "Separation failed.",
        transcribe_done: "Transcription complete!",
        transcribe_success: "Transcript generated successfully.",
        transcribe_failed: "Transcription failed.",
        transcribe_more_downloaded: "... (full file downloaded)",
        meta_read_failed: "Could not read metadata tags.",
        meta_scanned: "metadata tags scanned.",
        meta_stripped_local: "[Local Device] Metadata stripped in browser:",
        meta_stripped: "Metadata stripped and clean image downloaded:",
        meta_strip_failed: "Metadata stripping failed.",
        anim_done: "Animation generated successfully!",
        anim_downloaded: "Animation downloaded:",
        anim_failed: "Animation creation failed.",
        sub_done: "Subtitles burned successfully!",
        sub_downloaded: "Subtitled video downloaded:",
        sub_failed: "Subtitle burning failed.",
        pdf_merge_done: "PDFs merged successfully!",
        pdf_merge_downloaded: "Merged PDF downloaded!",
        pdf_merge_failed: "PDF merge failed.",
        pdf_split_done: "Pages extracted successfully!",
        pdf_split_downloaded: "Split PDF downloaded:",
        pdf_split_failed: "PDF split failed.",
        pdf_text_done: "Text extracted successfully!",
        pdf_text_pages: "pages of text extracted!",
        pdf_text_failed: "PDF text extraction failed.",
        fx_done: "Effect applied successfully!",
        fx_downloaded: "Processed audio downloaded:",
        fx_failed: "Audio effect processing failed.",
        noise_done: "Noise cleaned successfully!",
        noise_downloaded: "Cleaned media downloaded:",
        noise_failed: "Noise cleaning failed.",
        noise_recommended: "Recommended",
        update_failed: "Update failed.",
        action_failed: "Operation failed.",
        mode_updated_pc: "Mode updated: PC Server (GPU)",
        mode_updated_local: "Mode updated: Local Device Mode",
        file_saved_prefix: "File saved:",
        ai_delete_failed: "An error occurred while deleting models.",
        ai_download_failed: "Failed to download models.",
        confirm_restart_admin: "Do you want to restart G-Toolbox as Administrator? Windows will prompt for confirmation.",
        requesting_admin: "Requesting Administrator privileges...",
        select_image_error: "Please select an image file.",
        erasing_ai: "AI is Processing...",
        erase_success: "Magic erase completed, image is downloading! You can draw again.",
        erase_failed: "Magic erase failed.",
        magic_erase_btn: "Magic Erase!",
        pixel_upscale_success: "Pixel Upscale Successful!",
        fetch_success: "Video info fetched successfully!",
        fetch_error: "Video info could not be retrieved.",
        url_error: "Please enter a video link.",
        download_started: "Starting...",
        downloading_pct: "Downloading... %",
        merge_processing: "Merging and converting...",
        download_success: "Download Successful!",
        download_failed: "Download failed.",
        server_error: "Server connection error.",
        vault_encrypt_btn: "Encrypt File",
        vault_encrypt_folder_btn: "Encrypt Folder",
        vault_decrypt_btn: "Unlock (Decrypt)",
        vault_drop_file_title: "Drop your files or folders here",
        vault_drop_folder_title: "Drop Your Folder Here",
        vault_drop_hint_file: 'or click to <span class="text-purple-400 font-medium hover:underline">select</span>',
        vault_drop_hint_folder: 'For <b>encrypting</b> folders only.<br/><span class="text-xs text-purple-400 mt-1 block">Switch to File mode to unlock (.enc).</span>',
        folder_selected: "items selected",
        total_size: "Total:",
        enter_password: "Please enter a password!",
        encrypting_data: "Processing and Encrypting data...",
        encrypt_success: "Encryption Successful!",
        decrypt_success: "Unlocked!",
        wrong_password: "Incorrect password or corrupted file!",
        vault_action_failed: "Action failed.",
        best_quality: "Best Quality",
        only_audio: "Audio Only (MP3)",

        select_pdf_error: "Please select a PDF file.",
        select_sub_error: "Please select a subtitle file (.srt, .vtt).",
        select_video_error: "Please select a video file.",
        select_audio_video_error: "Please select an audio or video file.",
        select_two_pdf_error: "Please select at least 2 PDFs to merge.",
        select_split_pdf_error: "Please select a PDF file to split.",
        select_split_pages_error: "Please enter page numbers or ranges (e.g. 1-3).",
        select_inspect_img_error: "Please select an image to inspect.",
        copied_to_clipboard: "Copied to clipboard!",
        copy_failed: "Could not copy to clipboard.",
        lan_access_disabled_short: "LAN access is off",
        lan_status_paired: "This device is paired with the host computer.",
        lan_status_enabled: "LAN access is enabled. This link contains a secret key; share it only with your own devices.",
        lan_status_disabled: "LAN access is disabled: G-Toolbox is only accessible from this computer.",
        btn_disable_lan: "Disable LAN access",
        btn_enable_lan: "Enable LAN access (phone)",
        lan_enabled_restart: "LAN access enabled. Restart G-Toolbox for it to take effect.",
        lan_disabled_restart: "LAN access disabled. Restart G-Toolbox for it to take effect.",
        lan_save_failed: "Could not save setting:",
        lan_token_rotated: "New pairing key generated. Paired devices must be re-paired.",
        lan_token_rotate_failed: "Could not rotate key:",
        conn_redirect_save: "Different device: when saved, you will be redirected to {url}.",
        conn_connecting_to: "Connecting to {url}...",
        conn_success_label: "Success:",
        conn_server_active: "Server is active and responding.",
        conn_error_label: "Error:",
        conn_failed_label: "Connection Failed:",
        conn_unreachable: "Could not reach the server.",
        onboard_enter_url: "Please enter an address (e.g. http://192.168.1.100:8000)",
        onboard_redirect_continue: "Different device: when you continue, you will be redirected to {url}.",
        onboard_server_found: "Success: Computer found and responding!",
        onboard_conn_failed: "Connection failed. Is G-Toolbox running on your computer?",
        onboard_local_selected: "Local Device Mode selected.",
        onboard_pc_connected: "Connected to PC Server.",
        vram_purge_success: "VRAM and models successfully purged!",
        vram_purge_failed: "VRAM purge request failed.",
        download_started_short: "Download started...",
        preset_slowed_loaded: "Slowed + Reverb preset loaded",
        preset_nightcore_loaded: "Nightcore preset loaded",
        preset_fast_loaded: "1.25x Fast preset loaded",
        preset_reset_loaded: "Standard (1.0x) preset loaded",

        // AI Setup & Mobile Onboarding
        ai_setup_title: "AI Models Setup",
        ai_setup_subtitle: "G-Toolbox Local AI Models",
        ai_setup_desc: "Would you like to download the AI models (4K Upscaler, Magic Eraser, and Background Remover) now to process your media with full quality?",
        ai_setup_note: "* All models run 100% locally and privately on your machine. You can skip this and install later from Settings.",
        btn_skip_for_now: "Skip for Now (Later)",
        btn_install_ai_models: "Yes, Download AI Models",
        mobile_onboard_title: "G-Toolbox Mobile Setup",
        mobile_onboard_subtitle: "AI & Connection Preference",
        mobile_onboard_desc: "How would you like to run AI features on your mobile device?",
        opt_mobile_local_title: "Local Device Mode (Offline Mobile)",
        opt_mobile_local_desc: "Processes images and metadata directly using your phone's processor. Zero network required.",
        opt_mobile_pc_title: "Connect to PC Server (Recommended - GPU)",
        opt_mobile_pc_desc: "Connects to G-Toolbox running on your PC; unlock 4K Upscaling, Vocal Separator, and Video Downloader.",
        label_enter_pc_url: "Your G-Toolbox PC Server Address:",
        btn_complete_setup: "Complete Setup & Start",
        video_starting: "Starting…",
        video_downloading: "Downloading…",
        video_merging: "Merging and converting…",
        video_save_as: "Opening Save As…",
        video_saved: "Video successfully saved:\n",
        video_save_canceled: "Video save canceled.",
        file_saved: "File saved:\n",
        file_save_canceled: "Save canceled.",
        no_exif_found: "No hidden EXIF/GPS tags found in this image. Clean!"
    },
    tr: {
        app_title: "G-Toolbox | Premium Araç Seti",
        app_desc: "Premium çok amaçlı medya & dosya işleme aracı.",
        hero_title: "Tüm Dosyalarınız İçin Tek Yer",
        hero_desc: "Medya, belge ve dosyalarınızı G-Toolbox ile yerel, güvenli ve ışık hızında işleyin. Sıfır veri sızıntısı garantisiyle.",
        menu_converter: "Medya Dönüştürücü",
        desc_converter: "Resim, ses ve video dosyalarınızı saniyeler içinde herhangi bir formata dönüştürün. Limit yok, bekleme yok.",
        menu_bgremover: "Arka Plan Silici",
        desc_bgremover: "Gelişmiş yapay zeka ile fotoğraflarınızın arka planını tek tıkla kusursuzca kaldırın.",
        menu_videodownloader: "Video İndirici",
        desc_videodownloader: "YouTube ve diğer platformlardan videoları istediğiniz kalite ve çözünürlükte, filigransız indirin.",
        menu_magic_eraser: "Sihirli Silgi",
        desc_magic_eraser: "İstemediğiniz objeleri, kişileri veya metinleri yapay zeka ile fotoğraflarınızdan profesyonelce silin.",
        menu_upscaler: "Çözünürlük Yükseltici",
        desc_upscaler: "Düşük kaliteli fotoğraflarınızı yapay zeka ile 4 kata kadar daha net ve detaylı hale getirin.",
        menu_filevault: "Kasa Oluşturucu",
        desc_filevault: "Dosya ve klasörlerinizi askeri düzeyde AES-256 ile şifreleyerek güvenli kilitli arşivler oluşturun.",
        menu_separator: "Vokal Ayırıcı",
        desc_separator: "Demucs yapay zekası ile şarkılardan vokal ve enstrümantal altyapıları ayrıştırın.",
        menu_transcriber: "YZ Transkript & Altyazı",
        desc_transcriber: "Faster-Whisper ile video ve seslerden anında metin veya SRT altyazısı üretin.",
        menu_metadata: "EXIF & Gizlilik Temizleyici",
        desc_metadata: "Fotoğraflardaki GPS konumunu, cihaz modelini ve gizli metaverileri temizleyin.",
        menu_animator: "Video to GIF / WebP",
        desc_animator: "Videolardan zaman aralığı seçerek yüksek kaliteli GIF veya WebP animasyonları oluşturun.",
        menu_subtitles: "Altyazı Gömücü",
        desc_subtitles: "SRT veya VTT altyazılarını özel font ve stil ayarlarıyla videoya kalıcı olarak gömün.",
        menu_pdftools: "PDF Araç Seti",
        desc_pdftools: "Çoklu PDF birleştirme, sayfa bölme/ayırma ve metin çıkarma işlemleri.",
        menu_audiofx: "Ses Efektleri & Hız",
        desc_audiofx: "Slowed+Reverb, Nightcore, tempo ve perde değiştirme efektleri uygulayın.",
        menu_noisecleaner: "Dip Gürültü Temizleyici",
        desc_noisecleaner: "Adaptif FFT filtreleme ile dip gürültü, dip ses ve fan uğultularını temizleyin.",
        btn_purge_vram: "VRAM Boşalt",
        btn_ai_models: "Yapay Zeka",
        btn_delete_ai_models: "Yüklü Yapay Zekayı Sil",
        confirm_delete_ai: "Yüklü yerel yapay zeka modellerini (Real-ESRGAN, LaMa, U2-Net) diskten silip alan açmak istediğinize emin misiniz?",
        ai_deleted_msg: "Yapay zeka modelleri diskten başarıyla silindi.",
        ai_models_installed_all: "Tüm Modeller Yüklü",
        models_installed_ok: "Yüklü",
        models_missing: "Yüklü Değil",
        models_downloading: "Modeller indiriliyor...",
        models_ready: "Tüm Modeller Hazır!",
        checking: "Kontrol ediliyor...",
        loading: "Yükleniyor...",
        status_checking: "Durum kontrol ediliyor...",
        btn_change_server: "Sunucuyu değiştir",
        btn_rotate_token: "Eşleştirme anahtarını yenile",
        btn_restart_admin: "Yönetici Olarak Yeniden Başlat",
        btn_open_security: "Windows Güvenliğini Aç",
        upscale_engine_title: "Yapay Zeka Motoru",
        upscale_model_photo: "Fotoğraf ve Gerçekçi",
        upscale_model_anime: "Anime ve Dijital Sanat",
        upscale_model_anime_desc: "Hızlı Anime 6B (Keskin çizgiler)",
        fx_preset_fast_btn: "⚡ 1.25x Hızlı",
        fx_preset_reset_btn: "🔄 Standart (1.0x)",
        mode_badge_pc: "PC Sunucusu",
        mode_badge_local: "Yerel Cihaz",
        unknown: "Bilinmeyen",
        btn_fullscreen: "Tam Ekran",
        btn_go_tool: "Araca Git",
        sidebar_tools: "Araçlar",
        sidebar_footer: "Tüm dosyalar yerel olarak işlenir",
        welcome_title: "Hoş Geldiniz",
        welcome_subtitle: "Başlamak için sol menüden bir araç seçin",
        global_progress_starting: "İşlem başlatılıyor...",
        drop_file_here: "Dosyanızı Buraya Bırakın",
        drop_or_click: "veya seçmek için tıklayın",
        target_format: "Hedef Formatı Seçin",
        search_format_placeholder: "Hedef format ara...",
        btn_start_conversion: "Sihirli Dönüştürmeyi Başlat!",
        drop_image_here: "Resminizi Buraya Bırakın",
        drop_or_click_image: "veya seçmek için tıklayın",
        brush_size: "Fırça:",
        btn_clear: "Temizle",
        btn_close: "Kapat",
        btn_magic_erase: "Sihirle Sil!",
        select_upscale_ratio: "Büyütme Oranını Seçin",
        hd_quality: "HD Kalite - Hızlı işlem",
        "4k_quality": "4K Kalite - Maksimum detay",
        upscale_processing: "YZ pikselleri artırıyor ve keskinleştiriyor...",
        process_takes_time: "Bu işlem biraz sürebilir",
        btn_start_upscale: "Sihirli Büyütmeyi Başlat!",
        drop_bg_image: "Arka planını silmek istediğiniz resmi sürükleyin",
        drop_or_click_image_bg: "veya resim seçmek için tıklayın",
        badge_image: "Resim",
        preview_original: "Orijinal",
        preview_result: "Sonuç",
        ai_processing: "YZ İşliyor...",
        removing_bg: "Arka plan kaldırılıyor",
        btn_remove_bg: "Sihirli Arka Planı Kaldır",
        badge_ai_powered: "YZ Destekli",
        badge_transparent_png: "Şeffaf PNG Çıktısı",
        badge_auto_download: "Otomatik İndirme",
        video_link_placeholder: "Video linkini yapıştırın (YouTube vb.)...",
        btn_fetch_info: "Bilgileri Getir",
        fetching_video_info: "Video Bilgileri Getiriliyor...",
        select_resolution: "Çözünürlük Seçin",
        btn_start_download: "İndirmeyi Başlat",
        video_processing: "Video indiriliyor ve işleniyor...",
        process_minutes: "Bu işlem birkaç dakika sürebilir",
        badge_youtube_support: "YouTube Destekli",
        badge_mp3_convert: "MP3 Dönüştürme",
        badge_high_quality: "Yüksek Kalite",
        vault_title: "Kasa Oluşturucu (AES-256)",
        vault_desc: "Dosyalarınızı askeri düzeyde şifreleme ile kilitleyin veya şifresini çözün.",
        vault_mode_file: "Dosya Seç",
        vault_mode_dir: "Klasör Seç",
        vault_drop_text: "Dosyalarınızı veya klasörlerinizi buraya bırakın",
        vault_drop_click: "veya seçmek için tıklayın",
        btn_vault_clear: "Seçimi Temizle",
        vault_pwd_placeholder: "Güvenli bir şifre belirleyin / girin",
        btn_vault_encrypt: "Dosyayı Şifrele",
        btn_vault_decrypt: "Kilidi Aç (Şifre Çöz)",
        btn_sync_update: "🔄 Sistemi Güncelle (Sync)",
        update_success_title: "Güncelleme Tamamlandı!",
        update_success_desc: "Değişikliklerin aktif olması için lütfen siyah ekranı (terminali) kapatıp uygulamayı yeniden başlatın.",

        // Tools 7-14 UI Keys
        separation_mode: "Ayrıştırma Modu",
        separator_drop_title: "Ses veya Video Dosyasını Buraya Bırakın",
        separator_drop_sub: "veya seçmek için tıklayın (MP3, WAV, MP4 vb.)",
        separator_2stems: "🎤 2 Stem (Vokal + Altyapı)",
        separator_4stems: "🥁 4 Stem (Vokal, Davul, Bas, Diğer)",
        btn_separate_stems: "Vokalleri ve Müziği Ayrıştır",

        transcriber_drop_title: "Transkript Edilecek Medyayı Bırakın",
        transcriber_drop_sub: "Video veya ses dosyasını seçin",
        transcriber_output_format: "Çıktı Formatı",
        transcriber_format_txt: "📄 Düz Metin (.txt)",
        transcriber_format_srt: "🎬 Zaman Damgalı Altyazı (.srt)",
        transcriber_format_vtt: "🌐 WebVTT Altyazı (.vtt)",
        transcriber_format_json: "🔍 Yapılandırılmış JSON (.json)",
        transcriber_lang_label: "Dil Seçimi",
        transcriber_lang_auto: "🌐 Otomatik Algıla (Auto)",
        transcriber_btn_apply: "Transkript / Altyazıyı Çıkar",
        transcriber_preview: "Önizleme:",
        btn_copy: "Kopyala",

        metadata_drop_title: "Gizliliği Temizlenecek Fotoğrafı Bırakın",
        metadata_drop_sub: "JPG, PNG, WebP ve TIFF desteklenir",
        metadata_btn_inspect: "Etiketleri Tara",
        metadata_btn_strip: "EXIF'i Sıfırla & İndir",
        metadata_detected_title: "Tespit Edilen Metaveriler:",

        anim_drop_title: "Animasyona Dönüştürülecek Videoyu Bırakın",
        anim_drop_sub: "MP4, MOV, MKV, WebM desteklenir",
        anim_label_start: "Başlangıç (sn / 00:00:00)",
        anim_label_duration: "Süre (saniye)",
        anim_label_fps: "FPS (Kare Hızı)",
        anim_label_width: "Genişlik (px)",
        anim_btn_gif: "🎞️ Yüksek Kalite GIF",
        anim_btn_webp: "🚀 Optimize WebP (Daha Küçük)",
        anim_btn_apply: "Animasyonu Üret ve İndir",

        sub_title_video: "1. Video Dosyası Seçin",
        sub_video_types: "MP4, MKV, MOV, WebM",
        sub_title_sub: "2. Altyazı Dosyası (.srt, .vtt)",
        sub_sub_types: "SRT, VTT veya ASS",
        sub_fontsize_label: "Yazı Boyutu (Font Size)",
        sub_fontcolor_label: "Yazı Rengi",
        sub_opt_small: "Küçük (18px)",
        sub_opt_standard: "Standart / Normal (24px)",
        sub_opt_large: "Büyük (32px)",
        sub_opt_xlarge: "Çok Büyük (40px)",
        sub_color_white: "⚪ Beyaz (Klasik)",
        sub_color_yellow: "🟡 Sarı (Sinematik)",
        sub_color_cyan: "🔵 Camgöbeği (Cyan)",
        sub_color_green: "🟢 Açık Yeşil",
        sub_apply_btn: "Altyazıyı Videoya Kalıcı Göm ve İndir",

        pdf_tab_merge: "Birleştir",
        pdf_tab_split: "Sayfa Böl",
        pdf_tab_text: "Metin Çıkar",
        pdf_merge_drop_title: "Birleştirilecek PDF'leri Bırakın",
        pdf_merge_drop_sub: "Birden fazla PDF seçebilirsiniz (Sıralama otomatik korunur)",
        pdf_merge_btn: "Tüm PDF'leri Tek Dosyada Birleştir",
        pdf_split_drop_title: "Bölünecek PDF Dosyasını Bırakın",
        pdf_split_drop_sub: "Tek bir PDF dosyası seçin",
        pdf_split_label: "Çıkarılacak Sayfalar / Aralıklar:",
        pdf_split_placeholder: "Örn: 1-3, 5, 8-10 veya sadece 2-4",
        pdf_split_hint: "Aralıklar virgülle ayrılabilir. Örnek: '1-5' (ilk 5 sayfa) veya '1,3,7'.",
        pdf_split_btn: "Seçili Sayfaları Yeni PDF Olarak Çıkar",
        pdf_text_drop_title: "Metni Çıkarılacak PDF'i Bırakın",
        pdf_text_drop_sub: "Tüm sayfalardaki metinler dijital TXT formatına dönüştürülür",
        pdf_text_btn: "PDF'teki Metinleri Çıkar",
        pdf_text_preview: "Çıkarılan Metin Önizleme:",
        btn_download_txt: ".txt İndir",

        fx_drop_title: "Efekt Uygulanacak Ses veya Videoyu Bırakın",
        fx_drop_sub: "MP3, WAV, FLAC, M4A, MP4 desteklenir",
        fx_presets_label: "Hızlı Hazır Ayarlar (Presets)",
        fx_tempo_label: "Tempo / Hız:",
        fx_pitch_label: "Perde / Pitch:",
        fx_reverb_title: "Yankı & Reverb Efekti",
        fx_reverb_desc: "Uzaysal derinlik ve sinematik akustik ambiyans katar",
        fx_apply_btn: "Efektli Sesi Üret ve İndir",
        fx_slow: "Yavaş",
        fx_fast: "Hızlı",
        fx_deep: "Kalın",
        fx_high: "İnce",

        noise_drop_title: "Dip Gürültüsü Temizlenecek Medyayı Bırakın",
        noise_drop_sub: "Mikrofon hışırtısı, fan sesi, klima uğultusu temizlenir",
        noise_strength_label: "Gürültü Bastırma Gücü (Noise Reduction):",
        noise_voice_focus_title: "İnsan Sesi Netleştirme (Voice Focus)",
        noise_voice_focus_desc: "Derin bas uğultularını keser, konuşma frekanslarını öne çıkarır",
        noise_apply_btn: "Gürültüyü Temizle ve İndir",
        noise_light: "Hafif",
        noise_balanced: "Dengeli",
        noise_heavy: "Yoğun Filtre",

        // Device Mode Modal
        device_modal_title: "Çalışma Modu & Mobil Bağlantı",
        device_modal_subtitle: "Mobil cihaz ve masaüstü bağlantı yapılandırması",
        badge_recommended: "Önerilen",
        badge_offline: "Çevrimdışı",
        mode_pc_title: "PC Sunucusu",
        mode_pc_desc: "Tüm AI Upscale, 4K Video ve FFmpeg işlemlerini bilgisayarınızın GPU'su yürütür.",
        mode_local_title: "Yerel Cihaz",
        mode_local_desc: "Telefonunuzun işlemcisini kullanır. PC kapalıyken bile temel medya araçları çalışır.",
        label_pc_url: "PC Sunucu Adresi (LAN / Wi-Fi veya Tünel):",
        btn_test_conn: "Test Et",
        title_mobile_qr: "Telefonda Açmak İçin:",
        desc_mobile_qr: "Aynı Wi-Fi ağındaki telefonunuzun tarayıcısına bu adresi yazın:",
        title_local_active: "Telefon İşlemcisi Devrede",
        desc_local_active: "Bu modda görseller doğrudan telefonunuzun tarayıcısında (HTML5 Canvas) işlenir. Sunucu veya internet bağlantısına gerek yoktur.",
        cap_img_convert: "Görsel Format Dönüştürme",
        cap_img_compress: "Görsel Sıkıştırma",
        cap_exif_clean: "EXIF Temizleme",
        cap_heavy_ai: "Ağır AI (PC Gerekir)",
        btn_save_apply: "Kaydet ve Uygula",

        // Dynamic messages
        processing: "İşleniyor...",
        completed: "Tamamlandı!",
        failed: "Başarısız!",
        toast_success: "Başarılı!",
        toast_error: "Hata!",
        toast_info: "Bilgi",
        toast_warning: "Uyarı",
        connecting: "Bağlanıyor...",
        poll_failed: "İlerleme sorgusu başarısız oldu",
        unsupported_format: "Bu dosya formatı henüz desteklenmiyor.",
        no_format_found: "Böyle bir format bulunamadı.",
        file_ready_select_target: "dosyası yüklendi! Hedef formatı seçin.",
        converting: "Dönüştürülüyor...",
        conversion_failed: "Dönüştürme işlemi başarısız oldu.",
        conversion_success: "Dönüşüm Başarılı!",
        local_convert_done: "[Yerel Cihaz] Dönüştürme tamamlandı:",
        image_load_failed: "Görsel yüklenemedi.",
        image_encode_failed: "Görsel kodlanamadı.",
        bg_removed_done: "Arka Plan Başarıyla Kaldırıldı!",
        fetch_info_first: "Önce video bilgilerini getirin.",
        stems_done: "Ayrıştırma Tamamlandı!",
        stems_downloaded: "Ayrıştırılmış parçalar indirildi:",
        stems_failed: "Ayrıştırma başarısız oldu.",
        transcribe_done: "Transkripsiyon Tamamlandı!",
        transcribe_success: "Transkript başarıyla oluşturuldu.",
        transcribe_failed: "Transkripsiyon başarısız oldu.",
        transcribe_more_downloaded: "... (tamamı indirildi)",
        meta_read_failed: "Etiketler okunamadı.",
        meta_scanned: "adet metaveri etiketi tarandı.",
        meta_stripped_local: "[Yerel Cihaz] Metaveriler tarayıcıda temizlendi:",
        meta_stripped: "Metaveriler silindi ve temiz görsel indirildi:",
        meta_strip_failed: "Metaveri temizleme başarısız oldu.",
        anim_done: "Animasyon Başarıyla Üretildi!",
        anim_downloaded: "Animasyon indirildi:",
        anim_failed: "Animasyon oluşturma başarısız oldu.",
        sub_done: "Altyazı Başarıyla Gömüldü!",
        sub_downloaded: "Altyazılı video indirildi:",
        sub_failed: "Altyazı gömme işlemi başarısız oldu.",
        pdf_merge_done: "PDF'ler Başarıyla Birleştirildi!",
        pdf_merge_downloaded: "Birleştirilmiş PDF indirildi!",
        pdf_merge_failed: "PDF birleştirme hatası.",
        pdf_split_done: "Sayfalar Başarıyla Çıkarıldı!",
        pdf_split_downloaded: "Bölünmüş PDF indirildi:",
        pdf_split_failed: "Sayfa bölme işlemi başarısız.",
        pdf_text_done: "Metin Başarıyla Çıkarıldı!",
        pdf_text_pages: "sayfalık metin çıkarıldı!",
        pdf_text_failed: "PDF metin çıkarma hatası.",
        fx_done: "Efekt Başarıyla Uygulandı!",
        fx_downloaded: "Efektli ses indirildi:",
        fx_failed: "Ses efekti uygulama başarısız.",
        noise_done: "Gürültü Başarıyla Temizlendi!",
        noise_downloaded: "Temizlenmiş medya indirildi:",
        noise_failed: "Dip gürültü temizleme hatası.",
        noise_recommended: "Önerilen",
        update_failed: "Güncelleme başarısız oldu.",
        action_failed: "İşlem başarısız oldu.",
        mode_updated_pc: "Mod güncellendi: PC Sunucusu (GPU)",
        mode_updated_local: "Mod güncellendi: Yerel Cihaz Modu",
        file_saved_prefix: "Dosya kaydedildi:",
        ai_delete_failed: "Modeller silinirken bir hata oluştu.",
        ai_download_failed: "Modeller indirilemedi.",
        confirm_restart_admin: "G-Toolbox'u Yönetici olarak yeniden başlatmak istiyor musunuz? Windows onay isteyecektir.",
        requesting_admin: "Yönetici izni isteniyor...",
        select_image_error: "Lütfen bir resim dosyası seçin.",
        erasing_ai: "Yapay Zeka İşliyor...",
        erase_success: "Sihirli silme tamamlandı, resim indiriliyor! Tekrar çizebilirsiniz.",
        erase_failed: "Sihirli silme hatası.",
        magic_erase_btn: "Sihirle Temizle!",
        pixel_upscale_success: "Piksel Yükseltme Başarılı!",
        fetch_success: "Video bilgileri başarıyla getirildi!",
        fetch_error: "Video bilgisi alınamadı.",
        url_error: "Lütfen bir video linki girin.",
        download_started: "Başlatılıyor...",
        downloading_pct: "İndiriliyor... %",
        merge_processing: "Birleştirme ve dönüştürme yapılıyor...",
        download_success: "İndirme Başarılı!",
        download_failed: "İndirme başarısız.",
        server_error: "Sunucu bağlantı hatası.",
        vault_encrypt_btn: "Dosyayı Şifrele",
        vault_encrypt_folder_btn: "Klasörü Şifrele",
        vault_decrypt_btn: "Kilidi Aç (Şifre Çöz)",
        vault_drop_file_title: "Dosyalarınızı veya klasörlerinizi buraya bırakın",
        vault_drop_folder_title: "Klasörünüzü Buraya Bırakın",
        vault_drop_hint_file: 'veya <span class="text-purple-400 font-medium hover:underline">seçmek için tıklayın</span>',
        vault_drop_hint_folder: 'Sadece klasörleri <b>şifrelemek</b> içindir.<br/><span class="text-xs text-purple-400 mt-1 block">Kilidi açmak (.enc) için Dosya moduna geçin.</span>',
        folder_selected: "eleman seçildi",
        total_size: "Toplam:",
        enter_password: "Lütfen bir şifre girin!",
        encrypting_data: "Veriler İşleniyor ve Şifreleniyor...",
        encrypt_success: "Şifreleme Başarılı!",
        decrypt_success: "Şifre Çözüldü!",
        wrong_password: "Şifre yanlış veya dosya bozuk!",
        vault_action_failed: "İşlem başarısız oldu.",
        best_quality: "En İyi Kalite",
        only_audio: "Sadece Ses (MP3)",

        select_pdf_error: "Lütfen bir PDF dosyası seçin.",
        select_sub_error: "Lütfen bir altyazı (.srt, .vtt) dosyası seçin.",
        select_video_error: "Lütfen bir video dosyası seçin.",
        select_audio_video_error: "Lütfen bir ses veya video dosyası seçin.",
        select_two_pdf_error: "Lütfen birleştirmek için en az 2 PDF seçin.",
        select_split_pdf_error: "Lütfen bölünecek bir PDF dosyası seçin.",
        select_split_pages_error: "Lütfen çıkarılacak sayfa veya aralıkları girin (Örn: 1-3).",
        select_inspect_img_error: "Lütfen incelenecek bir görsel seçin.",
        copied_to_clipboard: "Metin panoya kopyalandı!",
        copy_failed: "Panoya kopyalanamadı.",
        lan_access_disabled_short: "LAN erişimi kapalı",
        lan_status_paired: "Bu cihaz bilgisayarla eşleştirildi.",
        lan_status_enabled: "LAN erişimi açık. Bu bağlantı gizli bir anahtar içerir; yalnızca kendi cihazlarınızla paylaşın.",
        lan_status_disabled: "LAN erişimi kapalı: G-Toolbox yalnızca bu bilgisayardan kullanılabilir.",
        btn_disable_lan: "LAN erişimini kapat",
        btn_enable_lan: "LAN erişimini aç (telefon)",
        lan_enabled_restart: "LAN erişimi açıldı. Etkinleşmesi için G-Toolbox'u yeniden başlatın.",
        lan_disabled_restart: "LAN erişimi kapatıldı. Etkinleşmesi için G-Toolbox'u yeniden başlatın.",
        lan_save_failed: "Ayar kaydedilemedi:",
        lan_token_rotated: "Yeni eşleştirme anahtarı oluşturuldu. Eşleşmiş cihazlar yeniden eşleştirilmeli.",
        lan_token_rotate_failed: "Anahtar yenilenemedi:",
        conn_redirect_save: "Farklı bir cihaz: kaydettiğinizde {url} adresine yönlendirileceksiniz.",
        conn_connecting_to: "Bağlanılıyor: {url}...",
        conn_success_label: "Başarılı:",
        conn_server_active: "Sunucu aktif ve yanıt veriyor.",
        conn_error_label: "Hata:",
        conn_failed_label: "Bağlantı Başarısız:",
        conn_unreachable: "Sunucuya erişilemedi.",
        onboard_enter_url: "Lütfen bir adres girin (Örn: http://192.168.1.100:8000)",
        onboard_redirect_continue: "Farklı bir cihaz: devam ettiğinizde {url} adresine yönlendirileceksiniz.",
        onboard_server_found: "Başarılı: Bilgisayar bulundu ve yanıt veriyor!",
        onboard_conn_failed: "Bağlantı başarısız. Bilgisayarda G-Toolbox açık mı?",
        onboard_local_selected: "Yerel Cihaz Modu seçildi.",
        onboard_pc_connected: "PC Sunucusuna bağlanıldı.",
        vram_purge_success: "VRAM ve modeller başarıyla boşaltıldı!",
        vram_purge_failed: "VRAM boşaltma isteği başarısız oldu.",
        download_started_short: "İndirme başlatılıyor...",
        preset_slowed_loaded: "Slowed + Reverb ayarları yüklendi",
        preset_nightcore_loaded: "Nightcore ayarları yüklendi",
        preset_fast_loaded: "1.25x Hızlı ayarları yüklendi",
        preset_reset_loaded: "Standart (1.0x) ayarları yüklendi",

        // AI Setup & Mobile Onboarding
        ai_setup_title: "Yapay Zeka Kurulumu",
        ai_setup_subtitle: "G-Toolbox Yerel AI Modelleri",
        ai_setup_desc: "G-Toolbox yapay zeka özelliklerini (4K Görsel Büyütme, Sihirli Nesne Silici ve Arka Plan Kaldırma) kullanmak için gerekli modelleri şimdi indirmek ister misiniz?",
        ai_setup_note: "* Tüm modeller bilgisayarınızda %100 çevrimdışı ve gizli çalışır. İstediğiniz zaman bu işlemi atlayabilir ve daha sonra Ayarlar menüsünden kurabilirsiniz.",
        btn_skip_for_now: "Şimdilik Atla (Daha Sonra)",
        btn_install_ai_models: "Evet, Yapay Zekayı İndir",
        mobile_onboard_title: "G-Toolbox Mobil Kurulum",
        mobile_onboard_subtitle: "Yapay Zeka ve Bağlantı Tercihi",
        mobile_onboard_desc: "Mobilde yapay zekayı nasıl kullanmak istersiniz?",
        opt_mobile_local_title: "Yerel Cihaz Modu (Offline Mobil)",
        opt_mobile_local_desc: "Görsel dönüştürme ve EXIF temizleme işlemlerini doğrudan telefonunuzun işlemcisinde yapar. Ağ gerektirmez.",
        opt_mobile_pc_title: "Bilgisayara Bağla (Önerilen - Güçlü GPU)",
        opt_mobile_pc_desc: "Bilgisayarınızda açık olan G-Toolbox'a bağlanır; 4K Büyütme, Vokal Ayırma ve YouTube İndirici gücünü kullanır.",
        label_enter_pc_url: "Bilgisayarınızdaki G-Toolbox Sunucu Adresi:",
        btn_complete_setup: "Kurulumu Tamamla ve Başla",
        video_starting: "Başlatılıyor…",
        video_downloading: "İndiriliyor…",
        video_merging: "Birleştirme ve dönüştürme yapılıyor…",
        video_save_as: "Farklı Kaydet açılıyor…",
        video_saved: "Video başarıyla kaydedildi:\n",
        video_save_canceled: "Video kaydetme işlemi iptal edildi.",
        file_saved: "Dosya kaydedildi:\n",
        file_save_canceled: "Kaydetme işlemi iptal edildi.",
        no_exif_found: "Bu görselde gizli EXIF/GPS etiketi bulunamadı. Görsel zaten temiz!"
    }
};

const PAGE_META = {};

let savedLang = localStorage.getItem('gtoolbox_lang');
let currentLang = savedLang || (navigator.language && navigator.language.toLowerCase().startsWith('tr') ? 'tr' : 'en');

function i18n(key) {
    if (translations[currentLang] && translations[currentLang][key]) {
        return translations[currentLang][key];
    }
    if (translations.en && translations.en[key]) {
        return translations.en[key];
    }
    return key;
}

window.changeLanguage = function (lang) {
    currentLang = (lang === 'tr' || lang === 'en') ? lang : 'tr';
    localStorage.setItem('gtoolbox_lang', currentLang);
    document.documentElement.lang = currentLang;

    // Update all elements with data-i18n
    document.querySelectorAll('[data-i18n]').forEach(el => {
        const key = el.getAttribute('data-i18n');
        const val = translations[currentLang] && translations[currentLang][key];
        if (val !== undefined && val !== null) {
            const tag = el.tagName.toLowerCase();
            if (tag === 'input' && (el.type === 'text' || el.type === 'password' || el.type === 'search' || el.type === 'number')) {
                el.placeholder = val;
            } else if (tag === 'meta') {
                el.setAttribute('content', val);
            } else if (tag === 'option') {
                el.textContent = val;
            } else {
                el.innerHTML = val;
            }
        }
    });

    // Update all Language Selector buttons (Home + App View + Mobile)
    document.querySelectorAll('.lang-btn-en, #lang-en').forEach(btn => {
        if (currentLang === 'en') {
            btn.classList.add('text-purple-400', 'font-extrabold');
            btn.classList.remove('opacity-50', 'text-gray-400', 'text-gray-300');
            btn.style.opacity = '1';
        } else {
            btn.classList.remove('text-purple-400', 'font-extrabold');
            btn.classList.add('opacity-50', 'text-gray-400');
            btn.style.opacity = '0.5';
        }
    });

    document.querySelectorAll('.lang-btn-tr, #lang-tr').forEach(btn => {
        if (currentLang === 'tr') {
            btn.classList.add('text-purple-400', 'font-extrabold');
            btn.classList.remove('opacity-50', 'text-gray-400', 'text-gray-300');
            btn.style.opacity = '1';
        } else {
            btn.classList.remove('text-purple-400', 'font-extrabold');
            btn.classList.add('opacity-50', 'text-gray-400');
            btn.style.opacity = '0.5';
        }
    });

    // Update dynamic sections if functions are registered
    if (typeof window.updatePAGE_META === 'function') {
        window.updatePAGE_META();
    }
    if (typeof window.updateDynamicLabels === 'function') {
        window.updateDynamicLabels();
    }
};

document.addEventListener("DOMContentLoaded", () => {
    const spinner = document.getElementById("spinner");
    const toastContainer = document.getElementById("toast-container");
    const pageTitle = document.getElementById("page-title");
    const pageSubtitle = document.getElementById("page-subtitle");

    const globalProgressContainer = document.getElementById("global-progress-container");
    const globalProgressBar = document.getElementById("global-progress-bar");
    const globalProgressMessage = document.getElementById("global-progress-message");
    const globalProgressPercent = document.getElementById("global-progress-percent");

    let globalProgressInterval = null;
    let globalProgressHideTimer = null;

    function generateTaskId() {
        return 'task-' + Math.random().toString(36).substr(2, 9) + '-' + Date.now();
    }

    function startGlobalProgress(taskId) {
        if (globalProgressInterval) clearInterval(globalProgressInterval);
        if (globalProgressHideTimer) {
            clearTimeout(globalProgressHideTimer);
            globalProgressHideTimer = null;
        }

        if (globalProgressContainer) {
            globalProgressContainer.classList.remove("hidden");
            globalProgressBar.style.width = "0%";
            globalProgressPercent.textContent = "0%";
            globalProgressMessage.textContent = i18n('connecting');
        }

        globalProgressInterval = setInterval(() => {
            fetch(`${getApiBaseUrl()}/progress/${taskId}`)
                .then(r => r.json())
                .then(data => {
                    if (data && typeof data.progress !== 'undefined') {
                        if (globalProgressBar) globalProgressBar.style.width = data.progress + "%";
                        if (globalProgressPercent) globalProgressPercent.textContent = data.progress + "%";
                        if (data.message && globalProgressMessage) {
                            globalProgressMessage.textContent = data.message;
                        }
                    }
                })
                .catch(e => console.warn("Progress poll failed", e));
        }, 500);
    }

    function stopGlobalProgress(isSuccess = true, msg = i18n('completed')) {
        if (globalProgressInterval) clearInterval(globalProgressInterval);
        globalProgressInterval = null;
        if (globalProgressHideTimer) {
            clearTimeout(globalProgressHideTimer);
            globalProgressHideTimer = null;
        }

        if (isSuccess) {
            if (globalProgressBar) globalProgressBar.style.width = "100%";
            if (globalProgressPercent) globalProgressPercent.textContent = "100%";
            if (globalProgressMessage) globalProgressMessage.textContent = msg;

            globalProgressHideTimer = setTimeout(() => {
                globalProgressHideTimer = null;
                if (globalProgressContainer) globalProgressContainer.classList.add("hidden");
                if (globalProgressBar) globalProgressBar.style.width = "0%";
            }, 2500);
        } else {
            if (globalProgressContainer) globalProgressContainer.classList.add("hidden");
            if (globalProgressBar) globalProgressBar.style.width = "0%";
        }
    }

    // Prevent accidental file drops outside drop zones from navigating away
    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("drop", (e) => e.preventDefault());

    // Hide host-only controls when accessed remotely over LAN
    if (!IS_HOST_PAGE) {
        [
            "btn-purge-vram",
            "btn-purge-vram-home",
            "divider-purge-vram-home",
            "btn-sync-update",
            "btn-ai-manage",
            "divider-ai-manage",
            "btn-start-ai-install",
            "btn-delete-ai-models",
            "btn-restart-admin",
            "btn-open-security"
        ].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.classList.add("hidden");
        });
    }

    // MOBILE SIDEBAR DRAWER
    const appSidebar = document.getElementById("app-sidebar");
    const sidebarBackdrop = document.getElementById("sidebar-backdrop");
    const btnMobileSidebar = document.getElementById("btn-mobile-sidebar");

    function closeMobileSidebar() {
        if (appSidebar) appSidebar.classList.remove("mobile-open");
        if (sidebarBackdrop) sidebarBackdrop.classList.add("hidden");
        if (btnMobileSidebar) btnMobileSidebar.setAttribute("aria-expanded", "false");
    }

    function openMobileSidebar() {
        if (appSidebar) appSidebar.classList.add("mobile-open");
        if (sidebarBackdrop) sidebarBackdrop.classList.remove("hidden");
        if (btnMobileSidebar) btnMobileSidebar.setAttribute("aria-expanded", "true");
    }

    if (btnMobileSidebar) {
        btnMobileSidebar.addEventListener("click", () => {
            if (appSidebar && appSidebar.classList.contains("mobile-open")) {
                closeMobileSidebar();
            } else {
                openMobileSidebar();
            }
        });
    }
    if (sidebarBackdrop) {
        sidebarBackdrop.addEventListener("click", closeMobileSidebar);
    }
    window.matchMedia('(min-width: 768px)').addEventListener('change', (e) => {
        if (e.matches) closeMobileSidebar();
    });

    window.closeUpdateModal = function () {
        const modal = document.getElementById("update-modal");
        if (modal) modal.classList.add("hidden");
    };

    // Global Escape key handler for modals and mobile sidebar drawer
    document.addEventListener("keydown", (e) => {
        if (e.key !== "Escape") return;
        const updateModalEl = document.getElementById("update-modal");
        if (updateModalEl && !updateModalEl.classList.contains("hidden")) {
            window.closeUpdateModal();
            return;
        }
        const deviceModalEl = document.getElementById("device-mode-modal");
        if (deviceModalEl && !deviceModalEl.classList.contains("hidden")) {
            window.closeDeviceModeModal();
            return;
        }
        const aiModalEl = document.getElementById("ai-setup-modal");
        if (aiModalEl && !aiModalEl.classList.contains("hidden")) {
            window.closeAiSetupModal(false);
            return;
        }
        const mobileModalEl = document.getElementById("mobile-onboarding-modal");
        if (mobileModalEl && !mobileModalEl.classList.contains("hidden")) {
            window.closeMobileOnboardingModal();
            return;
        }
        if (appSidebar && appSidebar.classList.contains("mobile-open")) {
            closeMobileSidebar();
        }
    });

    // Keyboard accessibility (Enter / Space) for drop zones
    document.querySelectorAll(".drop-zone[tabindex]").forEach((zone) => {
        zone.addEventListener("keydown", (e) => {
            if (e.target !== zone) return;
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                zone.click();
            }
        });
    });

    // SIDEBAR NAVIGATION
    const sidebarItems = document.querySelectorAll(".sidebar-item[data-tool]");
    const toolPages = document.querySelectorAll(".tool-page");

    window.updatePAGE_META = function() {
        Object.assign(PAGE_META, {
            converter: { title: i18n('menu_converter'), subtitle: i18n('desc_converter') },
            bgremover: { title: i18n('menu_bgremover'), subtitle: i18n('desc_bgremover') },
            "magic-eraser": { title: i18n('menu_magic_eraser'), subtitle: i18n('desc_magic_eraser') },
            upscaler: { title: i18n('menu_upscaler'), subtitle: i18n('desc_upscaler') },
            videodownloader: { title: i18n('menu_videodownloader'), subtitle: i18n('desc_videodownloader') },
            filevault: { title: i18n('vault_title'), subtitle: i18n('vault_desc') },
            separator: { title: i18n('menu_separator'), subtitle: i18n('desc_separator') },
            transcriber: { title: i18n('menu_transcriber'), subtitle: i18n('desc_transcriber') },
            metadata: { title: i18n('menu_metadata'), subtitle: i18n('desc_metadata') },
            animator: { title: i18n('menu_animator'), subtitle: i18n('desc_animator') },
            subtitles: { title: i18n('menu_subtitles'), subtitle: i18n('desc_subtitles') },
            pdftools: { title: i18n('menu_pdftools'), subtitle: i18n('desc_pdftools') },
            audiofx: { title: i18n('menu_audiofx'), subtitle: i18n('desc_audiofx') },
            noisecleaner: { title: i18n('menu_noisecleaner'), subtitle: i18n('desc_noisecleaner') },
        });

        // If there's an active tool, update the header text immediately
        const activeItem = document.querySelector(".sidebar-item.active");
        if (activeItem) {
            const tool = activeItem.dataset.tool;
            if (PAGE_META[tool]) {
                pageTitle.textContent = PAGE_META[tool].title;
                pageSubtitle.textContent = PAGE_META[tool].subtitle;
            }
        }
    };
    window.updatePAGE_META();
    window.changeLanguage(currentLang);

    sidebarItems.forEach((item) => {
        const activateTool = () => {
            const tool = item.dataset.tool;
            if (!tool) return;

            // Active state
            document.querySelector(".sidebar-item.active")?.classList.remove("active");
            item.classList.add("active");

            // Show/hide pages
            toolPages.forEach((p) => { p.classList.add("hidden"); p.style.display = ""; });
            const target = document.getElementById(`page-${tool}`);
            if (target) {
                target.classList.remove("hidden");
                target.style.display = "flex";
            }

            // Update header
            const meta = PAGE_META[tool];
            if (meta) {
                pageTitle.textContent = meta.title;
                pageSubtitle.textContent = meta.subtitle;
            }

            // Collapse mobile drawer after selecting a tool
            closeMobileSidebar();
        };

        item.addEventListener("click", activateTool);
        item.addEventListener("keydown", (e) => {
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                activateTool();
            }
        });
    });

    const homeView = document.getElementById("home-view");
    const appView = document.getElementById("app-view");
    const btnGoHome = document.getElementById("btn-go-home");
    const btnGoTools = document.querySelectorAll(".btn-go-tool");

    btnGoTools.forEach((btn) => {
        btn.addEventListener("click", () => {
            const targetTool = btn.dataset.target;

            homeView.classList.add("hidden");
            appView.classList.remove("hidden");

            const sidebarBtn = document.querySelector(`.sidebar-item[data-tool="${targetTool}"]`);
            if (sidebarBtn) {
                sidebarBtn.click();
            }
        });
    });

    if (btnGoHome) {
        btnGoHome.addEventListener("click", () => {
            closeMobileSidebar();
            appView.classList.add("hidden");
            homeView.classList.remove("hidden");

            document.querySelector(".sidebar-item.active")?.classList.remove("active");
        });
    }

    // Conversion Matrix (matches backend /convert-universal supported routes)
    const conversionMap = {
        // IMAGE to ...
        'png': ['jpg', 'jpeg', 'webp', 'gif', 'bmp', 'tiff', 'ico'],
        'jpg': ['png', 'webp', 'gif', 'bmp', 'tiff'],
        'jpeg': ['png', 'webp', 'gif', 'bmp', 'tiff'],
        'webp': ['png', 'jpg', 'jpeg', 'gif'],
        'gif': ['png', 'jpg', 'jpeg'],
        'bmp': ['png', 'jpg', 'jpeg'],
        'tiff': ['png', 'jpg', 'jpeg'],

        // VIDEO to ...
        'mp4': ['avi', 'webm', 'mkv', 'mov', 'mp3', 'wav'],
        'avi': ['mp4', 'webm', 'mkv', 'mov', 'mp3'],
        'webm': ['mp4', 'avi', 'mkv', 'mp3'],
        'mkv': ['mp4', 'avi', 'mov', 'mp3'],
        'mov': ['mp4', 'avi', 'webm', 'mp3'],

        // AUDIO to ...
        'mp3': ['wav', 'ogg', 'flac', 'aac'],
        'wav': ['mp3', 'ogg', 'flac'],
        'ogg': ['mp3', 'wav', 'flac'],
        'flac': ['mp3', 'wav', 'aac'],
        'aac': ['mp3', 'wav']
    };

    const formatDisplay = {
        'png': { label: "PNG", icon: "fa-image" },
        'jpg': { label: "JPG", icon: "fa-image" },
        'jpeg': { label: "JPEG", icon: "fa-image" },
        'webp': { label: "WEBP", icon: "fa-image" },
        'gif': { label: "GIF", icon: "fa-image" },
        'bmp': { label: "BMP", icon: "fa-image" },
        'tiff': { label: "TIFF", icon: "fa-image" },
        'ico': { label: "ICO", icon: "fa-image" },
        'mp4': { label: "MP4", icon: "fa-film" },
        'avi': { label: "AVI", icon: "fa-film" },
        'webm': { label: "WEBM", icon: "fa-film" },
        'mkv': { label: "MKV", icon: "fa-film" },
        'mov': { label: "MOV", icon: "fa-film" },
        'mp3': { label: "MP3", icon: "fa-music" },
        'wav': { label: "WAV", icon: "fa-music" },
        'ogg': { label: "OGG", icon: "fa-music" },
        'flac': { label: "FLAC", icon: "fa-music" },
        'aac': { label: "AAC", icon: "fa-music" }
    };

    // Elements
    const dropUniversal = document.getElementById("drop-zone-universal");
    const inputUniversal = document.getElementById("file-input-universal");
    const infoUniversal = document.getElementById("info-universal");
    const infoUniName = document.getElementById("info-universal-name");
    const infoUniSize = document.getElementById("info-universal-size");
    const infoUniIcon = document.getElementById("info-universal-icon");
    const btnUniversalClear = document.getElementById("btn-universal-clear");

    const colTo = document.getElementById("col-to");
    const listTo = document.getElementById("list-convert-to");
    const searchTo = document.getElementById("search-to");
    const btnUniConvert = document.getElementById("btn-universal-convert");

    let universalSelectedFile = null;
    let universalSourceExt = null;
    let universalSelectedFormatTo = null;

    setupDropZone(dropUniversal, inputUniversal, handleUniFile, (e) => {
        if (e.target.closest("#btn-universal-clear") || e.target.closest("#info-universal")) return true;
    });

    function handleUniFile(file) {
        universalSelectedFile = file;
        const ext = file.name.split(".").pop().toLowerCase();

        infoUniName.textContent = file.name;
        infoUniSize.textContent = formatBytes(file.size);

        if (conversionMap[ext] && conversionMap[ext].length > 0) {
            universalSourceExt = ext;
            infoUniIcon.className = `fa-solid ${formatDisplay[ext] ? formatDisplay[ext].icon : 'fa-file'} file-info-icon text-purple-400`;
            infoUniversal.classList.add("visible");
            colTo.classList.remove("hidden");
            renderTargetList(searchTo.value);

            showToast("success", `✅ ${ext.toUpperCase()} ${i18n('file_ready_select_target')}`);
        } else {
            showToast("error", `⚠️ ${i18n('unsupported_format')}`);
            resetUniversalConverter();
            return;
        }
    }

    function renderTargetList(searchTerm = "") {
        listTo.innerHTML = "";
        universalSelectedFormatTo = null;
        btnUniConvert.classList.add("hidden"); // Format seçilene kadar gizli

        if (!universalSourceExt || !conversionMap[universalSourceExt]) return;

        const allowedFormats = conversionMap[universalSourceExt];

        const filteredFormats = allowedFormats.filter(ext => {
            const data = formatDisplay[ext];
            if (!data) return false;
            if (searchTerm && !data.label.toLowerCase().includes(searchTerm.toLowerCase()) && !ext.toLowerCase().includes(searchTerm.toLowerCase())) return false;
            return true;
        });

        if (filteredFormats.length === 0) {
            listTo.innerHTML = `<p class="text-gray-500 text-sm w-full col-span-2 text-center py-4">${i18n('no_format_found')}</p>`;
            return;
        }

        filteredFormats.forEach(ext => {
            const data = formatDisplay[ext];
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = `uni-format-btn w-full text-left px-4 py-3 rounded-xl border border-white/5 bg-white/5 hover:bg-white/10 transition-all flex items-center gap-3 text-sm font-medium text-gray-300 group`;
            btn.dataset.ext = ext;

            btn.innerHTML = `
                <div class="w-8 h-8 rounded-lg bg-black/30 flex items-center justify-center shrink-0 group-hover:scale-110 transition-transform">
                    <i class="fa-solid ${data.icon} text-gray-400 group-hover:text-white"></i>
                </div>
                <span>${data.label} <span class="text-xs text-gray-600 ml-1">(.${ext})</span></span>
            `;

            btn.addEventListener("click", () => {
                listTo.querySelectorAll(".uni-format-btn").forEach(b => {
                    b.classList.remove("ring-2", "ring-purple-500", "bg-purple-500/20", "text-white", "border-transparent");
                    b.querySelector('i').classList.replace("text-purple-400", "text-gray-400");
                });

                btn.classList.add("ring-2", "ring-purple-500", "bg-purple-500/20", "text-white", "border-transparent");
                btn.querySelector('i').classList.replace("text-gray-400", "text-purple-400");

                universalSelectedFormatTo = ext;
                btnUniConvert.classList.remove("hidden");
                btnUniConvert.classList.remove("opacity-50", "pointer-events-none");
            });

            listTo.appendChild(btn);
        });
    }

    searchTo.addEventListener("input", (e) => renderTargetList(e.target.value));

    btnUniversalClear.addEventListener("click", resetUniversalConverter);

    function resetUniversalConverter() {
        universalSelectedFile = null;
        universalSourceExt = null;
        universalSelectedFormatTo = null;
        inputUniversal.value = "";

        infoUniversal.classList.remove("visible");
        colTo.classList.add("hidden");
        btnUniConvert.classList.add("hidden");
        listTo.innerHTML = "";
        searchTo.value = "";

        if (typeof spinner !== 'undefined' && spinner) {
            spinner.classList.remove("visible");
        }
    }

    // Process Universal Conversion Request
    btnUniConvert.addEventListener("click", async () => {
        if (!universalSelectedFile || !universalSelectedFormatTo) return;

        // Offline Client-side Local Mode for Images
        const clientImages = ['png', 'jpg', 'jpeg', 'webp'];
        const srcExt = (universalSelectedFile.name.split('.').pop() || '').toLowerCase();
        if (currentMode === 'local' && clientImages.includes(srcExt) && clientImages.includes(universalSelectedFormatTo)) {
            btnUniConvert.disabled = true;
            const targetFmt = universalSelectedFormatTo;
            const fileToConvert = universalSelectedFile;
            const objUrl = URL.createObjectURL(fileToConvert);
            try {
                const blob = await new Promise((resolve, reject) => {
                    const img = new Image();
                    img.onload = () => {
                        try {
                            const canvas = document.createElement('canvas');
                            canvas.width = img.naturalWidth;
                            canvas.height = img.naturalHeight;
                            const ctx = canvas.getContext('2d');
                            ctx.drawImage(img, 0, 0);
                            const mime = (targetFmt === 'jpg' || targetFmt === 'jpeg') ? 'image/jpeg' : (targetFmt === 'webp' ? 'image/webp' : 'image/png');
                            canvas.toBlob((outBlob) => {
                                if (!outBlob) {
                                    reject(new Error(i18n('image_encode_failed')));
                                    return;
                                }
                                resolve(outBlob);
                            }, mime, 0.92);
                        } catch (err) {
                            reject(err);
                        }
                    };
                    img.onerror = () => reject(new Error(i18n('image_load_failed')));
                    img.src = objUrl;
                });
                const sourceName = fileToConvert.name.replace(/\.[^.]+$/, "");
                const outName = `${sourceName}.${targetFmt}`;
                const saveState = await downloadBlob(blob, outName);
                if (saveState !== 'canceled') {
                    showToast("success", `🎉 ${i18n('local_convert_done')} ${outName}`);
                    resetUniversalConverter();
                }
            } catch (err) {
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                URL.revokeObjectURL(objUrl);
                btnUniConvert.disabled = false;
            }
            return;
        }

        btnUniConvert.disabled = true;
        btnUniConvert.classList.add("hidden");

        const taskId = generateTaskId();
        startGlobalProgress(taskId);

        const fd = new FormData();
        fd.append("file", universalSelectedFile);
        fd.append("target_format", universalSelectedFormatTo);

        try {
            const response = await fetch(`${getApiBaseUrl()}/convert-universal`, {
                method: "POST",
                headers: {
                    "X-Task-ID": taskId
                },
                body: fd
            });
            if (!response.ok) {
                const errMsg = await extractErrorMessage(response, i18n('conversion_failed'));
                throw new Error(errMsg);
            }
            const blob = await response.blob();
            const sourceName = universalSelectedFile.name.replace(/\.[^.]+$/, "");
            const outName = `${sourceName}.${universalSelectedFormatTo}`;
            const saveState = await downloadBlob(blob, outName);
            stopGlobalProgress(true, i18n('conversion_success'));
            if (saveState !== 'canceled') {
                showToast("success", `🎉 ${i18n('conversion_success')} — ${outName}`);
                resetUniversalConverter();
            }
        } catch (err) {
            stopGlobalProgress(false);
            showToast("error", `⚠️ ${err.message}`);
        } finally {
            btnUniConvert.disabled = false;
            const sp = btnUniConvert.querySelector('span');
            if (sp) sp.textContent = i18n('btn_start_conversion');
            const ic = btnUniConvert.querySelector('i');
            if (ic) ic.className = "fa-solid fa-wand-magic-sparkles text-xl group-hover:animate-pulse text-gold-light";
            if (universalSelectedFile && universalSelectedFormatTo) {
                btnUniConvert.classList.remove("hidden");
            } else {
                btnUniConvert.classList.add("hidden");
            }
        }
    });

    // MAGIC ERASER
    const magicDropZone = document.getElementById("drop-zone-magic");
    const magicInput = document.getElementById("file-input-magic");
    const magicDropContainer = document.getElementById("magic-drop-container");
    const magicEditorContainer = document.getElementById("magic-editor-container");
    const magicCanvas = document.getElementById("magic-canvas");
    const magicBrushSlider = document.getElementById("magic-brush-slider");
    const magicBrushSizeVal = document.getElementById("magic-brush-size-val");
    const btnMagicClear = document.getElementById("btn-magic-clear-mask");
    const btnMagicClose = document.getElementById("btn-magic-close");
    const btnMagicApply = document.getElementById("btn-magic-apply");

    let magicOriginalFile = null;
    let magicCtx = null;
    let maskCanvas = null;
    let maskCtx = null;
    let isDrawing = false;
    let bgImageObj = null;

    if (magicDropZone) {
        setupDropZone(magicDropZone, magicInput, handleMagicFile);
    }

    function handleMagicFile(file) {
        const isImg = (file.type && file.type.startsWith("image/")) || /\.(jpe?g|png|webp|bmp|gif|tiff?)$/i.test(file.name || "");
        if (!isImg) {
            showToast("error", `⚠️ ${i18n('select_image_error')}`);
            return;
        }

        magicOriginalFile = file;
        const reader = new FileReader();
        reader.onload = (e) => {
            bgImageObj = new Image();
            bgImageObj.onload = () => {
                initMagicEditor();
            };
            bgImageObj.src = e.target.result;
        };
        reader.readAsDataURL(file);
    }

    function initMagicEditor() {
        magicDropContainer.classList.add("hidden");
        magicEditorContainer.classList.remove("hidden");
        magicEditorContainer.classList.add("flex");

        magicCanvas.width = bgImageObj.width;
        magicCanvas.height = bgImageObj.height;

        maskCanvas = document.createElement("canvas");
        maskCanvas.width = bgImageObj.width;
        maskCanvas.height = bgImageObj.height;

        magicCtx = magicCanvas.getContext("2d");
        maskCtx = maskCanvas.getContext("2d");

        resetMagicMask();
    }

    function resetMagicMask() {
        if (!magicCtx || !maskCtx) return;

        magicCtx.clearRect(0, 0, magicCanvas.width, magicCanvas.height);
        magicCtx.drawImage(bgImageObj, 0, 0);

        maskCtx.fillStyle = "black";
        maskCtx.fillRect(0, 0, maskCanvas.width, maskCanvas.height);
    }

    function getMousePos(evt) {
        const rect = magicCanvas.getBoundingClientRect();
        const scaleX = magicCanvas.width / rect.width;
        const scaleY = magicCanvas.height / rect.height;

        // Touch events
        let clientX = evt.clientX;
        let clientY = evt.clientY;
        if (evt.touches && evt.touches.length > 0) {
            clientX = evt.touches[0].clientX;
            clientY = evt.touches[0].clientY;
        }

        return {
            x: (clientX - rect.left) * scaleX,
            y: (clientY - rect.top) * scaleY
        };
    }

    function getScaledBrushSize() {
        const rect = magicCanvas.getBoundingClientRect();
        const ratio = rect.width > 0 ? (magicCanvas.width / rect.width) : 1;
        return Math.max(1, parseInt(magicBrushSlider.value, 10) * ratio);
    }

    function startDrawing(e) {
        e.preventDefault();
        if (!magicCtx || !maskCtx) return;
        isDrawing = true;
        const pos = getMousePos(e);
        const brushSize = getScaledBrushSize();
        const radius = brushSize / 2;

        // Draw an immediate dot so single clicks/taps mark the canvas cleanly
        magicCtx.beginPath();
        magicCtx.fillStyle = "rgba(0, 255, 100, 0.4)";
        magicCtx.arc(pos.x, pos.y, radius, 0, Math.PI * 2);
        magicCtx.fill();
        magicCtx.beginPath();
        magicCtx.moveTo(pos.x, pos.y);

        maskCtx.beginPath();
        maskCtx.fillStyle = "white";
        maskCtx.arc(pos.x, pos.y, radius, 0, Math.PI * 2);
        maskCtx.fill();
        maskCtx.beginPath();
        maskCtx.moveTo(pos.x, pos.y);
    }

    function stopDrawing() {
        isDrawing = false;
        if (magicCtx) magicCtx.beginPath();
        if (maskCtx) maskCtx.beginPath();
    }

    function draw(e) {
        if (!isDrawing || !magicCtx || !maskCtx) return;
        e.preventDefault();

        const pos = getMousePos(e);
        const brushSize = getScaledBrushSize();

        magicCtx.lineWidth = brushSize;
        magicCtx.lineCap = "round";
        magicCtx.lineJoin = "round";
        magicCtx.strokeStyle = "rgba(0, 255, 100, 0.4)";

        magicCtx.lineTo(pos.x, pos.y);
        magicCtx.stroke();
        magicCtx.beginPath();
        magicCtx.moveTo(pos.x, pos.y);

        maskCtx.lineWidth = brushSize;
        maskCtx.lineCap = "round";
        maskCtx.lineJoin = "round";
        maskCtx.strokeStyle = "white";

        maskCtx.lineTo(pos.x, pos.y);
        maskCtx.stroke();
        maskCtx.beginPath();
        maskCtx.moveTo(pos.x, pos.y);
    }

    if (magicCanvas) {
        magicCanvas.addEventListener("mousedown", startDrawing);
        magicCanvas.addEventListener("mousemove", draw);
        magicCanvas.addEventListener("mouseup", stopDrawing);
        magicCanvas.addEventListener("mouseleave", stopDrawing);

        // Touch support
        magicCanvas.addEventListener("touchstart", startDrawing, { passive: false });
        magicCanvas.addEventListener("touchmove", draw, { passive: false });
        magicCanvas.addEventListener("touchend", stopDrawing);
        magicCanvas.addEventListener("touchcancel", stopDrawing);
    }

    if (magicBrushSlider) {
        magicBrushSlider.addEventListener("input", (e) => {
            magicBrushSizeVal.textContent = e.target.value;
        });
    }

    if (btnMagicClear) {
        btnMagicClear.addEventListener("click", resetMagicMask);
    }

    if (btnMagicClose) {
        btnMagicClose.addEventListener("click", () => {
            magicOriginalFile = null;
            magicInput.value = "";
            magicEditorContainer.classList.add("hidden");
            magicEditorContainer.classList.remove("flex");
            magicDropContainer.classList.remove("hidden");
        });
    }

    if (btnMagicApply) {
        btnMagicApply.addEventListener("click", () => {
            if (!magicOriginalFile || !maskCanvas) return;

            const resetMagicBtn = () => {
                btnMagicApply.classList.remove("hidden");
                btnMagicApply.disabled = false;
                btnMagicApply.querySelector('span').textContent = i18n('btn_magic_erase');
                btnMagicApply.querySelector('i').className = "fa-solid fa-wand-magic-sparkles text-xl group-hover:animate-pulse text-gold-light";
            };

            btnMagicApply.disabled = true;
            btnMagicApply.classList.add("hidden");
            btnMagicApply.querySelector('span').textContent = i18n('erasing_ai');
            btnMagicApply.querySelector('i').className = "fa-solid fa-circle-notch fa-spin text-white text-xl";

            const taskId = generateTaskId();
            startGlobalProgress(taskId);

            maskCanvas.toBlob(async (maskBlob) => {
                if (!maskBlob) {
                    stopGlobalProgress(false);
                    showToast("error", `⚠️ ${i18n('image_encode_failed')}`);
                    resetMagicBtn();
                    return;
                }

                const fd = new FormData();
                fd.append("image", magicOriginalFile);
                fd.append("mask", maskBlob, "mask.png");

                let resultObjUrl = null;
                try {
                    const response = await fetch(`${getApiBaseUrl()}/magic-erase`, {
                        method: "POST",
                        headers: {
                            "X-Task-ID": taskId
                        },
                        body: fd
                    });
                    if (!response.ok) {
                        const errMsg = await extractErrorMessage(response, i18n('erase_failed'));
                        throw new Error(errMsg);
                    }
                    const blob = await response.blob();
                    resultObjUrl = URL.createObjectURL(blob);

                    const resultObj = await new Promise((resolve, reject) => {
                        const img = new Image();
                        img.onload = () => resolve(img);
                        img.onerror = () => reject(new Error(i18n('image_load_failed')));
                        img.src = resultObjUrl;
                    });
                    URL.revokeObjectURL(resultObjUrl);
                    resultObjUrl = null;

                    magicCtx.clearRect(0, 0, magicCanvas.width, magicCanvas.height);
                    magicCtx.drawImage(resultObj, 0, 0);
                    bgImageObj = resultObj;

                    maskCtx.fillStyle = "black";
                    maskCtx.fillRect(0, 0, maskCanvas.width, maskCanvas.height);

                    const sourceName = magicOriginalFile.name.replace(/\.[^.]+$/, "");
                    const outName = `${sourceName}_erased.png`;

                    // Convert Blob to File to allow further user edits
                    magicOriginalFile = new File([blob], outName, { type: blob.type || "image/png" });

                    const saveState = await downloadBlob(blob, outName);
                    stopGlobalProgress(true, i18n('completed'));
                    if (saveState !== 'canceled') {
                        showToast("success", i18n('erase_success'));
                    }
                } catch (err) {
                    if (resultObjUrl) URL.revokeObjectURL(resultObjUrl);
                    stopGlobalProgress(false);
                    showToast("error", `⚠️ ${err.message}`);
                } finally {
                    resetMagicBtn();
                }
            }, "image/png");
        });
    }

    // IMAGE UPSCALER
    const dropUpscale = document.getElementById("drop-zone-upscale");
    const inputUpscale = document.getElementById("file-input-upscale");
    const infoUpscale = document.getElementById("info-upscale");
    const infoUpscaleName = document.getElementById("info-upscale-name");
    const infoUpscaleSize = document.getElementById("info-upscale-size");
    const upscalePanel = document.getElementById("upscale-panel");
    const upscaleProcessing = document.getElementById("upscale-processing");
    const btnUpscaleApply = document.getElementById("btn-upscale-apply");
    const upscaleOptions = document.querySelectorAll(".upscale-option-btn");

    let upscaleFile = null;
    let selectedScale = 2; // Default scale
    let selectedModel = "general"; // Default model

    if (dropUpscale) {
        setupDropZone(dropUpscale, inputUpscale, handleUpscaleFile, (e) => {
            if (e.target.closest("#upscale-panel")) return true; // Do not trigger file dialog when clicking inside panel
        });
    }

    function handleUpscaleFile(file) {
        const isImg = (file.type && file.type.startsWith("image/")) || /\.(jpe?g|png|webp|bmp|gif|tiff?)$/i.test(file.name || "");
        if (!isImg) {
            showToast("error", `⚠️ ${i18n('select_image_error')}`);
            return;
        }

        upscaleFile = file;

        infoUpscaleName.textContent = file.name;
        infoUpscaleSize.textContent = formatBytes(file.size);
        infoUpscale.classList.remove("hidden");
        infoUpscale.classList.add("visible");

        upscalePanel.classList.remove("hidden");
        upscalePanel.classList.add("flex");
        upscaleProcessing.classList.add("hidden");

        btnUpscaleApply.disabled = false;
        btnUpscaleApply.querySelector('span').textContent = i18n('btn_start_upscale');
        btnUpscaleApply.querySelector('i').className = "fa-solid fa-wand-magic-sparkles text-xl group-hover:animate-pulse text-gold-light";
    }

    upscaleOptions.forEach(btn => {
        btn.addEventListener("click", () => {
            upscaleOptions.forEach(b => {
                b.classList.remove("ring-2", "ring-purple-500", "bg-black/40", "text-white", "border-transparent");
                b.classList.add("border-white/5", "bg-white/5", "text-gray-300");
                const icon = b.querySelector("i");
                if (icon) {
                    icon.classList.remove("text-purple-400");
                    icon.classList.add("text-gray-500");
                }
            });

            btn.classList.add("ring-2", "ring-purple-500", "bg-black/40", "text-white", "border-transparent");
            btn.classList.remove("border-white/5", "bg-white/5", "text-gray-300");
            const btnIcon = btn.querySelector("i");
            if (btnIcon) {
                btnIcon.classList.add("text-purple-400");
                btnIcon.classList.remove("text-gray-500");
            }

            selectedScale = parseInt(btn.dataset.scale);
        });
    });

    const upscaleModelOptions = document.querySelectorAll(".upscale-model-btn");
    upscaleModelOptions.forEach(btn => {
        btn.addEventListener("click", () => {
            upscaleModelOptions.forEach(b => {
                b.classList.remove("ring-2", "ring-purple-500", "bg-black/40", "text-white", "border-transparent");
                b.classList.add("border-white/5", "bg-white/5", "text-gray-300");
                const icon = b.querySelector("i");
                if (icon) {
                    icon.classList.remove("text-purple-400");
                    icon.classList.add("text-gray-500");
                }
            });

            btn.classList.add("ring-2", "ring-purple-500", "bg-black/40", "text-white", "border-transparent");
            btn.classList.remove("border-white/5", "bg-white/5", "text-gray-300");
            const btnIcon = btn.querySelector("i");
            if (btnIcon) {
                btnIcon.classList.add("text-purple-400");
                btnIcon.classList.remove("text-gray-500");
            }

            selectedModel = btn.dataset.model || "general";
        });
    });

    if (btnUpscaleApply) {
        btnUpscaleApply.addEventListener("click", async () => {
            if (!upscaleFile) return;

            btnUpscaleApply.disabled = true;
            btnUpscaleApply.classList.add("hidden");
            btnUpscaleApply.querySelector('span').textContent = i18n('erasing_ai');
            btnUpscaleApply.querySelector('i').className = "fa-solid fa-circle-notch fa-spin text-white text-xl";

            const taskId = generateTaskId();
            startGlobalProgress(taskId);

            upscaleProcessing.classList.remove("hidden");

            const fd = new FormData();
            fd.append("file", upscaleFile);
            fd.append("scale", selectedScale);
            fd.append("model_type", selectedModel);

            try {
                const response = await fetch(`${getApiBaseUrl()}/upscale-image`, {
                    method: "POST",
                    headers: {
                        "X-Task-ID": taskId
                    },
                    body: fd
                });
                upscaleProcessing.classList.add("hidden");
                if (!response.ok) {
                    const errMsg = await extractErrorMessage(response, i18n('action_failed'));
                    throw new Error(errMsg);
                }
                const blob = await response.blob();
                const sourceName = upscaleFile.name.replace(/\.[^.]+$/, "");
                const origExt = (upscaleFile.name.split('.').pop() || 'png').toLowerCase();
                const headerName = parseContentDispositionFilename(response, "");
                let outExt = "";
                if (headerName && headerName.includes(".")) {
                    outExt = headerName.split(".").pop().toLowerCase();
                } else if (blob.type) {
                    outExt = mimeToImageExt(blob.type, origExt);
                } else {
                    outExt = origExt;
                }
                const outName = `${sourceName}_upscaled_${selectedScale}x.${outExt}`;
                const saveState = await downloadBlob(blob, outName);
                stopGlobalProgress(true, i18n('completed'));
                if (saveState !== 'canceled') {
                    showToast("success", `🎉 ${i18n('pixel_upscale_success')} — ${outName}`);
                }
            } catch (err) {
                stopGlobalProgress(false);
                upscaleProcessing.classList.add("hidden");
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnUpscaleApply.classList.remove("hidden");
                btnUpscaleApply.disabled = false;
                btnUpscaleApply.querySelector('span').textContent = i18n('btn_start_upscale');
                btnUpscaleApply.querySelector('i').className = "fa-solid fa-wand-magic-sparkles text-xl group-hover:animate-pulse text-gold-light";
            }
        });
    }

    // BACKGROUND REMOVER
    const dropBg = document.getElementById("drop-zone-bg");
    const inputBg = document.getElementById("file-input-bg");
    const progBg = document.getElementById("progress-bg");
    const barBg = document.getElementById("bar-bg");
    const infoBg = document.getElementById("info-bg");
    const infoBgName = document.getElementById("info-bg-name");
    const infoBgSize = document.getElementById("info-bg-size");
    const bgPanel = document.getElementById("bg-panel");
    const previewOrig = document.getElementById("bg-preview-original");
    const previewResult = document.getElementById("bg-preview-result");
    const resultPlaceh = document.getElementById("bg-result-placeholder");
    const aiProcessing = document.getElementById("ai-processing");
    const btnRemoveBg = document.getElementById("btn-remove-bg");

    let bgFile = null;

    setupDropZone(dropBg, inputBg, handleBgFile, (e) => {
        if (e.target.closest("#bg-panel")) return true;
    });

    function handleBgFile(file) {
        const isImg = (file.type && file.type.startsWith("image/")) || /\.(jpe?g|png|webp|bmp|gif|tiff?)$/i.test(file.name || "");
        if (!isImg) {
            showToast("error", `⚠️ ${i18n('select_image_error')}`);
            return;
        }

        bgFile = file;

        infoBgName.textContent = file.name;
        infoBgSize.textContent = formatBytes(file.size);
        infoBg.classList.add("visible");

        const reader = new FileReader();
        reader.onload = (e) => {
            previewOrig.src = e.target.result;
        };
        reader.readAsDataURL(file);

        bgPanel.classList.remove("hidden");
        previewResult.classList.add("hidden");
        if (previewResult.src && previewResult.src.startsWith("blob:")) {
            URL.revokeObjectURL(previewResult.src);
        }
        previewResult.src = "";
        resultPlaceh.classList.remove("hidden");
        aiProcessing.classList.add("hidden");
        btnRemoveBg.disabled = false;
        btnRemoveBg.innerHTML = `<i class="fa-solid fa-wand-magic-sparkles"></i><span>${escapeHtml(i18n('btn_remove_bg'))}</span>`;
    }

    btnRemoveBg.addEventListener("click", (e) => {
        e.stopPropagation();
        if (!bgFile) return;
        removeBgRequest(bgFile);
    });

    function resetBgProgressUI() {
        progBg.classList.remove("visible");
        barBg.style.width = "0%";
        const pctBg = document.getElementById("percent-bg");
        if (pctBg) pctBg.textContent = "0%";
        btnRemoveBg.classList.remove("hidden");
        btnRemoveBg.disabled = false;
        btnRemoveBg.innerHTML = `<i class="fa-solid fa-wand-magic-sparkles"></i><span>${escapeHtml(i18n('btn_remove_bg'))}</span>`;
    }

    function removeBgRequest(file) {
        const taskId = generateTaskId();
        startGlobalProgress(taskId);

        const fd = new FormData();
        fd.append("file", file);
        const xhr = new XMLHttpRequest();

        progBg.classList.add("visible");
        barBg.style.width = "0%";
        btnRemoveBg.disabled = true;
        btnRemoveBg.classList.add("hidden");
        btnRemoveBg.innerHTML = `<div class="spinner visible" style="width:18px;height:18px;border-width:2px;display:inline-block"></div><span>${escapeHtml(i18n('processing'))}</span>`;

        aiProcessing.classList.remove("hidden");

        xhr.responseType = "blob";

        xhr.upload.addEventListener("progress", (e) => {
            if (e.lengthComputable) {
                const percent = Math.round((e.loaded / e.total) * 100);
                barBg.style.width = percent + "%";
                const pctBg = document.getElementById("percent-bg");
                if (pctBg) pctBg.textContent = percent + "%";
            }
        });

        xhr.addEventListener("load", async () => {
            barBg.style.width = "100%";
            aiProcessing.classList.add("hidden");

            if (xhr.status === 200) {
                const blob = xhr.response;
                // Revoke previous blob URL to prevent memory leaks
                if (previewResult.src && previewResult.src.startsWith("blob:")) {
                    URL.revokeObjectURL(previewResult.src);
                }
                const url = URL.createObjectURL(blob);
                previewResult.src = url;
                previewResult.classList.remove("hidden");
                resultPlaceh.classList.add("hidden");

                const stem = file.name.replace(/\.[^.]+$/, "");
                const saveState = await downloadBlob(blob, `${stem}_nobg.png`);

                stopGlobalProgress(true, i18n('bg_removed_done'));
                if (saveState !== 'canceled') {
                    showToast("success", `🪄 ${i18n('bg_removed_done')}`);
                }
            } else {
                stopGlobalProgress(false);
                readBlobError(xhr.response);
            }
            setTimeout(resetBgProgressUI, 1500);
        });

        xhr.addEventListener("error", () => {
            stopGlobalProgress(false);
            aiProcessing.classList.add("hidden");
            showToast("error", `⚠️ ${i18n('server_error')}`);
            resetBgProgressUI();
        });

        xhr.addEventListener("abort", () => {
            stopGlobalProgress(false);
            aiProcessing.classList.add("hidden");
            resetBgProgressUI();
        });

        xhr.open("POST", `${getApiBaseUrl()}/remove-background`);
        xhr.setRequestHeader("X-Task-ID", taskId);
        xhr.send(fd);
    }

    const videoUrlInput = document.getElementById("video-url-input");
    const btnFetchInfo = document.getElementById("btn-fetch-info");
    const fetchLoading = document.getElementById("video-fetch-loading");
    const videoInfoPanel = document.getElementById("video-info-panel");
    const videoThumbnail = document.getElementById("video-thumbnail");
    const videoDuration = document.getElementById("video-duration");
    const videoTitle = document.getElementById("video-title");
    const videoUploader = document.getElementById("video-uploader");
    const videoFormatChips = document.getElementById("video-format-chips");
    const btnDownloadVideo = document.getElementById("btn-download-video");
    const downloadLoading = document.getElementById("video-download-loading");

    let currentVideoUrl = "";
    let selectedVideoFormat = "best";
    let activeDownloadAbortController = null;

    function _resolutionIcon(h) {
        if (h >= 2160) return "fa-crown";
        if (h >= 1440) return "fa-star";
        if (h >= 1080) return "fa-circle-play";
        if (h >= 720) return "fa-film";
        return "fa-compact-disc";
    }

    function _resolutionLabel(h) {
        if (h >= 2160) return `${h}p (4K)`;
        if (h >= 1440) return `${h}p (2K)`;
        if (h >= 1080) return `${h}p (Full HD)`;
        if (h >= 720) return `${h}p (HD)`;
        return `${h}p`;
    }

    function createFormatChip(formatKey, iconClass, labelText, isSelected = false) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = isSelected ? "format-chip selected" : "format-chip";
        chip.dataset.format = formatKey;
        const icon = document.createElement("i");
        icon.className = `fa-solid ${iconClass}`;
        const label = document.createElement("span");
        label.textContent = labelText;
        chip.append(icon, label);
        chip.addEventListener("click", () => {
            videoFormatChips.querySelectorAll(".format-chip").forEach(c => c.classList.remove("selected"));
            chip.classList.add("selected");
            selectedVideoFormat = formatKey;
        });
        return chip;
    }

    function setDownloadBtnLoading(text) {
        const sp = document.createElement("div");
        sp.className = "spinner visible";
        sp.style.cssText = "width:18px;height:18px;border-width:2px;display:inline-block";
        const label = document.createElement("span");
        label.textContent = text;
        btnDownloadVideo.replaceChildren(sp, label);
    }

    function setDownloadBtnIdle() {
        const icon = document.createElement("i");
        icon.className = "fa-solid fa-download";
        const label = document.createElement("span");
        label.textContent = i18n('btn_start_download');
        btnDownloadVideo.replaceChildren(icon, label);
    }

    function buildVideoFormatChips(resolutions) {
        videoFormatChips.replaceChildren();

        const filtered = (resolutions || []).map(Number).filter(h => Number.isFinite(h) && h >= 240);

        videoFormatChips.appendChild(createFormatChip("best", "fa-crown", i18n('best_quality'), true));

        filtered.forEach((h) => {
            videoFormatChips.appendChild(createFormatChip(String(h), _resolutionIcon(h), _resolutionLabel(h), false));
        });

        videoFormatChips.appendChild(createFormatChip("mp3", "fa-music", i18n('only_audio'), false));

        selectedVideoFormat = "best";
    }

    videoUrlInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
            e.preventDefault();
            btnFetchInfo.click();
        }
    });

    btnFetchInfo.addEventListener("click", async () => {
        const url = videoUrlInput.value.trim();
        if (!url) {
            showToast("error", `⚠️ ${i18n('url_error')}`);
            return;
        }

        btnFetchInfo.disabled = true;
        fetchLoading.classList.remove("hidden");
        videoInfoPanel.classList.add("hidden");
        spinner.classList.add("visible");

        try {
            const res = await fetch(`${getApiBaseUrl()}/fetch-video-info`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ url }),
            });

            if (!res.ok) {
                const errMsg = await extractErrorMessage(res, i18n('fetch_error'));
                showToast("error", `⚠️ ${errMsg}`);
                return;
            }

            const data = await res.json();

            if (!data.success) {
                showToast("error", `⚠️ ${data.message || data.detail || i18n('fetch_error')}`);
                return;
            }

            currentVideoUrl = url;
            videoThumbnail.src = isSafeHttpUrl(data.thumbnail) ? data.thumbnail : "";
            videoDuration.textContent = data.duration || "";
            videoTitle.textContent = data.title || i18n('unknown');
            videoUploader.textContent = data.uploader ? `📺 ${data.uploader}` : "";

            const resolutions = data.resolutions || [];
            buildVideoFormatChips(resolutions);

            videoInfoPanel.classList.remove("hidden");
            showToast("success", `✅ ${i18n('fetch_success')}`);

        } catch (err) {
            showToast("error", `⚠️ ${i18n('server_error')}`);
        } finally {
            btnFetchInfo.disabled = false;
            fetchLoading.classList.add("hidden");
            spinner.classList.remove("visible");
        }
    });

    btnDownloadVideo.addEventListener("click", async () => {
        if (!currentVideoUrl) {
            showToast("error", `⚠️ ${i18n('fetch_info_first')}`);
            return;
        }

        if (activeDownloadAbortController) {
            activeDownloadAbortController.abort();
        }
        activeDownloadAbortController = new AbortController();
        const signal = activeDownloadAbortController.signal;

        btnDownloadVideo.disabled = true;
        btnDownloadVideo.classList.add("hidden");
        setDownloadBtnLoading(i18n('video_starting'));
        downloadLoading.classList.remove("hidden");
        spinner.classList.add("visible");

        try {
            const startRes = await fetch(`${getApiBaseUrl()}/start-download`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    url: currentVideoUrl,
                    format_id: selectedVideoFormat,
                    title: videoTitle.textContent || "video"
                }),
                signal
            });

            if (!startRes.ok) {
                const errMsg = await extractErrorMessage(startRes, i18n('download_failed'));
                showToast("error", `⚠️ ${errMsg}`);
                resetVideoUI();
                return;
            }

            const startData = await startRes.json();
            if (!startData.success) {
                showToast("error", `⚠️ ${startData.message || startData.detail || i18n('download_failed')}`);
                resetVideoUI();
                return;
            }

            const taskId = startData.task_id;
            setDownloadBtnLoading(`${i18n('video_downloading')} 0%`);

            const downloadResult = await pollDownloadStatus(taskId, signal);
            if (signal.aborted) return;

            if (downloadResult.status === "done") {
                setDownloadBtnLoading(i18n('video_save_as'));

                let savedViaNative = false;
                if (IS_HOST_PAGE) {
                    try {
                        const saveRes = await fetch(`${getApiBaseUrl()}/api/save-task-file`, {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({
                                task_id: taskId,
                                suggested_name: downloadResult.filename || "video.mp4"
                            })
                        });
                        if (saveRes.ok) {
                            const saveJson = await saveRes.json();
                            if (saveJson.success && saveJson.saved_path) {
                                savedViaNative = true;
                                showToast("success", `🎉 ${i18n('video_saved')}${saveJson.saved_path}`);
                            } else if (saveJson.canceled) {
                                savedViaNative = true;
                                showToast("info", i18n('video_save_canceled'));
                            }
                        }
                    } catch (e) {
                        console.warn("Native save dialog fallback:", e);
                    }
                }

                if (!savedViaNative) {
                    const a = document.createElement("a");
                    a.href = `${getApiBaseUrl()}/download-file/${taskId}`;
                    a.download = downloadResult.filename || "video.mp4";
                    document.body.appendChild(a);
                    a.click();
                    a.remove();
                    showToast("success", `🎉 ${i18n('download_success')} — ${downloadResult.filename}`);
                }
            } else {
                showToast("error", `⚠️ ${downloadResult.error || i18n('download_failed')}`);
            }

        } catch (err) {
            if (err && err.name === "AbortError") return;
            showToast("error", `⚠️ ${i18n('server_error')}`);
        } finally {
            resetVideoUI();
        }
    });

    async function pollDownloadStatus(taskId, signal) {
        const loadingText = downloadLoading.querySelector("p.text-sm");
        let consecutiveErrors = 0;
        const maxErrors = 5;

        while (!signal || !signal.aborted) {
            await new Promise((resolve) => {
                const timer = setTimeout(resolve, 800);
                if (signal) {
                    signal.addEventListener("abort", () => {
                        clearTimeout(timer);
                        resolve();
                    }, { once: true });
                }
            });
            if (signal && signal.aborted) {
                return { status: "canceled" };
            }

            try {
                const res = await fetch(`${getApiBaseUrl()}/download-status/${taskId}`, { signal });
                if (!res.ok) {
                    const errMsg = await extractErrorMessage(res, i18n('download_failed'));
                    return { status: "error", error: errMsg };
                }
                const data = await res.json();
                consecutiveErrors = 0;

                if (!data.success) {
                    return { status: "error", error: data.message || data.detail || i18n('download_failed') };
                }

                const pct = data.progress || 0;
                const speedInfo = data.speed ? ` · ${data.speed}` : "";

                setDownloadBtnLoading(`${i18n('video_downloading')} ${pct}%${speedInfo}`);

                if (loadingText) {
                    if (pct >= 97) {
                        loadingText.textContent = i18n('video_merging');
                    } else {
                        loadingText.textContent = `${i18n('video_downloading')} ${pct}%${speedInfo}`;
                    }
                }

                if (data.status === "done") {
                    return { status: "done", filename: data.filename };
                } else if (data.status === "error") {
                    return { status: "error", error: data.error };
                }

            } catch (e) {
                if (e && e.name === "AbortError") {
                    return { status: "canceled" };
                }
                consecutiveErrors += 1;
                if (consecutiveErrors >= maxErrors) {
                    return { status: "error", error: i18n('server_error') };
                }
            }
        }
        return { status: "canceled" };
    }

    function resetVideoUI() {
        btnDownloadVideo.classList.remove("hidden");
        btnDownloadVideo.disabled = false;
        setDownloadBtnIdle();
        downloadLoading.classList.add("hidden");
        spinner.classList.remove("visible");
    }

    const dropVault = document.getElementById("drop-zone-vault");
    const inputVaultMulti = document.getElementById("file-input-vault-multi");
    const inputVaultDir = document.getElementById("file-input-vault-dir");
    const btnModeFile = document.getElementById("vault-mode-file");
    const btnModeDir = document.getElementById("vault-mode-dir");
    const vaultDropTitle = document.getElementById("vault-drop-title");
    const vaultIcon = document.getElementById("vault-icon");
    const vaultDropHint = document.getElementById("vault-drop-hint");

    const infoVault = document.getElementById("info-vault");
    const infoVaultName = document.getElementById("info-vault-name");
    const infoVaultSize = document.getElementById("info-vault-size");
    const btnVaultClear = document.getElementById("btn-vault-clear");
    const vaultPanel = document.getElementById("vault-panel");

    const vaultPassword = document.getElementById("vault-password");
    const btnVaultEncrypt = document.getElementById("btn-vault-encrypt");
    const btnVaultDecrypt = document.getElementById("btn-vault-decrypt");

    let vaultFiles = [];
    let vaultMode = "file"; // 'file' or 'dir'

    function updateVaultModeUI() {
        if (vaultMode === "file") {
            btnModeFile.className = "px-6 py-3 rounded-xl font-bold text-white bg-black/40 ring-2 ring-purple-500 transition-all flex items-center gap-2 shadow-[0_0_15px_rgba(168,85,247,0.3)]";
            btnModeDir.className = "px-6 py-3 rounded-xl font-bold text-gray-300 bg-white/5 hover:bg-white/10 transition-all flex items-center gap-2 border border-white/10";
            vaultDropTitle.textContent = i18n('vault_drop_text');
            vaultIcon.innerHTML = `<i class="fa-solid fa-file-shield"></i>`;
            if (vaultDropHint) vaultDropHint.innerHTML = i18n('vault_drop_click');

            if (btnVaultDecrypt) btnVaultDecrypt.classList.remove("hidden");
            if (btnVaultEncrypt) {
                btnVaultEncrypt.classList.remove("hidden");
                btnVaultEncrypt.innerHTML = `<i class="fa-solid fa-lock"></i> ${i18n('btn_vault_encrypt')}`;
            }
        } else {
            btnModeDir.className = "px-6 py-3 rounded-xl font-bold text-white bg-black/40 ring-2 ring-purple-500 transition-all flex items-center gap-2 shadow-[0_0_15px_rgba(168,85,247,0.3)]";
            btnModeFile.className = "px-6 py-3 rounded-xl font-bold text-gray-300 bg-white/5 hover:bg-white/10 transition-all flex items-center gap-2 border border-white/10";
            vaultDropTitle.textContent = i18n('vault_drop_folder_title');
            vaultIcon.innerHTML = `<i class="fa-solid fa-folder-closed"></i>`;
            if (vaultDropHint) vaultDropHint.innerHTML = i18n('vault_drop_hint_folder');

            if (btnVaultDecrypt) btnVaultDecrypt.classList.add("hidden");
            if (btnVaultEncrypt) {
                btnVaultEncrypt.classList.remove("hidden");
                btnVaultEncrypt.innerHTML = `<i class="fa-solid fa-folder-tree"></i> ${i18n('vault_encrypt_folder_btn')}`;
            }
        }
    }

    if (btnModeFile) {
        btnModeFile.addEventListener("click", () => {
            vaultMode = "file";
            updateVaultModeUI();
        });
    }

    if (btnModeDir) {
        btnModeDir.addEventListener("click", () => {
            vaultMode = "dir";
            updateVaultModeUI();
        });
    }

    function addVaultFiles(fileList) {
        if (!fileList || fileList.length === 0) return;
        for (let i = 0; i < fileList.length; i++) {
            // Ignorating empty files/folders in directory drop if needed
            vaultFiles.push(fileList[i]);
        }
        updateVaultUI();
    }

    function updateVaultUI() {
        if (vaultFiles.length === 0) {
            infoVault.classList.remove("visible");
            infoVault.classList.add("hidden");
            vaultPanel.classList.remove("flex");
            vaultPanel.classList.add("hidden");
            vaultPassword.value = "";
            return;
        }

        if (vaultFiles.length === 1) {
            infoVaultName.textContent = vaultFiles[0].name;
            infoVaultSize.textContent = formatBytes(vaultFiles[0].size);
        } else {
            const totalSize = vaultFiles.reduce((acc, f) => acc + f.size, 0);
            infoVaultName.textContent = `${vaultFiles.length} ${i18n('folder_selected')}`;
            infoVaultSize.textContent = `${i18n('total_size')} ${formatBytes(totalSize)}`;
        }

        infoVault.classList.remove("hidden");
        infoVault.classList.add("visible");

        vaultPanel.classList.remove("hidden");
        vaultPanel.classList.add("flex");
    }

    if (inputVaultMulti) {
        inputVaultMulti.addEventListener("change", (e) => { addVaultFiles(e.target.files); });
    }
    if (inputVaultDir) {
        inputVaultDir.addEventListener("change", (e) => { addVaultFiles(e.target.files); });
    }

    if (dropVault) {
        dropVault.addEventListener("click", (e) => {
            if (e.target.closest("#btn-vault-clear") || e.target.closest("#info-vault") || e.target.tagName.toLowerCase() === 'input') {
                return;
            }

            if (vaultMode === "file") {
                inputVaultMulti.click();
            } else {
                inputVaultDir.click();
            }
        });

        dropVault.addEventListener("dragover", (e) => {
            e.preventDefault();
            dropVault.classList.add("drag-over");
        });
        dropVault.addEventListener("dragleave", (e) => {
            e.preventDefault();
            dropVault.classList.remove("drag-over");
        });
        dropVault.addEventListener("drop", (e) => {
            e.preventDefault();
            dropVault.classList.remove("drag-over");
            if (e.target.closest("#btn-vault-clear") || e.target.closest("#info-vault")) return;

            if (e.dataTransfer && e.dataTransfer.files) {
                // Drop is handled uniformly, whether it's file or dir
                addVaultFiles(e.dataTransfer.files);
            }
        });
    }

    if (btnVaultClear) {
        btnVaultClear.addEventListener("click", (e) => {
            e.stopPropagation(); // prevent opening file chooser
            vaultFiles = [];
            if (inputVaultMulti) inputVaultMulti.value = "";
            if (inputVaultDir) inputVaultDir.value = "";
            updateVaultUI();
        });
    }

    async function processVaultRequest(endpoint) {
        if (vaultFiles.length === 0) return;
        const pwd = vaultPassword.value.trim();
        if (!pwd) {
            showToast("error", `⚠️ ${i18n('enter_password')}`);
            return;
        }

        const isEncrypt = endpoint === "/encrypt-file";
        const btn = isEncrypt ? btnVaultEncrypt : btnVaultDecrypt;
        const originalContent = btn.innerHTML;

        if (btnVaultEncrypt) btnVaultEncrypt.classList.add("hidden");
        if (btnVaultDecrypt) btnVaultDecrypt.classList.add("hidden");
        btn.disabled = true;
        btn.innerHTML = `<div class="spinner visible" style="width:18px;height:18px;border-width:2px;display:inline-block"></div><span>${escapeHtml(i18n('processing'))}</span>`;

        const taskId = generateTaskId();
        startGlobalProgress(taskId);
        if (globalProgressMessage) {
            globalProgressMessage.textContent = i18n('encrypting_data');
        }

        const fd = new FormData();
        if (isEncrypt) {
            vaultFiles.forEach((f) => {
                const path = f.webkitRelativePath || f.name;
                fd.append("files", f, path);
            });
        } else {
            fd.append("file", vaultFiles[0], vaultFiles[0].name);
        }
        fd.append("password", pwd);

        try {
            const response = await fetch(`${getApiBaseUrl()}${endpoint}`, {
                method: "POST",
                headers: {
                    "X-Task-ID": taskId
                },
                body: fd
            });
            if (!response.ok) {
                if (response.status === 400 && !isEncrypt) {
                    throw new Error(i18n('wrong_password'));
                }
                const errMsg = await extractErrorMessage(response, i18n('vault_action_failed'));
                throw new Error(errMsg);
            }
            const blob = await response.blob();
            let fallbackName = "";
            if (isEncrypt) {
                if (vaultFiles.length === 1) {
                    fallbackName = `${vaultFiles[0].name}.enc`;
                } else {
                    fallbackName = "vault_archive.zip.enc";
                }
            } else {
                fallbackName = vaultFiles[0].name;
                if (fallbackName.toLowerCase().endsWith(".enc")) {
                    fallbackName = fallbackName.slice(0, -4);
                } else {
                    fallbackName = `decrypted_${fallbackName}`;
                }
            }
            const outName = parseContentDispositionFilename(response, fallbackName);

            const saveState = await downloadBlob(blob, outName);
            stopGlobalProgress(true, isEncrypt ? i18n('encrypt_success') : i18n('decrypt_success'));
            if (saveState !== 'canceled') {
                showToast("success", `🎉 ${i18n('completed')} — ${outName}`);
                if (btnVaultClear) {
                    btnVaultClear.click();
                }
            }
        } catch (err) {
            stopGlobalProgress(false);
            showToast("error", `⚠️ ${err.message}`);
        } finally {
            if (btnVaultEncrypt) {
                btnVaultEncrypt.classList.remove("hidden");
                btnVaultEncrypt.disabled = false;
            }
            if (btnVaultDecrypt) {
                btnVaultDecrypt.disabled = false;
                if (vaultMode === "file") {
                    btnVaultDecrypt.classList.remove("hidden");
                } else {
                    btnVaultDecrypt.classList.add("hidden");
                }
            }
            btn.innerHTML = originalContent;
        }
    }

    if (btnVaultEncrypt) {
        btnVaultEncrypt.addEventListener("click", () => processVaultRequest("/encrypt-file"));
    }

    if (btnVaultDecrypt) {
        btnVaultDecrypt.addEventListener("click", () => processVaultRequest("/decrypt-file"));
    }

    // ═══════════════════════════════════════════════════════════
    //  ORTAK FONKSİYONLAR
    // ═══════════════════════════════════════════════════════════

    /**
     * @param {HTMLElement} zone 
     * @param {HTMLInputElement} input 
     * @param {Function} onFile 
     * @param {Function} [clickGuard]
     */
    function setupDropZone(zone, input, onFile, clickGuard) {
        zone.addEventListener("click", (e) => {
            if (e.target === input || e.target.tagName.toLowerCase() === 'input') return;
            if (clickGuard && clickGuard(e)) return;
            input.click();
        });

        ["dragenter", "dragover"].forEach((evt) =>
            zone.addEventListener(evt, (e) => { e.preventDefault(); zone.classList.add("drag-over"); })
        );
        ["dragleave", "drop"].forEach((evt) =>
            zone.addEventListener(evt, (e) => { e.preventDefault(); zone.classList.remove("drag-over"); })
        );

        zone.addEventListener("drop", (e) => {
            if (e.dataTransfer.files.length > 0) onFile(e.dataTransfer.files[0]);
        });
        input.addEventListener("change", () => {
            if (input.files.length > 0) onFile(input.files[0]);
        });
    }

    async function downloadBlob(blob, filename) {
        // 0. Android app: WebView cannot save blob: URLs, use the native "Save as" bridge.
        if (window.GToolboxAndroid && typeof window.GToolboxAndroid.saveFile === 'function') {
            const dataUrl = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result);
                reader.onerror = () => reject(reader.error);
                reader.readAsDataURL(blob);
            });
            window.GToolboxAndroid.saveFile(filename, blob.type || 'application/octet-stream',
                String(dataUrl).split(',', 2)[1] || '');
            return 'saved';
        }

        // 1. Local PC host mode: open native "Save As" dialog
        if (IS_HOST_PAGE) {
            try {
                const fd = new FormData();
                fd.append("file", blob, filename);
                fd.append("suggested_filename", filename);

                const res = await fetch(`${getApiBaseUrl()}/api/save-blob-file`, {
                    method: "POST",
                    body: fd
                });
                if (res.ok) {
                    const data = await res.json();
                    if (data.success && data.saved_path) {
                        showToast("success", `💾 ${i18n('file_saved_prefix')} ${data.saved_path}`);
                        return 'saved';
                    } else if (data.canceled) {
                        showToast("info", i18n('file_save_canceled'));
                        return 'canceled';
                    }
                }
            } catch (err) {
                console.warn("Native save dialog fallback:", err);
            }
        }

        // 2. Modern Browser File System Access API
        if (window.showSaveFilePicker) {
            try {
                const ext = filename.split('.').pop() || '';
                const mimeType = blob.type || 'application/octet-stream';
                const handle = await window.showSaveFilePicker({
                    suggestedName: filename,
                    types: [{
                        description: `${ext.toUpperCase()} File`,
                        accept: { [mimeType]: [`.${ext}`] }
                    }]
                });
                const writable = await handle.createWritable();
                await writable.write(blob);
                await writable.close();
                showToast("success", `💾 ${i18n('file_saved_prefix')} ${handle.name}`);
                return 'saved';
            } catch (err) {
                if (err.name === 'AbortError') {
                    showToast("info", i18n('file_save_canceled'));
                    return 'canceled';
                }
            }
        }

        // 3. Classic browser download link fallback
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        return 'downloaded';
    }

    function readBlobError(blob) {
        const reader = new FileReader();
        reader.onload = () => {
            try {
                const err = JSON.parse(reader.result);
                showToast("error", `⚠️ ${err.message || err.detail || err.error || i18n('vault_action_failed')}`);
            } catch {
                showToast("error", `⚠️ ${i18n('vault_action_failed')}`);
            }
        };
        reader.readAsText(blob);
    }

    window.showToast = function (type, message, title = "") {
        const toast = document.createElement("div");
        toast.className = `toast ${type}`;

        const typeIcons = {
            success: "fa-circle-check",
            error: "fa-circle-xmark",
            info: "fa-circle-info",
            warning: "fa-triangle-exclamation"
        };

        const typeTitles = {
            success: i18n('toast_success'),
            error: i18n('toast_error'),
            info: i18n('toast_info'),
            warning: i18n('toast_warning')
        };

        const displayTitle = title || typeTitles[type] || i18n('toast_info');

        // Messages often carry server/file-name text: build with textContent, never innerHTML.
        const icon = document.createElement("i");
        icon.className = `fa-solid ${typeIcons[type] || typeIcons.info} toast-icon text-xl`;
        const body = document.createElement("div");
        body.className = "flex-1";
        const titleEl = document.createElement("p");
        titleEl.className = "font-bold text-sm text-white";
        titleEl.textContent = displayTitle;
        const msgEl = document.createElement("p");
        msgEl.className = "text-xs text-gray-400 mt-0.5";
        msgEl.textContent = String(message ?? "");
        body.append(titleEl, msgEl);
        toast.append(icon, body);
        toastContainer.appendChild(toast);
        setTimeout(() => {
            toast.classList.add("removing");
            toast.addEventListener("animationend", () => toast.remove());
        }, 4000);
    }

    function formatBytes(bytes) {
        if (bytes === 0) return "0 B";
        const k = 1024;
        const units = ["B", "KB", "MB", "GB"];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + " " + units[i];
    }

    const btnSyncUpdate = document.getElementById("btn-sync-update");
    const updateModal = document.getElementById("update-modal");

    if (btnSyncUpdate) {
        btnSyncUpdate.addEventListener("click", async () => {
            const taskId = generateTaskId();

            btnSyncUpdate.disabled = true;
            btnSyncUpdate.classList.add("opacity-50");

            startGlobalProgress(taskId);

            try {
                const response = await fetch("/apply-update", {
                    method: "POST",
                    headers: {
                        "X-Task-ID": taskId
                    }
                });

                if (!response.ok) {
                    const errMsg = await extractErrorMessage(response, i18n('update_failed'));
                    stopGlobalProgress(false);
                    showToast("error", `⚠️ ${errMsg}`);
                    return;
                }

                const data = await response.json();
                stopGlobalProgress(true, i18n('completed'));

                if (data.status === "up_to_date") {
                    showToast("info", `✅ ${data.message}`);
                } else {
                    updateModal.classList.remove("hidden");
                }
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${i18n('server_error')}: ${err.message}`);
            } finally {
                btnSyncUpdate.disabled = false;
                btnSyncUpdate.classList.remove("opacity-50");
            }
        });
    }

    // ═════════════════════════════════════════════════════════════
    // 1. VOCAL SEPARATOR (DEMUCS)
    // ═════════════════════════════════════════════════════════════
    let separatorFile = null;
    let selectedStems = "vocals";
    const dropSep = document.getElementById("drop-zone-separator");
    const inputSep = document.getElementById("file-input-separator");
    const infoSep = document.getElementById("info-separator");
    const nameSep = document.getElementById("info-separator-name");
    const sizeSep = document.getElementById("info-separator-size");
    const btnSepClear = document.getElementById("btn-separator-clear");
    const btnSepApply = document.getElementById("btn-separator-apply");
    const stemBtns = document.querySelectorAll(".separator-stem-btn");

    if (dropSep && inputSep) {
        const handleSepFile = (file) => {
            separatorFile = file;
            nameSep.textContent = separatorFile.name;
            sizeSep.textContent = formatBytes(separatorFile.size);
            infoSep.classList.remove("hidden");
            infoSep.classList.add("visible");
        };

        setupDropZone(dropSep, inputSep, handleSepFile, (e) => {
            return e.target === btnSepClear || btnSepClear?.contains(e.target);
        });

        btnSepClear.addEventListener("click", (e) => {
            e.stopPropagation();
            separatorFile = null;
            inputSep.value = "";
            infoSep.classList.remove("visible");
            infoSep.classList.add("hidden");
        });

        stemBtns.forEach(btn => {
            btn.addEventListener("click", () => {
                stemBtns.forEach(b => {
                    b.className = "separator-stem-btn py-3 px-4 rounded-xl border border-white/10 bg-white/5 text-gray-300 font-semibold text-sm hover:border-white/20";
                });
                btn.className = "separator-stem-btn py-3 px-4 rounded-xl border border-rose-500 bg-rose-500/20 text-white font-bold text-sm";
                selectedStems = btn.dataset.stems;
            });
        });

        btnSepApply.addEventListener("click", async () => {
            if (!separatorFile) {
                showToast("error", i18n("select_audio_video_error"));
                return;
            }

            const taskId = generateTaskId();
            btnSepApply.disabled = true;
            btnSepApply.classList.add("hidden");
            startGlobalProgress(taskId);

            const fd = new FormData();
            fd.append("file", separatorFile);
            fd.append("stems", selectedStems);

            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/separate-audio`, {
                    method: "POST",
                    headers: { "X-Task-ID": taskId },
                    body: fd
                });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('stems_failed'));
                    throw new Error(errMsg);
                }
                const blob = await resp.blob();
                const outName = parseContentDispositionFilename(resp, `${separatorFile.name.replace(/\.[^.]+$/, "")}_stems.zip`);
                const saveState = await downloadBlob(blob, outName);
                stopGlobalProgress(true, i18n('stems_done'));
                if (saveState !== 'canceled') {
                    showToast("success", `🎵 ${i18n('stems_downloaded')} ${outName}`);
                }
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnSepApply.classList.remove("hidden");
                btnSepApply.disabled = false;
            }
        });
    }

    // ═════════════════════════════════════════════════════════════
    // 2. AI TRANSCRIBER (FASTER-WHISPER)
    // ═════════════════════════════════════════════════════════════
    let transcriberFile = null;
    const dropTrans = document.getElementById("drop-zone-transcriber");
    const inputTrans = document.getElementById("file-input-transcriber");
    const infoTrans = document.getElementById("info-transcriber");
    const nameTrans = document.getElementById("info-transcriber-name");
    const sizeTrans = document.getElementById("info-transcriber-size");
    const btnTransClear = document.getElementById("btn-transcriber-clear");
    const btnTransApply = document.getElementById("btn-transcriber-apply");
    const transFormat = document.getElementById("transcriber-format");
    const transLang = document.getElementById("transcriber-lang");
    const transResultBox = document.getElementById("transcription-result-box");
    const transPreview = document.getElementById("transcription-text-preview");
    const btnCopyTrans = document.getElementById("btn-copy-transcript");

    if (dropTrans && inputTrans) {
        const handleTransFile = (file) => {
            transcriberFile = file;
            nameTrans.textContent = transcriberFile.name;
            sizeTrans.textContent = formatBytes(transcriberFile.size);
            infoTrans.classList.remove("hidden");
            infoTrans.classList.add("visible");
        };

        setupDropZone(dropTrans, inputTrans, handleTransFile, (e) => {
            return e.target === btnTransClear || btnTransClear?.contains(e.target);
        });

        btnTransClear.addEventListener("click", (e) => {
            e.stopPropagation();
            transcriberFile = null;
            inputTrans.value = "";
            infoTrans.classList.remove("visible");
            infoTrans.classList.add("hidden");
            transResultBox.classList.add("hidden");
        });

        if (btnCopyTrans) {
            btnCopyTrans.addEventListener("click", () => {
                if (transPreview.value) {
                    copyToClipboard(transPreview.value).then(() => {
                        showToast("info", "📋 " + i18n("copied_to_clipboard"));
                    }).catch(() => {
                        showToast("error", "⚠️ " + i18n("copy_failed"));
                    });
                }
            });
        }

        btnTransApply.addEventListener("click", async () => {
            if (!transcriberFile) {
                showToast("error", i18n("select_audio_video_error"));
                return;
            }

            const taskId = generateTaskId();
            btnTransApply.disabled = true;
            btnTransApply.classList.add("hidden");
            startGlobalProgress(taskId);

            const fd = new FormData();
            fd.append("file", transcriberFile);
            fd.append("output_format", transFormat ? transFormat.value : "txt");
            fd.append("language", transLang ? transLang.value : "auto");
            fd.append("model_size", "base");

            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/transcribe-media`, {
                    method: "POST",
                    headers: { "X-Task-ID": taskId },
                    body: fd
                });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('transcribe_failed'));
                    throw new Error(errMsg);
                }

                const contentType = resp.headers.get("content-type") || "";
                let saveState = 'saved';
                if (contentType.includes("application/json")) {
                    const data = await resp.json();
                    transPreview.value = data.full_text || JSON.stringify(data, null, 2);
                    transResultBox.classList.remove("hidden");
                } else {
                    const blob = await resp.blob();
                    const text = await blob.text();
                    transPreview.value = text.substring(0, 1500) + (text.length > 1500 ? `\n${i18n('transcribe_more_downloaded')}` : "");
                    transResultBox.classList.remove("hidden");
                    const ext = ["srt", "vtt"].includes(transFormat.value) ? transFormat.value : "txt";
                    const outName = parseContentDispositionFilename(resp, `${transcriberFile.name.replace(/\.[^.]+$/, "")}_transcript.${ext}`);
                    saveState = await downloadBlob(blob, outName);
                }

                stopGlobalProgress(true, i18n('transcribe_done'));
                if (saveState !== 'canceled') {
                    showToast("success", `🎙️ ${i18n('transcribe_success')}`);
                }
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnTransApply.classList.remove("hidden");
                btnTransApply.disabled = false;
            }
        });
    }

    // ═════════════════════════════════════════════════════════════
    // 3. EXIF & PRIVACY METADATA CLEANER
    // ═════════════════════════════════════════════════════════════
    let metaFile = null;
    const dropMeta = document.getElementById("drop-zone-metadata");
    const inputMeta = document.getElementById("file-input-metadata");
    const infoMeta = document.getElementById("info-metadata");
    const nameMeta = document.getElementById("info-metadata-name");
    const sizeMeta = document.getElementById("info-metadata-size");
    const btnMetaClear = document.getElementById("btn-metadata-clear");
    const btnMetaInspect = document.getElementById("btn-metadata-inspect");
    const btnMetaStrip = document.getElementById("btn-metadata-strip");
    const metaReportBox = document.getElementById("metadata-report-box");
    const metaTagsList = document.getElementById("metadata-tags-list");

    if (dropMeta && inputMeta) {
        const handleMetaFile = (file) => {
            metaFile = file;
            nameMeta.textContent = metaFile.name;
            sizeMeta.textContent = formatBytes(metaFile.size);
            infoMeta.classList.remove("hidden");
            infoMeta.classList.add("visible");
        };

        setupDropZone(dropMeta, inputMeta, handleMetaFile, (e) => {
            return e.target === btnMetaClear || btnMetaClear?.contains(e.target);
        });

        btnMetaClear.addEventListener("click", (e) => {
            e.stopPropagation();
            metaFile = null;
            inputMeta.value = "";
            infoMeta.classList.remove("visible");
            infoMeta.classList.add("hidden");
            metaReportBox.classList.add("hidden");
        });

        btnMetaInspect.addEventListener("click", async () => {
            if (!metaFile) {
                showToast("error", i18n("select_inspect_img_error"));
                return;
            }
            btnMetaInspect.disabled = true;
            btnMetaInspect.classList.add("hidden");
            const fd = new FormData();
            fd.append("file", metaFile);
            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/view-metadata`, { method: "POST", body: fd });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('meta_read_failed'));
                    throw new Error(errMsg);
                }
                const data = await resp.json();

                metaTagsList.replaceChildren();
                const entries = Object.entries(data.tags || {});
                if (entries.length === 0) {
                    const cleanMsg = document.createElement("p");
                    cleanMsg.className = "text-green-400";
                    cleanMsg.textContent = `✅ ${i18n('no_exif_found')}`;
                    metaTagsList.appendChild(cleanMsg);
                } else {
                    entries.forEach(([k, v]) => {
                        const item = document.createElement("div");
                        item.className = "flex justify-between py-1 border-b border-white/5";
                        // EXIF values are attacker-controlled: render as text only.
                        const keyEl = document.createElement("span");
                        keyEl.className = "text-gray-400";
                        keyEl.textContent = `${k}:`;
                        const valEl = document.createElement("span");
                        valEl.className = "text-teal-300 font-semibold truncate max-w-[240px]";
                        valEl.textContent = String(v);
                        valEl.title = String(v);
                        item.append(keyEl, " ", valEl);
                        metaTagsList.appendChild(item);
                    });
                }
                metaReportBox.classList.remove("hidden");
                showToast("info", `🔍 ${data.tag_count} ${i18n('meta_scanned')}`);
            } catch (err) {
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnMetaInspect.classList.remove("hidden");
                btnMetaInspect.disabled = false;
            }
        });

        btnMetaStrip.addEventListener("click", async () => {
            if (!metaFile) {
                showToast("error", i18n("select_image_error"));
                return;
            }

            btnMetaStrip.disabled = true;
            btnMetaStrip.classList.add("hidden");

            try {
                // Client-side instant offline stripping in Local Mode
                if (currentMode === 'local') {
                    const fileToStrip = metaFile;
                    const objUrl = URL.createObjectURL(fileToStrip);
                    try {
                        const blob = await new Promise((resolve, reject) => {
                            const img = new Image();
                            img.onload = () => {
                                try {
                                    const canvas = document.createElement('canvas');
                                    canvas.width = img.naturalWidth;
                                    canvas.height = img.naturalHeight;
                                    const ctx = canvas.getContext('2d');
                                    ctx.drawImage(img, 0, 0);
                                    canvas.toBlob((outBlob) => {
                                        if (!outBlob) {
                                            reject(new Error(i18n('image_encode_failed')));
                                            return;
                                        }
                                        resolve(outBlob);
                                    }, fileToStrip.type || 'image/png');
                                } catch (err) {
                                    reject(err);
                                }
                            };
                            img.onerror = () => reject(new Error(i18n('image_load_failed')));
                            img.src = objUrl;
                        });
                        const outName = `clean_${fileToStrip.name}`;
                        const saveState = await downloadBlob(blob, outName);
                        if (saveState !== 'canceled') {
                            showToast("success", `🛡️ ${i18n('meta_stripped_local')} ${outName}`);
                        }
                    } finally {
                        URL.revokeObjectURL(objUrl);
                    }
                    return;
                }

                const fd = new FormData();
                fd.append("file", metaFile);
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/strip-metadata`, { method: "POST", body: fd });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('meta_strip_failed'));
                    throw new Error(errMsg);
                }
                const blob = await resp.blob();
                const outName = parseContentDispositionFilename(resp, `clean_${metaFile.name}`);
                const saveState = await downloadBlob(blob, outName);
                if (saveState !== 'canceled') {
                    showToast("success", `🛡️ ${i18n('meta_stripped')} ${outName}`);
                }
            } catch (err) {
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnMetaStrip.classList.remove("hidden");
                btnMetaStrip.disabled = false;
            }
        });
    }

    // ═════════════════════════════════════════════════════════════
    // 4. VIDEO TO GIF / WEBP ANIMATOR
    // ═════════════════════════════════════════════════════════════
    let animFile = null;
    let selectedAnimFormat = "gif";
    const dropAnim = document.getElementById("drop-zone-animator");
    const inputAnim = document.getElementById("file-input-animator");
    const infoAnim = document.getElementById("info-animator");
    const nameAnim = document.getElementById("info-animator-name");
    const sizeAnim = document.getElementById("info-animator-size");
    const btnAnimClear = document.getElementById("btn-animator-clear");
    const btnAnimApply = document.getElementById("btn-animator-apply");
    const animFormatBtns = document.querySelectorAll(".anim-format-btn");
    const animStart = document.getElementById("anim-start");
    const animDuration = document.getElementById("anim-duration");
    const animFps = document.getElementById("anim-fps");
    const animWidth = document.getElementById("anim-width");

    if (dropAnim && inputAnim) {
        const handleAnimFile = (file) => {
            animFile = file;
            nameAnim.textContent = animFile.name;
            sizeAnim.textContent = formatBytes(animFile.size);
            infoAnim.classList.remove("hidden");
            infoAnim.classList.add("visible");
        };

        setupDropZone(dropAnim, inputAnim, handleAnimFile, (e) => {
            return e.target === btnAnimClear || btnAnimClear?.contains(e.target);
        });

        btnAnimClear.addEventListener("click", (e) => {
            e.stopPropagation();
            animFile = null;
            inputAnim.value = "";
            infoAnim.classList.remove("visible");
            infoAnim.classList.add("hidden");
        });

        animFormatBtns.forEach(btn => {
            btn.addEventListener("click", () => {
                animFormatBtns.forEach(b => {
                    b.className = "anim-format-btn py-3 px-4 rounded-xl border border-white/10 bg-white/5 text-gray-300 font-semibold text-sm hover:border-white/20";
                });
                btn.className = "anim-format-btn py-3 px-4 rounded-xl border border-orange-500 bg-orange-500/20 text-white font-bold text-sm";
                selectedAnimFormat = btn.dataset.format;
            });
        });

        btnAnimApply.addEventListener("click", async () => {
            if (!animFile) {
                showToast("error", i18n("select_video_error"));
                return;
            }

            const taskId = generateTaskId();
            btnAnimApply.disabled = true;
            btnAnimApply.classList.add("hidden");
            startGlobalProgress(taskId);

            const fd = new FormData();
            fd.append("file", animFile);
            fd.append("start_time", animStart ? animStart.value : "00:00:00");
            fd.append("duration", animDuration ? animDuration.value : "5");
            fd.append("fps", animFps ? animFps.value : "15");
            fd.append("width", animWidth ? animWidth.value : "480");
            fd.append("anim_format", selectedAnimFormat);
            fd.append("quality", "80");

            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/video-to-anim`, {
                    method: "POST",
                    headers: { "X-Task-ID": taskId },
                    body: fd
                });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('anim_failed'));
                    throw new Error(errMsg);
                }
                const blob = await resp.blob();
                const outName = parseContentDispositionFilename(resp, `${animFile.name.replace(/\.[^.]+$/, "")}_anim.${selectedAnimFormat}`);
                const saveState = await downloadBlob(blob, outName);
                stopGlobalProgress(true, i18n('anim_done'));
                if (saveState !== 'canceled') {
                    showToast("success", `🎞️ ${i18n('anim_downloaded')} ${outName}`);
                }
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnAnimApply.classList.remove("hidden");
                btnAnimApply.disabled = false;
            }
        });
    }

    // ═════════════════════════════════════════════════════════════════
    // 11. SUBTITLE BURNER
    // ═════════════════════════════════════════════════════════════════
    let subVideoFile = null;
    let subSrtFile = null;

    const dropSubVideo = document.getElementById("drop-zone-subtitles-video");
    const inputSubVideo = document.getElementById("file-input-subtitles-video");
    const infoSubVideo = document.getElementById("info-subtitles-video");
    const nameSubVideo = document.getElementById("info-subtitles-video-name");
    const sizeSubVideo = document.getElementById("info-subtitles-video-size");
    const btnSubVideoClear = document.getElementById("btn-subtitles-video-clear");

    const dropSubSub = document.getElementById("drop-zone-subtitles-sub");
    const inputSubSub = document.getElementById("file-input-subtitles-sub");
    const infoSubSub = document.getElementById("info-subtitles-sub");
    const nameSubSub = document.getElementById("info-subtitles-sub-name");
    const sizeSubSub = document.getElementById("info-subtitles-sub-size");
    const btnSubSubClear = document.getElementById("btn-subtitles-sub-clear");

    const selectSubFontSize = document.getElementById("sub-fontsize");
    const selectSubFontColor = document.getElementById("sub-fontcolor");
    const btnSubApply = document.getElementById("btn-subtitles-apply");

    if (dropSubVideo && inputSubVideo) {
        const handleSubVideoFile = (file) => {
            subVideoFile = file;
            if (nameSubVideo) nameSubVideo.textContent = subVideoFile.name;
            if (sizeSubVideo) sizeSubVideo.textContent = formatBytes(subVideoFile.size);
            if (infoSubVideo) {
                infoSubVideo.classList.remove("hidden");
                infoSubVideo.classList.add("visible");
            }
        };
        dropSubVideo.addEventListener("click", (e) => {
            if (e.target !== btnSubVideoClear && !btnSubVideoClear?.contains(e.target)) {
                inputSubVideo.click();
            }
        });
        inputSubVideo.addEventListener("change", () => {
            if (inputSubVideo.files && inputSubVideo.files[0]) {
                handleSubVideoFile(inputSubVideo.files[0]);
            }
        });
        btnSubVideoClear?.addEventListener("click", (e) => {
            e.stopPropagation();
            subVideoFile = null;
            inputSubVideo.value = "";
            if (infoSubVideo) {
                infoSubVideo.classList.remove("visible");
                infoSubVideo.classList.add("hidden");
            }
        });
        ['dragenter', 'dragover'].forEach(eventName => {
            dropSubVideo.addEventListener(eventName, (e) => { e.preventDefault(); dropSubVideo.classList.add('border-indigo-500'); });
        });
        ['dragleave', 'drop'].forEach(eventName => {
            dropSubVideo.addEventListener(eventName, (e) => { e.preventDefault(); dropSubVideo.classList.remove('border-indigo-500'); });
        });
        dropSubVideo.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            if (dt && dt.files && dt.files[0]) {
                handleSubVideoFile(dt.files[0]);
            }
        });
    }

    if (dropSubSub && inputSubSub) {
        const handleSubSrtFile = (file) => {
            subSrtFile = file;
            if (nameSubSub) nameSubSub.textContent = subSrtFile.name;
            if (sizeSubSub) sizeSubSub.textContent = formatBytes(subSrtFile.size);
            if (infoSubSub) {
                infoSubSub.classList.remove("hidden");
                infoSubSub.classList.add("visible");
            }
        };
        dropSubSub.addEventListener("click", (e) => {
            if (e.target !== btnSubSubClear && !btnSubSubClear?.contains(e.target)) {
                inputSubSub.click();
            }
        });
        inputSubSub.addEventListener("change", () => {
            if (inputSubSub.files && inputSubSub.files[0]) {
                handleSubSrtFile(inputSubSub.files[0]);
            }
        });
        btnSubSubClear?.addEventListener("click", (e) => {
            e.stopPropagation();
            subSrtFile = null;
            inputSubSub.value = "";
            if (infoSubSub) {
                infoSubSub.classList.remove("visible");
                infoSubSub.classList.add("hidden");
            }
        });
        ['dragenter', 'dragover'].forEach(eventName => {
            dropSubSub.addEventListener(eventName, (e) => { e.preventDefault(); dropSubSub.classList.add('border-indigo-500'); });
        });
        ['dragleave', 'drop'].forEach(eventName => {
            dropSubSub.addEventListener(eventName, (e) => { e.preventDefault(); dropSubSub.classList.remove('border-indigo-500'); });
        });
        dropSubSub.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            if (dt && dt.files && dt.files[0]) {
                handleSubSrtFile(dt.files[0]);
            }
        });
    }

    if (btnSubApply) {
        btnSubApply.addEventListener("click", async () => {
            if (!subVideoFile) {
                showToast("error", i18n("select_video_error"));
                return;
            }
            if (!subSrtFile) {
                showToast("error", i18n("select_sub_error"));
                return;
            }

            const taskId = generateTaskId();
            btnSubApply.disabled = true;
            btnSubApply.classList.add("hidden");
            startGlobalProgress(taskId);

            const fd = new FormData();
            fd.append("video", subVideoFile);
            fd.append("subtitle", subSrtFile);
            fd.append("font_size", selectSubFontSize ? selectSubFontSize.value : "24");
            fd.append("font_color", selectSubFontColor ? selectSubFontColor.value : "white");

            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/burn-subtitles`, {
                    method: "POST",
                    headers: { "X-Task-ID": taskId },
                    body: fd
                });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('sub_failed'));
                    throw new Error(errMsg);
                }
                const blob = await resp.blob();
                const outName = parseContentDispositionFilename(resp, `${subVideoFile.name.replace(/\.[^.]+$/, "")}_subtitled.mp4`);
                const saveState = await downloadBlob(blob, outName);
                stopGlobalProgress(true, i18n('sub_done'));
                if (saveState !== 'canceled') {
                    showToast("success", `🎬 ${i18n('sub_downloaded')} ${outName}`);
                }
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnSubApply.classList.remove("hidden");
                btnSubApply.disabled = false;
            }
        });
    }

    // ═════════════════════════════════════════════════════════════════
    // 12. PDF TOOLKIT
    // ═════════════════════════════════════════════════════════════════
    let pdfMergeFiles = [];
    let pdfSplitFile = null;
    let pdfTextFile = null;

    const pdfTabs = document.querySelectorAll(".pdf-mode-tab");
    const pdfPanels = {
        merge: document.getElementById("panel-pdf-merge"),
        split: document.getElementById("panel-pdf-split"),
        text: document.getElementById("panel-pdf-text")
    };

    pdfTabs.forEach(tab => {
        tab.addEventListener("click", () => {
            const mode = tab.dataset.mode;
            pdfTabs.forEach(t => {
                t.className = "pdf-mode-tab flex-1 py-2.5 px-3 rounded-xl font-medium text-xs transition-all text-gray-400 hover:text-white flex items-center justify-center gap-1.5";
            });
            tab.className = "pdf-mode-tab flex-1 py-2.5 px-3 rounded-xl font-bold text-xs transition-all bg-red-600 text-white shadow-md flex items-center justify-center gap-1.5";
            Object.values(pdfPanels).forEach(p => p && p.classList.add("hidden"));
            if (pdfPanels[mode]) pdfPanels[mode].classList.remove("hidden");
        });
    });

    const dropPdfMerge = document.getElementById("drop-zone-pdf-merge");
    const inputPdfMerge = document.getElementById("file-input-pdf-merge");
    const listPdfMerge = document.getElementById("pdf-merge-list");
    const btnPdfMergeApply = document.getElementById("btn-pdf-merge-apply");

    function renderPdfMergeList() {
        if (!listPdfMerge) return;
        listPdfMerge.replaceChildren();
        if (pdfMergeFiles.length === 0) {
            listPdfMerge.classList.add("hidden");
            return;
        }
        listPdfMerge.classList.remove("hidden");
        pdfMergeFiles.forEach((f, idx) => {
            const row = document.createElement("div");
            row.className = "flex items-center justify-between bg-black/40 border border-white/10 px-3 py-2 rounded-xl text-xs text-white";
            const nameEl = document.createElement("span");
            nameEl.className = "truncate max-w-[280px]";
            nameEl.textContent = `📄 ${idx + 1}. ${f.name}`;
            const sizeEl = document.createElement("span");
            sizeEl.className = "text-gray-400 text-[11px]";
            sizeEl.textContent = formatBytes(f.size);
            row.append(nameEl, sizeEl);
            listPdfMerge.appendChild(row);
        });
    }

    if (dropPdfMerge && inputPdfMerge) {
        dropPdfMerge.addEventListener("click", () => inputPdfMerge.click());
        inputPdfMerge.addEventListener("change", () => {
            if (inputPdfMerge.files) {
                pdfMergeFiles = Array.from(inputPdfMerge.files);
                renderPdfMergeList();
            }
        });
        ['dragenter', 'dragover'].forEach(eventName => {
            dropPdfMerge.addEventListener(eventName, (e) => { e.preventDefault(); dropPdfMerge.classList.add('border-red-500'); });
        });
        ['dragleave', 'drop'].forEach(eventName => {
            dropPdfMerge.addEventListener(eventName, (e) => { e.preventDefault(); dropPdfMerge.classList.remove('border-red-500'); });
        });
        dropPdfMerge.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            if (dt && dt.files) {
                pdfMergeFiles = Array.from(dt.files).filter(f => f.name.toLowerCase().endsWith('.pdf'));
                renderPdfMergeList();
            }
        });
    }

    if (btnPdfMergeApply) {
        btnPdfMergeApply.addEventListener("click", async () => {
            if (pdfMergeFiles.length < 2) {
                showToast("error", i18n("select_two_pdf_error"));
                return;
            }
            const taskId = generateTaskId();
            btnPdfMergeApply.disabled = true;
            btnPdfMergeApply.classList.add("hidden");
            startGlobalProgress(taskId);

            const fd = new FormData();
            pdfMergeFiles.forEach(f => fd.append("files", f));

            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/pdf-merge`, {
                    method: "POST",
                    headers: { "X-Task-ID": taskId },
                    body: fd
                });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('pdf_merge_failed'));
                    throw new Error(errMsg);
                }
                const blob = await resp.blob();
                const outName = parseContentDispositionFilename(resp, "merged_document.pdf");
                const saveState = await downloadBlob(blob, outName);
                stopGlobalProgress(true, i18n('pdf_merge_done'));
                if (saveState !== 'canceled') {
                    showToast("success", `📄 ${i18n('pdf_merge_downloaded')}`);
                }
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnPdfMergeApply.classList.remove("hidden");
                btnPdfMergeApply.disabled = false;
            }
        });
    }

    const dropPdfSplit = document.getElementById("drop-zone-pdf-split");
    const inputPdfSplit = document.getElementById("file-input-pdf-split");
    const infoPdfSplit = document.getElementById("info-pdf-split");
    const namePdfSplit = document.getElementById("info-pdf-split-name");
    const sizePdfSplit = document.getElementById("info-pdf-split-size");
    const btnPdfSplitClear = document.getElementById("btn-pdf-split-clear");
    const inputPdfPages = document.getElementById("pdf-split-pages");
    const btnPdfSplitApply = document.getElementById("btn-pdf-split-apply");

    if (dropPdfSplit && inputPdfSplit) {
        const handlePdfSplitFile = (file) => {
            pdfSplitFile = file;
            if (namePdfSplit) namePdfSplit.textContent = pdfSplitFile.name;
            if (sizePdfSplit) sizePdfSplit.textContent = formatBytes(pdfSplitFile.size);
            if (infoPdfSplit) {
                infoPdfSplit.classList.remove("hidden");
                infoPdfSplit.classList.add("visible");
            }
        };
        dropPdfSplit.addEventListener("click", (e) => {
            if (e.target !== btnPdfSplitClear && !btnPdfSplitClear?.contains(e.target)) {
                inputPdfSplit.click();
            }
        });
        inputPdfSplit.addEventListener("change", () => {
            if (inputPdfSplit.files && inputPdfSplit.files[0]) {
                handlePdfSplitFile(inputPdfSplit.files[0]);
            }
        });
        btnPdfSplitClear?.addEventListener("click", (e) => {
            e.stopPropagation();
            pdfSplitFile = null;
            inputPdfSplit.value = "";
            if (infoPdfSplit) {
                infoPdfSplit.classList.remove("visible");
                infoPdfSplit.classList.add("hidden");
            }
        });
        ['dragenter', 'dragover'].forEach(eventName => {
            dropPdfSplit.addEventListener(eventName, (e) => { e.preventDefault(); dropPdfSplit.classList.add('border-red-500'); });
        });
        ['dragleave', 'drop'].forEach(eventName => {
            dropPdfSplit.addEventListener(eventName, (e) => { e.preventDefault(); dropPdfSplit.classList.remove('border-red-500'); });
        });
        dropPdfSplit.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            if (dt && dt.files && dt.files[0]) {
                handlePdfSplitFile(dt.files[0]);
            }
        });
    }

    if (btnPdfSplitApply) {
        btnPdfSplitApply.addEventListener("click", async () => {
            if (!pdfSplitFile) {
                showToast("error", i18n("select_split_pdf_error"));
                return;
            }
            const pages = inputPdfPages ? inputPdfPages.value.trim() : "";
            if (!pages) {
                showToast("error", i18n("select_split_pages_error"));
                return;
            }

            const taskId = generateTaskId();
            btnPdfSplitApply.disabled = true;
            btnPdfSplitApply.classList.add("hidden");
            startGlobalProgress(taskId);

            const fd = new FormData();
            fd.append("file", pdfSplitFile);
            fd.append("page_ranges", pages);

            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/pdf-split`, {
                    method: "POST",
                    headers: { "X-Task-ID": taskId },
                    body: fd
                });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('pdf_split_failed'));
                    throw new Error(errMsg);
                }
                const blob = await resp.blob();
                const outName = parseContentDispositionFilename(resp, `${pdfSplitFile.name.replace(/\.[^.]+$/, "")}_pages.pdf`);
                const saveState = await downloadBlob(blob, outName);
                stopGlobalProgress(true, i18n('pdf_split_done'));
                if (saveState !== 'canceled') {
                    showToast("success", `✂️ ${i18n('pdf_split_downloaded')} ${outName}`);
                }
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnPdfSplitApply.classList.remove("hidden");
                btnPdfSplitApply.disabled = false;
            }
        });
    }

    const dropPdfText = document.getElementById("drop-zone-pdf-text");
    const inputPdfText = document.getElementById("file-input-pdf-text");
    const infoPdfText = document.getElementById("info-pdf-text");
    const namePdfText = document.getElementById("info-pdf-text-name");
    const sizePdfText = document.getElementById("info-pdf-text-size");
    const btnPdfTextClear = document.getElementById("btn-pdf-text-clear");
    const btnPdfTextApply = document.getElementById("btn-pdf-text-apply");
    const boxPdfTextResult = document.getElementById("pdf-text-result-box");
    const contentPdfText = document.getElementById("pdf-text-content");
    const btnCopyPdfText = document.getElementById("btn-copy-pdf-text");
    const btnDownloadPdfText = document.getElementById("btn-download-pdf-text");

    if (dropPdfText && inputPdfText) {
        const handlePdfTextFile = (file) => {
            pdfTextFile = file;
            if (namePdfText) namePdfText.textContent = pdfTextFile.name;
            if (sizePdfText) sizePdfText.textContent = formatBytes(pdfTextFile.size);
            if (infoPdfText) {
                infoPdfText.classList.remove("hidden");
                infoPdfText.classList.add("visible");
            }
        };
        dropPdfText.addEventListener("click", (e) => {
            if (e.target !== btnPdfTextClear && !btnPdfTextClear?.contains(e.target)) {
                inputPdfText.click();
            }
        });
        inputPdfText.addEventListener("change", () => {
            if (inputPdfText.files && inputPdfText.files[0]) {
                handlePdfTextFile(inputPdfText.files[0]);
            }
        });
        btnPdfTextClear?.addEventListener("click", (e) => {
            e.stopPropagation();
            pdfTextFile = null;
            inputPdfText.value = "";
            if (infoPdfText) {
                infoPdfText.classList.remove("visible");
                infoPdfText.classList.add("hidden");
            }
            if (boxPdfTextResult) boxPdfTextResult.classList.add("hidden");
        });
        ['dragenter', 'dragover'].forEach(eventName => {
            dropPdfText.addEventListener(eventName, (e) => { e.preventDefault(); dropPdfText.classList.add('border-red-500'); });
        });
        ['dragleave', 'drop'].forEach(eventName => {
            dropPdfText.addEventListener(eventName, (e) => { e.preventDefault(); dropPdfText.classList.remove('border-red-500'); });
        });
        dropPdfText.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            if (dt && dt.files && dt.files[0]) {
                handlePdfTextFile(dt.files[0]);
            }
        });
    }

    if (btnPdfTextApply) {
        btnPdfTextApply.addEventListener("click", async () => {
            if (!pdfTextFile) {
                showToast("error", i18n("select_pdf_error"));
                return;
            }
            const taskId = generateTaskId();
            btnPdfTextApply.disabled = true;
            btnPdfTextApply.classList.add("hidden");
            startGlobalProgress(taskId);

            const fd = new FormData();
            fd.append("file", pdfTextFile);

            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/pdf-extract-text`, {
                    method: "POST",
                    headers: { "X-Task-ID": taskId },
                    body: fd
                });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('pdf_text_failed'));
                    throw new Error(errMsg);
                }
                const data = await resp.json();
                if (contentPdfText) contentPdfText.value = data.text || "";
                if (boxPdfTextResult) boxPdfTextResult.classList.remove("hidden");
                stopGlobalProgress(true, i18n('pdf_text_done'));
                showToast("success", `📄 ${data.pages || 0} ${i18n('pdf_text_pages')}`);
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnPdfTextApply.classList.remove("hidden");
                btnPdfTextApply.disabled = false;
            }
        });
    }

    if (btnCopyPdfText && contentPdfText) {
        btnCopyPdfText.addEventListener("click", () => {
            copyToClipboard(contentPdfText.value).then(() => {
                showToast("info", "📋 " + i18n("copied_to_clipboard"));
            }).catch(() => {
                showToast("error", "⚠️ " + i18n("copy_failed"));
            });
        });
    }

    if (btnDownloadPdfText && contentPdfText) {
        btnDownloadPdfText.addEventListener("click", async () => {
            const blob = new Blob([contentPdfText.value], { type: "text/plain;charset=utf-8" });
            const outName = `${pdfTextFile ? pdfTextFile.name.replace(/\.[^.]+$/, "") : "document"}_text.txt`;
            await downloadBlob(blob, outName);
        });
    }

    // ═════════════════════════════════════════════════════════════════
    // 13. AUDIO EFFECTS & SPEED
    // ═════════════════════════════════════════════════════════════════
    let audioFxFile = null;
    const dropAudioFx = document.getElementById("drop-zone-audiofx");
    const inputAudioFx = document.getElementById("file-input-audiofx");
    const infoAudioFx = document.getElementById("info-audiofx");
    const nameAudioFx = document.getElementById("info-audiofx-name");
    const sizeAudioFx = document.getElementById("info-audiofx-size");
    const btnAudioFxClear = document.getElementById("btn-audiofx-clear");

    const sliderFxTempo = document.getElementById("slider-fx-tempo");
    const labelFxTempo = document.getElementById("label-fx-tempo");
    const sliderFxPitch = document.getElementById("slider-fx-pitch");
    const labelFxPitch = document.getElementById("label-fx-pitch");
    const checkFxReverb = document.getElementById("check-fx-reverb");
    const btnAudioFxApply = document.getElementById("btn-audiofx-apply");

    const btnPresetSlowed = document.getElementById("btn-preset-slowed");
    const btnPresetNightcore = document.getElementById("btn-preset-nightcore");
    const btnPresetFast = document.getElementById("btn-preset-fast");
    const btnPresetReset = document.getElementById("btn-preset-reset");

    function updateFxLabels() {
        if (sliderFxTempo && labelFxTempo) labelFxTempo.textContent = `${parseFloat(sliderFxTempo.value).toFixed(2)}x`;
        if (sliderFxPitch && labelFxPitch) labelFxPitch.textContent = `${parseFloat(sliderFxPitch.value).toFixed(2)}x`;
    }

    sliderFxTempo?.addEventListener("input", updateFxLabels);
    sliderFxPitch?.addEventListener("input", updateFxLabels);

    btnPresetSlowed?.addEventListener("click", () => {
        if (sliderFxTempo) sliderFxTempo.value = "0.85";
        if (sliderFxPitch) sliderFxPitch.value = "0.85";
        if (checkFxReverb) checkFxReverb.checked = true;
        updateFxLabels();
        showToast("info", "🐌 " + i18n("preset_slowed_loaded"));
    });

    btnPresetNightcore?.addEventListener("click", () => {
        if (sliderFxTempo) sliderFxTempo.value = "1.25";
        if (sliderFxPitch) sliderFxPitch.value = "1.25";
        if (checkFxReverb) checkFxReverb.checked = false;
        updateFxLabels();
        showToast("info", "🐿️ " + i18n("preset_nightcore_loaded"));
    });

    btnPresetFast?.addEventListener("click", () => {
        if (sliderFxTempo) sliderFxTempo.value = "1.25";
        if (sliderFxPitch) sliderFxPitch.value = "1.00";
        if (checkFxReverb) checkFxReverb.checked = false;
        updateFxLabels();
        showToast("info", "⚡ " + i18n("preset_fast_loaded"));
    });

    btnPresetReset?.addEventListener("click", () => {
        if (sliderFxTempo) sliderFxTempo.value = "1.00";
        if (sliderFxPitch) sliderFxPitch.value = "1.00";
        if (checkFxReverb) checkFxReverb.checked = false;
        updateFxLabels();
        showToast("info", "🔄 " + i18n("preset_reset_loaded"));
    });

    if (dropAudioFx && inputAudioFx) {
        const handleAudioFxFile = (file) => {
            audioFxFile = file;
            if (nameAudioFx) nameAudioFx.textContent = audioFxFile.name;
            if (sizeAudioFx) sizeAudioFx.textContent = formatBytes(audioFxFile.size);
            if (infoAudioFx) {
                infoAudioFx.classList.remove("hidden");
                infoAudioFx.classList.add("visible");
            }
        };
        dropAudioFx.addEventListener("click", (e) => {
            if (e.target !== btnAudioFxClear && !btnAudioFxClear?.contains(e.target)) {
                inputAudioFx.click();
            }
        });
        inputAudioFx.addEventListener("change", () => {
            if (inputAudioFx.files && inputAudioFx.files[0]) {
                handleAudioFxFile(inputAudioFx.files[0]);
            }
        });
        btnAudioFxClear?.addEventListener("click", (e) => {
            e.stopPropagation();
            audioFxFile = null;
            inputAudioFx.value = "";
            if (infoAudioFx) {
                infoAudioFx.classList.remove("visible");
                infoAudioFx.classList.add("hidden");
            }
        });
        ['dragenter', 'dragover'].forEach(eventName => {
            dropAudioFx.addEventListener(eventName, (e) => { e.preventDefault(); dropAudioFx.classList.add('border-emerald-500'); });
        });
        ['dragleave', 'drop'].forEach(eventName => {
            dropAudioFx.addEventListener(eventName, (e) => { e.preventDefault(); dropAudioFx.classList.remove('border-emerald-500'); });
        });
        dropAudioFx.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            if (dt && dt.files && dt.files[0]) {
                handleAudioFxFile(dt.files[0]);
            }
        });
    }

    if (btnAudioFxApply) {
        btnAudioFxApply.addEventListener("click", async () => {
            if (!audioFxFile) {
                showToast("error", i18n("select_audio_video_error"));
                return;
            }
            const taskId = generateTaskId();
            btnAudioFxApply.disabled = true;
            btnAudioFxApply.classList.add("hidden");
            startGlobalProgress(taskId);

            const fd = new FormData();
            fd.append("file", audioFxFile);
            fd.append("tempo", sliderFxTempo ? sliderFxTempo.value : "1.0");
            fd.append("pitch", sliderFxPitch ? sliderFxPitch.value : "1.0");
            fd.append("reverb", checkFxReverb && checkFxReverb.checked ? "true" : "false");

            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/audio-effects`, {
                    method: "POST",
                    headers: { "X-Task-ID": taskId },
                    body: fd
                });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('fx_failed'));
                    throw new Error(errMsg);
                }
                const blob = await resp.blob();
                const outName = parseContentDispositionFilename(resp, `${audioFxFile.name.replace(/\.[^.]+$/, "")}_fx.mp3`);
                const saveState = await downloadBlob(blob, outName);
                stopGlobalProgress(true, i18n('fx_done'));
                if (saveState !== 'canceled') {
                    showToast("success", `🎵 ${i18n('fx_downloaded')} ${outName}`);
                }
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnAudioFxApply.classList.remove("hidden");
                btnAudioFxApply.disabled = false;
            }
        });
    }

    // ═════════════════════════════════════════════════════════════════
    // 14. NOISE CLEANER
    // ═════════════════════════════════════════════════════════════════
    const NOISE_VIDEO_EXTS = new Set(["mp4", "mkv", "mov", "webm", "avi", "flv", "wmv", "m4v"]);
    let noiseCleanerFile = null;
    const dropNoise = document.getElementById("drop-zone-noisecleaner");
    const inputNoise = document.getElementById("file-input-noisecleaner");
    const infoNoise = document.getElementById("info-noisecleaner");
    const nameNoise = document.getElementById("info-noisecleaner-name");
    const sizeNoise = document.getElementById("info-noisecleaner-size");
    const btnNoiseClear = document.getElementById("btn-noisecleaner-clear");

    const sliderNoiseNr = document.getElementById("slider-noise-nr");
    const labelNoiseStrength = document.getElementById("label-noise-strength");
    const checkNoiseVoiceFocus = document.getElementById("check-noise-voice-focus");
    const btnNoiseApply = document.getElementById("btn-noisecleaner-apply");

    function updateNoiseStrengthLabel() {
        if (!sliderNoiseNr || !labelNoiseStrength) return;
        const val = parseInt(sliderNoiseNr.value, 10);
        let desc = i18n('noise_balanced');
        if (val <= 8) desc = i18n('noise_light');
        else if (val === 12) desc = i18n('noise_recommended');
        else if (val >= 20) desc = i18n('noise_heavy');
        labelNoiseStrength.textContent = `${val} dB (${desc})`;
    }

    sliderNoiseNr?.addEventListener("input", updateNoiseStrengthLabel);
    updateNoiseStrengthLabel();

    if (dropNoise && inputNoise) {
        const handleNoiseFile = (file) => {
            noiseCleanerFile = file;
            if (nameNoise) nameNoise.textContent = noiseCleanerFile.name;
            if (sizeNoise) sizeNoise.textContent = formatBytes(noiseCleanerFile.size);
            if (infoNoise) {
                infoNoise.classList.remove("hidden");
                infoNoise.classList.add("visible");
            }
        };
        dropNoise.addEventListener("click", (e) => {
            if (e.target !== btnNoiseClear && !btnNoiseClear?.contains(e.target)) {
                inputNoise.click();
            }
        });
        inputNoise.addEventListener("change", () => {
            if (inputNoise.files && inputNoise.files[0]) {
                handleNoiseFile(inputNoise.files[0]);
            }
        });
        btnNoiseClear?.addEventListener("click", (e) => {
            e.stopPropagation();
            noiseCleanerFile = null;
            inputNoise.value = "";
            if (infoNoise) {
                infoNoise.classList.remove("visible");
                infoNoise.classList.add("hidden");
            }
        });
        ['dragenter', 'dragover'].forEach(eventName => {
            dropNoise.addEventListener(eventName, (e) => { e.preventDefault(); dropNoise.classList.add('border-sky-500'); });
        });
        ['dragleave', 'drop'].forEach(eventName => {
            dropNoise.addEventListener(eventName, (e) => { e.preventDefault(); dropNoise.classList.remove('border-sky-500'); });
        });
        dropNoise.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            if (dt && dt.files && dt.files[0]) {
                handleNoiseFile(dt.files[0]);
            }
        });
    }

    if (btnNoiseApply) {
        btnNoiseApply.addEventListener("click", async () => {
            if (!noiseCleanerFile) {
                showToast("error", i18n("select_audio_video_error"));
                return;
            }
            const taskId = generateTaskId();
            btnNoiseApply.disabled = true;
            btnNoiseApply.classList.add("hidden");
            startGlobalProgress(taskId);

            const fd = new FormData();
            fd.append("file", noiseCleanerFile);
            fd.append("noise_reduction_db", sliderNoiseNr ? sliderNoiseNr.value : "12");
            fd.append("voice_focus", checkNoiseVoiceFocus && checkNoiseVoiceFocus.checked ? "true" : "false");

            try {
                const apiBase = getApiBaseUrl();
                const resp = await fetch(`${apiBase}/clean-audio-noise`, {
                    method: "POST",
                    headers: { "X-Task-ID": taskId },
                    body: fd
                });
                if (!resp.ok) {
                    const errMsg = await extractErrorMessage(resp, i18n('noise_failed'));
                    throw new Error(errMsg);
                }
                const blob = await resp.blob();
                const stem = noiseCleanerFile.name.replace(/\.[^.]+$/, "");
                const origExt = (noiseCleanerFile.name.split('.').pop() || '').toLowerCase();
                const fallbackExt = NOISE_VIDEO_EXTS.has(origExt) ? origExt : 'mp3';
                const outName = parseContentDispositionFilename(resp, `${stem}_clean.${fallbackExt}`);
                const saveState = await downloadBlob(blob, outName);
                stopGlobalProgress(true, i18n('noise_done'));
                if (saveState !== 'canceled') {
                    showToast("success", `✨ ${i18n('noise_downloaded')} ${outName}`);
                }
            } catch (err) {
                stopGlobalProgress(false);
                showToast("error", `⚠️ ${err.message}`);
            } finally {
                btnNoiseApply.classList.remove("hidden");
                btnNoiseApply.disabled = false;
            }
        });
    }

    // Register dynamic label updater so language switches keep JS-driven labels in sync
    window.updateDynamicLabels = function () {
        updateNoiseStrengthLabel();
        updateVaultModeUI();
        const text = document.getElementById('mode-status-text');
        if (text) {
            text.textContent = currentMode === 'pc' ? i18n('mode_badge_pc') : i18n('mode_badge_local');
        }
    };
    window.updateDynamicLabels();

});

window.purgeVram = async function() {
    const btn = document.getElementById('btn-purge-vram');
    const btnHome = document.getElementById('btn-purge-vram-home');
    if (btn) btn.disabled = true;
    if (btnHome) btnHome.disabled = true;

    try {
        const apiBase = getApiBaseUrl();
        const resp = await fetch(`${apiBase}/api/purge-vram`, { method: "POST" });
        if (resp.ok) {
            const data = await resp.json();
            const used = data.status?.cpu_ram_used_mb;
            const suffix = (used !== undefined && used !== null) ? ` (${used} MB)` : '';
            if (typeof showToast === 'function') {
                showToast("success", `🧹 ${i18n('vram_purge_success')}${suffix}`);
            } else {
                alert(`${i18n('vram_purge_success')}${suffix}`);
            }
        } else {
            const errMsg = await extractErrorMessage(resp, i18n("vram_purge_failed"));
            throw new Error(errMsg);
        }
    } catch (e) {
        if (typeof showToast === 'function') {
            showToast("error", `⚠️ ${e.message || i18n("vram_purge_failed")}`);
        }
    } finally {
        if (btn) btn.disabled = false;
        if (btnHome) btnHome.disabled = false;
    }
};

window.openDeviceModeModal = function() {
    const modal = document.getElementById('device-mode-modal');
    if (!modal) return;
    modal.classList.remove('hidden');
    
    refreshLanInfo();

    window.selectOperatingMode(currentMode);
};

function refreshLanInfo() {
    const displayEl = document.getElementById('display-lan-url');
    const statusEl = document.getElementById('lan-access-status');
    const toggleBtn = document.getElementById('btn-toggle-lan');
    const rotateBtn = document.getElementById('btn-rotate-token');
    const inputEl = document.getElementById('input-server-url');
    if (inputEl && !inputEl.value) inputEl.value = window.location.origin;

    fetch('/api/network-info')
        .then(r => r.json())
        .then(data => {
            const enabled = !!data.lan_enabled;
            if (displayEl) {
                displayEl.textContent = data.pairing_url || data.mobile_url
                    || (enabled ? window.location.origin : i18n('lan_access_disabled_short'));
            }
            if (statusEl) {
                statusEl.textContent = !IS_HOST_PAGE
                    ? i18n('lan_status_paired')
                    : enabled
                        ? i18n('lan_status_enabled')
                        : i18n('lan_status_disabled');
            }
            if (toggleBtn && IS_HOST_PAGE) {
                toggleBtn.classList.remove('hidden');
                toggleBtn.dataset.enabled = enabled ? '1' : '0';
                toggleBtn.textContent = enabled ? i18n('btn_disable_lan') : i18n('btn_enable_lan');
            }
            if (rotateBtn) rotateBtn.classList.toggle('hidden', !(IS_HOST_PAGE && enabled));
            renderPairingQr(IS_HOST_PAGE && data.pairing_url ? data.pairing_url : '');
            const androidBtn = document.getElementById('btn-android-server');
            if (androidBtn && window.GToolboxAndroid) androidBtn.classList.remove('hidden');
        })
        .catch(() => {
            if (displayEl) displayEl.textContent = window.location.origin;
        });
}

// QR code of the pairing link, for the Android app or a phone camera.
function renderPairingQr(url) {
    const box = document.getElementById('lan-pairing-qr');
    if (!box) return;
    box.replaceChildren();
    if (!url || typeof qrcode !== 'function') {
        box.classList.add('hidden');
        return;
    }
    const qr = qrcode(0, 'M');
    qr.addData(url);
    qr.make();
    // createSvgTag only emits generated <svg>/<rect> markup, never the input text.
    box.innerHTML = qr.createSvgTag({ cellSize: 4, margin: 2 });
    box.classList.remove('hidden');
}

async function postLanAccess(body) {
    const resp = await fetch('/api/lan-access', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
    });
    if (!resp.ok) {
        const errMsg = await extractErrorMessage(resp, `HTTP ${resp.status}`);
        throw new Error(errMsg);
    }
    return resp.json();
}

window.toggleLanAccess = async function() {
    const btn = document.getElementById('btn-toggle-lan');
    const enable = !(btn && btn.dataset.enabled === '1');
    try {
        await postLanAccess({ enabled: enable });
        showToast('info', enable
            ? i18n('lan_enabled_restart')
            : i18n('lan_disabled_restart'));
        refreshLanInfo();
    } catch (e) {
        showToast('error', `${i18n('lan_save_failed')} ${e.message}`);
    }
};

window.rotateLanToken = async function() {
    try {
        await postLanAccess({ enabled: true, rotate_token: true });
        showToast('success', i18n('lan_token_rotated'));
        refreshLanInfo();
    } catch (e) {
        showToast('error', `${i18n('lan_token_rotate_failed')} ${e.message}`);
    }
};

window.closeDeviceModeModal = function() {
    const modal = document.getElementById('device-mode-modal');
    if (modal) modal.classList.add('hidden');
};

window.selectOperatingMode = function(mode) {
    currentMode = mode;
    const cardPc = document.getElementById('card-mode-pc');
    const cardLocal = document.getElementById('card-mode-local');
    const iconPc = document.getElementById('icon-check-pc');
    const iconLocal = document.getElementById('icon-check-local');
    const secPc = document.getElementById('section-pc-config');
    const secLocal = document.getElementById('section-local-config');

    if (mode === 'pc') {
        if (cardPc) {
            cardPc.className = "p-4 rounded-2xl border-2 border-purple-500 bg-purple-500/10 cursor-pointer transition-all flex flex-col justify-between";
        }
        if (cardLocal) {
            cardLocal.className = "p-4 rounded-2xl border border-white/10 bg-white/5 cursor-pointer transition-all flex flex-col justify-between hover:border-white/20";
        }
        if (iconPc) iconPc.className = "fa-solid fa-circle-check text-purple-400";
        if (iconLocal) iconLocal.className = "fa-regular fa-circle text-gray-500";
        if (secPc) secPc.classList.remove('hidden');
        if (secLocal) secLocal.classList.add('hidden');
    } else {
        if (cardPc) {
            cardPc.className = "p-4 rounded-2xl border border-white/10 bg-white/5 cursor-pointer transition-all flex flex-col justify-between hover:border-white/20";
        }
        if (cardLocal) {
            cardLocal.className = "p-4 rounded-2xl border-2 border-pink-500 bg-pink-500/10 cursor-pointer transition-all flex flex-col justify-between";
        }
        if (iconPc) iconPc.className = "fa-regular fa-circle text-gray-500";
        if (iconLocal) iconLocal.className = "fa-solid fa-circle-check text-pink-400";
        if (secPc) secPc.classList.add('hidden');
        if (secLocal) secLocal.classList.remove('hidden');
    }
};

window.testServerConnection = async function() {
    const inputEl = document.getElementById('input-server-url');
    const msgEl = document.getElementById('connection-status-msg');
    if (!inputEl || !msgEl) return;
    
    const parsed = parseServerUrl(inputEl.value) || new URL(window.location.origin);
    const target = parsed.origin;
    if (parsed.origin !== window.location.origin) {
        msgEl.innerHTML = `<span class="w-2 h-2 rounded-full bg-yellow-400"></span> ${escapeHtml(i18n('conn_redirect_save')).replace('{url}', escapeHtml(target))}`;
        return;
    }

    msgEl.innerHTML = `<span class="w-2 h-2 rounded-full bg-yellow-400 animate-ping"></span> ${escapeHtml(i18n('conn_connecting_to')).replace('{url}', escapeHtml(target))}`;

    try {
        const resp = await fetch(`/api/network-info`, { method: 'GET' });
        if (resp.ok) {
            msgEl.innerHTML = `<span class="w-2 h-2 rounded-full bg-green-400"></span> <span class="text-green-400 font-bold">${escapeHtml(i18n('conn_success_label'))}</span> ${escapeHtml(i18n('conn_server_active'))}`;
        } else {
            msgEl.innerHTML = `<span class="w-2 h-2 rounded-full bg-red-400"></span> <span class="text-red-400 font-bold">${escapeHtml(i18n('conn_error_label'))}</span> HTTP ${resp.status}`;
        }
    } catch (e) {
        msgEl.innerHTML = `<span class="w-2 h-2 rounded-full bg-red-400"></span> <span class="text-red-400 font-bold">${escapeHtml(i18n('conn_failed_label'))}</span> ${escapeHtml(i18n('conn_unreachable'))}`;
    }
};

window.copyLanUrl = function() {
    const displayEl = document.getElementById('display-lan-url');
    if (!displayEl) return;
    copyToClipboard(displayEl.textContent.trim()).then(() => {
        if (typeof showToast === 'function') {
            showToast("info", "📋 " + i18n("copied_to_clipboard"));
        } else {
            alert(i18n("copied_to_clipboard"));
        }
    }).catch(() => {
        if (typeof showToast === 'function') {
            showToast("error", "⚠️ " + i18n("copy_failed"));
        } else {
            alert(i18n("copy_failed"));
        }
    });
};

window.saveOperatingModeSettings = function() {
    localStorage.setItem('gtoolbox_mode', currentMode);
    const inputEl = document.getElementById('input-server-url');
    if (currentMode === 'pc' && inputEl && navigateToServer(inputEl.value)) {
        return;
    }

    // Update status badge in header
    const dot = document.getElementById('mode-status-dot');
    const text = document.getElementById('mode-status-text');
    if (dot && text) {
        if (currentMode === 'pc') {
            dot.className = "w-2 h-2 rounded-full bg-green-400";
            text.textContent = i18n('mode_badge_pc');
        } else {
            dot.className = "w-2 h-2 rounded-full bg-pink-400";
            text.textContent = i18n('mode_badge_local');
        }
    }

    window.closeDeviceModeModal();
    if (typeof showToast === 'function') {
        showToast("success", `✅ ${currentMode === 'pc' ? i18n('mode_updated_pc') : i18n('mode_updated_local')}`);
    }
};

// Initial badge render & onboarding/integrity checks on load
document.addEventListener('DOMContentLoaded', () => {
    // Version comes from the server (single source: gtoolbox/__init__.py)
    fetch('/check-update').then(r => r.json()).then(d => {
        const label = document.getElementById('app-version-label');
        if (label && d.current) label.textContent = `G-Toolbox v${d.current}`;
    }).catch(() => {});

    const dot = document.getElementById('mode-status-dot');
    const text = document.getElementById('mode-status-text');
    if (dot && text) {
        if (currentMode === 'pc') {
            dot.className = "w-2 h-2 rounded-full bg-green-400";
            text.textContent = i18n('mode_badge_pc');
        } else {
            dot.className = "w-2 h-2 rounded-full bg-pink-400";
            text.textContent = i18n('mode_badge_local');
        }
    }

    // Startup check: Mobile Onboarding Wizard for APK / Mobile users
    setTimeout(() => {
        if (typeof window.checkMobileOnboarding === 'function') {
            window.checkMobileOnboarding();
        }
        // Startup check: AI Models integrity check on host computer only
        if (IS_HOST_PAGE && typeof window.checkAiIntegrity === 'function') {
            window.checkAiIntegrity();
        }
    }, 600);
});

// ═════════════════════════════════════════════════════════════════
// AI SETUP & INTEGRITY CHECK (Windows & Web)
// ═════════════════════════════════════════════════════════════════
let aiInstallTimer = null;
let aiInstallPolling = false;

function stopAiInstallPolling() {
    aiInstallPolling = false;
    if (aiInstallTimer) {
        clearTimeout(aiInstallTimer);
        aiInstallTimer = null;
    }
}

window.openAiSetupModal = function() {
    if (!IS_HOST_PAGE) return;
    const modal = document.getElementById('ai-setup-modal');
    if (modal) modal.classList.remove('hidden');
    window.checkAiIntegrity(true);
};

window.checkAiIntegrity = async function(isManual = false) {
    if (currentMode !== 'pc') return;

    try {
        const resp = await fetch(`${getApiBaseUrl()}/api/ai-status`);
        if (!resp.ok) return;
        const data = await resp.json();

        const badgeGen = document.getElementById('badge-ai-realesrgan');
        const badgeAnime = document.getElementById('badge-ai-realesrgan-anime');
        const badgeLama = document.getElementById('badge-ai-lama');
        const badgeU2 = document.getElementById('badge-ai-u2net');

        const renderModelBadge = (el, modelInfo, sizeLabel) => {
            if (!el || !modelInfo) return;
            const span = document.createElement('span');
            if (modelInfo.installed) {
                span.className = 'text-green-400 font-bold';
                span.textContent = `✅ ${i18n('models_installed_ok')}`;
            } else {
                span.className = 'text-amber-400 font-bold';
                span.textContent = `⚠️ ${i18n('models_missing')} (${sizeLabel})`;
            }
            el.replaceChildren(span);
        };

        renderModelBadge(badgeGen, data.models?.realesrgan_general, '67MB');
        renderModelBadge(badgeAnime, data.models?.realesrgan_anime, '~18MB');
        renderModelBadge(badgeLama, data.models?.lama, '200MB');
        renderModelBadge(badgeU2, data.models?.u2net, '176MB');

        // Toggle Delete Button visibility if any model is installed on disk (host-only)
        const btnDelete = document.getElementById('btn-delete-ai-models');
        const btnInstall = document.getElementById('btn-start-ai-install');
        const anyInstalled = data.models && Object.values(data.models).some(m => m.installed);

        if (btnDelete) {
            if (IS_HOST_PAGE && anyInstalled) {
                btnDelete.classList.remove('hidden');
            } else {
                btnDelete.classList.add('hidden');
            }
        }

        if (btnInstall && IS_HOST_PAGE) {
            if (data.all_installed) {
                btnInstall.innerHTML = `<i class="fa-solid fa-check text-green-400"></i> <span>${escapeHtml(i18n('ai_models_installed_all'))}</span>`;
                btnInstall.disabled = true;
                btnInstall.className = "px-5 py-2.5 rounded-xl bg-green-500/20 text-green-300 border border-green-500/30 text-xs font-bold flex items-center gap-2 cursor-default";
            } else {
                btnInstall.innerHTML = `<i class="fa-solid fa-download"></i> <span data-i18n="btn_install_ai_models">${escapeHtml(i18n('btn_install_ai_models'))}</span>`;
                btnInstall.disabled = false;
                btnInstall.className = "px-5 py-2.5 rounded-xl bg-gradient-to-r from-purple-600 to-amber-500 text-white text-xs font-extrabold shadow-[0_0_20px_rgba(168,85,247,0.4)] hover:opacity-90 transition-all flex items-center gap-2";
            }
        }

        const dismissed = localStorage.getItem('gtoolbox_ai_setup_dismissed');
        if (IS_HOST_PAGE && ((!data.essential_installed && !dismissed) || isManual)) {
            const modal = document.getElementById('ai-setup-modal');
            if (modal) modal.classList.remove('hidden');
        }
    } catch (e) {
        console.warn("AI integrity check skipped:", e);
    }
};

window.closeAiSetupModal = function(rememberDismiss = false) {
    stopAiInstallPolling();
    const modal = document.getElementById('ai-setup-modal');
    if (modal) modal.classList.add('hidden');
    if (rememberDismiss) {
        localStorage.setItem('gtoolbox_ai_setup_dismissed', 'true');
    }
};

window.deleteInstalledAiModels = async function() {
    const confirmMsg = i18n('confirm_delete_ai');
    if (!confirm(confirmMsg)) return;

    const btn = document.getElementById('btn-delete-ai-models');
    if (btn) {
        btn.disabled = true;
        btn.classList.add('hidden');
    }

    let deletedOk = false;
    try {
        const res = await fetch(`${getApiBaseUrl()}/api/delete-ai-models`, { method: 'POST' });
        if (!res.ok) {
            const errMsg = await extractErrorMessage(res, i18n('ai_delete_failed'));
            throw new Error(errMsg);
        }
        const data = await res.json();
        if (data.success) {
            deletedOk = true;
            showToast("success", `🗑️ ${i18n('ai_deleted_msg')} (${data.freed_mb} MB)`);
            localStorage.removeItem('gtoolbox_ai_setup_dismissed');
            await window.checkAiIntegrity(true);
        } else {
            showToast("error", `⚠️ ${data.message || data.detail || i18n('ai_delete_failed')}`);
        }
    } catch (e) {
        showToast("error", `⚠️ ${e.message || i18n('ai_delete_failed')}`);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = `<i class="fa-solid fa-trash-can text-red-400"></i> <span>${escapeHtml(i18n('btn_delete_ai_models'))}</span>`;
            if (!deletedOk) {
                btn.classList.remove('hidden');
            }
        }
    }
};

window.restartAsAdmin = async function() {
    if (!confirm(i18n('confirm_restart_admin'))) return;
    try {
        showToast("info", i18n('requesting_admin'));
        const res = await fetch(`${getApiBaseUrl()}/api/restart-as-admin`, { method: 'POST' });
        if (!res.ok) {
            const errMsg = await extractErrorMessage(res, i18n('action_failed'));
            showToast("error", `⚠️ ${errMsg}`);
        }
    } catch (e) {
        console.warn("Restart triggered", e);
    }
};

window.openSecuritySettings = async function() {
    try {
        const res = await fetch(`${getApiBaseUrl()}/api/open-security-settings`, { method: 'POST' });
        if (!res.ok) {
            const errMsg = await extractErrorMessage(res, i18n('action_failed'));
            showToast("error", `⚠️ ${errMsg}`);
        }
    } catch (e) {
        console.warn("Open security settings failed", e);
    }
};

window.startAiInstallation = async function() {
    const btn = document.getElementById('btn-start-ai-install');
    const progressBox = document.getElementById('ai-install-progress-box');
    const statusText = document.getElementById('ai-install-status-text');
    const percentText = document.getElementById('ai-install-percent');
    const bar = document.getElementById('ai-install-progress-bar');
    const errBox = document.getElementById('ai-install-error-box');
    const errDesc = document.getElementById('ai-install-error-desc');

    stopAiInstallPolling();

    if (btn) {
        btn.disabled = true;
        btn.classList.add('hidden');
    }
    if (progressBox) progressBox.classList.remove('hidden');
    if (errBox) errBox.classList.add('hidden');

    try {
        const startRes = await fetch(`${getApiBaseUrl()}/api/install-ai-models`, { method: 'POST' });
        if (!startRes.ok) {
            const errMsg = await extractErrorMessage(startRes, i18n('ai_download_failed'));
            throw new Error(errMsg);
        }

        aiInstallPolling = true;
        let consecutiveErrors = 0;
        const maxPollErrors = 5;

        const pollOnce = async () => {
            if (!aiInstallPolling) return;
            const modal = document.getElementById('ai-setup-modal');
            if (modal && modal.classList.contains('hidden')) {
                stopAiInstallPolling();
                return;
            }

            try {
                const res = await fetch(`${getApiBaseUrl()}/api/ai-status`);
                if (!res.ok) {
                    throw new Error(await extractErrorMessage(res, `HTTP ${res.status}`));
                }
                const data = await res.json();
                consecutiveErrors = 0;
                const prog = data.install_progress;

                if (prog) {
                    if (statusText) statusText.textContent = prog.current_model || i18n('models_downloading');
                    if (percentText) percentText.textContent = `${prog.progress}%`;
                    if (bar) bar.style.width = `${prog.progress}%`;

                    if (prog.status === 'done' || prog.progress >= 100) {
                        stopAiInstallPolling();
                        if (statusText) statusText.textContent = `🎉 ${i18n('models_ready')}`;
                        if (errBox) errBox.classList.add('hidden');
                        showToast("success", `🎉 ${i18n('models_ready')}`);
                        setTimeout(() => {
                            window.closeAiSetupModal(true);
                            window.checkAiIntegrity();
                            if (btn) {
                                btn.classList.remove('hidden');
                                btn.disabled = false;
                            }
                        }, 1200);
                        return;
                    } else if (prog.status === 'error') {
                        stopAiInstallPolling();
                        if (statusText) statusText.textContent = `⚠️ ${prog.error}`;
                        if (btn) {
                            btn.classList.remove('hidden');
                            btn.disabled = false;
                        }
                        if (errBox) {
                            errBox.classList.remove('hidden');
                            if (errDesc) errDesc.textContent = prog.error;
                        }
                        showToast("error", `⚠️ ${prog.error}`);
                        return;
                    } else if (prog.status === 'idle') {
                        stopAiInstallPolling();
                        if (btn) {
                            btn.classList.remove('hidden');
                            btn.disabled = false;
                        }
                        return;
                    }
                }
            } catch (e) {
                consecutiveErrors += 1;
                console.warn("Poll failed", e);
                if (consecutiveErrors >= maxPollErrors) {
                    stopAiInstallPolling();
                    showToast("error", `⚠️ ${e.message || i18n('server_error')}`);
                    if (btn) {
                        btn.classList.remove('hidden');
                        btn.disabled = false;
                    }
                    return;
                }
            }

            if (aiInstallPolling) {
                aiInstallTimer = setTimeout(pollOnce, 1000);
            }
        };

        aiInstallTimer = setTimeout(pollOnce, 1000);
    } catch (e) {
        stopAiInstallPolling();
        if (progressBox) progressBox.classList.add('hidden');
        showToast("error", `⚠️ ${e.message || i18n('ai_download_failed')}`);
        if (btn) {
            btn.classList.remove('hidden');
            btn.disabled = false;
        }
    }
};

// ═════════════════════════════════════════════════════════════════
// MOBILE ONBOARDING (APK / Mobile First Launch)
// ═════════════════════════════════════════════════════════════════
let selectedMobileOnboardMode = 'pc';

window.checkMobileOnboarding = function() {
    const isMobileDevice = /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent)
        || window.location.pathname.includes('/mobile')
        || !!window.Capacitor
        || !!window.cordova;

    const onboarded = localStorage.getItem('gtoolbox_mobile_onboarded');

    if (isMobileDevice && !onboarded) {
        const modal = document.getElementById('mobile-onboarding-modal');
        if (modal) modal.classList.remove('hidden');
    }
};

window.selectMobileOnboardingOption = function(mode) {
    selectedMobileOnboardMode = mode;
    const optLocal = document.getElementById('opt-onboard-local');
    const optPc = document.getElementById('opt-onboard-pc');
    const inputSec = document.getElementById('onboard-pc-input-section');

    if (mode === 'local') {
        if (optLocal) optLocal.className = "cursor-pointer p-4 rounded-2xl bg-pink-500/10 border-2 border-pink-500 transition-all";
        if (optPc) optPc.className = "cursor-pointer p-4 rounded-2xl bg-white/5 border border-white/10 hover:border-purple-500/40 transition-all";
        if (inputSec) inputSec.classList.add('hidden');
    } else {
        if (optLocal) optLocal.className = "cursor-pointer p-4 rounded-2xl bg-white/5 border border-white/10 hover:border-pink-500/40 transition-all";
        if (optPc) optPc.className = "cursor-pointer p-4 rounded-2xl bg-purple-500/10 border-2 border-purple-500 transition-all";
        if (inputSec) inputSec.classList.remove('hidden');
    }
};

window.closeMobileOnboardingModal = function() {
    const modal = document.getElementById('mobile-onboarding-modal');
    if (modal) modal.classList.add('hidden');
};

window.testOnboardServerConnection = async function() {
    const input = document.getElementById('input-onboard-server-url');
    const msg = document.getElementById('onboard-connection-msg');
    if (!input || !msg) return;

    const parsed = parseServerUrl(input.value);
    if (!parsed) {
        msg.innerHTML = `<span class="text-amber-400 font-bold">${escapeHtml(i18n('onboard_enter_url'))}</span>`;
        return;
    }
    const target = parsed.origin;
    if (parsed.origin !== window.location.origin) {
        msg.innerHTML = `<span class="text-yellow-400">${escapeHtml(i18n('onboard_redirect_continue')).replace('{url}', escapeHtml(target))}</span>`;
        return;
    }

    msg.innerHTML = `<span class="text-yellow-400">${escapeHtml(i18n('conn_connecting_to')).replace('{url}', escapeHtml(target))}</span>`;
    try {
        const r = await fetch(`/api/network-info`);
        if (r.ok) {
            msg.innerHTML = `<span class="text-green-400 font-bold">✅ ${escapeHtml(i18n('onboard_server_found'))}</span>`;
        } else {
            msg.innerHTML = `<span class="text-red-400 font-bold">⚠️ ${escapeHtml(i18n('conn_error_label'))} HTTP ${r.status}</span>`;
        }
    } catch (e) {
        msg.innerHTML = `<span class="text-red-400 font-bold">❌ ${escapeHtml(i18n('onboard_conn_failed'))}</span>`;
    }
};

window.applyMobileOnboarding = function() {
    localStorage.setItem('gtoolbox_mobile_onboarded', 'true');
    if (selectedMobileOnboardMode === 'local') {
        currentMode = 'local';
        localStorage.setItem('gtoolbox_mode', 'local');
        showToast("info", `📱 ${i18n('onboard_local_selected')}`);
    } else {
        currentMode = 'pc';
        localStorage.setItem('gtoolbox_mode', 'pc');
        const input = document.getElementById('input-onboard-server-url');
        if (input && navigateToServer(input.value)) {
            return;
        }
        showToast("success", `💻 ${i18n('onboard_pc_connected')}`);
    }

    window.closeMobileOnboardingModal();
};

// ═══ FULLSCREEN CONTROLLER ═══
window.toggleFullscreen = function() {
    try {
        if (!document.fullscreenElement && !document.webkitFullscreenElement) {
            if (document.documentElement.requestFullscreen) {
                document.documentElement.requestFullscreen().catch(() => {});
            } else if (document.documentElement.webkitRequestFullscreen) {
                document.documentElement.webkitRequestFullscreen();
            }
        } else {
            if (document.exitFullscreen) {
                document.exitFullscreen().catch(() => {});
            } else if (document.webkitExitFullscreen) {
                document.webkitExitFullscreen();
            }
        }
    } catch (e) {
        console.warn("Fullscreen toggle error:", e);
    }
};

// Support F11 keyboard shortcut for seamless fullscreen toggle across platforms
document.addEventListener("keydown", (e) => {
    if (e.key === "F11") {
        e.preventDefault();
        window.toggleFullscreen();
    }
});

