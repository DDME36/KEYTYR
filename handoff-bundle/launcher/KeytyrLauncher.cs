// KEYTYR.exe - opens KEYTYR in its own window on this computer (made by Zentyr).
// Starts the local app server (serve-viewer.py) hidden when it is not already running, opens the studio in a Microsoft
// Edge app window with its own profile (settings kept apart from the user's normal browser), and stops the server it
// started once that window is closed. Build: launcher\build.cmd (the C# compiler that ships with Windows, no downloads).
// shortcut: runs from this project folder with its Python; a download-and-install build for other people still needs
// a packager (Electron / Tauri) and a bundled Python - see tasks/MASTER-PLAN-LOG.md 2026-11-26.
using System;
using System.Diagnostics;
using System.IO;
using System.Management;
using System.Net.Sockets;
using System.Threading;
using System.Windows.Forms;

static class KeytyrLauncher
{
    const int Port = 8000;
    const string Page = "/handoff-bundle/hand-solver/studio-app.html";

    static bool ServerUp()
    {
        try { using (var c = new TcpClient()) { return c.ConnectAsync("127.0.0.1", Port).Wait(400) && c.Connected; } }
        catch { return false; }
    }

    static string FindPython(string bundle)
    {
        string venv = Path.GetFullPath(Path.Combine(bundle, @"..\.venv-audio\Scripts\python.exe"));
        if (File.Exists(venv)) return venv;
        foreach (string dir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
        {
            // WindowsApps\python.exe is the Microsoft Store stub on PCs without Python: it only opens the Store
            if (dir.IndexOf("WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0) continue;
            try { string p = Path.Combine(dir.Trim(), "python.exe"); if (File.Exists(p)) return p; } catch { }
        }
        return null;
    }

    static string FindBrowser()
    {
        string[] places = {
            Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86) + @"\Microsoft\Edge\Application\msedge.exe",
            Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles) + @"\Microsoft\Edge\Application\msedge.exe",
            Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles) + @"\Google\Chrome\Application\chrome.exe",
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) + @"\Google\Chrome\Application\chrome.exe",
        };
        foreach (string p in places) if (File.Exists(p)) return p;
        return null;
    }

    // browser processes still running on the KEYTYR profile (the first process may hand its window to an existing one)
    static int ProfileProcesses(string profile)
    {
        try
        {
            string needle = profile.Replace(@"\", @"\\").Replace("'", "''");
            using (var q = new ManagementObjectSearcher(
                "SELECT ProcessId FROM Win32_Process WHERE (Name='msedge.exe' OR Name='chrome.exe') AND CommandLine LIKE '%" + needle + "%'"))
            using (var found = q.Get()) return found.Count;
        }
        catch { return 0; }
    }

    static void Fail(string thai, string english)
    {
        MessageBox.Show(thai + "\n\n" + english, "KEYTYR", MessageBoxButtons.OK, MessageBoxIcon.Warning);
    }

    [STAThread]
    static int Main()
    {
        string bundle = AppDomain.CurrentDomain.BaseDirectory;          // KEYTYR.exe sits in handoff-bundle\
        string server = Path.Combine(bundle, "serve-viewer.py");
        if (!File.Exists(server))
        {
            Fail("ไม่พบไฟล์ของแอพ ให้วาง KEYTYR.exe ไว้ในโฟลเดอร์ handoff-bundle", "App files not found: keep KEYTYR.exe in the handoff-bundle folder.");
            return 1;
        }

        Process started = null;
        if (!ServerUp())
        {
            string python = FindPython(bundle);
            if (python == null)
            {
                Fail("ไม่พบ Python ติดตั้ง Python จาก python.org ก่อน", "Python was not found. Install Python from python.org first.");
                return 1;
            }
            var info = new ProcessStartInfo(python, "\"" + server + "\" --no-browser")
            {
                WorkingDirectory = bundle, UseShellExecute = false, CreateNoWindow = true,
            };
            started = Process.Start(info);
            for (int i = 0; i < 100 && !ServerUp(); i++)
            {
                if (started.HasExited) break;
                Thread.Sleep(200);
            }
            if (!ServerUp())
            {
                try { if (!started.HasExited) started.Kill(); } catch { }
                Fail("เปิดเซิร์ฟเวอร์ของแอพไม่ได้ (พอร์ต 8000)", "The app server did not start (port 8000).");
                return 1;
            }
        }

        string url = "http://127.0.0.1:" + Port + Page;
        string browser = FindBrowser();
        if (browser == null)
        {
            Process.Start(url);    // no Edge / Chrome: the default browser, and the server keeps running
            return 0;
        }
        string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"KEYTYR\browser");
        Directory.CreateDirectory(profile);
        var app = Process.Start(browser, "--app=\"" + url + "\" --user-data-dir=\"" + profile + "\" --no-first-run --no-default-browser-check --start-maximized");
        if (started == null) return 0;                                  // someone else's server: leave it running

        app.WaitForExit();
        Thread.Sleep(1500);
        while (ProfileProcesses(profile) > 0) Thread.Sleep(2000);       // the KEYTYR window is still open
        StopTree(started);
        return 0;
    }

    // the server and anything it started (a hand build in progress)
    static void StopTree(Process p)
    {
        try
        {
            if (p.HasExited) return;
            var kill = Process.Start(new ProcessStartInfo("taskkill", "/PID " + p.Id + " /T /F") { UseShellExecute = false, CreateNoWindow = true });
            kill.WaitForExit(5000);
        }
        catch { }
    }
}
