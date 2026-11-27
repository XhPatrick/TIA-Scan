#ifndef PayloadDir
  #error Pass /DPayloadDir=<extracted portable application directory>
#endif
#ifndef AppVersion
  #error Pass /DAppVersion=<product version>
#endif

[Setup]
AppId=HQXSYS.MingcedarScan
AppName=Mingcedar Scan
AppVersion={#AppVersion}
AppPublisher=HQ XSYS
VersionInfoVersion={#AppVersion}
VersionInfoProductName=Mingcedar Scan
OutputBaseFilename=Mingcedar-Scan-{#AppVersion}-Windows-x64-Setup
SetupIconFile={#PayloadDir}\runtime\scan_ui\assets\HQScan.ico
UninstallDisplayIcon={app}\Mingcedar.Scan.exe
DefaultDirName={userpf}\Mingcedar Scan
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
WizardStyle=modern
Compression=lzma2
SolidCompression=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
#if FileExists(AddBackslash(CompilerPath) + "Languages\ChineseSimplified.isl")
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{userprograms}\Mingcedar Scan"; Filename: "{app}\Mingcedar.Scan.exe"; WorkingDir: "{app}"
