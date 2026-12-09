; PartCAD, 2026
;
; Licensed under Apache License, Version 2.0.
;
; The Windows installer for the PartCAD IDE. Compiled by ../build.sh, which
; passes the version and the output location on the command line; everything
; else is here.
;
;   ISCC.exe /DVersion=0.7.158 /O<output directory> /F<file name> partcad-ide.iss
;
; It installs per user by default -- into %LOCALAPPDATA%\PartCAD IDE, without a
; UAC prompt -- and offers "for all users" in the wizard for someone who has an
; administrator account and wants it in Program Files. That is the same choice
; the editors this one is built from offer, and the reason the registry entries
; below use HKA: they follow the installation into HKCU or HKLM.
;
; It also asks where PartCAD keeps its data -- the "PartCAD data folder" page,
; PartCAD's internal state directory -- and saves the answer with the `pc` it
; installs. A silent install names it on the command line instead:
;
;   partcad-ide-<version>-windows-x86_64-setup.exe /VERYSILENT /INTERNALSTATEDIR=D:\PartCAD

#ifndef Version
  #define Version "0.0.0"
#endif

; Where the built application is. ../build.sh passes it absolutely, with
; /DAppDir, and has to: Inno resolves a relative source against this file's own
; directory without normalizing it, so a relative '[Files]' source survives into
; every path it opens and adds 31 characters to each. The deepest file in the
; application is 245 characters absolute and 276 that way, MAX_PATH is 260, and
; the compiler is not long-path aware -- it aborts with "The system cannot find
; the path specified" and names neither a line nor a file.
#ifndef AppDir
  #define AppDir "..\..\..\dist\ide\partcad-ide"
#endif

; The licence shown in the wizard, passed absolutely for a different reason: it
; is resolved relative to *this file*, and this file moved a level deeper in
; #553. That silently turned '..\..\' from the repository root into 'ide/', and
; Inno aborted with `Could not read "...\installer\..\..\LICENSE.txt"`.
#ifndef LicenseFile
  #define LicenseFile "..\..\..\LICENSE.txt"
#endif

; The directory holding the two images the wizard is drawn with, ../resources.
; Passed in absolutely for the same reason the licence is: it resolves relative
; to *this file*, so the fallback below is wrong the next time this file moves.
#ifndef Branding
  #define Branding "..\resources"
#endif

; All three fallbacks are for compiling this by hand from this directory. They
; are correct for the current depth -- and are exactly what breaks the next time
; this file moves, which is why build.sh passes all three in.

#define AppName "PartCAD IDE"
#define AppExeName "partcad-ide.exe"

[Setup]
; Fixed for the lifetime of the product: Windows recognizes an upgrade, and an
; uninstall, by this and nothing else. Never regenerate it.
AppId={{0F1D6B4E-3C5A-4C1B-9A7E-1C0A9D2E8B31}
AppName={#AppName}
AppVersion={#Version}
AppVerName={#AppName} {#Version}
AppPublisher=PartCAD
AppPublisherURL=https://partcad.org/
AppSupportURL=https://github.com/partcad/partcad/issues
AppUpdatesURL=https://github.com/partcad/partcad/releases
VersionInfoVersion={#Version}
VersionInfoProductName={#AppName}

; Not {autopf}, which for one user is %LOCALAPPDATA%\Programs: Setup cannot
; install a path longer than MAX_PATH (260), whatever Windows is configured to
; allow -- Setup.exe is not marked long-path aware, and it refuses the \\?\
; prefix that would get around it -- and the editor's extensions carry files
; more than 200 characters deep. "Programs\" is nine of the characters those
; files have left, so DefaultAppDir below goes without it; the directory for
; all users is {commonpf}\{#AppName}, as it was. ../tools/check_install_paths.py
; measures the application against both before this is compiled, with the
; longest user name Windows allows, and both have to change together.
;
; An installation from before this keeps its directory when it is upgraded
; (UsePreviousAppDir), so it is the new ones that get the shorter path. The
; check reports the longest user name an upgrade in the old directory fits
; rather than failing on it; ../README.md has why.
DefaultDirName={code:DefaultAppDir}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
LicenseFile={#LicenseFile}

; Per user unless the person running it asks for otherwise, which is what makes
; the common case a double click with no prompt.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline

; The application is 64-bit, and so is every Windows this supports.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

; lzma2/max would save roughly a tenth of a gigabyte-sized payload and cost the
; build the better part of an hour. Raise it if a release build ever has the
; time to spare.
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern

; Both are set because the installer writes outside {app}: the PATH entries in
; [Code], and the context menu entries in [Registry].
ChangesEnvironment=yes
ChangesAssociations=yes

UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExeName}
; The icon is rendered from the project logo by the build, which can only do it
; where its renderers are installed. ../build.sh defines HaveIcon when there is
; one; without it the installer keeps Inno Setup's own icon.
#ifdef HaveIcon
SetupIconFile={#AppDir}\partcad-ide.ico
#endif

; The wizard itself: the panel beside the welcome and finished pages, and the
; badge in the header of the pages between them. Both are the project logo,
; rendered by ../tools/make_icons.py, so that what someone downloads looks like
; PartCAD from its first page rather than from the moment it finishes. Bitmaps,
; because that is the format every Inno Setup reads. Unconditional, unlike the
; icon above: these are in git rather than rendered by the build, so there is no
; case where they are missing and Inno Setup's own artwork has to do.
WizardImageFile={#Branding}\partcad-ide-wizard.bmp
WizardSmallImageFile={#Branding}\partcad-ide-wizard-small.bmp

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "addcontextmenufiles"; Description: "Add ""Open with {#AppName}"" to the file context menu"; GroupDescription: "Other:"; Flags: unchecked
Name: "addcontextmenufolders"; Description: "Add ""Open with {#AppName}"" to the folder context menu"; GroupDescription: "Other:"; Flags: unchecked
Name: "addtopath"; Description: "Add ""partcad-ide"" and ""pc"" to PATH (needs a new terminal)"; GroupDescription: "Other:"

; An upgrade installs over the previous one and [Files] only overwrites, so
; anything the old build put in {app} that the new one does not survives. That
; is harmless for an extension whose directory name changes only in its version
; -- the editor loads the newest directory it finds for an id and ignores the
; rest -- and not harmless when the id itself changes: two directories with two
; different ids are two extensions, both loaded, both contributing the same
; "partcad-container" activity bar entry and racing to register the same command
; ids. The id did change, from "PartCAD.partcad" to "PartCAD.partcad-official",
; so the directories PartCAD's own extensions live in are cleared before [Files]
; puts this build's back. Nothing of the user's is under here: extensions they
; install go to the data folder ("%USERPROFILE%\.partcad-ide"), and everything in
; this directory is shipped by the installer and copied again below.
[InstallDelete]
Type: filesandordirs; Name: "{app}\resources\app\extensions\partcad.partcad-*"

; The uninstaller removes what [Files] installed and nothing else, and leaves
; every directory something else has written into -- {app} itself included. The
; editor writes into one as it runs: VSCodium 1.140 ships a Node.js compile cache
; under "resources\app\node-compile-cache" and opens it on Windows asking for
; "readOnly", which the Node.js inside its Electron (24.21) does not know and
; ignores, so every editor process that exits cleanly adds an entry there for
; each module the packaged cache did not cover -- the extension host does, for
; PartCAD's own extension. It is only a cache, the editor's own, and it goes
; with the application.
[UninstallDelete]
Type: filesandordirs; Name: "{app}\resources\app\node-compile-cache"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Registry]
; So that "partcad-ide" works in the Run dialog and in Start menu search.
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\{#AppExeName}"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExeName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\{#AppExeName}"; ValueType: string; ValueName: "Path"; ValueData: "{app}"

; The URL scheme the editor is branded with (product.overlay.json), so that a
; partcad-ide:// link opens this application and not a VSCodium beside it.
Root: HKA; Subkey: "Software\Classes\partcad-ide"; ValueType: string; ValueName: ""; ValueData: "URL:{#AppName} Protocol"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\partcad-ide"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\partcad-ide\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExeName},0"
Root: HKA; Subkey: "Software\Classes\partcad-ide\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExeName}"" --open-url -- ""%1"""

Root: HKA; Subkey: "Software\Classes\*\shell\{#AppName}"; ValueType: string; ValueName: ""; ValueData: "Open w&ith {#AppName}"; Tasks: addcontextmenufiles; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\*\shell\{#AppName}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExeName}"; Tasks: addcontextmenufiles
Root: HKA; Subkey: "Software\Classes\*\shell\{#AppName}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExeName}"" ""%1"""; Tasks: addcontextmenufiles

Root: HKA; Subkey: "Software\Classes\Directory\shell\{#AppName}"; ValueType: string; ValueName: ""; ValueData: "Open w&ith {#AppName}"; Tasks: addcontextmenufolders; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Directory\shell\{#AppName}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExeName}"; Tasks: addcontextmenufolders
Root: HKA; Subkey: "Software\Classes\Directory\shell\{#AppName}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExeName}"" ""%V"""; Tasks: addcontextmenufolders
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#AppName}"; ValueType: string; ValueName: ""; ValueData: "Open w&ith {#AppName}"; Tasks: addcontextmenufolders; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#AppName}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExeName}"; Tasks: addcontextmenufolders
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#AppName}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExeName}"" ""%V"""; Tasks: addcontextmenufolders

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
{ Where the application goes unless the user says otherwise. See DefaultDirName
  for why the one for one user is not where autopf would put it. A brace comment
  ends at the first closing brace, so no constant is spelled out in here. }
function DefaultAppDir(Param: String): String;
begin
  if IsAdminInstallMode then
    Result := ExpandConstant('{commonpf}\{#AppName}')
  else
    Result := ExpandConstant('{localappdata}\{#AppName}');
end;

{ The two directories that go on PATH: the editor's command line launcher, and
  the PartCAD command line tools the application carries. }

function PathRootKey: Integer;
begin
  if IsAdminInstallMode then
    Result := HKEY_LOCAL_MACHINE
  else
    Result := HKEY_CURRENT_USER;
end;

function PathSubKey: String;
begin
  if IsAdminInstallMode then
    Result := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'
  else
    Result := 'Environment';
end;

function PathDirectory(const Index: Integer): String;
begin
  if Index = 0 then
    Result := ExpandConstant('{app}\bin')
  else
    Result := ExpandConstant('{app}\resources\partcad-cli');
end;

procedure AddToPath(const Directory: String);
var
  Paths: String;
begin
  if not RegQueryStringValue(PathRootKey, PathSubKey, 'Path', Paths) then
    Paths := '';
  if Pos(';' + Uppercase(Directory) + ';', ';' + Uppercase(Paths) + ';') > 0 then
    Exit;
  if (Paths <> '') and (Paths[Length(Paths)] <> ';') then
    Paths := Paths + ';';
  RegWriteExpandStringValue(PathRootKey, PathSubKey, 'Path', Paths + Directory);
end;

procedure RemoveFromPath(const Directory: String);
var
  Paths: String;
  Position: Integer;
begin
  if not RegQueryStringValue(PathRootKey, PathSubKey, 'Path', Paths) then
    Exit;
  { Searched with a separator on each side so that a directory whose name ends
    with another entry's name is not mistaken for it. The match position in the
    padded string is the position of the directory itself in Paths. }
  Position := Pos(';' + Uppercase(Directory) + ';', ';' + Uppercase(Paths) + ';');
  if Position = 0 then
    Exit;
  Delete(Paths, Position, Length(Directory) + 1);
  if (Paths <> '') and (Paths[Length(Paths)] = ';') then
    Delete(Paths, Length(Paths), 1);
  RegWriteExpandStringValue(PathRootKey, PathSubKey, 'Path', Paths);
end;

{ The "PartCAD data folder" page: PartCAD's internal state directory, where it
  keeps the CAD sandboxes, caches, git clones, daemon sockets and the Build vs
  Buy choices. Not the editor's own data folder, %USERPROFILE%\.partcad-ide,
  which this installer leaves alone.

  The page starts from what is configured: the top-level internalStateDir key in
  the user's PartCAD configuration, read line by line because there is no YAML
  reader here and resolved the way PartCAD resolves it, and otherwise the
  default, the folder that configuration is in. An
  upgrade skips it, the way it skips the destination page: the answer was given
  at the first install, and "pc system set internal-state-dir" changes it any
  time. /INTERNALSTATEDIR= on the command line fills it in, which is what a
  silent install has instead of the page.

  The answer is saved by the pc.exe this installs, after the files are in
  place, and only when it says something new -- a changed folder, or one named
  on the command line. Saved through pc rather than written into the file here:
  pc checks the folder can be used, stops the daemons still running in the old
  one, and knows the file's format. }
var
  DataDirPage: TInputDirWizardPage;
  DataDirSpace: TNewStaticText;
  DataDirConfigured: String;
  DataDirAsked: Boolean;

function IsAbsolutePath(const Path: String): Boolean;
begin
  Result := ((Length(Path) >= 3) and (Path[2] = ':') and ((Path[3] = '\') or (Path[3] = '/')))
    or (Copy(Path, 1, 2) = '\\');
end;

{ The folder PartCAD keeps its configuration in (UserConfig.get_config_dir):
  .partcad in HOME when that is set, as a Git for Windows or MSYS2 user often
  has it, and in the user's profile otherwise. A configuration read from
  anywhere else is one PartCAD does not read, and saving the page's answer
  would then change a setting nobody asked to change. "~" is not this folder's
  parent: Python expands it to the profile whatever HOME says. }
function PartCADConfigDir: String;
begin
  Result := GetEnv('HOME');
  if Result = '' then
    Result := GetEnv('USERPROFILE');
  Result := RemoveBackslashUnlessRoot(Result) + '\.partcad';
end;

{ lstrcpynW copies at most MaxLength - 1 characters, and a terminator, into
  Dest's own characters: Pascal Script hands an external function a String
  parameter as a pointer to its characters, and a var parameter as a pointer
  to the variable. }
procedure CopyCharacters(Dest: String; var Source: Integer; MaxLength: Integer);
  external 'lstrcpynW@kernel32.dll stdcall';

{ The character whose UTF-16 code unit is Code, 0 to $FFFF.

  Not Chr, whatever its declaration says: Pascal Script truncates its argument
  to eight bits and maps that through the ANSI code page, which is how the
  Install job in build-ide-standalone.yml once read U+1D538, written
  \U0001D538, back as "58". A typecast such as WideChar(Code) does not compile.
  So the code unit is laid out in memory instead, as the low word of an
  Integer, which comes first and is followed by a zero word, and Windows copies
  that character and its terminator into a string. }
function CodeUnit(Code: Integer): String;
var
  Source: Integer;
begin
  Source := Code;
  SetLength(Result, 1);
  CopyCharacters(Result, Source, 2);
end;

{ The text a double-quoted YAML escape stands for, the one whose backslash is
  Written[At], and in Taken how many characters it is written with. \x, \u and
  \U carry a code point in hexadecimal, made a surrogate pair past $FFFF; the
  letters YAML names are their control and space characters; anything else
  after a backslash (\\, \", \/, a space) is itself. An escape YAML would
  refuse, such as \u with too few digits, is kept as it is written. PartCAD
  never writes one -- it writes a path's characters as they are -- but a person
  editing the file may.

  Every character an escape stands for is made by CodeUnit, the named ones
  too, so that none of them depends on how Pascal Script stores a character
  literal past #$7F. }
function YamlEscape(const Written: String; At: Integer; var Taken: Integer): String;
var
  Letter, Hex: String;
  Digits, Code: Integer;
begin
  Letter := Copy(Written, At + 1, 1);
  Taken := 2;
  Digits := 0;
  Code := -1;
  if Letter = 'x' then
    Digits := 2
  else if Letter = 'u' then
    Digits := 4
  else if Letter = 'U' then
    Digits := 8
  else if Letter = '0' then
    Code := 0
  else if Letter = 'a' then
    Code := 7
  else if Letter = 'b' then
    Code := 8
  else if Letter = 't' then
    Code := 9
  else if Letter = 'n' then
    Code := 10
  else if Letter = 'v' then
    Code := 11
  else if Letter = 'f' then
    Code := 12
  else if Letter = 'r' then
    Code := 13
  else if Letter = 'e' then
    Code := 27
  else if Letter = 'N' then
    Code := $85
  else if Letter = '_' then
    Code := $A0
  else if Letter = 'L' then
    Code := $2028
  else if Letter = 'P' then
    Code := $2029;
  if Digits > 0 then
  begin
    Hex := Copy(Written, At + 2, Digits);
    if Length(Hex) = Digits then
      Code := StrToIntDef('$' + Hex, -1);
    if (Code < 0) or (Code > $10FFFF) then
    begin
      Result := '\' + Letter;
      Exit;
    end;
    Taken := 2 + Digits;
  end;
  if Code < 0 then
    Result := Letter
  else if Code > $FFFF then
  begin
    Code := Code - $10000;
    Result := CodeUnit($D800 + (Code shr 10)) + CodeUnit($DC00 + (Code and $3FF));
  end
  else
    Result := CodeUnit(Code);
end;

{ The scalar a YAML value starts with. A quoted one runs to its closing quote,
  with whatever comment follows it left out -- 'cache' # data is cache -- and
  its escapes undone: YamlEscape's in double quotes, a doubled quote in single
  ones. A plain one runs to a comment. }
function YamlScalar(const Written: String): String;
var
  I, Taken: Integer;
  Quote: String;
begin
  Result := '';
  Quote := Copy(Written, 1, 1);
  if (Quote = '"') or (Quote = '''') then
  begin
    I := 2;
    while I <= Length(Written) do
    begin
      if (Quote = '"') and (Written[I] = '\') and (I < Length(Written)) then
      begin
        Result := Result + YamlEscape(Written, I, Taken);
        I := I + Taken;
      end
      else if Copy(Written, I, 1) = Quote then
      begin
        if (Quote = '''') and (Copy(Written, I + 1, 1) = '''') then
        begin
          Result := Result + '''';
          I := I + 2;
        end
        else
          Exit;
      end
      else
      begin
        Result := Result + Written[I];
        I := I + 1;
      end;
    end;
  end
  else if Quote <> '#' then
  begin
    I := Pos(' #', Written);
    if I > 0 then
      Result := Trim(Copy(Written, 1, I - 1))
    else
      Result := Written;
  end;
end;

function ConfiguredDataDir: String;
var
  Lines: TArrayOfString;
  I: Integer;
  Key: String;
begin
  Result := '';
  Key := 'internalStateDir:';
  if not LoadStringsFromFile(PartCADConfigDir + '\config.yaml', Lines) then
    Exit;
  for I := 0 to GetArrayLength(Lines) - 1 do
    if Copy(Lines[I], 1, Length(Key)) = Key then
    begin
      Result := YamlScalar(Trim(Copy(Lines[I], Length(Key) + 1, MaxInt)));
      Exit;
    end;
end;

{ The form a folder is compared in. The page's field normalises what is put in
  it to a full path, so a folder is compared with what the page started with
  only after the same normalisation: ExpandFileName, the script's way to the
  expansion Setup applies itself. }
function NormalDataDir(const Dir: String): String;
begin
  Result := RemoveBackslashUnlessRoot(ExpandFileName(Trim(Dir)));
end;

{ A configured value as PartCAD reads it (absolute_state_dir in
  partcad_utils.user_config): "~" is the user's profile, and a relative path is
  relative to the folder the configuration file is in, PartCADConfigDir.
  Taken as it is written, a relative value would be resolved against Setup's own
  working directory when the page is filled in, and then saved as a change --
  on an upgrade too, which skips the page, moving PartCAD's data without anyone
  asking. }
function ResolvedDataDir(const Value: String): String;
var
  Home: String;
begin
  Home := GetEnv('USERPROFILE');
  Result := Value;
  if Result = '~' then
    Result := Home
  else if (Copy(Result, 1, 2) = '~\') or (Copy(Result, 1, 2) = '~/') then
    Result := Home + '\' + Copy(Result, 3, MaxInt)
  else if (Copy(Result, 1, 1) = '\') or (Copy(Result, 1, 1) = '/') then
  begin
    { Rooted without a drive, and not a share: on the configuration's drive,
      which is what joining it to that folder gives. }
    if not IsAbsolutePath(Result) then
      Result := ExtractFileDrive(PartCADConfigDir) + Result;
  end
  else if not IsAbsolutePath(Result) then
    Result := PartCADConfigDir + '\' + Result;
  Result := NormalDataDir(Result);
end;

{ How much room the chosen folder's drive has, under the field: the sandboxes
  alone take a few gigabytes. Nothing when the drive cannot be asked. }
procedure DataDirChanged(Sender: TObject);
var
  Drive: String;
  Free, Total, Gigabytes: Int64;
begin
  Drive := ExtractFileDrive(Trim(DataDirPage.Values[0]));
  if (Drive <> '') and GetSpaceOnDisk64(AddBackslash(Drive), Free, Total) then
  begin
    Gigabytes := Free div 1000000000;
    DataDirSpace.Caption := IntToStr(Gigabytes) + ' GB free on ' + Drive + '.';
    if Gigabytes < 5 then
      DataDirSpace.Caption := DataDirSpace.Caption +
        ' That is little: a single CAD sandbox takes a few gigabytes.';
  end
  else
    DataDirSpace.Caption := '';
end;

{ A relative /INTERNALSTATEDIR= would be resolved against whatever directory
  pc.exe happens to start in, so it is refused before anything is installed. }
function InitializeSetup: Boolean;
var
  Dir: String;
begin
  Result := True;
  Dir := ExpandConstant('{param:INTERNALSTATEDIR|}');
  if (Dir <> '') and not IsAbsolutePath(Dir) then
  begin
    SuppressibleMsgBox('/INTERNALSTATEDIR needs a full path, such as D:\PartCAD, and "' + Dir +
      '" is not one.', mbCriticalError, MB_OK, IDOK);
    Result := False;
  end;
end;

procedure InitializeWizard;
begin
  DataDirConfigured := ConfiguredDataDir;
  if DataDirConfigured = '' then
    DataDirConfigured := PartCADConfigDir;
  DataDirConfigured := ResolvedDataDir(DataDirConfigured);
  { In the log /LOG= writes, which is where the Windows install job reads back
    what this script decoded from the configuration. }
  Log('PartCAD data folder configured: ' + DataDirConfigured);

  DataDirPage := CreateInputDirPage(wpSelectDir,
    'PartCAD data folder', 'Where should PartCAD keep its data?',
    'PartCAD keeps its CAD sandboxes, caches and git clones, and your Build vs Buy choices, ' +
    'in this folder. It can grow to tens of gigabytes, so choose a drive with room for it.' + #13#10#13#10 +
    'Every PartCAD you run uses it unless told otherwise. To change it later, run ' +
    '"pc system set internal-state-dir <folder>".',
    False, '');
  DataDirPage.Add('');
  DataDirAsked := ExpandConstant('{param:INTERNALSTATEDIR|}') <> '';
  if DataDirAsked then
    DataDirPage.Values[0] := ExpandConstant('{param:INTERNALSTATEDIR|}')
  else
    DataDirPage.Values[0] := DataDirConfigured;

  DataDirSpace := TNewStaticText.Create(DataDirPage);
  DataDirSpace.Parent := DataDirPage.Surface;
  DataDirSpace.Left := DataDirPage.Edits[0].Left;
  DataDirSpace.Top := DataDirPage.Edits[0].Top + DataDirPage.Edits[0].Height + ScaleY(8);
  DataDirSpace.Width := DataDirPage.SurfaceWidth - DataDirSpace.Left;
  DataDirSpace.AutoSize := False;
  DataDirSpace.WordWrap := True;
  DataDirSpace.Height := ScaleY(32);
  DataDirPage.Edits[0].OnChange := @DataDirChanged;
  DataDirChanged(nil);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = DataDirPage.ID) and (WizardForm.PrevAppDir <> '');
end;

{ A folder typed rather than browsed to can be relative; it is refused for the
  same reason as on the command line. What the page started with is let
  through whatever it is: it is what PartCAD already uses, and keeping it
  changes nothing. }
function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
begin
  Result := True;
  if CurPageID <> DataDirPage.ID then
    Exit;
  Dir := Trim(DataDirPage.Values[0]);
  if (CompareText(NormalDataDir(Dir), DataDirConfigured) <> 0) and not IsAbsolutePath(Dir) then
  begin
    MsgBox('Choose a full path for the PartCAD data folder, such as D:\PartCAD.', mbError, MB_OK);
    Result := False;
  end;
end;

{ One command line argument, quoted. A backslash right before the closing quote
  would escape it -- a quoted D:\ reads as D: followed by a quote and whatever
  comes after -- so a trailing one is doubled, which reads back as one. }
function QuotedArgument(const Value: String): String;
begin
  Result := Value;
  if (Result <> '') and (Result[Length(Result)] = '\') then
    Result := Result + '\';
  Result := '"' + Result + '"';
end;

{ Run as the user who started Setup, not as the administrator an "all users"
  install may be elevated to: the folder is that user's setting. A failure
  leaves the installation in place and says how to try again; a silent install
  only logs it. }
procedure ApplyDataDir;
var
  Dir: String;
  ResultCode: Integer;
begin
  Dir := Trim(DataDirPage.Values[0]);
  if (Dir = '') or ((CompareText(NormalDataDir(Dir), DataDirConfigured) = 0) and not DataDirAsked) then
    Exit;
  if ExecAsOriginalUser(PathDirectory(1) + '\pc.exe',
      '--no-ansi system set internal-state-dir ' + QuotedArgument(Dir),
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0) then
  begin
    Log('PartCAD data folder set to ' + Dir);
    Exit;
  end;
  Log('Could not set the PartCAD data folder to ' + Dir + ' (exit code ' + IntToStr(ResultCode) + ')');
  if not WizardSilent then
    MsgBox('{#AppName} is installed, but PartCAD could not use ' + Dir + ' as its data folder.' + #13#10#13#10 +
      'To see why, and to try again, run this in a new terminal:' + #13#10#13#10 +
      '    pc system set internal-state-dir "' + Dir + '"', mbError, MB_OK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addtopath') then
  begin
    AddToPath(PathDirectory(0));
    AddToPath(PathDirectory(1));
  end;
  if CurStep = ssPostInstall then
    ApplyDataDir;
end;

{ Stops what runs out of the PartCAD command line tools this application
  carries, before the uninstaller removes them or an upgrade replaces them.

  The PartCAD daemon (partcad-json-rpc) serves one workspace each and outlives
  whatever started it: the extension starts one for every folder it opens, and
  so does any `pc` run from here. Windows will not delete an executable that is
  running, so an uninstall that found one left the application's directory
  behind, and said nothing about why.

  Asked first: `pc daemon stop --all` tells every daemon this user has in the
  configured PartCAD data folder (the internal state directory) to stop and
  waits for each to exit, which is what `pc upgrade` does before it replaces an
  installation. A daemon started with another data folder -- by an editor
  configured with one, say -- is not among them, and neither is one another
  user started. So whatever is still running out of this directory after that
  is ended -- and only that: a PartCAD that some other installation is running
  is not this installation's to stop. A daemon's state is in its data folder,
  outside this directory, so ending one loses nothing the next one needs; and
  the uninstaller leaves that folder, and the configuration naming it, alone.

  Ended until nothing is left, rather than once. A daemon is started by a
  short-lived launcher, and a launcher the extension started just before the
  editor was closed can still bring a daemon up after the first sweep: CI saw
  one daemon ended and another, a different process, running from here thirty
  seconds later. So this sweeps until two looks in a row find nothing, for up
  to thirty seconds. }
procedure StopPartcad;
var
  Tools: String;
  Quoted: String;
  ResultCode: Integer;
begin
  Tools := PathDirectory(1);
  if FileExists(Tools + '\pc.exe') then
    Exec(Tools + '\pc.exe', '--no-ansi daemon stop --all', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);

  { A single-quoted PowerShell string, so a quote in the path is doubled. }
  Quoted := Tools;
  StringChangeEx(Quoted, '''', '''''', True);
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -Command "' +
      '$deadline = (Get-Date).AddSeconds(30); $quiet = 0; ' +
      'while ($quiet -lt 2 -and (Get-Date) -lt $deadline) { ' +
        '$running = @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith(''' + Quoted +
          '\'', [StringComparison]::OrdinalIgnoreCase) }); ' +
        'if ($running) { $quiet = 0; $running | Stop-Process -Force -ErrorAction SilentlyContinue } ' +
        'else { $quiet++ }; ' +
        'Start-Sleep -Milliseconds 500 }"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

{ Before an upgrade copies anything, for the same reason as before an
  uninstall: a daemon running out of the installation being replaced holds its
  files. Setup's own Restart Manager pass cannot close one -- a console process
  with no window has nothing to ask -- and a silent upgrade that finds one is
  aborted and rolled back. Any `pc` run from here leaves one, since `pc` on
  Windows reaches its workspace's daemon over a named pipe and the daemon stays
  up for the next command. Called before Setup looks for files in use; with
  nothing installed yet there is nothing to stop. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopPartcad;
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  { Unconditionally: the task the user chose at install time is not recorded
    anywhere the uninstaller can read, and removing an entry that is not there
    does nothing. }
  if CurUninstallStep = usUninstall then
  begin
    StopPartcad;
    RemoveFromPath(PathDirectory(0));
    RemoveFromPath(PathDirectory(1));
  end;
end;
