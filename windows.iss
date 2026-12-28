; Windows 安装包（装在用户目录，不需要管理员权限）
[Setup]
AppId={{7C1B0B5E-3B0E-4C55-9C39-0D7C5A1E47F1}
AppName=防AI水印
AppVersion={#MyVer}
DefaultDirName={localappdata}\Programs\AntiAIWatermark
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/ultra64
SolidCompression=yes
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\防AI水印.exe
OutputDir=dist
OutputBaseFilename=AntiAI-Watermark-Windows-Setup
[Languages]
Name: "zh"; MessagesFile: "ChineseSimplified.isl"
[Files]
Source: "dist\防AI水印\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{autoprograms}\防AI水印"; Filename: "{app}\防AI水印.exe"
Name: "{autodesktop}\防AI水印"; Filename: "{app}\防AI水印.exe"
[Run]
Filename: "{app}\防AI水印.exe"; Description: "打开防AI水印"; Flags: nowait postinstall skipifsilent
