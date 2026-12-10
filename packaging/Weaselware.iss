; Compile through scripts/build.ps1. Runtime dependencies are already bundled.
#ifndef AppVersion
  #error AppVersion must be supplied by the build script
#endif
#ifndef BundleDir
  #error BundleDir must be supplied by the build script
#endif
#ifndef BuildDir
  #error BuildDir must be supplied by the build script
#endif
#ifndef ReleaseDir
  #error ReleaseDir must be supplied by the build script
#endif
#ifndef SignedBuild
  #define SignedBuild 0
#endif

[Setup]
AppId=Weaselware.Monitor
AppName=Weaselware
AppVersion={#AppVersion}
AppPublisher=Weaselware
VersionInfoVersion={#AppVersion}.0
VersionInfoDescription=Weaselware Installer
DefaultDirName={localappdata}\Programs\Weaselware
DefaultGroupName=Weaselware
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
WizardStyle=modern
SetupIconFile=..\src\weaselware\assets\weaselware.ico
UninstallDisplayIcon={app}\Weaselware.exe
UninstallDisplayName=Weaselware
AppMutex=Local\Weaselware.Monitor
CloseApplications=yes
RestartApplications=no
Compression=lzma2
SolidCompression=yes
OutputDir={#ReleaseDir}
; /D values arrive as strings; even "0" is truthy without conversion.
#if Int(SignedBuild) == 1
OutputBaseFilename=Weaselware-{#AppVersion}-windows-x64-Setup
SignTool=WeaselwareSign
SignedUninstaller=yes
SignedUninstallerDir={#BuildDir}\signed-uninstallers
SignToolRetryCount=3
SignToolMinimumTimeBetween=500
#else
OutputBaseFilename=Weaselware-{#AppVersion}-windows-x64-Setup-unsigned
SignedUninstaller=no
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Weaselware"; Filename: "{app}\Weaselware.exe"; WorkingDir: "{app}"; AppUserModelID: "Weaselware.Monitor"
Name: "{userdesktop}\Weaselware"; Filename: "{app}\Weaselware.exe"; WorkingDir: "{app}"; AppUserModelID: "Weaselware.Monitor"

[Run]
Filename: "{app}\Weaselware.exe"; Description: "Launch Weaselware"; Flags: nowait postinstall skipifsilent
