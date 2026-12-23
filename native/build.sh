#!/usr/bin/env bash
# Compile realtalk's macOS helpers. Safe to re-run, also while realtalk is open: a running copy keeps its old file.
set -euo pipefail
cd "$(dirname "$0")" && mkdir -p bin
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
cp rtnative.swift "$t/main.swift"; cp screenreader.swift "$t/"
swiftc -O -o "$t/rtnative" "$t/main.swift" "$t/screenreader.swift"
swiftc -O -o "$t/aecmic" aecmic.swift
clang -O2 -o "$t/caps" caps.c -framework IOKit -framework CoreFoundation -framework CoreGraphics
mv -f "$t/rtnative" "$t/aecmic" "$t/caps" bin/
echo "built: rtnative aecmic caps"
