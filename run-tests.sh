#!/bin/sh
# Runs the whole test suite: unit tests, then the end-to-end tests against mock providers.
# The end-to-end tests must run as a normal user (the app refuses to run as root).
set -e
cd "$(dirname "$0")"
cargo test --release --no-default-features
cargo build --release --no-default-features
if [ "$(id -u)" = "0" ]; then
  echo "Run the end-to-end tests as a normal user: sh run-tests.sh"
  exit 1
fi
failed=0
for t in e2e engine_e2e attach_e2e features_e2e extras_e2e delegate_e2e mcp_e2e confine_e2e background_e2e openai_tokens_e2e; do
  echo "== $t"
  python3 tests/$t.py || failed=1
done
echo "Window test (needs Xvfb, xdotool, imagemagick and a user named tester, run as root): python3 tests/gui_e2e.py"
exit $failed
