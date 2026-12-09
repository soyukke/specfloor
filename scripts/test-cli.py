
import ctypes
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

cli = Path(sys.argv[1]).resolve()

def run(*args):
    completed = subprocess.run([cli, *args], encoding="utf-8", errors="replace", capture_output=True, timeout=45)
    if completed.returncode != 0:
        raise RuntimeError(f"Command failed ({completed.returncode}): {args}\nstdout: {completed.stdout}\nstderr: {completed.stderr}")
    return completed.stdout

def pe(wide):
    data = bytearray(1024)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 128)
    data[128:132] = b"PE\0\0"
    opt = 152
    optional_size = 240 if wide else 224
    struct.pack_into("<HH", data, 132, 0x8664 if wide else 0x14C, 1)
    struct.pack_into("<H", data, 148, optional_size)
    struct.pack_into("<H", data, opt, 0x20B if wide else 0x10B)
    imports = opt + (112 if wide else 96)
    struct.pack_into("<I", data, imports - 4, 16)
    struct.pack_into("<II", data, imports + 8, 0x1040, 40)
    struct.pack_into("<II", data, imports + 104, 0x10A0, 64)
    table = opt + optional_size
    data[table:table+8] = b".text\0\0\0"
    struct.pack_into("<IIII", data, table + 8, 512, 0x1000, 512, 512)
    code = bytes.fromhex("660f3a61c000 c5f877 c4e27d58c0")
    data[512:512+len(code)] = code
    struct.pack_into("<I", data, 512 + 0x40 + 12, 0x1080)
    data[512 + 0x80:512 + 0x8a] = b"d3d11.dll\0"
    struct.pack_into("<II", data, 512 + 0xa0, 1, 0x1100)
    data[512 + 0x100:512 + 0x10d] = b"vulkan-1.dll\0"
    return data

def macho():
    library = b"/System/Library/Frameworks/Metal.framework/Versions/A/Metal\0"
    length = (24 + len(library) + 7) // 8 * 8
    cmd = struct.pack("<6I", 12, length, 24, 0, 0, 0) + library
    cmd = cmd.ljust(length, b"\0")
    image = struct.pack("<8I", 0xFEEDFACF, 0x01000007, 3, 2, 1, length, 0, 0) + cmd
    return struct.pack(">7I", 0xCAFEBABE, 1, 0x01000007, 3, 28, len(image), 2) + image

sample = dict(
    schema=1, cpu="AMD Ryzen 7 9700X", logical_processors=16, physical_cores=8,
    gpus=["NVIDIA GeForce RTX 4070 Ti SUPER"], os="Windows", seconds=30.0,
    samples=29, peak_private_bytes=4060000000, peak_working_set_bytes=3300000000,
    peak_dedicated_vram_bytes=1500000000, peak_gpu_engine_pct=32.0,
    gpu_samples=26, peak_effective_threads=2.5, peak_thread_pct=65.0,
    fps=None, frame_time_ms=None, throttle_logical_processors=0, throttle_pct=0,
    early_exit=False, visible_samples=29,
)
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    build = root / "build"
    build.mkdir()
    (build / "UnityPlayer.dll").write_bytes(pe(True))
    (build / "sample.exe").write_bytes(pe(False))
    (build / "sample.dylib").write_bytes(macho())
    (build / "truncated.exe").write_bytes(b"MZ")
    inspected = json.loads(run("inspect", build))
    for key in ("pe32", "pe64", "macho64", "skipped", "storage_gb"):
        assert inspected[key] == 1, (key, inspected)
    assert inspected["bytes"] == sum(path.stat().st_size for path in build.iterdir())
    for key in ("unity", "d3d11", "vulkan", "metal", "avx_candidate", "avx2_candidate", "sse42_candidate"):
        assert inspected[key], (key, inspected)
    path = root / "sample.measurement.json"
    path.write_text(json.dumps(sample))
    unknown = json.loads(run("estimate", build, path))
    assert unknown["minimum"]["survey_gpu_known_passing_pct"] is None, unknown
    report = json.loads(run("estimate", build, path, "--assume-fps", "60", "--isa", "avx2"))
    assert report["minimum"]["cpu"] == "Intel Core i5-4690K", report
    assert report["minimum"]["cpu_intel"] == "Intel Core i5-4690K", report
    assert report["minimum"]["cpu_amd"] == "AMD Ryzen 3 1200", report
    assert report["minimum"]["gpu_nvidia"] == "GeForce GTX 1650" and report["minimum"]["gpu_amd"] == "Radeon RX 570", report
    assert report["minimum"]["storage_gb"] == 1, report
    assert report["minimum"]["ram_gib"] == 6, report
    assert 0 < report["minimum"]["survey_gpu_known_passing_pct"] <= report["survey_gpu_profiled_pct"]
    assert report["recommended"]["fps_target"] == 60
    assert "最低" in run("estimate", build, path, "--format", "ja")
    assert "Additional Notes" in run("estimate", build, path, "--format", "en")
    ja_text = run("estimate", build, path, "--assume-fps", "60", "--isa", "avx2", "--format", "ja")
    en_text = run("estimate", build, path, "--assume-fps", "60", "--isa", "avx2", "--format", "en")
    assert "Intel Core i5-4690K / AMD Ryzen 3 1200" in ja_text, ja_text
    assert "GeForce GTX 1650 / Radeon RX 570" in en_text, en_text
    frames_file = root / "frame-times.txt"
    frames_file.write_text("16.67\n" * 120 + "45\n")
    frames = json.loads(run("frames", frames_file))
    assert frames["frames"] == 121 and frames["over_33_33ms"] == 1
    measured = json.loads(run("estimate", build, path, "--frame-times", frames_file))
    assert measured["fps_basis"] == "reported frame measurement" and measured["baseline_fps"] > 58
    invalid = subprocess.run([cli, "estimate", build, path, "--assume-fps", "0"], capture_output=True)
    assert invalid.returncode != 0
    path.write_text(json.dumps({**sample, "gpu_busy_p90_ms": 0.9, "fps": 120.0,
                                "gpus": ["NVIDIA GeForce RTX 4070 Ti SUPER", "AMD Radeon Graphics"],
                                "active_gpu": "NVIDIA GeForce RTX 4070 Ti SUPER"}))
    output = root / "reports" / "new build"
    run("estimate", build, path, "--report-dir", output)
    assert sorted(p.name for p in output.iterdir()) == [
        "specfloor-report.html", "specfloor-result.json", "steam-requirements.txt",
    ]
    bundle = json.loads((output / "specfloor-result.json").read_text(encoding="utf-8"))
    assert bundle["estimate"]["minimum"]["gpu"] == "GeForce GTX 660"
    assert bundle["measurement"]["gpu_busy_p90_ms"] == 0.9
    html = (output / "specfloor-report.html").read_text(encoding="utf-8")
    assert html.count("<pre>") == 4 and "default-src &#39;none&#39;" in html
    assert "<!--" not in html and "http://" not in html and "https://" not in html
    assert "6 GB RAM" in html
    assert "[Tested Windows version]" in html and "Steamworks に貼り付けた後、[ ] の欄を実機で確認した内容に置き換えてください。" in html
    steam = (output / "steam-requirements.txt").read_text(encoding="utf-8")
    assert "\nMinimum\nOS:" in steam
    path.write_text(json.dumps({**sample, "gpu_busy_p90_ms": 5.0, "fps": 120.0,
                               "gpu_engine_p75_pct": 10.0, "peak_gpu_engine_pct": 12.0}))
    quiet = json.loads(run("estimate", build, path))
    assert quiet["minimum"]["gpu"] == "GeForce GTX 660", quiet
    path.write_text(json.dumps({**sample, "gpu_busy_p75_ms": 0.9, "gpu_busy_p90_ms": 5.0, "fps": 120.0}))
    percentiles = json.loads(run("estimate", build, path))
    assert percentiles["minimum"]["gpu"] == "GeForce GTX 660", percentiles
    assert percentiles["recommended"]["gpu"] == "GeForce RTX 2060", percentiles
    repeated = subprocess.run([cli, "estimate", build, path, "--report-dir", output], capture_output=True)
    assert repeated.returncode != 0 and (output / "steam-requirements.txt").read_text(encoding="utf-8") == steam
    assert not (output / ".specfloor-writing").exists()
    no_gpu = {**sample, "gpu_samples": 0, "peak_gpu_engine_pct": None, "peak_dedicated_vram_bytes": None}
    path.write_text(json.dumps(no_gpu))
    cpu_only = json.loads(run("estimate", build, path))
    assert cpu_only["baseline_fps"] == 0 and cpu_only["minimum"]["gpu"] == "Needs validation"
    assert cpu_only["minimum"]["gpu_nvidia"] == "" and cpu_only["minimum"]["gpu_amd"] == ""
    gib = 1024 ** 3
    dx12 = root / "dx12.inspection.json"
    dx12.write_text(json.dumps({**inspected, "d3d11": False, "d3d12": True, "vulkan": False}))

    def estimate_case(overrides, *args, inspection=build, **extra):
        path.write_text(json.dumps({**sample, **overrides, **extra}))
        return json.loads(run("estimate", inspection, path, *args))

    def ram_tiers(result):
        return tuple(result[tier]["ram_gib"] for tier in ("minimum", "recommended"))

    light = estimate_case(dict(peak_working_set_bytes=gib, peak_private_bytes=round(1.3 * gib),
                               fps=60, peak_thread_pct=35, peak_effective_threads=0.7))
    assert ram_tiers(light) == (4, 4), light
    medium = estimate_case(dict(fps=60))
    assert ram_tiers(medium) == (6, 8), medium
    resident = estimate_case(dict(peak_working_set_bytes=13 * gib, peak_private_bytes=6 * gib))
    assert ram_tiers(resident) == (24, 24), resident
    committed = dict(peak_working_set_bytes=round(1.11 * gib), peak_private_bytes=round(12.01 * gib),
                     peak_dedicated_vram_bytes=round(4.54 * gib), peak_gpu_engine_pct=58,
                     gpu_engine_p75_pct=57, gpu_busy_p75_ms=11.10, gpu_busy_p90_ms=11.23,
                     peak_effective_threads=2.35, peak_thread_pct=97.4, fps=60.005,
                     frame_time_ms=1000 / 60.005, frame_samples=1500)
    capped_output = root / "capped"
    cap = estimate_case(committed, "--report-dir", capped_output, inspection=dx12)
    host = sample["cpu"]
    pacing = "Frame cap or spin-wait candidate"
    saturation = "CPU thread saturation candidate"
    assert ram_tiers(cap) == (16, 16), cap
    assert "Private Commit substantially exceeds" in cap["ram_diagnosis"], cap
    assert cap["minimum"]["api"] == "DirectX 12 (import)", cap
    assert cap["recommended"]["cpu"] == host and pacing in cap["bottleneck"], cap
    capped_html = (capped_output / "specfloor-report.html").read_text(encoding="utf-8")
    assert "Private Commit のピークが Working Set を大きく上回っています" in capped_html
    assert "フレーム上限／スピンウェイト候補" in capped_html and "単一スレッドの飽和候補" not in capped_html

    for rate in (59.94, 60, 120):
        steady = estimate_case(committed, fps=rate, frame_time_ms=1000 / rate, frame_mean_ms=1000 / rate,
                               frame_relative_variance=0.0025, peak_second_thread_pct=50,
                               gpu_busy_p90_ms=1000 / rate * 0.65)
        assert steady["recommended"]["cpu"] != "Needs validation" and pacing in steady["bottleneck"], steady
    for evidence in (
        dict(fps=38, frame_time_ms=1000 / 38, frame_mean_ms=1000 / 38, frame_relative_variance=0.16),
        dict(fps=55, frame_time_ms=1000 / 55, frame_mean_ms=1000 / 55, frame_relative_variance=0.0025),
        dict(frame_mean_ms=1000 / 60, frame_relative_variance=0.08),
        dict(frame_mean_ms=25, frame_relative_variance=0.0025, sampling_start_seconds=8),
        dict(frame_mean_ms=1000 / 60, frame_relative_variance=0.0025, peak_second_thread_pct=96),
        dict(frame_samples=None),
        dict(gpu_busy_p90_ms=16.5),
    ):
        stalled = estimate_case(committed, **evidence)
        assert stalled["recommended"]["cpu"] == "Needs validation" and stalled["bottleneck"] == saturation, stalled
    thirty = estimate_case(committed, fps=30.0, frame_time_ms=1000 / 30)
    assert thirty["minimum"]["cpu"] == host and thirty["recommended"]["cpu"] == "Needs validation", thirty
    assert thirty["bottleneck"] == saturation, thirty
    assumed = estimate_case(committed, "--assume-fps", "60", fps=None)
    assert assumed["recommended"]["cpu"] == "Needs validation" and assumed["bottleneck"] == saturation, assumed
    frames_file.write_text("16.6667\n" * 120)
    steady = estimate_case(committed, "--frame-times", frames_file, fps=None, frame_samples=None)
    assert steady["recommended"]["cpu"] == host and pacing in steady["bottleneck"], steady
    frames_file.write_text("10\n23.3333\n" * 60)
    uneven = estimate_case(committed, "--frame-times", frames_file)
    assert uneven["recommended"]["cpu"] == "Needs validation" and uneven["bottleneck"] == saturation, uneven

    quantized = estimate_case(dict(fps=53.3, frame_time_ms=18.75, frame_mean_ms=16.6667, sampling_start_seconds=8.0))
    assert abs(quantized["baseline_fps"] - 60.0) < 0.1, quantized

    res_out = root / "uhd-report"
    uhd = estimate_case(dict(fps=60.0, frame_mean_ms=16.67, gpu_busy_p90_ms=9.0,
                             peak_dedicated_vram_bytes=2 * gib, capture_width=3840, capture_height=2160),
                        "--report-dir", res_out)
    fhd = estimate_case(dict(fps=60.0, frame_mean_ms=16.67, gpu_busy_p90_ms=9.0,
                             peak_dedicated_vram_bytes=2 * gib, capture_width=1920, capture_height=1080))
    assert uhd["recommended"]["gpu"] != fhd["recommended"]["gpu"], (uhd, fhd)
    res_html = (res_out / "specfloor-report.html").read_text(encoding="utf-8")
    assert "3840×2160" in res_html and "1080p 換算" in res_html and "normalized to 1080p" in res_html

    spin_busy = estimate_case(committed, cpu_busy_p90_ms=3.2, thread_p90_pct=96.0, effective_threads_p90=1.2)
    assert spin_busy["recommended"]["cpu"] != host and spin_busy["recommended"]["cpu"] != "Needs validation", spin_busy

    sustained_cpu = estimate_case(dict(fps=60.0, peak_thread_pct=99.0, thread_p90_pct=42.0,
                                       peak_effective_threads=6.0, effective_threads_p90=2.2))
    assert sustained_cpu["recommended"]["cpu"] != "Needs validation", sustained_cpu

    expanded_host = estimate_case(dict(cpu="13th Gen Intel(R) Core(TM) i5-13600K",
                                       gpus=["NVIDIA GeForce RTX 4070 SUPER"],
                                       active_gpu="NVIDIA GeForce RTX 4070 SUPER",
                                       fps=90.0, gpu_busy_p90_ms=6.0))
    assert expanded_host["recommended"]["cpu"] != "Needs validation", expanded_host
    assert expanded_host["recommended"]["gpu"] != "Needs validation", expanded_host

    laptop_host = estimate_case(dict(cpu="13th Gen Intel(R) Core(TM) i7-13700H",
                                     gpus=["Intel(R) Iris(R) Xe Graphics", "NVIDIA GeForce RTX 4060 Laptop GPU"],
                                     active_gpu="NVIDIA GeForce RTX 4060 Laptop GPU",
                                     fps=75.0, gpu_busy_p90_ms=8.5))
    assert laptop_host["recommended"]["cpu"] != "Needs validation", laptop_host
    assert laptop_host["recommended"]["gpu"] != "Needs validation", laptop_host
    assert "Laptop" not in laptop_host["recommended"]["gpu"], laptop_host
    assert laptop_host["survey_gpu_profiled_pct"] > 40.0, laptop_host

    unmatched_out = root / "unmatched-report"
    unmatched = estimate_case(dict(cpu="Exotic Custom CPU 9000",
                                   gpus=["Exotic Custom GPU Z"],
                                   active_gpu="Exotic Custom GPU Z",
                                   fps=60.0, gpu_busy_p90_ms=8.0),
                              "--report-dir", unmatched_out)
    assert not unmatched["host_cpu_known"] and not unmatched["host_gpu_known"], unmatched
    unmatched_html = (unmatched_out / "specfloor-report.html").read_text(encoding="utf-8")
    assert "Exotic Custom CPU 9000" in unmatched_html and "Exotic Custom GPU Z" in unmatched_html
    assert "Unrecognized host hardware" in unmatched_html and "Bottleneck Diagnosis" in unmatched_html

    cross_high = estimate_case(dict(gpus=["NVIDIA GeForce RTX 4070 Ti SUPER"],
                                    active_gpu="NVIDIA GeForce RTX 4070 Ti SUPER",
                                    fps=60.0, gpu_busy_p90_ms=4.5, gpu_engine_p75_pct=45.0,
                                    peak_gpu_engine_pct=50.0, peak_dedicated_vram_bytes=3 * gib))
    cross_mid = estimate_case(dict(gpus=["NVIDIA GeForce RTX 4060 Laptop GPU"],
                                   active_gpu="NVIDIA GeForce RTX 4060 Laptop GPU",
                                   fps=60.0, gpu_busy_p90_ms=4.5 * (173.0 / 88.0), gpu_engine_p75_pct=65.0,
                                   peak_gpu_engine_pct=70.0, peak_dedicated_vram_bytes=3 * gib))
    cross_low = estimate_case(dict(gpus=["NVIDIA GeForce GTX 1650"],
                                   active_gpu="NVIDIA GeForce GTX 1650",
                                   fps=30.0, gpu_busy_p90_ms=4.5 * (173.0 / 38.0), gpu_engine_p75_pct=85.0,
                                   peak_gpu_engine_pct=92.0, peak_dedicated_vram_bytes=3 * gib))
    assert cross_high["recommended"]["gpu"] == cross_mid["recommended"]["gpu"] == cross_low["recommended"]["gpu"], (cross_high, cross_mid, cross_low)

    if sys.platform == "win32":
        fixture = root / "visible-cpu-only.exe"
        compiler = root / "fixture.ps1"
        compiler.write_text("""
param([string]$Output)
$ErrorActionPreference = 'Stop'
Add-Type -OutputAssembly $Output -OutputType WindowsApplication -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @'
using System;
using System.Windows.Forms;
public static class Fixture {
    [STAThread]
    public static void Main(string[] arguments) {
        using (var window = new Form { Text = "specfloor capture fixture", Width = 320, Height = 180 })
        using (var timer = new Timer { Interval = arguments.Length == 0 ? 7000 : 60000 }) {
            timer.Tick += (sender, args) => window.Close();
            timer.Start();
            Application.Run(window);
        }
    }
}
'@
""", encoding="utf-8")
        subprocess.run(["powershell.exe", "-NoProfile", "-File", compiler, fixture], check=True, timeout=30)
        session_id = ctypes.c_uint(1)
        ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session_id))
        if session_id.value > 0:
            common = ["--until-exit", "--max-duration", "15"]
            rejected_output = root / "rejected"
            rejected = subprocess.run([cli, "run", fixture, *common, "--no-open", "--out-dir", rejected_output],
                                      capture_output=True, timeout=40)
            assert rejected.returncode != 0 and b"SPECFLOOR_INSUFFICIENT_SAMPLES" in rejected.stderr, rejected
            assert not rejected_output.exists()
            raw = json.loads(run("measure", "--exe", fixture, *common, "--etw", "off"))
            assert raw["visible_samples"] >= 3 and raw["fps"] is None
            allowed = root / "allowed"
            run("run", fixture, *common, "--etw", "off", "--no-open", "--out-dir", allowed)
            assert (allowed / "specfloor-result.json").is_file()
        else:
            print("Session 0 detected: skipping interactive MainWindowHandle visibility test")
        attach_dir = root / "計測 fixture"
        attach_dir.mkdir()
        attach_image = attach_dir / "実行.exe"
        attach_image.write_bytes(fixture.read_bytes())
        attach_output = root / "attached"
        process = subprocess.Popen([attach_image, "attach"])
        try:
            run("run", attach_image, "--pid", str(process.pid), "--warmup", "0", "--duration", "2",
                "--etw", "off", "--no-open", "--out-dir", attach_output)
            capture = json.loads((attach_output / "specfloor-result.json").read_text(encoding="utf-8"))
            assert capture["measurement"]["samples"] > 0
            assert capture["measurement"]["capture_end"] == "duration"
            assert process.poll() is None
        finally:
            process.kill()
            process.wait(timeout=5)
scripts = Path(__file__).resolve().parent
for path in (scripts / "ui.html", scripts / "ui.css", scripts / "ui.js"):
    source = path.read_text(encoding="utf-8")
    assert not any(term in source.lower() for term in ("http://", "https://", "@import", "@font-face")), path.name
server = (scripts / "SpecfloorUi.cs").read_text(encoding="utf-8")
assert "new TcpListener(IPAddress.Loopback, 0)" in server
assert "default-src 'none'" in server and "connect-src 'self'" in server
print("CLI integration and offline asset checks passed")
