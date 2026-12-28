#!/bin/bash
# 打包到 ~/Applications/防AI水印.app（代码和环境仍在 ~/watermark）
set -e; cd "$(dirname "$0")"; [ -x subject ] || swiftc -O -o subject subject.swift; T=$(mktemp -d); A="$T/防AI水印.app/Contents"; mkdir -p "$A/MacOS" "$A/Resources" "$T/i.iconset"
.venv/bin/python -I - "$T/i.png" <<'P'
import sys; sys.path.insert(0,"."); import mark, numpy as np
from PIL import Image, ImageDraw
n=1024; y,x=np.mgrid[0:n,0:n]/n
bg=mark.ramp((x+y)/2+.12*np.sin(x*7+y*3),[(9,74,60),(26,140,108),(240,190,120),(224,96,82)])
im,_=mark.draw(Image.fromarray((bg*255).astype("uint8")),dict(text="印",layout="单个大字",size=36,angle=0,bend=0,strength=170,seed=4,cover="无",focus=False,notice=False))
m=Image.new("L",(n,n)); ImageDraw.Draw(m).rounded_rectangle((90,90,934,934),190,fill=255); im.putalpha(m); im.save(sys.argv[1])
P
for s in 16 32 128 256 512; do sips -z $s $s "$T/i.png" --out "$T/i.iconset/icon_${s}x$s.png" >/dev/null; sips -z $((s*2)) $((s*2)) "$T/i.png" --out "$T/i.iconset/icon_${s}x$s@2x.png" >/dev/null; done
iconutil -c icns "$T/i.iconset" -o "$A/Resources/icon.icns"
printf '#!/bin/bash\nexec "$HOME/watermark/.venv/bin/python" -I "$HOME/watermark/app.py" >/dev/null 2>"$HOME/watermark/错误.log"\n' > "$A/MacOS/run"; chmod +x "$A/MacOS/run"
cat > "$A/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict>
<key>CFBundleName</key><string>防AI水印</string><key>CFBundleExecutable</key><string>run</string><key>CFBundleIdentifier</key><string>local.watermark</string><key>CFBundleIconFile</key><string>icon</string><key>CFBundlePackageType</key><string>APPL</string><key>CFBundleShortVersionString</key><string>1.0</string><key>LSUIElement</key><true/><key>LSMultipleInstancesProhibited</key><false/></dict></plist>
P
codesign --force -s - "$T/防AI水印.app"; mkdir -p ~/Applications; rm -rf ~/Applications/防AI水印.app; cp -R "$T/防AI水印.app" ~/Applications/; rm -rf "$T"; echo ok
