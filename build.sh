#!/bin/sh
set -eu
cd "$(dirname "$0")"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
id=io.github.aliasaf_web.Agent
mkdir -p "$stage/DEBIAN" "$stage/usr/bin"
cat > "$stage/DEBIAN/control" <<CONTROL
Package: aliasaf-agent
Version: 0.9.0
Architecture: all
Maintainer: aliasaf-web <aliasaf-web@users.noreply.github.com>
Depends: python3 (>= 3.11), python3-gi, gir1.2-gtk-4.0 (>= 4.12), gir1.2-adw-1 (>= 1.5), ca-certificates, libsecret-tools, pkexec, apt, poppler-utils, python3-pil
Recommends: gnome-keyring
Section: utils
Priority: optional
Homepage: https://github.com/aliasaf-web/agent
Description: General-purpose AI assistant
 Chat with a configured model and review its proposed actions.
CONTROL
for file in permissions.py attachments.py attachment_ui.py webpage.py toolkit.py edits.py conversation.py app.py engine.py actions.py packages.py storage.py interface.py presentation.py providers.py provider_ui.py; do
  install -Dm644 "$file" "$stage/usr/share/aliasaf-agent/$file"
done
printf '%s\n' '#!/bin/sh' 'exec /usr/bin/python3 -E -s -B /usr/share/aliasaf-agent/app.py "$@"' > "$stage/usr/bin/aliasaf-agent"
chmod 755 "$stage/usr/bin/aliasaf-agent" "$stage"
install -Dm644 agent.desktop "$stage/usr/share/applications/$id.desktop"
install -Dm644 agent.svg "$stage/usr/share/icons/hicolor/scalable/apps/$id.svg"
dpkg-deb --root-owner-group --build "$stage" .
