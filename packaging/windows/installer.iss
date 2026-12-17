#ifndef ReleaseVersion
  #define ReleaseVersion "1.3.3"
#endif

[Setup]
AppId={{9DC533FF-EBB9-49AB-8885-089E15072253}
AppName=Mintline Audio
AppMutex=Global\MintlineAudioPairingKeys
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
Source: "pairing-icons\pairing-*.png"; Flags: dontcopy noencryption
Source: "..\..\dist\mintline-audio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\docs\images\pairing-keys-*.png"; DestDir: "{app}\docs\images"; Flags: ignoreversion
Source: "..\..\audio_bridge\web\icon-192.png"; DestDir: "{app}\audio_bridge\web"; Flags: ignoreversion
Source: "..\..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Start Mintline Audio"; Filename: "{app}\start-mintline-audio.exe"
Name: "{group}\Find Mintline Audio iPhone Certificate"; Filename: "{app}\mintline-audio-pairing-keys.exe"; Parameters: "--locate-certificate"
Name: "{group}\Mintline Audio Pairing Keys"; Filename: "{app}\mintline-audio-pairing-keys.exe"
Name: "{group}\Configure Mintline Audio"; Filename: "{app}\mintline-audio.exe"; Parameters: "configure"
Name: "{group}\Uninstall Mintline Audio"; Filename: "{uninstallexe}"

[Code]
var
  HostPage: TInputQueryWizardPage;
  PairingEdit: TNewEdit;
  PairingLabel, PairingStatus: TNewStaticText;
  RevealButton, CopyButton: TBitmapButton;
  OpenKeysButton, CertificateButton: TNewButton;
  PairingKey: String;
  KeyVisible: Boolean;

function Quoted(Value: String): String;
begin
  Result := '"' + Value + '"';
end;

procedure ShowPairingKey;
begin
  if KeyVisible then begin
    PairingEdit.Text := PairingKey;
    RevealButton.PngImage.LoadFromFile(ExpandConstant('{tmp}\pairing-hide.png'));
    RevealButton.Caption := 'Hide pairing key';
  end else begin
    PairingEdit.Text := StringOfChar(Chr($2022), Length(PairingKey));
    RevealButton.PngImage.LoadFromFile(ExpandConstant('{tmp}\pairing-show.png'));
    RevealButton.Caption := 'Show pairing key';
  end;
  RevealButton.Hint := RevealButton.Caption;
end;

procedure TogglePairingKey(Sender: TObject);
begin
  KeyVisible := not KeyVisible;
  ShowPairingKey;
end;

procedure CopyPairingKey(Sender: TObject);
var
  Code: Integer;
begin
  if Exec(ExpandConstant('{app}\mintline-audio.exe'), 'installer-pairing-key --copy',
      '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0) then
    PairingStatus.Caption := 'Pairing key copied.'
  else
    PairingStatus.Caption := 'Could not copy the key. Try again or open Pairing Keys.';
end;

procedure OpenPairingKeys(Sender: TObject);
var
  Code: Integer;
begin
  if not ExecAsOriginalUser(ExpandConstant('{app}\mintline-audio-pairing-keys.exe'),
      '', '', SW_SHOW, ewNoWait, Code) then
    PairingStatus.Caption := 'Open Mintline Audio Pairing Keys from the Start menu.';
end;

procedure LocateCertificate(Sender: TObject);
var
  Code: Integer;
begin
  if not ExecAsOriginalUser(ExpandConstant('{app}\mintline-audio-pairing-keys.exe'),
      '--locate-certificate', '', SW_SHOW, ewNoWait, Code) then
    PairingStatus.Caption := 'Find the iPhone certificate from the Start menu.';
end;

procedure PreparePairingPanel;
var
  LeftEdge, TopEdge, PanelWidth, ButtonWidth, Gap, FieldHeight: Integer;
begin
  LeftEdge := WizardForm.FinishedLabel.Left;
  TopEdge := WizardForm.FinishedLabel.Top + ScaleY(31);
  PanelWidth := WizardForm.FinishedLabel.Width;
  ButtonWidth := ScaleX(32);
  Gap := ScaleX(5);
  FieldHeight := ScaleY(30);

  ExtractTemporaryFile('pairing-show.png');
  ExtractTemporaryFile('pairing-hide.png');
  ExtractTemporaryFile('pairing-copy.png');

  PairingLabel := TNewStaticText.Create(WizardForm);
  PairingLabel.Parent := WizardForm.FinishedPage;
  PairingLabel.Caption := 'Pairing key';
  PairingLabel.Left := LeftEdge;
  PairingLabel.Top := TopEdge;
  TopEdge := TopEdge + ScaleY(19);

  PairingEdit := TNewEdit.Create(WizardForm);
  PairingEdit.Parent := WizardForm.FinishedPage;
  PairingEdit.Left := LeftEdge;
  PairingEdit.Top := TopEdge + ScaleY(3);
  PairingEdit.Width := PanelWidth - 2 * (ButtonWidth + Gap);
  PairingEdit.Height := ScaleY(24);
  PairingEdit.ReadOnly := True;

  RevealButton := TBitmapButton.Create(WizardForm);
  RevealButton.Parent := WizardForm.FinishedPage;
  RevealButton.Left := PairingEdit.Left + PairingEdit.Width + Gap;
  RevealButton.Top := TopEdge;
  RevealButton.Width := ButtonWidth;
  RevealButton.Height := FieldHeight;
  RevealButton.Stretch := True;
  RevealButton.Cursor := crHand;
  RevealButton.TabStop := True;
  RevealButton.ShowHint := True;
  RevealButton.OnClick := @TogglePairingKey;

  CopyButton := TBitmapButton.Create(WizardForm);
  CopyButton.Parent := WizardForm.FinishedPage;
  CopyButton.Left := RevealButton.Left + ButtonWidth + Gap;
  CopyButton.Top := TopEdge;
  CopyButton.Width := ButtonWidth;
  CopyButton.Height := FieldHeight;
  CopyButton.Stretch := True;
  CopyButton.Cursor := crHand;
  CopyButton.TabStop := True;
  CopyButton.Caption := 'Copy pairing key';
  CopyButton.PngImage.LoadFromFile(ExpandConstant('{tmp}\pairing-copy.png'));
  CopyButton.Hint := 'Copy pairing key';
  CopyButton.ShowHint := True;
  CopyButton.OnClick := @CopyPairingKey;

  PairingStatus := TNewStaticText.Create(WizardForm);
  PairingStatus.Parent := WizardForm.FinishedPage;
  PairingStatus.AutoSize := False;
  PairingStatus.WordWrap := True;
  PairingStatus.Left := LeftEdge;
  PairingStatus.Top := TopEdge + FieldHeight + ScaleY(8);
  PairingStatus.Width := PanelWidth;
  PairingStatus.Height := ScaleY(45);

  OpenKeysButton := TNewButton.Create(WizardForm);
  OpenKeysButton.Parent := WizardForm.FinishedPage;
  OpenKeysButton.Left := LeftEdge;
  OpenKeysButton.Top := PairingStatus.Top + PairingStatus.Height + ScaleY(4);
  OpenKeysButton.Width := ScaleX(141);
  OpenKeysButton.Height := FieldHeight;
  OpenKeysButton.Caption := 'Open Pairing Keys';
  OpenKeysButton.OnClick := @OpenPairingKeys;

  CertificateButton := TNewButton.Create(WizardForm);
  CertificateButton.Parent := WizardForm.FinishedPage;
  CertificateButton.Left := OpenKeysButton.Left + OpenKeysButton.Width + Gap;
  CertificateButton.Top := OpenKeysButton.Top;
  CertificateButton.Width := PanelWidth - OpenKeysButton.Width - Gap;
  CertificateButton.Height := FieldHeight;
  CertificateButton.Caption := 'Find iPhone certificate';
  CertificateButton.OnClick := @LocateCertificate;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Code: Integer;
  Output: TExecOutput;
  Address: String;
begin
  if (CurPageID <> wpFinished) or WizardSilent then Exit;
  PreparePairingPanel;
  Address := HostPage.Values[2];
  if Address = '' then Address := HostPage.Values[1];
  WizardForm.FinishedLabel.Caption := 'Open https://' + Address + ':' + HostPage.Values[4] + ' on your phone.';
  WizardForm.FinishedLabel.Height := ScaleY(30);
  Code := 1;
  if ExecAndCaptureOutput(ExpandConstant('{app}\mintline-audio.exe'), 'installer-pairing-key',
      '', SW_HIDE, ewWaitUntilTerminated, Code, Output) and (Code = 0) and
      not Output.Error and (GetArrayLength(Output.StdOut) = 1) then
    PairingKey := Trim(Output.StdOut[0]);
  KeyVisible := False;
  ShowPairingKey;
  PairingEdit.Visible := PairingKey <> '';
  RevealButton.Visible := PairingKey <> '';
  CopyButton.Visible := PairingKey <> '';
  if PairingKey <> '' then
    PairingStatus.Caption := 'View, copy, or rotate this key later from the Start menu.'
  else if Code = 2 then
    PairingStatus.Caption := 'Your existing key still works. To view a key, open Pairing Keys and rotate it once.'
  else
    PairingStatus.Caption := 'Open Pairing Keys while signed in as the Windows account selected in Setup.';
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
