; GestureToy 的 Windows 安裝程式（Inno Setup 6.7）。packaging\build.ps1 用 PyInstaller 建好的 one-folder 程式編譯它：
;   {#AppDir}\GestureToy.exe       程式本身（PyInstaller 的啟動器＋GestureToy 的 Python 程式碼）
;   {#AppDir}\_internal\           Python、套件、網頁、手部模型（PyInstaller 6 的 contents directory；使用者不用碰）
;   {#AppDir}\_internal\LICENSE.txt、THIRD-PARTY-LICENSES.txt   另外放在安裝資料夾的最上層，打開就看得到
;
; 做法照擁有者另外兩個專案 KaraStrum、MuSheefacT 的安裝程式（docs/build.md「參考 KaraStrum／MuSheefacT 的做法」）：
; 「目前使用者」安裝、不需要系統管理員（預設 {localappdata}\Programs\GestureToy）、繁體中文的安裝精靈、
; 升級與解除安裝前先請在跑的那一份結束（GestureToy.exe --stop）、升級時程式檔整個換掉、/NOSHORTCUTS 給測試用。
;
; 你的設定（%APPDATA%\GestureToy）與本機資料（%LOCALAPPDATA%\GestureToy）解除安裝時會問要不要刪，預設保留；
; 靜默解除安裝一律保留，除非加 /DELETEUSERDATA。跟 gesture_toy\paths.py 一樣認得 GESTURE_TOY_HOME 與
; APPDATA／LOCALAPPDATA 環境變數，所以測試安裝（packaging\smoke_test.ps1）碰不到真的資料夾。
;
; AppId 永遠不准改：Windows 與安裝程式靠它認出「已經裝了 GestureToy」（就地升級、「應用程式」裡只有一筆）。
; tests\test_packaging.py 把它釘住；packaging\smoke_test.ps1 用它找解除安裝的登錄。
; 這個檔是 UTF-8；build.ps1 編譯前會轉成 UTF-8 BOM＋CRLF 的副本（ISCC 把沒有 BOM 的腳本當系統的 ANSI 編碼讀）。

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef NumVersion
  #define NumVersion "0.0.0"
#endif
#ifndef AppDir
  #define AppDir "..\dist\GestureToy"
#endif
#ifndef OutDir
  #define OutDir "..\dist"
#endif
#ifndef IslDir
  #define IslDir "..\build\installer\isl"
#endif
#ifndef IconFile
  #define IconFile "gesture_toy.ico"
#endif

[Setup]
AppId={{C868061E-5726-4985-B589-44AC90215323}
AppName=GestureToy
AppVersion={#AppVersion}
AppVerName=GestureToy {#AppVersion}
AppPublisher=ChouYangEn
AppPublisherURL=https://github.com/ChouYangEn/pc-gesture-toy
AppSupportURL=https://github.com/ChouYangEn/pc-gesture-toy/issues
AppUpdatesURL=https://github.com/ChouYangEn/pc-gesture-toy/releases
VersionInfoVersion={#NumVersion}
VersionInfoDescription=GestureToy 安裝程式
DefaultDirName={autopf}\GestureToy
DefaultGroupName=GestureToy
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutDir}
OutputBaseFilename=GestureToy-Setup-{#AppVersion}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\GestureToy.exe
UninstallDisplayName=GestureToy {#AppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
ShowLanguageDialog=no
; 在跑的那一份由 PrepareToInstall／InitializeUninstall 請它結束（GestureToy.exe --stop），不靠 Restart Manager
CloseApplications=no
RestartApplications=no

[Languages]
Name: "zhtw"; MessagesFile: "{#IslDir}\ChineseTraditional.isl"

[Messages]
; 非官方繁中翻譯（6.1）之後新增的訊息（其餘都有翻）
zhtw.RetryCancelSelectAction=選擇要怎麼做
zhtw.RetryCancelRetry=重試(&T)
zhtw.RetryCancelCancel=取消
zhtw.FinishedLabel=GestureToy 已安裝完成。%n%n從「開始」功能表的 GestureToy 開啟；之後隨時按 Ctrl + Alt + Space 叫出來或收起。結束：右下角系統匣的 GestureToy 圖示 →「結束」。

[CustomMessages]
zhtw.LaunchApp=啟動 GestureToy
zhtw.ShortcutComment=GestureToy：貼在螢幕右邊的生活啟動器（滑鼠、鍵盤、選配的鏡頭手勢）
zhtw.StartupGroup=開機
zhtw.AutostartTask=登入 Windows 時自動啟動 GestureToy
zhtw.AskDeleteUserData=要一併刪除你的 GestureToy 設定與資料嗎？%n%n設定（動作、手勢、自己的圖示、匯入的擴充組、自動備份、「我的東西」複製進來的檔案）：%n%1%n%n本機資料（log、視窗用的瀏覽器資料夾）：%n%2%n%n建議選「否」保留：之後重新安裝（或改用原始碼的 start.bat）會直接沿用。
zhtw.UserDataKept=你的設定與資料仍保留在：%n%1%n%2

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "{cm:AutostartTask}"; GroupDescription: "{cm:StartupGroup}"; Flags: unchecked

[InstallDelete]
; 升級時程式檔整個換掉（設定與資料不在這裡）
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Excludes: "\_internal\LICENSE.txt,\_internal\THIRD-PARTY-LICENSES.txt"; \
  Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#AppDir}\_internal\LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#AppDir}\_internal\THIRD-PARTY-LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; 開機啟動的捷徑跟 tools\autostart.ps1（原始碼版）同一個名字、同一個「啟動」資料夾：永遠只有一個
Name: "{autoprograms}\GestureToy"; Filename: "{app}\GestureToy.exe"; WorkingDir: "{app}"; \
  Comment: "{cm:ShortcutComment}"; Check: WantShortcuts
Name: "{autodesktop}\GestureToy"; Filename: "{app}\GestureToy.exe"; WorkingDir: "{app}"; \
  Comment: "{cm:ShortcutComment}"; Tasks: desktopicon; Check: WantShortcuts
Name: "{userstartup}\GestureToy"; Filename: "{app}\GestureToy.exe"; WorkingDir: "{app}"; \
  Comment: "{cm:ShortcutComment}"; Tasks: autostart; Check: WantShortcuts

[Run]
Filename: "{app}\GestureToy.exe"; Description: "{cm:LaunchApp}"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; 程式自己不會在這裡寫任何東西（exe 不准寫在自己旁邊）；萬一有，也一起清掉
Type: filesandordirs; Name: "{app}\_internal"
Type: dirifempty; Name: "{app}"

[Code]
{ 命令列：/NOSHORTCUTS（或 /NOICONS）＝不建開始功能表、桌面、開機啟動的捷徑（測試安裝用）；
  解除安裝加 /DELETEUSERDATA＝不問，直接刪掉你的設定與本機資料（靜默測試用）。 }
function HasSwitch(Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Name) = 0 then
      Result := True;
end;

function WantShortcuts(): Boolean;
begin
  Result := not (HasSwitch('/NOSHORTCUTS') or HasSwitch('/NOICONS'));
end;

{ 你的資料在哪：跟 gesture_toy\paths.py 同一條規則——有 GESTURE_TOY_HOME 就是它（設定與本機資料在同一個資料夾），
  不然是 APPDATA／LOCALAPPDATA 環境變數（程式讀的就是它們），再不然是 Windows 的已知資料夾。 }
function DataDir(EnvName, Known: String): String;
begin
  Result := Trim(GetEnv('GESTURE_TOY_HOME'));
  if Result = '' then begin
    Result := Trim(GetEnv(EnvName));
    if Result = '' then
      Result := ExpandConstant(Known);
    Result := AddBackslash(Result) + 'GestureToy';
  end;
  Result := RemoveBackslashUnlessRoot(Result);
end;

function SettingsDir(): String;
begin
  Result := DataDir('APPDATA', '{userappdata}');
end;

function LocalDir(): String;
begin
  Result := DataDir('LOCALAPPDATA', '{localappdata}');
end;

{ 請這個資料夾在跑的 GestureToy 結束、等它結束（GestureToy.exe --stop：跟系統匣的「結束」一樣；15 秒還在才強制結束）。
  沒有在跑就什麼都不做。0.2.0（安裝程式之前的 zip 版）沒有 --stop，會跳錯誤框，所以不叫它。 }
procedure StopGestureToy(AppDir: String);
var
  Exe: String;
  MS, LS: Cardinal;
  Code: Integer;
begin
  Exe := AddBackslash(AppDir) + 'GestureToy.exe';
  if not FileExists(Exe) then
    exit;
  if GetVersionNumbers(Exe, MS, LS) and (MS < $00000003) then begin
    Log('not asking ' + Exe + ' to quit: it is older than 0.3.0 and has no --stop');
    exit;
  end;
  if Exec(Exe, '--stop', AppDir, SW_HIDE, ewWaitUntilTerminated, Code) then
    Log('GestureToy.exe --stop: exit code ' + IntToStr(Code))
  else
    Log('GestureToy.exe --stop could not start: ' + SysErrorMessage(Code));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  StopGestureToy(ExpandConstant('{app}'));
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  StopGestureToy(ExpandConstant('{app}'));
end;

{ 開機啟動的捷徑：這次沒勾（例如升級時把勾拿掉），而「啟動」資料夾裡的 GestureToy.lnk 開的就是這一份，就刪掉它；
  開別的東西的（例如 tools\autostart.ps1 給原始碼版建的）不動。
  捷徑的目標用 Shell.Application 讀（Unicode）：WScript.Shell 的捷徑物件走系統的 ANSI 編碼，安裝資料夾有系統編碼
  沒有的字（例如中文的使用者名稱、英文版 Windows）就讀成「??」、永遠對不上（v0.3.0 的 CI 冒煙測試）。 }
function ShortcutTarget(Lnk: String): String;
var
  ShellApp, LnkFolder, LnkItem, LnkObj: Variant;
begin
  Result := '';
  try
    ShellApp := CreateOleObject('Shell.Application');
    LnkFolder := ShellApp.NameSpace(ExtractFileDir(Lnk));
    LnkItem := LnkFolder.ParseName(ExtractFileName(Lnk));
    LnkObj := LnkItem.GetLink;
    Result := LnkObj.Path;
  except
    Log('cannot read ' + Lnk + ': ' + GetExceptionMessage);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Lnk: String;
begin
  if (CurStep = ssPostInstall) and not WizardIsTaskSelected('autostart') then begin
    Lnk := ExpandConstant('{userstartup}\GestureToy.lnk');
    if FileExists(Lnk) and (CompareText(ShortcutTarget(Lnk), ExpandConstant('{app}\GestureToy.exe')) = 0) then begin
      if DeleteFile(Lnk) then
        Log('removed ' + Lnk + ': autostart was not chosen this time');
    end;
  end;
end;

{ 刪一整棵資料夾；路徑超過 MAX_PATH 也刪得掉（先用 \\?\ 的 rd，剩下的再用 DelTree）。 }
procedure RemoveTree(P: String);
var
  Code: Integer;
begin
  if (P = '') or not DirExists(P) then
    exit;
  Exec(ExpandConstant('{cmd}'), '/c rd /s /q "\\?\' + P + '"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if DirExists(P) then
    DelTree(P, True, True, True);
end;

{ 只刪名字叫 GestureToy 的資料夾（GESTURE_TOY_HOME 可能指到任何地方），而且只刪 GestureToy 自己寫的東西；
  資料夾本身要空了才刪（你自己放進去的檔不會被刪）。 }
function IsOurFolder(D: String): Boolean;
begin
  Result := CompareText(ExtractFileName(RemoveBackslashUnlessRoot(D)), 'GestureToy') = 0;
  if not Result then
    Log('not touching ' + D + ': the folder is not named GestureToy');
end;

procedure DeleteSettings(D: String);
begin
  if not IsOurFolder(D) then
    exit;
  DeleteFile(D + '\actions.toml');
  DeleteFile(D + '\actions.toml.tmp');
  DeleteFile(D + '\actions.tmp');
  RemoveTree(D + '\backups');
  RemoveTree(D + '\icons');
  RemoveTree(D + '\gestures');
  RemoveTree(D + '\packs');
  RemoveTree(D + '\files');
  RemoveDir(D);
end;

procedure DeleteLocalData(D: String);
begin
  if not IsOurFolder(D) then
    exit;
  RemoveTree(D + '\logs');
  RemoveTree(D + '\browser-profile');
  RemoveTree(D + '\models');
  RemoveTree(D + '\run');
  DeleteFile(D + '\usage.json');
  DeleteFile(D + '\usage.json.tmp');
  DeleteFile(D + '\history.jsonl');
  DeleteFile(D + '\history.jsonl.tmp');
  DeleteFile(D + '\onboarding.json');
  DeleteFile(D + '\onboarding.json.tmp');
  RemoveDir(D);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  SettingsPath, LocalPath: String;
  Wipe: Boolean;
begin
  if CurUninstallStep = usPostUninstall then begin
    SettingsPath := SettingsDir();
    LocalPath := LocalDir();
    { 已經結束的那一份留下的 run\ 不是你的資料：一律清掉 }
    if IsOurFolder(LocalPath) then
      RemoveTree(LocalPath + '\run');
    Wipe := HasSwitch('/DELETEUSERDATA');
    if (not Wipe) and (not UninstallSilent()) and (DirExists(SettingsPath) or DirExists(LocalPath)) then begin
      if SuppressibleMsgBox(FmtMessage(CustomMessage('AskDeleteUserData'), [SettingsPath, LocalPath]), mbConfirmation,
                            MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
        Wipe := True
      else
        MsgBox(FmtMessage(CustomMessage('UserDataKept'), [SettingsPath, LocalPath]), mbInformation, MB_OK);
    end;
    if Wipe then begin
      DeleteSettings(SettingsPath);
      DeleteLocalData(LocalPath);
    end;
  end;
end;
