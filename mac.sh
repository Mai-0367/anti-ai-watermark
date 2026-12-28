#!/bin/bash
# 做 Mac 安装包 dist/AntiAI-Watermark-Mac.dmg（自带全部依赖）。用法：PY=python路径 ./mac.sh 版本号
set -e; cd "$(dirname "$0")"; V=${1:-0.0}; PY=${PY:-python3}; ID=local.watermark.packed
rm -rf build dist/防AI水印* dist/dmg dist/*.dmg; mkdir -p build/i.iconset
swiftc -O -target arm64-apple-macos15 -o build/subject subject.swift
$PY -I -c "from PIL import Image; Image.open('icon.ico').convert('RGBA').save('build/i.png')"
for s in 16 32 128 256; do sips -z $s $s build/i.png --out build/i.iconset/icon_${s}x$s.png >/dev/null; done
for s in 16 128; do sips -z $((s*2)) $((s*2)) build/i.png --out build/i.iconset/icon_${s}x$s@2x.png >/dev/null; done
iconutil -c icns build/i.iconset -o build/icon.icns
$PY -m PyInstaller -y -w --name 防AI水印 -i build/icon.icns --osx-bundle-identifier $ID --collect-data rapidocr_onnxruntime --collect-data certifi --hidden-import selftest \
  --exclude-module tkinter --exclude-module sympy --add-data ui.html:. --add-data models:models --add-binary build/subject:. app.py
A=dist/防AI水印.app; P=$A/Contents/Info.plist
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $V" -c "Add :LSUIElement bool true" -c "Add :LSMinimumSystemVersion string 15.0" $P
find "$A" -path "*rapidocr_onnxruntime/models/*.onnx" -delete   # 用 models/ 里压缩过的
find "$A" -name "libonnxruntime.*.dylib" -delete    # 重复的一份，Python 用的是 onnxruntime_pybind11_state.so
find "$A/Contents/Frameworks" -type f \( -name "*.so" -o -name "*.dylib" \) -exec strip -x {} \; 2>/dev/null || true   # 去掉调试符号，下面会重新签名
codesign --force --deep -s - "$A"; codesign --verify --deep "$A"
mkdir dist/dmg; mv "$A" dist/dmg/; ln -s /Applications dist/dmg/应用程序
hdiutil create -quiet -volname 防AI水印 -srcfolder dist/dmg -format ULMO -ov dist/AntiAI-Watermark-Mac.dmg; du -sh dist/dmg dist/*.dmg
