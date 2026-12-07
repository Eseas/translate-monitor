#!/bin/zsh
# Builds "Translate Monitor.app" that runs this folder's code with its .venv.
# The app points at this folder, so keep the folder where it is (the .app itself can go anywhere).
set -e
cd "$(dirname "$0")"
DIR="$(pwd)"
APP="$DIR/Translate Monitor.app"

if [ ! -x .venv/bin/python ]; then
  /opt/homebrew/bin/python3.13 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt

# free offline dictionaries (KANJIDIC2 + JMdict) → data/dict.sqlite
if [ ! -f data/dict.sqlite ]; then
  .venv/bin/python build_dicts.py
fi

# Apple on-device translator helper (needs Xcode command line tools: xcode-select --install)
if command -v swiftc >/dev/null; then
  swiftc -O -swift-version 5 -target arm64-apple-macosx15.0 translator/main.swift -o translator/tm-translate
else
  echo "⚠️  swiftc가 없어 Apple 번역기를 건너뜁니다 (xcode-select --install 후 다시 실행)"
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

# icon
ICONSET="$(mktemp -d)/AppIcon.iconset"; mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s assets/icon.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) assets/icon.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Translate Monitor</string>
  <key>CFBundleDisplayName</key><string>Translate Monitor</string>
  <key>CFBundleIdentifier</key><string>local.translatemonitor</string>
  <key>CFBundleExecutable</key><string>TranslateMonitor</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.2</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>LSUIElement</key><true/>
  <key>TMProjectDir</key><string>$DIR</string>
  <key>NSScreenCaptureUsageDescription</key><string>화면의 일본어를 읽어 번역하기 위해 필요합니다.</string>
</dict></plist>
PLIST

# Signed launcher binary: owns the Screen Recording permission and starts Python as its child.
swiftc -O -swift-version 5 -target arm64-apple-macosx15.0 launcher/main.swift \
  -o "$APP/Contents/MacOS/TranslateMonitor"
codesign --force --sign - --identifier local.translatemonitor "$APP"
touch "$APP"
echo "만들었습니다: $APP"
echo "Finder에서 더블클릭하거나 /Applications 로 옮겨서 쓰세요. (이 프로젝트 폴더는 지우거나 옮기지 마세요)"
