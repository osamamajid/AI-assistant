; Builds MoawinSetup.exe. Installs for the current user only, so no administrator rights are needed.
#ifndef Version
  #define Version "1.0.0"
#endif
[Setup]
AppId={{7B0B6C0E-3B0B-4E0B-9B57-5D1F6E1C2A41}
AppName=معاون
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\Moawin
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
AppMutex=MoawinAssistantRunning
OutputDir=..\out
OutputBaseFilename=MoawinSetup
SetupIconFile=moawin.ico
UninstallDisplayIcon={app}\Moawin.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern

[Languages]
#if FileExists(CompilerPath + "\Languages\Arabic.isl")
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"
#endif
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: desktop; Description: "اختصار على سطح المكتب"
Name: startup; Description: "تشغيل معاون مع بدء ويندوز"; Flags: unchecked

[Files]
Source: "..\dist\Moawin\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\INSTALL.md"; DestDir: "{app}"; DestName: "دليل التثبيت.txt"

[Icons]
Name: "{autoprograms}\معاون"; Filename: "{app}\Moawin.exe"
Name: "{autodesktop}\معاون"; Filename: "{app}\Moawin.exe"; Tasks: desktop
Name: "{userstartup}\معاون"; Filename: "{app}\Moawin.exe"; Tasks: startup

[Run]
Filename: "{app}\Moawin.exe"; Description: "تشغيل معاون الآن"; Flags: nowait postinstall skipifsilent
