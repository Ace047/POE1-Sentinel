================================================================================
                          POE1 SENTINEL v1.0.0
================================================================================

A companion tool for Path of Exile 1 (Steam) with a structure-based auto flask
bot and a permanent minimap Shader Reveal.

FEATURES:
---------
- Flask Bot: Structure-based HP/Mana/ES reading that auto-updates across
  patches! Also supports OCR screen-capture as a fallback.
- Shader Reveal: Reveals the minimap layout while KEEPING fog of war, by
  patching the game's shader bundle (Shader Reveal panel; requires the game
  closed to apply/remove).
- Auto-Updater: Checks GitHub Releases and updates itself in place.
- Configurable life/mana thresholds and a rebindable start/stop hotkey.
- Modern dark-themed GUI.

REQUIREMENTS:
-------------
- Windows 10/11 (64-bit)
- Path of Exile 1 (Steam version)
- Run as Administrator (required for memory reading)
- Shader Reveal only: the .NET runtime on the PC. If it's missing, every other
  feature still works and Shader Reveal simply reports it can't run.

QUICK START:
------------
1. Launch Path of Exile and enter the game
2. Run POE1Sentinel.exe as Administrator
3. Adjust life/mana thresholds as needed
4. Click START to begin monitoring

DETECTION MODES:
----------------
Structure (Recommended):
  - Uses AOB scanning to find game structures automatically
  - Works across game patches without manual pointer updates!
  - Supports HP, ES (Energy Shield), and combined pools

OCR (Fallback):
  - Uses screen capture to read HP/Mana values
  - More reliable after patches but requires the game window visible
  - Use Settings > Set Life/Mana Region to configure capture areas

SHADER REVEAL:
--------------
- Close Path of Exile first (the game locks the bundle files).
- Apply/Remove from the Shader Reveal panel; changes take effect on next launch.
- Fully reversible; Steam "Verify integrity of game files" also reverts it.

HOTKEYS (default - rebindable in Settings > Hotkeys):
-----------------------------------------------------
F8  - Start/Stop the flask bot

TROUBLESHOOTING:
----------------
- "Game not running": Make sure Path of Exile is running before starting the bot
- HP/Mana shows 0: Try Structure mode first, or switch to OCR mode
- OCR not working: Use Settings > Set Life/Mana Region to configure capture areas
- Shader Reveal fails: Close Path of Exile before applying/removing; it also
  needs the .NET runtime installed on the PC

DISCLAIMER:
-----------
This tool reads game memory and modifies on-disk shader assets. Use at your own
risk. The developers are not responsible for any bans or issues.

================================================================================
                          Created by Ace047
================================================================================
