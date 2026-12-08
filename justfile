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
    cp scripts/measure.ps1 scripts/WindowsJob.cs target/

integration: build
    python3 -B scripts/test-cli.py target/specfloor

ci: check test tlc integration
