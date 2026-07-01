# POE1 Sentinel

A companion tool for **Path of Exile 1** (Steam), ported from POE2 Sentinel.
Version 1 focuses on three features:

- **Flask Bot** – structure-based HP/Mana/ES reading that auto-updates across
  game patches, with an OCR screen-capture fallback.
- **Shader Reveal** – reveals the minimap layout while **keeping fog of war**,
  by patching the game's shader bundle on disk.
- **Auto-Updater** – checks GitHub Releases and updates the app in place.

> Terrain/entity overlay and atlas fog reveal are intentionally **not** included
> in v1.

## Requirements

- Windows 10/11 (64-bit)
- Path of Exile 1 (Steam) at e.g. `...\steamapps\common\Path of Exile`
- Python 3.10+ (to run from source) and the packages in `requirements.txt`
- Run **as Administrator** (memory reading requires elevation)
- Shader Reveal additionally needs the **.NET runtime** installed

## Install (from source)

```powershell
py -m pip install -r requirements.txt
py gui.py
```

## Usage

1. Launch Path of Exile and enter the game.
2. Run the app as Administrator (`py gui.py`).
3. **Flask Bot**: pick a detection mode (Structure recommended), set life/mana
   thresholds and flask keys, then click **START** (default hotkey `F8`).
4. **Shader Reveal**: close the game first, then Apply/Remove from the
   Shader Reveal panel. Changes take effect on next launch and are reversible.

## Detection modes

- **Structure** (recommended): AOB pattern scan → GameState → InGameState →
  IngameData → local player → Life component. Auto-updates across patches.
  Supports HP, ES, and combined pools (`life.pool_type` in `config.json`).
- **OCR** (fallback): reads HP/Mana from screen regions. Configure via
  Settings → Set Life/Mana Region.

If a game patch shifts offsets, you can override them under `structure_offsets`
in `config.json` without editing code (see `config.example.json`).

## Building the executable

```powershell
py build/build_exe.py            # build current version
py build/build_exe.py --bump patch   # bump version, then build
```

Produces `dist/POE1Sentinel.exe` (single-file, runs elevated) and, if Inno
Setup is installed, an installer that also bundles Tesseract for OCR.

## Project layout

```
POE1-Sentinel/
├── gui.py                 # Entry point (dark-themed GUI)
├── flask_bot.py           # StructureReader + OCRReader + FlaskBot
├── map_shader_patch.py    # Minimap Shader Reveal (LibBundle3 / pythonnet)
├── auto_updater.py        # GitHub release check + in-place update
├── version.py             # Single source of truth for the version
├── custom_dialog.py       # Themed dialogs
├── coordinate_picker.py   # OCR region picker
├── toast_notification.py  # In-app toasts
├── config.example.json    # Config template (copy to config.json)
├── libggpk/               # LibGGPK3/LibBundle3 .NET assemblies (+ oo2core)
├── tesseract-portable/    # Bundled OCR engine
└── build/                 # PyInstaller spec + Inno Setup installer
```

## Disclaimer

This tool reads game memory and modifies on-disk shader assets. Use at your own
risk; the author is not responsible for any bans or issues.
