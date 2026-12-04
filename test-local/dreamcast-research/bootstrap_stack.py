"""Keep the initial stack below a proved Katana startup clearing range.

The common Lib Handle startup fills 0x8C00C000..0x8C00F400 with 'SEGA' after
saving PR on the initial stack. Moving SP down to 0x8C00F400 before that startup
destroys its own saved return address. Starting SP at the beginning of that
fill, 0x8C00C000, keeps saved words below it and below the interrupt vectors.
Recognise the exact bounded fill rather than naming specific games.
"""
from __future__ import annotations

import struct

BOOT_BASE = 0x8C010000
LOW_STACK = 0x8C00F400
BIOS_STACK = 0x8C00FC00
STACK_BELOW_FILL = 0x8C00C000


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


def needs_stack_below_fill(boot: bytes) -> bool:
    """Recognise the exact SEGA word fill of 0x8C00C000..0x8C00F400."""
    for offset in range(6, len(boot) - 7, 2):
        store, advance, compare, branch = struct.unpack_from('<4H', boot, offset)
        if store & 0xF00F != 0x2002:
            continue
        destination, value_register = (store >> 8) & 15, (store >> 4) & 15
        if advance != 0x7004 | destination << 8:
            continue
        if compare & 0xFF0F != 0x3002 | destination << 8 or branch != 0x8BFB:
            continue
        limit_register = (compare >> 4) & 15
        if len({destination, value_register, limit_register}) != 3:
            continue
        before = offset
        previous = struct.unpack_from('<H', boot, before - 2)[0]
        if previous & 0xFF0F == 0x2F02:  # a harmless MOV.L Rm,@R15 between loads and fill
            before -= 2
        constants = {}
        for at in range(before - 6, before, 2):
            literal = _literal(boot, at)
            if literal is not None:
                constants[literal[0]] = literal[1]
        if set(constants) != {destination, value_register, limit_register}:
            continue
        if constants[value_register] != 0x41474553:
            continue
        first, last = constants[destination], constants[limit_register]
        if first >> 29 not in (4, 5) or last >> 29 not in (4, 5):
            continue
        first &= 0x1FFFFFFF
        last &= 0x1FFFFFFF
        if first == (STACK_BELOW_FILL & 0x1FFFFFFF) and last == (LOW_STACK & 0x1FFFFFFF):
            return True
    return False
