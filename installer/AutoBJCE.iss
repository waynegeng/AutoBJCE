#define AppName "AutoBJCE"
#define AppVersion "3.2.1"
#define AppPublisher "AutoBJCE"
#define AppExeName "AutoBJCE.exe"

[Setup]
AppId={code:GetInstallAppId}
UsePreviousLanguage=no
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
OutputDir=Output
OutputBaseFilename={#AppName}-{#AppVersion}-Windows-x64-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
MinVersion=6.1sp1
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"; Flags: unchecked

[Files]
Source: "..\dist\AutoBJCE\*"; DestDir: "{app}"; Excludes: "userdata\*,config.json,.env,*.tmp"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "启动 {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
const
  ModernId = '{8D058AF9-5C52-4A6C-9C7A-C3CFA42700F2}';
  LegacyId = '{B2C7DFE3-C9F7-4ADB-B3C9-DC965217A373}';
  UninstallRoot = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\';

var
  SelectedAppId: String;

function HasUserInstall(const Id: String): Boolean;
var
  Path: String;
begin
  Result := RegQueryStringValue(HKCU, UninstallRoot + Id + '_is1',
    'Inno Setup: App Path', Path) and FileExists(AddBackslash(Path) + '{#AppExeName}');
end;

function GetInstallAppId(Param: String): String;
begin
  { Update where the most recent compatibility line lives. Existing per-user
    installations keep their uninstall identity, directory and browser data. }
  if SelectedAppId = '' then
  begin
    if HasUserInstall(LegacyId) then
      SelectedAppId := LegacyId
    else
      SelectedAppId := ModernId;
  end;
  Result := SelectedAppId;
end;

function ExeInAppPaths(const ExeName: String): Boolean;
begin
  Result :=
    RegKeyExists(HKLM, 'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\' + ExeName) or
    RegKeyExists(HKCU, 'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\' + ExeName) or
    RegKeyExists(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\' + ExeName);
end;

function IsChromiumBrowserInstalled(): Boolean;
begin
  { 任意 Chromium 内核浏览器都可以：Chrome / Edge / Brave / Vivaldi / Opera / 国产双核 }
  Result :=
    ExeInAppPaths('chrome.exe') or
    ExeInAppPaths('msedge.exe') or
    ExeInAppPaths('brave.exe') or
    ExeInAppPaths('vivaldi.exe') or
    ExeInAppPaths('opera.exe') or
    ExeInAppPaths('chromium.exe') or
    ExeInAppPaths('360chrome.exe') or
    ExeInAppPaths('360se.exe') or
    ExeInAppPaths('QQBrowser.exe') or
    ExeInAppPaths('sogouexplorer.exe') or
    FileExists(ExpandConstant('{pf}\Google\Chrome\Application\chrome.exe')) or
    FileExists(ExpandConstant('{pf32}\Google\Chrome\Application\chrome.exe')) or
    FileExists(ExpandConstant('{localappdata}\Google\Chrome\Application\chrome.exe')) or
    FileExists(ExpandConstant('{pf}\Microsoft\Edge\Application\msedge.exe')) or
    FileExists(ExpandConstant('{pf32}\Microsoft\Edge\Application\msedge.exe')) or
    FileExists(ExpandConstant('{pf}\BraveSoftware\Brave-Browser\Application\brave.exe')) or
    FileExists(ExpandConstant('{pf32}\BraveSoftware\Brave-Browser\Application\brave.exe')) or
    FileExists(ExpandConstant('{localappdata}\BraveSoftware\Brave-Browser\Application\brave.exe')) or
    FileExists(ExpandConstant('{localappdata}\Vivaldi\Application\vivaldi.exe')) or
    FileExists(ExpandConstant('{localappdata}\Programs\Opera\opera.exe'));
end;

procedure InitializeWizard;
begin
  if (not WizardSilent) and (not IsChromiumBrowserInstalled()) then
  begin
    MsgBox(
      '未检测到 Chromium 内核浏览器。'#13#10#13#10 +
      'AutoBJCE 支持 Chrome / Edge / Brave / Vivaldi / Opera 等任意 Chromium 内核浏览器，' +
      '程序会自动探测，也可以在界面中手动指定。'#13#10#13#10 +
      '你可以继续安装，但首次启动前请先安装其中之一。',
      mbInformation,
      MB_OK
    );
  end;
end;
