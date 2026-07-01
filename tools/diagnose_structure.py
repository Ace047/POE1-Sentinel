"""POE1 structure-reader diagnostic (enumerates ALL GameState AOB matches).

For every match of the GameState signature it resolves the RIP-relative slot,
then scores the resulting container: how many of the 12 state slots are valid
pointers, how many distinct type bytes they show, and whether any slot has a
non-null InGameState.Data (+0x18) that leads to a LocalPlayer (+0x780) whose
Life component resolves. Run AS ADMIN and, ideally, while standing IN A ZONE.

    py tools/diagnose_structure.py
"""

import ctypes
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pymem
import pymem.process
from flask_bot import StructureReader  # noqa: E402

PATTERN = bytes([0x48, 0x8B, 0xF1, 0x33, 0xED, 0x48, 0x39, 0x2D])
DISP_OFF, INSTR_LEN = 0x8, 0xC


def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def all_matches(r: StructureReader):
    """Yield (match_addr, resolved_slot) for every GameState pattern match."""
    mod = pymem.process.module_from_name(r.pm.process_handle, "PathOfExileSteam.exe")
    base, size = mod.lpBaseOfDll, mod.SizeOfImage
    chunk = 0x100000
    for off in range(0, size, chunk):
        n = min(chunk + len(PATTERN), size - off)
        if n <= 0:
            break
        try:
            data = r.pm.read_bytes(base + off, n)
        except Exception:
            continue
        start = 0
        while True:
            i = data.find(PATTERN, start)
            if i < 0:
                break
            start = i + 1
            disp = struct.unpack('<i', data[i + DISP_OFF:i + DISP_OFF + 4])[0]
            yield (base + off + i), (base + off + i + INSTR_LEN + disp)


def score(r: StructureReader, slot: int):
    """Return (valid_ptrs, distinct_types, data_slots, hp_string) for a slot."""
    O = r.Offsets
    gs = r._read_ptr(slot)
    if not gs or gs < 0x10000:
        return None
    valid, types, data_slots, hp = 0, set(), 0, ""
    for i in range(O.STATE_SLOT_COUNT):
        igs = r._read_ptr(gs + O.STATES + i * O.STATE_SLOT_STRIDE)
        if not igs or igs < 0x10000:
            continue
        valid += 1
        tb = r._read_bytes(igs + 0x0B, 1)
        if tb:
            types.add(tb[0])
        data = r._read_ptr(igs + O.DATA_OFFSET)
        if data and data > 0x10000:
            data_slots += 1
            player = r._read_ptr(data + O.LOCAL_PLAYER)
            for ent in (player, r._read_ptr(player) if player else None):
                if ent and ent > 0x10000:
                    life = r._resolve_life_for_entity(ent)
                    if life:
                        cur = r._read_int(life + O.LIFE_CUR_HP)
                        mx = r._read_int(life + O.LIFE_MAX_HP)
                        if mx and 0 < mx < 500000:
                            hp = f"HP {cur}/{mx} @0x{life:X}"
    return valid, len(types), data_slots, hp


def main() -> int:
    print(f"Admin: {is_admin()}  |  in a zone gives the strongest signal")
    r = StructureReader("steam")
    if not r.connect():
        print("Could not attach to PathOfExileSteam.exe (is it running?)")
        return 1

    print(f"base=0x{r.base_address:X}\nScanning all pattern matches...\n")
    winners = []
    seen = set()
    count = 0
    for match_addr, slot in all_matches(r):
        count += 1
        if slot in seen:
            continue
        seen.add(slot)
        s = score(r, slot)
        if not s:
            continue
        valid, ntypes, data_slots, hp = s
        rel = match_addr - r.base_address
        flag = "  <-- LIFE OK" if hp else ("  <- has Data" if data_slots else "")
        if valid >= 6:
            print(f"match@0x{rel:X} slot=0x{slot:X} validptrs={valid} "
                  f"types={ntypes} dataslots={data_slots} {hp}{flag}")
        if hp:
            winners.append((rel, slot, hp))

    print(f"\nTotal raw matches: {count}")
    if winners:
        print("\nWINNER(S) - use the slot whose Life resolved:")
        for rel, slot, hp in winners:
            print(f"  match@0x{rel:X} slot=0x{slot:X}  {hp}")
    else:
        print("\nNo match resolved a Life component. If you are NOT in a zone,")
        print("log a character into a hideout/map and re-run. If you ARE in a")
        print("zone, the DATA_OFFSET/LOCAL_PLAYER or Life offsets need review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
