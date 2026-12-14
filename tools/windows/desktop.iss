; The builder defines BuildVersion, OutputName, WheelName and the SHA-256 download list.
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
UninstallDisplayIcon={app}\Project Auditor.exe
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
english.Consent=Download and install the Project Auditor runtime?%n%nSetup needs about 271 MiB from www.python.org (Python) and files.pythonhosted.org (Qt, WebEngine and other packages). These services receive your IP address and file requests. No project data is sent.%n%nFiles are checked against SHA-256 hashes and installed only for your account. Allow at least 3 GB of free space. You need no separate Python installation. Choose No to return without downloading.
russian.Consent=Скачать и установить компоненты Project Auditor?%n%nМастер загрузит около 271 МиБ с www.python.org (Python) и files.pythonhosted.org (Qt, WebEngine и другие пакеты). Эти сайты получат ваш IP-адрес и названия запрошенных файлов. Данные проектов не передаются.%n%nМастер проверит SHA-256 каждого файла и установит компоненты только для вашей учётной записи. Нужно не менее 3 ГБ свободного места. Отдельно устанавливать Python не придётся. Нажмите «Нет», чтобы вернуться без загрузки.
english.Failed=Setup could not verify or prepare the required components. Check your connection and free space, then restart Setup. No application was installed.
russian.Failed=Не удалось проверить или подготовить компоненты. Проверьте соединение и свободное место, затем запустите установщик заново. Приложение не установлено.
english.Preparing=Checking files and preparing the application…
russian.Preparing=Проверяем файлы и готовим приложение…

[Files]
Source: "bootstrap.exe"; Flags: dontcopy
Source: "bundle.py"; Flags: dontcopy
Source: "windows-inputs.json"; Flags: dontcopy
Source: "{#WheelName}"; Flags: dontcopy
Source: "{tmp}\payload\THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"; ExternalSize: 65536; Flags: external ignoreversion
Source: "{tmp}\payload\licenses\*"; DestDir: "{app}\licenses"; ExternalSize: 10485760; Flags: external recursesubdirs ignoreversion
Source: "{tmp}\payload\runtime\*"; DestDir: "{app}\runtime"; ExternalSize: 1073741824; Flags: external recursesubdirs ignoreversion
Source: "Project Auditor.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Project Auditor"; Filename: "{app}\Project Auditor.exe"; WorkingDir: "{app}"; AppUserModelID: "ProjectAuditor.Desktop"

[Run]
Filename: "{app}\Project Auditor.exe"; Description: "{cm:OpenApp}"; Flags: postinstall nowait skipifsilent unchecked

[Code]
var
  Downloads: TDownloadWizardPage;
  Progress: TOutputProgressWizardPage;
  Prepared: Boolean;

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

procedure InitializeWizard;
begin
  Downloads := CreateDownloadPage(SetupMessage(msgWizardPreparing), SetupMessage(msgPreparingDesc), nil);
  Downloads.ShowBaseNameInsteadOfUrl := True;
  Progress := CreateOutputProgressPage(SetupMessage(msgWizardPreparing), CustomMessage('Preparing'));
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Status: Integer;
begin
  Result := True;
  if (CurPageID <> wpReady) or Prepared then Exit;
  Result := False;
  if WizardSilent then Exit;
  if not DestinationFree then begin
    MsgBox(CustomMessage('Conflict'), mbError, MB_OK);
    Exit;
  end;
  if MsgBox(CustomMessage('Consent'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then Exit;
  try
    Downloads.Clear;
#include "downloads.iss"
    Downloads.Show;
    try
      Downloads.Download;
    finally
      Downloads.Hide;
    end;
    Progress.Show;
    try
      Progress.SetText(CustomMessage('Preparing'), '');
      ExtractTemporaryFile('bootstrap.exe');
      ExtractTemporaryFile('bundle.py');
      ExtractTemporaryFile('windows-inputs.json');
      ExtractTemporaryFile('{#WheelName}');
      if not Exec(ExpandConstant('{tmp}\bootstrap.exe'), '--prepare-approved',
                  ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Status) then
        RaiseException('Preparation failed');
      if (Status <> 0) or not FileExists(ExpandConstant('{tmp}\payload\runtime\pythonw.exe')) then
        RaiseException('Invalid runtime');
      Prepared := True;
      Result := True;
    finally
      Progress.Hide;
    end;
  except
    if not Downloads.AbortedByUser then MsgBox(CustomMessage('Failed'), mbError, MB_OK);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not DestinationFree then Result := CustomMessage('Conflict');
  if not Prepared then Result := CustomMessage('Failed');
end;
