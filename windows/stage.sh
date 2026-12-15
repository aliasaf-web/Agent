#!/bin/bash
# Builds the engine without the built-in window and collects the libraries it needs into engine-out/.
set -e
cd "$(dirname "$0")/.."
rm -rf engine-out; mkdir -p engine-out
cargo build --release --no-default-features
cp target/release/agent.exe engine-out/agent-cli.exe
ldd engine-out/agent-cli.exe | awk '/ucrt64/ {print $3}' | while read -r dll; do cp -n "$dll" engine-out/; done
ls -la engine-out
