# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['bleak.backends.winrt.client', 'bleak.backends.winrt.scanner']
hiddenimports += collect_submodules('winrt.windows.devices')
hiddenimports += collect_submodules('winrt.windows.foundation')
hiddenimports += collect_submodules('winrt.windows.storage.streams')


src = Path(SPECPATH).parent / 'src'
icon = str(src / 'fsr' / 'assets' / 'fsr.ico')

a = Analysis(
    [str(src / 'fsr' / '__main__.py')],
    pathex=[str(src)],
    binaries=[],
    datas=[(icon, "fsr/assets")],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='fNIRS Session Recorder',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=icon,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='fNIRS Session Recorder',
)
