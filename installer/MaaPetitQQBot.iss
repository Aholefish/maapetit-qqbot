; MaaPetit QQ 助手 —— Inno Setup 脚本（per-user，免管理员）
; Inno 直接收录源码与运行时，由 packaging\build.ps1 传入 PythonRoot
#ifndef PythonRoot
  #error 请通过 packaging\build.ps1 或 /DPythonRoot 指定 Python 3.13 运行目录
#endif

#ifndef AppVersion
  #define AppVersion "1.1.2-beta0"
#endif
#define AppName "MaaPetit QQ 助手"
#define AppPublisher "MaaPetit QQBot"
#define AppExe "MaaPetitBotDaemon.exe"

[Setup]
AppId={{8F2C6A54-9B6E-4C3D-9E71-2B7A5F1C4D88}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
; 允许用户在向导里改安装目录（默认仍是当前用户 AppData，免管理员）
DefaultDirName={localappdata}\MaaPetitQQBot
DisableDirPage=no
UsePreviousAppDir=yes
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\release-artifacts
OutputBaseFilename=MaaPetitQQBot-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\src\maapetit_bot\assets\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; 静默安装 /S 时不弹任何页（FR-6.4）
DisableFinishedPage=no
; 不记忆上次的任务勾选，避免旧版本勾过的「纯后台运行」在升级时继续生效
UsePreviousTasks=no
SetupLogging=yes

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "autostart"; Description: "开机自动启动（推荐）"; GroupDescription: "启动方式："
Name: "trayFollow"; Description: "托盘图标随 MaaPetit 显示/隐藏（不勾选：始终显示在托盘）"; GroupDescription: "托盘："
Name: "desktopicon"; Description: "在桌面创建「启动 MaaPetit QQ 助手」快捷方式"; GroupDescription: "其它："

[Files]
Source: "{#PythonRoot}\pythonw.exe"; DestDir: "{app}"; DestName: "{#AppExe}"; Flags: ignoreversion
Source: "{#PythonRoot}\pythonw.exe"; DestDir: "{app}"; DestName: "MaaPetitBotCore.exe"; Flags: ignoreversion
Source: "{#PythonRoot}\*.dll"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PythonRoot}\LICENSE.txt"; DestDir: "{app}"; DestName: "Python-LICENSE.txt"; Flags: ignoreversion
Source: "{#PythonRoot}\DLLs\*"; DestDir: "{app}\DLLs"; Flags: ignoreversion
Source: "{#PythonRoot}\Lib\*"; DestDir: "{app}\Lib"; Excludes: "site-packages\*,__pycache__\*,*.pyc,test\*,idlelib\*,ensurepip\*,tkinter\*"; Flags: recursesubdirs ignoreversion
Source: "..\.venv\Lib\site-packages\*"; DestDir: "{app}\Lib\site-packages"; Excludes: "__pycache__\*,*.pyc,pip\*,pip-*.dist-info\*,PyInstaller\*,pyinstaller*\*,_pyinstaller*\*,pytest*\*,_pytest\*,tests\*,*.pth"; Flags: recursesubdirs ignoreversion
Source: "..\src\maapetit_bot\*"; DestDir: "{app}\src\maapetit_bot"; Excludes: "__pycache__\*,*.pyc"; Flags: recursesubdirs ignoreversion
Source: "..\launcher.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CHANGELOG.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "python313._pth"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
; 旧版本用过的快捷方式名，升级时清掉，避免桌面/开始菜单出现重复入口
Type: files; Name: "{userdesktop}\MaaPetit QQ 助手.lnk"
Type: files; Name: "{group}\启动.lnk"

[Registry]
; 用户级自启，不写 HKLM、不请求管理员（FR-1.1）
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; \
    ValueName: "MaaPetitQQBot"; ValueData: """{app}\{#AppExe}"" ""{app}\launcher.py"" daemon"; \
    Tasks: autostart; Flags: uninsdeletevalue

[Icons]
; 开始菜单：显式给出「启动机器人」和「打开控制台」，避免装完找不到入口
Name: "{group}\启动机器人"; Filename: "{app}\{#AppExe}"; Parameters: """{app}\launcher.py"" start"; WorkingDir: "{app}"
Name: "{group}\打开控制台"; Filename: "{app}\{#AppExe}"; Parameters: """{app}\launcher.py"" console"; WorkingDir: "{app}"
Name: "{group}\停止"; Filename: "{app}\{#AppExe}"; Parameters: """{app}\launcher.py"" stop"; WorkingDir: "{app}"
Name: "{group}\退出"; Filename: "{app}\{#AppExe}"; Parameters: """{app}\launcher.py"" quit"; WorkingDir: "{app}"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
; 桌面入口：完全退出后不重装也能双击启动（会重新装回登录自启）
Name: "{userdesktop}\启动 MaaPetit QQ 助手"; Filename: "{app}\{#AppExe}"; Parameters: """{app}\launcher.py"" start"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
; 安装完成后直接启动守护（安装即用）；静默安装同样启动
Filename: "{app}\{#AppExe}"; Parameters: """{app}\launcher.py"" daemon --tray-always"; Tasks: not trayFollow; Flags: shellexec nowait postinstall
Filename: "{app}\{#AppExe}"; Parameters: """{app}\launcher.py"" daemon --tray-follow"; Tasks: trayFollow; Flags: shellexec nowait postinstall

[UninstallRun]
; 只结束本插件自己的进程，绝不触碰 MaaPetit（FR-6.5 / §8.3）
Filename: "{sys}\taskkill.exe"; Parameters: "/IM MaaPetitBotDaemon.exe /F"; Flags: runhidden skipifdoesntexist; RunOnceId: "KillDaemon"
Filename: "{sys}\taskkill.exe"; Parameters: "/IM MaaPetitBotCore.exe /F"; Flags: runhidden skipifdoesntexist; RunOnceId: "KillCore"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  // 升级/覆盖安装前先停掉旧进程，否则 exe 被占用会覆盖失败
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM MaaPetitBotDaemon.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM MaaPetitBotCore.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{cmd}'), '/c ping -n 2 127.0.0.1 >nul', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if UninstallSilent then
  begin
    // 静默卸载不弹窗，默认保留配置与白名单
    Exit;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{app}\data');
    if DirExists(DataDir) then
    begin
      if MsgBox('是否保留配置与白名单？' + #13#10 +
                '选择「否」将删除 AppID/Secret、白名单与本地日志。', mbConfirmation, MB_YESNO or MB_DEFBUTTON1) = IDNO then
      begin
        DelTree(DataDir, True, True, True);
        DelTree(ExpandConstant('{app}\cache'), True, True, True);
      end;
    end;
  end;
end;
