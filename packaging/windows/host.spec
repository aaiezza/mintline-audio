from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

root = Path(SPECPATH).parents[1]
icon = str(root / 'audio_bridge/mintline-audio.ico')
datas = [(str(root / 'audio_bridge/web'), 'audio_bridge/web'),
         (icon, 'audio_bridge'),
         (str(root / 'audio_bridge/mintline-audio-live.ico'), 'audio_bridge')]
datas += copy_metadata('mintline-audio')
hiddenimports = collect_submodules('pycaw') + collect_submodules('winappaudiorouter')
hiddenimports += ['servicemanager', 'win32service', 'win32serviceutil', 'win32ts',
                  'win32profile', 'win32job', 'win32process', 'win32security',
                  'win32event', 'win32api', 'win32timezone', 'pythoncom', 'pywintypes']
a = Analysis([str(root / 'packaging/windows/entry.py')], pathex=[str(root)], binaries=[],
             datas=datas, hiddenimports=hiddenimports)
# WASAPI uses the x64 PortAudio library without the optional ASIO SDK.
a.binaries = [entry for entry in a.binaries
              if 'portaudio-binaries' not in entry[0] or Path(entry[0]).name == 'libportaudio64bit.dll']
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='mintline-audio',
          console=True, uac_admin=False, icon=icon)

launcher = Analysis([str(root / 'packaging/windows/start_service.py')], pathex=[str(root)],
                    hiddenimports=['win32timezone'])
launcher_exe = EXE(PYZ(launcher.pure), launcher.scripts, [], exclude_binaries=True,
                   name='start-mintline-audio', console=False, uac_admin=True, icon=icon)
keys = Analysis([str(root / 'packaging/windows/pairing_keys.py')], pathex=[str(root)],
                hiddenimports=['win32timezone'], datas=[(icon, 'audio_bridge')])
keys_exe = EXE(PYZ(keys.pure), keys.scripts, [], exclude_binaries=True,
               name='mintline-audio-pairing-keys', console=False, uac_admin=False, icon=icon)
coll = COLLECT(exe, launcher_exe, keys_exe, a.binaries, a.datas,
               launcher.binaries, launcher.datas, keys.binaries, keys.datas,
               name='mintline-audio')
