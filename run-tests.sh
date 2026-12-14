#!/bin/sh
# Runs the whole test suite: unit tests, then end-to-end tests against mock providers.
# The end-to-end tests must run as a normal user (the app refuses to run as root).
set -e
cd "$(dirname "$0")"
cargo test --release
cargo build --release
if [ "$(id -u)" = "0" ]; then
  echo "Run the end-to-end tests as a normal user: python3 tests/e2e.py"
else
  python3 tests/e2e.py
fi
echo "Window test (needs Xvfb, xdotool, imagemagick and a user named tester): python3 tests/gui_e2e.py"
