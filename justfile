set shell := ["bash", "-euo", "pipefail", "-c"]

default:
    @just --list

sync:
    kugi sync

check:
    python3 scripts/comment-lint.py
    kizu check .
    kizu lint .

test:
    kizu test .

tlc:
    mkdir -p target/tlc
    tlc -workers 1 -metadir target/tlc -config spec/Specfloor.cfg spec/Specfloor.tla

build:
    mkdir -p target
    kizu build --target native --opt -o target/specfloor .
    mkdir -p target/scripts
    cp scripts/measure.ps1 scripts/open-report.ps1 scripts/WindowsJob.cs scripts/ui.ps1 scripts/SpecfloorUi.cs scripts/ui.html scripts/ui.css scripts/ui.js target/scripts/

integration: build
    python3 -B scripts/test-cli.py target/specfloor

ci: check test tlc integration

dist-win64:
    mkdir -p target/dist
    kizu build --target native --triple x86_64-windows-gnu --opt -o target/dist/specfloor.exe .
    "${KIZU_MINGW_ROOT:?Set KIZU_MINGW_ROOT to llvm-mingw}/bin/x86_64-w64-mingw32-clang" -Os -municode -mwindows -Wl,--no-insert-timestamp -o "target/dist/Specfloor UI.exe" scripts/launch-ui.c
    python3 -B scripts/dist-win64.py

release-check *args:
    python3 -B scripts/release-check.py {{args}}
