package com.gtoolbox.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.util.Base64;
import android.util.Base64InputStream;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewParent;
import android.view.inputmethod.EditorInfo;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import com.google.mlkit.vision.barcode.common.Barcode;
import com.google.mlkit.vision.codescanner.GmsBarcodeScanner;
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions;
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * G-Toolbox Android client: a WebView onto the G-Toolbox server running on the
 * user's computer. There is no hard-coded address: on first start (or when the
 * server cannot be reached) a setup screen asks for the pairing link shown on
 * the computer (scan its QR code or paste it).
 */
public class MainActivity extends AppCompatActivity {

    private static final int FILE_CHOOSER_REQUEST = 1001;
    private static final int SAVE_FILE_REQUEST = 1002;
    private static final int STORAGE_PERMISSION_REQUEST = 1003;
    private static final int MAX_BRIDGE_BASE64_CHARS = 32 * 1024 * 1024; // ~24 MB decoded cap
    private static final String PREFS_NAME = "GToolboxPrefs";
    private static final String KEY_SERVER_URL = "server_url";

    private WebView webView;
    private View setupView;
    private EditText setupInput;
    private TextView setupStatus;
    private ValueCallback<Uri[]> uploadCallback;
    private File pendingSaveFile;
    private PendingDownload pendingDownload;
    private String serverOrigin;
    private boolean setupOpenedDueToError;
    private ExecutorService ioExecutor;

    private static final class PendingDownload {
        final String url;
        final String userAgent;
        final String contentDisposition;
        final String mimeType;

        PendingDownload(String url, String userAgent, String contentDisposition, String mimeType) {
            this.url = url;
            this.userAgent = userAgent;
            this.contentDisposition = contentDisposition;
            this.mimeType = mimeType;
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        ioExecutor = Executors.newSingleThreadExecutor();
        webView = createWebView();
        setupView = createSetupView();

        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (webView != null && webView.getParent() != null && webView.canGoBack()) {
                    webView.goBack();
                } else if (setupView.getParent() != null && serverOrigin != null && !setupOpenedDueToError) {
                    showWebView(serverOrigin);
                } else {
                    finish();
                }
            }
        });

        String saved = prefs().getString(KEY_SERVER_URL, null);
        if (saved != null && originOf(saved) != null) {
            showWebView(saved);
        } else {
            showSetup(null);
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (webView != null) {
            webView.onPause();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) {
            webView.onResume();
        }
    }

    @Override
    protected void onDestroy() {
        if (uploadCallback != null) {
            uploadCallback.onReceiveValue(null);
            uploadCallback = null;
        }
        deleteQuietly(pendingSaveFile);
        pendingSaveFile = null;
        pendingDownload = null;

        if (ioExecutor != null) {
            ioExecutor.shutdownNow();
            ioExecutor = null;
        }

        if (webView != null) {
            ViewParent parent = webView.getParent();
            if (parent instanceof ViewGroup) {
                ((ViewGroup) parent).removeView(webView);
            }
            webView.stopLoading();
            webView.setWebChromeClient(null);
            webView.setWebViewClient(new WebViewClient());
            webView.setDownloadListener(null);
            webView.removeJavascriptInterface("GToolboxAndroid");
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    // ── Server address handling ─────────────────────────────────────────

    private SharedPreferences prefs() {
        return getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
    }

    @Nullable
    private static String normalizeUrlInput(@Nullable String raw) {
        if (raw == null) return null;
        String value = raw.trim();
        if (value.isEmpty() || value.indexOf('\\') >= 0) return null;
        if (value.regionMatches(true, 0, "http://", 0, 7)) {
            return "http://" + value.substring(7);
        }
        if (value.regionMatches(true, 0, "https://", 0, 8)) {
            return "https://" + value.substring(8);
        }
        if (value.contains("://")) {
            // Non-http(s) scheme
            return null;
        }
        return "http://" + value;
    }

    /** "http(s)://host[:port]" for a valid http(s) URL without userInfo or backslashes, else null. */
    @Nullable
    private static String originOf(@Nullable String raw) {
        String value = normalizeUrlInput(raw);
        if (value == null) return null;
        Uri uri = Uri.parse(value);
        String scheme = uri.getScheme();
        String host = uri.getHost();
        String authority = uri.getEncodedAuthority();
        if (scheme == null || host == null || host.isEmpty()) return null;
        if (uri.getUserInfo() != null || (authority != null && authority.indexOf('@') >= 0)) return null;
        if (host.indexOf('@') >= 0 || host.indexOf('\\') >= 0) return null;

        String lowerScheme = scheme.toLowerCase(Locale.ROOT);
        if (!"http".equals(lowerScheme) && !"https".equals(lowerScheme)) return null;

        int port = uri.getPort();
        if (port < -1 || port == 0 || port > 65535) return null;

        String lowerHost = host.toLowerCase(Locale.ROOT);
        return lowerScheme + "://" + lowerHost + (port > 0 ? ":" + port : "");
    }

    /** Accepts a pairing link (with ?token=) or a bare address; loads it and remembers the origin. */
    private void connectTo(String raw) {
        String normalized = normalizeUrlInput(raw);
        String origin = originOf(normalized);
        if (normalized == null || origin == null) {
            setupStatus.setText("Geçersiz adres. Örnek: http://192.168.1.20:8000/?token=…");
            return;
        }
        prefs().edit().putString(KEY_SERVER_URL, origin).apply();
        // Strip ?token= from the visible input field once pairing starts.
        setupInput.setText(origin);
        showWebView(normalized);
    }

    // ── Views ───────────────────────────────────────────────────────────

    private void showWebView(String url) {
        if (webView == null) return;
        serverOrigin = originOf(url);
        setupOpenedDueToError = false;
        if (setupView.getParent() != null) ((ViewGroup) setupView.getParent()).removeView(setupView);
        if (webView.getParent() == null) setContentView(webView);
        webView.loadUrl(url);
    }

    private void showSetup(@Nullable String error) {
        setupOpenedDueToError = (error != null && !error.isEmpty());
        if (webView != null && webView.getParent() != null) {
            ((ViewGroup) webView.getParent()).removeView(webView);
        }
        if (setupView.getParent() == null) setContentView(setupView);
        String saved = prefs().getString(KEY_SERVER_URL, "");
        if (setupInput.getText().length() == 0 && saved != null) setupInput.setText(saved);
        setupStatus.setText(error == null ? "" : error);
    }

    private View createSetupView() {
        int pad = dp(24);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(pad, dp(48), pad, pad);
        box.setBackgroundColor(Color.parseColor("#050507"));

        TextView title = text("G-Toolbox", 26, Color.WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        box.addView(title);

        box.addView(text(
                "Bilgisayarınızda G-Toolbox'u açın → Cihaz Modu → \"LAN erişimini aç\". "
                        + "Ardından orada görünen QR kodunu tarayın ya da eşleştirme bağlantısını aşağıya yapıştırın. "
                        + "Telefon ve bilgisayar aynı Wi-Fi ağında olmalıdır.",
                15, Color.parseColor("#C9D1D9")), margins(0, dp(12), 0, dp(20)));

        Button scan = button("QR kodu tara");
        scan.setOnClickListener(v -> scanQr());
        box.addView(scan);

        setupInput = new EditText(this);
        setupInput.setHint("http://192.168.1.20:8000/?token=…");
        setupInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        setupInput.setSingleLine(true);
        setupInput.setImeOptions(EditorInfo.IME_ACTION_GO);
        setupInput.setOnEditorActionListener((v, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_GO
                    || actionId == EditorInfo.IME_ACTION_DONE
                    || (event != null && event.getKeyCode() == KeyEvent.KEYCODE_ENTER
                    && event.getAction() == KeyEvent.ACTION_DOWN)) {
                connectTo(setupInput.getText().toString());
                return true;
            }
            return false;
        });
        setupInput.setTextColor(Color.WHITE);
        setupInput.setHintTextColor(Color.parseColor("#6E7681"));
        box.addView(setupInput, margins(0, dp(20), 0, 0));

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        Button paste = button("Yapıştır");
        paste.setOnClickListener(v -> {
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            ClipData clip = cm != null ? cm.getPrimaryClip() : null;
            if (clip != null && clip.getItemCount() > 0) {
                CharSequence t = clip.getItemAt(0).coerceToText(this);
                if (t != null) setupInput.setText(t.toString().trim());
            }
        });
        Button connect = button("Bağlan");
        connect.setOnClickListener(v -> connectTo(setupInput.getText().toString()));
        row.addView(paste, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        row.addView(connect, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        box.addView(row, margins(0, dp(8), 0, 0));

        setupStatus = text("", 14, Color.parseColor("#F85149"));
        box.addView(setupStatus, margins(0, dp(16), 0, 0));

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(Color.parseColor("#050507"));
        scroll.addView(box);
        return scroll;
    }

    private void scanQr() {
        GmsBarcodeScannerOptions options = new GmsBarcodeScannerOptions.Builder()
                .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
                .build();
        GmsBarcodeScanner scanner = GmsBarcodeScanning.getClient(this, options);
        scanner.startScan()
                .addOnSuccessListener(barcode -> {
                    if (isFinishing() || isDestroyed()) return;
                    String raw = barcode.getRawValue();
                    if (raw != null) {
                        connectTo(raw);
                    }
                })
                .addOnFailureListener(e -> {
                    if (isFinishing() || isDestroyed()) return;
                    setupStatus.setText("QR tarayıcı açılamadı. Bağlantıyı elle yapıştırabilirsiniz.");
                });
    }

    @SuppressLint("SetJavaScriptEnabled")
    private WebView createWebView() {
        WebView wv = new WebView(this);
        WebSettings s = wv.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        // The page never needs local files or content:// URLs; uploads go through the file chooser.
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        CookieManager.getInstance().setAcceptCookie(true);

        wv.addJavascriptInterface(new AndroidBridge(), "GToolboxAndroid");

        wv.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String origin = originOf(uri.toString());
                if (origin != null && origin.equals(serverOrigin)) return false;
                // Only allow http/https external links to open in the user's browser.
                String scheme = uri.getScheme();
                if ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, uri));
                    } catch (ActivityNotFoundException ignored) {
                    }
                }
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                CookieManager.getInstance().flush();  // keep the pairing cookie
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    showSetup("Bilgisayara bağlanılamadı (" + error.getDescription() + "). "
                            + "G-Toolbox açık mı, LAN erişimi etkin mi ve aynı Wi-Fi ağında mısınız?");
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse errorResponse) {
                if (!request.isForMainFrame() || errorResponse == null) return;
                int statusCode = errorResponse.getStatusCode();
                if (statusCode == 401 || statusCode == 403) {
                    showSetup("Eşleştirme yetkisi geçersiz veya süresi doldu (HTTP " + statusCode + "). "
                            + "Lütfen bilgisayardan güncel QR kodu tarayın veya yeni eşleştirme bağlantısını yapıştırın.");
                }
            }
        });

        wv.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (uploadCallback != null) uploadCallback.onReceiveValue(null);
                uploadCallback = callback;
                try {
                    Intent intent = params.createIntent();
                    if (params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                        intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                    }
                    startActivityForResult(intent, FILE_CHOOSER_REQUEST);
                    return true;
                } catch (ActivityNotFoundException e) {
                    uploadCallback = null;
                    return false;
                }
            }
        });

        // Server-side downloads (e.g. /download-file/<id>): let DownloadManager fetch them
        // with the pairing cookie so large videos never pass through memory.
        wv.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) ->
                enqueueVerifiedDownload(url, userAgent, contentDisposition, mimeType, true));
        return wv;
    }

    private void enqueueVerifiedDownload(
            String url,
            String userAgent,
            String contentDisposition,
            String mimeType,
            boolean tryPublicDownloads
    ) {
        String targetOrigin = originOf(url);
        if (targetOrigin == null || !targetOrigin.equals(serverOrigin)) {
            return;
        }

        if (tryPublicDownloads
                && Build.VERSION.SDK_INT <= Build.VERSION_CODES.P
                && ContextCompat.checkSelfPermission(this, Manifest.permission.WRITE_EXTERNAL_STORAGE)
                != PackageManager.PERMISSION_GRANTED) {
            pendingDownload = new PendingDownload(url, userAgent, contentDisposition, mimeType);
            ActivityCompat.requestPermissions(
                    this,
                    new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE},
                    STORAGE_PERMISSION_REQUEST
            );
            return;
        }

        String name = URLUtil.guessFileName(url, contentDisposition, mimeType);
        try {
            DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
            String cookie = CookieManager.getInstance().getCookie(url);
            if (cookie != null) req.addRequestHeader("Cookie", cookie);
            if (userAgent != null) req.addRequestHeader("User-Agent", userAgent);
            if (mimeType != null && !mimeType.isEmpty()) req.setMimeType(mimeType);
            req.setTitle(name);
            req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            if (tryPublicDownloads || Build.VERSION.SDK_INT > Build.VERSION_CODES.P) {
                req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
            } else {
                req.setDestinationInExternalFilesDir(this, Environment.DIRECTORY_DOWNLOADS, name);
            }
            DownloadManager dm = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
            if (dm == null) {
                Toast.makeText(this, "İndirme yöneticisi kullanılamıyor.", Toast.LENGTH_LONG).show();
                return;
            }
            dm.enqueue(req);
            Toast.makeText(this, "İndiriliyor: " + name, Toast.LENGTH_SHORT).show();
        } catch (Exception e) {
            Toast.makeText(this, "İndirme başlatılamadı: " + e.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, @NonNull String[] permissions, @NonNull int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == STORAGE_PERMISSION_REQUEST) {
            PendingDownload pd = pendingDownload;
            pendingDownload = null;
            if (pd == null) return;
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            if (!granted) {
                Toast.makeText(this, "Depolama izni verilmedi; dosya uygulama klasörüne indirilecek.", Toast.LENGTH_LONG).show();
            }
            enqueueVerifiedDownload(pd.url, pd.userAgent, pd.contentDisposition, pd.mimeType, granted);
        }
    }

    /** Methods callable from the G-Toolbox page as window.GToolboxAndroid.*. */
    private class AndroidBridge {
        /** Saves a result produced in the page (base64) via the system "Save as" screen. */
        @JavascriptInterface
        public void saveFile(String fileName, String mimeType, String base64) {
            if (base64 == null || base64.isEmpty()) {
                return;
            }
            if (base64.length() > MAX_BRIDGE_BASE64_CHARS) {
                runOnUiThread(() -> {
                    if (!isFinishing() && !isDestroyed()) {
                        Toast.makeText(MainActivity.this, "Dosya doğrudan kaydetme sınırını aşıyor.", Toast.LENGTH_LONG).show();
                    }
                });
                return;
            }

            final String safeName = (fileName == null || fileName.trim().isEmpty()) ? "dosya" : fileName;
            final String safeMime = (mimeType == null || mimeType.isEmpty()) ? "application/octet-stream" : mimeType;

            runOnUiThread(() -> {
                if (isFinishing() || isDestroyed() || webView == null) return;
                String currentOrigin = originOf(webView.getUrl());
                if (serverOrigin == null || !serverOrigin.equals(currentOrigin)) {
                    return;
                }
                ExecutorService exec = ioExecutor;
                if (exec == null || exec.isShutdown()) return;

                exec.execute(() -> {
                    File tempFile = null;
                    try {
                        tempFile = File.createTempFile("gtoolbox_save_", ".tmp", getCacheDir());
                        try (InputStream in = new Base64InputStream(
                                new ByteArrayInputStream(base64.getBytes(StandardCharsets.US_ASCII)),
                                Base64.DEFAULT);
                             OutputStream out = new FileOutputStream(tempFile)) {
                            byte[] buffer = new byte[16384];
                            int read;
                            while ((read = in.read(buffer)) != -1) {
                                out.write(buffer, 0, read);
                            }
                        }
                        final File readyFile = tempFile;
                        runOnUiThread(() -> {
                            if (isFinishing() || isDestroyed()) {
                                deleteQuietly(readyFile);
                                return;
                            }
                            deleteQuietly(pendingSaveFile);
                            pendingSaveFile = readyFile;
                            Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
                            intent.addCategory(Intent.CATEGORY_OPENABLE);
                            intent.setType(safeMime);
                            intent.putExtra(Intent.EXTRA_TITLE, safeName);
                            try {
                                startActivityForResult(intent, SAVE_FILE_REQUEST);
                            } catch (ActivityNotFoundException e) {
                                deleteQuietly(pendingSaveFile);
                                pendingSaveFile = null;
                                Toast.makeText(MainActivity.this, "Kaydetme ekranı açılamadı.", Toast.LENGTH_LONG).show();
                            }
                        });
                    } catch (Exception e) {
                        deleteQuietly(tempFile);
                        runOnUiThread(() -> {
                            if (!isFinishing() && !isDestroyed()) {
                                Toast.makeText(MainActivity.this, "Dosya hazırlanamadı: " + e.getMessage(), Toast.LENGTH_LONG).show();
                            }
                        });
                    }
                });
            });
        }

        /** Opens the server address screen (used by the page's device settings). */
        @JavascriptInterface
        public void openServerSettings() {
            runOnUiThread(() -> {
                if (isFinishing() || isDestroyed() || webView == null) return;
                String currentOrigin = originOf(webView.getUrl());
                if (serverOrigin == null || !serverOrigin.equals(currentOrigin)) return;
                showSetup(null);
            });
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, @Nullable Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == FILE_CHOOSER_REQUEST) {
            if (uploadCallback == null) return;
            Uri[] results = null;
            if (resultCode == Activity.RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    int count = data.getClipData().getItemCount();
                    results = new Uri[count];
                    for (int i = 0; i < count; i++) results[i] = data.getClipData().getItemAt(i).getUri();
                } else if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
            }
            uploadCallback.onReceiveValue(results);
            uploadCallback = null;
        } else if (requestCode == SAVE_FILE_REQUEST) {
            final File sourceFile = pendingSaveFile;
            pendingSaveFile = null;
            if (resultCode != Activity.RESULT_OK || data == null || data.getData() == null || sourceFile == null) {
                deleteQuietly(sourceFile);
                return;
            }
            final Uri destUri = data.getData();
            ExecutorService exec = ioExecutor;
            if (exec == null || exec.isShutdown()) {
                deleteQuietly(sourceFile);
                return;
            }
            exec.execute(() -> {
                try (InputStream in = new FileInputStream(sourceFile);
                     OutputStream out = getContentResolver().openOutputStream(destUri)) {
                    if (out == null) throw new IOException("no stream");
                    byte[] buffer = new byte[16384];
                    int read;
                    while ((read = in.read(buffer)) != -1) {
                        out.write(buffer, 0, read);
                    }
                    out.flush();
                    runOnUiThread(() -> {
                        if (!isFinishing() && !isDestroyed()) {
                            Toast.makeText(MainActivity.this, "Dosya kaydedildi.", Toast.LENGTH_SHORT).show();
                        }
                    });
                } catch (Exception e) {
                    runOnUiThread(() -> {
                        if (!isFinishing() && !isDestroyed()) {
                            Toast.makeText(MainActivity.this, "Dosya kaydedilemedi: " + e.getMessage(), Toast.LENGTH_LONG).show();
                        }
                    });
                } finally {
                    deleteQuietly(sourceFile);
                }
            });
        }
    }

    private static void deleteQuietly(@Nullable File file) {
        if (file != null && file.exists()) {
            //noinspection ResultOfMethodCallIgnored
            file.delete();
        }
    }

    // ── Small view helpers ──────────────────────────────────────────────

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private TextView text(String s, int sp, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        return t;
    }

    private Button button(String label) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        return b;
    }

    private LinearLayout.LayoutParams margins(int l, int t, int r, int b) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        p.setMargins(l, t, r, b);
        p.gravity = Gravity.START;
        return p;
    }
}
