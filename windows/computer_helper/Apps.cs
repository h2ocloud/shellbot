// Which program a window belongs to, what kind of program it is, and how one is brought forward.
// An app's id is its program's file name in lower case ("notepad.exe"); a few parts of Windows get an id of their own.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace ShellBotComputer
{
    sealed class AppInfo { internal string Name = "", Id = ""; internal int Pid; internal IntPtr Window; internal bool Active; }

    static class Apps
    {
        internal static readonly Regex IdPattern = new Regex("^[A-Za-z0-9._-]{1,255}$");
        internal const string ShellBot = "shellbot", Helper = "shellbot-computer", RunBox = "windows-run", Taskbar = "windows-taskbar";

        // -- kinds ------------------------------------------------------------------------------------
        /// No live action touches these: where passwords, permissions and ShellBot's own decisions live, other machines, and VPN clients.
        static readonly HashSet<string> Blocked = Set(
            ShellBot, Helper,
            "systemsettings.exe", "control.exe", "regedit.exe", "mmc.exe", "sechealthui.exe", "securityhealthui.exe", "securityhealthsystray.exe",
            "credentialuibroker.exe", "credwiz.exe", "consent.exe", "lockapp.exe", "logonui.exe", "useraccountcontrolsettings.exe", "gamebar.exe",
            "1password.exe", "bitwarden.exe", "lastpass.exe", "dashlane.exe", "keepass.exe", "keepassxc.exe", "nordpass.exe", "enpass.exe", "protonpass.exe", "roboform.exe",
            // remote desktop: a step there acts on another machine
            "mstsc.exe", "msrdc.exe", "msrdcw.exe", "windows365.exe", "teamviewer.exe", "anydesk.exe", "vncviewer.exe", "tvnviewer.exe", "parsecd.exe", "rustdesk.exe",
            "strwinclt.exe", "splashtop.exe", "stardesk.exe", "todesk.exe", "sunloginclient.exe", "awesun.exe", "ultraviewer_desktop.exe", "remoting_desktop.exe", "quickassist.exe", "msra.exe",
            // VPN and network clients
            "vpnui.exe", "csc_ui.exe", "pangpa.exe", "forticlient.exe", "openvpn-gui.exe", "openvpnconnect.exe", "wireguard.exe", "tailscale-ipn.exe", "nordvpn.exe",
            "expressvpn.exe", "expressvpnapp.exe", "pia-client.exe", "protonvpn.client.exe", "protonvpn.exe", "surfshark.exe", "zsatray.exe", "f5fpclientw.exe", "trgui.exe",
            "pulse.exe", "ivantisecureaccess.exe", "cloudflare_warp.exe");
        static readonly string[] BlockedStart = { "teamviewer", "anydesk", "1password", "splashtop", "fortivpn" };

        static readonly HashSet<string> Communication = Set("outlook.exe", "olk.exe", "hxoutlook.exe", "hxmail.exe", "thunderbird.exe", "mailspring.exe", "slack.exe", "line.exe", "telegram.exe",
            "whatsapp.exe", "whatsapp.root.exe", "teams.exe", "ms-teams.exe", "msteams.exe", "discord.exe", "discordptb.exe", "discordcanary.exe", "zoom.exe", "signal.exe", "messenger.exe",
            "wechat.exe", "weixin.exe", "qq.exe", "skype.exe", "kakaotalk.exe", "viber.exe", "webex.exe", "ciscocollabhost.exe", "phoneexperiencehost.exe", "element.exe");
        internal static readonly HashSet<string> Browsers = Set("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe", "dia.exe", "zen.exe", "librewolf.exe",
            "waterfox.exe", "floorp.exe", "iexplore.exe", "chromium.exe", "thorium.exe", "comet.exe", "atlas.exe", "duckduckgo.exe", "browser.exe", "whale.exe", "helium.exe", "tor.exe", "maxthon.exe");
        static readonly HashSet<string> Finance = Set("paypal.exe", "quicken.exe", "qw.exe", "qbw.exe", "qbw32.exe", "ledger live.exe", "ledger-live.exe", "exodus.exe", "electrum.exe",
            "terminal64.exe", "tws.exe", "thinkorswim.exe", "bitcoin-qt.exe", "trezor-suite.exe", "binance.exe");
        /// Programs that run commands or other agents, and Windows' own launchers and questions: every step there asks.
        static readonly HashSet<string> PowerTools = Set("cmd.exe", "powershell.exe", "powershell_ise.exe", "pwsh.exe", "windowsterminal.exe", "wt.exe", "conhost.exe", "openconsole.exe", "wsl.exe",
            "bash.exe", "mintty.exe", "git-bash.exe", "git-gui.exe", "wezterm-gui.exe", "alacritty.exe", "hyper.exe", "tabby.exe", "warp.exe", "putty.exe", "kitty.exe", "mobaxterm.exe", "termius.exe",
            "securecrt.exe", "xshell.exe", "winscp.exe", "code.exe", "code-insiders.exe", "vscodium.exe", "cursor.exe", "windsurf.exe", "zed.exe", "kiro.exe", "trae.exe", "devenv.exe", "idea64.exe",
            "pycharm64.exe", "webstorm64.exe", "phpstorm64.exe", "goland64.exe", "rider64.exe", "clion64.exe", "rubymine64.exe", "rustrover64.exe", "datagrip64.exe", "studio64.exe", "eclipse.exe",
            "autohotkey.exe", "autohotkey64.exe", "autohotkeyux.exe", "taskmgr.exe", "procexp64.exe", "mshta.exe", "wscript.exe", "cscript.exe", "rundll32.exe", "msiexec.exe", "openwith.exe", "pickerhost.exe",
            "searchhost.exe", "searchapp.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "powertoys.powerlauncher.exe", "powertoys.settings.exe", "microsoft.cmdpal.ui.exe", "wox.exe",
            "flow.launcher.exe", "listary.exe", "raycast.exe", "claude.exe", "chatgpt.exe", "codex.exe", "perplexity.exe", "antigravity.exe", "copilot.exe", "ollama-app.exe", "lm-studio.exe",
            "dbeaver.exe", "ssms.exe", "mysqlworkbench.exe", "tableplus.exe", "heidisql.exe", "pgadmin4.exe", "sqldeveloper64w.exe", "azuredatastudio.exe", RunBox);
        static HashSet<string> Set(params string[] a) { return new HashSet<string>(a.Select(MakeId)); }

        /// Browsers whose page buttons were read on a real PC (tests_computer_win_live.py): only there does "don't ask each step" go by the names in a page.
        static readonly HashSet<string> Measured = Set("chrome.exe");
        internal static bool PageNamesMeasured(string id) { return Measured.Contains(id); }

        internal static bool IsBlocked(string id)
        { return string.IsNullOrEmpty(id) || Blocked.Contains(id) || BlockedStart.Any(id.StartsWith); }

        internal static Category Kind(string id)
        {
            if (string.IsNullOrEmpty(id)) return Category.General;
            if (Communication.Contains(id)) return Category.Communication;
            if (Browsers.Contains(id)) return Category.Browser;
            if (id == "explorer.exe") return Category.FileManager;
            if (Finance.Contains(id)) return Category.Finance;
            if (PowerTools.Contains(id)) return Category.PowerTool;
            return WebOpeners().Contains(id) ? Category.Browser : Category.General;
        }

        // Programs that say they are a web browser: one no list names still asks like any browser.
        static HashSet<string> openers; static DateTime openersAt;
        static HashSet<string> WebOpeners()
        {
            lock (Measured)
            {
                if (openers != null && (DateTime.UtcNow - openersAt).TotalSeconds < 60) return openers;
                var found = new HashSet<string>();
                foreach (var hive in new[] { Registry.LocalMachine, Registry.CurrentUser })
                    try
                    {
                        using (var k = hive.OpenSubKey(@"SOFTWARE\Clients\StartMenuInternet"))
                            foreach (var n in k == null ? new string[0] : k.GetSubKeyNames())
                                using (var c = k.OpenSubKey(n + @"\shell\open\command"))
                                { string exe = ExeOf(c == null ? null : c.GetValue(null) as string); if (exe != null) found.Add(MakeId(Path.GetFileName(exe))); }
                    }
                    catch (Exception) { }
                openers = found; openersAt = DateTime.UtcNow;
                return found;
            }
        }
        static string ExeOf(string command)
        {
            var m = Regex.Match(command ?? "", "^\\s*(?:\"([^\"]+?\\.exe)\"|(.+?\\.exe))", RegexOptions.IgnoreCase);
            return !m.Success ? null : m.Groups[1].Success ? m.Groups[1].Value : m.Groups[2].Value;
        }

        /// A program that is a web page inside (Electron, CEF, NW.js), by the files beside it.
        static readonly Dictionary<string, bool> webApps = new Dictionary<string, bool>(StringComparer.OrdinalIgnoreCase);
        internal static bool IsWebApp(int pid)
        {
            string exe = Procs.ImagePath(pid);
            if (exe == null) return false;
            lock (webApps)
            {
                bool v;
                if (webApps.TryGetValue(exe, out v)) return v;
                try
                {
                    string d = Path.GetDirectoryName(exe);
                    v = !Browsers.Contains(MakeId(Path.GetFileName(exe))) && (File.Exists(d + @"\resources\app.asar") || Directory.Exists(d + @"\resources\app")
                        || File.Exists(d + @"\libcef.dll") || File.Exists(d + @"\nw.dll"));
                }
                catch (Exception) { v = false; }
                return webApps[exe] = v;
            }
        }

        // -- ids --------------------------------------------------------------------------------------
        /// The file name in lower case; a blank becomes "-", any other letter outside the id alphabet "_uXXXX".
        internal static string MakeId(string file)
        {
            var sb = new StringBuilder();
            foreach (char c in (file ?? "").ToLowerInvariant())
                if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-') sb.Append(c);
                else if (c == ' ') sb.Append('-');
                else sb.Append("_u").Append(((int)c).ToString("x4"));
            return sb.Length > 255 ? sb.ToString(0, 255) : sb.ToString();
        }

        internal static string IdOfPid(int pid)
        {
            if (pid == Process.GetCurrentProcess().Id) return Helper;
            if (Procs.IsShellBot(pid)) return ShellBot;
            string p = Procs.ImagePath(pid);
            return p == null ? "" : MakeId(Path.GetFileName(p));
        }

        /// The process a top-level window really shows: a Store app's window is a frame around the app's own.
        internal static int PidOfWindow(IntPtr root)
        {
            int pid = Native.PidOf(root), inner = 0;
            if (Native.ClassOf(root) != "ApplicationFrameWindow") return pid;
            Native.EnumChildWindows(root, (h, l) =>
            {
                int p = Native.PidOf(h);
                if (p != pid && Native.ClassOf(h) == "Windows.UI.Core.CoreWindow") { inner = p; return false; }
                return true;
            }, IntPtr.Zero);
            return inner != 0 ? inner : pid;
        }

        internal static string IdOfWindow(IntPtr h)
        {
            if (h == IntPtr.Zero) return "";
            IntPtr root = Native.GetAncestor(h, Native.GA_ROOT);
            if (root == IntPtr.Zero) root = h;
            string cls = Native.ClassOf(root);
            if (cls == "ConsoleWindowClass" || cls == "PseudoConsoleWindow") return "conhost.exe";
            string id = IdOfPid(PidOfWindow(root));
            if (id == "explorer.exe")
            {
                if (cls == "Shell_TrayWnd" || cls == "Shell_SecondaryTrayWnd" || cls == "NotifyIconOverflowWindow" || cls == "TopLevelWindowForOverflowXamlIsland") return Taskbar;
                // Explorer's own Run window has no owner that is a folder window
                if (cls == "#32770" && Native.GetWindow(root, Native.GW_OWNER) != IntPtr.Zero && Native.ClassOf(Native.GetWindow(root, Native.GW_OWNER)) != "CabinetWClass") return RunBox;
            }
            return id;
        }

        static readonly Dictionary<string, string> names = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        internal static string NameOfPid(int pid)
        {
            string p = Procs.ImagePath(pid);
            return p == null ? "" : NameOfFile(p);
        }
        static string NameOfFile(string p)
        {
            lock (names)
            {
                string n;
                if (names.TryGetValue(p, out n)) return n;
                try { n = (FileVersionInfo.GetVersionInfo(p).FileDescription ?? "").Trim(); } catch (Exception) { n = ""; }
                if (n.Length == 0) n = Path.GetFileNameWithoutExtension(p);
                return names[p] = n;
            }
        }

        /// The windows a person can switch to, front to back.
        internal static List<AppInfo> Windows()
        {
            var list = new List<AppInfo>();
            IntPtr front = Native.GetForegroundWindow();
            Native.EnumWindows((h, l) =>
            {
                if (!Native.IsWindowVisible(h) || Native.Cloaked(h)) return true;
                int ex = Native.GetWindowLong(h, Native.GWL_EXSTYLE);
                if ((ex & Native.WS_EX_TOOLWINDOW) != 0 || Native.TitleOf(h).Length == 0) return true;
                string cls = Native.ClassOf(h);
                if (cls == "Progman" || cls == "WorkerW" || cls == "Shell_TrayWnd") return true;
                string id = IdOfWindow(h);
                if (id.Length == 0 || id == Helper) return true;
                int pid = PidOfWindow(h);
                list.Add(new AppInfo { Id = id, Name = id == ShellBot ? "ShellBot" : NameOfPid(pid), Pid = pid, Window = h, Active = h == front });
                return true;
            }, IntPtr.Zero);
            return list;
        }

        /// One row per program that has a window.
        internal static List<AppInfo> Running()
        {
            return Windows().GroupBy(a => a.Id).Select(g => g.FirstOrDefault(a => a.Active) ?? g.First()).ToList();
        }

        // -- installed programs ------------------------------------------------------------------------
        /// What to start for an id: a running program's file, App Paths, a Start menu entry, a Store app's alias or a Windows program. Null: not found.
        internal static string Locate(string id)
        {
            foreach (var hive in new[] { Registry.CurrentUser, Registry.LocalMachine })
                try
                {
                    using (var k = hive.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"))
                        foreach (var n in k == null ? new string[0] : k.GetSubKeyNames())
                            if (MakeId(n) == id)
                                using (var c = k.OpenSubKey(n))
                                { string v = ((c.GetValue(null) as string) ?? "").Trim('"', ' '); if (File.Exists(v)) return v; }
                }
                catch (Exception) { }
            string link = StartMenu().Where(l => l.Key == id).Select(l => l.Value).FirstOrDefault();
            if (link != null) return link;
            var folders = new[] { Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) + @"\Microsoft\WindowsApps",
                Environment.GetFolderPath(Environment.SpecialFolder.System), Environment.GetFolderPath(Environment.SpecialFolder.Windows) };
            return folders.Select(d => d + "\\" + id).FirstOrDefault(File.Exists);
        }

        static List<KeyValuePair<string, string>> menu; static DateTime menuAt;
        static List<KeyValuePair<string, string>> StartMenu()
        {
            lock (names)
            {
                if (menu != null && (DateTime.UtcNow - menuAt).TotalMinutes < 5) return menu;
                var found = new List<KeyValuePair<string, string>>();
                try
                {
                    dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
                    foreach (var root in new[] { Environment.SpecialFolder.StartMenu, Environment.SpecialFolder.CommonStartMenu })
                        foreach (var f in Directory.EnumerateFiles(Environment.GetFolderPath(root), "*.lnk", SearchOption.AllDirectories))
                            try
                            {
                                dynamic s = shell.CreateShortcut(f);
                                string target = (string)s.TargetPath;
                                // an entry with arguments does more than open its program
                                if (target.EndsWith(".exe", StringComparison.OrdinalIgnoreCase) && string.IsNullOrWhiteSpace((string)s.Arguments))
                                    found.Add(new KeyValuePair<string, string>(MakeId(Path.GetFileName(target)), f));
                            }
                            catch (Exception) { }
                }
                catch (Exception) { }
                menu = found; menuAt = DateTime.UtcNow;
                return found;
            }
        }

        /// The name shown in the request window; null: this PC has no such program.
        internal static string NameOf(string id)
        {
            if (id == Taskbar) return "Taskbar";
            if (id == RunBox) return "Run";
            var r = Running().FirstOrDefault(a => a.Id == id);
            if (r != null) return r.Name;
            string p = Locate(id);
            if (p == null) return null;
            return p.EndsWith(".lnk", StringComparison.OrdinalIgnoreCase) ? Path.GetFileNameWithoutExtension(p) : new FileInfo(p).Length == 0 ? id : NameOfFile(p);
        }
    }
}
