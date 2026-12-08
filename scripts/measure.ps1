$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$ProgressPreference = 'SilentlyContinue'
$owner = $null
$encodedInvocation = $args.Count -eq 1
if ($encodedInvocation) {
    $args = [string[]](ConvertFrom-Json -InputObject ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($args[0]))))
}
$options = @{}
if ($args.Count % 2) { throw 'Expected option/value pairs' }
for ($i = 0; $i -lt $args.Count; $i += 2) {
    $key = $args[$i]
    if ($key -notin @('--exe','--pid','--duration','--throttle-cpu-cores','--throttle-cpu-pct','--warmup','--output') -or $options.ContainsKey($key)) {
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
try {
    if ($encodedInvocation) {
        $hostProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$PID"
        $owner = Get-Process -Id $hostProcess.ParentProcessId
        $null = $owner.Handle
    }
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
        if ($owner -and $owner.HasExited) { throw 'Measurement cancelled because its CLI process exited' }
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
        if ($now -lt $warmup) { Start-Sleep -Milliseconds 200; continue }
        if (!$started) { $started = $true; $result.seconds = $now }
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
                    $busiest = [Math]::Max($busiest, ($group.Group | Measure-Object UtilizationPercentage -Sum).Sum)
                }
                $result.peak_gpu_engine_pct = [Math]::Max([double]$result.peak_gpu_engine_pct, [Math]::Min(100.0,$busiest))
                $result.gpu_samples++
            }
        } catch [Microsoft.Management.Infrastructure.CimException] {}
        Start-Sleep -Milliseconds 300
    }
    if ($started) { $result.seconds = [Math]::Round($clock.Elapsed.TotalSeconds - $result.seconds, 3) }
    if (!$result.samples) { throw 'No process samples collected. Run in the interactive session and check the game launch.' }
} finally {
    if ($job) { $job.Dispose() }
    if ($owner) { $owner.Dispose() }
}
$json = $result | ConvertTo-Json -Depth 4 -Compress
if ($options['--output']) { [IO.File]::WriteAllText([IO.Path]::GetFullPath($options['--output']), $json, [Text.UTF8Encoding]::new($false)) }
$json
