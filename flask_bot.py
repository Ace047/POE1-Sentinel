"""
Flask Bot Module - POE1 auto flask bot with Structure and OCR support.

Primary detection uses structure-based memory reading (AOB pattern scan to find
the GameState, then walking the game's structures to the player's Life
component). Falls back to OCR-based screen reading when memory reading is not
usable (e.g. after a patch changes offsets).

POE1-specific notes:
- Target process is the Steam client (``PathOfExileSteam.exe``).
- The Life component uses a flat integer layout (CurHP/MaxHP as direct ints),
  unlike POE2's VitalStruct layout.
- Offsets/pattern sourced from ExileApi-1 and are config-overridable; they may
  need re-validation against a live game after major patches.
"""

import time
import threading
import json
import os
import sys
import logging
import struct
import keyboard
import pymem
import pymem.process
import ctypes
from ctypes import wintypes
from typing import Optional, Callable, Dict, List, Tuple

# OCR imports (optional - graceful fallback if not available)
try:
    import mss
    import pytesseract
    from PIL import Image, ImageOps
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False

logger = logging.getLogger(__name__)
_RESAMPLE = getattr(Image, "Resampling", Image).LANCZOS if OCR_AVAILABLE else None


def _get_base_dir() -> str:
    """Return the directory for config files."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


CONFIG_PATH = os.path.join(_get_base_dir(), "config.json")

DEFAULT_CONFIG = {
    "game_version": "steam",
    "detection_mode": "structure",  # "structure" (recommended) or "ocr"
    "life": {
        "threshold_mode": "percent",
        "threshold_percent": 70.0,
        "threshold_absolute": 500,
        "flask_key": "1",
        "confirmations_required": 2,
        "cooldown": 2.0,
        "pool_type": "hp",  # "hp", "es" (for ES builds), or "combined" (HP+ES)
        "region": {"top": 1089, "left": 151, "width": 119, "height": 27},  # OCR region
    },
    "mana": {
        "threshold_mode": "percent",
        "threshold_percent": 50.0,
        "threshold_absolute": 300,
        "flask_key": "2",
        "confirmations_required": 2,
        "cooldown": 2.0,
        "region": {"top": 1054, "left": 2397, "width": 83, "height": 34},  # OCR region
    },
    "poll_interval": 0.1,
}


def load_config() -> dict:
    """Load configuration from file, creating defaults if missing."""
    if not os.path.exists(CONFIG_PATH):
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    with open(CONFIG_PATH, "r") as f:
        return json.load(f)


def save_config(config: dict) -> None:
    """Save configuration to file."""
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2)


class StructureReader:
    """Reads HP/Mana/ES from POE1 using structure-based memory reading.

    Uses AOB pattern scanning to find the GameState container, then walks the
    game's internal structures to the local player entity and its Life
    component:

        GameState -> InGameState -> IngameData -> LocalPlayer (Entity)
        Entity -> ComponentList -> Life component

    The Life component is found by scanning the entity's component list for the
    entry whose flat HP/Mana/ES integers are self-consistent (see
    _resolve_life_for_entity), rather than via the ComponentLookup hashmap,
    which shifts between client versions. The Life component stores HP/Mana/ES
    as flat integers (max at the lower offset, then cur).

    Offsets were derived live from the current Steam client (2026-07-01) with
    tools/derive_offsets.py; the 2022-era ExileApi-1 layout no longer matches.
    They are config-overridable and may need re-validation after major game
    patches (re-run tools/derive_offsets.py with your in-game HP/Mana/ES).
    """

    PROCESS_NAMES = {
        "steam": "PathOfExileSteam.exe",
        "standalone": "PathOfExile.exe",
        "epic": "PathOfExile.exe",
    }

    # AOB pattern for the GameState base pointer (POE1 / ExileApi-1):
    #   48 8B F1        mov rsi, rcx
    #   33 ED           xor ebp, ebp
    #   48 39 2D ????   cmp qword ptr [rip+rel32], rbp
    # The rel32 displacement sits at pattern+0x8; the cmp instruction ends at
    # pattern+0xC, which is where RIP points for the relative resolution.
    GAME_STATES_PATTERN = [0x48, 0x8B, 0xF1, 0x33, 0xED, 0x48, 0x39, 0x2D]
    GAME_STATES_DISP_OFFSET = 0x8
    GAME_STATES_INSTR_LEN = 0xC
    # In the POE1 Steam client this 8-byte signature has a single match in the
    # module, so we scan from the start and confirm each resolved candidate
    # structurally (see _looks_like_game_state) rather than trusting a fixed
    # start offset (ExileApi-1 uses 0x90000 for the standalone exe).
    GAME_STATES_START_OFFSET = 0x0

    class Offsets:
        """POE1 structure offsets (config-overridable)."""

        # GameState container
        CURRENT_STATE_PTR = 0x08        # active game-state vector
        STATES = 0x48                   # states array
        STATE_SLOT_STRIDE = 0x10
        STATE_SLOT_COUNT = 12

        # InGameState -> IngameData
        DATA_OFFSET = 0x218
        # IngameData -> local player entity. Re-derived 2026-07-25 after the
        # league patch shifted this field 0x8E8 -> 0x970 (DATA_OFFSET,
        # COMPONENT_LIST, and the Life field offsets were unaffected).
        LOCAL_PLAYER = 0x970

        # Entity
        ENTITY_DETAILS_PTR = 0x08
        COMPONENT_LIST = 0x10           # NativePtrArray {First, Last}

        # Life is located by scanning the component list for a component whose
        # flat HP/Mana/ES fields are self-consistent (see _resolve_life_for_
        # entity), so the ComponentLookup hashmap offsets below are unused on
        # the current client but kept for reference / future name-based lookup.
        COMPONENT_LOOKUP_PTR = 0x30
        COMPONENT_ARRAY = 0x30
        CAPACITY = 0x38
        BUCKET_STRIDE = 0x88
        ENTRIES_PER_BUCKET = 8
        ENTRY_STRIDE = 0x10
        INVALID_FLAG = 0xFF

        # Life component - flat integer layout (max at lower offset, then cur).
        # Derived live from the Steam client on 2026-07-01 (see
        # tools/derive_offsets.py); config-overridable if a patch shifts them.
        LIFE_MAX_HP = 0x1A4
        LIFE_CUR_HP = 0x1A8
        LIFE_MAX_MANA = 0x1F4
        LIFE_CUR_MANA = 0x1F8
        LIFE_MAX_ES = 0x23C
        LIFE_CUR_ES = 0x240

        # Sanity bounds used to identify the Life component by shape.
        MAX_PLAUSIBLE_HP = 500000
        MAX_PLAUSIBLE_MANA = 200000

    def __init__(self, game_version: str = "steam", config: Optional[dict] = None):
        self.game_version = game_version
        self.pm: Optional[pymem.Pymem] = None
        self.base_address: int = 0
        self.connected = False

        # Cached addresses
        self._game_state_slot: Optional[int] = None
        self._life_component_cache: Optional[int] = None
        self._cached_player_ptr: Optional[int] = None

        self._load_offsets(config)

    def _load_offsets(self, config: Optional[dict]) -> None:
        """Override structure offsets from config (patch without code changes)."""
        if not config:
            return
        offsets = config.get("structure_offsets", {})
        if not offsets:
            return

        def parse_hex(value):
            return int(value, 16) if isinstance(value, str) else value

        overridable = (
            "data_offset", "local_player", "component_lookup_ptr",
            "component_array", "capacity", "bucket_stride",
            "life_max_hp", "life_cur_hp", "life_max_mana", "life_cur_mana",
            "life_max_es", "life_cur_es",
        )
        for key in overridable:
            if key in offsets:
                setattr(self.Offsets, key.upper(), parse_hex(offsets[key]))

        logger.debug(f"Structure offsets loaded - Life.CUR_HP: 0x{self.Offsets.LIFE_CUR_HP:X}")

    def connect(self) -> bool:
        """Connect to the game process."""
        process_name = self.PROCESS_NAMES.get(self.game_version, "PathOfExileSteam.exe")
        try:
            self.pm = pymem.Pymem(process_name)
            self.base_address = self.pm.base_address
            self.connected = True
            self._game_state_slot = None
            self._life_component_cache = None
            self._cached_player_ptr = None
            logger.info(f"StructureReader connected to {process_name} at 0x{self.base_address:X}")
            return True
        except Exception as e:
            logger.debug(f"StructureReader failed to connect: {e}")
            self.connected = False
            return False

    def disconnect(self) -> None:
        """Disconnect from the game process."""
        if self.pm:
            try:
                self.pm.close_process()
            except Exception:
                pass
        self.pm = None
        self.connected = False
        self._game_state_slot = None
        self._life_component_cache = None

    def _is_process_alive(self) -> bool:
        """Return True if the attached game process is still running.

        Lets read_stats drop a stale handle and reconnect after the game is
        closed and reopened, instead of silently failing forever.
        """
        if not self.pm:
            return False
        try:
            handle = self.pm.process_handle
            if not handle:
                return False
            STILL_ACTIVE = 259
            exit_code = wintypes.DWORD()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            if not ok:
                return False
            return exit_code.value == STILL_ACTIVE
        except Exception:
            return False

    def _read_ptr(self, address: int) -> Optional[int]:
        """Read a 64-bit pointer."""
        if not self.pm or not address:
            return None
        try:
            return self.pm.read_longlong(address)
        except Exception:
            return None

    def _read_int(self, address: int) -> Optional[int]:
        """Read a 32-bit integer."""
        if not self.pm or not address:
            return None
        try:
            return self.pm.read_int(address)
        except Exception:
            return None

    def _read_bytes(self, address: int, size: int) -> Optional[bytes]:
        """Read raw bytes from memory."""
        if not self.pm or not address or size <= 0:
            return None
        try:
            return self.pm.read_bytes(address, size)
        except Exception:
            return None

    def _scan_for_pattern(self, pattern: List[Optional[int]], disp_offset: int,
                          instr_len: int, start_offset: int = 0,
                          validate: Optional[Callable[[int], bool]] = None
                          ) -> Optional[int]:
        """Scan the main module for an AOB pattern and resolve its RIP-relative target.

        Scanning begins at ``start_offset`` (the 8-byte GameState signature is not
        unique, so an early start skips false positives). If ``validate`` is given,
        each resolved address must pass it; otherwise the scan continues. This
        makes the scan robust even if another match exists after ``start_offset``.
        """
        if not self.pm:
            return None
        try:
            module = pymem.process.module_from_name(
                self.pm.process_handle,
                self.PROCESS_NAMES.get(self.game_version, "PathOfExileSteam.exe"),
            )
            if not module:
                return None

            base = module.lpBaseOfDll
            size = module.SizeOfImage
            chunk_size = 0x100000  # 1MB chunks
            pattern_len = len(pattern)
            start = max(0, start_offset)

            for offset in range(start, size, chunk_size):
                read_size = min(chunk_size + pattern_len, size - offset)
                if read_size <= 0:
                    break

                chunk_base = base + offset
                try:
                    data = self.pm.read_bytes(chunk_base, read_size)
                except Exception:
                    continue

                for i in range(len(data) - pattern_len + 1):
                    match = True
                    for j, pb in enumerate(pattern):
                        if pb is not None and data[i + j] != pb:
                            match = False
                            break
                    if not match:
                        continue

                    disp_pos = i + disp_offset
                    if disp_pos + 4 > len(data):
                        continue
                    displacement = struct.unpack('<i', data[disp_pos:disp_pos + 4])[0]
                    resolved = chunk_base + i + instr_len + displacement
                    if not resolved or resolved <= 0x10000:
                        continue
                    if validate is not None and not validate(resolved):
                        continue
                    logger.debug(f"AOB match at 0x{chunk_base + i:X} -> 0x{resolved:X}")
                    return resolved
            return None
        except Exception as e:
            logger.error(f"AOB scan error: {e}")
            return None

    def _looks_like_game_state(self, slot: int) -> bool:
        """Validate a resolved GameState slot by inspecting the states array.

        The slot must dereference to a container whose 12-entry states array
        (+0x48, stride 0x10) is populated with valid heap pointers (the real
        container shows ~11-12 valid entries; a false positive shows few/none).
        This check is zone-independent, so it works at the login/character
        screen too.
        """
        game_state = self._read_ptr(slot)
        if not game_state or game_state < 0x10000:
            return False
        valid_ptrs = 0
        for i in range(self.Offsets.STATE_SLOT_COUNT):
            igs = self._read_ptr(game_state + self.Offsets.STATES
                                 + i * self.Offsets.STATE_SLOT_STRIDE)
            if igs and igs > 0x10000:
                valid_ptrs += 1
        return valid_ptrs >= 8

    def _find_game_state_slot(self) -> Optional[int]:
        """Find the GameState pointer location via AOB scan (cached)."""
        if self._game_state_slot:
            return self._game_state_slot

        logger.info("Scanning for GameState AOB pattern...")
        slot = self._scan_for_pattern(
            self.GAME_STATES_PATTERN,
            self.GAME_STATES_DISP_OFFSET,
            self.GAME_STATES_INSTR_LEN,
            start_offset=self.GAME_STATES_START_OFFSET,
            validate=self._looks_like_game_state,
        )
        if slot:
            self._game_state_slot = slot
            logger.info(f"Found GameState slot at 0x{slot:X}")
        else:
            logger.warning("GameState AOB pattern not found")
        return slot

    def _find_local_player(self) -> Optional[int]:
        """Resolve the local player entity address.

        Chain: GameStateSlot -> GameState -> InGameState -> IngameData -> LocalPlayer
        """
        slot = self._find_game_state_slot()
        if not slot:
            return None

        game_state = self._read_ptr(slot)
        if not game_state or game_state < 0x10000:
            return None

        candidates: List[int] = []

        # Active game-state vector (first element is the current state).
        vec_first = self._read_ptr(game_state + self.Offsets.CURRENT_STATE_PTR)
        if vec_first and vec_first > 0x10000:
            igs_ptr = self._read_ptr(vec_first)
            if igs_ptr and igs_ptr > 0x10000:
                candidates.append(igs_ptr)

        # States array fallback (InGameState is one of these slots).
        for i in range(self.Offsets.STATE_SLOT_COUNT):
            slot_addr = game_state + self.Offsets.STATES + (i * self.Offsets.STATE_SLOT_STRIDE)
            igs_ptr = self._read_ptr(slot_addr)
            if igs_ptr and igs_ptr > 0x10000 and igs_ptr not in candidates:
                candidates.append(igs_ptr)

        for igs in candidates:
            data = self._read_ptr(igs + self.Offsets.DATA_OFFSET)
            if not data or data < 0x10000:
                continue
            local_player = self._read_ptr(data + self.Offsets.LOCAL_PLAYER)
            if local_player and local_player > 0x10000:
                return local_player
        return None

    def _read_utf8_string(self, addr: int, max_length: int = 32) -> str:
        """Read a null-terminated UTF-8 string."""
        if not addr:
            return ""
        data = self._read_bytes(addr, max_length)
        if not data:
            return ""
        try:
            return data.split(b'\x00')[0].decode('utf-8')
        except Exception:
            return ""

    def _resolve_life_component(self, player_ptr: int) -> Optional[int]:
        """Resolve the Life component, tolerating a player->entity indirection."""
        for entity_ptr in (player_ptr, self._read_ptr(player_ptr)):
            if not entity_ptr or entity_ptr < 0x10000:
                continue
            life = self._resolve_life_for_entity(entity_ptr)
            if life:
                return life
        return None

    @staticmethod
    def _vital_ok(max_v: Optional[int], cur_v: Optional[int], limit: int) -> bool:
        """A vital (HP/Mana/ES) pair is valid if max is in range and cur is in
        [0, max*2] (the margin tolerates overleech / stale frames)."""
        return (max_v is not None and cur_v is not None
                and 0 < max_v <= limit and 0 <= cur_v <= max_v * 2)

    def _life_score(self, comp_ptr: int) -> int:
        """Score a component by how many vitals look like a real Life component.

        HP must be valid to score at all; each additional valid vital (Mana,
        ES) adds one. The player's true Life component has HP + Mana (+ ES),
        scoring >= 2, which reliably separates it from other components that
        merely have plausible data at the HP offset.
        """
        O = self.Offsets
        max_hp = self._read_int(comp_ptr + O.LIFE_MAX_HP)
        cur_hp = self._read_int(comp_ptr + O.LIFE_CUR_HP)
        if not self._vital_ok(max_hp, cur_hp, O.MAX_PLAUSIBLE_HP):
            return -1
        score = 1
        if self._vital_ok(self._read_int(comp_ptr + O.LIFE_MAX_MANA),
                          self._read_int(comp_ptr + O.LIFE_CUR_MANA),
                          O.MAX_PLAUSIBLE_MANA):
            score += 1
        if self._vital_ok(self._read_int(comp_ptr + O.LIFE_MAX_ES),
                          self._read_int(comp_ptr + O.LIFE_CUR_ES),
                          O.MAX_PLAUSIBLE_HP):
            score += 1
        return score

    def _resolve_life_for_entity(self, entity_ptr: int) -> Optional[int]:
        """Resolve the Life component by scanning the entity's component list.

        The component list is a contiguous pointer array at COMPONENT_LIST
        ({First, Last}). Each entry is scored by _life_score; the best-scoring
        component (ties broken by larger max HP) is the player's Life. This is
        robust to component-index and ComponentLookup layout changes across
        client versions. A minimum score of 2 (HP + one other vital) is
        required to avoid matching non-Life components.
        """
        first = self._read_ptr(entity_ptr + self.Offsets.COMPONENT_LIST)
        last = self._read_ptr(entity_ptr + self.Offsets.COMPONENT_LIST + 8)
        if not first or not last or last <= first:
            return None
        count = (last - first) // 8
        if count <= 0 or count > 256:
            return None

        best_ptr: Optional[int] = None
        best_key = (1, 0)  # (score, max_hp); require score >= 2 to accept
        for i in range(count):
            comp = self._read_ptr(first + i * 8)
            if not comp or comp < 0x10000:
                continue
            score = self._life_score(comp)
            if score < 2:
                continue
            max_hp = self._read_int(comp + self.Offsets.LIFE_MAX_HP) or 0
            if (score, max_hp) > best_key:
                best_key = (score, max_hp)
                best_ptr = comp
        return best_ptr

    def read_stats(self) -> Optional[Dict[str, int]]:
        """Read current HP, ES, and Mana using the structure-based approach."""
        if self.connected and not self._is_process_alive():
            logger.info("Game process no longer alive; reconnecting to new instance...")
            self.disconnect()

        if not self.connected:
            if not self.connect():
                return None

        try:
            player = self._find_local_player()
            if not player:
                logger.debug("Could not find local player")
                return None

            # Zone change detection: invalidate Life cache when player ptr changes.
            if self._cached_player_ptr and self._cached_player_ptr != player:
                logger.debug(f"Zone change detected (player: 0x{self._cached_player_ptr:X} -> 0x{player:X})")
                self._life_component_cache = None
            self._cached_player_ptr = player

            if self._life_component_cache:
                life = self._life_component_cache
                if not self._read_bytes(life, 4):
                    life = self._resolve_life_component(player)
                    self._life_component_cache = life
            else:
                life = self._resolve_life_component(player)
                self._life_component_cache = life

            if not life:
                logger.debug("Could not resolve Life component")
                return None

            hp_cur = self._read_int(life + self.Offsets.LIFE_CUR_HP) or 0
            hp_max = self._read_int(life + self.Offsets.LIFE_MAX_HP) or 0
            es_cur = self._read_int(life + self.Offsets.LIFE_CUR_ES) or 0
            es_max = self._read_int(life + self.Offsets.LIFE_MAX_ES) or 0
            mp_cur = self._read_int(life + self.Offsets.LIFE_CUR_MANA) or 0
            mp_max = self._read_int(life + self.Offsets.LIFE_MAX_MANA) or 0

            # Sanity check
            if hp_max <= 0 or hp_max > 500000:
                self._life_component_cache = None
                self._cached_player_ptr = None
                return None

            return {
                "hp_current": hp_cur,
                "hp_max": hp_max,
                "es_current": es_cur,
                "es_max": es_max,
                "mp_current": mp_cur,
                "mp_max": mp_max,
            }
        except Exception as e:
            logger.debug(f"StructureReader read failed: {e}")
            self._life_component_cache = None
            self._cached_player_ptr = None
            return None


def _configure_tesseract() -> None:
    """Point pytesseract at a usable Tesseract engine."""
    if not OCR_AVAILABLE:
        return

    candidates = [
        os.path.join(_get_base_dir(), "tesseract-portable", "tesseract.exe"),
        os.path.join(_get_base_dir(), "tesseract", "tesseract.exe"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]

    for path in candidates:
        if os.path.isfile(path):
            pytesseract.pytesseract.tesseract_cmd = path
            tessdata = os.path.join(os.path.dirname(path), "tessdata")
            if os.path.isdir(tessdata):
                os.environ.setdefault("TESSDATA_PREFIX", tessdata)
            logger.info(f"Using Tesseract at {path}")
            return

    logger.warning("Tesseract not found; OCR mode may not work")


# Configure tesseract on module load
_configure_tesseract()


class OCRReader:
    """Reads HP/Mana from POE1 using OCR (screen capture + Tesseract).

    Fallback method when memory reading doesn't work (e.g. after patches).
    Requires screen regions to be configured for the life and mana display.
    """

    def __init__(self, config: dict):
        self.config = config
        self.learned_life_max = 0
        self.learned_mana_max = 0

    def read_stats(self) -> Optional[Dict[str, int]]:
        """Read current HP and Mana stats via OCR."""
        if not OCR_AVAILABLE:
            logger.error("OCR not available - install pytesseract, mss, pillow")
            return None

        life_cfg = self.config.get("life", {})
        mana_cfg = self.config.get("mana", {})

        life_region = life_cfg.get("region")
        mana_region = mana_cfg.get("region")

        if not life_region or not mana_region:
            logger.error("OCR regions not configured")
            return None

        life_reading = self._read_resource(life_region)
        if life_reading is None:
            return None
        life_current, life_max = life_reading
        if life_max:
            self.learned_life_max = life_max
        elif self.learned_life_max:
            life_max = self.learned_life_max
        else:
            life_max = life_current

        mana_reading = self._read_resource(mana_region)
        if mana_reading is None:
            return None
        mana_current, mana_max = mana_reading
        if mana_max:
            self.learned_mana_max = mana_max
        elif self.learned_mana_max:
            mana_max = self.learned_mana_max
        else:
            mana_max = mana_current

        return {
            "hp_current": life_current,
            "hp_max": life_max,
            "mp_current": mana_current,
            "mp_max": mana_max,
        }

    def _read_resource(self, region: dict) -> Optional[Tuple[int, Optional[int]]]:
        """Capture a resource region and OCR it into (current, max)."""
        try:
            with mss.mss() as sct:
                shot = sct.grab(region)

            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX").convert("L")
            img = ImageOps.autocontrast(img)
            img = img.resize((img.width * 3, img.height * 3), _RESAMPLE)

            text = pytesseract.image_to_string(
                img, config="--psm 7 -c tessedit_char_whitelist=0123456789/"
            )
        except Exception as e:
            logger.debug(f"OCR capture failed: {e}")
            return None

        return self._parse_reading(text)

    @staticmethod
    def _parse_reading(text: str) -> Optional[Tuple[int, Optional[int]]]:
        """Parse OCR text into (current, max)."""
        cleaned = text.strip().replace(" ", "")
        if not cleaned:
            return None

        if "/" in cleaned:
            parts = cleaned.split("/")
            if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
                return None
            current, maximum = int(parts[0]), int(parts[1])
            if maximum <= 0 or not 0 <= current <= maximum:
                return None
            return current, maximum

        if not cleaned.isdigit():
            return None
        return int(cleaned), None

    def disconnect(self) -> None:
        """No-op for OCR reader (no connection to close)."""
        pass


class FlaskBot:
    """POE1 Auto Flask Bot with Structure and OCR support."""

    def __init__(self, on_update: Optional[Callable[[str, Optional[int], Optional[int]], None]] = None):
        self.config = load_config()
        self.running = False
        self.monitor_thread: Optional[threading.Thread] = None
        self.on_update = on_update
        self.detection_mode = self.config.get("detection_mode", "structure")
        self._init_reader()

        # Track last use times for cooldowns
        self.last_life_use = 0.0
        self.last_mana_use = 0.0
        self.life_low_streak = 0
        self.mana_low_streak = 0

        # Tracks whether live values are currently shown, so we only clear the
        # UI once when detection is lost (game closed, char swap, loading).
        self._values_shown = False

    def _init_reader(self) -> None:
        """Initialize the reader based on detection mode (structure or ocr)."""
        self.detection_mode = self.config.get("detection_mode", "structure")

        if self.detection_mode == "ocr":
            self.reader = OCRReader(self.config)
            logger.info("Using OCR detection mode")
        else:
            self.detection_mode = "structure"
            self.reader = StructureReader(self.config.get("game_version", "steam"), self.config)
            logger.info("Using Structure-based detection mode (auto-updates across patches)")

    def reload_config(self) -> None:
        """Reload configuration from file."""
        self.config = load_config()

    def set_detection_mode(self, mode: str) -> None:
        """Change detection mode (structure or ocr)."""
        if mode not in ("structure", "ocr"):
            raise ValueError("Mode must be 'structure' or 'ocr'")
        self.detection_mode = mode
        self.config["detection_mode"] = mode
        save_config(self.config)
        self._init_reader()

    def _get_threshold(self, resource: str, current_max: int) -> float:
        """Calculate the effective threshold for a resource."""
        cfg = self.config.get(resource, {})
        mode = cfg.get("threshold_mode", "percent")

        if mode == "percent":
            percent = cfg.get("threshold_percent", 50.0)
            return (percent / 100.0) * current_max
        return float(cfg.get("threshold_absolute", 500))

    def _is_poe_active(self) -> bool:
        """Check if POE1 is the active window."""
        try:
            import win32gui
            import pygetwindow as gw
            hwnd = win32gui.GetForegroundWindow()
            if hwnd == 0:
                return False
            window_title = gw.Window(hwnd).title
            return "Path of Exile" in window_title
        except Exception:
            return False

    def _monitor_loop(self) -> None:
        """Main monitoring loop."""
        poll_interval = self.config.get("poll_interval", 0.1)

        while self.running:
            stats = self.reader.read_stats()

            if stats is None:
                # Detection lost (game closed, character swap, loading screen).
                if self._values_shown and self.on_update:
                    self.on_update("life", None, None)
                    self.on_update("mana", None, None)
                    self.on_update("es", None, None)
                self._values_shown = False
                time.sleep(1.0)
                continue

            hp_current = stats["hp_current"]
            hp_max = stats["hp_max"]
            mp_current = stats["mp_current"]
            mp_max = stats["mp_max"]

            es_current = stats.get("es_current", 0)
            es_max = stats.get("es_max", 0)

            # Determine effective life pool based on config
            life_cfg = self.config.get("life", {})
            life_pool = life_cfg.get("pool_type", "hp")

            if life_pool == "es" and es_max > 0:
                effective_hp_current = es_current
                effective_hp_max = es_max
            elif life_pool == "combined" and es_max > 0:
                effective_hp_current = hp_current + es_current
                effective_hp_max = hp_max + es_max
            else:
                effective_hp_current = hp_current
                effective_hp_max = hp_max

            # Update UI (always, even when tabbed out)
            if self.on_update:
                self.on_update("life", effective_hp_current, effective_hp_max)
                self.on_update("mana", mp_current, mp_max)
                if es_max > 0:
                    self.on_update("es", es_current, es_max)
            self._values_shown = True

            # Only press keys if POE1 is the active window.
            if not self._is_poe_active():
                self.life_low_streak = 0
                self.mana_low_streak = 0
                time.sleep(0.5)
                continue

            now = time.time()

            # Check Life (uses effective HP which may include ES based on pool_type)
            life_threshold = self._get_threshold("life", effective_hp_max)
            life_cooldown = life_cfg.get("cooldown", 2.0)
            life_confirms = life_cfg.get("confirmations_required", 2)

            if effective_hp_current <= life_threshold:
                self.life_low_streak += 1
            else:
                self.life_low_streak = 0

            if self.life_low_streak >= life_confirms and now - self.last_life_use >= life_cooldown:
                flask_key = life_cfg.get("flask_key", "1")
                keyboard.press_and_release(flask_key)
                logger.info(f"Life flask used at {effective_hp_current}/{effective_hp_max}")
                self.last_life_use = now
                self.life_low_streak = 0

            # Check Mana
            mana_cfg = self.config.get("mana", {})
            mana_threshold = self._get_threshold("mana", mp_max)
            mana_cooldown = mana_cfg.get("cooldown", 2.0)
            mana_confirms = mana_cfg.get("confirmations_required", 2)

            if mp_current <= mana_threshold:
                self.mana_low_streak += 1
            else:
                self.mana_low_streak = 0

            if self.mana_low_streak >= mana_confirms and now - self.last_mana_use >= mana_cooldown:
                flask_key = mana_cfg.get("flask_key", "2")
                keyboard.press_and_release(flask_key)
                logger.info(f"Mana flask used at {mp_current}/{mp_max}")
                self.last_mana_use = now
                self.mana_low_streak = 0

            time.sleep(poll_interval)

    def start(self) -> None:
        """Start the flask bot."""
        if self.running:
            return

        self.reload_config()
        self._init_reader()
        self.running = True
        self.life_low_streak = 0
        self.mana_low_streak = 0
        self._values_shown = False

        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()

    def stop(self) -> None:
        """Stop the flask bot."""
        self.running = False
        self.reader.disconnect()
        self.monitor_thread = None

    def is_running(self) -> bool:
        """Check if the bot is running."""
        return self.running