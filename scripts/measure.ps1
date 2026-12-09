$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$ProgressPreference = 'SilentlyContinue'
$owner = $null
$uiOwner = $null
$progressPath = $env:SPECFLOOR_UI_PROGRESS
$cancelPath = $env:SPECFLOOR_UI_CANCEL
$finishPath = $env:SPECFLOOR_UI_FINISH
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
    if ($key -notin @('--exe','--pid','--duration','--throttle-cpu-cores','--throttle-cpu-pct','--warmup','--output','--etw','--until-exit','--max-duration') -or $options.ContainsKey($key)) {
        throw "Unknown or duplicate option $key"
    }
    $options[$key] = $args[$i+1]
}
$image = (Get-Item -LiteralPath $options['--exe']).FullName
if ([IO.Path]::GetExtension($image) -ine '.exe') { throw '--exe must refer to an executable file' }
$duration = 30
if ($options.ContainsKey('--duration')) { $duration = [int]$options['--duration'] }
$untilExit = $options['--until-exit'] -eq 'true'
if ($options.ContainsKey('--etw') -and $options['--etw'] -notin @('auto','off')) { throw 'Expected --etw auto or off.' }
if (($options.ContainsKey('--until-exit') -and !$untilExit) -or
    ($untilExit -and ($options.ContainsKey('--duration') -or $options.ContainsKey('--warmup'))) -or
    (!$untilExit -and $options.ContainsKey('--max-duration'))) { throw 'Choose --duration or --until-exit with optional --max-duration.' }
if ($untilExit) {
    $duration = 1800
    if ($options.ContainsKey('--max-duration')) { $duration = [int]$options['--max-duration'] }
}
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
$image = [SpecfloorJob]::LongPath($image)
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
    cpu_busy_p75_ms = $null
    cpu_busy_p90_ms = $null
    active_gpu = $null
    active_gpu_vram_bytes = $null
    capture_width = $null
    capture_height = $null
    gpu_samples = 0
    peak_effective_threads = 0.0
    effective_threads_p90 = $null
    peak_thread_pct = $null
    thread_p90_pct = $null
    peak_second_thread_pct = $null
    fps = $null
    frame_time_ms = $null
    frame_mean_ms = $null
    frame_relative_variance = $null
    throttle_logical_processors = $cores
    throttle_pct = $percent
    early_exit = $false
    visible_samples = 0
    frame_samples = $null
    sampling_start_seconds = $null
    capture_end = $null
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
$threadSamples = [Collections.Generic.List[double]]::new()
$effectiveSamples = [Collections.Generic.List[double]]::new()
$resolutionCounts = @{}
$adapterActivity = @{}
$adapterMemory = @{}
$snapshots = [Collections.Generic.List[object]]::new()
$visibleWindows = @{}
$visibleRendering = $false
$qpcMilliseconds = 1000.0 / [Diagnostics.Stopwatch]::Frequency
$qpcOrigin = 0.0
$samplingStart = 0.0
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

function Publish-Progress($stage) {
    if (!$progressPath) { return }
    $status = @{
        stage = $stage; elapsed = [int][Math]::Floor($clock.Elapsed.TotalSeconds)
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

function Stop-FrameTrace {
    if (!$trace -or $trace.HasExited) { return }
    & (Join-Path $system 'logman.exe') stop $traceSession -ets 2>$null | Out-Null
    if (!$trace.WaitForExit(2200)) {
        $trace.Kill()
        [void]$trace.WaitForExit(1000)
    }
}

function Select-VisibleSamples {
    $visible = @($snapshots | Where-Object { $_.Visible.Count })
    if ($visible.Count -lt 3 -or ($visible[-1].At - $visible[0].At) -lt 2) { return $false }
    $cutoff = $visible[0].At + 8
    $settled = @($visible | Where-Object { $_.At -ge $cutoff })
    if ($settled.Count -ge 8 -and ($settled[-1].At - $settled[0].At) -ge 8) { $visible = $settled }
    $script:samplingStart = $visible[0].At
    $result.sampling_start_seconds = [Math]::Round($samplingStart, 3)
    $result.samples = $visible.Count
    $result.visible_samples = $visible.Count
    $result.peak_private_bytes = 0L
    $result.peak_working_set_bytes = 0L
    $result.peak_dedicated_vram_bytes = $null
    $result.peak_gpu_engine_pct = $null
    $result.peak_thread_pct = $null
    $result.peak_second_thread_pct = $null
    $result.peak_effective_threads = 0.0
    $engineSamples.Clear()
    $threadSamples.Clear()
    $effectiveSamples.Clear()
    $resolutionCounts.Clear()
    $adapterActivity.Clear()
    $adapterMemory.Clear()
    $prior = @{}
    foreach ($sample in $visible) {
        if ($sample.Rendering) { $script:visibleRendering = $true }
        $result.peak_private_bytes = [Math]::Max($result.peak_private_bytes, $sample.Private)
        $result.peak_working_set_bytes = [Math]::Max($result.peak_working_set_bytes, $sample.Working)
        if ($sample.Vram -ne $null) {
            $result.peak_dedicated_vram_bytes = [Math]::Max([long]$result.peak_dedicated_vram_bytes, $sample.Vram)
        }
        if ($sample.Gpu -ne $null) {
            $engineSamples.Add($sample.Gpu)
            $result.peak_gpu_engine_pct = [Math]::Max([double]$result.peak_gpu_engine_pct, $sample.Gpu)
        }
        if ($sample.Resolution) {
            $resolutionCounts[$sample.Resolution] = [int]$resolutionCounts[$sample.Resolution] + 1
        }
        foreach ($luid in $sample.Adapters.Keys) { $adapterActivity[$luid] += $sample.Adapters[$luid] }
        foreach ($luid in $sample.AdapterMemory.Keys) {
            $adapterMemory[$luid] = [Math]::Max([long]$adapterMemory[$luid], [long]$sample.AdapterMemory[$luid])
        }
        foreach ($id in $sample.Visible.Keys) {
            if (!$visibleWindows.ContainsKey($id)) { $visibleWindows[$id] = [Collections.Generic.List[object]]::new() }
            $windows = $visibleWindows[$id]
            if ($prior[$id] -eq $sample.Index - 1 -and $windows.Count) {
                $windows[$windows.Count - 1].End = $sample.At
            } else {
                $windows.Add(@{ Start = $sample.At; End = $sample.At })
            }
            $prior[$id] = $sample.Index
        }
        $result.peak_effective_threads = [Math]::Max($result.peak_effective_threads, $sample.Effective)
        if ($sample.Effective -gt 0) { $effectiveSamples.Add($sample.Effective) }
        if ($sample.SecondThread -ne $null) {
            $result.peak_second_thread_pct = [Math]::Max([double]$result.peak_second_thread_pct, $sample.SecondThread)
        }
        if ($sample.Thread -ne $null) {
            $result.peak_thread_pct = [Math]::Max([double]$result.peak_thread_pct, $sample.Thread)
            $threadSamples.Add($sample.Thread)
        }
    }
    $result.gpu_samples = $engineSamples.Count
    return $true
}

function Read-FrameTrace {
    if (!$traceCsv -or !(Test-Path -LiteralPath $traceCsv -PathType Leaf)) { return }
    $streams = @{}
    $windowIndexes = @{}
    Import-Csv -LiteralPath $traceCsv | ForEach-Object {
        if ($_.ProcessID -match '^\d+$' -and $tracePids.Contains([int]$_.ProcessID)) {
            $id = [int]$_.ProcessID
            if ($untilExit) {
                if (!$visibleWindows.ContainsKey($id) -or !$_.CPUStartQPCTime) { return }
                $at = ([double]$_.CPUStartQPCTime - $qpcOrigin) / 1000.0
                $windows = $visibleWindows[$id]
                $index = [int]$windowIndexes[$id]
                while ($index -lt $windows.Count -and $windows[$index].End -lt $at) { $index++ }
                $windowIndexes[$id] = $index
                if ($index -ge $windows.Count -or $windows[$index].Start -gt $at) { return }
            }
            $displayed = 0.0
            $culture = [Globalization.CultureInfo]::InvariantCulture
            $style = [Globalization.NumberStyles]::Float
            if ([double]::TryParse($_.DisplayedTime, $style, $culture, [ref]$displayed) -and $displayed -gt 0) {
                $key = "$($_.ProcessID)/$($_.SwapChainAddress)"
                if (!$streams.ContainsKey($key)) {
                    $streams[$key] = @{
                        Count = 0
                        Total = 0.0
                        Squares = 0.0
                        Busy = [Collections.Generic.List[double]]::new()
                        CpuBusy = [Collections.Generic.List[double]]::new()
                    }
                }
                $stream = $streams[$key]
                $stream.Count++
                $stream.Total += $displayed
                $stream.Squares += $displayed * $displayed
                $busy = 0.0
                $busyValue = if ($null -ne $_.GPUBusy) { $_.GPUBusy } else { $_.MsGPUBusy }
                if ([double]::TryParse($busyValue, $style, $culture, [ref]$busy) -and $busy -gt 0) {
                    $stream.Busy.Add($busy)
                }
                $cpuBusy = 0.0
                $cpuBusyValue = if ($null -ne $_.CPUBusy) { $_.CPUBusy } else { $_.MsCPUBusy }
                if ([double]::TryParse($cpuBusyValue, $style, $culture, [ref]$cpuBusy) -and $cpuBusy -gt 0) {
                    $stream.CpuBusy.Add($cpuBusy)
                }
            }
        }
    }
    $best = $streams.Values | Sort-Object Count -Descending | Select-Object -First 1
    if ($best -and $best.Count -ge 10 -and $best.Total -ge 1000) {
        $result.frame_samples = $best.Count
        $mean = $best.Total / $best.Count
        $result.frame_mean_ms = $mean
        $result.frame_relative_variance = [Math]::Max(0.0, $best.Squares / $best.Count / ($mean * $mean) - 1.0)
        $result.frame_time_ms = $mean
        $result.fps = 1000.0 / $result.frame_time_ms
        if ($best.Busy.Count -ge 10 -and $best.Busy.Count -ge $best.Count * 0.75) {
            $best.Busy.Sort()
            $result.gpu_busy_p75_ms = $best.Busy[[int]([Math]::Ceiling($best.Busy.Count * 0.75) - 1)]
            $result.gpu_busy_p90_ms = $best.Busy[[int]([Math]::Ceiling($best.Busy.Count * 0.9) - 1)]
        }
        if ($best.CpuBusy.Count -ge 10 -and $best.CpuBusy.Count -ge $best.Count * 0.75) {
            $best.CpuBusy.Sort()
            $result.cpu_busy_p75_ms = $best.CpuBusy[[int]([Math]::Ceiling($best.CpuBusy.Count * 0.75) - 1)]
            $result.cpu_busy_p90_ms = $best.CpuBusy[[int]([Math]::Ceiling($best.CpuBusy.Count * 0.9) - 1)]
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

    $qpcOrigin = [Diagnostics.Stopwatch]::GetTimestamp() * $qpcMilliseconds
    $clock.Start()
    $result.capture_end = if ($untilExit) { 'limit' } else { 'duration' }
    while ($clock.Elapsed.TotalSeconds -lt ($duration + $warmup)) {
        Assert-CaptureOwner
        if ($untilExit -and $finishPath -and [IO.File]::Exists($finishPath)) {
            $result.capture_end = 'manual'
            break
        }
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
        if (!$members.Count) {
            $result.early_exit = !$untilExit
            $result.capture_end = 'process_exit'
            break
        }
        $now = $clock.Elapsed.TotalSeconds
        if ($now -lt $warmup) {
            Publish-Progress 'warmup'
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
                    if ($untilExit) { $arguments += @('--qpc_time_ms', '--exclude_dropped') }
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
        $visible = @{}
        $sampleResolution = $null
        $samplePixels = 0L
        $threadPeak = $null
        $secondThread = $null
        $dedicated = $null
        $sampleAdapters = @{}
        $sampleMemory = @{}
        $rendering = $false
        foreach ($member in $members) {
            $proc = Get-Process -Id $member -ErrorAction SilentlyContinue
            if (!$proc) { continue }
            try {
                $identity = "$member/$($proc.StartTime.Ticks)"
                $time = $proc.TotalProcessorTime.TotalSeconds
                $private += $proc.PrivateMemorySize64
                $working += $proc.WorkingSet64
                if ([SpecfloorJob]::Visible($proc.MainWindowHandle)) {
                    $visible[$member] = $true
                    $size = [SpecfloorJob]::ClientSize($proc.MainWindowHandle)
                    if ($size) {
                        $pixels = [long]$size[0] * [long]$size[1]
                        if ($pixels -gt $samplePixels) {
                            $samplePixels = $pixels
                            $sampleResolution = "$($size[0])x$($size[1])"
                        }
                    }
                }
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
                            if ($null -eq $threadPeak -or $util -ge $threadPeak) {
                                $secondThread = $threadPeak
                                $threadPeak = $util
                            } elseif ($null -eq $secondThread -or $util -gt $secondThread) {
                                $secondThread = $util
                            }
                        }
                    } catch [ComponentModel.Win32Exception] {}
                }
            } catch [InvalidOperationException] {
            } catch [ComponentModel.Win32Exception] {
            } finally { $proc.Dispose() }
        }
        if ($null -ne $threadPeak) {
            $result.peak_thread_pct = [Math]::Max([double]$result.peak_thread_pct, $threadPeak)
            $threadSamples.Add($threadPeak)
        }
        if ($null -ne $secondThread) {
            $result.peak_second_thread_pct = [Math]::Max([double]$result.peak_second_thread_pct, $secondThread)
        }
        $previous = $current
        $previousThreads = $threads
        if ($current.Count) {
            $result.samples++
            if ($visible.Count) { $result.visible_samples++ }
            if ($sampleResolution) {
                $resolutionCounts[$sampleResolution] = [int]$resolutionCounts[$sampleResolution] + 1
            }
            $result.peak_private_bytes = [Math]::Max($result.peak_private_bytes, $private)
            $result.peak_working_set_bytes = [Math]::Max($result.peak_working_set_bytes, $working)
            $result.peak_effective_threads = [Math]::Max($result.peak_effective_threads, $effective)
            if ($effective -gt 0) { $effectiveSamples.Add($effective) }
        }

        $runningGpu = $null
        $filter = ($members | ForEach-Object { "Name LIKE 'pid[_]$($_)[_]%' " }) -join ' OR '
        try {
            $memory = @(Get-CimInstance -Class Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -Filter $filter -OperationTimeoutSec 3)
            if ($memory.Count) {
                $dedicated = [long](($memory | Measure-Object -Property DedicatedUsage -Sum).Sum)
                $result.peak_dedicated_vram_bytes = [Math]::Max([long]$result.peak_dedicated_vram_bytes, $dedicated)
                foreach ($entry in $memory) {
                    if ($entry.Name -match '(luid_0x[0-9a-f]+_0x[0-9a-f]+)_') {
                        $luid = $Matches[1]
                        $used = [long]$entry.DedicatedUsage
                        $adapterMemory[$luid] = [Math]::Max([long]$adapterMemory[$luid], $used)
                        $sampleMemory[$luid] = [Math]::Max([long]$sampleMemory[$luid], $used)
                    }
                }
            }
            $engine = @(Get-CimInstance -Class Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -Filter $filter -OperationTimeoutSec 3)
            if ($engine.Count) {
                if ($untilExit -and $visible.Count -gt 0) {
                    foreach ($counter in $engine) {
                        if ($counter.Name -match '^pid_(\d+)_.*_engtype_3D$' -and
                            ($counter.UtilizationPercentage -gt 0 -or ($null -ne $dedicated -and $dedicated -ge 16777216L))) {
                            $rendering = $true
                            break
                        }
                    }
                }
                $busiest = 0.0
                foreach ($group in ($engine | Group-Object { $_.Name -replace '^pid_\d+_','' })) {
                    $utilization = ($group.Group | Measure-Object UtilizationPercentage -Sum).Sum
                    $busiest = [Math]::Max($busiest, $utilization)
                    if ($group.Name -match '^(luid_0x[0-9a-f]+_0x[0-9a-f]+)_') {
                        $luid = $Matches[1]
                        $adapterActivity[$luid] += $utilization
                        $sampleAdapters[$luid] += $utilization
                    }
                }
                $runningGpu = [Math]::Min(100.0, $busiest)
                $result.peak_gpu_engine_pct = [Math]::Max([double]$result.peak_gpu_engine_pct, [Math]::Min(100.0,$busiest))
                $result.gpu_samples++
                $engineSamples.Add([Math]::Min(100.0, $busiest))
            }
        } catch [Microsoft.Management.Infrastructure.CimException] {}
        if ($untilExit -and $current.Count) {
            $snapshots.Add(@{ At = $now; Index = $snapshots.Count; Visible = $visible
                Rendering = $rendering; Resolution = $sampleResolution
                Private = $private; Working = $working; Vram = $dedicated; Gpu = $runningGpu
                Thread = $threadPeak; SecondThread = $secondThread; Effective = $effective
                Adapters = $sampleAdapters; AdapterMemory = $sampleMemory })
        }
        if ($progressPath -and $now -ge $nextLive) {
            Read-LiveFrames
            $nextLive = $now + 1.0
        }
        Publish-Progress 'capture'
        Start-Sleep -Milliseconds 300
    }
    Assert-CaptureOwner
    Publish-Progress 'finalizing'
    if ($untilExit -and !(Select-VisibleSamples)) { exit 4 }
    if ($started) { $result.seconds = [Math]::Round($clock.Elapsed.TotalSeconds - $result.seconds, 3) }
    if (!$result.samples) { throw 'No process samples collected. Run in the interactive session and check the game launch.' }
    if ($engineSamples.Count -ge 4) {
        $engineSamples.Sort()
        $result.gpu_engine_p75_pct = $engineSamples[[int]([Math]::Ceiling($engineSamples.Count * 0.75) - 1)]
    }
    if ($threadSamples.Count -ge 8) {
        $threadSamples.Sort()
        $result.thread_p90_pct = $threadSamples[[int]([Math]::Ceiling($threadSamples.Count * 0.9) - 1)]
    }
    if ($effectiveSamples.Count -ge 8) {
        $effectiveSamples.Sort()
        $result.effective_threads_p90 = $effectiveSamples[[int]([Math]::Ceiling($effectiveSamples.Count * 0.9) - 1)]
    }
    if ($resolutionCounts.Count) {
        $dominantResolution = ($resolutionCounts.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 1).Key
        if ($dominantResolution -match '^(\d+)x(\d+)$') {
            $result.capture_width = [int]$Matches[1]
            $result.capture_height = [int]$Matches[2]
        }
    }
    $chosenLuid = $null
    if ($adapterActivity.Count) {
        $orderedAdapters = @($adapterActivity.GetEnumerator() | Sort-Object Value -Descending)
        if ($orderedAdapters[0].Value -gt 0 -and ($orderedAdapters.Count -eq 1 -or
            $orderedAdapters[0].Value -gt 4 * $orderedAdapters[1].Value)) {
            $chosenLuid = $orderedAdapters[0].Key
        }
    }
    if (!$chosenLuid -and $adapterMemory.Count) {
        $orderedMem = @($adapterMemory.GetEnumerator() | Sort-Object Value -Descending)
        if ($orderedMem[0].Value -gt 0 -and ($orderedMem.Count -eq 1 -or
            $orderedMem[0].Value -gt 4 * $orderedMem[1].Value)) {
            $chosenLuid = $orderedMem[0].Key
        }
    }
    if ($chosenLuid) {
        $luid = $chosenLuid.Split('_')
        $high = [Convert]::ToUInt32($luid[1], 16)
        $low = [Convert]::ToUInt32($luid[2], 16)
        $result.active_gpu = [SpecfloorJob]::AdapterName($high, $low)
        $vramBytes = [SpecfloorJob]::AdapterVram($high, $low)
        if ($vramBytes -gt 0) { $result.active_gpu_vram_bytes = [long]$vramBytes }
    }
    if ($trace) {
        try {
            if ($untilExit) {
                Stop-FrameTrace
                Read-FrameTrace
            } elseif ($trace.WaitForExit(3500)) { Read-FrameTrace }
        } catch { [Console]::Error.WriteLine('ETW frame data unavailable') }
    }
    if ($untilExit -and $options['--etw'] -ne 'off' -and !$result.fps -and !$visibleRendering) { exit 4 }
    Assert-CaptureOwner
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
