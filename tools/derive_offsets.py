"""Derive the current-client POE1 pointer chain for the flask bot.

Self-contained (re-scans live, so no address drift). Steps:
  1. Resolve InGameState via the AOB the reader already uses.
  2. Value-scan for the Life component (HP pair + mana + es).
  3. Determine Life base (most-referenced target just below the HP fields).
  4. Find the player Entity via its "Metadata/Characters/" path string, and
     locate the component array slot holding Life (-> ComponentList off + index).
  5. Backward-chase Entity -> IngameData.LocalPlayer -> InGameState.Data.

    py tools/derive_offsets.py [HP] [MANA_MAX] [ES]

Run AS ADMIN, standing IN A ZONE with stable values.
"""

import ctypes
import os
import struct
import sys
from ctypes import wintypes

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask_bot import StructureReader  # noqa: E402

HP = int(sys.argv[1]) if len(sys.argv) > 1 else 5025
MANA_MAX = int(sys.argv[2]) if len(sys.argv) > 2 else 712
ES = int(sys.argv[3]) if len(sys.argv) > 3 else 182

MEM_COMMIT = 0x1000
PAGE_GUARD = 0x100
READABLE = {0x02, 0x04, 0x08, 0x20, 0x40, 0x80}

# Chunk large regions so a multi-GB region doesn't allocate GBs in one read
# (the old <=1GB region cap skipped the big heap where the player entity lives).
CHUNK = 128 * 1024 * 1024
CHUNK_OVERLAP = 0x100  # catch byte patterns straddling a chunk boundary


class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_ulonglong),
                ("AllocationBase", ctypes.c_ulonglong),
                ("AllocationProtect", wintypes.DWORD), ("__a1", wintypes.DWORD),
                ("RegionSize", ctypes.c_ulonglong),
                ("State", wintypes.DWORD), ("Protect", wintypes.DWORD),
                ("Type", wintypes.DWORD), ("__a2", wintypes.DWORD)]


def regions(handle):
    vq = ctypes.windll.kernel32.VirtualQueryEx
    mbi = MBI()
    addr = 0
    while addr < 0x7FFFFFFFFFFF:
        if not vq(handle, ctypes.c_void_p(addr), ctypes.byref(mbi),
                  ctypes.sizeof(mbi)):
            break
        size = mbi.RegionSize
        if (mbi.State == MEM_COMMIT and mbi.Protect in READABLE
                and not (mbi.Protect & PAGE_GUARD) and 0 < size):
            yield mbi.BaseAddress, size
        addr = mbi.BaseAddress + size
        if size == 0:
            break


def each_region(r, handle):
    """Yield (base, data) chunks for every committed readable region.

    Large regions are read in CHUNK-sized pieces (with a small overlap) so a
    multi-GB heap region is scanned without allocating it whole in one read.
    """
    for base, size in regions(handle):
        off = 0
        while off < size:
            n = min(CHUNK + CHUNK_OVERLAP, size - off)
            try:
                data = r.pm.read_bytes(base + off, n)
            except Exception:
                data = None
            if data:
                yield base + off, data
            off += CHUNK


def refs_in_range(r, handle, lo, hi):
    """Return list of (src, value) for qwords in [lo, hi]."""
    out = []
    for base, data in each_region(r, handle):
        n = len(data) & ~7
        if n < 8:
            continue
        arr = np.frombuffer(data, dtype=np.uint64, count=n // 8)
        idx = np.nonzero((arr >= np.uint64(lo)) & (arr <= np.uint64(hi)))[0]
        for k in idx:
            out.append((base + int(k) * 8, int(arr[k])))
    return out


def scan_string(r, handle, needle):
    hits = []
    for base, data in each_region(r, handle):
        s = 0
        while True:
            i = data.find(needle, s)
            if i < 0:
                break
            hits.append(base + i)
            s = i + 1
    return hits


def find_life_cluster(r, handle):
    hp_pair = struct.pack("<ii", HP, HP)
    mana_b, es_b = struct.pack("<i", MANA_MAX), struct.pack("<i", ES)
    for base, data in each_region(r, handle):
        s = 0
        while True:
            i = data.find(hp_pair, s)
            if i < 0:
                break
            s = i + 1
            w = data[max(0, i - 0x120):i + 0x120]
            if mana_b in w and es_b in w:
                return base + i
    return None


def main() -> int:
    r = StructureReader("steam")
    if not r.connect():
        print("attach failed")
        return 1
    h = r.pm.process_handle
    slot = r._find_game_state_slot()
    container = r._read_ptr(slot)
    cur = r._read_ptr(r._read_ptr(container + 0x8))
    print(f"InGameState=0x{cur:X}")

    c = find_life_cluster(r, h)
    if not c:
        print("Life cluster not found (values changed / zone changed?)")
        return 1
    print(f"Life HP-pair @0x{c:X}")

    from collections import Counter
    refs = refs_in_range(r, h, c - 0x400, c)
    ext = Counter(v for src, v in refs if not (c - 0x400 <= src <= c + 0x100))
    b_life = ext.most_common(1)[0][0] if ext else None
    hp_off = c - b_life
    print(f"Life base=0x{b_life:X}  HP_OFF=0x{hp_off:X}  "
          f"MANA_OFF=0x{hp_off + 0x50:X}  ES_OFF=0x{hp_off + 0x98:X}")

    def valid(p):
        return p and 0x10000 < p < 0x7FFFFFFFFFFF

    # 1) component-array slots that hold the Life pointer.
    slots = [src for src, _ in refs_in_range(r, h, b_life, b_life)]
    firsts = set()
    for a in slots:
        first = a
        while first - a > -0x600:
            prev = r._read_ptr(first - 8)
            if not valid(prev):
                break
            first -= 8
        firsts.add(first)
    print(f"Life slots={len(slots)} array-starts={len(firsts)}")

    # 2) who points to an array start -> Entity + ComponentList offset.
    esrcs = []
    for fsrc, val in refs_in_range(r, h, min(firsts), max(firsts)):
        if val in firsts:
            esrcs.append((fsrc, val))
    # candidate entities and their component-list offset.
    cand = {}  # E -> (clist, first)
    for fsrc, first in esrcs:
        for clist in range(0x0, 0x48, 0x8):
            E = fsrc - clist
            cand[E] = (clist, first)

    # 3) Data candidates = heap pointers stored in the InGameState head.
    head = r._read_bytes(cur, 0x600) or b""
    dcand = {}
    for o in range(0, len(head), 8):
        v = int.from_bytes(head[o:o+8], 'little')
        if valid(v):
            dcand[v] = o

    # 4) who points to a candidate entity, and is that pointer inside a Data obj?
    elist = list(cand.keys())
    lo_e, hi_e = min(elist), max(elist)
    best = None
    for psrc, val in refs_in_range(r, h, lo_e, hi_e):
        if val not in cand:
            continue
        E = val
        clist, first = cand[E]
        for D, off in sorted(dcand.items(), key=lambda kv: kv[1]):
            if D <= psrc < D + 0x3000:
                comps = r._read_bytes(first, 0x400) or b""
                arr = [int.from_bytes(comps[i:i+8], 'little')
                       for i in range(0, len(comps), 8)]
                idx = arr.index(b_life) if b_life in arr else -1
                print("\n=== CHAIN CANDIDATE ===")
                print(f"InGameState+0x{off:X} -> Data=0x{D:X}")
                print(f"Data+0x{psrc - D:X} -> LocalPlayer(Entity)=0x{E:X}")
                print(f"Entity+0x{clist:X} -> ComponentList(First)=0x{first:X}")
                print(f"ComponentList[{idx}] -> Life=0x{b_life:X}")
                if best is None:
                    best = (off, D, psrc - D, E, clist, first, idx)

    if best:
        off, D, lp, E, clist, first, idx = best
        print("\n=== VERIFICATION (using first candidate) ===")
        # ComponentLookup: does the existing walk still find Life by name?
        life = r._resolve_life_for_entity(E)
        print(f"_resolve_life_for_entity(0x{E:X}) -> "
              f"0x{life or 0:X}  match={life == b_life}")
        # Map cur/max: dump ints across the Life field group.
        print("Life field ints:")
        for o in range(hp_off - 0x10, hp_off + 0xB0, 0x4):
            v = r._read_int(b_life + o)
            tag = ""
            if v == HP: tag = " <-HP"
            elif v == MANA_MAX: tag = " <-MANA_MAX"
            elif v == ES: tag = " <-ES"
            elif v == 81: tag = " <-MANA_CUR(81)"
            if tag:
                print(f"  Life+0x{o:X} = {v}{tag}")
    else:
        print("Chain not fully resolved. Life base/offsets above are valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
