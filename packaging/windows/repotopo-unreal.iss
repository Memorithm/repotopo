; Optional packaged RepoTopo + cooked Studio runtime. No Editor or engine installer.
#ifndef AppVersion
  #error "AppVersion must be supplied"
#endif

[Setup]
AppId={{8E490DF0-BB50-4AA2-8FF9-83C564C54637}
AppName=RepoTopo Unreal
AppVersion={#AppVersion}
AppPublisher=Memorithm
AppPublisherURL=https://github.com/Memorithm/repotopo
DefaultDirName={localappdata}\Programs\RepoTopo-Unreal
DefaultGroupName=RepoTopo Unreal
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist-unreal
OutputBaseFilename=RepoTopo-Unreal
Compression=lzma2/normal
SolidCompression=no
WizardStyle=modern
LanguageDetectionMethod=none
UninstallDisplayName=RepoTopo Unreal {#AppVersion}

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[CustomMessages]
en.Launch=Open RepoTopo Unreal
fr.Launch=Ouvrir RepoTopo Unreal
en.Prerequisites=Install the packaged Unreal runtime prerequisites if needed (may request elevation)
fr.Prerequisites=Installer les prérequis Unreal fournis si nécessaire (peut demander une élévation)

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "build\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\RepoTopo Unreal"; Filename: "{app}\RepoTopo-Unreal-window.cmd"; WorkingDir: "{userdocs}"
Name: "{group}\{cm:UninstallProgram,RepoTopo Unreal}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\RepoTopo Unreal"; Filename: "{app}\RepoTopo-Unreal-window.cmd"; WorkingDir: "{userdocs}"; Tasks: desktopicon

[Run]
Filename: "{app}\Studio\Engine\Extras\Redist\en-us\UEPrereqSetup_x64.exe"; Description: "{cm:Prerequisites}"; Flags: postinstall unchecked skipifsilent waituntilterminated; Check: HasPrerequisites
Filename: "{app}\RepoTopo-Unreal-window.cmd"; Description: "{cm:Launch}"; WorkingDir: "{userdocs}"; Flags: postinstall nowait skipifsilent shellexec

[Code]
function HasPrerequisites: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\Studio\Engine\Extras\Redist\en-us\UEPrereqSetup_x64.exe'));
end;
