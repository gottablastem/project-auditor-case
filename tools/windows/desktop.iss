; No external sources or download fallbacks. Files are compiled directly into Setup.
[Setup]
AppId=ProjectAuditor.Desktop.{#BuildVersion}
AppName=Project Auditor
AppVersion={#BuildVersion}
AppVerName=Project Auditor {#BuildVersion}
VersionInfoVersion={#BuildVersion}.0
DefaultDirName={localappdata}\Programs\Project Auditor Desktop\{#BuildVersion}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.17763
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
UsePreviousAppDir=no
UsePreviousLanguage=no
ShowLanguageDialog=no
AlwaysShowDirOnReadyPage=yes
SetupIconFile=app.ico
UninstallDisplayIcon={app}\ProjectAuditor.exe
UninstallDisplayName=Project Auditor {#BuildVersion}
OutputDir=result
OutputBaseFilename={#OutputName}
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=no
RestartApplications=no
SetupLogging=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Messages]
english.FinishedLabel=Project Auditor is installed. To start it now, select “Open Project Auditor”. You can also open it from the Start menu.
russian.FinishedLabel=Project Auditor установлен. Чтобы запустить его сейчас, отметьте «Открыть Project Auditor». Позже приложение можно открыть через меню «Пуск».

[CustomMessages]
english.Conflict=This installation needs a new application folder and Start menu shortcut. Uninstall the existing desktop version or check the destination. Your files were not replaced.
russian.Conflict=Нужны свободная папка приложения и ярлык в меню «Пуск». Удалите установленную версию через «Приложения» или проверьте папку. Ваши файлы не заменены.
english.OpenApp=Open Project Auditor
russian.OpenApp=Открыть Project Auditor
english.LocalInstall=Setup includes all application files. No downloads or Python installation are needed.
russian.LocalInstall=Все компоненты уже в установщике. Подключение к интернету и отдельная установка Python не нужны.

[Files]
Source: "payload\legal\*"; DestDir: "{app}\legal"; Flags: recursesubdirs ignoreversion
Source: "payload\THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "payload\licenses\*"; DestDir: "{app}\licenses"; Flags: recursesubdirs ignoreversion
Source: "payload\runtime\*"; DestDir: "{app}\runtime"; Flags: recursesubdirs ignoreversion
Source: "ProjectAuditor.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Project Auditor"; Filename: "{app}\ProjectAuditor.exe"; WorkingDir: "{app}"; AppUserModelID: "ProjectAuditor.Desktop"

[Run]
Filename: "{app}\ProjectAuditor.exe"; Description: "{cm:OpenApp}"; Flags: postinstall nowait skipifsilent unchecked

[Code]
function DestinationFree: Boolean;
var
  Target, Shortcut: String;
begin
  Target := ExpandConstant('{localappdata}\Programs\Project Auditor Desktop\{#BuildVersion}');
  Shortcut := ExpandConstant('{userprograms}\Project Auditor.lnk');
  Result :=
    (CompareText(ExpandConstant('{app}'), Target) = 0) and
    not DirExists(Target) and not FileExists(Target) and not FileExists(Shortcut) and
    not RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\ProjectAuditor.Desktop.{#BuildVersion}_is1');
end;

function InitializeSetup: Boolean;
begin
  Result := not WizardSilent;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := CustomMessage('LocalInstall') + NewLine + NewLine + MemoDirInfo;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID <> wpReady then Exit;
  Result := DestinationFree;
  if not Result then MsgBox(CustomMessage('Conflict'), mbError, MB_OK);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not DestinationFree then Result := CustomMessage('Conflict');
end;
