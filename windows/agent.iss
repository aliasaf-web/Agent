#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6E0D6C52-3B1A-4C6E-9B38-7A5D1F0A4E21}
AppName=Agent
AppVersion={#AppVersion}
AppPublisher=Agent
DefaultDirName={autopf}\Agent
DefaultGroupName=Agent
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\out
OutputBaseFilename=Agent-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=Agent
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Add a shortcut to the desktop"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Agent"; Filename: "{app}\bin\agent.exe"; WorkingDir: "{userdocs}"
Name: "{autodesktop}\Agent"; Filename: "{app}\bin\agent.exe"; WorkingDir: "{userdocs}"; Tasks: desktopicon

[Run]
Filename: "{app}\bin\agent.exe"; Description: "Open Agent now"; Flags: nowait postinstall skipifsilent
