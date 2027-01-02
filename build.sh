#!/bin/sh
set -eu
cd "$(dirname "$0")"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
id=io.github.aliasaf_web.Agent
mkdir -p "$stage/DEBIAN" "$stage/usr/bin"
cat > "$stage/DEBIAN/control" <<CONTROL
Package: aliasaf-agent
Version: $(cat VERSION)
Architecture: all
Maintainer: aliasaf-web <aliasaf-web@users.noreply.github.com>
Depends: python3 (>= 3.11), python3-gi, gir1.2-gtk-4.0 (>= 4.12), gir1.2-adw-1 (>= 1.5), ca-certificates, libsecret-tools, pkexec, poppler-utils, python3-pil, python3-jsonschema, python3-referencing
Recommends: gnome-keyring, bubblewrap
Section: utils
Priority: optional
Homepage: https://github.com/aliasaf-web/agent
Description: General-purpose AI assistant
 Chat with a configured model and review its proposed actions.
CONTROL
for file in VERSION runtime.py facts.py sandbox.py mcp.py planning.py permissions.py attachments.py attachment_ui.py research.py webpage.py toolkit.py edits.py files.py logs.py services.py conversation.py app.py engine.py actions.py storage.py interface.py presentation.py providers.py provider_ui.py; do
  install -Dm644 "$file" "$stage/usr/share/aliasaf-agent/$file"
done
printf '%s\n' '#!/bin/sh' 'exec /usr/bin/python3 -E -s -B /usr/share/aliasaf-agent/app.py "$@"' > "$stage/usr/bin/aliasaf-agent"
chmod 755 "$stage/usr/bin/aliasaf-agent" "$stage"
install -Dm644 agent.desktop "$stage/usr/share/applications/$id.desktop"
install -Dm644 agent.svg "$stage/usr/share/icons/hicolor/scalable/apps/$id.svg"
doc="$stage/usr/share/doc/aliasaf-agent"
mkdir -p "$doc"
{
  printf '%s\n' 'Source: https://github.com/aliasaf-web/agent' 'Upstream: aliasaf-web' ''
  cat LICENSE
} > "$doc/copyright"
release=$(grep -m1 '^## ' CHANGELOG.md)
test "$(echo "$release" | cut -d' ' -f2)" = "$(cat VERSION)"
date=$(LC_ALL=C date -u -R -d "$(echo "$release" | cut -d' ' -f4-)")
{
  printf 'aliasaf-agent (%s) stable; urgency=medium\n\n' "$(cat VERSION)"
  sed -n '1,/^## /d; /^## /q; s/^- /  * /p' CHANGELOG.md
  printf '\n -- aliasaf-web <aliasaf-web@users.noreply.github.com>  %s\n' "$date"
} | gzip -9n > "$doc/changelog.gz"
mkdir -p "$stage/usr/share/man/man1"
gzip -9n -c aliasaf-agent.1 > "$stage/usr/share/man/man1/aliasaf-agent.1.gz"
# Normalize timestamps for reproducible builds with a given Debian toolchain.
export SOURCE_DATE_EPOCH=$(date -u -d "$date" +%s)
find "$stage" -exec touch -d "@$SOURCE_DATE_EPOCH" {} +
dpkg-deb --root-owner-group --build "$stage" .
