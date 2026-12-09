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
    public static void CallUpdateCapture(object ui) {
        var flags = BindingFlags.Instance | BindingFlags.NonPublic;
        ui.GetType().GetMethod("UpdateCapture", flags).Invoke(ui, null);
    }
    public static void CallSelect(object ui, string path) {
        var flags = BindingFlags.Instance | BindingFlags.NonPublic;
        ui.GetType().GetMethod("Select", flags).Invoke(ui, new object[] { path });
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
    if ($stBad.selectedPid -ne 0 -or [string]::IsNullOrEmpty($stBad.error) -or $stBad.errorCode -ne 'pid_exited') {
        throw ("Expected error/errorCode for dead PID: " + $rBadPid.Body)
    }

    $sanitized = $uiType.GetMethod('SanitizePath', [System.Reflection.BindingFlags]'Static,NonPublic').Invoke($null, [object[]]@([string](Join-Path $env:USERPROFILE 'secret\game.exe')))
    if ($sanitized -notmatch '%USERPROFILE%') {
        throw ("SanitizePath did not redact user profile: " + $sanitized)
    }

    $stderrList = $uiType.GetField('stderrLines', $flags).GetValue($ui)
    [void]$stderrList.Add((Join-Path $env:USERPROFILE 'Games\demo.exe') + ': sample error line')
    $uiType.GetField('selected', $flags).SetValue($ui, $selfExe)
    $diag = $uiType.GetMethod('BuildDiagnostics', $flags).Invoke($ui, [object[]]@([int]4, [string]'insufficient_samples'))
    if ($diag -notmatch 'specfloor:' -or $diag -notmatch 'error_code: insufficient_samples' -or $diag -notmatch 'os:' -or $diag -notmatch '%USERPROFILE%' -or $diag -match [regex]::Escape($env:USERPROFILE)) {
        throw ("BuildDiagnostics output invalid or leaked user profile: " + $diag)
    }
    $relaunchMethod = $uiType.GetMethod('FindRelaunchCandidate', $flags)
    $null = $relaunchMethod.Invoke($ui, $null)
    $stderrList.Clear()
    $uiType.GetField('selected', $flags).SetValue($ui, $null)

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

    $rQuery = Invoke-UiHttp -Method 'GET' -Route 'result?seq=1&lang=en'
    if ($rQuery.Status -ne 200 -or $rQuery.Body -notmatch 'Steam Store Requirements') {
        throw ("GET result?seq=1&lang=en failed: " + $rQuery.Status)
    }

    $rBadFps = Invoke-UiHttp -Method 'POST' -Route 'reestimate' -Headers @{ 'X-Specfloor' = '1'; 'Origin' = $origin } -Body '{"fps":0}'
    $stBadFps = $rBadFps.Body | ConvertFrom-Json
    if ([string]::IsNullOrEmpty($stBadFps.error) -or $stBadFps.errorCode -ne 'fps_range' -or $stBadFps.needsFps -ne $true) {
        throw ("Expected error/errorCode for fps=0: " + $rBadFps.Body)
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

    $sessionId = (Get-Process -Id $PID).SessionId
    if ($sessionId -gt 0) {
        $liveProc = $null
        $ui2 = $null
        $ui2Workspace = $null
        try {
            $e2eExe = Join-Path $work 'RelaunchFixture.exe'
            Add-Type -OutputAssembly $e2eExe -OutputType WindowsApplication -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @'
using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;
public sealed class SpecfloorE2EGlForm : Form {
    [StructLayout(LayoutKind.Sequential)] struct PFD {
        public ushort nSize, nVersion;
        public uint dwFlags;
        public byte iPixelType, cColorBits, cRedBits, cRedShift, cGreenBits, cGreenShift, cBlueBits, cBlueShift;
        public byte cAlphaBits, cAlphaShift, cAccumBits, cAccumRedBits, cAccumGreenBits, cAccumBlueBits, cAccumAlphaBits;
        public byte cDepthBits, cStencilBits, cAuxBuffers, iLayerType, bReserved;
        public uint dwLayerMask, dwVisibleMask, dwDamageMask;
    }
    [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr hWnd);
    [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);
    [DllImport("gdi32.dll")] static extern int ChoosePixelFormat(IntPtr hdc, ref PFD ppfd);
    [DllImport("gdi32.dll")] static extern bool SetPixelFormat(IntPtr hdc, int iPixelFormat, ref PFD ppfd);
    [DllImport("gdi32.dll")] static extern bool SwapBuffers(IntPtr hdc);
    [DllImport("opengl32.dll")] static extern IntPtr wglCreateContext(IntPtr hdc);
    [DllImport("opengl32.dll")] static extern bool wglMakeCurrent(IntPtr hdc, IntPtr hglrc);
    [DllImport("opengl32.dll")] static extern bool wglDeleteContext(IntPtr hglrc);
    [DllImport("opengl32.dll")] static extern void glClearColor(float r, float g, float b, float a);
    [DllImport("opengl32.dll")] static extern void glClear(uint mask);
    IntPtr hdc, hglrc;
    Timer timer;
    int frame;
    public SpecfloorE2EGlForm() {
        Text = "Specfloor Live Relaunch Fixture";
        ClientSize = new Size(640, 360);
        StartPosition = FormStartPosition.CenterScreen;
    }
    protected override void OnHandleCreated(EventArgs e) {
        base.OnHandleCreated(e);
        hdc = GetDC(Handle);
        var pfd = new PFD {
            nSize = (ushort)Marshal.SizeOf(typeof(PFD)), nVersion = 1, dwFlags = 0x25,
            iPixelType = 0, cColorBits = 32, cDepthBits = 24
        };
        int fmt = ChoosePixelFormat(hdc, ref pfd);
        if (fmt > 0 && SetPixelFormat(hdc, fmt, ref pfd)) {
            hglrc = wglCreateContext(hdc);
            if (hglrc != IntPtr.Zero) wglMakeCurrent(hdc, hglrc);
        }
        timer = new Timer { Interval = 16 };
        timer.Tick += (s, a) => {
            frame++;
            double acc = 0;
            for (int k = 1; k < 2500000; k++) acc += Math.Sqrt(k);
            if (hglrc != IntPtr.Zero) {
                glClearColor(0.1f, 0.2f + ((frame + (int)(acc % 7)) % 40) * 0.01f, 0.45f, 1.0f);
                glClear(0x4000);
                SwapBuffers(hdc);
            }
        };
        timer.Start();
    }
    protected override void OnFormClosed(FormClosedEventArgs e) {
        if (timer != null) timer.Stop();
        if (hglrc != IntPtr.Zero) { wglMakeCurrent(IntPtr.Zero, IntPtr.Zero); wglDeleteContext(hglrc); }
        if (hdc != IntPtr.Zero) ReleaseDC(Handle, hdc);
        base.OnFormClosed(e);
    }
    [STAThread]
    public static void Main(string[] args) {
        if (args.Length == 0 || args[0] != "--steam-live") {
            System.Threading.Thread.Sleep(250);
            return;
        }
        Application.Run(new SpecfloorE2EGlForm());
    }
}
'@
            $liveProc = Start-Process -FilePath $e2eExe -ArgumentList '--steam-live' -PassThru
            Start-Sleep -Seconds 2
            $liveProc.Refresh()
            if ($liveProc.MainWindowHandle -eq [IntPtr]::Zero) { throw 'Live E2E fixture has no visible window' }

            $ui2 = [SpecfloorTestStream]::CreateUi($uiType, $scriptsDir)
            $ui2Workspace = $uiType.GetField('workspace', $flags).GetValue($ui2)
            New-Item -ItemType Directory -Path $ui2Workspace -Force | Out-Null
            $prefix2 = $uiType.GetField('prefix', $flags).GetValue($ui2)
            $uiType.GetField('authority', $flags).SetValue($ui2, $authority)
            $uiType.GetField('origin', $flags).SetValue($ui2, $origin)

            function Invoke-Ui2Http {
                param([string]$Method, [string]$Route, [string]$Body = '')
                $bodyBytes = [System.Text.Encoding]::UTF8.GetBytes($Body)
                $sb = New-Object System.Text.StringBuilder
                [void]$sb.Append($Method + ' ' + $prefix2 + $Route + " HTTP/1.1`r`n")
                [void]$sb.Append('Host: ' + $authority + "`r`n")
                [void]$sb.Append("X-Specfloor: 1`r`n")
                if ($Method -eq 'POST') {
                    [void]$sb.Append('Origin: ' + $origin + "`r`n")
                    [void]$sb.Append('Content-Length: ' + $bodyBytes.Length + "`r`n")
                }
                [void]$sb.Append("`r`n")
                $headBytes = [System.Text.Encoding]::ASCII.GetBytes($sb.ToString())
                $req = New-Object byte[] ($headBytes.Length + $bodyBytes.Length)
                [Array]::Copy($headBytes, 0, $req, 0, $headBytes.Length)
                [Array]::Copy($bodyBytes, 0, $req, $headBytes.Length, $bodyBytes.Length)
                $raw = [System.Text.Encoding]::UTF8.GetString([SpecfloorTestStream]::SendRequest($ui2, $req))
                $split = $raw.IndexOf("`r`n`r`n")
                return @{ Body = $raw.Substring($split + 4) }
            }

            [SpecfloorTestStream]::CallSelect($ui2, $e2eExe)
            $stLaunch = (Invoke-Ui2Http -Method 'POST' -Route 'start' -Body '{"fps":"","throttle":false}').Body | ConvertFrom-Json
            if ($stLaunch.phase -ne 'active') { throw 'E2E direct launch did not enter active phase' }
            $waitEnd = (Get-Date).AddSeconds(30)
            $stFail = $null
            while ((Get-Date) -lt $waitEnd) {
                [SpecfloorTestStream]::CallUpdateCapture($ui2)
                $stFail = (Invoke-Ui2Http -Method 'GET' -Route 'status').Body | ConvertFrom-Json
                if ($stFail.phase -eq 'ready') { break }
                Start-Sleep -Milliseconds 250
            }
            if ($stFail.phase -ne 'ready' -or $stFail.errorCode -ne 'insufficient_samples') {
                throw ('E2E expected insufficient_samples after early exit: ' + ($stFail | ConvertTo-Json -Compress))
            }
            $jaGame = ([char]0x30B2) + ([char]0x30FC) + ([char]0x30E0)
            if ([string]::IsNullOrEmpty($stFail.diagnostics) -or $stFail.diagnostics -notmatch 'SPECFLOOR_INSUFFICIENT_SAMPLES' -or $stFail.diagnostics -notmatch [regex]::Escape($jaGame)) {
                throw ('E2E diagnostics missing UTF-8 stderr: ' + $stFail.diagnostics)
            }
            if ($null -eq $stFail.relaunchCandidate -or $stFail.relaunchCandidate.pid -ne $liveProc.Id) {
                throw ('E2E failed to auto-detect relaunchCandidate: ' + ($stFail | ConvertTo-Json -Compress))
            }
            $selJson = (@{ pid = $stFail.relaunchCandidate.pid; path = $stFail.relaunchCandidate.path; title = $stFail.relaunchCandidate.title } | ConvertTo-Json -Compress)
            $stSel2 = (Invoke-Ui2Http -Method 'POST' -Route 'select-pid' -Body $selJson).Body | ConvertFrom-Json
            if ($stSel2.selectedPid -ne $liveProc.Id -or $null -ne $stSel2.error) {
                throw ('E2E one-click select-pid failed: ' + ($stSel2 | ConvertTo-Json -Compress))
            }

            $hasHardwareGpu = $false
            try {
                $vcs = @(Get-CimInstance -Class Win32_VideoController -OperationTimeoutSec 3 -ErrorAction Stop | Where-Object {
                    $_.Name -and $_.Name -notmatch 'Microsoft Basic|Microsoft Hyper-V|Remote Display|Virtual'
                })
                $gpuRows = @(Get-CimInstance -Class Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -OperationTimeoutSec 3 -ErrorAction Stop)
                $hasHardwareGpu = ($vcs.Count -gt 0) -and ($gpuRows.Count -gt 0)
            } catch {}

            $stAtt = (Invoke-Ui2Http -Method 'POST' -Route 'start' -Body '{"fps":"","throttle":false}').Body | ConvertFrom-Json
            if ($stAtt.phase -ne 'active') { throw 'E2E attach capture did not start' }
            if ($hasHardwareGpu) {
                $sawCap = $false
                for ($n = 0; $n -lt 30; $n++) {
                    Start-Sleep -Milliseconds 500
                    [SpecfloorTestStream]::CallUpdateCapture($ui2)
                    $stCur = (Invoke-Ui2Http -Method 'GET' -Route 'status').Body | ConvertFrom-Json
                    if ($stCur.live) {
                        $lv = $stCur.live | ConvertFrom-Json
                        if ($lv.stage -eq 'capture' -and $lv.elapsed -ge 4) { $sawCap = $true; break }
                    }
                }
                if (-not $sawCap) { throw 'E2E attach never reached live capture stage' }
                $null = Invoke-Ui2Http -Method 'POST' -Route 'finish' -Body '{}'
                $waitDone = (Get-Date).AddSeconds(35)
                $stFin = $null
                while ((Get-Date) -lt $waitDone) {
                    [SpecfloorTestStream]::CallUpdateCapture($ui2)
                    $stFin = (Invoke-Ui2Http -Method 'GET' -Route 'status').Body | ConvertFrom-Json
                    if ($stFin.phase -eq 'done' -or $stFin.phase -eq 'ready') { break }
                    Start-Sleep -Milliseconds 250
                }
                if ($stFin.phase -ne 'done') { throw ('E2E attach finish failed: ' + $stFin.error + ' ' + $stFin.diagnostics) }
                $rFinal = Invoke-Ui2Http -Method 'GET' -Route ('result?seq=' + $stFin.sequence + '&lang=en')
                if ($rFinal.Body -notmatch 'Steam Store Requirements' -or $rFinal.Body -notmatch ' / AMD ' -or $rFinal.Body -notmatch ' / Radeon ') {
                    throw 'E2E final HTML missing bilingual headings or vendor-paired models'
                }
                Write-Output '[win] Interactive E2E (relaunch detect + UTF-8 diagnostics + ETW GPU attach + bilingual report): PASS'
            } else {
                Start-Sleep -Seconds 2
                $null = Invoke-Ui2Http -Method 'POST' -Route 'cancel' -Body '{}'
                $waitStop = (Get-Date).AddSeconds(25)
                while ((Get-Date) -lt $waitStop) {
                    [SpecfloorTestStream]::CallUpdateCapture($ui2)
                    $stStop = (Invoke-Ui2Http -Method 'GET' -Route 'status').Body | ConvertFrom-Json
                    if ($stStop.phase -eq 'ready') { break }
                    Start-Sleep -Milliseconds 250
                }
                if ($liveProc.HasExited) { throw 'E2E cancel unexpectedly killed attached game process' }
                Write-Output '[win] Interactive E2E (relaunch detect + UTF-8 diagnostics + --pid attach/cancel, no HW GPU): PASS'
            }
        } finally {
            if ($liveProc -and !$liveProc.HasExited) {
                try { $liveProc.Kill() } catch {}
            }
            if ($ui2Workspace -and (Test-Path -LiteralPath $ui2Workspace)) {
                Remove-Item -LiteralPath $ui2Workspace -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
    } else {
        Write-Output '[win] Session 0: skipped interactive relaunch E2E (runs in interactive Windows / CI)'
    }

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
                f"[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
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
