#!/bin/bash
# Builds "SC Downloader.app" in this folder, pointing at sc_downloader.py here.
set -e
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$(command -v python3.12 || echo /opt/homebrew/bin/python3.12)"
APP="$DIR/SC Downloader.app"

mkdir -p "$APP/Contents/MacOS"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>SC Downloader</string>
  <key>CFBundleDisplayName</key><string>SC Downloader</string>
  <key>CFBundleIdentifier</key><string>local.scdownloader</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>SC Downloader</string>
  <key>LSMinimumSystemVersion</key><string>10.13</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

# Launcher (unquoted heredoc so $DIR/$PY expand now; \$PATH stays literal)
cat > "$APP/Contents/MacOS/SC Downloader" <<LAUNCH
#!/bin/bash
export PATH="/opt/homebrew/bin:/usr/bin:/bin:\$PATH"
exec "$PY" "$DIR/sc_downloader.py"
LAUNCH

chmod +x "$APP/Contents/MacOS/SC Downloader"
echo "Built: $APP"
