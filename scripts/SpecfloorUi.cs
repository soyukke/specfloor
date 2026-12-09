using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Management;
using System.Net;
using System.Net.Sockets;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

public sealed class SpecfloorUi {
    const string Policy = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
    const string Report = "specfloor-report.html";
    const string ResultJson = "specfloor-result.json";
    static readonly HashSet<string> IgnoredProcesses = new HashSet<string>(StringComparer.OrdinalIgnoreCase) {
        "explorer", "msedge", "chrome", "firefox", "opera", "brave", "powershell", "pwsh", "cmd",
        "windowsterminal", "conhost", "steam", "steamwebhelper", "specfloor", "specfloor ui",
        "applicationframehost", "textinputhost", "systemsettings", "taskmgr", "code", "devenv",
        "discord", "slack", "notepad", "searchhost", "shellexperiencehost", "startmenuexperiencehost",
        "lockapp", "nvidia overlay", "obs64"
    };
    readonly string scripts;
    readonly string workspace;
    readonly string prefix = "/" + Guid.NewGuid().ToString("N") + "/";
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly TcpListener listener = new TcpListener(IPAddress.Loopback, 0);
    readonly bool admin = new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator);
    readonly object diagLock = new object();
    readonly List<string> stderrLines = new List<string>();
    string authority, origin, output, progress, stop, selected, selectedTitle, error, errorCode, diagnostics;
    string hostSummary;
    object relaunchCandidate;
    string phase = "ready";
    int sequence, selectedPid;
    bool closing, visited, picking, timedOut, needsFps;
    DateTime opened, heartbeat, deadline, stopDeadline, nextEdgeCheck;
    bool observedEdgeWindow;
    Process edge, capture;
    string dialogResult;
    volatile bool dialogDone;

    SpecfloorUi(string scripts) {
        this.scripts = scripts;
        workspace = Path.Combine(Path.GetTempPath(), "specfloor-ui-" + Guid.NewGuid().ToString("N"));
    }

    public static void Run(string scripts) {
        new SpecfloorUi(scripts).Serve();
    }

    void Serve() {
        Directory.CreateDirectory(workspace);
        try {
            listener.Start(8);
            authority = "127.0.0.1:" + ((IPEndPoint)listener.LocalEndpoint).Port;
            origin = "http://" + authority;
            opened = heartbeat = DateTime.UtcNow;
            edge = OpenWindow(origin + prefix);
            while (!closing) {
                if (listener.Pending()) {
                    using (var client = listener.AcceptTcpClient()) {
                        client.ReceiveTimeout = 2000;
                        client.SendTimeout = 2000;
                        try { Respond(client.GetStream()); }
                        catch (IOException) {}
                        catch (SocketException) {}
                    }
                } else {
                    Thread.Sleep(40);
                }
                UpdateCapture();
                if (picking && dialogDone) {
                    picking = false;
                    if (dialogResult != null) {
                        selectedPid = 0;
                        selectedTitle = null;
                        Select(dialogResult);
                    }
                    heartbeat = DateTime.UtcNow;
                }
                var now = DateTime.UtcNow;
                if (edge != null && !observedEdgeWindow && now >= nextEdgeCheck) {
                    FindEdgeWindow();
                    nextEdgeCheck = now.AddSeconds(1);
                }
                var browserExited = observedEdgeWindow && edge.HasExited;
                if (!picking && (browserExited || now - heartbeat > TimeSpan.FromSeconds(visited ? 80 : 30)))
                    closing = true;
            }
        } finally {
            listener.Stop();
            if (capture != null) {
                Cancel();
                if (!capture.WaitForExit(25000)) Kill(capture);
                capture.Dispose();
            }
            if (edge != null) {
                if (!observedEdgeWindow) FindEdgeWindow();
                if (!edge.HasExited && edge.CloseMainWindow()) edge.WaitForExit(3500);
                Kill(edge);
                edge.Dispose();
            }
            for (int attempt = 0; attempt < 20; attempt++) {
                try { Directory.Delete(workspace, true); break; }
                catch (IOException) { Thread.Sleep(150); }
                catch (UnauthorizedAccessException) { Thread.Sleep(150); }
            }
        }
    }

    void FindEdgeWindow() {
        if (!edge.HasExited) {
            edge.Refresh();
            if (edge.MainWindowHandle != IntPtr.Zero) {
                observedEdgeWindow = true;
                return;
            }
        }
        var argument = "--app=" + origin + prefix;
        try {
            using (var query = new ManagementObjectSearcher(
                "SELECT ProcessId,CommandLine FROM Win32_Process WHERE Name='msedge.exe'"))
            using (var matches = query.Get()) {
                foreach (ManagementObject entry in matches) {
                    using (entry) {
                        var command = entry["CommandLine"] as string;
                        if (command == null || command.IndexOf(argument, StringComparison.Ordinal) < 0) continue;
                        var running = Process.GetProcessById(Convert.ToInt32(entry["ProcessId"]));
                        if (running.MainWindowHandle != IntPtr.Zero) {
                            edge.Dispose();
                            edge = running;
                            observedEdgeWindow = true;
                            return;
                        }
                        running.Dispose();
                    }
                }
            }
        } catch (ManagementException) {}
        catch (UnauthorizedAccessException) {}
        catch (ArgumentException) {}
        catch (InvalidOperationException) {}
    }

    Process OpenWindow(string url) {
        foreach (var root in new[] { Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                                    Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) }) {
            if (String.IsNullOrEmpty(root)) continue;
            var browser = Path.Combine(root, @"Microsoft\Edge\Application\msedge.exe");
            if (!File.Exists(browser)) continue;
            var profile = Path.Combine(workspace, "edge");
            var options = "--app=" + url + " --user-data-dir=" + Quote(profile) +
                " --no-first-run --disable-background-networking --disable-component-update --disable-sync" +
                " --disable-background-mode --disable-extensions --disable-breakpad --disable-domain-reliability" +
                " --no-default-browser-check --no-proxy-server";
            try {
                return Process.Start(new ProcessStartInfo(browser, options) { UseShellExecute = false });
            } catch (System.ComponentModel.Win32Exception) {}
        }
        using (Process.Start(new ProcessStartInfo(url) { UseShellExecute = true })) {}
        return null;
    }

    static string Quote(string value) {
        return "\"" + value + "\"";
    }

    static void Kill(Process process) {
        try {
            if (!process.HasExited) {
                process.Kill();
                process.WaitForExit(3000);
            }
        } catch (InvalidOperationException) {}
    }

    static void Send(Stream stream, int status, string type, byte[] payload, string extra = "") {
        string line = "HTTP/1.1 " + status + (status == 200 ? " OK" : " Rejected") + "\r\n";
        var headers = Encoding.ASCII.GetBytes(line + "Connection: close\r\nContent-Type: " + type +
            "\r\nContent-Length: " + payload.Length + "\r\nCache-Control: no-store\r\n" +
            "X-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n" + extra + "\r\n");
        stream.Write(headers, 0, headers.Length);
        stream.Write(payload, 0, payload.Length);
    }

    void SendJson(Stream stream, object value) {
        Send(stream, 200, "application/json; charset=utf-8", Encoding.UTF8.GetBytes(json.Serialize(value)));
    }

    static string ReadLine(Stream stream, ref int remaining, Stopwatch clock) {
        var line = new StringBuilder();
        int previous = -1;
        while (--remaining >= 0 && clock.ElapsedMilliseconds < 2500) {
            int next = stream.ReadByte();
            if (next < 0 || next > 126) break;
            if (next == 10 && previous == 13) return line.ToString(0, line.Length - 1);
            line.Append((char)next);
            previous = next;
        }
        throw new IOException("Invalid HTTP request");
    }

    void Respond(Stream stream) {
        int remaining = 8192;
        var clock = Stopwatch.StartNew();
        var request = ReadLine(stream, ref remaining, clock).Split(' ');
        var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (string line = ReadLine(stream, ref remaining, clock); line != ""; line = ReadLine(stream, ref remaining, clock)) {
            int colon = line.IndexOf(':');
            if (colon <= 0) return;
            string name = line.Substring(0, colon);
            if (headers.ContainsKey(name)) return;
            headers.Add(name, line.Substring(colon + 1).Trim());
        }
        string host;
        if (request.Length != 3 || request[2] != "HTTP/1.1" ||
            !headers.TryGetValue("Host", out host) || host != authority ||
            !request[1].StartsWith(prefix, StringComparison.Ordinal) || headers.ContainsKey("Transfer-Encoding")) {
            Send(stream, 404, "text/plain", new byte[0]);
            return;
        }
        string route = request[1].Substring(prefix.Length);
        int queryAt = route.IndexOf('?');
        if (queryAt >= 0) route = route.Substring(0, queryAt);
        string source, token;
        bool appRequest = headers.TryGetValue("X-Specfloor", out token) && token == "1";
        if (request[0] == "GET") {
            if (route == "" || route == "ui.css" || route == "ui.js") {
                string type = route == "" ? "text/html" : route == "ui.css" ? "text/css" : "text/javascript";
                Send(stream, 200, type + "; charset=utf-8", File.ReadAllBytes(Path.Combine(scripts, route == "" ? "ui.html" : route)),
                     "Content-Security-Policy: " + Policy + "\r\n");
                return;
            }
            if (appRequest && route == "status") {
                heartbeat = DateTime.UtcNow;
                visited = true;
                Status(stream);
                return;
            }
            if (appRequest && route == "processes") {
                heartbeat = DateTime.UtcNow;
                SendJson(stream, new { processes = ListProcesses() });
                return;
            }
            if ((route == "result" || route == "download") && phase == "done") {
                var extra = route == "download" ? "Content-Disposition: attachment; filename=" + Report + "\r\n" : "";
                Send(stream, 200, "text/html; charset=utf-8", File.ReadAllBytes(Path.Combine(output, Report)), extra);
                return;
            }
        }
        if (request[0] == "POST" && appRequest &&
            headers.TryGetValue("Origin", out source) && source == origin) {
            string contentLength;
            int length;
            if (headers.TryGetValue("Content-Length", out contentLength) &&
                Int32.TryParse(contentLength, NumberStyles.None, CultureInfo.InvariantCulture, out length) && length <= 8192) {
                byte[] body = new byte[length];
                for (int position = 0; position < length;) {
                    if (clock.ElapsedMilliseconds >= 2500) return;
                    int received = stream.Read(body, position, length - position);
                    if (received <= 0) return;
                    position += received;
                }
                try {
                    var fields = json.Deserialize<Dictionary<string, object>>(Encoding.UTF8.GetString(body));
                    heartbeat = DateTime.UtcNow;
                    Apply(route, fields);
                    Status(stream);
                    return;
                } catch (ArgumentException) {}
                catch (InvalidOperationException) {}
            }
        }
        Send(stream, 404, "text/plain", new byte[0]);
    }

    string finish;
    volatile bool insufficient;

    void Status(Stream stream) {
        string live = null;
        if (capture != null && File.Exists(progress)) {
            try { live = File.ReadAllText(progress); }
            catch (IOException) {}
        }
        SendJson(stream, new {
            phase, selected, selectedPid, selectedTitle, error, errorCode, diagnostics, relaunchCandidate,
            live, picking, sequence, admin, needsFps
        });
    }

    List<object> ListProcesses() {
        var paths = new Dictionary<int, string>();
        try {
            using (var query = new ManagementObjectSearcher("SELECT ProcessId,ExecutablePath FROM Win32_Process"))
            using (var rows = query.Get()) {
                foreach (ManagementObject row in rows) {
                    using (row) {
                        var exe = row["ExecutablePath"] as string;
                        if (!String.IsNullOrEmpty(exe)) paths[Convert.ToInt32(row["ProcessId"])] = exe;
                    }
                }
            }
        } catch (ManagementException) {}
        catch (UnauthorizedAccessException) {}
        var list = new List<object>();
        int selfPid = Process.GetCurrentProcess().Id;
        foreach (var proc in Process.GetProcesses()) {
            using (proc) {
                try {
                    if (proc.Id == selfPid || proc.MainWindowHandle == IntPtr.Zero) continue;
                    string title = (proc.MainWindowTitle ?? "").Trim();
                    if (title.Length == 0 || IgnoredProcesses.Contains(proc.ProcessName)) continue;
                    string exe;
                    if (!paths.TryGetValue(proc.Id, out exe) || exe.Length < 4 || exe[1] != ':' || exe[2] != '\\' ||
                        !String.Equals(Path.GetExtension(exe), ".exe", StringComparison.OrdinalIgnoreCase) ||
                        !File.Exists(exe)) continue;
                    list.Add(new { pid = proc.Id, name = proc.ProcessName, title, path = exe });
                } catch (InvalidOperationException) {}
                catch (System.ComponentModel.Win32Exception) {}
            }
        }
        return list;
    }

    void Apply(string route, Dictionary<string, object> fields) {
        if (fields == null) return;
        if (route == "exit") { closing = true; return; }
        if (route == "cancel") { Cancel(); return; }
        if (route == "finish" && capture != null && phase == "active") {
            File.WriteAllBytes(finish, new byte[0]);
            phase = "finishing";
            deadline = DateTime.UtcNow.AddSeconds(90);
            return;
        }
        if (picking || capture != null) return;
        if (route == "pick" && phase == "ready") {
            picking = true;
            ClearError();
            dialogDone = false;
            var dialog = new Thread(Pick) { IsBackground = true };
            dialog.SetApartmentState(ApartmentState.STA);
            dialog.Start();
        } else if (route == "select-pid" && phase == "ready") {
            SelectPid(fields);
        } else if (route == "elevate" && phase == "ready" && !admin) {
            Elevate();
        } else if (route == "reestimate" && phase == "done") {
            Reestimate(fields);
        } else if (route == "reset") {
            phase = "ready";
            needsFps = false;
            ClearError();
        } else if (route == "start" && phase == "ready" && selected != null) {
            StartCapture(fields);
        }
    }

    void ClearError() {
        error = null;
        errorCode = null;
        diagnostics = null;
        relaunchCandidate = null;
    }

    void SetError(string code, string message, string diag = null) {
        errorCode = code;
        error = message;
        diagnostics = diag;
    }

    static string SanitizePath(string text) {
        if (String.IsNullOrEmpty(text)) return "";
        var profile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        if (!String.IsNullOrEmpty(profile)) {
            text = Regex.Replace(text, Regex.Escape(profile), "%USERPROFILE%", RegexOptions.IgnoreCase);
        }
        return text;
    }

    string QueryHostSummary() {
        if (hostSummary != null) return hostSummary;
        var sb = new StringBuilder();
        try {
            using (var q = new ManagementObjectSearcher("SELECT Caption FROM Win32_OperatingSystem"))
            using (var rows = q.Get()) {
                foreach (ManagementObject row in rows) {
                    using (row) {
                        var cap = Convert.ToString(row["Caption"], CultureInfo.InvariantCulture);
                        if (!String.IsNullOrEmpty(cap)) { sb.AppendLine("os: " + cap.Trim()); break; }
                    }
                }
            }
            using (var q = new ManagementObjectSearcher("SELECT Name FROM Win32_Processor"))
            using (var rows = q.Get()) {
                var names = new List<string>();
                foreach (ManagementObject row in rows) {
                    using (row) {
                        var name = Convert.ToString(row["Name"], CultureInfo.InvariantCulture);
                        if (!String.IsNullOrEmpty(name)) names.Add(name.Trim());
                    }
                }
                if (names.Count > 0) sb.AppendLine("cpu: " + String.Join(" / ", names.ToArray()));
            }
            using (var q = new ManagementObjectSearcher("SELECT Name FROM Win32_VideoController"))
            using (var rows = q.Get()) {
                var names = new List<string>();
                foreach (ManagementObject row in rows) {
                    using (row) {
                        var name = Convert.ToString(row["Name"], CultureInfo.InvariantCulture);
                        if (!String.IsNullOrEmpty(name)) names.Add(name.Trim());
                    }
                }
                if (names.Count > 0) sb.AppendLine("gpus: " + String.Join(" / ", names.ToArray()));
            }
        } catch {}
        hostSummary = sb.ToString();
        return hostSummary;
    }

    string BuildDiagnostics(int exitCode, string code) {
        var sb = new StringBuilder();
        sb.AppendLine("specfloor: v0.3.0");
        sb.AppendLine("admin: " + (admin ? "true" : "false"));
        sb.AppendLine("mode: " + (selectedPid > 0 ? "attach" : "launch"));
        sb.AppendLine("exit_code: " + exitCode.ToString(CultureInfo.InvariantCulture));
        sb.AppendLine("error_code: " + code);
        if (!String.IsNullOrEmpty(selected)) sb.AppendLine("exe: " + Path.GetFileName(selected));
        var host = QueryHostSummary();
        if (!String.IsNullOrEmpty(host)) sb.Append(host);
        lock (diagLock) {
            if (stderrLines.Count > 0) {
                sb.AppendLine("stderr:");
                foreach (var line in stderrLines) sb.AppendLine("  " + SanitizePath(line));
            }
        }
        return sb.ToString().TrimEnd();
    }

    object FindRelaunchCandidate() {
        if (String.IsNullOrEmpty(selected)) return null;
        string targetFile = Path.GetFileName(selected);
        object filenameMatch = null;
        foreach (var entry in ListProcesses()) {
            var dict = json.Deserialize<Dictionary<string, object>>(json.Serialize(entry));
            var path = dict.ContainsKey("path") ? dict["path"] as string : null;
            if (String.IsNullOrEmpty(path)) continue;
            if (String.Equals(path, selected, StringComparison.OrdinalIgnoreCase)) return entry;
            if (filenameMatch == null && String.Equals(Path.GetFileName(path), targetFile, StringComparison.OrdinalIgnoreCase))
                filenameMatch = entry;
        }
        return filenameMatch;
    }

    void SelectPid(Dictionary<string, object> fields) {
        object rawPid, rawPath, rawTitle;
        if (!fields.TryGetValue("pid", out rawPid) || !fields.TryGetValue("path", out rawPath)) return;
        int pid;
        if (!Int32.TryParse(Convert.ToString(rawPid, CultureInfo.InvariantCulture), NumberStyles.None,
            CultureInfo.InvariantCulture, out pid) || pid <= 0) return;
        Select(rawPath as string);
        if (error != null) return;
        try {
            using (var proc = Process.GetProcessById(pid)) {
                if (proc.HasExited) throw new ArgumentException();
            }
            selectedPid = pid;
            selectedTitle = fields.TryGetValue("title", out rawTitle) ? rawTitle as string : null;
            relaunchCandidate = null;
        } catch (ArgumentException) {
            selected = null;
            selectedPid = 0;
            selectedTitle = null;
            SetError("pid_exited", "選択したゲームはすでに終了しています。一覧を再読み込みしてください。");
        } catch (InvalidOperationException) {
            selected = null;
            selectedPid = 0;
            selectedTitle = null;
            SetError("pid_unreadable", "選択したゲームを参照できませんでした。");
        }
    }

    void Elevate() {
        var launcher = Path.Combine(Path.GetDirectoryName(scripts), "Specfloor UI.exe");
        if (!File.Exists(launcher)) {
            SetError("elevate_missing", "Specfloor UI.exe が見つかりませんでした。管理者として手動起動してください。");
            return;
        }
        try {
            using (Process.Start(new ProcessStartInfo(launcher) { UseShellExecute = true, Verb = "runas" })) {}
            closing = true;
        } catch (System.ComponentModel.Win32Exception) {
            SetError("elevate_cancelled", "管理者権限での再起動がキャンセルされました。このまま計測して、終了後に体感 FPS を入力することもできます。");
        }
    }

    void Reestimate(Dictionary<string, object> fields) {
        object raw;
        string fps = fields.TryGetValue("fps", out raw) ? Convert.ToString(raw, CultureInfo.InvariantCulture) : "";
        double rate;
        if (String.IsNullOrEmpty(fps) || !Double.TryParse(fps, NumberStyles.Float, CultureInfo.InvariantCulture, out rate) ||
            !(rate >= 1 && rate <= 1000)) {
            SetError("fps_range", "FPS は 1〜1000 の数値で入力してください。");
            return;
        }
        var resultPath = Path.Combine(output, ResultJson);
        if (!File.Exists(resultPath)) {
            SetError("reestimate_missing", "再計算に必要な計測データが見つかりませんでした。");
            return;
        }
        try {
            var bundle = json.Deserialize<Dictionary<string, object>>(File.ReadAllText(resultPath, Encoding.UTF8));
            var root = Path.Combine(workspace, (++sequence).ToString(CultureInfo.InvariantCulture));
            Directory.CreateDirectory(root);
            var inspPath = Path.Combine(root, "inspection.json");
            var measPath = Path.Combine(root, "measurement.json");
            var nextOut = Path.Combine(root, "report");
            var utf8 = new UTF8Encoding(false);
            File.WriteAllText(inspPath, json.Serialize(bundle["inspection"]), utf8);
            File.WriteAllText(measPath, json.Serialize(bundle["measurement"]), utf8);
            var cli = Path.Combine(Path.GetDirectoryName(scripts), "specfloor.exe");
            var arguments = "estimate " + Quote(inspPath) + " " + Quote(measPath) +
                " --assume-fps " + rate.ToString(CultureInfo.InvariantCulture) + " --report-dir " + Quote(nextOut);
            var info = new ProcessStartInfo(cli, arguments) {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
            };
            using (var proc = Process.Start(info)) {
                proc.WaitForExit(15000);
                if (!proc.HasExited || proc.ExitCode != 0 || !File.Exists(Path.Combine(nextOut, Report))) {
                    SetError("reestimate_failed", "再計算に失敗しました。入力値を確認してください。");
                    return;
                }
            }
            output = nextOut;
            needsFps = false;
            ClearError();
        } catch (Exception exception) {
            if (!(exception is IOException || exception is ArgumentException || exception is KeyNotFoundException || exception is System.ComponentModel.Win32Exception)) throw;
            SetError("reestimate_failed", "再計算に失敗しました。もう一度お試しください。");
        }
    }

    void Pick() {
        dialogResult = null;
        try {
            using (var dialog = new OpenFileDialog {
                Title = "Select game .exe", Filter = "Game executable (*.exe)|*.exe",
                CheckFileExists = true, DereferenceLinks = true, RestoreDirectory = true
            }) {
                if (dialog.ShowDialog() == DialogResult.OK) dialogResult = dialog.FileName;
            }
        } finally { dialogDone = true; }
    }

    void Select(string input) {
        try {
            var path = (input ?? "").Trim().Trim('"');
            if (path.Length < 4 || path[1] != ':' || path[2] != '\\' ||
                !String.Equals(Path.GetExtension(path), ".exe", StringComparison.OrdinalIgnoreCase) ||
                new DriveInfo(path.Substring(0, 3)).DriveType == DriveType.Network || !File.Exists(path))
                throw new ArgumentException();
            selected = Path.GetFullPath(path);
            ClearError();
        } catch (Exception exception) {
            if (!(exception is ArgumentException || exception is IOException || exception is NotSupportedException)) throw;
            SetError("invalid_exe", "この PC にあるゲームの .exe を選んでください。");
        }
    }

    void StartCapture(Dictionary<string, object> fields) {
        try {
            const int duration = 1800;
            object raw;
            string fps = fields.TryGetValue("fps", out raw) ? raw as string : "";
            double rate = 0;
            if (!String.IsNullOrEmpty(fps) && (!Double.TryParse(fps, NumberStyles.Float, CultureInfo.InvariantCulture, out rate) ||
                !(rate >= 1 && rate <= 1000))) throw new ArgumentException();
            if (selectedPid > 0) {
                try {
                    using (var proc = Process.GetProcessById(selectedPid)) {
                        if (proc.HasExited) throw new ArgumentException();
                    }
                } catch (InvalidOperationException) {
                    throw new ArgumentException();
                }
            }
            var root = Path.Combine(workspace, (++sequence).ToString(CultureInfo.InvariantCulture));
            Directory.CreateDirectory(root);
            output = Path.Combine(root, "report");
            progress = Path.Combine(root, "progress.json");
            stop = Path.Combine(root, "cancel");
            finish = Path.Combine(root, "finish");
            var arguments = "run " + Quote(selected) + " --until-exit --max-duration " + duration.ToString(CultureInfo.InvariantCulture) +
                " --no-open --out-dir " + Quote(output);
            if (selectedPid > 0) arguments += " --pid " + selectedPid.ToString(CultureInfo.InvariantCulture);
            if (rate != 0) arguments += " --fps " + rate.ToString(CultureInfo.InvariantCulture);
            if (selectedPid == 0 && fields.TryGetValue("throttle", out raw) && Object.Equals(raw, true))
                arguments += " --throttle-cpu-pct 50";
            var info = new ProcessStartInfo(Path.Combine(Path.GetDirectoryName(scripts), "specfloor.exe"), arguments) {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
            };
            info.EnvironmentVariables["SPECFLOOR_UI_PROGRESS"] = progress;
            info.EnvironmentVariables["SPECFLOOR_UI_CANCEL"] = stop;
            info.EnvironmentVariables["SPECFLOOR_UI_FINISH"] = finish;
            using (var self = Process.GetCurrentProcess()) {
                info.EnvironmentVariables["SPECFLOOR_UI_OWNER"] = self.Id.ToString(CultureInfo.InvariantCulture);
                info.EnvironmentVariables["SPECFLOOR_UI_OWNER_TICKS"] = self.StartTime.Ticks.ToString(CultureInfo.InvariantCulture);
            }
            insufficient = false;
            needsFps = false;
            lock (diagLock) { stderrLines.Clear(); }
            capture = Process.Start(info);
            capture.ErrorDataReceived += (sender, line) => {
                if (line.Data == null) return;
                if (line.Data == "SPECFLOOR_INSUFFICIENT_SAMPLES") insufficient = true;
                var trimmed = line.Data.Trim();
                if (trimmed.Length == 0) return;
                lock (diagLock) {
                    if (stderrLines.Count >= 20) stderrLines.RemoveAt(0);
                    stderrLines.Add(trimmed);
                }
            };
            capture.BeginOutputReadLine();
            capture.BeginErrorReadLine();
            timedOut = false;
            phase = "active";
            ClearError();
            deadline = DateTime.UtcNow.AddSeconds(duration + 90);
        } catch (ArgumentException) {
            if (selectedPid > 0) SetError("pid_missing", "選択したゲームが見つかりませんでした。起動し直して再選択してください。");
            else SetError("invalid_options", "詳細設定の入力値を確認してください。");
        } catch (System.ComponentModel.Win32Exception) {
            SetError("launch_failed", "計測を起動できませんでした。ZIP を展開し直してお試しください。");
        }
    }

    void Cancel() {
        if (capture == null || phase == "stopping") return;
        File.WriteAllBytes(stop, new byte[0]);
        phase = "stopping";
        stopDeadline = DateTime.UtcNow.AddSeconds(25);
    }

    bool CheckNeedsFps() {
        try {
            var resultPath = Path.Combine(output, ResultJson);
            if (!File.Exists(resultPath)) return false;
            var bundle = json.Deserialize<Dictionary<string, object>>(File.ReadAllText(resultPath, Encoding.UTF8));
            var est = bundle["estimate"] as Dictionary<string, object>;
            if (est == null || !est.ContainsKey("baseline_fps")) return false;
            return Convert.ToDouble(est["baseline_fps"], CultureInfo.InvariantCulture) <= 0.0;
        } catch {
            return false;
        }
    }

    void UpdateCapture() {
        if (capture == null) return;
        if (!capture.HasExited) {
            var now = DateTime.UtcNow;
            if ((phase == "active" || phase == "finishing") && now > deadline) {
                timedOut = true;
                Cancel();
            } else if (phase == "stopping" && now > stopDeadline) {
                Kill(capture);
            }
            return;
        }
        capture.WaitForExit();
        int exitCode = capture.ExitCode;
        bool cancelled = phase == "stopping";
        bool success = !cancelled && exitCode == 0 && File.Exists(Path.Combine(output, Report));
        capture.Dispose();
        capture = null;
        phase = success ? "done" : "ready";
        needsFps = success && CheckNeedsFps();
        if (success) {
            ClearError();
            return;
        }
        relaunchCandidate = (!cancelled && selectedPid == 0) ? FindRelaunchCandidate() : null;
        if (timedOut) {
            SetError("timeout", "計測が時間内に終わりませんでした。", BuildDiagnostics(exitCode, "timeout"));
        } else if (cancelled) {
            SetError("cancelled", "計測を中止しました。");
        } else if (insufficient) {
            SetError("insufficient_samples",
                "ゲーム画面の計測データが足りませんでした。起動後に数秒プレイしてから、ゲームを閉じてください。Steam から起動し直された場合は「起動中のゲームから選ぶ」をお試しください。",
                BuildDiagnostics(exitCode, "insufficient_samples"));
        } else {
            SetError("capture_failed", "計測できませんでした。ゲームが起動するか確認してください。", BuildDiagnostics(exitCode, "capture_failed"));
        }
    }
}
