#ifndef ReleaseVersion
  #define ReleaseVersion "1.0.0"
#endif

[Setup]
AppId={{9DC533FF-EBB9-49AB-8885-089E15072253}
AppName=Mintline Audio
AppVersion={#ReleaseVersion}
AppVerName=Mintline Audio {#ReleaseVersion}
AppPublisher=Mintline Audio
DefaultDirName={autopf}\Mintline Audio
DefaultGroupName=Mintline Audio
DisableDirPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
OutputDir=..\..\dist\installer
OutputBaseFilename=mintline-audio-{#ReleaseVersion}-windows-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\..\audio_bridge\mintline-audio.ico
UninstallDisplayIcon={app}\mintline-audio.exe
CloseApplications=no
RestartApplications=no
SetupLogging=yes

[Files]
Source: "..\..\dist\mintline-audio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Start Mintline Audio"; Filename: "{app}\start-mintline-audio.exe"
Name: "{group}\Configure Mintline Audio"; Filename: "{app}\mintline-audio.exe"; Parameters: "configure"
Name: "{group}\Uninstall Mintline Audio"; Filename: "{uninstallexe}"

[Code]
var
  HostPage: TInputQueryWizardPage;

function Quoted(Value: String): String;
begin
  Result := '"' + Value + '"';
end;

procedure InitializeWizard;
begin
  HostPage := CreateInputQueryPage(wpSelectDir, 'Host and Windows account',
    'Install the boot-start Mintline Audio service',
    'The service launches a visible audio agent after this account signs in locally. ' +
    'Microphone access requires authorization in the final configuration step.');
  HostPage.Add('Windows account (DOMAIN\user or COMPUTER\user):', False);
  HostPage.Add('Host LAN IPv4 address:', False);
  HostPage.Add('LAN DNS alias (optional):', False);
  HostPage.Add('Host display name:', False);
  HostPage.Add('HTTPS port:', False);
  HostPage.Values[0] := ExpandConstant('{param:ACCOUNT|' + GetEnv('USERDOMAIN') + '\' + GetUserNameString + '}');
  HostPage.Values[1] := ExpandConstant('{param:HOSTIP|}');
  HostPage.Values[2] := ExpandConstant('{param:HOSTDNS|}');
  HostPage.Values[3] := ExpandConstant('{param:HOSTNAME|' + GetEnv('COMPUTERNAME') + '}');
  HostPage.Values[4] := ExpandConstant('{param:PORT|8443}');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  I, Port: Integer;
begin
  Result := True;
  if CurPageID = HostPage.ID then begin
    for I := 0 to 4 do begin
      if (Pos('"', HostPage.Values[I]) > 0) or (Pos(#13, HostPage.Values[I]) > 0) or
          (Pos(#10, HostPage.Values[I]) > 0) then begin
        MsgBox('Values must not contain quotes or newlines.', mbError, MB_OK);
        Result := False;
        Exit;
      end;
    end;
    Port := StrToIntDef(HostPage.Values[4], 0);
    Result := (HostPage.Values[0] <> '') and (HostPage.Values[1] <> '') and
      (HostPage.Values[3] <> '') and (Port >= 1) and (Port <= 65535);
    if not Result then MsgBox('Enter an account, IP, name, and valid port.', mbError, MB_OK);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\mintline-audio.exe')) then begin
    if not Exec(ExpandConstant('{app}\mintline-audio.exe'), 'service-control prepare-maintenance', '',
        SW_HIDE, ewWaitUntilTerminated, Code) then begin
      Result := 'Unable to run Mintline Audio maintenance.';
      Exit;
    end;
    if Code <> 0 then
      Result := 'Unable to stop Mintline Audio. Close its console and Services, then try again.';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  Args: String;
begin
  if CurStep = ssPostInstall then begin
    Args := 'service-install --account ' + Quoted(HostPage.Values[0]) +
      ' --host-ip ' + Quoted(HostPage.Values[1]) +
      ' --dns-name ' + Quoted(HostPage.Values[2]) +
      ' --name ' + Quoted(HostPage.Values[3]) + ' --port ' + Quoted(HostPage.Values[4]);
    if not Exec(ExpandConstant('{app}\mintline-audio.exe'), Args, '', SW_SHOW,
        ewWaitUntilTerminated, Code) or (Code <> 0) then
      RaiseException('Service installation failed. Verify the account/IP and run Setup again.');
    if not WizardSilent then
      if not ExecAsOriginalUser(ExpandConstant('{app}\mintline-audio.exe'), 'configure', '',
          SW_SHOW, ewWaitUntilTerminated, Code) or (Code <> 0) then
        MsgBox('Audio setup is incomplete. Sign in as the selected Windows account and open ' +
          'Configure Mintline Audio from the Start menu. The service cannot broadcast until setup is approved.',
          mbInformation, MB_OK);
    if not Exec(ExpandConstant('{app}\mintline-audio.exe'), 'service-control start', '',
        SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      RaiseException('Cannot start the service. Check Windows Event Viewer.');
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Code: Integer;
begin
  if CurUninstallStep = usUninstall then
    if not Exec(ExpandConstant('{app}\mintline-audio.exe'), 'service-uninstall', '', SW_SHOW,
        ewWaitUntilTerminated, Code) or (Code <> 0) then
      RaiseException('Cannot remove the service or stop a process holding its files. Close the ' +
        'Mintline Audio console and Services, then retry as administrator.');
end;
