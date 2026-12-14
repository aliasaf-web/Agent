#!/bin/bash
# Collects the program, the libraries it needs and the window toolkit's resources into dist/.
set -e
cd "$(dirname "$0")/.."
rm -rf dist out; mkdir -p dist/bin out
cargo build --release
cp target/release/agent.exe dist/bin/agent-cli.exe
cargo build --release --features window-only
cp target/release/agent.exe dist/bin/agent.exe
for exe in dist/bin/agent.exe dist/bin/agent-cli.exe; do
  ldd "$exe" | awk '/ucrt64/ {print $3}' | while read -r dll; do cp -n "$dll" dist/bin/; done
done
# libraries loaded at run time, found through their own dependencies
P=/ucrt64
mkdir -p dist/share/glib-2.0 dist/share/icons dist/lib
cp -r $P/share/glib-2.0/schemas dist/share/glib-2.0/
cp -r $P/share/icons/Adwaita dist/share/icons/
cp -r $P/share/icons/hicolor dist/share/icons/
cp -r $P/lib/gdk-pixbuf-2.0 dist/lib/ 2>/dev/null || true
for dll in $(ls dist/lib/gdk-pixbuf-2.0/*/loaders/*.dll 2>/dev/null); do
  ldd "$dll" | awk '/ucrt64/ {print $3}' | while read -r d; do cp -n "$d" dist/bin/; done
done
cp README.md TROUBLESHOOTING.md LICENSE dist/
ls dist/bin | head -80
du -sh dist
