from hashlib import sha256
from os import environ
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

dist = Path("target/dist")
dist.mkdir(parents=True, exist_ok=True)
version = "2.6.1"
filename = f"PresentMon-{version}-x64.exe"
digest = "809c339627136cb618b1c702a330045614d90bed42a9a4c74f0d817d8142845a"
cache = dist / filename
supplied = environ.get("SPECFLOOR_PRESENTMON")
if supplied:
    presentmon = Path(supplied).read_bytes()
elif cache.is_file():
    presentmon = cache.read_bytes()
else:
    url = f"https://github.com/GameTechDev/PresentMon/releases/download/v{version}/{filename}"
    with urlopen(url, timeout=30) as response:
        presentmon = response.read(2_000_000)
if sha256(presentmon).hexdigest() != digest:
    raise SystemExit("PresentMon SHA-256 mismatch")
if not supplied and not cache.is_file():
    cache.write_bytes(presentmon)

members = (
    "specfloor.exe", "Specfloor UI.exe", "scripts/measure.ps1", "scripts/open-report.ps1",
    "scripts/WindowsJob.cs", "scripts/ui.ps1", "scripts/SpecfloorUi.cs",
    "scripts/ui.html", "scripts/ui.css", "scripts/ui.js", "drop-game-here.bat", "LICENSE", "README.md",
)
output = dist / "specfloor-win64.zip"
temporary = output.with_suffix(".zip.tmp")
try:
    with ZipFile(temporary, "w") as archive:
        for name in sorted((*members, "scripts/PresentMon.exe")):
            if name == "scripts/PresentMon.exe":
                data = presentmon
            elif name.endswith(".exe"):
                data = (dist / name).read_bytes()
            else:
                data = Path(name).read_bytes()
            entry = ZipInfo(name)
            entry.external_attr = (0o100755 if name.endswith((".exe", ".bat")) else 0o100644) << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    temporary.replace(output)
finally:
    temporary.unlink(missing_ok=True)
print(output)
