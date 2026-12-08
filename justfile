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
    cp scripts/measure.ps1 scripts/open-report.ps1 scripts/WindowsJob.cs target/scripts/

integration: build
    python3 -B scripts/test-cli.py target/specfloor

ci: check test tlc integration

dist-win64:
    mkdir -p target/dist
    kizu build --target native --triple x86_64-windows-gnu --opt -o target/dist/specfloor.exe .
    python3 -B scripts/dist-win64.py
