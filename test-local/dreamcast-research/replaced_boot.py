"""Sign original native entry points so loaded replacement programs can win.

Some disc loaders overwrite 0x8C010000 with a different program and jump there.
The original dispatch table's address alone cannot identify the program then.
Sign instruction prefixes, omitting literal-pool data the game may update.
"""
from pathlib import Path
import re
import json
import sys
_identity_tools = Path(__file__).resolve().parent / 'dcrecomp/tools'
if _identity_tools.is_dir() and str(_identity_tools) not in sys.path:
    sys.path.insert(0,str(_identity_tools))
from emission_identity import FILENAME, GATE_POLICY, registry_from_metadata, original_table_source

BASE = 0x8C010000


def _runtime_literals(boot: bytes, base: int = BASE) -> set[int]:
    # Keep this in agreement with SH4Recompiler.runtime_literals().
    found = set()
    for offset in range(0, len(boot) - 3, 4):
        value = int.from_bytes(boot[offset:offset + 4], 'little')
        physical = value & 0x1fffffff
        if (base & 0x1fffffff) <= physical < (base & 0x1fffffff) + len(boot) \
                and not physical & 3 and value >> 29 in (4, 5):
            found.add(physical | 0x80000000)
    return found


def _signature(boot: bytes, address: int, end: int,
               runtime_literals: set[int] | None = None, base: int = BASE) -> tuple[bytes, bytes]:
    runtime_literals = runtime_literals or set()
    offset = address - base
    if offset < 0 or offset & 1 or offset + 2 > len(boot) or end <= address:
        return b'', b''
    length = min(32, len(boot) - offset, end - address)
    mask = bytearray(length)
    literal_offsets = set()
    stop = length
    cursor = 0
    while cursor + 2 <= stop:
        if cursor in literal_offsets:
            cursor += 2
            continue
        mask[cursor:cursor + 2] = b'\xff\xff'
        opcode = int.from_bytes(boot[offset + cursor:offset + cursor + 2], 'little')
        pc = address + cursor
        if opcode & 0xf000 == 0xd000:
            literal, size = (pc & ~3) + 4 + (opcode & 255) * 4, 4
        elif opcode & 0xf000 == 0x9000:
            literal, size = pc + 4 + (opcode & 255) * 2, 2
        else:
            literal, size = 0, 0
        literal_offset = literal - base
        value = int.from_bytes(boot[literal_offset:literal_offset + size], 'little') if size else 0
        folded = (size == 4 and literal not in runtime_literals and value != 0) or \
                 (size == 2 and (literal & ~3) not in runtime_literals)
        for location in range(literal - address, literal - address + size):
            if 0 <= location and offset + location < len(boot):
                if folded:
                    if location >= len(mask):
                        mask.extend(b'\0' * (location + 1 - len(mask)))
                    mask[location] = 255
                literal_offsets.add(location & ~1)
        if (opcode in (0x000b, 0x002b) or opcode & 0xf000 == 0xa000
                or opcode & 0xf0ff in (0x402b, 0x0023)):
            stop = min(stop, cursor + 4)  # branch plus its delay slot
        cursor += 2
    while mask and not mask[-1]:
        mask.pop()
    return boot[offset:offset + len(mask)], bytes(mask)


def write_boot_signatures(stage: Path, boot: bytes) -> int:
    """Complete proofs from the actual original emitter, never guessed ranges."""
    metadata=json.loads((stage/'src/game'/FILENAME).read_text(encoding='utf-8'))
    if any(owner.get('gate_policy')!=GATE_POLICY for owner in metadata['owners']):
        raise ValueError('Complete boot identities require --guarded-native-calls')
    registry=registry_from_metadata(metadata,boot,'original')
    for entry in registry['entries']:
        entry['name']=entry['name'].removeprefix('original_')
    header=(stage/'include/game/game_functions.h').read_text(encoding='utf-8')
    declared={int(value,16) for value in re.findall(r'\bvoid func_(8C[0-9A-F]{6})\(',header)
              if BASE<=int(value,16)<BASE+len(boot)}
    if declared!={entry['address'] for entry in registry['entries']}:
        raise ValueError('Boot entries and emitted identity owners disagree')
    text,stats=original_table_source(registry)
    target=stage/'src/game/boot_signatures.c'
    if not target.is_file() or target.read_text(encoding='utf-8')!=text:
        target.write_text(text,encoding='utf-8',newline='\n')
    (target.parent/'boot-guard-stats.json').write_text(json.dumps(stats,indent=2),encoding='utf-8')
    return len(registry['entries'])
