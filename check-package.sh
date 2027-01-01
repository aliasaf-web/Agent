#!/bin/sh
# Compare the entire installed payload as well as the package metadata.
set -eu
cd "$(dirname "$0")"
deb="aliasaf-agent_$(cat VERSION)_all.deb"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
dpkg-deb --raw-extract "$deb" "$tmp/built"
dpkg-deb --raw-extract "packages/$deb" "$tmp/published"
diff -r "$tmp/built" "$tmp/published"
test -x "$tmp/published/usr/bin/aliasaf-agent"
test "$(cat "$tmp/published/usr/share/aliasaf-agent/VERSION")" = "$(cat VERSION)"
test "$(dpkg-deb -f "packages/$deb" Version)" = "$(cat VERSION)"
