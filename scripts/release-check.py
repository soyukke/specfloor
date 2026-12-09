import argparse
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import uuid
from zipfile import ZipFile

REPO = Path(__file__).resolve().parent.parent

EXPECTED_MEMBERS = sorted([
    "LICENSE",
    "README.md",
    "Specfloor UI.exe",
    "drop-game-here.bat",
    "scripts/PresentMon.exe",
    "scripts/SpecfloorUi.cs",
    "scripts/WindowsJob.cs",
    "scripts/measure.ps1",
    "scripts/open-report.ps1",
    "scripts/ui.css",
    "scripts/ui.html",
    "scripts/ui.js",
    "scripts/ui.ps1",
    "specfloor.exe",
])

WINDOWS_SMOKE_PS1 = r"""
param(
    [Parameter(Mandatory=$true)][string]$ZipPath,
    [Parameter(Mandatory=$true)][string]$TestCliPath
)
$ErrorActionPreference = 'Stop'
$global:ProgressPreference = 'SilentlyContinue'
$work = Join-Path $env:TEMP ('specfloor-relcheck-' + [Guid]::NewGuid().ToString('N'))
$uiWorkspace = $null
try {
    New-Item -ItemType Directory -Path $work | Out-Null
    $extract = Join-Path $work 'dist'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($ZipPath, $extract)

    foreach ($scriptName in @('measure.ps1', 'ui.ps1', 'open-report.ps1')) {
        $scriptPath = Join-Path $extract (Join-Path 'scripts' $scriptName)
        $tokens = $null
        $parseErrors = $null
        [void][System.Management.Automation.Language.Parser]::ParseFile($scriptPath, [ref]$tokens, [ref]$parseErrors)
        if ($parseErrors -and $parseErrors.Count -gt 0) {
            throw ("PowerShell parse error in " + $scriptName + ": " + ($parseErrors | ForEach-Object { $_.Message }) -join '; ')
        }
    }
    Write-Output '[win] PowerShell AST parse check: PASS'

    Add-Type -Path (Join-Path $extract 'scripts\WindowsJob.cs')
    Add-Type -Path (Join-Path $extract 'scripts\SpecfloorUi.cs') -ReferencedAssemblies @(
        'System.dll', 'System.Core.dll', 'System.Management.dll',
        'System.Web.Extensions.dll', 'System.Windows.Forms.dll', 'System.Drawing.dll'
    )
    Write-Output '[win] C# Add-Type compile check (WindowsJob.cs, SpecfloorUi.cs): PASS'

    Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Reflection;
public sealed class SpecfloorTestStream : Stream {
    readonly MemoryStream input;
    readonly MemoryStream output = new MemoryStream();
    public SpecfloorTestStream(byte[] request) { input = new MemoryStream(request); }
    public byte[] ResponseBytes() { return output.ToArray(); }
    public override bool CanRead { get { return true; } }
    public override bool CanSeek { get { return false; } }
    public override bool CanWrite { get { return true; } }
    public override long Length { get { return input.Length; } }
    public override long Position { get { return input.Position; } set { throw new NotSupportedException(); } }
    public override void Flush() {}
    public override int Read(byte[] buffer, int offset, int count) { return input.Read(buffer, offset, count); }
    public override int ReadByte() { return input.ReadByte(); }
    public override long Seek(long offset, SeekOrigin origin) { throw new NotSupportedException(); }
    public override void SetLength(long value) { throw new NotSupportedException(); }
    public override void Write(byte[] buffer, int offset, int count) { output.Write(buffer, offset, count); }
    public static object CreateUi(Type uiType, string scriptsDir) {
        var flags = BindingFlags.Instance | BindingFlags.NonPublic;
        return uiType.GetConstructor(flags, null, new[] { typeof(string) }, null).Invoke(new object[] { scriptsDir });
    }
    public static byte[] SendRequest(object ui, byte[] request) {
        var flags = BindingFlags.Instance | BindingFlags.NonPublic;
        var stream = new SpecfloorTestStream(request);
        ui.GetType().GetMethod("Respond", flags).Invoke(ui, new object[] { stream });
        return stream.ResponseBytes();
    }
    public static bool CallCheckNeedsFps(object ui) {
        var flags = BindingFlags.Instance | BindingFlags.NonPublic;
        return (bool)ui.GetType().GetMethod("CheckNeedsFps", flags).Invoke(ui, null);
    }
}
'@

    $flags = [System.Reflection.BindingFlags]'Instance,NonPublic'
    $uiType = [SpecfloorUi]
    $scriptsDir = Join-Path $extract 'scripts'
    $ui = [SpecfloorTestStream]::CreateUi($uiType, $scriptsDir)
    $uiWorkspace = $uiType.GetField('workspace', $flags).GetValue($ui)
    New-Item -ItemType Directory -Path $uiWorkspace -Force | Out-Null
    $prefix = $uiType.GetField('prefix', $flags).GetValue($ui)
    $authority = '127.0.0.1:43210'
    $origin = 'http://' + $authority
    $uiType.GetField('authority', $flags).SetValue($ui, $authority)
    $uiType.GetField('origin', $flags).SetValue($ui, $origin)

    function Invoke-UiHttp {
        param(
            [string]$Method,
            [string]$Route,
            [hashtable]$Headers = @{},
            [string]$Body = ''
        )
        $bodyBytes = [System.Text.Encoding]::UTF8.GetBytes($Body)
        $sb = New-Object System.Text.StringBuilder
        [void]$sb.Append($Method + ' ' + $prefix + $Route + " HTTP/1.1`r`n")
        [void]$sb.Append('Host: ' + $authority + "`r`n")
        foreach ($k in $Headers.Keys) {
            [void]$sb.Append($k + ': ' + $Headers[$k] + "`r`n")
        }
        if ($Method -eq 'POST') {
            [void]$sb.Append('Content-Length: ' + $bodyBytes.Length + "`r`n")
        }
        [void]$sb.Append("`r`n")
        $headBytes = [System.Text.Encoding]::ASCII.GetBytes($sb.ToString())
        $req = New-Object byte[] ($headBytes.Length + $bodyBytes.Length)
        [Array]::Copy($headBytes, 0, $req, 0, $headBytes.Length)
        [Array]::Copy($bodyBytes, 0, $req, $headBytes.Length, $bodyBytes.Length)
        $respBytes = [SpecfloorTestStream]::SendRequest($ui, $req)
        $raw = [System.Text.Encoding]::UTF8.GetString($respBytes)
        $split = $raw.IndexOf("`r`n`r`n")
        if ($split -lt 0) { throw "Malformed HTTP response" }
        $head = $raw.Substring(0, $split)
        $payload = $raw.Substring($split + 4)
        $firstLine = ($head -split "`r`n")[0]
        $status = [int](($firstLine -split ' ')[1])
        return @{ Status = $status; Headers = $head; Body = $payload }
    }

    $rIndex = Invoke-UiHttp -Method 'GET' -Route ''
    if ($rIndex.Status -ne 200 -or $rIndex.Headers -notmatch 'Content-Security-Policy:') {
        throw ("GET / failed: " + $rIndex.Status)
    }
    foreach ($asset in @('ui.css', 'ui.js')) {
        $rAsset = Invoke-UiHttp -Method 'GET' -Route $asset
        if ($rAsset.Status -ne 200) { throw ("GET " + $asset + " failed") }
    }
    $rNoToken = Invoke-UiHttp -Method 'GET' -Route 'status'
    if ($rNoToken.Status -ne 404) { throw "Expected 404 without X-Specfloor" }
    $rStatus = Invoke-UiHttp -Method 'GET' -Route 'status' -Headers @{ 'X-Specfloor' = '1' }
    if ($rStatus.Status -ne 200) { throw "GET status failed" }
    $st = $rStatus.Body | ConvertFrom-Json
    if ($st.phase -ne 'ready' -or $st.selectedPid -ne 0 -or $st.needsFps -ne $false) {
        throw ("Unexpected initial status: " + $rStatus.Body)
    }
    $rProcs = Invoke-UiHttp -Method 'GET' -Route 'processes' -Headers @{ 'X-Specfloor' = '1' }
    if ($rProcs.Status -ne 200) { throw "GET processes failed" }
    $procs = $rProcs.Body | ConvertFrom-Json
    if ($null -eq $procs.processes) { throw "Missing processes field" }

    $selfExe = (Get-Process -Id $PID).Path
    $selectBody = (@{ pid = $PID; path = $selfExe; title = 'Self Test' } | ConvertTo-Json -Compress)
    $rCsrf = Invoke-UiHttp -Method 'POST' -Route 'select-pid' -Headers @{ 'X-Specfloor' = '1' } -Body $selectBody
    if ($rCsrf.Status -ne 404) { throw "Expected 404 without Origin header" }
    $rSel = Invoke-UiHttp -Method 'POST' -Route 'select-pid' -Headers @{ 'X-Specfloor' = '1'; 'Origin' = $origin } -Body $selectBody
    $stSel = $rSel.Body | ConvertFrom-Json
    if ($rSel.Status -ne 200 -or $stSel.selectedPid -ne $PID -or $null -ne $stSel.error) {
        throw ("POST select-pid failed: " + $rSel.Body)
    }
    $badPidBody = (@{ pid = 9999999; path = $selfExe; title = 'Gone' } | ConvertTo-Json -Compress)
    $rBadPid = Invoke-UiHttp -Method 'POST' -Route 'select-pid' -Headers @{ 'X-Specfloor' = '1'; 'Origin' = $origin } -Body $badPidBody
    $stBad = $rBadPid.Body | ConvertFrom-Json
    if ($stBad.selectedPid -ne 0 -or [string]::IsNullOrEmpty($stBad.error)) {
        throw ("Expected error for dead PID: " + $rBadPid.Body)
    }

    $synthBuild = Join-Path $work 'synth-build'
    New-Item -ItemType Directory -Path $synthBuild | Out-Null
    Copy-Item -LiteralPath (Join-Path $extract 'specfloor.exe') -Destination (Join-Path $synthBuild 'game.exe')
    $measPath = Join-Path $work 'meas.json'
    $measJson = @{
        schema = 1
        cpu = 'AMD Ryzen 7 9700X'
        logical_processors = 16
        physical_cores = 8
        gpus = @('NVIDIA GeForce RTX 4070 Ti SUPER')
        active_gpu = 'NVIDIA GeForce RTX 4070 Ti SUPER'
        os = 'Windows'
        seconds = 30.0
        samples = 29
        peak_private_bytes = 2147483648
        peak_working_set_bytes = 1610612736
        peak_dedicated_vram_bytes = 1073741824
        peak_gpu_engine_pct = 32.0
        gpu_engine_p75_pct = 28.0
        gpu_samples = 26
        peak_effective_threads = 2.0
        peak_thread_pct = 55.0
        fps = $null
        frame_time_ms = $null
        throttle_logical_processors = 0
        throttle_pct = 0
        early_exit = $false
        visible_samples = 29
    } | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText($measPath, $measJson, (New-Object System.Text.UTF8Encoding($false)))
    $initReport = Join-Path $work 'init-report'
    $cliExe = Join-Path $extract 'specfloor.exe'
    & $cliExe estimate $synthBuild $measPath --report-dir $initReport | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Initial specfloor estimate failed" }

    $uiType.GetField('output', $flags).SetValue($ui, $initReport)
    $uiType.GetField('phase', $flags).SetValue($ui, 'done')
    $needs = [SpecfloorTestStream]::CallCheckNeedsFps($ui)
    if (-not $needs) { throw "Expected CheckNeedsFps() to be true when fps is null" }
    $uiType.GetField('needsFps', $flags).SetValue($ui, $true)

    $rQuery = Invoke-UiHttp -Method 'GET' -Route 'result?seq=1'
    if ($rQuery.Status -ne 200 -or $rQuery.Body -notmatch '<html') {
        throw ("GET result?seq=1 failed: " + $rQuery.Status)
    }

    $rBadFps = Invoke-UiHttp -Method 'POST' -Route 'reestimate' -Headers @{ 'X-Specfloor' = '1'; 'Origin' = $origin } -Body '{"fps":0}'
    $stBadFps = $rBadFps.Body | ConvertFrom-Json
    if ([string]::IsNullOrEmpty($stBadFps.error) -or $stBadFps.needsFps -ne $true) {
        throw ("Expected error for fps=0: " + $rBadFps.Body)
    }

    $rReest = Invoke-UiHttp -Method 'POST' -Route 'reestimate' -Headers @{ 'X-Specfloor' = '1'; 'Origin' = $origin } -Body '{"fps":60}'
    $stReest = $rReest.Body | ConvertFrom-Json
    if ($rReest.Status -ne 200 -or $null -ne $stReest.error -or $stReest.needsFps -ne $false -or $stReest.sequence -lt 1) {
        throw ("POST reestimate failed: " + $rReest.Body)
    }
    $rUpdated = Invoke-UiHttp -Method 'GET' -Route ('result?seq=' + $stReest.sequence)
    if ($rUpdated.Status -ne 200 -or $rUpdated.Body -notmatch 'GeForce') {
        throw ("Updated report after reestimate did not contain expected GPU estimate")
    }
    Write-Output '[win] SpecfloorUi HTTP/CSRF/select-pid/reestimate smoke test: PASS'

    $copiedTest = Join-Path $scriptsDir 'test-cli.py'
    Copy-Item -LiteralPath $TestCliPath -Destination $copiedTest -Force
    $pyCmd = $null
    foreach ($candidate in @('python', 'python3', 'py')) {
        $found = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($found) { $pyCmd = $found.Source; break }
    }
    if (-not $pyCmd) { throw "Python not found on Windows host" }
    & $pyCmd -B $copiedTest $cliExe
    if ($LASTEXITCODE -ne 0) { throw ("Windows test-cli.py failed with exit code " + $LASTEXITCODE) }
    Write-Output '[win] Windows test-cli.py (including Win32 capture & Unicode --pid): PASS'
} finally {
    if ($uiWorkspace -and (Test-Path -LiteralPath $uiWorkspace)) {
        Remove-Item -LiteralPath $uiWorkspace -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $work) {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}
"""


def find_mingw_root():
    existing = os.environ.get("KIZU_MINGW_ROOT")
    if existing and Path(existing).is_dir():
        return existing
    candidates = sorted(
        (Path.home() / ".local" / "opt").glob("llvm-mingw-*"),
        reverse=True,
    )
    for candidate in candidates:
        if (candidate / "bin" / "x86_64-w64-mingw32-clang").exists():
            return str(candidate)
    return None


def just_cmd(*args):
    if shutil.which("kizu") is None and shutil.which("kugi") is not None:
        return ["kugi", "exec", "--", "just", *args]
    return ["just", *args]


def run_step(label, cmd, env=None, cwd=REPO):
    print(f"==> {label}", flush=True)
    result = subprocess.run(cmd, cwd=cwd, env=env)
    if result.returncode != 0:
        raise SystemExit(f"FAILED: {label} (exit {result.returncode})")


def read_pinned_presentmon_sha():
    source = (REPO / "scripts" / "dist-win64.py").read_text(encoding="utf-8")
    match = re.search(r'digest\s*=\s*"([0-9a-f]{64})"', source)
    if not match:
        raise SystemExit("Could not locate PresentMon digest in scripts/dist-win64.py")
    return match.group(1)


def assert_pe64(name, data, min_size):
    if len(data) < min_size:
        raise SystemExit(f"{name}: unexpectedly small ({len(data)} bytes < {min_size})")
    if data[:2] != b"MZ":
        raise SystemExit(f"{name}: missing MZ signature")
    offset = struct.unpack_from("<I", data, 60)[0]
    if offset + 26 > len(data) or data[offset:offset + 4] != b"PE\0\0":
        raise SystemExit(f"{name}: missing PE signature")
    machine = struct.unpack_from("<H", data, offset + 4)[0]
    magic = struct.unpack_from("<H", data, offset + 24)[0]
    if machine != 0x8664 or magic != 0x20B:
        raise SystemExit(f"{name}: expected x64 PE32+, got machine=0x{machine:x} magic=0x{magic:x}")


def verify_zip(zip_path):
    print(f"==> Verify release ZIP: {zip_path}", flush=True)
    if not zip_path.is_file():
        raise SystemExit(f"Release ZIP not found: {zip_path}")
    pinned_pm = read_pinned_presentmon_sha()
    with ZipFile(zip_path, "r") as archive:
        bad = archive.testzip()
        if bad is not None:
            raise SystemExit(f"Corrupt ZIP entry: {bad}")
        actual = sorted(archive.namelist())
        if actual != EXPECTED_MEMBERS:
            missing = sorted(set(EXPECTED_MEMBERS) - set(actual))
            extra = sorted(set(actual) - set(EXPECTED_MEMBERS))
            raise SystemExit(f"ZIP member mismatch: missing={missing} extra={extra}")
        assert_pe64("specfloor.exe", archive.read("specfloor.exe"), 50_000)
        assert_pe64("Specfloor UI.exe", archive.read("Specfloor UI.exe"), 8_000)
        pm_bytes = archive.read("scripts/PresentMon.exe")
        assert_pe64("scripts/PresentMon.exe", pm_bytes, 50_000)
        pm_sha = sha256(pm_bytes).hexdigest()
        if pm_sha != pinned_pm:
            raise SystemExit(f"PresentMon SHA-256 mismatch: {pm_sha} != {pinned_pm}")
        for asset in ("scripts/ui.html", "scripts/ui.css", "scripts/ui.js"):
            text = archive.read(asset).decode("utf-8").lower()
            for forbidden in ("http://", "https://", "@import", "@font-face"):
                if forbidden in text:
                    raise SystemExit(f"Forbidden token {forbidden!r} in packaged {asset}")
        server = archive.read("scripts/SpecfloorUi.cs").decode("utf-8")
        for required in ("new TcpListener(IPAddress.Loopback, 0)", "default-src 'none'", "connect-src 'self'"):
            if required not in server:
                raise SystemExit(f"Missing security invariant {required!r} in packaged SpecfloorUi.cs")
        bat = archive.read("drop-game-here.bat").decode("utf-8")
        if "specfloor.exe" not in bat:
            raise SystemExit("drop-game-here.bat does not invoke specfloor.exe")
        for doc in ("README.md", "LICENSE"):
            if not archive.read(doc).decode("utf-8").strip():
                raise SystemExit(f"{doc} is empty")
    raw = zip_path.read_bytes()
    digest = sha256(raw).hexdigest()
    print(f"    ZIP OK: {len(EXPECTED_MEMBERS)} files, {len(raw):,} bytes, SHA-256={digest}", flush=True)
    return digest


def run_windows_local(zip_path):
    print("==> Run Windows local smoke test", flush=True)
    with tempfile.TemporaryDirectory() as temp:
        script_path = Path(temp) / "smoke.ps1"
        script_path.write_text(WINDOWS_SMOKE_PS1, encoding="utf-8")
        cmd = [
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(script_path),
            "-ZipPath", str(zip_path.resolve()),
            "-TestCliPath", str((REPO / "scripts" / "test-cli.py").resolve()),
        ]
        result = subprocess.run(cmd, encoding="utf-8", errors="replace")
        if result.returncode != 0:
            raise SystemExit(f"Windows local smoke test failed (exit {result.returncode})")


def run_windows_remote(host, zip_path):
    print(f"==> Run remote Windows smoke test on {host}", flush=True)
    token = uuid.uuid4().hex[:12]
    remote_dir = f"C:/Windows/Temp/specfloor-stage-{token}"
    if host:
        mk = subprocess.run(
            ["ssh", host, f"powershell -NoProfile -Command \"$d = Join-Path $env:TEMP 'specfloor-stage-{token}'; New-Item -ItemType Directory -Path $d -Force | Out-Null; Write-Output $d\""],
            capture_output=True, text=True, errors="replace", check=True, timeout=30,
        )
        remote_dir = mk.stdout.strip().splitlines()[-1].strip().replace("\\", "/")
    with tempfile.TemporaryDirectory() as temp:
        script_path = Path(temp) / "smoke.ps1"
        script_path.write_text(WINDOWS_SMOKE_PS1, encoding="utf-8")
        try:
            subprocess.run(
                ["scp", "-q", str(zip_path), str(REPO / "scripts" / "test-cli.py"), str(script_path), f"{host}:{remote_dir}/"],
                check=True, timeout=120,
            )
            remote_win = remote_dir.replace("/", "\\")
            ps_invoke = (
                f"& '{remote_win}\\smoke.ps1' "
                f"-ZipPath '{remote_win}\\{zip_path.name}' "
                f"-TestCliPath '{remote_win}\\test-cli.py'"
            )
            encoded = base64.b64encode(ps_invoke.encode("utf-16le")).decode("ascii")
            result = subprocess.run(
                ["ssh", host, f"powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand {encoded}"],
                encoding="utf-8", errors="replace", timeout=240,
            )
            if result.returncode != 0:
                raise SystemExit(f"Remote Windows smoke test on {host} failed (exit {result.returncode})")
        finally:
            cleanup = f"Remove-Item -LiteralPath '{remote_dir.replace('/', chr(92))}' -Recurse -Force -ErrorAction SilentlyContinue"
            encoded_cleanup = base64.b64encode(cleanup.encode("utf-16le")).decode("ascii")
            subprocess.run(
                ["ssh", host, f"powershell -NoProfile -EncodedCommand {encoded_cleanup}"],
                capture_output=True, timeout=30,
            )


def run_external_bench(bench_dir):
    bench_root = Path(bench_dir).expanduser().resolve()
    bench_py = bench_root / "bench.py"
    if not bench_py.is_file():
        raise SystemExit(f"Benchmark script not found: {bench_py}")
    runs_dir = bench_root / "runs"
    baselines = sorted(
        (p for p in runs_dir.glob("*.json") if not p.name.startswith("_")),
        key=lambda p: p.stat().st_mtime,
    ) if runs_dir.is_dir() else []
    tmp_label = "_release-check"
    tmp_run = runs_dir / f"{tmp_label}.json"
    eval_cmd = [sys.executable, str(bench_py), "eval", "--cli", str(REPO / "target" / "specfloor"), "--save", tmp_label]
    if baselines:
        baseline_data = json.loads(baselines[-1].read_text(encoding="utf-8"))
        if baseline_data.get("summary", {}).get("use_root_inspect"):
            eval_cmd.extend(["--use-root-inspect", "--inject-meta-resolution"])
    try:
        run_step(f"External benchmark eval ({bench_root})", eval_cmd, cwd=REPO)
        if baselines and tmp_run.is_file():
            run_step(
                f"External benchmark compare vs {baselines[-1].name}",
                [sys.executable, str(bench_py), "compare", str(baselines[-1]), str(tmp_run)],
                cwd=REPO,
            )
    finally:
        tmp_run.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Pre-release verification for specfloor")
    parser.add_argument("--skip-ci", action="store_true")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--verify-zip-only", action="store_true")
    parser.add_argument("--windows-local", action="store_true")
    parser.add_argument("--win-host", default=os.environ.get("SPECFLOOR_WIN_HOST", ""))
    parser.add_argument("--zip", default=str(REPO / "target" / "dist" / "specfloor-win64.zip"))
    parser.add_argument("--bench-dir", default="")
    args = parser.parse_args()

    zip_path = Path(args.zip)
    if args.verify_zip_only:
        verify_zip(zip_path)
        return

    if not args.skip_ci:
        run_step("Local CI (check, test, tlc, integration)", just_cmd("ci"))

    if not args.skip_build:
        env = os.environ.copy()
        mingw = find_mingw_root()
        if mingw:
            env["KIZU_MINGW_ROOT"] = mingw
        elif "KIZU_MINGW_ROOT" not in env:
            raise SystemExit("KIZU_MINGW_ROOT is not set and ~/.local/opt/llvm-mingw-* was not found")
        run_step("Build Windows release ZIP (dist-win64)", just_cmd("dist-win64"), env=env)

    verify_zip(zip_path)

    if args.windows_local:
        run_windows_local(zip_path)
    elif args.win_host:
        run_windows_remote(args.win_host, zip_path)

    if args.bench_dir:
        run_external_bench(args.bench_dir)

    print("ALL PRE-RELEASE CHECKS PASSED", flush=True)


if __name__ == "__main__":
    main()
