#!/bin/sh
# Builds agent_amd64.deb from target/release/agent (built with the window).
set -e
cd "$(dirname "$0")/.."
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' Cargo.toml | head -1)
ROOT=deb-root
rm -rf "$ROOT" agent_amd64.deb
install -D -m 0755 target/release/agent "$ROOT/usr/bin/agent"
install -D -m 0755 /dev/stdin "$ROOT/usr/lib/agent/askpass" <<'EOF'
#!/bin/sh
exec /usr/bin/agent --askpass "$@"
EOF
install -D -m 0644 agent.desktop "$ROOT/usr/share/applications/agent.desktop"
install -D -m 0644 assets/agent.svg "$ROOT/usr/share/icons/hicolor/scalable/apps/agent.svg"
install -D -m 0644 README.md "$ROOT/usr/share/doc/agent/README.md"
install -D -m 0644 TROUBLESHOOTING.md "$ROOT/usr/share/doc/agent/TROUBLESHOOTING.md"
install -D -m 0644 LICENSE "$ROOT/usr/share/doc/agent/copyright"
SIZE=$(du -sk "$ROOT" | cut -f1)
mkdir -p "$ROOT/DEBIAN"
cat > "$ROOT/DEBIAN/control" <<EOF
Package: agent
Version: $VERSION
Architecture: amd64
Maintainer: aliasaf-web <noreply@github.com>
Section: utils
Priority: optional
Installed-Size: $SIZE
Depends: libgtk-4-1 (>= 4.10), ca-certificates
Description: A general-purpose AI agent
 Runs commands, reads, writes and edits files and fetches web pages for you,
 using any service that speaks the OpenAI or Anthropic format.
EOF
dpkg-deb --root-owner-group --build "$ROOT" agent_amd64.deb
rm -rf "$ROOT"
