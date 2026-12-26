; RepoTopo installer for Windows 10/11 (Inno Setup 6).
; Self-contained: embeds Python (embeddable distribution) and MinGit, so
; nothing has to be installed first. Per-user install, no administrator rights.
; Built by .github/workflows/windows-installer.yml from build\ (see build.ps1).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F1C3E2A-7B9D-4C55-9E21-5A0D3B8F4E77}
AppName=RepoTopo
AppVersion={#AppVersion}
AppPublisher=Memorithm
AppPublisherURL=https://github.com/Memorithm/repotopo
DefaultDirName={localappdata}\Programs\RepoTopo
DefaultGroupName=RepoTopo
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=RepoTopo-Setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
LanguageDetectionMethod=none
ChangesEnvironment=yes
UninstallDisplayName=RepoTopo {#AppVersion}

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[CustomMessages]
fr.AddToPath=Ajouter la commande « repotopo » au PATH (terminal, serveur MCP)
en.AddToPath=Add the "repotopo" command to PATH (terminal, MCP server)
fr.Launch=Ouvrir RepoTopo
en.Launch=Open RepoTopo

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "addtopath"; Description: "{cm:AddToPath}"

[Files]
Source: "build\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\RepoTopo"; Filename: "{app}\RepoTopo-window.cmd"; WorkingDir: "{userdocs}"
Name: "{group}\{cm:UninstallProgram,RepoTopo}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\RepoTopo"; Filename: "{app}\RepoTopo-window.cmd"; WorkingDir: "{userdocs}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; \
    ValueData: "{olddata};{app}"; Tasks: addtopath; Check: NeedsAddPath(ExpandConstant('{app}'))

[Run]
Filename: "{app}\RepoTopo-window.cmd"; Description: "{cm:Launch}"; WorkingDir: "{userdocs}"; \
    Flags: postinstall nowait skipifsilent shellexec

[Code]
function NeedsAddPath(Dir: string): Boolean;
var
  Paths: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Paths) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Paths) + ';') = 0;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Paths, Rest, Entry, Kept, Dir: string;
  P: Integer;
begin
  if CurUninstallStep <> usPostUninstall then exit;
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Paths) then exit;
  { Remove only entries equal to the install folder (case-insensitive), keep the rest as is. }
  Dir := Uppercase(RemoveBackslashUnlessRoot(ExpandConstant('{app}')));
  Rest := Paths;
  Kept := '';
  while Rest <> '' do
  begin
    P := Pos(';', Rest);
    if P > 0 then
    begin
      Entry := Copy(Rest, 1, P - 1);
      Delete(Rest, 1, P);
    end else
    begin
      Entry := Rest;
      Rest := '';
    end;
    if (Entry <> '') and (Uppercase(RemoveBackslashUnlessRoot(Trim(Entry))) <> Dir) then
    begin
      if Kept <> '' then Kept := Kept + ';';
      Kept := Kept + Entry;
    end;
  end;
  if Kept <> Paths then
    RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Kept);
end;
