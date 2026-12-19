using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace GToolboxLauncher
{
    // ═════════════════════════════════════════════════════════════════════════
    // 0. SYSTEM & SECURITY HELPERS (pinned hashes, Authenticode, VC++ Redist)
    // ═════════════════════════════════════════════════════════════════════════
    internal static class AppInfo
    {
        private static string _version;

        /// <summary>Version from gtoolbox/__init__.py (single source of truth), or "" if unreadable.</summary>
        public static string Version
        {
            get
            {
                if (_version != null) return _version;
                _version = "";
                try
                {
                    string init = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "gtoolbox", "__init__.py");
                    var m = System.Text.RegularExpressions.Regex.Match(File.ReadAllText(init), "__version__\\s*=\\s*['\"]([0-9.]+)['\"]");
                    if (m.Success) _version = m.Groups[1].Value;
                }
                catch { }
                return _version;
            }
        }

        public static string Label { get { return Version.Length > 0 ? "v" + Version : ""; } }

        /// <summary>Writable data/log directory (respects GTOOLBOX_DATA_DIR, defaults to baseDir).</summary>
        public static string GetDataDir(string baseDir)
        {
            string envDir = Environment.GetEnvironmentVariable("GTOOLBOX_DATA_DIR");
            if (!string.IsNullOrWhiteSpace(envDir))
            {
                string trimmed = envDir.Trim();
                if (trimmed.StartsWith("~") && (trimmed.Length == 1 || trimmed[1] == '\\' || trimmed[1] == '/'))
                {
                    string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
                    if (!string.IsNullOrEmpty(home))
                    {
                        trimmed = trimmed.Length == 1 ? home : Path.Combine(home, trimmed.Substring(2));
                    }
                }
                try
                {
                    Directory.CreateDirectory(trimmed);
                    return trimmed;
                }
                catch { }
            }
            return baseDir;
        }
    }

    internal static class SecurityHelper
    {
        // ── Pinned downloads ────────────────────────────────────────────
        public const string PythonEmbedUrl = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip";
        public const string PythonEmbedSha256 = "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b";
        public const string PipWheelName = "pip-26.3-py3-none-any.whl";
        public const string PipWheelUrl = "https://files.pythonhosted.org/packages/07/25/ee8c38ae72d66b844ce8eb9711ba905dba21ca1a8a0c960057c41cd23337/pip-26.3-py3-none-any.whl";
        public const string PipWheelSha256 = "f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13";

        public static void ConfigureTls()
        {
            // TLS 1.2 (+1.3 where supported by OS/.NET). Certificate validation stays ON.
            try
            {
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12 | (SecurityProtocolType)12288;
            }
            catch
            {
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            }
        }

        public static string Sha256String(string value)
        {
            using (SHA256 sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(Encoding.UTF8.GetBytes(value ?? ""));
                return BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant();
            }
        }

        public static string Sha256File(string path)
        {
            using (SHA256 sha = SHA256.Create())
            using (FileStream fs = File.OpenRead(path))
            {
                byte[] hash = sha.ComputeHash(fs);
                return BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant();
            }
        }

        public static void RequireSha256(string path, string expected)
        {
            string actual = Sha256File(path);
            if (!string.Equals(actual, expected, StringComparison.OrdinalIgnoreCase))
            {
                try { File.Delete(path); } catch { }
                throw new InvalidOperationException(
                    "Integrity check failed for " + Path.GetFileName(path) + " (SHA-256 mismatch). " +
                    "The download was corrupted or tampered with and has been discarded.");
            }
        }

        // ── Authenticode (WinVerifyTrust) ───────────────────────────────
        [DllImport("wintrust.dll", ExactSpelling = true, SetLastError = false, CharSet = CharSet.Unicode)]
        private static extern uint WinVerifyTrust(IntPtr hwnd, [In] ref Guid pgActionID, IntPtr pWVTData);

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct WINTRUST_FILE_INFO
        {
            public uint cbStruct;
            [MarshalAs(UnmanagedType.LPWStr)] public string pcwszFilePath;
            public IntPtr hFile;
            public IntPtr pgKnownSubject;
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct WINTRUST_DATA
        {
            public uint cbStruct;
            public IntPtr pPolicyCallbackData;
            public IntPtr pSIPClientData;
            public uint dwUIChoice;
            public uint fdwRevocationChecks;
            public uint dwUnionChoice;
            public IntPtr pFile;
            public uint dwStateAction;
            public IntPtr hWVTStateData;
            public IntPtr pwszURLReference;
            public uint dwProvFlags;
            public uint dwUIContext;
            public IntPtr pSignatureSettings;
        }

        /// <summary>True if the file has a valid Authenticode signature whose signer RDN is O=Microsoft Corporation.</summary>
        public static bool IsSignedByMicrosoft(string path)
        {
            Guid action = new Guid("00AAC56B-CD44-11d0-8CC2-00C04FC295EE"); // WINTRUST_ACTION_GENERIC_VERIFY_V2
            WINTRUST_FILE_INFO fileInfo = new WINTRUST_FILE_INFO();
            fileInfo.cbStruct = (uint)Marshal.SizeOf(typeof(WINTRUST_FILE_INFO));
            fileInfo.pcwszFilePath = path;

            IntPtr pFile = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(WINTRUST_FILE_INFO)));
            IntPtr pData = IntPtr.Zero;
            try
            {
                Marshal.StructureToPtr(fileInfo, pFile, false);
                WINTRUST_DATA data = new WINTRUST_DATA();
                data.cbStruct = (uint)Marshal.SizeOf(typeof(WINTRUST_DATA));
                data.dwUIChoice = 2;          // WTD_UI_NONE
                data.fdwRevocationChecks = 1; // WTD_REVOKE_WHOLECHAIN
                data.dwUnionChoice = 1;       // WTD_CHOICE_FILE
                data.pFile = pFile;
                pData = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(WINTRUST_DATA)));
                Marshal.StructureToPtr(data, pData, false);

                if (WinVerifyTrust(IntPtr.Zero, ref action, pData) != 0) return false;

                using (X509Certificate baseCert = X509Certificate.CreateFromSignedFile(path))
                using (X509Certificate2 cert = new X509Certificate2(baseCert))
                {
                    string formatted = cert.SubjectName.Format(true);
                    if (string.IsNullOrEmpty(formatted)) return false;

                    string[] rdns = formatted.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
                    for (int i = 0; i < rdns.Length; i++)
                    {
                        string rdn = rdns[i].Trim();
                        if (string.Equals(rdn, "O=Microsoft Corporation", StringComparison.OrdinalIgnoreCase) ||
                            string.Equals(rdn, "O=\"Microsoft Corporation\"", StringComparison.OrdinalIgnoreCase))
                        {
                            return true;
                        }
                    }
                    return false;
                }
            }
            catch
            {
                return false;
            }
            finally
            {
                if (pData != IntPtr.Zero)
                {
                    Marshal.DestroyStructure(pData, typeof(WINTRUST_DATA));
                    Marshal.FreeHGlobal(pData);
                }
                Marshal.DestroyStructure(pFile, typeof(WINTRUST_FILE_INFO));
                Marshal.FreeHGlobal(pFile);
            }
        }

        public static bool IsAdministrator()
        {
            try
            {
                WindowsIdentity identity = WindowsIdentity.GetCurrent();
                WindowsPrincipal principal = new WindowsPrincipal(identity);
                return principal.IsInRole(WindowsBuiltInRole.Administrator);
            }
            catch
            {
                return false;
            }
        }

        /// <summary>Quotes a single argument according to Windows CommandLineToArgvW rules.</summary>
        public static string QuoteWindowsArg(string arg)
        {
            if (string.IsNullOrEmpty(arg)) return "\"\"";

            bool needsQuotes = false;
            for (int i = 0; i < arg.Length; i++)
            {
                if (char.IsWhiteSpace(arg[i]) || arg[i] == '"')
                {
                    needsQuotes = true;
                    break;
                }
            }
            if (!needsQuotes) return arg;

            StringBuilder sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            for (int i = 0; i < arg.Length; i++)
            {
                char c = arg[i];
                if (c == '\\')
                {
                    backslashes++;
                }
                else if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                    sb.Append('"');
                    backslashes = 0;
                }
                else
                {
                    if (backslashes > 0)
                    {
                        sb.Append('\\', backslashes);
                        backslashes = 0;
                    }
                    sb.Append(c);
                }
            }
            if (backslashes > 0)
            {
                sb.Append('\\', backslashes * 2);
            }
            sb.Append('"');
            return sb.ToString();
        }

        public static string JoinWindowsArgs(IEnumerable<string> args)
        {
            if (args == null) return "";
            List<string> quoted = new List<string>();
            foreach (string a in args)
            {
                quoted.Add(QuoteWindowsArg(a));
            }
            return string.Join(" ", quoted);
        }

        public static bool RestartAsAdministrator(string[] args)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = Application.ExecutablePath;
                if (args != null && args.Length > 0)
                {
                    psi.Arguments = JoinWindowsArgs(args);
                }
                psi.Verb = "runas";
                psi.UseShellExecute = true;
                using (Process p = Process.Start(psi))
                {
                    return p != null;
                }
            }
            catch
            {
                return false;
            }
        }

        public static bool IsVcRedistInstalled()
        {
            try
            {
                string sysDir = Environment.GetFolderPath(Environment.SpecialFolder.System);
                string vc140_1 = Path.Combine(sysDir, "vcruntime140_1.dll");
                string msvcp140 = Path.Combine(sysDir, "msvcp140.dll");

                if (File.Exists(vc140_1) && File.Exists(msvcp140))
                {
                    return true;
                }

                using (Microsoft.Win32.RegistryKey hklm64 = Microsoft.Win32.RegistryKey.OpenBaseKey(
                    Microsoft.Win32.RegistryHive.LocalMachine, Microsoft.Win32.RegistryView.Registry64))
                using (Microsoft.Win32.RegistryKey key = hklm64.OpenSubKey(@"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\X64"))
                {
                    if (key != null)
                    {
                        object val = key.GetValue("Installed");
                        if (val != null && Convert.ToInt32(val) == 1)
                        {
                            return true;
                        }
                    }
                }
            }
            catch { }

            return false;
        }
    }

    // ═════════════════════════════════════════════════════════════════════════
    // 1. ICON & ASSET HELPER (Crisp, High-Resolution Icon Loader)
    // ═════════════════════════════════════════════════════════════════════════
    internal static class IconHelper
    {
        public static void ApplyAppIcon(Form form, PictureBox picBox, string baseDir)
        {
            string icoPath = Path.Combine(baseDir, "static", "favicon.ico");
            if (File.Exists(icoPath))
            {
                try { form.Icon = new Icon(icoPath); } catch { }
            }
            else
            {
                try { form.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
            }

            if (picBox != null)
            {
                picBox.SizeMode = PictureBoxSizeMode.Zoom;
                picBox.BackColor = Color.Transparent;
                string pngPath = Path.Combine(baseDir, "static", "icon.png");
                if (File.Exists(pngPath))
                {
                    try
                    {
                        using (Image img = Image.FromFile(pngPath))
                        {
                            picBox.Image = new Bitmap(img);
                        }
                    }
                    catch { }
                }
                if (picBox.Image == null && form.Icon != null)
                {
                    try { picBox.Image = form.Icon.ToBitmap(); } catch { }
                }
            }
        }
    }

    // ═════════════════════════════════════════════════════════════════════════
    // 2. SETUP / DOWNLOAD WIZARD FORM (Portable Python 3.11 & Runtime Engine)
    // ═════════════════════════════════════════════════════════════════════════
    public class SetupForm : Form
    {
        private Label lblTitle;
        private Label lblSubtitle;
        private Label lblStatus;
        private Label lblDetail;
        private Label lblClose;
        private ProgressBar progressBar;
        private PictureBox picIcon;
        private CheckBox chkInstallAi;
        private Button btnStart;
        private bool isInstalling = false;
        private string baseDir;
        private string[] launchArgs;

        public SetupForm(string directory, string[] args = null)
        {
            this.baseDir = directory;
            this.launchArgs = args;
            InitUI();
        }

        private void InitUI()
        {
            this.Size = new Size(540, 320);
            this.FormBorderStyle = FormBorderStyle.None;
            this.StartPosition = FormStartPosition.CenterScreen;
            this.TopMost = true;
            this.ShowInTaskbar = true;
            this.BackColor = Color.FromArgb(13, 17, 23); // Dark slate GitHub style

            // Enable double buffering and optimize painting to prevent stutter and lag
            this.SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint | ControlStyles.UserPaint, true);
            this.DoubleBuffered = true;

            // Custom Paint for border & gradient glow
            this.Paint += (s, e) =>
            {
                Graphics g = e.Graphics;
                g.SmoothingMode = SmoothingMode.AntiAlias;

                using (LinearGradientBrush brush = new LinearGradientBrush(
                    new Rectangle(0, 0, this.Width, 80),
                    Color.FromArgb(40, 99, 102, 241),
                    Color.FromArgb(0, 13, 17, 23),
                    LinearGradientMode.Vertical))
                {
                    g.FillRectangle(brush, 0, 0, this.Width, 80);
                }

                using (Pen borderPen = new Pen(Color.FromArgb(99, 102, 241), 1.5f))
                {
                    g.DrawRectangle(borderPen, 0, 0, this.Width - 1, this.Height - 1);
                }
            };

            // Icon PictureBox setup (crisp display)
            picIcon = new PictureBox();
            picIcon.Size = new Size(52, 52);
            picIcon.Location = new Point(28, 26);
            picIcon.SizeMode = PictureBoxSizeMode.Zoom;
            picIcon.BackColor = Color.Transparent;
            IconHelper.ApplyAppIcon(this, picIcon, baseDir);
            this.Controls.Add(picIcon);

            // Title
            lblTitle = new Label();
            lblTitle.Text = "G-Toolbox Setup";
            lblTitle.Font = new Font("Segoe UI", 18, FontStyle.Bold);
            lblTitle.ForeColor = Color.White;
            lblTitle.Location = new Point(92, 24);
            lblTitle.AutoSize = true;
            this.Controls.Add(lblTitle);

            // Subtitle (English)
            lblSubtitle = new Label();
            lblSubtitle.Text = "Zero-Config Setup: Portable Python 3.11 & Core Engine";
            lblSubtitle.Font = new Font("Segoe UI", 9.2f, FontStyle.Regular);
            lblSubtitle.ForeColor = Color.FromArgb(148, 163, 184);
            lblSubtitle.Location = new Point(94, 56);
            lblSubtitle.AutoSize = true;
            this.Controls.Add(lblSubtitle);

            // Close (X) button
            lblClose = new Label();
            lblClose.Text = "✕";
            lblClose.Font = new Font("Segoe UI", 11, FontStyle.Bold);
            lblClose.ForeColor = Color.FromArgb(148, 163, 184);
            lblClose.Location = new Point(505, 12);
            lblClose.Size = new Size(24, 24);
            lblClose.Cursor = Cursors.Hand;
            lblClose.Click += (s, e) => { if (!isInstalling) { this.DialogResult = DialogResult.Cancel; this.Close(); } };
            this.Controls.Add(lblClose);

            // Status text (English)
            lblStatus = new Label();
            lblStatus.Text = "Python environment not found. Downloading portable runtime...";
            lblStatus.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            lblStatus.ForeColor = Color.FromArgb(203, 213, 225);
            lblStatus.Location = new Point(30, 102);
            lblStatus.Size = new Size(480, 22);
            this.Controls.Add(lblStatus);

            // Detail text (English)
            lblDetail = new Label();
            lblDetail.Text = "Your system remains clean. The application will launch automatically when ready.";
            lblDetail.Font = new Font("Segoe UI", 8.5f, FontStyle.Regular);
            lblDetail.ForeColor = Color.FromArgb(148, 163, 184);
            lblDetail.Location = new Point(30, 126);
            lblDetail.Size = new Size(480, 20);
            this.Controls.Add(lblDetail);

            // Progress Bar
            progressBar = new ProgressBar();
            progressBar.Location = new Point(30, 154);
            progressBar.Size = new Size(480, 10);
            progressBar.Style = ProgressBarStyle.Continuous;
            this.Controls.Add(progressBar);

            // AI Checkbox (English)
            chkInstallAi = new CheckBox();
            chkInstallAi.Text = "Download AI Engine now (PyTorch CPU, Real-ESRGAN, LaMa, U2-Net ~250MB)";
            chkInstallAi.Font = new Font("Segoe UI", 8.5f, FontStyle.Regular);
            chkInstallAi.ForeColor = Color.FromArgb(203, 213, 225);
            chkInstallAi.Location = new Point(30, 180);
            chkInstallAi.Size = new Size(480, 24);
            chkInstallAi.Checked = false;
            this.Controls.Add(chkInstallAi);

            // Start Button (English)
            btnStart = new Button();
            btnStart.Text = "Start Installation";
            btnStart.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            btnStart.ForeColor = Color.White;
            btnStart.BackColor = Color.FromArgb(99, 102, 241);
            btnStart.FlatStyle = FlatStyle.Flat;
            btnStart.FlatAppearance.BorderSize = 0;
            btnStart.Location = new Point(30, 216);
            btnStart.Size = new Size(480, 36);
            btnStart.Cursor = Cursors.Hand;
            btnStart.Click += (s, e) =>
            {
                StartInstallation();
            };
            this.Controls.Add(btnStart);

            // Version info footer (English)
            Label lblVer = new Label();
            lblVer.Text = ("G-Toolbox " + AppInfo.Label).Trim() + " • Portable Environment" + (SecurityHelper.IsAdministrator() ? " (Administrator)" : "");
            lblVer.Font = new Font("Segoe UI", 8f, FontStyle.Regular);
            lblVer.ForeColor = Color.FromArgb(100, 116, 139);
            lblVer.Location = new Point(30, 268);
            lblVer.AutoSize = true;
            this.Controls.Add(lblVer);
        }

        private void StartInstallation()
        {
            if (isInstalling) return;

            string runtimeDir = Path.Combine(baseDir, "runtime");
            bool allowReplaceRuntime = false;
            if (Directory.Exists(runtimeDir))
            {
                DialogResult confirm = MessageBox.Show(
                    "An existing portable runtime folder was found at:\n" + runtimeDir +
                    "\n\nContinuing will delete this folder (including any previously installed AI packages) and perform a fresh installation.\n\nDo you want to delete and reinstall it?",
                    "Confirm Runtime Replacement",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning);
                if (confirm != DialogResult.Yes)
                {
                    return;
                }
                allowReplaceRuntime = true;
            }

            isInstalling = true;

            // Hide buttons and options when download begins
            btnStart.Visible = false;
            chkInstallAi.Visible = false;
            lblClose.Visible = false;

            progressBar.Size = new Size(480, 14);
            progressBar.Style = ProgressBarStyle.Continuous;
            progressBar.Value = 0;

            Thread worker = new Thread(new ParameterizedThreadStart(RunInstallationWorker));
            worker.IsBackground = true;
            worker.Start(Tuple.Create(chkInstallAi.Checked, allowReplaceRuntime));
        }

        private void RunInstallationWorker(object param)
        {
            Tuple<bool, bool> options = (Tuple<bool, bool>)param;
            bool installAi = options.Item1;
            bool allowReplaceRuntime = options.Item2;
            string runtimeDir = Path.Combine(baseDir, "runtime");
            string zipPath = Path.Combine(baseDir, "python_embed.zip");

            try
            {
                SecurityHelper.ConfigureTls();

                // ── STEP 1: Download Python 3.11.9 Embeddable ZIP ────────
                UpdateUI("1/5: Downloading Portable Python 3.11.9...", "Fetching official package from python.org (~10.8 MB)...", 0, ProgressBarStyle.Continuous);

                DownloadFileWithProgress(SecurityHelper.PythonEmbedUrl, zipPath, "1/5: Downloading Portable Python 3.11.9...", 10.8);
                SecurityHelper.RequireSha256(zipPath, SecurityHelper.PythonEmbedSha256);

                // ── STEP 2: Extract to runtime/ ──────────────────────────
                UpdateUI("2/5: Extracting runtime environment to runtime/...", "Please wait, extracting files...", 0, ProgressBarStyle.Marquee);

                if (Directory.Exists(runtimeDir))
                {
                    if (!allowReplaceRuntime)
                    {
                        throw new InvalidOperationException("Existing runtime directory was not confirmed for replacement.");
                    }
                    Directory.Delete(runtimeDir, true);
                }
                Directory.CreateDirectory(runtimeDir);

                ZipFile.ExtractToDirectory(zipPath, runtimeDir);
                try { File.Delete(zipPath); } catch { }

                // ── STEP 3: Configure python311._pth & Pip ───────────────
                UpdateUI("3/5: Configuring package paths and Pip...", "Enabling site packages in python311._pth...", 0, ProgressBarStyle.Marquee);

                string[] pthFiles = Directory.GetFiles(runtimeDir, "python*._pth");
                if (pthFiles.Length > 0)
                {
                    string pthPath = pthFiles[0];
                    // Configure isolated search paths: runtime, root (..), site-packages and enable site.main()
                    string pthContent = "python311.zip\r\n.\r\n..\r\nLib\\site-packages\r\nimport site\r\n";
                    File.WriteAllText(pthPath, pthContent);
                }

                string sitePackages = Path.Combine(runtimeDir, "Lib", "site-packages");
                if (!Directory.Exists(sitePackages)) Directory.CreateDirectory(sitePackages);

                // Pinned pip wheel (hash-verified) instead of an unpinned bootstrap script.
                // A pip wheel can install itself: python pip.whl/pip install pip.whl
                string pipWheel = Path.Combine(runtimeDir, SecurityHelper.PipWheelName);
                UpdateUI("3/5: Downloading Pip package manager...", "Fetching pinned pip wheel from PyPI...", 0, ProgressBarStyle.Marquee);
                DownloadFileWithProgress(SecurityHelper.PipWheelUrl, pipWheel, "3/5: Downloading Pip package manager...", 1.8);
                SecurityHelper.RequireSha256(pipWheel, SecurityHelper.PipWheelSha256);

                string pythonExe = Path.Combine(runtimeDir, "python.exe");
                UpdateUI("3/5: Installing Pip...", "Installing pip into runtime...", 0, ProgressBarStyle.Marquee);
                RunProcess(pythonExe, "\"" + pipWheel + "\\pip\" install --no-index --no-warn-script-location \"" + pipWheel + "\"", runtimeDir);
                try { File.Delete(pipWheel); } catch { }

                // ── STEP 4: System Dependencies & Security Policies ──────
                UpdateUI("4/5: Checking system dependencies (Visual C++ Redist)...", "Verifying Microsoft Visual C++ 2015-2022 Redistributable...", 0, ProgressBarStyle.Marquee);

                if (!SecurityHelper.IsVcRedistInstalled())
                {
                    UpdateUI("4/5: Installing Microsoft Visual C++ Redistributable...", "Downloading and installing official vc_redist.x64.exe...", 0, ProgressBarStyle.Marquee);
                    string vcTempDir = Path.Combine(Path.GetTempPath(), "gtoolbox-vc-" + Guid.NewGuid().ToString("N"));
                    Directory.CreateDirectory(vcTempDir);
                    string vcRedistPath = Path.Combine(vcTempDir, "vc_redist.x64.exe");
                    try
                    {
                        DownloadFileWithProgress("https://aka.ms/vs/17/release/vc_redist.x64.exe", vcRedistPath, "4/5: Installing Microsoft Visual C++ Redistributable...", 24.0);
                        if (!SecurityHelper.IsSignedByMicrosoft(vcRedistPath))
                        {
                            throw new InvalidOperationException("vc_redist.x64.exe is not validly signed by Microsoft; refusing to run it.");
                        }
                        ProcessStartInfo psiVc = new ProcessStartInfo();
                        psiVc.FileName = vcRedistPath;
                        psiVc.Arguments = "/install /quiet /norestart";
                        psiVc.UseShellExecute = true;
                        if (!SecurityHelper.IsAdministrator())
                        {
                            psiVc.Verb = "runas";
                        }
                        using (Process pVc = Process.Start(psiVc))
                        {
                            if (pVc == null)
                            {
                                throw new InvalidOperationException("Failed to launch vc_redist.x64.exe.");
                            }
                            if (!pVc.WaitForExit(180000))
                            {
                                try { pVc.Kill(); } catch { }
                                throw new TimeoutException("Microsoft Visual C++ Redistributable installer timed out.");
                            }
                            // 0 = success, 1638 = newer version already installed, 3010 = success (reboot recommended)
                            if (pVc.ExitCode != 0 && pVc.ExitCode != 1638 && pVc.ExitCode != 3010)
                            {
                                throw new InvalidOperationException("Microsoft Visual C++ Redistributable installer failed with exit code " + pVc.ExitCode + ".");
                            }
                        }
                    }
                    finally
                    {
                        try { if (Directory.Exists(vcTempDir)) Directory.Delete(vcTempDir, true); } catch { }
                    }
                }

                // ── STEP 5: Install Core Dependencies ───────────────────
                UpdateUI("5/5: Installing core engine packages...", "FastAPI, WebView, Media Tools and dependencies (1-2 min)...", 0, ProgressBarStyle.Marquee);

                // Exact versions with SHA-256 hashes (universal lock covering Windows / Python 3.11).
                // opencv / numpy come with the optional AI engines.
                string desktopLock = Path.Combine(baseDir, "requirements-desktop.lock");
                RunProcess(pythonExe, "-m pip install --require-hashes -r \"" + desktopLock + "\" --no-warn-script-location --default-timeout 180 --retries 5", runtimeDir);

                if (installAi)
                {
                    string aiReqs = Path.Combine(baseDir, "requirements-ai.txt");
                    string torchSpec = "torch";
                    string tvSpec = "torchvision";
                    string basicsrSpec = "basicsr";
                    List<string> filteredAiLines = new List<string>();

                    if (File.Exists(aiReqs))
                    {
                        string[] rawLines = File.ReadAllLines(aiReqs);
                        for (int i = 0; i < rawLines.Length; i++)
                        {
                            string line = rawLines[i];
                            int hashIdx = line.IndexOf('#');
                            if (hashIdx >= 0) line = line.Substring(0, hashIdx);
                            line = line.Trim();
                            if (string.IsNullOrEmpty(line) || line.StartsWith("-")) continue;

                            string[] parts = line.Split(new[] { '=', '<', '>', '[', ';', ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
                            if (parts.Length == 0) continue;
                            string pkgName = parts[0].Trim().ToLowerInvariant();
                            if (pkgName == "torch")
                            {
                                torchSpec = line;
                            }
                            else if (pkgName == "torchvision")
                            {
                                tvSpec = line;
                            }
                            else if (pkgName == "basicsr")
                            {
                                basicsrSpec = line;
                            }
                            else
                            {
                                filteredAiLines.Add(line);
                            }
                        }
                    }

                    UpdateUI("5/5+: Installing AI Engine (PyTorch CPU)...", "Downloading PyTorch CPU packages (~250 MB)...", 0, ProgressBarStyle.Marquee);
                    RunProcess(pythonExe, "-m pip install " + SecurityHelper.QuoteWindowsArg(torchSpec) + " " + SecurityHelper.QuoteWindowsArg(tvSpec) + " --index-url https://download.pytorch.org/whl/cpu --no-warn-script-location --prefer-binary --default-timeout 180 --retries 5", runtimeDir);
                    UpdateUI("5/5+: Configuring BasicSR architecture...", "Installing BasicSR components...", 0, ProgressBarStyle.Marquee);
                    RunProcess(pythonExe, "-m pip install " + SecurityHelper.QuoteWindowsArg(basicsrSpec) + " --no-deps --no-warn-script-location --prefer-binary --default-timeout 180", runtimeDir);

                    UpdateUI("5/5+: Installing AI modules...", "Installing RealESRGAN, Rembg, LaMa, Whisper, Demucs...", 0, ProgressBarStyle.Marquee);
                    if (filteredAiLines.Count > 0)
                    {
                        string tempReqPath = Path.Combine(Path.GetTempPath(), "gtoolbox-ai-reqs-" + Guid.NewGuid().ToString("N") + ".txt");
                        try
                        {
                            File.WriteAllLines(tempReqPath, filteredAiLines.ToArray(), new UTF8Encoding(false));
                            RunProcess(pythonExe, "-m pip install --upgrade-strategy only-if-needed -r " + SecurityHelper.QuoteWindowsArg(tempReqPath) + " --no-warn-script-location --prefer-binary --default-timeout 180 --retries 5", runtimeDir);
                        }
                        finally
                        {
                            try { if (File.Exists(tempReqPath)) File.Delete(tempReqPath); } catch { }
                        }
                    }
                    else
                    {
                        RunProcess(pythonExe, "-m pip install --upgrade-strategy only-if-needed \"numpy>=1.24,<2\" \"opencv-python>=4.8,<4.12\" realesrgan rembg simple-lama-inpainting faster-whisper demucs --no-warn-script-location --prefer-binary --default-timeout 180 --retries 5", runtimeDir);
                    }
                }

                // ── STEP 6: Finished! ───────────────────────────────────
                UpdateUI("🎉 Installation complete!", "Launching G-Toolbox...", 100, ProgressBarStyle.Continuous);
                Thread.Sleep(1200);

                try
                {
                    this.BeginInvoke((MethodInvoker)delegate
                    {
                        this.DialogResult = DialogResult.OK;
                        this.Close();
                    });
                }
                catch { }
            }
            catch (Exception ex)
            {
                try
                {
                    this.BeginInvoke((MethodInvoker)delegate
                    {
                        string errText = ex.Message;
                        bool isPolicyError = errText.Contains("4551") || errText.Contains("c10.dll") || errText.ToLower().Contains("application control") || errText.ToLower().Contains("uygulama denetimi");

                        string msg = "An error occurred during installation:\n\n" + errText;
                        if (isPolicyError || !SecurityHelper.IsAdministrator())
                        {
                            msg += "\n\nThis may be caused by Windows security policies or missing permissions.\nWould you like to restart G-Toolbox as Administrator to resolve this?";
                            DialogResult dr = MessageBox.Show(msg, "G-Toolbox Setup Error", MessageBoxButtons.YesNo, MessageBoxIcon.Error);
                            if (dr == DialogResult.Yes)
                            {
                                Program.ReleaseSingleInstanceMutex();
                                SecurityHelper.RestartAsAdministrator(launchArgs);
                                this.DialogResult = DialogResult.Cancel;
                                this.Close();
                                return;
                            }
                        }
                        else
                        {
                            msg += "\n\nPlease check your internet connection and try again.";
                            MessageBox.Show(msg, "G-Toolbox Setup Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                        }

                        isInstalling = false;
                        btnStart.Visible = true;
                        btnStart.Enabled = true;
                        btnStart.Text = "Retry";
                        chkInstallAi.Visible = true;
                        chkInstallAi.Enabled = true;
                        lblClose.Visible = true;
                        lblStatus.Text = "Installation could not be completed.";
                        lblDetail.Text = "Error: " + ex.Message;
                        progressBar.Style = ProgressBarStyle.Continuous;
                        progressBar.Value = 0;
                    });
                }
                catch { }
            }
        }

        private void DownloadFileWithProgress(string url, string destPath, string stepLabel, double expectedMb)
        {
            string parent = Path.GetDirectoryName(destPath);
            if (!string.IsNullOrEmpty(parent) && !Directory.Exists(parent))
            {
                Directory.CreateDirectory(parent);
            }

            if (File.Exists(destPath))
            {
                try { File.Delete(destPath); } catch { }
            }

            HttpWebRequest request = (HttpWebRequest)WebRequest.Create(url);
            request.Proxy = null; // Bypasses 15-30s WPAD proxy delay on Windows
            request.Timeout = 180000;
            request.ReadWriteTimeout = 180000;
            request.UserAgent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) G-Toolbox/" + (AppInfo.Version.Length > 0 ? AppInfo.Version : "dev");
            request.KeepAlive = true;
            request.AutomaticDecompression = DecompressionMethods.GZip | DecompressionMethods.Deflate;

            using (HttpWebResponse response = (HttpWebResponse)request.GetResponse())
            {
                long totalBytes = response.ContentLength;
                double totalMb = totalBytes > 0 ? totalBytes / 1048576.0 : expectedMb;

                using (Stream responseStream = response.GetResponseStream())
                using (FileStream fileStream = new FileStream(destPath, FileMode.Create, FileAccess.Write, FileShare.None, 65536))
                {
                    byte[] buffer = new byte[65536];
                    long totalRead = 0;
                    int bytesRead;
                    Stopwatch uiWatch = Stopwatch.StartNew();
                    long lastUiUpdateMs = -100;

                    while ((bytesRead = responseStream.Read(buffer, 0, buffer.Length)) > 0)
                    {
                        fileStream.Write(buffer, 0, bytesRead);
                        totalRead += bytesRead;

                        long elapsedMs = uiWatch.ElapsedMilliseconds;
                        if (elapsedMs - lastUiUpdateMs > 60 || (totalBytes > 0 && totalRead == totalBytes))
                        {
                            lastUiUpdateMs = elapsedMs;
                            double receivedMb = totalRead / 1048576.0;
                            int pct = totalBytes > 0 ? (int)((totalRead * 100) / totalBytes) : -1;
                            string detail = string.Format("Downloaded: {0:F1} MB / {1:F1} MB{2}",
                                receivedMb,
                                totalMb,
                                pct >= 0 ? string.Format(" ({0}%)", pct) : "");

                            UpdateUI(stepLabel, detail, pct >= 0 ? pct : 0, pct >= 0 ? ProgressBarStyle.Continuous : ProgressBarStyle.Marquee);
                        }
                    }
                    fileStream.Flush();
                }
            }
        }

        private static string TailLines(string text, int maxLines)
        {
            if (string.IsNullOrWhiteSpace(text)) return "";
            string[] lines = text.Split(new[] { "\r\n", "\n" }, StringSplitOptions.RemoveEmptyEntries);
            int take = Math.Min(lines.Length, maxLines);
            string[] tail = new string[take];
            Array.Copy(lines, lines.Length - take, tail, 0, take);
            return string.Join("\n", tail);
        }

        private void RunProcess(string exe, string args, string workDir)
        {
            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = exe;
            psi.Arguments = args;
            psi.WorkingDirectory = workDir;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardError = true;
            psi.RedirectStandardOutput = true;
            psi.StandardOutputEncoding = Encoding.UTF8;
            psi.StandardErrorEncoding = Encoding.UTF8;
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            psi.WindowStyle = ProcessWindowStyle.Hidden;

            using (Process p = new Process())
            {
                p.StartInfo = psi;
                object bufferLock = new object();
                StringBuilder errBuffer = new StringBuilder();
                StringBuilder outBuffer = new StringBuilder();

                p.OutputDataReceived += (s, e) =>
                {
                    if (e.Data != null)
                    {
                        lock (bufferLock)
                        {
                            outBuffer.AppendLine(e.Data);
                        }
                        string line = e.Data.Trim();
                        if (line.Length > 0 && !line.StartsWith("["))
                        {
                            string shortLine = line.Length > 60 ? line.Substring(0, 57) + "..." : line;
                            UpdateUI(null, shortLine, -1, ProgressBarStyle.Marquee);
                        }
                    }
                };

                p.ErrorDataReceived += (s, e) =>
                {
                    if (e.Data != null)
                    {
                        lock (bufferLock)
                        {
                            errBuffer.AppendLine(e.Data);
                        }
                        string line = e.Data.Trim();
                        if (line.Length > 0 && !line.StartsWith("["))
                        {
                            string shortLine = line.Length > 60 ? line.Substring(0, 57) + "..." : line;
                            UpdateUI(null, shortLine, -1, ProgressBarStyle.Marquee);
                        }
                    }
                };

                p.Start();
                p.BeginOutputReadLine();
                p.BeginErrorReadLine();

                // 15 minutes timeout for slow secondary laptops
                if (!p.WaitForExit(900000))
                {
                    try { p.Kill(); } catch { }
                    throw new Exception("Operation timed out (15 min): " + exe);
                }

                // Parameterless WaitForExit ensures async stdout/stderr callbacks finish flushing.
                p.WaitForExit();

                if (p.ExitCode != 0)
                {
                    string stderr;
                    string stdoutTail;
                    lock (bufferLock)
                    {
                        stderr = errBuffer.ToString().Trim();
                        stdoutTail = TailLines(outBuffer.ToString(), 20).Trim();
                    }

                    StringBuilder detail = new StringBuilder();
                    detail.Append("Process error (exit code ").Append(p.ExitCode).Append("):");
                    if (!string.IsNullOrEmpty(stderr))
                    {
                        detail.Append("\n").Append(stderr);
                    }
                    if (!string.IsNullOrEmpty(stdoutTail))
                    {
                        detail.Append("\n\nOutput tail:\n").Append(stdoutTail);
                    }
                    throw new Exception(detail.ToString());
                }
            }
        }

        private void UpdateUI(string status, string detail, int progress, ProgressBarStyle style)
        {
            if (this.IsDisposed) return;
            try
            {
                if (!this.IsHandleCreated) return;
                this.BeginInvoke((MethodInvoker)delegate
                {
                    if (this.IsDisposed) return;
                    if (status != null) lblStatus.Text = status;
                    if (detail != null) lblDetail.Text = detail;
                    if (progressBar.Style != style) progressBar.Style = style;
                    if (style == ProgressBarStyle.Continuous)
                    {
                        if (progress >= 0 && progress <= 100) progressBar.Value = progress;
                    }
                });
            }
            catch { }
        }
    }

    // ═════════════════════════════════════════════════════════════════════════
    // 3. SPLASH SCREEN FORM (Fast Startup & Asynchronous Readiness Poller)
    // ═════════════════════════════════════════════════════════════════════════
    public class SplashForm : Form
    {
        private Label lblTitle;
        private Label lblSubtitle;
        private Label lblStatus;
        private Label lblVersion;
        private ProgressBar progressBar;
        private PictureBox picIcon;
        private System.Windows.Forms.Timer pollTimer;
        private System.Windows.Forms.Timer closeTimer;
        private Process pythonProcess;
        private string baseDir;
        private string dataDir;
        private string[] launchArgs;
        private int checkCount = 0;
        private int isProbing = 0;
        private volatile bool readyDetected = false;
        private volatile bool isClosing = false;
        private const int MaxChecks = 150; // ~30 seconds max

        public SplashForm(string directory, Process proc, string[] args = null)
        {
            this.baseDir = directory;
            this.dataDir = AppInfo.GetDataDir(directory);
            this.pythonProcess = proc;
            this.launchArgs = args;
            InitUI();
        }

        private void InitUI()
        {
            this.Size = new Size(460, 240);
            this.FormBorderStyle = FormBorderStyle.None;
            this.StartPosition = FormStartPosition.CenterScreen;
            this.TopMost = true;
            this.ShowInTaskbar = true;
            this.BackColor = Color.FromArgb(13, 17, 23);

            this.SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint | ControlStyles.UserPaint, true);
            this.DoubleBuffered = true;

            this.Paint += (s, e) =>
            {
                Graphics g = e.Graphics;
                g.SmoothingMode = SmoothingMode.AntiAlias;

                using (LinearGradientBrush brush = new LinearGradientBrush(
                    new Rectangle(0, 0, this.Width, 80),
                    Color.FromArgb(40, 99, 102, 241),
                    Color.FromArgb(0, 13, 17, 23),
                    LinearGradientMode.Vertical))
                {
                    g.FillRectangle(brush, 0, 0, this.Width, 80);
                }

                using (Pen borderPen = new Pen(Color.FromArgb(99, 102, 241), 1.5f))
                {
                    g.DrawRectangle(borderPen, 0, 0, this.Width - 1, this.Height - 1);
                }
            };

            picIcon = new PictureBox();
            picIcon.Size = new Size(54, 54);
            picIcon.Location = new Point(28, 30);
            picIcon.SizeMode = PictureBoxSizeMode.Zoom;
            picIcon.BackColor = Color.Transparent;
            IconHelper.ApplyAppIcon(this, picIcon, baseDir);
            this.Controls.Add(picIcon);

            lblTitle = new Label();
            lblTitle.Text = "G-Toolbox";
            lblTitle.Font = new Font("Segoe UI", 19, FontStyle.Bold);
            lblTitle.ForeColor = Color.White;
            lblTitle.Location = new Point(94, 28);
            lblTitle.AutoSize = true;
            this.Controls.Add(lblTitle);

            lblSubtitle = new Label();
            lblSubtitle.Text = "All-in-One Media & AI Studio";
            lblSubtitle.Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
            lblSubtitle.ForeColor = Color.FromArgb(148, 163, 184);
            lblSubtitle.Location = new Point(96, 62);
            lblSubtitle.AutoSize = true;
            this.Controls.Add(lblSubtitle);

            lblStatus = new Label();
            lblStatus.Text = "Starting AI and media engines...";
            lblStatus.Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
            lblStatus.ForeColor = Color.FromArgb(203, 213, 225);
            lblStatus.Location = new Point(30, 120);
            lblStatus.Size = new Size(400, 24);
            this.Controls.Add(lblStatus);

            progressBar = new ProgressBar();
            progressBar.Style = ProgressBarStyle.Marquee;
            progressBar.MarqueeAnimationSpeed = 25;
            progressBar.Location = new Point(30, 150);
            progressBar.Size = new Size(400, 7);
            this.Controls.Add(progressBar);

            lblVersion = new Label();
            lblVersion.Text = (AppInfo.Label + " Desktop • Please wait...").Trim();
            lblVersion.Font = new Font("Segoe UI", 8.5f, FontStyle.Regular);
            lblVersion.ForeColor = Color.FromArgb(100, 116, 139);
            lblVersion.Location = new Point(30, 175);
            lblVersion.AutoSize = true;
            this.Controls.Add(lblVersion);

            pollTimer = new System.Windows.Forms.Timer();
            pollTimer.Interval = 250;
            pollTimer.Tick += PollTimer_Tick;
            pollTimer.Start();
        }

        private void ProbePortsInBackground()
        {
            try
            {
                for (int port = 8000; port <= 8019; port++)
                {
                    if (isClosing || readyDetected) return;
                    try
                    {
                        HttpWebRequest req = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + port + "/check-update");
                        req.Proxy = null;
                        req.Timeout = 200;
                        req.ReadWriteTimeout = 200;
                        req.Method = "GET";
                        using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                        {
                            if (resp.StatusCode == HttpStatusCode.OK)
                            {
                                readyDetected = true;
                                return;
                            }
                        }
                    }
                    catch { }
                }
            }
            finally
            {
                Interlocked.Exchange(ref isProbing, 0);
            }
        }

        private void PollTimer_Tick(object sender, EventArgs e)
        {
            if (isClosing) return;
            checkCount++;

            if (pythonProcess != null && pythonProcess.HasExited)
            {
                pollTimer.Stop();
                string details = "";
                string errFile = Path.Combine(dataDir, "desktop_error.log");
                if (File.Exists(errFile))
                {
                    try { details = "\n\nError Details:\n" + File.ReadAllText(errFile).Trim(); } catch { }
                }
                if (string.IsNullOrEmpty(details))
                {
                    string logFile = Path.Combine(dataDir, "desktop.log");
                    if (File.Exists(logFile))
                    {
                        try
                        {
                            string[] lines = File.ReadAllLines(logFile);
                            int take = Math.Min(lines.Length, 12);
                            string[] tail = new string[take];
                            Array.Copy(lines, lines.Length - take, tail, 0, take);
                            details = "\n\nLog Output:\n" + string.Join("\n", tail).Trim();
                        }
                        catch { }
                    }
                }

                bool isPolicyBlocked = details.Contains("4551") || details.Contains("c10.dll") || details.ToLower().Contains("application control") || details.ToLower().Contains("uygulama denetimi");
                if (isPolicyBlocked && !SecurityHelper.IsAdministrator())
                {
                    DialogResult dr = MessageBox.Show("G-Toolbox was blocked by Windows Application Control policies (Smart App Control / c10.dll).\n\nWould you like to restart G-Toolbox as Administrator to resolve this?" + details, "G-Toolbox Security Policy Block", MessageBoxButtons.YesNo, MessageBoxIcon.Warning);
                    if (dr == DialogResult.Yes)
                    {
                        Program.ReleaseSingleInstanceMutex();
                        SecurityHelper.RestartAsAdministrator(launchArgs);
                    }
                }
                else
                {
                    MessageBox.Show("G-Toolbox closed unexpectedly." + (string.IsNullOrEmpty(details) ? " Please check requirements or run as Administrator." : details), "G-Toolbox Error", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                }

                this.Close();
                return;
            }

            string readyFile = Path.Combine(dataDir, ".gtoolbox_ready");
            bool isReady = readyDetected;
            if (!isReady && File.Exists(readyFile))
            {
                try { File.Delete(readyFile); } catch { }
                isReady = true;
            }

            if (!isReady && checkCount > 4 && Interlocked.CompareExchange(ref isProbing, 1, 0) == 0)
            {
                Task.Run((Action)ProbePortsInBackground);
            }

            if (isReady)
            {
                lblStatus.Text = "Loading interface...";
                pollTimer.Stop();

                closeTimer = new System.Windows.Forms.Timer();
                closeTimer.Interval = 750;
                closeTimer.Tick += (s, ev) =>
                {
                    closeTimer.Stop();
                    closeTimer.Dispose();
                    closeTimer = null;
                    this.Close();
                };
                closeTimer.Start();
                return;
            }

            if (checkCount >= MaxChecks)
            {
                pollTimer.Stop();
                this.Close();
            }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            isClosing = true;
            if (pollTimer != null)
            {
                pollTimer.Stop();
                pollTimer.Dispose();
                pollTimer = null;
            }
            if (closeTimer != null)
            {
                closeTimer.Stop();
                closeTimer.Dispose();
                closeTimer = null;
            }
            base.OnFormClosing(e);
        }
    }

    // ═════════════════════════════════════════════════════════════════════════
    // 4. MAIN PROGRAM ENTRY & RUNTIME DETECTOR
    // ═════════════════════════════════════════════════════════════════════════
    static class Program
    {
        private static readonly object _mutexLock = new object();
        private static Mutex _singleInstanceMutex;
        private static bool _ownsSingleInstanceMutex;

        internal static void ReleaseSingleInstanceMutex()
        {
            lock (_mutexLock)
            {
                if (_singleInstanceMutex != null)
                {
                    if (_ownsSingleInstanceMutex)
                    {
                        try { _singleInstanceMutex.ReleaseMutex(); } catch { }
                        _ownsSingleInstanceMutex = false;
                    }
                    try { _singleInstanceMutex.Dispose(); } catch { }
                    _singleInstanceMutex = null;
                }
            }
        }

        [STAThread]
        static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string mutexId = SecurityHelper.Sha256String(Path.GetFullPath(baseDir).TrimEnd('\\', '/').ToLowerInvariant()).Substring(0, 16);
            string mutexName = "Local\\GToolboxLauncher_" + mutexId;

            bool createdNew;
            Mutex singleInstanceMutex = new Mutex(true, mutexName, out createdNew);
            bool ownsMutex = createdNew;
            if (!ownsMutex)
            {
                try
                {
                    ownsMutex = singleInstanceMutex.WaitOne(2500);
                }
                catch (AbandonedMutexException)
                {
                    ownsMutex = true;
                }
            }

            if (!ownsMutex)
            {
                singleInstanceMutex.Dispose();
                MessageBox.Show("G-Toolbox is already starting or running from this folder.", "G-Toolbox", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }

            lock (_mutexLock)
            {
                _singleInstanceMutex = singleInstanceMutex;
                _ownsSingleInstanceMutex = true;
            }

            try
            {
                try
                {
                    string dataDir = AppInfo.GetDataDir(baseDir);
                    string script = Path.Combine(baseDir, "desktop_app.py");

                    // Clean any leftover ready flag and old crash log
                    string readyFile = Path.Combine(dataDir, ".gtoolbox_ready");
                    if (File.Exists(readyFile))
                    {
                        try { File.Delete(readyFile); } catch { }
                    }
                    string oldErr = Path.Combine(dataDir, "desktop_error.log");
                    if (File.Exists(oldErr))
                    {
                        try { File.Delete(oldErr); } catch { }
                    }

                    if (!File.Exists(script))
                    {
                        MessageBox.Show("desktop_app.py was not found:\n" + script, "G-Toolbox Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                        return;
                    }

                    // Check for valid Python environment
                    string pythonExe = DetectWorkingPython(baseDir);

                    // No blanket elevation: the VC++ installer requests UAC consent on its own.

                    // If no working environment is found, launch Setup Wizard!
                    if (string.IsNullOrEmpty(pythonExe))
                    {
                        using (SetupForm setup = new SetupForm(baseDir, args))
                        {
                            if (setup.ShowDialog() != DialogResult.OK)
                            {
                                // User cancelled setup
                                return;
                            }
                        }

                        // Re-detect python after setup
                        pythonExe = DetectWorkingPython(baseDir);
                        if (string.IsNullOrEmpty(pythonExe))
                        {
                            MessageBox.Show("Portable Python runtime could not be installed.", "G-Toolbox Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                            return;
                        }
                    }

                    // Parse and validate CLI flags
                    bool webMode = false;
                    bool lanMode = false;
                    bool noBrowser = false;
                    int webPort = 8000;

                    for (int i = 0; i < args.Length; i++)
                    {
                        string arg = args[i];
                        if (arg == "--web" || arg == "-w")
                        {
                            webMode = true;
                        }
                        else if (arg == "--lan")
                        {
                            lanMode = true;
                        }
                        else if (arg == "--no-browser")
                        {
                            noBrowser = true;
                        }
                        else if (arg == "--port" && i + 1 < args.Length)
                        {
                            int parsed;
                            if (int.TryParse(args[i + 1], out parsed) && parsed >= 1 && parsed <= 65535)
                            {
                                webPort = parsed;
                            }
                            i++;
                        }
                        else if (arg.StartsWith("--port=", StringComparison.Ordinal))
                        {
                            int parsed;
                            if (int.TryParse(arg.Substring("--port=".Length), out parsed) && parsed >= 1 && parsed <= 65535)
                            {
                                webPort = parsed;
                            }
                        }
                    }

                    List<string> childArgs = new List<string>();
                    ProcessStartInfo psi = new ProcessStartInfo();
                    psi.FileName = pythonExe;
                    psi.WorkingDirectory = baseDir;
                    psi.UseShellExecute = false;
                    psi.EnvironmentVariables["PYTHONUTF8"] = "1";

                    if (webMode)
                    {
                        // Loopback only unless --lan is passed; keep console visible so web mode is controllable.
                        childArgs.Add(Path.Combine(baseDir, "main.py"));
                        childArgs.Add("--port");
                        childArgs.Add(webPort.ToString());
                        if (lanMode) childArgs.Add("--lan");
                        if (noBrowser) childArgs.Add("--no-browser");
                        psi.CreateNoWindow = false;
                        psi.WindowStyle = ProcessWindowStyle.Normal;
                    }
                    else
                    {
                        childArgs.Add(script);
                        if (lanMode) childArgs.Add("--lan");
                        if (noBrowser) childArgs.Add("--no-browser");
                        psi.CreateNoWindow = true;
                        psi.WindowStyle = ProcessWindowStyle.Hidden;
                    }
                    psi.Arguments = SecurityHelper.JoinWindowsArgs(childArgs);

                    using (Process pythonProc = Process.Start(psi))
                    {
                        if (pythonProc == null)
                        {
                            MessageBox.Show("G-Toolbox could not be started. Check Python runtime environment.", "G-Toolbox", MessageBoxButtons.OK, MessageBoxIcon.Error);
                            return;
                        }

                        if (!webMode)
                        {
                            RegisterStartMenuShortcut(baseDir);

                            using (SplashForm splash = new SplashForm(baseDir, pythonProc, args))
                            {
                                Application.Run(splash);
                            }
                        }
                    }
                }
                catch (Exception ex)
                {
                    MessageBox.Show("Startup error: " + ex.Message, "G-Toolbox", MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
            }
            finally
            {
                ReleaseSingleInstanceMutex();
            }
        }

        private static string DetectWorkingPython(string baseDir)
        {
            // 1. Check embedded portable runtime
            string runtimePython = Path.Combine(baseDir, "runtime", "python.exe");
            if (File.Exists(runtimePython) && IsPythonReady(runtimePython))
            {
                return runtimePython;
            }

            // 2. Check virtual environment
            string venvPython = Path.Combine(baseDir, "venv", "Scripts", "python.exe");
            if (File.Exists(venvPython) && IsPythonReady(venvPython))
            {
                return venvPython;
            }

            // 3. Check system PATH python
            if (IsPythonReady("python.exe"))
            {
                return "python.exe";
            }

            return null;
        }

        private static bool IsPythonReady(string pyPath)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = pyPath;
                psi.Arguments = "-c \"import uvicorn, fastapi, webview\"";
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.WindowStyle = ProcessWindowStyle.Hidden;
                psi.EnvironmentVariables["PYTHONUTF8"] = "1";

                using (Process p = Process.Start(psi))
                {
                    if (p == null) return false;
                    if (!p.WaitForExit(20000))
                    {
                        try { p.Kill(); } catch { }
                        return false;
                    }
                    return p.ExitCode == 0;
                }
            }
            catch
            {
                return false;
            }
        }

        private static void RegisterStartMenuShortcut(string baseDir)
        {
            object shell = null;
            object shortcut = null;
            try
            {
                string programsFolder = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
                if (string.IsNullOrEmpty(programsFolder) || !Directory.Exists(programsFolder)) return;

                string shortcutPath = Path.Combine(programsFolder, "G-Toolbox.lnk");
                string exePath = Path.Combine(baseDir, "G-Toolbox.exe");
                if (!File.Exists(exePath)) exePath = Application.ExecutablePath;

                Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) return;

                shell = Activator.CreateInstance(shellType);
                shortcut = shellType.InvokeMember("CreateShortcut",
                    System.Reflection.BindingFlags.InvokeMethod, null, shell, new object[] { shortcutPath });

                if (shortcut != null)
                {
                    Type scType = shortcut.GetType();
                    scType.InvokeMember("TargetPath", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { exePath });
                    scType.InvokeMember("WorkingDirectory", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { baseDir });
                    scType.InvokeMember("Description", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { "G-Toolbox — All-in-One Media & AI Studio" });

                    string ico = Path.Combine(baseDir, "static", "favicon.ico");
                    if (File.Exists(ico))
                    {
                        scType.InvokeMember("IconLocation", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { ico + ",0" });
                    }

                    scType.InvokeMember("Save", System.Reflection.BindingFlags.InvokeMethod, null, shortcut, null);
                }

                try
                {
                    using (Microsoft.Win32.RegistryKey key = Microsoft.Win32.Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\App Paths\G-Toolbox.exe"))
                    {
                        if (key != null)
                        {
                            key.SetValue("", exePath);
                            key.SetValue("Path", baseDir);
                        }
                    }
                }
                catch { }
            }
            catch { }
            finally
            {
                if (shortcut != null)
                {
                    try { Marshal.ReleaseComObject(shortcut); } catch { }
                }
                if (shell != null)
                {
                    try { Marshal.ReleaseComObject(shell); } catch { }
                }
            }
        }
    }
}
