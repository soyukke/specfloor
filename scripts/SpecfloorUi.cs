using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Management;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

public sealed class SpecfloorUi {
    const string Policy = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
    const string Report = "specfloor-report.html";
    readonly string scripts;
    readonly string workspace;
    readonly string prefix = "/" + Guid.NewGuid().ToString("N") + "/";
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly TcpListener listener = new TcpListener(IPAddress.Loopback, 0);
    string authority, origin, output, progress, stop, selected, error;
    string phase = "ready";
    int sequence;
    bool closing, visited, picking, timedOut;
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
                    if (dialogResult != null) Select(dialogResult);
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
        SendJson(stream, new { phase, selected, error, live, picking, sequence });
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
            error = null;
            dialogDone = false;
            var dialog = new Thread(Pick) { IsBackground = true };
            dialog.SetApartmentState(ApartmentState.STA);
            dialog.Start();
        } else if (route == "reset") {
            phase = "ready";
            error = null;
        } else if (route == "start" && phase == "ready" && selected != null) {
            StartCapture(fields);
        }
    }

    void Pick() {
        dialogResult = null;
        try {
            using (var dialog = new OpenFileDialog {
                Title = "ゲームの .exe を選ぶ", Filter = "ゲームの実行ファイル (*.exe)|*.exe",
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
            error = null;
        } catch (Exception exception) {
            if (!(exception is ArgumentException || exception is IOException || exception is NotSupportedException)) throw;
            error = "この PC にあるゲームの .exe を選んでください。";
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
            var root = Path.Combine(workspace, (++sequence).ToString(CultureInfo.InvariantCulture));
            Directory.CreateDirectory(root);
            output = Path.Combine(root, "report");
            progress = Path.Combine(root, "progress.json");
            stop = Path.Combine(root, "cancel");
            finish = Path.Combine(root, "finish");
            var arguments = "run " + Quote(selected) + " --until-exit --max-duration " + duration.ToString(CultureInfo.InvariantCulture) +
                " --no-open --out-dir " + Quote(output);
            if (rate != 0) arguments += " --fps " + rate.ToString(CultureInfo.InvariantCulture);
            if (fields.TryGetValue("throttle", out raw) && Object.Equals(raw, true))
                arguments += " --throttle-cpu-pct 50";
            var info = new ProcessStartInfo(Path.Combine(Path.GetDirectoryName(scripts), "specfloor.exe"), arguments) {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true
            };
            info.EnvironmentVariables["SPECFLOOR_UI_PROGRESS"] = progress;
            info.EnvironmentVariables["SPECFLOOR_UI_CANCEL"] = stop;
            info.EnvironmentVariables["SPECFLOOR_UI_FINISH"] = finish;
            using (var self = Process.GetCurrentProcess()) {
                info.EnvironmentVariables["SPECFLOOR_UI_OWNER"] = self.Id.ToString(CultureInfo.InvariantCulture);
                info.EnvironmentVariables["SPECFLOOR_UI_OWNER_TICKS"] = self.StartTime.Ticks.ToString(CultureInfo.InvariantCulture);
            }
            insufficient = false;
            capture = Process.Start(info);
            capture.ErrorDataReceived += (sender, line) => {
                if (line.Data == "SPECFLOOR_INSUFFICIENT_SAMPLES") insufficient = true;
            };
            capture.BeginOutputReadLine();
            capture.BeginErrorReadLine();
            timedOut = false;
            phase = "active";
            error = null;
            deadline = DateTime.UtcNow.AddSeconds(duration + 90);
        } catch (ArgumentException) {
            error = "詳細設定の入力値を確認してください。";
        } catch (System.ComponentModel.Win32Exception) {
            error = "計測を起動できませんでした。ZIP を展開し直してお試しください。";
        }
    }

    void Cancel() {
        if (capture == null || phase == "stopping") return;
        File.WriteAllBytes(stop, new byte[0]);
        phase = "stopping";
        stopDeadline = DateTime.UtcNow.AddSeconds(25);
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
        bool cancelled = phase == "stopping";
        bool success = !cancelled && capture.ExitCode == 0 && File.Exists(Path.Combine(output, Report));
        capture.Dispose();
        capture = null;
        phase = success ? "done" : "ready";
        error = success ? null : timedOut ? "計測が時間内に終わりませんでした。" :
            cancelled ? "計測を中止しました。" : insufficient ?
            "ゲーム画面の計測データが足りませんでした。起動後に数秒プレイしてから、ゲームを閉じてください。Steam から起動し直された場合は CLI の run --until-exit --pid で計測できます。" :
            "計測できませんでした。ゲームが起動するか確認してください。";
    }
}
