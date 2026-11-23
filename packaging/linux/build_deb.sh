#!/usr/bin/env bash
set -euo pipefail

DEFAULT_VERSION="$(python3 -c 'import ethqual; print(ethqual.__version__)' 2>/dev/null || echo '0.3.0')"
VERSION="${1:-$DEFAULT_VERSION}"
OUT_NAME="${2:-ethqual-linux-amd64.deb}"
ARCH="${3:-amd64}"
STAGING="build/deb-pkg"

rm -rf "$STAGING"
mkdir -p "$STAGING/DEBIAN"
mkdir -p "$STAGING/usr/local/bin"
mkdir -p "$STAGING/usr/share/applications"
mkdir -p "$STAGING/usr/share/icons/hicolor/512x512/apps"

cp dist/ethqual "$STAGING/usr/local/bin/ethqual"
chmod 755 "$STAGING/usr/local/bin/ethqual"
cp ethqual/assets/icon.png "$STAGING/usr/share/icons/hicolor/512x512/apps/ethqual.png"
chmod 644 "$STAGING/usr/share/icons/hicolor/512x512/apps/ethqual.png"

cat > "$STAGING/usr/share/applications/ethqual.desktop" <<'EOF'
[Desktop Entry]
Name=ethqual
Comment=Cualificación y diagnóstico de enlaces Ethernet
Exec=/usr/local/bin/ethqual
Icon=ethqual
Terminal=false
Type=Application
Categories=Network;Utility;
EOF
chmod 644 "$STAGING/usr/share/applications/ethqual.desktop"

INSTALLED_SIZE="$(du -sk "$STAGING" | awk '{print $1}')"

cat > "$STAGING/DEBIAN/control" <<EOF
Package: ethqual
Version: ${VERSION}
Section: net
Priority: optional
Architecture: ${ARCH}
Maintainer: ethqual Maintainers <maintainers@ethqual.local>
Depends: libc6
Installed-Size: ${INSTALLED_SIZE}
Description: Herramienta de cualificación y diagnóstico de enlaces Ethernet
EOF

dpkg-deb --build "$STAGING" "dist/${OUT_NAME}"
rm -rf "$STAGING"
ls -lh "dist/${OUT_NAME}"
