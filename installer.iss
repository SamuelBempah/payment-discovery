; Optional installer. PrivilegesRequired=lowest => installs for the current user only, no admin prompt.
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
[Setup]
AppName=TillScout
AppVersion={#AppVersion}
DefaultDirName={autopf}\TillScout
DefaultGroupName=TillScout
PrivilegesRequired=lowest
OutputBaseFilename=TillScout-Setup
OutputDir=Output
Compression=lzma2
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\TillScout.exe
SetupIconFile=assets\tillscout.ico
[Files]
Source: "dist\TillScout.exe"; DestDir: "{app}"
[Icons]
Name: "{autoprograms}\TillScout"; Filename: "{app}\TillScout.exe"
Name: "{autodesktop}\TillScout"; Filename: "{app}\TillScout.exe"
