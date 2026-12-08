$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$ProgressPreference = 'SilentlyContinue'
$owner = $null
$uiOwner = $null
$progressPath = $env:SPECFLOOR_UI_PROGRESS
$cancelPath = $env:SPECFLOOR_UI_CANCEL
$liveFps = $null
$nextLive = 0.0
$liveHeader = $null
$runningGpu = $null
$encodedInvocation = $args.Count -eq 1
if ($encodedInvocation) {
    $args = [string[]](ConvertFrom-Json -InputObject ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($args[0]))))
}
$options = @{}
if ($args.Count % 2) { throw 'Expected option/value pairs' }
for ($i = 0; $i -lt $args.Count; $i += 2) {
    $key = $args[$i]
    if ($key -notin @('--exe','--pid','--duration','--throttle-cpu-cores','--throttle-cpu-pct','--warmup','--output','--etw') -or $options.ContainsKey($key)) {
        throw "Unknown or duplicate option $key"
    }
    $options[$key] = $args[$i+1]
}
$image = (Get-Item -LiteralPath $options['--exe']).FullName
if ([IO.Path]::GetExtension($image) -ine '.exe') { throw '--exe must refer to an executable file' }
$duration = 30
if ($options.ContainsKey('--duration')) { $duration = [int]$options['--duration'] }
$warmup = 0
if ($options.ContainsKey('--warmup')) { $warmup = [int]$options['--warmup'] }
$attach = [int]$options['--pid']
$cores = [int]$options['--throttle-cpu-cores']
$percent = [int]$options['--throttle-cpu-pct']
if ($duration -lt 2 -or $duration -gt 3600 -or $warmup -lt 0 -or $warmup -gt 300 -or
    ($options.ContainsKey('--pid') -and $attach -le 0) -or
    ($options.ContainsKey('--throttle-cpu-cores') -and $cores -lt 1) -or
    ($options.ContainsKey('--throttle-cpu-pct') -and ($percent -lt 1 -or $percent -gt 100)) -or
    ($attach -and ($cores -or $percent))) { throw 'Invalid duration, PID, or throttle. Throttle requires launching the process.' }

Add-Type -Path (Join-Path $PSScriptRoot 'WindowsJob.cs')
$cpu = @(Get-CimInstance Win32_Processor)
$gpus = @(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name)
$os = Get-CimInstance Win32_OperatingSystem
$result = [ordered]@{
    schema = 1
    cpu = ($cpu.Name -join ' / ').Trim()
    logical_processors = [int](($cpu | Measure-Object NumberOfLogicalProcessors -Sum).Sum)
    physical_cores = [int](($cpu | Measure-Object NumberOfCores -Sum).Sum)
    gpus = [string[]]$gpus
    os = [string]$os.Caption
    seconds = 0.0
    samples = 0
    peak_private_bytes = 0L
    peak_working_set_bytes = 0L
    peak_dedicated_vram_bytes = $null
    peak_gpu_engine_pct = $null
    gpu_engine_p75_pct = $null
    gpu_busy_p75_ms = $null
    gpu_busy_p90_ms = $null
    active_gpu = $null
    gpu_samples = 0
    peak_effective_threads = 0.0
    peak_thread_pct = $null
    fps = $null
    frame_time_ms = $null
    throttle_logical_processors = $cores
    throttle_pct = $percent
    early_exit = $false
    visible_samples = 0
}
$job = $null
$rootStart = $null
$known = @{}
$previous = @{}
$previousThreads = @{}
$clock = [Diagnostics.Stopwatch]::new()
$last = 0.0
$started = $false
$engineSamples = [Collections.Generic.List[double]]::new()
$adapterActivity = @{}
$tracePids = [Collections.Generic.HashSet[int]]::new()
$trace = $null
$traceSession = $null
$traceDir = $null
$traceCsv = $null
$presentMon = Join-Path $PSScriptRoot 'PresentMon.exe'
$system = [Environment]::SystemDirectory
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
$canTrace = $options['--etw'] -eq 'auto' -and
    $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -and
    (Test-Path -LiteralPath $presentMon -PathType Leaf)

function Assert-CaptureOwner {
    if (($owner -and $owner.HasExited) -or ($uiOwner -and $uiOwner.HasExited) -or
        ($cancelPath -and [IO.File]::Exists($cancelPath))) { throw 'Measurement cancelled' }
}

function Read-LiveFrames {
    if (!$traceCsv -or ![IO.File]::Exists($traceCsv)) { return }
    try {
        if (!$script:liveHeader) {
            $line = Get-Content -LiteralPath $traceCsv -TotalCount 1
            if (!$line) { return }
            $script:liveHeader = $line.Split(',')
        }
        $frames = Get-Content -LiteralPath $traceCsv -Tail 360 | ConvertFrom-Csv -Header $script:liveHeader
        $groups = @{}
        foreach ($frame in $frames) {
            $ms = 0.0
            if ($frame.ProcessID -match '^\d+$' -and $tracePids.Contains([int]$frame.ProcessID) -and
                [double]::TryParse($frame.DisplayedTime, [Globalization.NumberStyles]::Float,
                    [Globalization.CultureInfo]::InvariantCulture, [ref]$ms) -and $ms -gt 0) {
                $key = "$($frame.ProcessID)/$($frame.SwapChainAddress)"
                if (!$groups.ContainsKey($key)) { $groups[$key] = @{ Count = 0; Total = 0.0 } }
                $groups[$key].Count++
                $groups[$key].Total += $ms
            }
        }
        $best = $groups.Values | Sort-Object Count -Descending | Select-Object -First 1
        if ($best -and $best.Count -ge 10) { $script:liveFps = 1000.0 * $best.Count / $best.Total }
    } catch [IO.IOException] {}
}

function Publish-Progress($stage, $remaining, $total) {
    if (!$progressPath) { return }
    $status = @{
        stage = $stage; remaining = [int][Math]::Ceiling([Math]::Max(0, $remaining)); total = $total
        ram = $(if ($result.samples) { $result.peak_working_set_bytes })
        vram = $result.peak_dedicated_vram_bytes; gpu = $runningGpu; fps = $liveFps
    } | ConvertTo-Json -Compress
    try {
        $temporary = $progressPath + '.tmp'
        [IO.File]::WriteAllText($temporary, $status, [Text.UTF8Encoding]::new($false))
        if ([IO.File]::Exists($progressPath)) { [IO.File]::Replace($temporary, $progressPath, [NullString]::Value) }
        else { [IO.File]::Move($temporary, $progressPath) }
    } catch [IO.IOException] {}
}

function Read-FrameTrace {
    if (!$traceCsv -or !(Test-Path -LiteralPath $traceCsv -PathType Leaf)) { return }
    $streams = @{}
    Import-Csv -LiteralPath $traceCsv | ForEach-Object {
        if ($_.ProcessID -match '^\d+$' -and $tracePids.Contains([int]$_.ProcessID)) {
            $displayed = 0.0
            $culture = [Globalization.CultureInfo]::InvariantCulture
            $style = [Globalization.NumberStyles]::Float
            if ([double]::TryParse($_.DisplayedTime, $style, $culture, [ref]$displayed) -and $displayed -gt 0) {
                $key = "$($_.ProcessID)/$($_.SwapChainAddress)"
                if (!$streams.ContainsKey($key)) {
                    $streams[$key] = @{
                        Count = 0
                        Total = 0.0
                        Busy = [Collections.Generic.List[double]]::new()
                    }
                }
                $stream = $streams[$key]
                $stream.Count++
                $stream.Total += $displayed
                $busy = 0.0
                if ([double]::TryParse($_.GPUBusy, $style, $culture, [ref]$busy) -and $busy -gt 0) {
                    $stream.Busy.Add($busy)
                }
            }
        }
    }
    $best = $streams.Values | Sort-Object Count -Descending | Select-Object -First 1
    if ($best -and $best.Count -ge 10 -and $best.Total -ge 1000) {
        $result.frame_time_ms = $best.Total / $best.Count
        $result.fps = 1000.0 / $result.frame_time_ms
        if ($best.Busy.Count -ge 10 -and $best.Busy.Count -ge $best.Count * 0.75) {
            $best.Busy.Sort()
            $result.gpu_busy_p75_ms = $best.Busy[[int]([Math]::Ceiling($best.Busy.Count * 0.75) - 1)]
            $result.gpu_busy_p90_ms = $best.Busy[[int]([Math]::Ceiling($best.Busy.Count * 0.9) - 1)]
        }
    }
}
try {
    if ($encodedInvocation) {
        $hostProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$PID"
        $owner = Get-Process -Id $hostProcess.ParentProcessId
        $null = $owner.Handle
    }
    if ($progressPath) {
        $uiOwner = Get-Process -Id ([int]$env:SPECFLOOR_UI_OWNER)
        $null = $uiOwner.Handle
        if ($uiOwner.StartTime.Ticks -ne [long]$env:SPECFLOOR_UI_OWNER_TICKS) { throw 'Measurement owner exited' }
    }
    Assert-CaptureOwner
    if ($attach) {
        if ([SpecfloorJob]::Image($attach) -ine $image) { throw 'PID executable does not match --exe' }
        $root = Get-CimInstance Win32_Process -Filter "ProcessId=$attach"
        if (!$root) { throw 'PID no longer exists' }
        $rootStart = $root.CreationDate
    } else {
        $job = [SpecfloorJob]::Open($cores, $percent)
        $attach = [SpecfloorJob]::Launch($job, $image, [IO.Path]::GetDirectoryName($image))
    }

    $clock.Start()
    while ($clock.Elapsed.TotalSeconds -lt ($duration + $warmup)) {
        Assert-CaptureOwner
        if ($job) {
            $members = @([SpecfloorJob]::Members($job) | ForEach-Object { [int]$_ })
        } else {
            $snapshot = @(Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,CreationDate)
            $live = @{}
            foreach ($p in $snapshot) {
                $id = [int]$p.ProcessId
                if (($id -eq $attach -and $p.CreationDate -eq $rootStart) -or
                    ($known.ContainsKey($id) -and $known[$id] -eq $p.CreationDate)) {
                    $live[$id] = $p.CreationDate
                }
            }
            do {
                $before = $live.Count
                foreach ($p in $snapshot) {
                    $id = [int]$p.ProcessId
                    $parent = [int]$p.ParentProcessId
                    if (!$live.ContainsKey($id) -and $live.ContainsKey($parent) -and
                        $p.CreationDate -ge $live[$parent]) { $live[$id] = $p.CreationDate }
                }
            } while ($live.Count -ne $before)
            $known = $live
            $members = @($live.Keys)
        }
        if (!$members.Count) { $result.early_exit = $true; break }
        $now = $clock.Elapsed.TotalSeconds
        if ($now -lt $warmup) {
            Publish-Progress 'warmup' ($warmup - $now) $warmup
            Start-Sleep -Milliseconds 200
            continue
        }
        if (!$started) {
            $started = $true
            $result.seconds = $now
            if ($canTrace) {
                try {
                    $traceSession = 'specfloor-' + [Guid]::NewGuid().ToString('N')
                    $traceDir = Join-Path ([IO.Path]::GetTempPath()) $traceSession
                    [void][IO.Directory]::CreateDirectory($traceDir)
                    $traceCsv = Join-Path $traceDir 'frames.csv'
                    $arguments = @('--session_name', $traceSession, '--timed', $duration, '--terminate_after_timed',
                        '--v2_metrics', '--no_track_input', '--no_console_stats', '--output_stdout')
                    $capture = @{
                        FilePath = $presentMon
                        ArgumentList = $arguments
                        WindowStyle = 'Hidden'
                        RedirectStandardOutput = $traceCsv
                        RedirectStandardError = (Join-Path $traceDir 'stderr')
                        PassThru = $true
                    }
                    $trace = Start-Process @capture
                    $null = $trace.Handle
                } catch {
                    [Console]::Error.WriteLine("ETW capture unavailable: $($_.Exception.Message)")
                }
            }
        }
        foreach ($member in $members) { [void]$tracePids.Add($member) }
        $elapsed = $now - $last
        $last = $now
        $current = @{}
        $threads = @{}
        $private = 0L
        $working = 0L
        $effective = 0.0
        $visible = $false
        foreach ($member in $members) {
            $proc = Get-Process -Id $member -ErrorAction SilentlyContinue
            if (!$proc) { continue }
            try {
                $identity = "$member/$($proc.StartTime.Ticks)"
                $time = $proc.TotalProcessorTime.TotalSeconds
                $private += $proc.PrivateMemorySize64
                $working += $proc.WorkingSet64
                $visible = $visible -or ($proc.MainWindowHandle -ne [IntPtr]::Zero)
                $current[$identity] = $time
                if ($elapsed -gt 0 -and $previous.ContainsKey($identity)) {
                    $effective += ($time - $previous[$identity]) / $elapsed
                }
                foreach ($thread in $proc.Threads) {
                    try {
                        $tid = "$identity/$($thread.Id)/$($thread.StartTime.Ticks)"
                        $total = $thread.TotalProcessorTime.TotalSeconds
                        $threads[$tid] = $total
                        if ($elapsed -gt 0 -and $previousThreads.ContainsKey($tid)) {
                            $util = [Math]::Min(100.0, [Math]::Max(0.0, ($total - $previousThreads[$tid]) * 100 / $elapsed))
                            $result.peak_thread_pct = [Math]::Max([double]$result.peak_thread_pct, $util)
                        }
                    } catch [ComponentModel.Win32Exception] {}
                }
            } catch [InvalidOperationException] {
            } catch [ComponentModel.Win32Exception] {
            } finally { $proc.Dispose() }
        }
        $previous = $current
        $previousThreads = $threads
        if ($current.Count) {
            $result.samples++
            if ($visible) { $result.visible_samples++ }
            $result.peak_private_bytes = [Math]::Max($result.peak_private_bytes, $private)
            $result.peak_working_set_bytes = [Math]::Max($result.peak_working_set_bytes, $working)
            $result.peak_effective_threads = [Math]::Max($result.peak_effective_threads, $effective)
        }

        $runningGpu = $null
        $filter = ($members | ForEach-Object { "Name LIKE 'pid[_]$($_)[_]%' " }) -join ' OR '
        try {
            $memory = @(Get-CimInstance -Class Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -Filter $filter -OperationTimeoutSec 3)
            if ($memory.Count) {
                $total = ($memory | Measure-Object -Property DedicatedUsage -Sum).Sum
                $result.peak_dedicated_vram_bytes = [Math]::Max([long]$result.peak_dedicated_vram_bytes, [long]$total)
            }
            $engine = @(Get-CimInstance -Class Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -Filter $filter -OperationTimeoutSec 3)
            if ($engine.Count) {
                $busiest = 0.0
                foreach ($group in ($engine | Group-Object { $_.Name -replace '^pid_\d+_','' })) {
                    $utilization = ($group.Group | Measure-Object UtilizationPercentage -Sum).Sum
                    $busiest = [Math]::Max($busiest, $utilization)
                    if ($group.Name -match '^(luid_0x[0-9a-f]+_0x[0-9a-f]+)_') {
                        $luid = $Matches[1]
                        $adapterActivity[$luid] += $utilization
                    }
                }
                $runningGpu = [Math]::Min(100.0, $busiest)
                $result.peak_gpu_engine_pct = [Math]::Max([double]$result.peak_gpu_engine_pct, [Math]::Min(100.0,$busiest))
                $result.gpu_samples++
                $engineSamples.Add([Math]::Min(100.0, $busiest))
            }
        } catch [Microsoft.Management.Infrastructure.CimException] {}
        if ($progressPath -and $now -ge $nextLive) {
            Read-LiveFrames
            $nextLive = $now + 1.0
        }
        Publish-Progress 'capture' ($duration + $warmup - $clock.Elapsed.TotalSeconds) $duration
        Start-Sleep -Milliseconds 300
    }
    Assert-CaptureOwner
    Publish-Progress 'finalizing' 0 $duration
    if ($started) { $result.seconds = [Math]::Round($clock.Elapsed.TotalSeconds - $result.seconds, 3) }
    if (!$result.samples) { throw 'No process samples collected. Run in the interactive session and check the game launch.' }
    if ($engineSamples.Count -ge 4) {
        $engineSamples.Sort()
        $result.gpu_engine_p75_pct = $engineSamples[[int]([Math]::Ceiling($engineSamples.Count * 0.75) - 1)]
    }
    if ($adapterActivity.Count) {
        $orderedAdapters = @($adapterActivity.GetEnumerator() | Sort-Object Value -Descending)
        if ($orderedAdapters[0].Value -gt 0 -and ($orderedAdapters.Count -eq 1 -or
            $orderedAdapters[0].Value -gt 4 * $orderedAdapters[1].Value)) {
            $luid = $orderedAdapters[0].Key.Split('_')
            $result.active_gpu = [SpecfloorJob]::AdapterName([Convert]::ToUInt32($luid[1], 16), [Convert]::ToUInt32($luid[2], 16))
        }
    }
    if ($trace) {
        try {
            if ($trace.WaitForExit(3500)) { Read-FrameTrace }
        } catch { [Console]::Error.WriteLine('ETW frame data unavailable') }
    }
} finally {
    if ($job) { $job.Dispose() }
    if ($trace) {
        try {
            if (!$trace.HasExited) {
                $trace.Kill()
                [void]$trace.WaitForExit(3000)
            }
        } catch { [Console]::Error.WriteLine('ETW process already stopped') } finally { $trace.Dispose() }
    }
    if ($traceSession) {
        & (Join-Path $system 'logman.exe') stop $traceSession -ets 2>$null | Out-Null
    }
    if ($traceDir) { Remove-Item -LiteralPath $traceDir -Recurse -Force -ErrorAction SilentlyContinue }
    if ($owner) { $owner.Dispose() }
    if ($uiOwner) { $uiOwner.Dispose() }
}
$json = $result | ConvertTo-Json -Depth 4 -Compress
if ($options['--output']) { [IO.File]::WriteAllText([IO.Path]::GetFullPath($options['--output']), $json, [Text.UTF8Encoding]::new($false)) }
$json
