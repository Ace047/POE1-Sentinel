# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for POE1 Sentinel (Structure + OCR).

Single-file build producing dist/POE1Sentinel.exe.
Tesseract OCR is bundled via the Inno Setup installer for OCR fallback mode.

Build: py -m PyInstaller build/POE1Sentinel.spec --clean
"""
import os
import glob

block_cipher = None
spec_root = os.path.dirname(os.path.abspath(SPECPATH))

from PyInstaller.utils.hooks import collect_data_files, collect_all

# customtkinter ships theme/asset data files
added_files = collect_data_files("customtkinter")

# Extra binaries/hidden imports gathered from optional packages below.
extra_binaries = []
extra_hiddenimports = []

# pythonnet + clr_loader power the Shader Reveal feature (LibGGPK3 via .NET).
# Collected best-effort: if the .NET tooling is incomplete the build still
# succeeds and Shader Reveal degrades gracefully at runtime.
for _pkg in ("pythonnet", "clr_loader"):
    try:
        _datas, _bins, _hidden = collect_all(_pkg)
        added_files += _datas
        extra_binaries += _bins
        extra_hiddenimports += _hidden
    except Exception:
        pass

# LibGGPK3 .NET assemblies (+ native oo2core) used by map_shader_patch.
# map_shader_patch resolves these via __file__-relative "libggpk", which under
# a onedir freeze lands in _internal/libggpk, so bundle them to that subfolder.
_libggpk_dir = os.path.join(spec_root, "libggpk")
added_files += [(f, "libggpk") for f in glob.glob(os.path.join(_libggpk_dir, "*"))]

# Application icon
_icon_path = os.path.join(spec_root, "POE1-Sentinel-Icon.ico")
_icon = _icon_path if os.path.isfile(_icon_path) else None

# Bundle icon file for runtime window icon loading
if _icon:
    added_files += [(_icon_path, ".")]

hiddenimports = [
    "customtkinter",
    "PIL._tkinter_finder",
    "win32gui",
    "win32con",
    "win32api",
    "pygetwindow",
    "mss",
    "mss.windows",
    "numpy",
    "pytesseract",
    "keyboard",
    "pymem",
    "pymem.process",
    "pymem.memory",
    "pymem.pattern",
    # Shader reveal (.NET bridge via pythonnet)
    "clr",
    # Local modules
    "flask_bot",
    "coordinate_picker",
    "custom_dialog",
    "toast_notification",
    "map_shader_patch",
] + extra_hiddenimports

a = Analysis(
    [os.path.join(spec_root, "gui.py")],
    pathex=[spec_root],
    binaries=extra_binaries,
    datas=added_files,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={
        "tk": {
            "tk_library": None,
            "tcl_library": None,
        }
    },
    runtime_hooks=[],
    excludes=[
        "matplotlib",
        "pandas",
        "scipy",
        "pytest",
        "IPython",
        "jupyter",
        "notebook",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# Single-file exe (--onefile mode) for easy auto-updates
# All dependencies bundled into one exe, extracts to temp at runtime
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="POE1Sentinel",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=_icon,
    uac_admin=True,  # Memory reading + keyboard requires elevation
)
