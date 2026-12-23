#!/usr/bin/env bash
# Builds dist/win11-file-explorer_<version>_all.deb. Needs only dpkg-deb; no root.
set -euo pipefail
umask 022

here="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
version="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$here/explorer/__init__.py")"
name=win11-file-explorer
maintainer="Azwad Wakif Rajin <69780475+WakifRajin@users.noreply.github.com>"
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git -C "$here" log -1 --format=%ct 2>/dev/null || date +%s)}"

root="$(mktemp -d)"
trap 'rm -rf "${root:?}"' EXIT
chmod 755 "$root"
app="$root/usr/share/$name"
doc="$root/usr/share/doc/$name"
mkdir -p "$root/DEBIAN" "$root/usr/bin" "$app/explorer" "$app/dbus" "$doc"

install -m 755 "$here/file-explorer" "$app/file-explorer"
# The system's own Python has the required modules; another one earlier in PATH may not.
sed -i '1s|.*|#!/usr/bin/python3|' "$app/file-explorer"
install -m 644 "$here"/explorer/*.py "$app/explorer/"
ln -s "../share/$name/file-explorer" "$root/usr/bin/$name"
install -Dm 644 "$here/packaging/$name.desktop" "$root/usr/share/applications/$name.desktop"
install -Dm 644 "$here/icon.svg" "$root/usr/share/icons/hicolor/scalable/apps/$name.svg"
# Only a source for --make-default to link to: the system-wide place for it belongs to other file managers.
printf '[D-BUS Service]\nName=org.freedesktop.FileManager1\nExec=/usr/bin/%s --service\n' "$name" \
    > "$app/dbus/org.freedesktop.FileManager1.service"

cat > "$doc/copyright" <<EOF
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: File Explorer for Linux
Source: https://github.com/WakifRajin/win11-file-explorer-linux

Files: *
Copyright: 2026 Azwad Wakif Rajin
License: GPL-3
 This program is free software: you can redistribute it and/or modify it under
 the terms of the GNU General Public License version 3 as published by the Free
 Software Foundation.
 .
 This program is distributed in the hope that it will be useful, but WITHOUT
 ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
 FOR A PARTICULAR PURPOSE. See the GNU General Public License for more details.
 .
 On Debian systems, the full text of the license is in
 /usr/share/common-licenses/GPL-3.
EOF
gzip -9n > "$doc/changelog.gz" <<EOF
$name ($version) stable; urgency=medium

  * See https://github.com/WakifRajin/win11-file-explorer-linux/releases

 -- $maintainer  $(date -u -R -d "@$SOURCE_DATE_EPOCH")
EOF

cat > "$root/DEBIAN/control" <<EOF
Package: $name
Version: $version
Architecture: all
Maintainer: $maintainer
Installed-Size: $(du -sk --apparent-size "$root/usr" | cut -f1)
Depends: python3 (>= 3.9), python3-gi, python3-pyqt5, python3-pyqt5.qtsvg, libx11-6, libxext6, xdg-utils
Recommends: gvfs, gvfs-backends, ffmpegthumbnailer, poppler-utils, fonts-open-sans
Section: utils
Priority: optional
Homepage: https://github.com/WakifRajin/win11-file-explorer-linux
Description: file manager that looks and works like Windows 11 File Explorer
 A native file manager with tabs, Home, Gallery, This PC, a Recycle Bin and the
 Windows 11 toolbar and context menu, in light and dark.
 .
 It has eight views, search, preview and details panes, and file operations
 with progress, conflict choices, undo and redo.
 .
 To open folders with it by default, run: win11-file-explorer --make-default
EOF
# Compiled Python files make the app start faster; users cannot write them to /usr themselves.
cat > "$root/DEBIAN/postinst" <<EOF
#!/bin/sh
set -e
if [ "\$1" = configure ] && command -v py3compile >/dev/null 2>&1; then
    py3compile -p $name /usr/share/$name
fi
EOF
cat > "$root/DEBIAN/prerm" <<EOF
#!/bin/sh
set -e
if command -v py3clean >/dev/null 2>&1; then
    py3clean -p $name
else
    rm -rf /usr/share/$name/explorer/__pycache__
fi
EOF
chmod 755 "$root/DEBIAN/postinst" "$root/DEBIAN/prerm"
(cd "$root" && find usr -type f -print0 | sort -z | xargs -0 md5sum > DEBIAN/md5sums)

mkdir -p "$here/dist"
dpkg-deb --root-owner-group -Zxz --build "$root" "$here/dist/${name}_${version}_all.deb"
