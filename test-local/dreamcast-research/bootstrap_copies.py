"""Discover exact word-copy loops in a disc's startup code.

Some Katana bootstraps copy their own first routines below 0x8c008000 before
calling them. The translated boot still performs the copy. These records only
give the normal signature-checked learned dispatcher a translation of the
bytes that the startup code itself copies; they do not install BIOS stubs or
change the game's memory.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import struct

BOOT_BASE = 0x8C010000
RAM_BASE = 0x0C000000


@dataclass(frozen=True)
class BootCopy:
    source: int
    destination: int
    data: bytes
    entries: frozenset[int]


def _literal(data: bytes, offset: int) -> tuple[int, int] | None:
    if not 0 <= offset <= len(data) - 2:
        return None
    op = struct.unpack_from('<H', data, offset)[0]
    if op & 0xF000 != 0xD000:
        return None
    at = ((offset + 4) & ~3) + (op & 0xFF) * 4
    if at + 4 > len(data):
        return None
    return (op >> 8) & 15, struct.unpack_from('<I', data, at)[0]


def _ram(value: int) -> int | None:
    # Only the normal cached and uncached SH-4 RAM aliases are accepted.
    if value >> 29 not in (4, 5):
        return None
    physical = value & 0x1FFFFFFF
    return physical if RAM_BASE <= physical < RAM_BASE + 0x1000000 else None


def _jump_entries(data: bytes, destination: int, length: int, base: int = BOOT_BASE) -> set[int]:
    """Jump targets proved by short constant-only instruction sequences.

Besides literal-to-jump pairs, Shenmue computes a copied-code entry using a
MOVA plus displacement and selects the uncached alias with OR. No memory load
through a register, unknown register, function call or branch is evaluated.
"""
    found = set()
    lo = destination & 0x1FFFFFFF
    for offset in range(0, len(data) - 3, 2):
        values = {}
        for at in range(offset, min(len(data) - 1, offset + 24), 2):
            op = struct.unpack_from('<H', data, at)[0]
            n, m = (op >> 8) & 15, (op >> 4) & 15
            literal = _literal(data, at)
            if literal is not None:
                values[literal[0]] = literal[1]
            elif op & 0xFF00 == 0xC700:  # MOVA @(disp,PC),R0
                values[0] = ((base + at + 4) & ~3) + (op & 0xFF) * 4
            elif op & 0xF00F == 0x6003 and m in values:  # MOV Rm,Rn
                values[n] = values[m]
            elif op & 0xF00F in (0x300C, 0x2009, 0x200B) and n in values and m in values:
                if op & 0xF00F == 0x300C:
                    values[n] = (values[n] + values[m]) & 0xFFFFFFFF
                elif op & 0xF00F == 0x2009:
                    values[n] &= values[m]
                else:
                    values[n] |= values[m]
            elif op & 0xF000 == 0x7000 and n in values:
                immediate = op & 0xFF
                immediate -= 0x100 if immediate & 0x80 else 0
                values[n] = (values[n] + immediate) & 0xFFFFFFFF
            elif op & 0xF0FF in (0x400B, 0x402B):
                physical = _ram(values[n]) if n in values else None
                if physical is not None and lo <= physical < lo + length and not physical & 1:
                    found.add(physical | 0x80000000)
                break
            elif op != 0x0009:
                break
    return found


def copied_bootstraps(boot: bytes) -> list[BootCopy]:
    """Recognise two complete, bounded MOV.L copy loops at startup.

The three immediately preceding PC-relative literal loads must supply source,
destination and limit. The loop must copy one word, advance both pointers by
four, and test the source for equality or destination against its upper bound.
Only copies wholly contained in the boot bytes and into lower RAM are useful.
"""
    copies = []
    seen = set()
    for offset in range(6, min(len(boot) - 11, 0x100), 2):
        ops = struct.unpack_from('<6H', boot, offset)
        load, store, advance_source, advance_dest, compare, branch = ops
        if load & 0xF00F != 0x6002 or store & 0xF00F != 0x2002:
            continue
        temporary, source_register = (load >> 8) & 15, (load >> 4) & 15
        destination_register, stored = (store >> 8) & 15, (store >> 4) & 15
        if stored != temporary or advance_source != 0x7004 | source_register << 8:
            continue
        if advance_dest != 0x7004 | destination_register << 8:
            continue
        # The branch must go back to the load, with the polarity matching CMP.
        displacement = branch & 0xFF
        displacement -= 0x100 if displacement & 0x80 else 0
        if offset + 10 + 4 + 2 * displacement != offset:
            continue
        limit_register = (compare >> 8) & 15
        compared = (compare >> 4) & 15
        if (compare & 0xF00F == 0x3000 and compared == source_register
                and branch & 0xFF00 == 0x8B00):
            limit_is_source = True
        elif (compare & 0xF00F == 0x3007 and compared == destination_register
              and branch & 0xFF00 == 0x8900):
            limit_is_source = False
        else:
            continue
        if len({temporary, source_register, destination_register, limit_register}) != 4:
            continue
        constants = {}
        for before in range(offset - 6, offset, 2):
            literal = _literal(boot, before)
            if literal is not None:
                constants[literal[0]] = literal[1]
        if set(constants) != {source_register, destination_register, limit_register}:
            continue
        source = _ram(constants[source_register])
        destination = _ram(constants[destination_register])
        limit = _ram(constants[limit_register])
        if source is None or destination is None or limit is None:
            continue
        length = limit - (source if limit_is_source else destination)
        source_offset = source - (BOOT_BASE & 0x1FFFFFFF)
        if (length <= 0 or length & 3 or source & 3 or destination & 3
                or not RAM_BASE + 0x1000 <= destination < RAM_BASE + 0x10000
                or destination + length > RAM_BASE + 0x10000
                or source_offset < 0 or source_offset + length > len(boot)):
            continue
        key = source, destination, length
        if key in seen:
            continue
        seen.add(key)
        copied = boot[source_offset:source_offset + length]
        address = destination | 0x80000000
        entries = {address} | _jump_entries(boot[:0x100], address, length)
        # The copy contains PC-relative literals evaluated at its new address.
        # Here only the literal value matters, so its internal byte offset is
        # sufficient to locate a literal pool inside this copied byte sequence.
        entries |= _jump_entries(copied, address, length, address)
        copies.append(BootCopy(source | 0x80000000, address, copied, frozenset(entries)))
    return copies


def seed_copied_boot(learned, boot: bytes) -> int:
    """Merge copied startup bytes into a Learned profile without saving it."""
    added = 0
    for copy in copied_bootstraps(boot):
        owner = next((block for block in learned.blocks
                      if block['base'] == copy.destination and block['data'] == copy.data), None)
        if owner is None:
            digest = hashlib.sha1(copy.destination.to_bytes(4, 'little') + copy.data).hexdigest()[:12]
            owner = {'base': copy.destination, 'data': copy.data, 'file': f'bloc-{digest}.bin',
                     'targets': set(), 'disc': True}
            learned.blocks.append(owner)
        targets = set(copy.entries) - owner['targets']
        owner['targets'].update(targets)
        added += len(targets)
    return added
