; Установщик для текущего пользователя без изменения музыкальных папок.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AppSource
  #define AppSource "..\dist\YMusicPlaylistManager"
#endif

[Setup]
AppId={{D690C313-285A-4E0C-B589-6F613B791B1D}
AppName=YMusic Playlist Manager
AppVersion={#AppVersion}
AppPublisher=Kotbuz
AppPublisherURL=https://github.com/Kotbuz/YMusicPlaylistManager
DefaultDirName={localappdata}\Programs\YMusicPlaylistManager
DefaultGroupName=YMusic Playlist Manager
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename=YMusicPlaylistManager-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\YMusicPlaylistManager.exe
SetupIconFile=..\app\assets\app.ico
SetupLogging=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "{#AppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\YMusic Playlist Manager"; Filename: "{app}\YMusicPlaylistManager.exe"

[Run]
Filename: "{app}\YMusicPlaylistManager.exe"; Description: "Запустить YMusic Playlist Manager"; Flags: nowait postinstall skipifsilent
