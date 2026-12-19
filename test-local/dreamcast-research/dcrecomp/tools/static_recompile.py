#!/usr/bin/env python3
"""
SH-4 Static Recompiler - Translates SH-4 binary code to C source code.

Reads the 1ST_READ.BIN executable and produces C functions that perform
equivalent operations using the SH4CPU state structure. Each SH-4 function
is translated to a C function that operates on the CPU state.

This is the core of the static recompilation approach - instead of
interpreting or dynamically recompiling SH-4 instructions at runtime,
we translate them ahead-of-time to native C code that can be compiled
with an optimizing C compiler (gcc/clang/MSVC).
"""

import gc
import struct
import sys
import json
import os
import pickle
import re
# Importlib callers do not automatically add this module's sibling directory.
_identity_tools = os.path.dirname(os.path.abspath(__file__))
if _identity_tools not in sys.path:
    sys.path.insert(0, _identity_tools)
from emission_identity import Capture, EmissionLines, export_metadata, owner_text, dispatcher_gates
from array import array
from bisect import bisect_right
from collections import defaultdict, deque

LOAD_ADDR = 0x8C010000

def sext8(v):
    return v if v < 128 else v - 256

def sext12(v):
    return v if v < 2048 else v - 4096

_CALLBACK_CONTEXT = (
    0xFFFB, 0xFFEB, 0xFFDB, 0xFFCB, 0x2FE6, 0x2FD6, 0x2FC6,
    0x2FB6, 0x2FA6, 0x2F96, 0x2F86, 0x4F02, 0x4F12, 0x4F22,
    None, 0x21F2, 0x5F43, 0x524B, 0x5444, 0x420B, 0x0009,
    None, 0x6222, 0x5020, 0xC9FD, 0x1200, 0x12F3, None, 0x6F12,
    0x4F26, 0x4F16, 0x4F06, 0x68F6, 0x69F6, 0x6AF6, 0x6BF6,
    0x6CF6, 0x6DF6, 0x6EF6, 0xFCF9, 0xFDF9, 0xFEF9, 0xFFF9,
    0x000B, 0x0009,
)


def callback_context_ranges(data, base):
    """Return exact [entry, end) ranges, allowing relocated literal pools."""
    result = []
    prefix = struct.pack('<14H', *_CALLBACK_CONTEXT[:14])
    start = data.find(prefix)
    while start >= 0:
        end = start + len(_CALLBACK_CONTEXT) * 2
        if not start & 1 and end <= len(data):
            words = struct.unpack_from('<45H', data, start)
            if all(expected is None or words[i] == expected
                   for i, expected in enumerate(_CALLBACK_CONTEXT)):
                def literal(index, register):
                    op = words[index]
                    pc = base + start + index * 2
                    off = ((pc + 4) & ~3) + (op & 255) * 4 - base
                    if op & 0xFF00 != 0xD000 | register << 8 or not 0 <= off <= len(data) - 4:
                        return None
                    return struct.unpack_from('<I', data, off)[0]
                saved = literal(14, 1)
                current = literal(21, 2)
                restored = literal(27, 1)
                if saved is not None and saved == restored and current is not None:
                    # Both slots are SH-4 RAM words, addressed through any area alias.
                    if all(not value & 3 and 0x0C000000 <= value & 0x1FFFFFFF < 0x0D000000
                           for value in (saved, current)):
                        result.append((base + start, base + end))
        start = data.find(prefix, start + 2)
    return result


def callback_context_continuations(compiler):
    """Expose call returns through the recognized coroutine's static callers.

    Reachability starts at each existing function entry, so data after RTS
    does not become a call. Tail jumps and function-boundary fall-throughs
    propagate the effect without inventing a return address of their own.
    """
    ranges = callback_context_ranges(compiler.data, compiler.base)
    if not ranges:
        return set()
    starts = sorted(compiler.functions)
    if not starts:
        return set()

    def owner(pc):
        pc = (pc & 0x1FFFFFFF) | 0x80000000
        index = bisect_right(starts, pc) - 1
        if index >= 0 and pc < compiler.functions[starts[index]]['end']:
            return starts[index]
        return None

    # callee -> {(caller, return address or None for a tail/fall-through edge)}
    callers = defaultdict(set)
    for entry in starts:
        end = compiler.functions[entry]['end']
        pending, visited = [entry], set()

        def follow(pc):
            if entry <= pc < end:
                pending.append(pc)
            else:
                target = owner(pc)
                if target is not None:
                    callers[target].add((entry, None))

        while pending:
            pc = pending.pop()
            off = pc - compiler.base
            if pc in visited or not 0 <= off <= compiler.size - 2:
                continue
            visited.add(pc)
            op = compiler.read_u16(off)
            if op & 0xF000 == 0xB000:  # BSR
                disp = op & 0xFFF
                target = pc + 4 + (disp if disp < 0x800 else disp - 0x1000) * 2
                callee = owner(target)
                if callee is not None:
                    callers[callee].add((entry, pc + 4))
                follow(pc + 4)
            elif op & 0xF0FF == 0x400B:  # JSR @Rn, with a proven literal target
                target = compiler._jsr_literal_target(off, (op >> 8) & 15)
                callee = owner(target) if target is not None else None
                if callee is not None:
                    callers[callee].add((entry, pc + 4))
                follow(pc + 4)
            elif op & 0xF000 == 0xA000:  # BRA
                disp = op & 0xFFF
                follow(pc + 4 + (disp if disp < 0x800 else disp - 0x1000) * 2)
            elif op & 0xFF00 in (0x8900, 0x8B00, 0x8D00, 0x8F00):
                disp = op & 255
                follow(pc + 4 + (disp if disp < 128 else disp - 256) * 2)
                follow(pc + (4 if op & 0xFF00 in (0x8D00, 0x8F00) else 2))
            elif op & 0xF0FF == 0x402B:  # JMP @Rn
                target = compiler._jsr_literal_target(off, (op >> 8) & 15)
                if target is not None:
                    follow(target)
            elif op not in (0x000B, 0x002B) and op & 0xF0FF != 0x0023:  # RTS/RTE/BRAF
                follow(pc + (4 if op & 0xF0FF == 0x0003 else 2))  # BSRF has a delay slot

    affected = {entry for entry in starts if any(lo <= entry < hi for lo, hi in ranges)}
    pending = deque(affected)
    returns = set()
    while pending:
        callee = pending.popleft()
        for caller, ret in callers[callee]:
            if ret is not None and compiler.base <= ret < compiler.base + compiler.size:
                returns.add(ret)
            if caller not in affected:
                affected.add(caller)
                pending.append(caller)
    return returns

TOKEN=re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|/\*[\s\S]*?\*/|//[^\n]*|[A-Za-z_][A-Za-z_0-9]*|[^\s]')
HEADER=re.compile(r'^(?:static )?void (?:impl_|func_)[0-9A-Fa-f]{8}\([^{}\n]*\) \{',re.M)
TAIL_ATTRIBUTE=re.compile(r'__attribute__\(\(musttail\)\)\s*$')

def significant(code):
    for token in TOKEN.finditer(code):
        value=token.group()
        if value.startswith(('/*','//','"',"'")):
            continue
        yield token

def guard_body(body):
    """Wrap each return as one statement, including unbraced conditionals."""
    tokens=list(significant(body))
    changes=[]
    for index,token in enumerate(tokens):
        if token.group()!='return':continue
        start=token.start()
        attribute=TAIL_ATTRIBUTE.search(body[:start])
        if attribute:start=attribute.start()
        terminator=next((later for later in tokens[index+1:] if later.group()==';'),None)
        if terminator is None:raise ValueError('Generated return has no semicolon')
        end=terminator.end()
        changes.append((start,end,'{ phantom_resume_scope_end(phantom_scope); '+body[start:end]+' }'))
    for start,end,value in reversed(changes):
        body=body[:start]+value+body[end:]
    body=body.replace('phantom_setjmp_slot(cpu)','phantom_setjmp_slot_scoped(cpu, phantom_scope)')
    return '\n    uint64_t phantom_scope = phantom_resume_scope_begin();'+body+'\n    phantom_resume_scope_end(phantom_scope);\n'

def with_resume_scopes(code):
    changes=[]
    for header in HEADER.finditer(code):
        start=header.end()
        depth=1
        for token in significant(code[start:]):
            if token.group()=='{':depth+=1
            elif token.group()=='}':depth-=1
            if depth==0:
                end=start+token.start()
                break
        else:raise ValueError('Unclosed generated function')
        body=code[start:end]
        if 'phantom_setjmp_slot(cpu)' in body:
            changes.append((start,end,guard_body(body)))
    for start,end,value in reversed(changes):
        code=code[:start]+value+code[end:]
    return code


# Tout ce que main règle et que l'écriture d'une fonction lit.
OPTIONS = ('IRQ_ON_SR', 'RUNTIME_LITERALS', 'RUNTIME_PC_LITERALS', 'SP_LOADS', 'SETJMP_SITES',
           'SETJMP_EXTERNES', 'GUARDED_NATIVE_CALLS', 'RELOCATABLE', 'STABLE_FILES', 'CONTINUE_PAST_END')
_ouvrier = None


def _preparer_ouvrier(etat):
    """Un ouvrier de recompile_stable : même programme, mêmes réglages."""
    global _ouvrier
    gc.disable()
    options, attributs = pickle.loads(etat)
    globals().update(options)
    _ouvrier = SH4Recompiler.__new__(SH4Recompiler)
    _ouvrier.__dict__.update(attributs)


def _ecrire_en_ouvrier(output_dir, name, members):
    return _ouvrier.write_stable_file(output_dir, name, members)


class SH4Recompiler:
    """Translates SH-4 binary functions to C code."""

    def __init__(self, binary_data, base_addr=LOAD_ADDR, extra_entries=()):
        self.data = binary_data
        self.extra_entries = set(extra_entries)
        self.entry_hints = set()
        self.base = base_addr
        self.size = len(binary_data)
        self.functions = {}
        self.call_targets = set()
        self.labels = set()        # Branch targets within functions
        self.string_refs = {}      # PC-relative data references
        self.indirect_calls = []   # Addresses with indirect JSR/JMP
        self.emission_identities = {}
        self._identity_capture = None
        self.guarded_native_calls = GUARDED_NATIVE_CALLS
        self.relocatable_code = RELOCATABLE
        # Loaded WinCE DLLs can move to another virtual base. Their literal
        # pools then contain fixups and import slots from that live instance.
        self.runtime_pc_literals = RUNTIME_PC_LITERALS

    def runtime_literals(self):
        """Literal-pool words the program may rewrite while it runs.

        A PC-relative load is folded to the value in the binary, which is
        wrong for a slot the game uses as a variable: Grandia II keeps its
        interrupt stack pointer in its handler's literal pool and fills it at
        start-up, so the folded 0 sent every interrupt to address zero. A slot
        whose address appears as a word somewhere in the binary is taken as
        such a variable and read at run time. Only with --runtime-literals.
        """
        cached = getattr(self, '_runtime_literals', None)
        if cached is not None: return cached
        found = set()
        if RUNTIME_LITERALS:
            lo, hi = self.base & 0x1FFFFFFF, (self.base & 0x1FFFFFFF) + self.size
            for off in range(-self.base & 3, self.size - 3, 4):
                v = struct.unpack_from('<I', self.data, off)[0]
                p = v & 0x1FFFFFFF
                if lo <= p < hi and not (p & 3) and v >> 29 in (4, 5):
                    found.add(p | 0x80000000)
        self._runtime_literals = found
        return found

    def read_u16(self, offset):
        return struct.unpack_from('<H', self.data, offset)[0]

    def read_u32(self, offset):
        if offset + 4 <= self.size:
            return struct.unpack_from('<I', self.data, offset)[0]
        return 0

    def boucle_sans_memoire(self, target, branch_pc, delay):
        """Saut arrière d'une boucle courte qui ne touche pas la mémoire et
        n'appelle rien : son tour compte comme un accès (sh4_tour_sans_memoire),
        sinon aucune interruption n'arrive pendant l'attente."""
        if not IRQ_ON_SR or not isinstance(target, int) or not 0 <= branch_pc - target <= 256:
            return False
        for a in range(target, branch_pc + (4 if delay else 2), 2):
            off = self.addr_to_offset(a)
            if off is None or not 0 <= off < self.size - 1:
                return False
            mnemonic, operands, _, _ = _decode_sh4()(self.read_u16(off), a)
            if '@' in str(operands) or mnemonic in BOUCLE_INTERDITS:
                return False
        return True

    def addr_to_offset(self, addr):
        return addr - self.base

    def offset_to_addr(self, offset):
        return self.base + offset

    def _literal_words(self):
        """Offsets des mots lus comme constantes par un chargement relatif au PC.

        Ce sont des données rangées entre les fonctions, jamais des
        instructions. Un chargement qui est lui-même dans une constante ne
        prouve rien et n'est pas retenu."""
        def loaded(skip):
            words = set()
            for offset in range(0, self.size - 1, 2):
                if offset in skip:
                    continue
                opcode = self.read_u16(offset)
                pc = self.offset_to_addr(offset)
                if (opcode & 0xF000) == 0xD000:      # mov.l @(disp,PC),Rn
                    at = self.addr_to_offset((pc & ~3) + 4 + (opcode & 0xFF) * 4)
                    words.update((at, at + 2))
                elif (opcode & 0xF000) == 0x9000:    # mov.w @(disp,PC),Rn
                    words.add(self.addr_to_offset(pc + 4 + (opcode & 0xFF) * 2))
            return words
        return loaded(loaded(set()))

    def find_functions(self):
        """Identify function boundaries using heuristic analysis."""
        call_targets = set()
        prologue_addrs = set()
        # Une constante dont le premier demi-mot vaut 0xBxxx se lit comme un BSR.
        # F355 en a 2000 sur 7300 « appels » : chacun coupait en deux une
        # fonction voisine. Son ordonnanceur (0x8C0F4480), coupé entre son
        # setjmp et sa boucle, perdait son point de reprise au premier
        # changement de tâche : l'interruption finissait dans une tâche neuve,
        # reprise une instruction trop tôt, et le jeu partait à une adresse
        # folle avant sa première image (12/12/2026). Ces cibles restent
        # appelables, en entrées internes : si l'une était vraie, rien n'est
        # perdu.
        literal_words = self._literal_words()
        literal_call_targets = set()

        # Pass 1: Find BSR targets and function prologues
        for offset in range(0, self.size - 1, 2):
            opcode = self.read_u16(offset)
            pc = self.offset_to_addr(offset)

            # BSR - direct subroutine call
            if (opcode & 0xF000) == 0xB000:
                d12 = opcode & 0xFFF
                disp = sext12(d12) * 2
                target = pc + 4 + disp
                (literal_call_targets if offset in literal_words else call_targets).add(target)

            # STS.L PR, @-R15 (function prologue)
            if opcode == 0x4F22:
                prologue_addrs.add(pc)

        self.call_targets = call_targets

        # Entry points no static pass can see: targets the game computes at
        # runtime. They are per title, so they come from the game repo's
        # --entries file, not from here (see docs/entries.md).
        forced_entries = {self.base + 0x100} | self.extra_entries

        # Also scan for mov.l @(disp,PC) + JMP @Rn patterns to find indirect targets
        for i in range(0, len(self.data) - 4, 2):
            pc = self.base + i
            op = self.data[i] | (self.data[i+1] << 8)
            # Look for JMP @Rn (0100nnnn00101011) or JSR @Rn (0100nnnn00001011)
            if (op & 0xF0FF) == 0x400B or (op & 0xF0FF) == 0x402B:
                rn = (op >> 8) & 0xF
                # Look back for mov.l @(disp,PC), Rn to find the target.
                # Nearest first: a run of consecutive load/call pairs is the
                # normal shape of an SDK init sequence, and scanning forwards
                # matched an earlier pair's load every time - which silently
                # dropped the last target in every such run.
                for j in range(i - 2, max(-2, i - 22), -2):
                    if j < 0:
                        break
                    prev = self.data[j] | (self.data[j+1] << 8)
                    if (prev & 0xF000) == 0xD000 and ((prev >> 8) & 0xF) == rn:
                        disp = prev & 0xFF
                        lit_addr = ((self.base + j) & 0xFFFFFFFC) + 4 + disp * 4
                        lit_off = lit_addr - self.base
                        if 0 <= lit_off < len(self.data) - 3:
                            target = (self.data[lit_off] | (self.data[lit_off+1] << 8) |
                                     (self.data[lit_off+2] << 16) | (self.data[lit_off+3] << 24))
                            # Convert physical to cached address
                            if 0x0C000000 <= target < 0x0D000000:
                                target = target | 0x80000000
                            # Une instruction SH-4 est toujours à une adresse paire. Une
                            # constante impaire lue devant un appel n'est pas du code : elle
                            # coupait la fonction voisine à un octet, et le bloc entier de
                            # Jet Set Radio (0x8C298C29) n'était plus traduisible.
                            if self.base <= target < self.base + self.size - 1 and not target & 1:
                                forced_entries.add(target)
                        break
        for addr in forced_entries:
            if self.base <= addr < self.base + self.size:
                print(f"  Forced entry point: 0x{addr:08X}")

        # Les adresses apprises (--entries) qui tombent au milieu d'une fonction,
        # sur une de ses instructions, en deviennent des entrées internes
        # (_resolve_mid_entries) au lieu de la couper : ce sont surtout des
        # retours d'appel où le jeu reprend et des bras de switch. Coupée, la
        # fonction ne se parlait plus que par le répartiteur ; un saut d'un
        # morceau à l'autre devenait un appel imbriqué, son retour passait pour
        # un changement de tâche, et 102 Dalmatiens se figeait au lancement d'un
        # niveau (27/11/2026, 21 adresses apprises sur 23 au milieu de fonctions).
        import bisect
        strong = sorted(a for a in set([self.base]) | call_targets | prologue_addrs
                        | (forced_entries - self.extra_entries)
                        if self.base <= a < self.base + self.size)
        self.learned_mid_entries = set()
        self.entry_hints = set(self.extra_entries)   # une adresse apprise n'est jamais un délai de branchement
        for addr in sorted(self.extra_entries - set(strong)):
            if not (self.base <= addr < self.base + self.size):
                continue
            i = bisect.bisect_right(strong, addr) - 1
            if i < 0:
                continue
            end = strong[i + 1] if i + 1 < len(strong) else self.base + self.size
            if addr in self._emittable_addrs(strong[i], end):
                self.learned_mid_entries.add(addr)
        forced_entries -= self.learned_mid_entries
        if self.learned_mid_entries:
            print(f"  Learned entries inside functions: {len(self.learned_mid_entries)}")

        # Combine entry points
        all_entries = sorted(set([self.base]) | call_targets | prologue_addrs | forced_entries)

        # Filter to valid range
        all_entries = [a for a in all_entries if self.base <= a < self.base + self.size - 1 and not (a - self.base) & 1]

        # Build function map
        for i, entry in enumerate(all_entries):
            end = all_entries[i + 1] if i + 1 < len(all_entries) else self.base + self.size
            self.functions[entry] = {
                'addr': entry,
                'end': end,
                'size': end - entry,
                'has_prologue': entry in prologue_addrs,
                'is_call_target': entry in call_targets,
            }

        print(f"Found {len(self.functions)} functions")

        # Addresses reached by a direct jump. Used to keep the instruction
        # walk in step when a literal pool decodes as a branch.
        self.entry_hints = (self._mova_targets()
                            | self._external_branch_targets()
                            | self._jump_table_targets()
                            | self._byte_jump_table_targets()
                            | self._literal_jump_table_targets()
                            | self._inline_branch_table_targets()
                            | self._address_jump_table_targets()
                            | getattr(self, 'learned_mid_entries', set())
                            | (literal_call_targets - set(self.functions)))

        self._register_boundary_continuations()
        if SETJMP_SITES:
            # A restored context may outlive its native setjmp/coroutine frame.
            # Keep its proven guest return sites callable without splitting loops.
            self.entry_hints |= self._setjmp_continuations() | callback_context_continuations(self)
            self.entry_hints |= self._call_return_continuations()
        self._resolve_mid_entries()
        if self.guarded_native_calls:
            self._promote_direct_continuation_entries()

    def _call_return_continuations(self):
        """Return sites callable after guest context changes discard host frames.

        An indirect callback can yield even when its target cannot be proved
        from literals. Keep return labels as shared implementation entries,
        without cutting loops at new function boundaries. Follow control flow
        through already emitted instructions; don't turn dead data after an
        RTS or a branch delay word into a new call.
        """
        emittable = set()
        for start, info in self.functions.items():
            emittable |= self._emittable_addrs(start, info['end'])
        pending = list((set(self.functions) | self.entry_hints) & emittable)
        seen, returns = set(), set()

        def follow(pc):
            if pc in emittable and pc not in seen:
                pending.append(pc)

        while pending:
            pc = pending.pop()
            if pc in seen:
                continue
            seen.add(pc)
            off = self.addr_to_offset(pc)
            op = self.read_u16(off)
            if op & 0xF000 == 0xB000 or op & 0xF0FF in (0x400B, 0x0003):
                # BSR, JSR and BSRF all set PR to the word after their slot.
                if pc + 4 in emittable:
                    returns.add(pc + 4)
                    follow(pc + 4)
            elif op & 0xF000 == 0xA000:  # BRA: no linear fall-through
                follow(pc + 4 + sext12(op & 0xFFF) * 2)
            elif op & 0xFF00 in (0x8900, 0x8B00, 0x8D00, 0x8F00):
                follow(pc + 4 + sext8(op & 0xFF) * 2)
                follow(pc + (4 if op & 0xFF00 in (0x8D00, 0x8F00) else 2))
            elif op & 0xF0FF == 0x402B:  # statically resolvable tail JMP
                target = self._jsr_literal_target(off, (op >> 8) & 15)
                if target is not None:
                    if 0x0C000000 <= target < 0x0D000000:
                        target |= 0x80000000
                    follow(target)
            elif op not in (0x000B, 0x002B) and op & 0xF0FF != 0x0023:
                follow(pc + 2)
        return returns

    def _setjmp_continuations(self):
        """Guest return sites of the same SDK setjmp calls we instrument."""
        found = set()
        for start, info in self.functions.items():
            for pc in self._emittable_addrs(start, info['end']):
                off = self.addr_to_offset(pc)
                op = self.read_u16(off)
                if (op & 0xF000) == 0xB000:
                    target = pc + 4 + sext12(op & 0xFFF) * 2
                elif (op & 0xF0FF) == 0x400B:
                    target = self._jsr_literal_target(off, (op >> 8) & 0xF)
                else:
                    continue
                if (target is not None and self._setjmp_like(target)
                        and self.base <= pc + 4 < self.base + self.size):
                    found.add(pc + 4)
        return found

    def _register_boundary_continuations(self):
        """Make continuations after cross-boundary delay slots callable."""
        for addr, info in self.functions.items():
            end = self.addr_to_offset(info['end'])
            if end < 2 or end + 2 > self.size:
                continue
            pc = self.offset_to_addr(end - 2)
            code, branch, target, delay = self.recompile_instruction(self.read_u16(end - 2), pc)
            if (branch and delay and ('bsr' in code or 'jsr' in code or 'bsrf' in code
                                      or 'bt/s' in code or 'bf/s' in code)):
                continuation = pc + 4
                if continuation < self.base + self.size:
                    self.entry_hints.add(continuation)

    def _resolve_mid_entries(self):
        """Find entry points that land inside an existing function.

        Indirect calls through function pointers stored in RAM (vtables,
        callback tables, jump tables) cannot be resolved by looking at the code
        around the JSR - the target is only a value at runtime. But the value
        usually comes from a pointer table that is in the binary already, so
        scanning the data for words that look like code addresses finds most of
        them.

        These are NOT added as function boundaries. Splitting a function at an
        arbitrary address breaks any loop that spans the split, because a
        backward branch across the new boundary stops being a local goto. They
        are recorded per containing function instead, and recompile_function
        emits a shared implementation with a goto dispatch at the top.

        False positives are cheap here: an address that is not a real
        instruction boundary is dropped below, and one that is costs a switch
        case and a one-line wrapper that nothing ever calls.
        """
        import bisect

        candidates = set()
        # Aligned by address: a captured RAM window can start two bytes into a
        # word (Quake III, 0x8C03340E). Read from offset 0, its 0x8C148994
        # driver table never showed a single pointer.
        for off in range(-self.base & 3, self.size - 3, 4):
            v = (self.data[off] | (self.data[off + 1] << 8) |
                 (self.data[off + 2] << 16) | (self.data[off + 3] << 24))
            if 0x0C000000 <= v < 0x0D000000:
                v |= 0x80000000
            if self.base <= v < self.base + self.size and (v & 1) == 0:
                candidates.add(v)
        candidates |= self.entry_hints
        candidates -= set(self.functions)

        starts = sorted(self.functions)
        by_func = {}
        for addr in candidates:
            i = bisect.bisect_right(starts, addr) - 1
            if i < 0:
                continue
            owner = starts[i]
            if addr < self.functions[owner]['end']:
                by_func.setdefault(owner, []).append(addr)

        self.mid_entries = {}
        for owner, addrs in by_func.items():
            emittable = self._emittable_addrs(owner, self.functions[owner]['end'])
            keep = sorted(a for a in addrs if a in emittable)
            if keep:
                self.mid_entries[owner] = keep

        self.mid_entry_addrs = {a for v in self.mid_entries.values() for a in v}
        print(f"Found {len(self.mid_entry_addrs)} mid-function entry points "
              f"in {len(self.mid_entries)} functions "
              f"({len(candidates)} candidates scanned)")

    def _external_branch_targets(self):
        """Branch targets that leave the function they were emitted in.

        recompile_function turns a branch it cannot resolve locally into
        `func_<target>(cpu); return;`. If <target> is a label inside some other
        function rather than a function start, no such function exists and
        generate_stubs.py fills it with a silent no-op - so the branch returns
        without running the epilogue it was heading for, and every callee-saved
        register the function had pushed stays clobbered. That was 5642 stubs
        quietly corrupting registers.

        Treating these as mid-function entries makes the branch land where it
        was supposed to.
        """
        return {target for targets in self._external_branch_targets_by_owner().values()
                for target in targets}

    def _external_branch_targets_by_owner(self, include_slots=False):
        targets = {}
        for addr, info in self.functions.items():
            offset = self.addr_to_offset(addr)
            end = self.addr_to_offset(info['end'])
            if offset < 0 or end > self.size:
                continue
            local_labels = set()
            if include_slots:
                # The emitter's first pass already labels these local jumps;
                # they become gotos, never direct func_ continuations. Only
                # branches exposed later by a separately entered slot need
                # the broader candidate index below.
                cursor = offset
                while cursor < end - 1:
                    pc = self.offset_to_addr(cursor)
                    branch, target, delay = self._flow(self.read_u16(cursor), pc)
                    if branch and isinstance(target, int) and addr <= target < info['end']:
                        local_labels.add(target)
                    cursor += 4 if self._takes_delay_slot(cursor, delay) else 2
            while offset < end - 1:
                pc = self.offset_to_addr(offset)
                opcode = self.read_u16(offset)
                is_branch, target, has_delay = self._flow(opcode, pc)
                if is_branch and isinstance(target, int):
                    if not (addr <= target < info['end']) or (include_slots and target not in local_labels):
                        targets.setdefault(addr, set()).add(target)
                offset += 4 if not include_slots and self._takes_delay_slot(offset, has_delay) else 2
        return targets

    def _promote_direct_continuation_entries(self):
        """Expose actual direct tails after all table/slot hints are known.

        A newly exposed table entry can stop being another branch's delay
        slot. Its direct tail was then absent from the earlier discovery walk,
        although the final C calls it. Add a shared entry in the existing
        containing function, never a new function boundary or guessed opcode.
        Only a continuation in the reachable emitted proof can add an entry.
        The hints grow monotonically within the finite set of even image PCs.
        """
        import bisect

        ordered = sorted(self.functions)
        following = dict(zip(ordered, ordered[1:] + [None]))
        saved_identities = self.emission_identities
        self.emission_identities = {}
        promoted_count = 0
        try:
            while True:
                public = set(self.functions) | self.mid_entry_addrs
                constant_braf = self._constant_braf_targets_by_owner()
                candidates = {
                    owner: {target for target in targets - public
                            if self.base <= target < self.base + self.size and not target & 1}
                    # The final emitter can expose a slot via a local label,
                    # even before it has a public entry. This broad index also
                    # sees those words; the actual reachable Capture below is
                    # the sole authority for promoting their destinations.
                    for owner, targets in self._external_branch_targets_by_owner(include_slots=True).items()
                }
                for owner, sites in constant_braf.items():
                    candidates.setdefault(owner, set()).update(set(sites.values()) - public)
                proposed = set()
                for owner, targets in candidates.items():
                    if not targets:
                        continue
                    self.recompile_function(owner, self.functions[owner], following[owner])
                    emitted = self.emission_identities[owner]
                    proposed |= targets & set(emitted['continuations'])
                    # These BRAF destinations previously had local goto arms.
                    # Checked dynamic tails now need a public shared entry.
                    # The site must be in the actual reachable emission, not
                    # merely decode like BRAF in an unused data word.
                    reached = {row[0] for row in emitted['instructions']}
                    proposed |= {target for pc, target in constant_braf.get(owner, {}).items()
                                 if pc in reached and target in targets}
                additions = set()
                emittable = {}
                previous_hints = self.entry_hints
                # A proved direct destination can itself be a consumed slot.
                # Test the emission walk with those destinations named, as the
                # real emitter does when preserving separately entered slots.
                self.entry_hints = previous_hints | proposed
                try:
                    for target in proposed:
                        index = bisect.bisect_right(ordered, target) - 1
                        if index < 0:
                            continue
                        owner = ordered[index]
                        if owner not in emittable:
                            emittable[owner] = self._emittable_addrs(owner, self.functions[owner]['end'])
                        if target in emittable[owner]:
                            additions.add(target)
                finally:
                    self.entry_hints = previous_hints
                additions -= self.entry_hints
                if not additions:
                    break
                promoted_count += len(additions)
                self.entry_hints |= additions
                self._register_boundary_continuations()
                if SETJMP_SITES:
                    self.entry_hints |= self._setjmp_continuations() | callback_context_continuations(self)
                    self.entry_hints |= self._call_return_continuations()
                self._resolve_mid_entries()
                self.emission_identities.clear()
        finally:
            # Dry emission discovers entries; only the real output pass owns
            # the metadata exported with generated sources.
            self.emission_identities = saved_identities
        if promoted_count:
            print(f"Promoted {promoted_count} emitted direct continuation entries")

    def _constant_braf_targets_by_owner(self):
        targets = {}
        for owner, info in self.functions.items():
            for pc in range(owner, info['end'] - 1, 2):
                target = self._braf_constant_target(self.addr_to_offset(pc))
                if target is not None:
                    targets.setdefault(owner, {})[pc] = target
        return targets

    def _takes_delay_slot(self, offset, has_delay):
        """Whether the word after a delay-slot branch really is its delay slot.

        False when that address is something the program jumps to directly - a
        known entry point cannot also be a delay slot, and treating it as one
        desynchronises the walk through a mis-decoded literal pool.
        """
        if not has_delay:
            return False
        return self.offset_to_addr(offset + 2) not in self.entry_hints

    def _jump_table_targets(self):
        """Targets of `braf`/`bsrf` fed from a mova'd displacement table.

        The GCC SH idiom is:

            shll   r0                  ; index *= 2
            mov    r0, r1
            mova   @(disp,PC), r0      ; r0 = table
            mov.w  @(r0,r1), r0        ; r0 = table[index]
            braf   r0                  ; PC = braf + 4 + r0

        so each entry is a forward displacement from just past the branch. The
        table has no length marker; it is followed immediately by code, so read
        entries while they still land on an even address a sane distance ahead
        and stop at the first one that does not.

        Laissée telle quelle : les jeux qui marchent ont été traduits avec. Ses
        défauts (tables d'octets toujours doublées, lecture qui déborde sur le
        code qui suit) sont compensés par _byte_jump_table_targets, qui ne fait
        qu'ajouter des cibles.
        """
        WINDOW = 0x4000          # switch arms live close to the branch
        MAX_ENTRIES = 256
        targets = set()

        for offset in range(0, self.size - 1, 2):
            opcode = self.read_u16(offset)
            if (opcode & 0xF0FF) not in (0x0023, 0x0003):   # braf / bsrf
                continue
            reg = (opcode >> 8) & 0xF
            braf_pc = self.offset_to_addr(offset)

            # Walk back for the mova that loaded the table, and the load that
            # indexes it - the load width tells us the entry size.
            table = None
            entry_size = 2
            for back in range(2, 20, 2):
                if offset - back < 0:
                    break
                prev = self.read_u16(offset - back)
                if (prev & 0xFF00) == 0xC700:               # mova @(disp,PC),r0
                    pc = self.offset_to_addr(offset - back)
                    table = (((pc + 4) & 0xFFFFFFFC) + (prev & 0xFF) * 4)
                    break
                if (prev & 0xF00F) == 0x000C and ((prev >> 8) & 0xF) == reg:
                    entry_size = 1                          # mov.b @(R0,Rm),Rn
            if table is None:
                continue

            base = braf_pc + 4
            for i in range(MAX_ENTRIES):
                off = self.addr_to_offset(table) + i * entry_size
                if off < 0 or off + entry_size > self.size:
                    break
                if entry_size == 2:
                    disp = self.read_u16(off)
                else:
                    disp = self.data[off] * 2
                target = base + disp
                if (target & 1) or not (base <= target < base + WINDOW):
                    break
                if not (self.base <= target < self.base + self.size):
                    break
                targets.add(target)
        return targets

    def _byte_jump_table_targets(self):
        """Arms of a `switch` whose table holds bytes that are not doubled.

            mova   @(disp,PC), r0      ; r0 = table
            mov.b  @(r0,r2), r1        ; r1 = table[index]
            extu.b r1, r1              ; (absent : octet signé)
            braf   r1                  ; PC = braf + 4 + r1

        _jump_table_targets double every byte entry, which is right only when
        an `add Rn,Rn` or `shll Rn` follows the load. Re-Volt has 29 such
        tables, none doubled: its `switch` arms were never translated and each
        one reached in play stopped the game (« unresolved call »), learned one
        per run. Only this exact shape is read - a real braf, the load right
        after the mova - and the table ends where the first arm after it
        begins, so the code that follows is never read as displacements.
        """
        targets = set()
        for offset in range(0, self.size - 1, 2):
            if (self.read_u16(offset) & 0xF0FF) == 0x0023:  # braf seulement
                targets |= self._switch_arms(offset, words=False)
        return targets

    def _literal_jump_table_targets(self):
        """Branches des `switch` dont la table est chargée loin du braf.

            mov.l  @(disp,PC), r0      ; r0 = table (ou mova, loin avant)
            mov.w  @(r0,Rm), Rn
            ...                        ; jusqu'à une trentaine d'instructions
            braf   Rn

        GCC écrit une constante quand la table est trop loin pour une mova.
        Vigilante 8 (0x8C06A872) découvrait ses sept branches une par une ; la
        dernière arrêtait la partie au bout d'une minute. Jedi Power Battles
        (0x8C0BD364) charge les registres communs aux bras entre la mova et le
        braf, 28 instructions plus loin : cent bras jamais traduits."""
        targets = set()
        for offset in range(0, self.size - 1, 2):
            if (self.read_u16(offset) & 0xF0FF) == 0x0023:
                targets |= self._far_switch_arms(offset)
        return targets

    def _far_switch_arms(self, offset):
        """Les bras du braf à cet offset, table lue loin avant ou bornée par un masque."""
        if (far := self._far_table(offset)) is not None:
            return self._read_switch_table(offset, *far)
        return self._masked_table_arms(offset)

    @staticmethod
    def _writes_register(op, reg):
        """Vrai si cette instruction change Rreg ; dans le doute, vrai."""
        n, m, low, high = (op >> 8) & 0xF, (op >> 4) & 0xF, op & 0xF, op >> 12
        if high == 0x1:                                        # mov.l Rm,@(d,Rn)
            return False
        if high == 0x2:                                        # mov.x Rm,@-Rn ; logique
            return n == reg and low not in (0, 1, 2, 7, 8, 12, 14, 15)
        if high == 0x3:                                        # cmp/*, dmulu, dmuls
            return n == reg and low not in (0, 2, 3, 5, 6, 7, 13)
        if high == 0x4:                                        # mac.w ; cmp/pz, cmp/pl, lds, ldc : lus
            if low == 15:
                return reg in (n, m)
            return n == reg and low not in (10, 14) and op & 0xFF not in (0x11, 0x15, 0x0B, 0x1B, 0x2B)
        if high == 0x6:                                        # mov.x @Rm+,Rn
            return n == reg or (m == reg and low in (4, 5, 6))
        if high == 0x8:                                        # mov.x @(d,Rm),r0
            return reg == 0 and n in (4, 5)
        if high == 0xC:                                        # mov.x @(d,GBR),r0 ; mova ; imm,r0
            return reg == 0 and n in (4, 5, 6, 7, 9, 10, 11)
        if high == 0x0 and low in (4, 5, 6, 7, 8, 9, 15) and op & 0xFF != 0x29:
            return low == 15 and reg in (n, m)                 # mov.x Rm,@(r0,Rn) ; mac.l
        if high == 0xF:                                        # flottants : seuls les accès @Rn bougent Rn
            return (low == 9 and m == reg) or (low == 11 and n == reg)
        return n == reg

    def _leaves_straight_line(self, op, fallthrough=False):
        """Vrai si la ligne droite s'arrête ici (saut, appel, retour)."""
        if op >> 8 in (0x89, 0x8B):                            # bt, bf
            return not fallthrough
        return (op >> 8 in (0x8D, 0x8F) or op >> 12 in (0xA, 0xB) or op & 0xF0DF == 0x0003
                or op & 0xF0DF == 0x400B or op in (0x000B, 0x002B) or op >> 8 == 0xC3)

    def _pc_literal(self, offset):
        """La constante lue par le mov.l @(disp,PC) à cet offset, ou None."""
        address = ((self.offset_to_addr(offset) + 4) & 0xFFFFFFFC) + (self.read_u16(offset) & 0xFF) * 4
        place = self.addr_to_offset(address)
        return int.from_bytes(self.data[place:place + 4], 'little') if 0 <= place <= self.size - 4 else None

    def _far_table(self, offset):
        """(table, taille, sans signe) du braf à cet offset, r0 venu d'une constante ou d'une mova."""
        LOIN, INSTRUCTIONS = 0x400, 40
        reg, size, unsigned = (self.read_u16(offset) >> 8) & 0xF, 0, False
        for back in range(2, 2 * INSTRUCTIONS + 2, 2):
            if offset < back:
                return None
            op = self.read_u16(offset - back)
            if self._leaves_straight_line(op):
                return None
            if not size:
                if op & 0xF00E == 0x000C and (op >> 8) & 0xF == reg:    # mov.b / mov.w @(r0,Rm),Rn
                    size = 1 + (op & 1)
                    if unsigned and size == 2:
                        return None
                elif op == 0x600C | reg << 8 | reg << 4 and not unsigned:
                    unsigned = True                             # extu.b Rn,Rn
                elif self._writes_register(op, reg):
                    return None
                continue
            if op >> 8 == 0xC7:
                table = ((self.offset_to_addr(offset - back) + 4) & 0xFFFFFFFC) + (op & 0xFF) * 4
            elif op >> 8 == 0xD0:
                table = self._pc_literal(offset - back)
            elif self._writes_register(op, 0):
                return None
            else:
                continue
            if table is None or table & (size - 1) or not 0 < table - self.offset_to_addr(offset) < LOIN:
                return None
            return table, size, unsigned
        return None

    def _masked_table_arms(self, offset):
        """Bras d'un braf dont l'indice est borné par un masque.

            and    #3, r0              ; quatre cas
            mov.l  @(disp,PC), Rm      ; Rm = table, avant ou après
            mov.b  @(r0,Rm), Rn        ; (ou shll r0 puis mov.w)
            braf   Rn

        Les copies et comparaisons de mémoire de Windows CE (Nightmare
        Creatures II, Tomb Raider, Sega Rally 2) et de Shenmue sautent ainsi
        selon l'alignement. Le masque donne la taille exacte de la table ; un
        seul écart impossible et rien n'est retenu."""
        reg, load, table, count, doubled = (self.read_u16(offset) >> 8) & 0xF, None, None, 0, False
        for back in range(2, 34, 2):
            if offset < back:
                return set()
            op = self.read_u16(offset - back)
            if self._leaves_straight_line(op, fallthrough=True):
                return set()
            if load is None:
                if op & 0xF00E == 0x000C and (op >> 8) & 0xF == reg:
                    load, size = (op >> 4) & 0xF, 1 + (op & 1)
                    if load == 0:
                        return set()
                elif self._writes_register(op, reg):
                    return set()
                continue
            if table is None and op >> 8 == 0xD0 | load:
                table = self._pc_literal(offset - back)
                if table is None:
                    return set()
            elif op == 0x4000 and size == 2 and not doubled and not count:  # shll r0
                doubled = True
            elif op >> 8 == 0xC9 and not count:                 # and #masque,r0
                count = (op & 0xFF) + 1
                if count & (count - 1) or doubled != (size == 2):
                    return set()
            elif (not count and self._writes_register(op, 0)) or (table is None and self._writes_register(op, load)):
                return set()
            if count and table is not None:
                return self._counted_arms(offset, table, size, count)
        return set()

    def _counted_arms(self, offset, table, size, count):
        """Les `count` bras écrits dans cette table, ou rien si l'un d'eux est impossible."""
        place = self.addr_to_offset(table)
        if not 0 <= place < self.size:                          # la même mémoire vue par un autre segment
            place = self.addr_to_offset((table & 0x1FFFFFFF) | (self.base & 0xE0000000))
        if place < 0 or place + count * size > self.size:
            return set()
        targets = set()
        for i in range(count):
            raw = self.data[place + i * size:place + (i + 1) * size]
            target = self.offset_to_addr(offset) + 4 + int.from_bytes(raw, 'little', signed=True)
            if target & 1 or not self.base <= target < self.base + self.size:
                return set()
            targets.add(target)
        return targets

    def _switch_arms(self, offset, words=True):
        """Les bras du `switch` dont le braf est à cet offset, ou rien.

        La table d'octets de _byte_jump_table_targets et, avec `words`, la même
        en mots (mov.w @(r0,Rm),Rn). Elle s'arrête où commence le premier bras
        qui la suit : aucun mot de code n'y est lu."""
        targets = set()
        opcode = self.read_u16(offset)
        if (opcode & 0xF0FF) != 0x0023:
            return targets
        reg = (opcode >> 8) & 0xF
        # Entre la mova et le braf : le chargement, puis au plus un extu.b. Un
        # add ou un shll (déplacement doublé) laisse la table à
        # _jump_table_targets, qui la lit déjà juste.
        back, unsigned, size = 2, False, 1
        prev = self.read_u16(offset - back) if offset >= back else 0
        if (prev & 0xF00F) == 0x600C and ((prev >> 8) & 0xF) == reg:
            unsigned = True
            back += 2
            prev = self.read_u16(offset - back) if offset >= back else 0
        if words and not unsigned and (prev & 0xF00F) == 0x000D and ((prev >> 8) & 0xF) == reg:
            size = 2
        elif not ((prev & 0xF00F) == 0x000C and ((prev >> 8) & 0xF) == reg):
            return self._far_switch_arms(offset) if words else targets
        back += 2
        mova = self.read_u16(offset - back) if offset >= back else 0
        if (mova & 0xFF00) != 0xC700:
            return self._far_switch_arms(offset) if words else targets
        pc = self.offset_to_addr(offset - back)
        return self._read_switch_table(offset, ((pc + 4) & 0xFFFFFFFC) + (mova & 0xFF) * 4, size, unsigned)

    def _read_switch_table(self, offset, table, size, unsigned):
        """Les bras écrits dans cette table pour le braf à cet offset."""
        WINDOW = 0x4000
        targets = set()
        if table is None:
            return targets
        base = self.offset_to_addr(offset) + 4
        table_off = self.addr_to_offset(table)
        table_end = None
        for i in range(0, 256 * size, size):
            if table_off + i + size > self.size:
                break
            if table_end is not None and table + i >= table_end:
                break
            disp = self.data[table_off + i] if size == 1 else self.read_u16(table_off + i)
            sign = 0x80 if size == 1 else 0x8000
            if not unsigned and disp & sign:
                disp -= 2 * sign
            target = base + disp
            if (target & 1) or not (base - WINDOW <= target < base + WINDOW):
                break
            if not (self.base <= target < self.base + self.size):
                break
            targets.add(target)
            if target > table and (table_end is None or target < table_end):
                table_end = target
        return targets

    def _saves_context(self, start, end):
        """Vrai si la fonction appelle un setjmp : son cadre natif doit rester
        en place tant que le contexte sauvegardé peut être repris."""
        if not SETJMP_SITES:
            return False
        for offset in range(start, min(end, self.size - 1), 2):
            opcode = self.read_u16(offset)
            if (opcode & 0xF000) == 0xB000:
                target = self.offset_to_addr(offset) + 4 + sext12(opcode & 0xFFF) * 2
            elif (opcode & 0xF0FF) == 0x400B:
                target = self._jsr_literal_target(offset, (opcode >> 8) & 0xF)
            else:
                continue
            if target is not None and self._setjmp_like(target):
                return True
        return False

    def _address_jump_table_targets(self):
        """Cibles d'un JMP @Rn chargé depuis une table d'adresses.

            mov.l  @(disp,PC), Rm      ; Rm = table (ou mova ..., r0)
            mov.l  @(R0,Rm), Rn        ; Rn = table[indice]
            jmp    @Rn

        La copie mémoire de la bibliothèque Hitachi saute ainsi au milieu de 16
        lectures et écritures déroulées. Quake III (0x8C0C4540, table en
        0x8C0C45A0) découvrait ces 17 entrées une par une, à chaque essai. La
        table n'a pas de longueur : on lit tant que les adresses restent
        paires et proches du saut."""
        WINDOW, MAX_ENTRIES = 0x4000, 256
        targets = set()
        for offset in range(0, self.size - 1, 2):
            if (self.read_u16(offset) & 0xF0FF) != 0x402B:
                continue
            wanted, load = (self.read_u16(offset) >> 8) & 0xF, None
            table = None
            for back in range(2, 26, 2):
                if offset - back < 0:
                    break
                prev = self.read_u16(offset - back)
                pc = self.offset_to_addr(offset - back)
                literal = ((pc + 4) & 0xFFFFFFFC) + (prev & 0xFF) * 4
                if load is None:
                    if (prev & 0xF00F) == 0x000E and ((prev >> 8) & 0xF) == wanted:
                        load = (prev >> 4) & 0xF            # mov.l @(R0,Rm),Rn
                elif (prev & 0xFF00) == 0xC700:             # mova : R0 = table, Rm = indice
                    table = literal
                    break
                elif (prev & 0xFF00) == 0xD000 | load << 8:
                    off = self.addr_to_offset(literal)
                    if 0 <= off <= self.size - 4:
                        table = (self.read_u32(off) & 0x1FFFFFFF) | (self.base & 0xE0000000)
                    break
            if table is None or table & 3:
                continue
            jump = self.offset_to_addr(offset)
            for i in range(MAX_ENTRIES):
                off = self.addr_to_offset(table) + i * 4
                if off < 0 or off + 4 > self.size:
                    break
                target = (self.read_u32(off) & 0x1FFFFFFF) | (self.base & 0xE0000000)
                if target & 1 or abs(target - jump) >= WINDOW or not self.base <= target < self.base + self.size - 1:
                    break
                targets.add(target)
        return targets

    def _inline_branch_table_targets(self):
        """Identify BRAF tables containing inline BRA/delay-slot pairs."""
        targets = set()
        for offset in range(0, self.size - 1, 2):
            if (self.read_u16(offset) & 0xF0FF) != 0x0023:
                continue
            base = offset + 4
            first = base
            while first + 3 < self.size and first < base + 12:
                if (self.read_u16(first) & 0xF000) == 0xA000:
                    break
                if self.read_u16(first) != 0x0009:
                    first = -1
                    break
                first += 4
            if first < 0 or first + 7 >= self.size:
                continue
            table = []
            pos = first
            while pos + 3 < self.size and len(table) < 64:
                if (self.read_u16(pos) & 0xF000) != 0xA000:
                    break
                table.append(self.offset_to_addr(pos))
                pos += 4
            if len(table) >= 2:
                targets.update(table)
                targets.update(self.offset_to_addr(p) for p in range(base, first, 4))
        return targets

    def _mova_targets(self):
        """Addresses produced by MOVA @(disp,PC),R0.

        SDK code reaches its cache and store-queue routines through a P1->P2
        trampoline: MOVA to get the address of the following code, OR in
        0xA0000000 to make it uncached, then JMP. The target is computed at
        runtime from a PC-relative displacement, so neither the literal-pool
        scan nor the branch scan sees it - the jump lands on an address with no
        entry point, gets skipped, and the routine's epilogue never runs. One
        of those leaked four bytes of stack per call.

        MOVA is also used to address data (jump tables, string literals). Those
        candidates are dropped by the emittable filter or, if they survive it,
        cost one switch case that nothing ever calls.
        """
        targets = set()
        for offset in range(0, self.size - 1, 2):
            opcode = self.read_u16(offset)
            if (opcode & 0xFF00) == 0xC700:      # MOVA @(disp,PC), R0
                pc = self.offset_to_addr(offset)
                targets.add((((pc + 4) & 0xFFFFFFFC) + (opcode & 0xFF) * 4))
        return targets

    def _emittable_addrs(self, start_addr, end_addr):
        """Addresses inside [start,end) that begin an emitted instruction.

        Walks the same way recompile_function does, so delay slots and the
        insides of literal pools are excluded.
        """
        out = set()
        offset = self.addr_to_offset(start_addr)
        end = self.addr_to_offset(end_addr)
        if offset < 0 or end > self.size:
            return out
        while offset < end - 1:
            out.add(self.offset_to_addr(offset))
            opcode = self.read_u16(offset)
            _, _, has_delay = self._flow(opcode, self.offset_to_addr(offset))
            offset += 4 if self._takes_delay_slot(offset, has_delay) else 2
        return out

    def _setjmp_like(self, addr):
        """A routine that saves its caller's context through r4 and returns 0:
        it stores r15 and PR there, makes no call or branch and never loads r15.
        Whatever the compiler or library, that is what setjmp has to do.

        Le code d'un autre programme n'est pas lisible d'ici : Jet Set Radio
        range son setjmp (0x8C013A68) dans un programme et l'appelle d'un
        autre. Non reconnu, chaque changement de tâche en créait une nouvelle,
        et la 65e n'avait plus de place. L'appelant donne ces adresses."""
        if not self.base <= addr < self.base + self.size:
            return addr in SETJMP_EXTERNES
        cache = self.__dict__.setdefault('_setjmp_cache', {})
        if addr not in cache:
            ok = sp = pr = zero = False
            off = self.addr_to_offset(addr)
            for k in range(96):
                o = off + 2 * k
                if not 0 <= o < self.size - 1:
                    break
                op = self.read_u16(o)
                n, m = (op >> 8) & 0xF, (op >> 4) & 0xF
                if op == 0x000B:
                    zero |= 0 <= o + 2 < self.size - 1 and self.read_u16(o + 2) == 0xE000
                    ok = sp and pr and zero
                    break
                if ((op & 0xF000) in (0xA000, 0xB000) or (op & 0xFF00) in (0x8900, 0x8B00, 0x8D00, 0x8F00)
                        or (op & 0xF0FF) in (0x400B, 0x402B, 0x0003, 0x0023) or op == 0x002B):
                    break
                if n == 15 and ((op & 0xF00F) in (0x6002, 0x6003, 0x6006, 0x000E) or (op & 0xF000) in (0x5000, 0xD000)):
                    break
                zero |= op == 0xE000
                sp |= n == 4 and m == 15 and ((op & 0xF00F) in (0x2002, 0x2006) or (op & 0xF000) == 0x1000)
                pr |= (op & 0xF0FF) == 0x002A or op == 0x4422
            cache[addr] = ok
        return cache[addr]

    def _jsr_literal_target(self, offset, rn):
        """The address a JSR @rn calls when rn was loaded from a literal just
        before and left alone since."""
        if self.runtime_pc_literals:
            return None
        for j in range(offset - 2, max(-2, offset - 22), -2):
            if j < 0:
                break
            prev = self.read_u16(j)
            if (prev & 0xF000) == 0xD000 and ((prev >> 8) & 0xF) == rn:
                lit = (self.offset_to_addr(j) & ~3) + 4 + (prev & 0xFF) * 4
                lo = self.addr_to_offset(lit)
                if not 0 <= lo < self.size - 3 or lit in self.runtime_literals():
                    return None
                t = self.read_u32(lo)
                return t | 0x80000000 if 0x0C000000 <= t < 0x0D000000 else t
            if ((prev & 0xF000) in (0xA000, 0xB000) or (prev & 0xFF00) in (0x8900, 0x8B00, 0x8D00, 0x8F00)
                    or prev == 0x000B):
                return None
            if ((prev >> 8) & 0xF) == rn and not ((prev & 0xF000) == 0x1000 or (prev & 0xF00F) in (0x2000, 0x2001, 0x2002)):
                return None
        return None

    # Ce qu'une fin de routine fait entre deux lectures de la pile.
    _EPILOGUE = staticmethod(lambda o: o == 0x0009 or (o & 0xFF00) == 0x7F00 or (o & 0xF0FF) in (0x60F6, 0xF0F9)
                             or (o & 0xFF0F) in (0x4F06, 0x4F07))

    def _popped_jump(self, func, offset, opcode):
        """Ce JMP @Rn part-il à une adresse dépilée d'une pile tout juste
        chargée de la mémoire ? C'est le retour chez la tâche de cette pile
        (Sonic Adventure, 0x8C0999DE ; voir sh4_call_frame.h)."""
        if not SP_LOADS or (opcode & 0xF0FF) != 0x402B:
            return False
        popped, found = 0x60F6 | (opcode & 0x0F00), False
        for j in range(offset - 2, max(self.addr_to_offset(func), offset - 80) - 2, -2):
            prev = self.read_u16(j)
            if ((prev & 0xFF00) == 0x5F00 or (prev & 0xFF0F) in (0x6F02, 0x6F06, 0x0F0E)) and (prev >> 4) & 0xF != 15:
                return found
            found = found or prev == popped
            if not self._EPILOGUE(prev):
                return False
        return False

    def call_statement(self, offset, opcode, target, call):
        """The C statement for a call. With --setjmp-sites a call to a
        setjmp-like routine becomes a native resume point: when the game later
        restores that context, the host jumps back here and the call is
        skipped, the guest registers already being what its longjmp loaded
        (pal-prototype/threads.c)."""
        if not SETJMP_SITES:
            return call
        if not isinstance(target, int):
            target = self._jsr_literal_target(offset, (opcode >> 8) & 0xF) if (opcode & 0xF0FF) == 0x400B else None
        if target is None or not self._setjmp_like(target):
            return call
        return f"if (!phantom_ctx_save(phantom_setjmp_slot(cpu))) {call} /* setjmp 0x{target:08X} */"

    def _flow(self, opcode, pc):
        """(saut ?, cible, case de retard ?) de cette instruction, sans son texte C.

        Ces trois réponses ne dépendent que de l'instruction, la cible étant
        comptée à partir de pc. Chaque parcours du programme refabriquait le
        texte C de toutes ses instructions pour ne lire que cela : une dizaine
        de parcours de 16 s pour Toy Story 2 (13/12/2026)."""
        known = _FLOW.get(opcode)
        if known is None:
            _, branch, target, delay = self._recompile_instruction(opcode, pc)
            relative = isinstance(target, int) and not isinstance(target, bool)
            known = _FLOW[opcode] = (branch, target - pc if relative else target, delay, relative)
        branch, target, delay, relative = known
        return branch, pc + target if relative else target, delay

    def recompile_instruction(self, opcode, pc, *, delay_slot=False):
        if getattr(self, '_identity_capture', None) is not None:
            self._identity_capture.read(pc, 2)
        result = self._recompile_instruction(opcode, pc, delay_slot=delay_slot)
        # FD traps before all floating instructions, including accesses to the
        # FPU system registers. The OS, rather than a host reset of FPSCR, owns
        # the lazy restore. A separately entered slot is an ordinary instruction.
        fpu = ((opcode & 0xF000) == 0xF000 and opcode != 0xFFFD) or (
            (opcode & 0xF0FF) in (0x005A, 0x006A, 0x405A, 0x406A,
                                    0x4052, 0x4062, 0x4056, 0x4066))
        if fpu:
            code, *rest = result
            check = (f"if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, "
                     f"0x{pc:08X}u{_code_reloc()}, {int(delay_slot)}); ")
            result = (check + code, *rest)
        # With --sp-loads, an instruction that loads the stack pointer - rather
        # than moving it by a frame - is counted. That is what tells a context
        # switch (a kernel or longjmp loading another stack) from a function
        # that only left its stack unbalanced.
        if SP_LOADS and (opcode & 0x0F00) == 0x0F00 and (
                (opcode & 0xF00F) in (0x6002, 0x6003, 0x6006, 0x000E) or (opcode & 0xF000) in (0x5000, 0xD000)):
            if (opcode & 0xF00F) != 0x6003 or ((opcode >> 4) & 0xF) != 15:
                code, *rest = result
                result = (code + " sh4_sp_loads++;", *rest)
        return result

    def _recompile_instruction(self, opcode, pc, *, delay_slot=False):
        """
        Translate a single SH-4 instruction to C code.
        Returns (c_code, is_branch, branch_target, is_delay_slot_insn).
        """
        n = (opcode >> 8) & 0xF
        m = (opcode >> 4) & 0xF
        d = opcode & 0xF
        i = opcode & 0xFF
        d8 = opcode & 0xFF
        d12 = opcode & 0xFFF
        fpu_site = f"0x{pc:08X}u{_code_reloc()}, {int(delay_slot)}"

        # ---- LDTLB ----
        if opcode == 0x0038:
            return "sh4_ldtlb(cpu);", False, None, False

        # ---- NOP ----
        if opcode == 0x0009:
            return "/* nop */", False, None, False

        # ---- RTS ----
        if opcode == 0x000B:
            return "/* rts - return after delay slot */", True, "rts", True

        # ---- RTE ----
        if opcode == 0x002B:
            if IRQ_ON_SR:
                # RTE can switch the register bank back. It does not take
                # what it unmasks there and then (see sh4_sr_restored): taken
                # inside the RTE, an interrupt replaced the SPC it was about to
                # return to, and at the end of a thread switch it ran on the
                # old thread's host stack.
                return ("/* rte */\n    { uint32_t old_sr = cpu->sr; cpu->pc = cpu->spc; cpu->sr = cpu->ssr; "
                        "sh4_sr_restored(cpu, old_sr); }"), True, "rte", True
            return "/* rte */\n    cpu->pc = cpu->spc; cpu->sr = cpu->ssr;", True, "rte", True

        # ---- CLRT ----
        if opcode == 0x0008:
            return "cpu->sr &= ~SR_T;", False, None, False

        # ---- SETT ----
        if opcode == 0x0018:
            return "cpu->sr |= SR_T;", False, None, False

        # ---- CLRMAC ----
        if opcode == 0x0028:
            return "cpu->mach = 0; cpu->macl = 0;", False, None, False

        # ---- MOV Rm, Rn ----
        if (opcode & 0xF00F) == 0x6003:
            return f"cpu->r[{n}] = cpu->r[{m}];", False, None, False

        # ---- MOV #imm, Rn ----
        if (opcode & 0xF000) == 0xE000:
            imm = sext8(i)
            if imm >= 0:
                return f"cpu->r[{n}] = 0x{imm:X}u;", False, None, False
            else:
                return f"cpu->r[{n}] = 0x{imm & 0xFFFFFFFF:08X}u; /* {imm} */", False, None, False

        # ---- MOV.L @(disp,PC), Rn ----
        if (opcode & 0xF000) == 0xD000:
            disp = d8 * 4
            addr = (pc & 0xFFFFFFFC) + 4 + disp
            # Read the literal from the binary
            off = self.addr_to_offset(addr)
            if not self.runtime_pc_literals and 0 <= off < self.size - 3 and addr not in self.runtime_literals():
                val = self.read_u32(off)
                # A compiler loads 0 with MOV #0, never from a literal pool, so
                # a zero slot is one the program fills while it runs. Crazy
                # Taxi's boot stub is position-independent and patches its own
                # pool through MOVA, leaving no pointer to the slot for
                # runtime_literals() to find: folded, its final jump went to 0.
                if not (RUNTIME_LITERALS and val == 0):
                    if getattr(self, '_identity_capture', None) is not None:
                        self._identity_capture.read(addr, 4)
                    return f"cpu->r[{n}] = 0x{val:08X}u; /* @0x{addr:08X} */", False, None, False
            return f"cpu->r[{n}] = sh4_read32(cpu, 0x{addr:08X}u{RELOC_TEXT if RELOCATABLE else ''}); /* PC-rel */", False, None, False

        # ---- MOV.W @(disp,PC), Rn ----
        if (opcode & 0xF000) == 0x9000:
            disp = d8 * 2
            addr = pc + 4 + disp
            off = self.addr_to_offset(addr)
            if not self.runtime_pc_literals and 0 <= off < self.size - 1 and (addr & ~3) not in self.runtime_literals():
                val = struct.unpack_from('<H', self.data, off)[0]
                sval = val if val < 0x8000 else val - 0x10000
                if getattr(self, '_identity_capture', None) is not None:
                    self._identity_capture.read(addr, 2)
                return f"cpu->r[{n}] = (int32_t)(int16_t)0x{val:04X}u; /* {sval} @0x{addr:08X} */", False, None, False
            return f"cpu->r[{n}] = (int32_t)(int16_t)sh4_read16(cpu, 0x{addr:08X}u{RELOC_TEXT if RELOCATABLE else ''});", False, None, False

        # ---- MOV.L Rm, @-Rn ---- (0010nnnnmmmm0110)
        if (opcode & 0xF00F) == 0x2006:
            return f"{{ uint32_t addr = cpu->r[{n}] - 4; sh4_write32(cpu, addr, cpu->r[{m}]); cpu->r[{n}] = addr; }}", False, None, False

        # ---- MOV.L @Rm, Rn ----
        if (opcode & 0xF00F) == 0x6002:
            return f"cpu->r[{n}] = sh4_read32(cpu, cpu->r[{m}]);", False, None, False

        # ---- MOV.L @Rm+, Rn ----
        if (opcode & 0xF00F) == 0x6006:
            # With n == m the loaded value wins: the SH-4 skips the increment.
            if n == m:
                return f"cpu->r[{n}] = sh4_read32(cpu, cpu->r[{m}]);", False, None, False
            return f"cpu->r[{n}] = sh4_read32(cpu, cpu->r[{m}]); cpu->r[{m}] += 4;", False, None, False

        # ---- MOV.L Rm, @(disp,Rn) ----
        if (opcode & 0xF000) == 0x1000:
            disp = d * 4
            return f"sh4_write32(cpu, cpu->r[{n}] + {disp}, cpu->r[{m}]);", False, None, False

        # ---- MOV.L @(disp,Rm), Rn ----
        if (opcode & 0xF000) == 0x5000:
            disp = d * 4
            return f"cpu->r[{n}] = sh4_read32(cpu, cpu->r[{m}] + {disp});", False, None, False

        # ---- MOV.B Rm, @Rn ----
        if (opcode & 0xF00F) == 0x2000:
            return f"sh4_write8(cpu, cpu->r[{n}], (uint8_t)cpu->r[{m}]);", False, None, False

        # ---- MOV.B @Rm, Rn (sign extend) ----
        if (opcode & 0xF00F) == 0x6000:
            return f"cpu->r[{n}] = (int32_t)(int8_t)sh4_read8(cpu, cpu->r[{m}]);", False, None, False

        # ---- MOV.W Rm, @Rn ----
        if (opcode & 0xF00F) == 0x2001:
            return f"sh4_write16(cpu, cpu->r[{n}], (uint16_t)cpu->r[{m}]);", False, None, False

        # ---- MOV.W @Rm, Rn (sign extend) ----
        if (opcode & 0xF00F) == 0x6001:
            return f"cpu->r[{n}] = (int32_t)(int16_t)sh4_read16(cpu, cpu->r[{m}]);", False, None, False

        # ---- MOV.B @Rm+, Rn ----
        if (opcode & 0xF00F) == 0x6004:
            if n == m:
                return f"cpu->r[{n}] = (int32_t)(int8_t)sh4_read8(cpu, cpu->r[{m}]); /* r{n}==r{m} */", False, None, False
            return f"cpu->r[{n}] = (int32_t)(int8_t)sh4_read8(cpu, cpu->r[{m}]); cpu->r[{m}] += 1;", False, None, False

        # ---- MOV.W @Rm+, Rn ----
        if (opcode & 0xF00F) == 0x6005:
            if n == m:
                return f"cpu->r[{n}] = (int32_t)(int16_t)sh4_read16(cpu, cpu->r[{m}]);", False, None, False
            return f"cpu->r[{n}] = (int32_t)(int16_t)sh4_read16(cpu, cpu->r[{m}]); cpu->r[{m}] += 2;", False, None, False

        # ---- MOV.B Rm, @-Rn ----
        if (opcode & 0xF00F) == 0x2004:
            return f"{{ uint32_t addr = cpu->r[{n}] - 1; sh4_write8(cpu, addr, (uint8_t)cpu->r[{m}]); cpu->r[{n}] = addr; }}", False, None, False

        # ---- MOV.W Rm, @-Rn ----
        if (opcode & 0xF00F) == 0x2005:
            return f"{{ uint32_t addr = cpu->r[{n}] - 2; sh4_write16(cpu, addr, (uint16_t)cpu->r[{m}]); cpu->r[{n}] = addr; }}", False, None, False

        # ---- MOV.B R0, @(disp,Rn) ----
        if (opcode & 0xFF00) == 0x8000:
            disp = opcode & 0xF
            rn = (opcode >> 4) & 0xF
            return f"sh4_write8(cpu, cpu->r[{rn}] + {disp}, (uint8_t)cpu->r[0]);", False, None, False

        # ---- MOV.W R0, @(disp,Rn) ----
        if (opcode & 0xFF00) == 0x8100:
            disp = (opcode & 0xF) * 2
            rn = (opcode >> 4) & 0xF
            return f"sh4_write16(cpu, cpu->r[{rn}] + {disp}, (uint16_t)cpu->r[0]);", False, None, False

        # ---- MOV.B @(disp,Rm), R0 ----
        if (opcode & 0xFF00) == 0x8400:
            disp = opcode & 0xF
            rm = (opcode >> 4) & 0xF
            return f"cpu->r[0] = (int32_t)(int8_t)sh4_read8(cpu, cpu->r[{rm}] + {disp});", False, None, False

        # ---- MOV.W @(disp,Rm), R0 ----
        if (opcode & 0xFF00) == 0x8500:
            disp = (opcode & 0xF) * 2
            rm = (opcode >> 4) & 0xF
            return f"cpu->r[0] = (int32_t)(int16_t)sh4_read16(cpu, cpu->r[{rm}] + {disp});", False, None, False

        # ---- MOV.B/W/L @(R0,Rm), Rn ----
        if (opcode & 0xF00F) == 0x000C:
            return f"cpu->r[{n}] = (int32_t)(int8_t)sh4_read8(cpu, cpu->r[0] + cpu->r[{m}]);", False, None, False
        if (opcode & 0xF00F) == 0x000D:
            return f"cpu->r[{n}] = (int32_t)(int16_t)sh4_read16(cpu, cpu->r[0] + cpu->r[{m}]);", False, None, False
        if (opcode & 0xF00F) == 0x000E:
            return f"cpu->r[{n}] = sh4_read32(cpu, cpu->r[0] + cpu->r[{m}]);", False, None, False

        # ---- MOV.B/W/L Rm, @(R0,Rn) ----
        if (opcode & 0xF00F) == 0x0004:
            return f"sh4_write8(cpu, cpu->r[0] + cpu->r[{n}], (uint8_t)cpu->r[{m}]);", False, None, False
        if (opcode & 0xF00F) == 0x0005:
            return f"sh4_write16(cpu, cpu->r[0] + cpu->r[{n}], (uint16_t)cpu->r[{m}]);", False, None, False
        if (opcode & 0xF00F) == 0x0006:
            return f"sh4_write32(cpu, cpu->r[0] + cpu->r[{n}], cpu->r[{m}]);", False, None, False

        # ---- MOV.L Rm, @Rn ---- (0010nnnnmmmm0010)
        if (opcode & 0xF00F) == 0x2002:
            return f"sh4_write32(cpu, cpu->r[{n}], cpu->r[{m}]);", False, None, False

        # ---- MOV.L @Rm, Rn ---- (0110nnnnmmmm0010) - already handled

        # ---- MOVA @(disp,PC), R0 ----
        if (opcode & 0xFF00) == 0xC700:
            disp = d8 * 4
            addr = (pc & 0xFFFFFFFC) + 4 + disp
            return f"cpu->r[0] = 0x{addr:08X}u{RELOC_TEXT if RELOCATABLE else ''}; /* mova */", False, None, False

        # ---- MOVT Rn ----
        if (opcode & 0xF0FF) == 0x0029:
            return f"cpu->r[{n}] = (cpu->sr & SR_T) ? 1 : 0;", False, None, False

        # ---- ADD Rm, Rn ----
        if (opcode & 0xF00F) == 0x300C:
            return f"cpu->r[{n}] += cpu->r[{m}];", False, None, False

        # ---- ADD #imm, Rn ----
        if (opcode & 0xF000) == 0x7000:
            imm = sext8(i)
            if imm >= 0:
                return f"cpu->r[{n}] += {imm};", False, None, False
            else:
                return f"cpu->r[{n}] += (int32_t){imm};", False, None, False

        # ---- SUB Rm, Rn ----
        if (opcode & 0xF00F) == 0x3008:
            return f"cpu->r[{n}] -= cpu->r[{m}];", False, None, False

        # ---- CMP/EQ Rm, Rn ----
        if (opcode & 0xF00F) == 0x3000:
            return f"sh4_set_t(cpu, cpu->r[{n}] == cpu->r[{m}]);", False, None, False

        # ---- CMP/EQ #imm, R0 ----
        if (opcode & 0xFF00) == 0x8800:
            imm = sext8(i)
            return f"sh4_set_t(cpu, (int32_t)cpu->r[0] == {imm});", False, None, False

        # ---- CMP/GT Rm, Rn ----
        if (opcode & 0xF00F) == 0x3007:
            return f"sh4_set_t(cpu, (int32_t)cpu->r[{n}] > (int32_t)cpu->r[{m}]);", False, None, False

        # ---- CMP/GE Rm, Rn ----
        if (opcode & 0xF00F) == 0x3003:
            return f"sh4_set_t(cpu, (int32_t)cpu->r[{n}] >= (int32_t)cpu->r[{m}]);", False, None, False

        # ---- CMP/HI Rm, Rn (unsigned >) ----
        if (opcode & 0xF00F) == 0x3006:
            return f"sh4_set_t(cpu, cpu->r[{n}] > cpu->r[{m}]);", False, None, False

        # ---- CMP/HS Rm, Rn (unsigned >=) ----
        if (opcode & 0xF00F) == 0x3002:
            return f"sh4_set_t(cpu, cpu->r[{n}] >= cpu->r[{m}]);", False, None, False

        # ---- CMP/PL Rn (> 0) ----
        if (opcode & 0xF0FF) == 0x4015:
            return f"sh4_set_t(cpu, (int32_t)cpu->r[{n}] > 0);", False, None, False

        # ---- CMP/PZ Rn (>= 0) ----
        if (opcode & 0xF0FF) == 0x4011:
            return f"sh4_set_t(cpu, (int32_t)cpu->r[{n}] >= 0);", False, None, False

        # ---- TST Rm, Rn ----
        if (opcode & 0xF00F) == 0x2008:
            return f"sh4_set_t(cpu, (cpu->r[{n}] & cpu->r[{m}]) == 0);", False, None, False

        # ---- TST #imm, R0 ----
        if (opcode & 0xFF00) == 0xC800:
            return f"sh4_set_t(cpu, (cpu->r[0] & 0x{i:02X}u) == 0);", False, None, False

        # ---- AND Rm, Rn ----
        if (opcode & 0xF00F) == 0x2009:
            return f"cpu->r[{n}] &= cpu->r[{m}];", False, None, False

        # ---- AND #imm, R0 ----
        if (opcode & 0xFF00) == 0xC900:
            return f"cpu->r[0] &= 0x{i:02X}u;", False, None, False

        # ---- OR Rm, Rn ----
        if (opcode & 0xF00F) == 0x200B:
            return f"cpu->r[{n}] |= cpu->r[{m}];", False, None, False

        # ---- OR #imm, R0 ----
        if (opcode & 0xFF00) == 0xCB00:
            return f"cpu->r[0] |= 0x{i:02X}u;", False, None, False

        # ---- XOR Rm, Rn ----
        if (opcode & 0xF00F) == 0x200A:
            return f"cpu->r[{n}] ^= cpu->r[{m}];", False, None, False

        # ---- NOT Rm, Rn ----
        if (opcode & 0xF00F) == 0x6007:
            return f"cpu->r[{n}] = ~cpu->r[{m}];", False, None, False

        # ---- NEG Rm, Rn ----
        if (opcode & 0xF00F) == 0x600B:
            return f"cpu->r[{n}] = (uint32_t)(-(int32_t)cpu->r[{m}]);", False, None, False

        # ---- Shift operations ----
        if (opcode & 0xF0FF) == 0x4000:  # SHLL
            return f"sh4_set_t(cpu, (cpu->r[{n}] >> 31) & 1); cpu->r[{n}] <<= 1;", False, None, False
        if (opcode & 0xF0FF) == 0x4001:  # SHLR
            return f"sh4_set_t(cpu, cpu->r[{n}] & 1); cpu->r[{n}] >>= 1;", False, None, False
        if (opcode & 0xF0FF) == 0x4008:  # SHLL2
            return f"cpu->r[{n}] <<= 2;", False, None, False
        if (opcode & 0xF0FF) == 0x4009:  # SHLR2
            return f"cpu->r[{n}] >>= 2;", False, None, False
        if (opcode & 0xF0FF) == 0x4018:  # SHLL8
            return f"cpu->r[{n}] <<= 8;", False, None, False
        if (opcode & 0xF0FF) == 0x4019:  # SHLR8
            return f"cpu->r[{n}] >>= 8;", False, None, False
        if (opcode & 0xF0FF) == 0x4028:  # SHLL16
            return f"cpu->r[{n}] <<= 16;", False, None, False
        if (opcode & 0xF0FF) == 0x4029:  # SHLR16
            return f"cpu->r[{n}] >>= 16;", False, None, False
        if (opcode & 0xF0FF) == 0x4020:  # SHAL
            return f"sh4_set_t(cpu, (cpu->r[{n}] >> 31) & 1); cpu->r[{n}] <<= 1;", False, None, False
        if (opcode & 0xF0FF) == 0x4021:  # SHAR
            return f"sh4_set_t(cpu, cpu->r[{n}] & 1); cpu->r[{n}] = (uint32_t)((int32_t)cpu->r[{n}] >> 1);", False, None, False

        # ---- SHAD Rm, Rn ----
        if (opcode & 0xF00F) == 0x400C:
            return (f"{{\n"
                    f"        int32_t shift = (int32_t)cpu->r[{m}];\n"
                    f"        if (shift >= 0) cpu->r[{n}] <<= (shift & 31);\n"
                    f"        else if ((uint32_t)shift & 31u) cpu->r[{n}] = (uint32_t)((int32_t)cpu->r[{n}] >> ((0u - (uint32_t)shift) & 31u));\n"
                    f"        else cpu->r[{n}] = ((int32_t)cpu->r[{n}] < 0) ? 0xFFFFFFFFu : 0;\n"
                    f"    }}"), False, None, False

        # ---- SHLD Rm, Rn ----
        if (opcode & 0xF00F) == 0x400D:
            return (f"{{\n"
                    f"        int32_t shift = (int32_t)cpu->r[{m}];\n"
                    f"        if (shift >= 0) cpu->r[{n}] <<= (shift & 31);\n"
                    f"        else if ((uint32_t)shift & 31u) cpu->r[{n}] >>= ((0u - (uint32_t)shift) & 31u);\n"
                    f"        else cpu->r[{n}] = 0;\n"
                    f"    }}"), False, None, False

        # ---- EXTS/EXTU ----
        if (opcode & 0xF00F) == 0x600E:  # EXTS.B
            return f"cpu->r[{n}] = (uint32_t)(int32_t)(int8_t)(uint8_t)cpu->r[{m}];", False, None, False
        if (opcode & 0xF00F) == 0x600F:  # EXTS.W
            return f"cpu->r[{n}] = (uint32_t)(int32_t)(int16_t)(uint16_t)cpu->r[{m}];", False, None, False
        if (opcode & 0xF00F) == 0x600C:  # EXTU.B
            return f"cpu->r[{n}] = cpu->r[{m}] & 0xFF;", False, None, False
        if (opcode & 0xF00F) == 0x600D:  # EXTU.W
            return f"cpu->r[{n}] = cpu->r[{m}] & 0xFFFF;", False, None, False

        # ---- SWAP ----
        if (opcode & 0xF00F) == 0x6008:  # SWAP.B
            return f"cpu->r[{n}] = (cpu->r[{m}] & 0xFFFF0000u) | ((cpu->r[{m}] & 0xFF) << 8) | ((cpu->r[{m}] >> 8) & 0xFF);", False, None, False
        if (opcode & 0xF00F) == 0x6009:  # SWAP.W
            return f"cpu->r[{n}] = (cpu->r[{m}] << 16) | (cpu->r[{m}] >> 16);", False, None, False

        # ---- Multiply ----
        if (opcode & 0xF00F) == 0x200E:  # MULU.W
            return f"cpu->macl = (uint32_t)(uint16_t)cpu->r[{n}] * (uint32_t)(uint16_t)cpu->r[{m}];", False, None, False
        if (opcode & 0xF00F) == 0x200F:  # MULS.W
            return f"cpu->macl = (uint32_t)((int32_t)(int16_t)cpu->r[{n}] * (int32_t)(int16_t)cpu->r[{m}]);", False, None, False
        if (opcode & 0xF00F) == 0x0007:  # MUL.L
            return f"cpu->macl = cpu->r[{n}] * cpu->r[{m}];", False, None, False
        if (opcode & 0xF00F) == 0x3005:  # DMULU.L
            return (f"{{ uint64_t result = (uint64_t)cpu->r[{n}] * (uint64_t)cpu->r[{m}];\n"
                    f"    cpu->macl = (uint32_t)result; cpu->mach = (uint32_t)(result >> 32); }}")  , False, None, False
        if (opcode & 0xF00F) == 0x300D:  # DMULS.L
            return (f"{{ int64_t result = (int64_t)(int32_t)cpu->r[{n}] * (int64_t)(int32_t)cpu->r[{m}];\n"
                    f"    cpu->macl = (uint32_t)result; cpu->mach = (uint32_t)(result >> 32); }}"), False, None, False

        # ---- STS/LDS (system registers) ----
        if (opcode & 0xF0FF) == 0x001A:  # STS MACL, Rn
            return f"cpu->r[{n}] = cpu->macl;", False, None, False
        if (opcode & 0xF0FF) == 0x000A:  # STS MACH, Rn
            return f"cpu->r[{n}] = cpu->mach;", False, None, False
        if (opcode & 0xF0FF) == 0x002A:  # STS PR, Rn
            return f"cpu->r[{n}] = cpu->pr;", False, None, False
        if (opcode & 0xF0FF) == 0x005A:  # STS FPUL, Rn
            return f"cpu->r[{n}] = cpu->fpul;", False, None, False
        if (opcode & 0xF0FF) == 0x006A:  # STS FPSCR, Rn
            return f"cpu->r[{n}] = cpu->fpscr;", False, None, False

        if (opcode & 0xF0FF) == 0x402A:  # LDS Rm, PR
            return f"cpu->pr = cpu->r[{n}];", False, None, False
        if (opcode & 0xF0FF) == 0x401A:  # LDS Rm, MACL
            return f"cpu->macl = cpu->r[{n}];", False, None, False
        if (opcode & 0xF0FF) == 0x400A:  # LDS Rm, MACH
            return f"cpu->mach = cpu->r[{n}];", False, None, False
        if (opcode & 0xF0FF) == 0x405A:  # LDS Rm, FPUL
            return f"cpu->fpul = cpu->r[{n}];", False, None, False
        if (opcode & 0xF0FF) == 0x406A:  # LDS Rm, FPSCR
            return f"sh4_set_fpscr(cpu, cpu->r[{n}]);", False, None, False

        # ---- STS.L/LDS.L (push/pop system registers) ----
        if (opcode & 0xF0FF) == 0x4022:  # STS.L PR, @-Rn
            return f"{{ uint32_t address = cpu->r[{n}] - 4u; sh4_write32(cpu, address, cpu->pr); cpu->r[{n}] = address; }}", False, None, False
        if (opcode & 0xF0FF) == 0x4026:  # LDS.L @Rm+, PR
            return f"cpu->pr = sh4_read32(cpu, cpu->r[{n}]); cpu->r[{n}] += 4;", False, None, False
        if (opcode & 0xF0FF) == 0x4012:  # STS.L MACL, @-Rn
            return f"{{ uint32_t address = cpu->r[{n}] - 4u; sh4_write32(cpu, address, cpu->macl); cpu->r[{n}] = address; }}", False, None, False
        if (opcode & 0xF0FF) == 0x4016:  # LDS.L @Rm+, MACL
            return f"cpu->macl = sh4_read32(cpu, cpu->r[{n}]); cpu->r[{n}] += 4;", False, None, False
        if (opcode & 0xF0FF) == 0x4002:  # STS.L MACH, @-Rn
            return f"{{ uint32_t address = cpu->r[{n}] - 4u; sh4_write32(cpu, address, cpu->mach); cpu->r[{n}] = address; }}", False, None, False
        if (opcode & 0xF0FF) == 0x4006:  # LDS.L @Rm+, MACH
            return f"cpu->mach = sh4_read32(cpu, cpu->r[{n}]); cpu->r[{n}] += 4;", False, None, False
        if (opcode & 0xF0FF) == 0x4052:  # STS.L FPUL, @-Rn
            return f"sh4_fpu_store_sys_at(cpu, {n}, 0, {fpu_site});", False, None, False
        if (opcode & 0xF0FF) == 0x4056:  # LDS.L @Rm+, FPUL
            return f"sh4_fpu_load_sys_at(cpu, {n}, 0, {fpu_site});", False, None, False
        if (opcode & 0xF0FF) == 0x4062:  # STS.L FPSCR, @-Rn
            return f"sh4_fpu_store_sys_at(cpu, {n}, 1, {fpu_site});", False, None, False
        if (opcode & 0xF0FF) == 0x4066:  # LDS.L @Rm+, FPSCR
            return f"sh4_fpu_load_sys_at(cpu, {n}, 1, {fpu_site});", False, None, False

        # ---- STC/LDC (control registers) ----
        if (opcode & 0xF0FF) == 0x0002:  # STC SR, Rn
            return f"cpu->r[{n}] = cpu->sr;", False, None, False
        if (opcode & 0xF0FF) == 0x0012:  # STC GBR, Rn
            return f"cpu->r[{n}] = cpu->gbr;", False, None, False
        if (opcode & 0xF0FF) == 0x0022:  # STC VBR, Rn
            return f"cpu->r[{n}] = cpu->vbr;", False, None, False
        if (opcode & 0xF0FF) == 0x400E:  # LDC Rm, SR
            if IRQ_ON_SR:
                # An interrupt that became deliverable is taken here, as on the
                # SH-4: a critical section that only unmasks for a few
                # instructions has no memory access for the usual poll to see.
                return (f"{{ uint32_t old_sr = cpu->sr; cpu->sr = cpu->r[{n}]; "
                        f"sh4_sr_written(cpu, old_sr); }}"), False, None, False
            return f"cpu->sr = cpu->r[{n}];", False, None, False
        if (opcode & 0xF0FF) == 0x401E:  # LDC Rm, GBR
            return f"cpu->gbr = cpu->r[{n}];", False, None, False
        if (opcode & 0xF0FF) == 0x402E:  # LDC Rm, VBR
            return f"cpu->vbr = cpu->r[{n}];", False, None, False

        # The rest of the privileged control registers. Thread switches and
        # hand-built exception frames use them; left out, a STC.L that should
        # push became a no-op and every call drifted the stack by four bytes
        # until saved registers were popped as zeros (Grandia II).
        ctl = {0x3: 'ssr', 0x4: 'spc'}
        sub = (opcode >> 4) & 0xF
        if (opcode & 0xF0FF) == 0x00FA:  # STC DBR, Rn
            return f"cpu->r[{n}] = cpu->dbr;", False, None, False
        if (opcode & 0xF0FF) == 0x40FA:  # LDC Rm, DBR
            return f"cpu->dbr = cpu->r[{n}];", False, None, False
        if (opcode & 0xF00F) == 0x0002 and sub in ctl:  # STC SSR/SPC, Rn
            return f"cpu->r[{n}] = cpu->{ctl[sub]};", False, None, False
        if (opcode & 0xF0FF) == 0x003A:  # STC SGR, Rn
            return f"cpu->r[{n}] = cpu->sgr;", False, None, False
        if (opcode & 0xF08F) == 0x0082:  # STC Rm_BANK, Rn
            return f"cpu->r[{n}] = cpu->r_bank[{sub & 7}];", False, None, False
        if (opcode & 0xF00F) == 0x400E and sub in ctl:  # LDC Rm, SSR/SPC
            return f"cpu->{ctl[sub]} = cpu->r[{n}];", False, None, False
        if (opcode & 0xF08F) == 0x408E:  # LDC Rm, Rn_BANK
            return f"cpu->r_bank[{sub & 7}] = cpu->r[{n}];", False, None, False
        stl = {0x0: 'sr', 0x1: 'gbr', 0x2: 'vbr', 0x3: 'ssr', 0x4: 'spc'}
        if (opcode & 0xF00F) == 0x4003 and sub in stl:  # STC.L SR/GBR/VBR/SSR/SPC, @-Rn
            return (f"{{ uint32_t address = cpu->r[{n}] - 4u; sh4_write32(cpu, address, cpu->{stl[sub]}); cpu->r[{n}] = address; }}",
                    False, None, False)
        if (opcode & 0xF0FF) == 0x4032:  # STC.L SGR, @-Rn
            return f"{{ uint32_t address = cpu->r[{n}] - 4u; sh4_write32(cpu, address, cpu->sgr); cpu->r[{n}] = address; }}", False, None, False
        if (opcode & 0xF0FF) == 0x40F2:  # STC.L DBR, @-Rn
            return f"{{ uint32_t address = cpu->r[{n}] - 4u; sh4_write32(cpu, address, cpu->dbr); cpu->r[{n}] = address; }}", False, None, False
        if (opcode & 0xF08F) == 0x4083:  # STC.L Rm_BANK, @-Rn
            return (f"{{ uint32_t address = cpu->r[{n}] - 4u; sh4_write32(cpu, address, cpu->r_bank[{sub & 7}]); cpu->r[{n}] = address; }}",
                    False, None, False)
        if (opcode & 0xF0FF) == 0x4007:  # LDC.L @Rm+, SR
            if IRQ_ON_SR:
                return (f"{{ uint32_t old_sr = cpu->sr; cpu->sr = sh4_read32(cpu, cpu->r[{n}]); "
                        f"cpu->r[{n}] += 4; sh4_sr_written(cpu, old_sr); }}"), False, None, False
            return f"cpu->sr = sh4_read32(cpu, cpu->r[{n}]); cpu->r[{n}] += 4;", False, None, False
        if (opcode & 0xF00F) == 0x4007 and sub in stl:  # LDC.L @Rm+, GBR/VBR/SSR/SPC
            return (f"cpu->{stl[sub]} = sh4_read32(cpu, cpu->r[{n}]); cpu->r[{n}] += 4;",
                    False, None, False)
        if (opcode & 0xF0FF) == 0x40F6:  # LDC.L @Rm+, DBR
            return f"cpu->dbr = sh4_read32(cpu, cpu->r[{n}]); cpu->r[{n}] += 4;", False, None, False
        if (opcode & 0xF08F) == 0x4087:  # LDC.L @Rm+, Rn_BANK
            return (f"cpu->r_bank[{sub & 7}] = sh4_read32(cpu, cpu->r[{n}]); cpu->r[{n}] += 4;",
                    False, None, False)
        if (opcode & 0xF0FF) == 0x00C3:  # MOVCA.L R0, @Rn
            return f"sh4_write32(cpu, cpu->r[{n}], cpu->r[0]);", False, None, False

        # ---- DT Rn (decrement and test) ----
        if (opcode & 0xF0FF) == 0x4010:
            return f"cpu->r[{n}]--; sh4_set_t(cpu, cpu->r[{n}] == 0);", False, None, False

        # ---- Branch instructions ----

        # BRA
        if (opcode & 0xF000) == 0xA000:
            disp = sext12(d12) * 2
            target = pc + 4 + disp
            return f"/* bra 0x{target:08X} */", True, target, True

        # BSR
        if (opcode & 0xF000) == 0xB000:
            disp = sext12(d12) * 2
            target = pc + 4 + disp
            return f"cpu->pr = 0x{pc + 4:08X}u{_code_reloc()}; /* bsr 0x{target:08X} */", True, target, True

        # BT
        if (opcode & 0xFF00) == 0x8900:
            disp = sext8(d8) * 2
            target = pc + 4 + disp
            return f"/* bt 0x{target:08X} */", True, target, False

        # BF
        if (opcode & 0xFF00) == 0x8B00:
            disp = sext8(d8) * 2
            target = pc + 4 + disp
            return f"/* bf 0x{target:08X} */", True, target, False

        # BT/S
        if (opcode & 0xFF00) == 0x8D00:
            disp = sext8(d8) * 2
            target = pc + 4 + disp
            return f"/* bt/s 0x{target:08X} */", True, target, True

        # BF/S
        if (opcode & 0xFF00) == 0x8F00:
            disp = sext8(d8) * 2
            target = pc + 4 + disp
            return f"/* bf/s 0x{target:08X} */", True, target, True

        # JMP @Rm
        if (opcode & 0xF0FF) == 0x402B:
            return f"cpu->pc = cpu->r[{n}]; /* jmp @r{n} */", True, "indirect", True

        # JSR @Rm
        if (opcode & 0xF0FF) == 0x400B:
            return f"cpu->pr = 0x{pc + 4:08X}u{_code_reloc()}; cpu->pc = cpu->r[{n}]; /* jsr @r{n} */", True, "indirect", True

        # BRAF Rm
        if (opcode & 0xF0FF) == 0x0023:
            return f"cpu->pc = 0x{pc + 4:08X}u{_code_reloc()} + cpu->r[{n}]; /* braf r{n} */", True, "indirect", True

        # BSRF Rm
        if (opcode & 0xF0FF) == 0x0003:
            return f"cpu->pr = 0x{pc + 4:08X}u{_code_reloc()}; cpu->pc = 0x{pc + 4:08X}u{_code_reloc()} + cpu->r[{n}]; /* bsrf r{n} */", True, "indirect", True

        # ---- Floating point ----

        if (opcode & 0xF00F) == 0xF00C:  # FMOV
            return f"sh4_fmov_reg(cpu, {n}, {m});", False, None, False
        if (opcode & 0xF00F) == 0xF008:  # FMOV.S @Rm, FRn
            return f"sh4_fmov_load_at(cpu, {n}, cpu->r[{m}], {fpu_site});", False, None, False
        if (opcode & 0xF00F) == 0xF00A:  # FMOV.S FRm, @Rn
            return f"sh4_fmov_store_at(cpu, {m}, cpu->r[{n}], {fpu_site});", False, None, False
        if (opcode & 0xF00F) == 0xF009:  # FMOV.S @Rm+, FRn
            return f"sh4_fmov_load_inc_at(cpu, {n}, {m}, {fpu_site});", False, None, False
        if (opcode & 0xF00F) == 0xF00B:  # FMOV.S FRm, @-Rn
            return f"sh4_fmov_store_dec_at(cpu, {m}, {n}, {fpu_site});", False, None, False
        if (opcode & 0xF00F) == 0xF006:  # FMOV.S @(R0,Rm), FRn
            return f"sh4_fmov_load_at(cpu, {n}, cpu->r[0] + cpu->r[{m}], {fpu_site});", False, None, False
        if (opcode & 0xF00F) == 0xF007:  # FMOV.S FRm, @(R0,Rn)
            return f"sh4_fmov_store_at(cpu, {m}, cpu->r[0] + cpu->r[{n}], {fpu_site});", False, None, False

        # Même codage en simple et en double : FPSCR.PR, lu à l'exécution,
        # choisit (voir sh4_dr dans recompiler/sh4_cpu.h). En double, les
        # registres sont les paires DRn = FR(n & 14) : FR(n | 1).
        dn, dm = n & 14, m & 14

        def selon_pr(simple, double):
            return f"if (SH4_PR(cpu)) {{ {double} }} else {{ {simple} }}"

        if (opcode & 0xF00F) == 0xF000:  # FADD
            return selon_pr(f"cpu->fr[{n}] += cpu->fr[{m}];",
                            f"sh4_set_dr(cpu, {dn}, sh4_dr(cpu, {dn}) + sh4_dr(cpu, {dm}));"), False, None, False
        if (opcode & 0xF00F) == 0xF001:  # FSUB
            return selon_pr(f"cpu->fr[{n}] -= cpu->fr[{m}];",
                            f"sh4_set_dr(cpu, {dn}, sh4_dr(cpu, {dn}) - sh4_dr(cpu, {dm}));"), False, None, False
        if (opcode & 0xF00F) == 0xF002:  # FMUL
            return selon_pr(f"cpu->fr[{n}] *= cpu->fr[{m}];",
                            f"sh4_set_dr(cpu, {dn}, sh4_dr(cpu, {dn}) * sh4_dr(cpu, {dm}));"), False, None, False
        if (opcode & 0xF00F) == 0xF003:  # FDIV
            return selon_pr(f"cpu->fr[{n}] /= cpu->fr[{m}];",
                            f"sh4_set_dr(cpu, {dn}, sh4_dr(cpu, {dn}) / sh4_dr(cpu, {dm}));"), False, None, False
        if (opcode & 0xF00F) == 0xF004:  # FCMP/EQ
            return selon_pr(f"sh4_set_t(cpu, cpu->fr[{n}] == cpu->fr[{m}]);",
                            f"sh4_set_t(cpu, sh4_dr(cpu, {dn}) == sh4_dr(cpu, {dm}));"), False, None, False
        if (opcode & 0xF00F) == 0xF005:  # FCMP/GT
            return selon_pr(f"sh4_set_t(cpu, cpu->fr[{n}] > cpu->fr[{m}]);",
                            f"sh4_set_t(cpu, sh4_dr(cpu, {dn}) > sh4_dr(cpu, {dm}));"), False, None, False

        if (opcode & 0xF0FF) == 0xF02D:  # FLOAT FPUL, FRn / DRn
            return selon_pr(f"cpu->fr[{n}] = (float)(int32_t)cpu->fpul;",
                            f"sh4_set_dr(cpu, {dn}, (double)(int32_t)cpu->fpul);"), False, None, False
        if (opcode & 0xF0FF) == 0xF03D:  # FTRC FRm / DRm, FPUL
            return selon_pr(f"cpu->fpul = sh4_ftrc_s(cpu->fr[{n}]);",
                            f"cpu->fpul = sh4_ftrc_d(sh4_dr(cpu, {dn}));") + " /* ftrc */", False, None, False
        if (opcode & 0xF0FF) == 0xF04D:  # FNEG
            return selon_pr(f"cpu->fr[{n}] = -cpu->fr[{n}];",
                            f"sh4_set_dr(cpu, {dn}, -sh4_dr(cpu, {dn}));"), False, None, False
        if (opcode & 0xF0FF) == 0xF05D:  # FABS
            return selon_pr(f"cpu->fr[{n}] = fabsf(cpu->fr[{n}]);",
                            f"sh4_set_dr(cpu, {dn}, fabs(sh4_dr(cpu, {dn})));"), False, None, False
        if (opcode & 0xF0FF) == 0xF06D:  # FSQRT
            return selon_pr(f"cpu->fr[{n}] = sqrtf(cpu->fr[{n}]);",
                            f"sh4_set_dr(cpu, {dn}, sqrt(sh4_dr(cpu, {dn})));"), False, None, False
        # FCNVSD FPUL, DRn et FCNVDS DRm, FPUL n'existent qu'en double.
        if (opcode & 0xF1FF) == 0xF0AD:  # FCNVSD
            return (f"{{ union {{ uint32_t u; float f; }} c; c.u = cpu->fpul; "
                    f"sh4_set_dr(cpu, {dn}, (double)c.f); }} /* fcnvsd */"), False, None, False
        if (opcode & 0xF1FF) == 0xF0BD:  # FCNVDS
            return (f"{{ union {{ float f; uint32_t u; }} c; c.f = (float)sh4_dr(cpu, {dn}); "
                    f"cpu->fpul = c.u; }} /* fcnvds */"), False, None, False
        if (opcode & 0xF0FF) == 0xF01D:  # FLDS FRm, FPUL
            return f"{{ union {{ float f; uint32_t u; }} c; c.f = cpu->fr[{n}]; cpu->fpul = c.u; }}", False, None, False
        if (opcode & 0xF0FF) == 0xF00D:  # FSTS FPUL, FRn
            return f"{{ union {{ uint32_t u; float f; }} c; c.u = cpu->fpul; cpu->fr[{n}] = c.f; }}", False, None, False

        # FLDI0/FLDI1 - the constants every bit of graphics code is built from
        if (opcode & 0xF0FF) == 0xF08D:  # FLDI0 FRn
            return f"cpu->fr[{n}] = 0.0f;", False, None, False
        if (opcode & 0xF0FF) == 0xF09D:  # FLDI1 FRn
            return f"cpu->fr[{n}] = 1.0f;", False, None, False

        # FSRRA - reciprocal square root
        if (opcode & 0xF0FF) == 0xF07D:
            return f"cpu->fr[{n}] = sh4_fsrra(cpu, cpu->fr[{n}]);", False, None, False

        # FRCHG and FSCHG share the 0xFnFD shape with FSCA and FTRV, so they
        # have to be recognised first.
        if opcode == 0xFBFD:
            return "sh4_frchg(cpu);", False, None, False
        if opcode == 0xF3FD:
            return "cpu->fpscr ^= FPSCR_SZ; /* fschg */", False, None, False

        # FSCA FPUL, DRn - sine and cosine of an angle, 65536 to the turn
        if (opcode & 0xF1FF) == 0xF0FD:
            base = n & 0xE
            return (f"{{ float a = (float)(cpu->fpul & 0xFFFF) "
                    f"* (2.0f * 3.14159265358979323846f / 65536.0f);\n"
                    f"    cpu->fr[{base}] = sinf(a); cpu->fr[{base + 1}] = cosf(a); }} /* fsca */"), False, None, False

        # FTRV XMTRX, FVn
        if (opcode & 0xF3FF) == 0xF1FD:
            b = n & 0xC
            rows = []
            for i in range(4):
                terms = " + ".join(
                    f"cpu->xf[{i + 4 * j}] * v[{j}]" for j in range(4))
                rows.append(f"    cpu->fr[{b + i}] = {terms};")
            body = "\n".join(rows)
            return ("{ float v[4] = { cpu->fr[%d], cpu->fr[%d], cpu->fr[%d], cpu->fr[%d] };\n"
                    "%s } /* ftrv */" % (b, b + 1, b + 2, b + 3, body)), False, None, False

        # FIPR (dot product)
        if (opcode & 0xF0FF) == 0xF0ED:
            vn = (n >> 2) & 3
            vm = n & 3
            vn_base = vn * 4
            vm_base = vm * 4
            return (f"cpu->fr[{vn_base + 3}] = "
                    f"cpu->fr[{vm_base}]*cpu->fr[{vn_base}] + "
                    f"cpu->fr[{vm_base+1}]*cpu->fr[{vn_base+1}] + "
                    f"cpu->fr[{vm_base+2}]*cpu->fr[{vn_base+2}] + "
                    f"cpu->fr[{vm_base+3}]*cpu->fr[{vn_base+3}]; /* fipr */"), False, None, False

        # FMAC FR0, FRm, FRn
        if (opcode & 0xF00F) == 0xF00E:
            return f"cpu->fr[{n}] += cpu->fr[0] * cpu->fr[{m}];", False, None, False

        # ---- Division ----
        # The SH-4 divides by stepping: DIV0S or DIV0U to set up, then one DIV1
        # per result bit. Without these the compiler's __udivsi3 hands back the
        # numerator and every division in the binary is quietly wrong.
        if opcode == 0x0019:  # DIV0U
            return ("cpu->sr &= ~(SR_Q | SR_M | SR_T); /* div0u */",
                    False, None, False)
        if (opcode & 0xF00F) == 0x2007:  # DIV0S Rm,Rn
            return (f"{{ unsigned q = (cpu->r[{n}] >> 31) & 1, mm = (cpu->r[{m}] >> 31) & 1;\n"
                    f"    cpu->sr = (cpu->sr & ~(SR_Q | SR_M | SR_T))\n"
                    f"              | (q ? SR_Q : 0) | (mm ? SR_M : 0)\n"
                    f"              | ((q ^ mm) ? SR_T : 0); }} /* div0s */",
                    False, None, False)
        if (opcode & 0xF00F) == 0x3004:  # DIV1 Rm,Rn
            return f"sh4_div1(cpu, {n}, {m});", False, None, False

        # ---- SR flag bits ----
        if opcode == 0x0048:  # CLRS
            return "cpu->sr &= ~SR_S;", False, None, False
        if opcode == 0x0058:  # SETS
            return "cpu->sr |= SR_S;", False, None, False
        if opcode == 0x001B:  # SLEEP
            return "/* sleep: nothing to wait for here */", False, None, False

        # ---- TAS.B ----
        if (opcode & 0xF0FF) == 0x401B:
            return (f"{{ uint8_t v = sh4_read8(cpu, cpu->r[{n}]);\n"
                    f"    sh4_set_t(cpu, v == 0);\n"
                    f"    sh4_write8(cpu, cpu->r[{n}], (uint8_t)(v | 0x80)); }} /* tas.b */",
                    False, None, False)

        # ---- TST.B / AND.B / XOR.B / OR.B #imm, @(R0,GBR) ----
        # Elles manquaient : traduites par rien du tout, sans un mot.
        if (opcode & 0xFF00) == 0xCC00:
            return (f"sh4_set_t(cpu, (sh4_read8(cpu, cpu->gbr + cpu->r[0]) & 0x{i:02X}u) == 0);",
                    False, None, False)
        if (opcode & 0xFF00) in (0xCD00, 0xCE00, 0xCF00):
            signe = {0xCD00: '&', 0xCE00: '^', 0xCF00: '|'}[opcode & 0xFF00]
            return (f"{{ uint32_t a = cpu->gbr + cpu->r[0]; uint8_t v = sh4_read8(cpu, a);\n"
                    f"    sh4_write8(cpu, a, (uint8_t)(v {signe} 0x{i:02X}u)); }}",
                    False, None, False)

        # ---- ADDC/SUBC ----
        if (opcode & 0xF00F) == 0x300E:  # ADDC
            return (f"{{ uint32_t tmp = cpu->r[{n}]; uint32_t t = sh4_get_t(cpu) ? 1 : 0;\n"
                    f"    cpu->r[{n}] += cpu->r[{m}] + t;\n"
                    f"    sh4_set_t(cpu, (cpu->r[{n}] < tmp) || (t && cpu->r[{n}] == tmp)); }}"), False, None, False
        if (opcode & 0xF00F) == 0x300A:  # SUBC
            return (f"{{ uint32_t tmp = cpu->r[{n}]; uint32_t t = sh4_get_t(cpu) ? 1 : 0;\n"
                    f"    cpu->r[{n}] -= cpu->r[{m}] + t;\n"
                    f"    sh4_set_t(cpu, (tmp < cpu->r[{n}]) || (t && tmp == cpu->r[{n}])); }}"), False, None, False

        # ---- ROTL/ROTR ----
        if (opcode & 0xF0FF) == 0x4004:  # ROTL
            return f"sh4_set_t(cpu, (cpu->r[{n}] >> 31) & 1); cpu->r[{n}] = (cpu->r[{n}] << 1) | ((cpu->r[{n}] >> 31) & 1);", False, None, False
        if (opcode & 0xF0FF) == 0x4005:  # ROTR
            return f"sh4_set_t(cpu, cpu->r[{n}] & 1); cpu->r[{n}] = (cpu->r[{n}] >> 1) | ((cpu->r[{n}] & 1) << 31);", False, None, False
        if (opcode & 0xF0FF) == 0x4024:  # ROTCL
            return (f"{{ uint32_t old_t = sh4_get_t(cpu) ? 1 : 0;\n"
                    f"    sh4_set_t(cpu, (cpu->r[{n}] >> 31) & 1);\n"
                    f"    cpu->r[{n}] = (cpu->r[{n}] << 1) | old_t; }}"), False, None, False
        if (opcode & 0xF0FF) == 0x4025:  # ROTCR
            return (f"{{ uint32_t old_t = sh4_get_t(cpu) ? 1 : 0;\n"
                    f"    sh4_set_t(cpu, cpu->r[{n}] & 1);\n"
                    f"    cpu->r[{n}] = (cpu->r[{n}] >> 1) | (old_t << 31); }}"), False, None, False

        # ---- PREF/OCBI/OCBP/OCBWB (cache ops - mostly NOPs in recompilation) ----
        if (opcode & 0xF0FF) == 0x0083:  # PREF
            return f"sh4_sq_prefetch(cpu, cpu->r[{n}]);", False, None, False
        if (opcode & 0xF0FF) == 0x0093:  # OCBI
            return f"/* ocbi @r{n} (nop) */", False, None, False
        if (opcode & 0xF0FF) == 0x00A3:  # OCBP
            return f"/* ocbp @r{n} (nop) */", False, None, False
        if (opcode & 0xF0FF) == 0x00B3:  # OCBWB
            return f"/* ocbwb @r{n} (nop) */", False, None, False

        # ---- XTRCT ----
        if (opcode & 0xF00F) == 0x200D:
            return f"cpu->r[{n}] = (cpu->r[{n}] >> 16) | (cpu->r[{m}] << 16);", False, None, False

        # ---- NEGC ----
        if (opcode & 0xF00F) == 0x600A:
            return (f"{{ uint32_t t = sh4_get_t(cpu) ? 1 : 0;\n"
                    f"    cpu->r[{n}] = (uint32_t)(-(int32_t)cpu->r[{m}]) - t;\n"
                    f"    sh4_set_t(cpu, cpu->r[{m}] != 0 || t != 0); }}"), False, None, False

        # ---- CMP/STR ----
        if (opcode & 0xF00F) == 0x200C:
            return (f"{{ uint32_t tmp = cpu->r[{n}] ^ cpu->r[{m}];\n"
                    f"    sh4_set_t(cpu, !(tmp & 0xFF) || !((tmp>>8)&0xFF) || !((tmp>>16)&0xFF) || !((tmp>>24)&0xFF)); }}"), False, None, False

        # ---- MAC.L @Rm+, @Rn+ ----
        # Avec SR.S = 1 (sets), le résultat est saturé à 48 bits au lieu de
        # faire le tour (manuel SH-4, MAC.L ; MAME sh4). Voir MAC.W.
        if (opcode & 0xF00F) == 0x000F:
            return (f"{{ int64_t mac = (int64_t)(((uint64_t)cpu->mach << 32) | cpu->macl);\n"
                    f"    int32_t a = (int32_t)sh4_read32(cpu, cpu->r[{n}]);\n"
                    f"    int32_t b = (int32_t)sh4_read32(cpu, cpu->r[{m}]{' + 4u' if m == n else ''});\n"
                    f"    mac += (int64_t)a * (int64_t)b;\n"
                    f"    if (cpu->sr & SR_S) {{\n"
                    f"        if (mac > 0x00007FFFFFFFFFFFLL) mac = 0x00007FFFFFFFFFFFLL;\n"
                    f"        else if (mac < -0x0000800000000000LL) mac = -0x0000800000000000LL; }}\n"
                    f"    cpu->mach = (uint32_t)((uint64_t)mac >> 32); cpu->macl = (uint32_t)mac;\n"
                    f"    cpu->r[{n}] += 4; cpu->r[{m}] += 4; }}"), False, None, False

        # ---- TRAPA ----
        if (opcode & 0xFF00) == 0xC300:
            return f"/* trapa #0x{i:02X} - system call */", True, "trap", False

        # ---- GBR-relative MOV ----
        if (opcode & 0xFF00) == 0xC000:
            return f"sh4_write8(cpu, cpu->gbr + {d8}, (uint8_t)cpu->r[0]);", False, None, False
        if (opcode & 0xFF00) == 0xC100:
            return f"sh4_write16(cpu, cpu->gbr + {d8*2}, (uint16_t)cpu->r[0]);", False, None, False
        if (opcode & 0xFF00) == 0xC200:
            return f"sh4_write32(cpu, cpu->gbr + {d8*4}, cpu->r[0]);", False, None, False
        if (opcode & 0xFF00) == 0xC400:
            return f"cpu->r[0] = (int32_t)(int8_t)sh4_read8(cpu, cpu->gbr + {d8});", False, None, False
        if (opcode & 0xFF00) == 0xC500:
            return f"cpu->r[0] = (int32_t)(int16_t)sh4_read16(cpu, cpu->gbr + {d8*2});", False, None, False
        if (opcode & 0xFF00) == 0xC600:
            return f"cpu->r[0] = sh4_read32(cpu, cpu->gbr + {d8*4});", False, None, False

        # ---- ADDV/SUBV ----
        if (opcode & 0xF00F) == 0x300F:  # ADDV
            return (f"{{ int32_t a = (int32_t)cpu->r[{n}], b = (int32_t)cpu->r[{m}];\n"
                    f"    int32_t result = a + b;\n"
                    f"    sh4_set_t(cpu, ((a ^ result) & (b ^ result)) < 0);\n"
                    f"    cpu->r[{n}] = (uint32_t)result; }}"), False, None, False
        if (opcode & 0xF00F) == 0x300B:  # SUBV
            return (f"{{ int32_t a = (int32_t)cpu->r[{n}], b = (int32_t)cpu->r[{m}];\n"
                    f"    int32_t result = a - b;\n"
                    f"    sh4_set_t(cpu, ((a ^ b) & (a ^ result)) < 0);\n"
                    f"    cpu->r[{n}] = (uint32_t)result; }}"), False, None, False

        # ---- MAC.W ----
        # Avec SR.S = 1 (sets), l'addition se fait sur MACL seul, saturée à
        # 32 bits (0x7FFFFFFF / 0x80000000), MACH inchangé (manuel SH-4 ;
        # MAME sh4 MAC_W). Sans ça, le décodeur de voix de Grandia II (virgule
        # fixe 16.16) faisait le tour : un échantillon à peine au-dessus de
        # +32767 sortait à -32768, un claquement à chaque son fort.
        if (opcode & 0xF00F) == 0x400F:
            return (f"{{ int32_t a = (int32_t)(int16_t)sh4_read16(cpu, cpu->r[{n}]);\n"
                    f"    int32_t b = (int32_t)(int16_t)sh4_read16(cpu, cpu->r[{m}]{' + 2u' if m == n else ''});\n"
                    f"    if (cpu->sr & SR_S) {{\n"
                    f"        int64_t s = (int64_t)(int32_t)cpu->macl + (int64_t)a * (int64_t)b;\n"
                    f"        if (s > 0x7FFFFFFFLL) s = 0x7FFFFFFFLL;\n"
                    f"        else if (s < -0x80000000LL) s = -0x80000000LL;\n"
                    f"        cpu->macl = (uint32_t)(int32_t)s;\n"
                    f"    }} else {{\n"
                    f"        int64_t mac = (int64_t)(((uint64_t)cpu->mach << 32) | cpu->macl);\n"
                    f"        mac += (int64_t)a * (int64_t)b;\n"
                    f"        cpu->mach = (uint32_t)((uint64_t)mac >> 32); cpu->macl = (uint32_t)mac; }}\n"
                    f"    cpu->r[{n}] += 2; cpu->r[{m}] += 2; }}"), False, None, False

        # ---- XOR #imm, R0 ----
        if (opcode & 0xFF00) == 0xCA00:
            return f"cpu->r[0] ^= 0x{i:02X}u;", False, None, False

        # ---- Default: unknown instruction ----
        return f"/* UNKNOWN: 0x{opcode:04X} at 0x{pc:08X} */", False, None, False

    def _braf_constant_target(self, offset):
        """Cible d'un `braf Rn` dont Rn vient d'être chargé d'une constante,
        juste avant : un saut lointain dans la même fonction, que le
        compilateur du jeu écrit ainsi faute de portée pour `bra`.

            mov.w  @(disp,PC), r7     ; r7 = 0x2556
            braf   r7                 ; PC = braf + 4 + r7

        Passé par le répartiteur, ce saut devenait un appel imbriqué : la fin
        de la fonction y tournait, et son retour, pile remontée et pointeur de
        pile rechargé, passait pour un changement de tâche. 102 Dalmatiens
        (27/11/2026) en créait une fausse tâche et se figeait au lancement d'un
        niveau. None si la forme n'est pas exactement celle-ci."""
        opcode = self.read_u16(offset)
        if (opcode & 0xF0FF) != 0x0023 or offset < 2:
            return None
        reg = (opcode >> 8) & 0xF
        prev = self.read_u16(offset - 2)
        prev_pc = self.offset_to_addr(offset - 2)
        if ((prev >> 8) & 0xF) != reg:
            return None
        if (prev & 0xF000) == 0x9000:                     # mov.w @(disp,PC),Rn
            lit = self.addr_to_offset(prev_pc + 4 + (prev & 0xFF) * 2)
            if lit < 0 or lit + 2 > self.size:
                return None
            value = self.read_u16(lit)
            value = value - 0x10000 if value & 0x8000 else value
        elif (prev & 0xF000) == 0xD000:                   # mov.l @(disp,PC),Rn
            lit = self.addr_to_offset(((prev_pc + 4) & 0xFFFFFFFC) + (prev & 0xFF) * 4)
            if lit < 0 or lit + 4 > self.size:
                return None
            value = self.read_u16(lit) | (self.read_u16(lit + 2) << 16)
            value = value - 0x100000000 if value & 0x80000000 else value
        elif (prev & 0xF000) == 0xE000:                   # mov #imm,Rn
            value = prev & 0xFF
            value = value - 0x100 if value & 0x80 else value
        else:
            return None
        target = (self.offset_to_addr(offset) + 4 + value) & 0xFFFFFFFF
        if target & 1 or not (self.base <= target < self.base + self.size):
            return None
        return target

    def recompile_function(self, func_addr, func_info, next_func_addr=None):
        """Recompile a single function to C code."""
        func_start = self.addr_to_offset(func_addr)
        func_end = self.addr_to_offset(func_info['end'])

        if func_start < 0 or func_end > self.size:
            return None

        # First pass: collect branch targets and emittable addresses
        branch_targets = set()
        emittable_addrs = set()
        braf_targets = set()      # sauts lointains à cible constante (_braf_constant_target)
        offset = func_start
        while offset < func_end - 1:
            pc = self.offset_to_addr(offset)
            emittable_addrs.add(pc)
            opcode = self.read_u16(offset)
            is_branch, target, has_delay = self._flow(opcode, pc)
            if is_branch and isinstance(target, int):
                if func_addr <= target < func_info['end']:
                    branch_targets.add(target)
            if target == 'indirect':
                constant = self._braf_constant_target(offset)
                if constant is not None and func_addr <= constant < func_info['end']:
                    branch_targets.add(constant); braf_targets.add(constant)
            if self._takes_delay_slot(offset, has_delay):
                # Delay slot instruction is also emittable
                if offset + 2 < func_end:
                    emittable_addrs.add(self.offset_to_addr(offset + 2))
                offset += 4
            else:
                offset += 2

        # Only label addresses that are both branch targets AND emittable
        local_labels = branch_targets & emittable_addrs

        # Generate function name
        func_name = f"func_{func_addr:08X}"

        # Always include function's own start address as a local label
        # (needed for self-tail-call → goto conversion to avoid stack overflow)
        local_labels.add(func_addr)

        # Mid-function entry points (see _resolve_mid_entries). Rather than
        # splitting the function - which would turn backward branches across the
        # split into calls that re-enter from the top - the body is emitted once
        # and each entry gets a wrapper that jumps straight to its label.
        mids = [a for a in getattr(self, 'mid_entries', {}).get(func_addr, ())
                if a in emittable_addrs and a != func_addr]
        local_labels |= set(mids)
        saves_context = self._saves_context(func_start, func_end)

        # Capture dependencies only during the actual emission pass.
        capture = Capture(self, func_addr, [func_addr] + mids)
        self._identity_capture = capture
        # Second pass: generate C code
        lines = EmissionLines(capture)
        if mids:
            lines.append(f"static void impl_{func_addr:08X}(SH4CPU *cpu, uint32_t entry) {{")
            lines.append("    switch (entry) {")
            for a in mids:
                lines.append(f"    case 0x{a:08X}u: goto L_{a:08X};")
            lines.append("    default: break;")
            lines.append("    }")
        else:
            lines.append(f"void {func_name}(SH4CPU *cpu) {{")

        # Track which labels we've actually emitted
        emitted_labels = set()
        # When a delay slot is also an entry point, the branch path executes an
        # inline copy and jumps over the separately emitted entry instruction.
        pending_after_slots = {}

        offset = func_start
        while offset < func_end - 1:
            opcode = self.read_u16(offset)
            pc = self.offset_to_addr(offset)
            capture.start(pc)

            for branch_pc in pending_after_slots.pop(pc, ()):
                lines.append(f"L_AFTER_SLOT_{branch_pc:08X}:;")

            # Insert label if this is a branch target
            if pc in local_labels:
                lines.append(f"L_{pc:08X}:;")
                emitted_labels.add(pc)

            code, is_branch, target, has_delay = self.recompile_instruction(opcode, pc)

            # A target is "local" only if it has a label AND we can emit it
            is_local = isinstance(target, int) and target in local_labels
            is_external_func = isinstance(target, int) and not is_local

            # Handle non-delay-slot branches first (BT, BF without /S)
            if is_branch and not has_delay and isinstance(target, int):
                capture.flow(pc + 2, *([target] if is_local else []))
                if is_local:
                    if "bt" in code:
                        tour = TICK_SI(self.boucle_sans_memoire(target, pc, False))
                        lines.append(f"    if (cpu->sr & SR_T) {{ {tour}goto L_{target:08X}; }} /* bt */" if tour else
                                     f"    if (cpu->sr & SR_T) goto L_{target:08X}; /* bt */")
                    elif "bf" in code:
                        tour = TICK_SI(self.boucle_sans_memoire(target, pc, False))
                        lines.append(f"    if (!(cpu->sr & SR_T)) {{ {tour}goto L_{target:08X}; }} /* bf */" if tour else
                                     f"    if (!(cpu->sr & SR_T)) goto L_{target:08X}; /* bf */")
                else:
                    # Branch target outside function - treat as conditional tail call
                    if "bt" in code:
                        lines.append(f"    if (cpu->sr & SR_T) {{ func_{target:08X}(cpu); return; }} /* bt tail */")
                    elif "bf" in code:
                        lines.append(f"    if (!(cpu->sr & SR_T)) {{ func_{target:08X}(cpu); return; }} /* bf tail */")
                offset += 2
                continue

            # Branch delay slots retain their semantics across a discovered
            # function boundary. Calling the next function from its beginning
            # would execute the slot twice, while falling through used to skip
            # the branch altogether. Continue at pc+4 through its own wrapper.
            if (is_branch and has_delay and offset + 2 >= func_end
                    and offset + 2 < self.size):
                capture.flow(*([target] if is_local else []))
                delay_pc = self.offset_to_addr(offset + 2)
                delay_code, _, _, _ = self.recompile_instruction(
                    self.read_u16(offset + 2), delay_pc, delay_slot=True)
                continuation = pc + 4
                continue_call = (f"func_{continuation:08X}(cpu); "
                                 if continuation < self.base + self.size else "")
                if target == 'rts':
                    lines.append("    { uint32_t phantom_rts_target = cpu->pr;")
                    lines.append(f"    {delay_code} /* delay slot, across boundary */")
                    lines.append("    cpu->pc = phantom_rts_target;")
                    lines.append("    sh4_rts_completed(cpu); return; } /* rts */")
                elif target == 'rte':
                    lines.append(f"    {code}")
                    lines.append(f"    {delay_code} /* delay slot, across boundary */")
                    lines.append("    sh4_rte_completed(cpu); return; /* rte */")
                elif target == 'indirect':
                    lines.append(f"    {code}")
                    lines.append(f"    {delay_code} /* delay slot, across boundary */")
                    if 'jsr' in code or 'bsrf' in code:
                        lines.append("    " + self.call_statement(offset, opcode, None, "sh4_call_indirect(cpu);"))
                        lines.append(f"    {continue_call}return;")
                    else:
                        if self._popped_jump(func_addr, offset, opcode):
                            lines.append("    if (sh4_jump_switches(cpu)) return; /* retour chez une autre tâche */")
                        if self.guarded_native_calls:
                            capture.flow()
                            lines.append("    { void (*phantom_tail)(SH4CPU*) = phantom_checked_native_tail(cpu); __attribute__((musttail)) return phantom_tail(cpu); }")
                        else:
                            lines.append("    sh4_jump_indirect(cpu); return;")
                elif isinstance(target, int) and 'bsr' in code:
                    lines.append(f"    {code}")
                    lines.append(f"    {delay_code} /* delay slot, across boundary */")
                    # BSR +0 acquires PR and continues after its delay slot.
                    # Calling that same continuation as a native subroutine
                    # would execute it again when it returns (including RTE).
                    if target != pc + 4:
                        lines.append("    " + self.call_statement(offset, opcode, target, f"func_{target:08X}(cpu);"))
                    lines.append(f"    {continue_call}return;")
                elif isinstance(target, int) and ('bt/s' in code or 'bf/s' in code):
                    cond = 't' if 'bt/s' in code else '!t'
                    branch_action = (f"goto L_{target:08X};" if is_local else
                                     f"{{ func_{target:08X}(cpu); return; }}")
                    lines.append("    { int t = cpu->sr & SR_T;")
                    lines.append(f"    {delay_code} /* delay slot, across boundary */")
                    lines.append(f"    if ({cond}) {branch_action} }}")
                    lines.append(f"    {continue_call}return;")
                elif isinstance(target, int) and 'bra' in code:
                    lines.append(f"    {delay_code} /* delay slot, across boundary */")
                    lines.append(f"    goto L_{target:08X};" if is_local else
                                 f"    func_{target:08X}(cpu); return;")
                else:
                    lines.append(f"    {code}")
                    lines.append(f"    {delay_code} /* delay slot, across boundary */")
                    lines.append("    return;")
                offset += 4
                continue

            # Handle delay slots for branch instructions
            if has_delay and offset + 2 < func_end:
                # This uses the exact branch classification and local-target
                # decision consumed by the emitter below, never a new decoder.
                if target in ('rts', 'rte'):
                    capture.flow()
                elif isinstance(target, int):
                    if 'bsr' in code:
                        capture.flow(pc + 4)
                    elif 'bt/s' in code or 'bf/s' in code:
                        capture.flow(pc + 4, *([target] if is_local else []))
                    else:
                        capture.flow(*([target] if is_local else []))
                elif target == 'indirect':
                    capture.flow(*([pc + 4] if 'jsr' in code or 'bsrf' in code else []))
                else:
                    capture.flow(pc + 4)
                delay_opcode = self.read_u16(offset + 2)
                delay_pc = self.offset_to_addr(offset + 2)
                delay_code, _, _, _ = self.recompile_instruction(delay_opcode, delay_pc, delay_slot=True)

                # The slot can also be somewhere the program jumps to directly.
                # It is still this branch's delay slot - it just cannot be
                # *consumed* here, or the entry point loses its label and the
                # code it starts is never emitted. Inline a copy of the slot to
                # finish the branch, then let the walk re-emit it under its
                # label. Skipping the branch instead drops the `return` off an
                # rts and falls through into the next state on the caller's
                # frame, which is how a scene that should run once loops.
                slot_is_entry = (delay_pc in local_labels or delay_pc in pending_after_slots
                                 or not self._takes_delay_slot(offset, has_delay))
                returns_to_next = slot_is_entry and (
                    "bsr" in code or "bt/s" in code or "bf/s" in code
                    or "jsr" in code or "bsrf" in code)

                # Emit label at delay-slot position if needed
                if delay_pc in local_labels and not slot_is_entry:
                    lines.append(f"L_{delay_pc:08X}:;")
                    emitted_labels.add(delay_pc)

                if target == "rts":
                    lines.append("    { uint32_t phantom_rts_target = cpu->pr;")
                    lines.append(f"    {delay_code} /* delay slot */")
                    lines.append("    cpu->pc = phantom_rts_target;")
                    lines.append("    sh4_rts_completed(cpu); return; } /* rts */")
                elif target == "rte":
                    # RTE ends the routine like RTS. Without the return the
                    # literal pool after it ran as code: Grandia II's thread
                    # switch went on to write into RAM from its constants.
                    lines.append(f"    {code}")
                    lines.append(f"    {delay_code} /* delay slot */")
                    lines.append("    sh4_rte_completed(cpu); return; /* rte */")
                elif isinstance(target, int) and "bsr" in code:
                    # BSR - a real call, so control returns here afterwards.
                    # Classify by the instruction, never by whether the target
                    # happens to be BSR'd from somewhere else in the binary: a
                    # BRA to a shared helper is a tail jump, and emitting it as
                    # a call makes execution fall through into whatever the
                    # assembler happened to place next.
                    lines.append(f"    {code}")
                    lines.append(f"    {delay_code} /* delay slot */")
                    # When target == PR, BSR is a PC-acquisition idiom:
                    # PR and the delay slot above are sufficient. The normal
                    # walk (or its one boundary fall-through) continues once.
                    if target != pc + 4:
                        lines.append("    " + self.call_statement(offset, opcode, target, f"func_{target:08X}(cpu); /* bsr */"))
                elif is_local:
                    # Local branch (BRA, BT/S, BF/S within function)
                    if "bt/s" in code:
                        lines.append(f"    {{ int t = cpu->sr & SR_T;")
                        lines.append(f"    {delay_code} /* delay slot */")
                        tour = TICK_SI(self.boucle_sans_memoire(target, pc, True))
                        lines.append(f"    if (t) {{ {tour}goto L_{target:08X}; }} }}" if tour else
                                     f"    if (t) goto L_{target:08X}; }}")
                    elif "bf/s" in code:
                        lines.append(f"    {{ int t = cpu->sr & SR_T;")
                        lines.append(f"    {delay_code} /* delay slot */")
                        tour = TICK_SI(self.boucle_sans_memoire(target, pc, True))
                        lines.append(f"    if (!t) {{ {tour}goto L_{target:08X}; }} }}" if tour else
                                     f"    if (!t) goto L_{target:08X}; }}")
                    else:
                        # BRA local
                        lines.append(f"    {delay_code} /* delay slot */")
                        lines.append(f"    {TICK_SI(self.boucle_sans_memoire(target, pc, True))}goto L_{target:08X};")
                elif is_external_func:
                    # External branch/call
                    if "bt/s" in code:
                        lines.append(f"    {{ int t = cpu->sr & SR_T;")
                        lines.append(f"    {delay_code} /* delay slot */")
                        lines.append(f"    if (t) {{ func_{target:08X}(cpu); return; }} }} /* bt/s tail */")
                    elif "bf/s" in code:
                        lines.append(f"    {{ int t = cpu->sr & SR_T;")
                        lines.append(f"    {delay_code} /* delay slot */")
                        lines.append(f"    if (!t) {{ func_{target:08X}(cpu); return; }} }} /* bf/s tail */")
                    elif "bsr" in code or "bra" not in code:
                        # BSR external
                        lines.append(f"    {delay_code} /* delay slot */")
                        lines.append("    " + self.call_statement(offset, opcode, target, f"func_{target:08X}(cpu);"))
                    else:
                        # BRA external (tail call)
                        lines.append(f"    {delay_code} /* delay slot */")
                        lines.append(f"    func_{target:08X}(cpu); return; /* bra tail */")
                elif target == "indirect":
                    # JSR/JMP @Rn
                    if "jsr" in code or "bsrf" in code:
                        lines.append(f"    {code}")
                        lines.append(f"    {delay_code} /* delay slot */")
                        lines.append("    " + self.call_statement(offset, opcode, None, "sh4_call_indirect(cpu);"))
                    elif "jmp" in code or "braf" in code:
                        # The target register is read before the delay slot
                        # runs, so latch it first. A jump table dispatcher
                        # reloads the same register in its slot - emitting the
                        # slot first sends the jump wherever that reload
                        # happened to land, usually address 0.
                        lines.append(f"    {code}")
                        lines.append(f"    {delay_code} /* delay slot */")
                        if self._popped_jump(func_addr, offset, opcode):
                            lines.append("    if (sh4_jump_switches(cpu)) return; /* retour chez une autre tâche */")
                        # Un saut qui retombe dans cette fonction, sur une cible
                        # connue (bras de switch, entrée apprise, saut lointain à
                        # constante), y reste : par le répartiteur, il devenait
                        # un appel imbriqué dont le retour passait pour un
                        # changement de tâche (voir _braf_constant_target).
                        if self.guarded_native_calls:
                            # The computed PC selects one destination, whose
                            # complete guard is checked before it executes.
                            # Unused mid entries and relocated data pools are
                            # not proof dependencies of this jump's caller.
                            #
                            # Une fonction qui garde un contexte (setjmp) fait
                            # exception : en sortir, même pour y revenir aussitôt
                            # par un bras de switch, retire son point de reprise.
                            # L'ordonnanceur de F355 (braf 0x8C0F44CE) perdait le
                            # sien à chaque tour ; l'interruption où il tourne ne
                            # revenait plus à la tâche interrompue (12/12/2026).
                            # Les bras lus dans sa table restent donc des sauts
                            # locaux, et leur code entre dans la preuve de la
                            # fonction. Toute autre valeur passe par la garde.
                            arms = sorted(self._switch_arms(offset) & local_labels) if saves_context else []
                            capture.flow(*arms)
                            if arms:
                                local_pc = "cpu->pc - sh4_reloc" if RELOCATABLE else "cpu->pc"
                                lines.append(f"    switch ({local_pc}) {{")
                                for a in arms:
                                    lines.append(f"    case 0x{a:08X}u: goto L_{a:08X};")
                                lines.append("    default: break;")
                                lines.append("    }")
                            lines.append("    { void (*phantom_tail)(SH4CPU*) = phantom_checked_native_tail(cpu); __attribute__((musttail)) return phantom_tail(cpu); }")
                        else:
                            inside = sorted((set(mids) | braf_targets) & local_labels)
                            capture.flow(*inside)
                            if inside:
                                # Labels describe the translated physical block;
                                # PC remains the live (possibly virtual) address.
                                local_pc = "cpu->pc - sh4_reloc" if RELOCATABLE else "cpu->pc"
                                lines.append(f"    switch ({local_pc}) {{")
                                for a in inside:
                                    lines.append(f"    case 0x{a:08X}u: goto L_{a:08X};")
                                lines.append("    default: break;")
                                lines.append("    }")
                            lines.append(f"    sh4_jump_indirect(cpu);")
                            lines.append(f"    return;")
                    else:
                        lines.append(f"    {code}")
                        lines.append(f"    {delay_code} /* delay slot */")
                else:
                    lines.append(f"    {code}")
                    lines.append(f"    {delay_code} /* delay slot */")

                if returns_to_next:
                    lines.append(f"    goto L_AFTER_SLOT_{pc:08X};")
                    pending_after_slots.setdefault(pc + 4, []).append(pc)
                offset += 2 if slot_is_entry else 4
                continue

            lines.append(f"    {code}")
            offset += 2

        for branch_pc in pending_after_slots.pop(self.offset_to_addr(func_end), ()):
            lines.append(f"L_AFTER_SLOT_{branch_pc:08X}:;")

        # Check if function needs fall-through to next function
        # Find last non-empty code line
        # --continue-past-end : la dernière fonction traduite continue, elle
        # aussi, à l'adresse qui suit. Un bloc appris s'arrête où sa capture
        # s'arrête (fenêtre, pages d'un processus Windows CE), pas où le code
        # s'arrête. Sans suite, la fonction finissait comme sur un RTS et son
        # appelant reprenait au milieu d'un travail inachevé (Sega Rally 2,
        # 02/12/2026) ; elle passe maintenant par le relais de cette adresse,
        # c'est-à-dire par le répartiteur, qui apprend ce qui manque.
        if next_func_addr is None and CONTINUE_PAST_END:
            next_func_addr = func_info['end']
        if next_func_addr is not None:
            last_code = ""
            for l in reversed(lines):
                stripped = l.strip()
                if stripped and not stripped.startswith("L_") and stripped != "{":
                    last_code = stripped
                    break
            # If last line is not a terminator, add fall-through call
            if (last_code and
                not last_code.endswith("return;") and
                not last_code.endswith("return; }") and
                not last_code.startswith("goto ") and
                not last_code.startswith("return;")):
                lines.append(f"    func_{next_func_addr:08X}(cpu); /* fall-through */")

        capture.current = None
        self._identity_capture = None
        lines.append("}")

        if mids:
            lines.append("")
            lines.append(f"void {func_name}(SH4CPU *cpu) {{ impl_{func_addr:08X}(cpu, 0x{func_addr:08X}u); }}")
            for a in mids:
                lines.append(f"void func_{a:08X}(SH4CPU *cpu) {{ impl_{func_addr:08X}(cpu, 0x{a:08X}u); }}")

        # Post-process: replace any goto to non-existent labels with function calls
        import re
        result_lines = []
        for line in lines:
            m = re.search(r'goto L_([0-9A-Fa-f]{8})', line)
            if m:
                label_addr = int(m.group(1), 16)
                if label_addr not in emitted_labels:
                    # Replace goto with tail call
                    line = re.sub(
                        r'goto L_([0-9A-Fa-f]{8});',
                        lambda match: f'{{ func_{match.group(1)}(cpu); return; }}',
                        line
                    )
            result_lines.append(line)

        self.emission_identities[func_addr] = capture.finish(result_lines, lines.origins, significant)
        return '\n'.join(result_lines)

    @staticmethod
    def _proof(addr, identity):
        """Ce qu'il faut garder d'une fonction écrite : son texte, et de quoi
        vérifier les suites. Les preuves entières d'un programme de 8 Mo
        prenaient 6 Go jusqu'à la fin."""
        return (addr, owner_text(identity), identity['entries'], identity['continuations'],
                array('L', [row[0] for row in identity['instructions']]))

    def write_emission_identity(self, output_dir, proofs=None):
        if proofs is None:
            proofs = [self._proof(addr, identity) for addr, identity in self.emission_identities.items()]
        proofs = sorted(proofs, key=lambda proof: proof[0])
        if self.guarded_native_calls:
            public = {entry for proof in proofs for entry in proof[2]}
            targets = {target for proof in proofs for target in proof[3]} - public
            missing = {pc for proof in proofs for pc in targets.intersection(proof[4])} if targets else ()
            if missing:
                addresses = ', '.join(f'0x{target:08X}' for target in sorted(missing))
                raise ValueError('Emitted direct continuations have no public entry: ' + addresses)
        export_metadata(self, output_dir, [proof[1] for proof in proofs])

    def output_code(self, code, heavy=False):
        if heavy or self.guarded_native_calls:
            code = self.guaranteed_tail_calls(code)
        if self.guarded_native_calls:
            code = code.replace('static uint32_t ' + self.LIGHT_ENTRY + ';', 'static _Thread_local uint32_t ' + self.LIGHT_ENTRY + ';')
            code = dispatcher_gates(code, significant, self.relocatable_code)
        return with_resume_scopes(code)

    def generate_header(self, output_path):
        """Generate the function declarations header."""
        with open(output_path, 'w') as f:
            f.write("/* Auto-generated SH-4 recompiled function declarations */\n")
            f.write("#ifndef GAME_FUNCTIONS_H\n")
            f.write("#define GAME_FUNCTIONS_H\n\n")
            f.write("#include \"recompiler/sh4_cpu.h\"\n\n")
            f.write("/* Indirect call/jump dispatch */\n")
            f.write("void sh4_call_indirect(SH4CPU *cpu);\n")
            f.write("void sh4_jump_indirect(SH4CPU *cpu);\n")
            f.write("void (*phantom_checked_native_tail(SH4CPU *cpu))(SH4CPU*);\n\n")
            f.write(f"/* {len(self.functions)} recompiled functions */\n")

            for addr in sorted(set(self.functions) | getattr(self, "mid_entry_addrs", set())):
                f.write(f"void func_{addr:08X}(SH4CPU *cpu);\n")

            f.write("\n#endif /* GAME_FUNCTIONS_H */\n")

    def generate_dispatch_table(self, output_path):
        """Generate the address-to-function dispatch table."""
        with open(output_path, 'w') as f:
            f.write("/* Auto-generated function dispatch table */\n")
            f.write("#include \"game/game_functions.h\"\n")
            f.write("#include \"hal/dc_bios.h\"\n")
            f.write("#include <stddef.h>\n\n")

            f.write("typedef struct {\n")
            f.write("    uint32_t addr;\n")
            f.write("    void (*func)(SH4CPU *cpu);\n")
            f.write("} FuncEntry;\n\n")

            f.write(f"static const FuncEntry func_table[] = {{\n")
            for addr in sorted(set(self.functions) | getattr(self, "mid_entry_addrs", set())):
                f.write(f"    {{ 0x{addr:08X}u, func_{addr:08X} }},\n")
            f.write(f"    {{ 0, NULL }}\n")
            f.write("};\n\n")

            f.write(f"#define FUNC_TABLE_SIZE {len(set(self.functions) | getattr(self, 'mid_entry_addrs', set()))}\n\n")

            # Binary search dispatch
            f.write("static void (*find_function(uint32_t addr))(SH4CPU *cpu) {\n")
            f.write("    int lo = 0, hi = FUNC_TABLE_SIZE - 1;\n")
            f.write("    while (lo <= hi) {\n")
            f.write("        int mid = (lo + hi) / 2;\n")
            f.write("        if (func_table[mid].addr == addr) return func_table[mid].func;\n")
            f.write("        if (func_table[mid].addr < addr) lo = mid + 1;\n")
            f.write("        else hi = mid - 1;\n")
            f.write("    }\n")
            f.write("    return NULL;\n")
            f.write("}\n\n")
            # Le vecteur d'interruption d'un jeu Windows CE (0x8C012710 chez
            # Sega Rally 2) est dans le programme traduit, pas dans le code
            # appris : generic_main.c le croyait absent et prenait le raccourci
            # sans changement de banc de registres.
            # ASCII seulement : ce fichier est écrit sans encodage précisé.
            f.write("/* A translation exists at this P1 address (generic_main.c). */\n")
            f.write("int sh4_is_translated(uint32_t addr) { return find_function(addr) != NULL; }\n\n")

            f.write("#include <stdio.h>\n")
            f.write("static int unresolved_log = 0;\n\n")
            f.write("/* Recent indirect-call targets. Two stores per call, and the only\n")
            f.write(" * thing that says anything when a crash has damaged the native stack -\n")
            f.write(" * which MSVC's tail calls flatten even when it is intact. */\n")
            f.write("static uint32_t g_trace_pc[256], g_trace_pr[256];\n")
            f.write("static unsigned g_trace_n = 0;\n\n")
            f.write("void dcrecomp_dump_calltrace(int count) {\n")
            f.write("    unsigned total = g_trace_n < 256 ? g_trace_n : 256;\n")
            f.write("    if ((unsigned)count > total) count = (int)total;\n")
            f.write("    printf(\"[TRACE] last %d indirect calls, oldest first:\\n\", count);\n")
            f.write("    for (int i = count - 1; i >= 0; i--) {\n")
            f.write("        unsigned idx = (g_trace_n - 1 - (unsigned)i) & 255;\n")
            f.write("        printf(\"   %08X  (from %08X)\\n\", g_trace_pc[idx], g_trace_pr[idx]);\n")
            f.write("    }\n")
            f.write("    fflush(stdout);\n")
            f.write("}\n\n")
            f.write("void sh4_call_indirect(SH4CPU *cpu) {\n")
            f.write("    if (sh4_handle_instruction_exception(cpu)) return;\n")
            f.write("    /* P0/P3 code follows its TLB mapping; P1/P2 retain direct aliases. */\n")
            f.write("    uint32_t phys = 0xFFFFFFFFu;\n")
            f.write("    int code_mapped = sh4_code_address(cpu, cpu->pc, &phys);\n")
            f.write("    /* A call through the BIOS vector table is a syscall, not\n")
            f.write("     * a function in this binary. */\n")
            f.write("    g_trace_pc[g_trace_n & 255] = cpu->pc;\n")
            f.write("    g_trace_pr[g_trace_n & 255] = cpu->pr;\n")
            f.write("    g_trace_n++;\n")
            f.write("    if (sh4_bios_syscall(cpu)) return;\n")
            f.write("    /* Subsystems the game declared as not runnable here.\n")
            f.write("     * See sh4_stub_function. */\n")
            f.write("    { uint32_t stub_r0;\n")
            f.write("      if (sh4_stubbed_function(cpu->pc, &stub_r0)) {\n")
            f.write("          cpu->r[0] = stub_r0;\n")
            f.write("          return;\n")
            f.write("      } }\n")
            f.write("    uint32_t lookup = code_mapped ? phys | 0x80000000u : 0xFFFFFFFFu;\n")
            f.write("    uint32_t translated_lookup = lookup;\n")
            f.write("    void (*fn)(SH4CPU *cpu) = find_function(lookup);\n")
            f.write("    /* Code running from a copy of itself: what it computes from its\n")
            f.write("     * own address (MOVA, literals read at run time) is the copy's, see\n")
            f.write("     * sh4_reloc. Every other call runs where it was translated. */\n")
            f.write("    uint32_t outer_reloc = sh4_reloc;\n")
            f.write("    sh4_reloc = fn && (cpu->mmucr & 1u) && (cpu->pc < 0x80000000u || cpu->pc >= 0xC0000000u) ? cpu->pc - lookup : 0;\n")
            f.write("    if (!fn) {\n")
            f.write("        /* Handle relocated bootstrap: 0x0C004000-0x0C008000 -> +0xC100 */\n")
            f.write("        if (phys >= 0x0C004000 && phys < 0x0C008000) {\n")
            f.write("            translated_lookup = (phys + 0xC100) | 0x80000000;\n")
            f.write("            fn = find_function(translated_lookup);\n")
            f.write("            if (fn) sh4_reloc = ((cpu->mmucr & 1u) && (cpu->pc < 0x80000000u || cpu->pc >= 0xC0000000u) ? cpu->pc : lookup) - translated_lookup;\n")
            f.write("        }\n")
            f.write("    }\n")
            f.write("#ifdef DCRECOMP_ABI_CHECK\n")
            f.write("    /* SH-4 keeps r8-r14 callee-saved. A recompiled function\n")
            f.write("     * that returns with one changed is a recompiler bug - usually\n")
            f.write("     * a branch target with no entry point, stubbed out so the\n")
            f.write("     * epilogue that would have popped them never runs. */\n")
            f.write("    if (fn) {\n")
            f.write("        uint32_t saved[8];\n")
            f.write("        for (int i = 8; i <= 15; i++) saved[i - 8] = cpu->r[i];\n")
            f.write("        uint32_t target = cpu->pc, from = cpu->pr;\n")
            f.write("        fn(cpu);\n")
            f.write("        static int abi_log = 0;\n")
            f.write("        if (cpu->r[15] != saved[7] && abi_log < 50) {\n")
            f.write("            abi_log++;\n")
            f.write("            printf(\"[ABI] func_%08X (from 0x%08X) left the stack unbalanced: SP %08X -> %08X\\n\",\n")
            f.write("                   target | 0x80000000u, from, saved[7], cpu->r[15]);\n")
            f.write("        }\n")
            f.write("        for (int i = 8; i <= 14 && abi_log < 50; i++) {\n")
            f.write("            if (cpu->r[i] != saved[i - 8]) {\n")
            f.write("                abi_log++;\n")
            f.write("                printf(\"[ABI] func_%08X (from 0x%08X) clobbered r%d: %08X -> %08X\\n\",\n")
            f.write("                       target | 0x80000000u, from, i, saved[i - 8], cpu->r[i]);\n")
            f.write("                break;\n")
            f.write("            }\n")
            f.write("        }\n")
            f.write("    }\n")
            f.write("#else\n")
            f.write("    if (fn) { fn(cpu); }\n")
            f.write("#endif\n")
            f.write("    else {\n")
            f.write("        /* BIOS/Boot ROM calls and null pointers are a no-op, but still\n")
            f.write("         * log them: a silently skipped callback is the classic cause of\n")
            f.write("         * a spin loop it was supposed to break. */\n")
            f.write("        sh4_unresolved_count++;\n")
            f.write("        if (unresolved_log < 100) {\n")
            f.write("            unresolved_log++;\n")
            f.write("            printf(\"[DISPATCH] unresolved call to 0x%08X (pr=0x%08X)\\n\",\n")
            f.write("                   cpu->pc, cpu->pr);\n")
            # Atelier (PHANTOM_DC_APPEL_NUL) : un appel à une adresse nulle
            # vient presque toujours d'une méthode C++ dont la table virtuelle
            # est vide. Registres, puis pour chacun qui désigne la mémoire, le
            # mot pointé (la table virtuelle d'un objet) et ses 8 entrées.
            # Lecture directe de la RAM (comme learned_table.c) : le
            # répartiteur est aussi lié sans le moteur complet (tests).
            f.write("            { extern char *getenv(const char *);\n")
            f.write("              if (cpu->pc < 0x1000u && cpu->ram && getenv(\"PHANTOM_DC_APPEL_NUL\")) {\n")
            f.write("                #define APPEL_NUL_MOT(a) ((((a) & 0x1FFFFFFFu) - 0x0C000000u) + 4u <= cpu->ram_size ? \\\n")
            f.write("                    (uint32_t)cpu->ram[((a) & 0x1FFFFFFFu) - 0x0C000000u] | (uint32_t)cpu->ram[((a) & 0x1FFFFFFFu) - 0x0C000000u + 1] << 8 | \\\n")
            f.write("                    (uint32_t)cpu->ram[((a) & 0x1FFFFFFFu) - 0x0C000000u + 2] << 16 | (uint32_t)cpu->ram[((a) & 0x1FFFFFFFu) - 0x0C000000u + 3] << 24 : 0u)\n")
            f.write("                for (int i = 0; i < 16; i++) printf(\"%sr%d=%08X\", i % 8 ? \" \" : \"[APPEL-NUL] \", i, cpu->r[i]), i % 8 == 7 ? printf(\"\\n\") : 0;\n")
            f.write("                for (int i = 0; i < 16; i++) {\n")
            f.write("                    uint32_t p = cpu->r[i] & 0x1FFFFFFFu;\n")
            f.write("                    if (p < 0x0C000000u || p >= 0x0D000000u) continue;\n")
            f.write("                    uint32_t t = APPEL_NUL_MOT(cpu->r[i]), q = t & 0x1FFFFFFFu;\n")
            f.write("                    printf(\"[APPEL-NUL]   r%d -> %08X\", i, t);\n")
            f.write("                    if (q >= 0x0C000000u && q < 0x0D000000u)\n")
            f.write("                        for (int k = 0; k < 8; k++) printf(\" %08X\", APPEL_NUL_MOT(t + 4u * k));\n")
            f.write("                    printf(\"\\n\");\n")
            f.write("                }\n")
            f.write("                #undef APPEL_NUL_MOT\n")
            f.write("              } }\n")
            f.write("        }\n")
            f.write("    }\n")
            f.write("    sh4_reloc = outer_reloc;\n")
            f.write("}\n\n")

            f.write("void sh4_jump_indirect(SH4CPU *cpu) {\n")
            f.write("    sh4_call_indirect(cpu);\n")
            f.write("}\n")

    # Une fonction traduite plus grande que ceci va seule dans son fichier,
    # compilé sans optimisation : clang -O1 passait des heures sur une fonction
    # de 9 Mo de Dino Crisis (26/11/2026), -O0 la compile en 14 s.
    GIANT_FUNCTION_CHARS = 1_000_000
    # Entry switches and dense label graphs can be expensive below 1 MB.
    GIANT_FUNCTION_ENTRIES = 256
    GIANT_FUNCTION_LABELS = 512
    # Des données prises pour du code (Vigilante 8 : une zone remplie de 0x4747)
    # donnent des milliers d'accès mémoire à la suite, sans un seul point
    # d'arrivée. Le temps de clang -O1 y croît plus vite que leur carré : 400
    # accès 4 s, 3310 accès 20 minutes pour un fichier de 0,7 Mo (12/12/2026).
    # Un programme écrit ou compilé n'a jamais de telles suites.
    GIANT_FUNCTION_STRAIGHT_ACCESSES = 512
    _ACCES_OU_ARRIVEE = re.compile(r'^L_[0-9A-Fa-f]{8}:|\bsh4_(?:read|write)(?:8|16|32|64)\(', re.M)

    @classmethod
    def longest_straight_accesses(cls, code):
        """Le plus grand nombre d'accès mémoire entre deux points d'arrivée."""
        longest = run = 0
        for match in cls._ACCES_OU_ARRIVEE.finditer(code):
            run = 0 if match.group().startswith('L_') else run + 1
            longest = max(longest, run)
        return longest

    @classmethod
    def is_giant_function(cls, code):
        if len(code) > cls.GIANT_FUNCTION_CHARS:
            return True
        if cls.longest_straight_accesses(code) > cls.GIANT_FUNCTION_STRAIGHT_ACCESSES:
            return True
        entries = len(re.findall(r'^    case 0x[0-9A-Fa-f]{8}u: goto L_', code, re.M))
        labels = len(re.findall(r'^L_[0-9A-Fa-f]{8}:', code, re.M))
        return entries > cls.GIANT_FUNCTION_ENTRIES or labels > cls.GIANT_FUNCTION_LABELS
    LIGHT_LIST = "compilation-legere.txt"

    LIGHT_ENTRY = "phantom_entree_lourde"

    @classmethod
    def guaranteed_tail_calls(cls, code):
        """Sans optimisation, « func_X(cpu); return; » resterait un appel : la
        pile grossirait à chaque tour d'une boucle qui traverse des fonctions.
        musttail en fait un vrai saut à tout niveau d'optimisation, mais exige
        la même signature des deux côtés. Les fonctions à plusieurs entrées,
        « impl_X(SH4CPU *cpu, uint32_t entry) », prennent donc ici leur entrée
        dans une variable du fichier, lue dès leur début : tout le fichier n'a
        plus que des fonctions (SH4CPU *cpu), et chaque saut terminal, porte
        d'entrée comprise, devient un musttail."""
        entry = cls.LIGHT_ENTRY
        code = re.sub(r'^(static void impl_[0-9A-Fa-f]{8})\(SH4CPU \*cpu, uint32_t entry\) \{',
                      lambda m: f"{m.group(1)}(SH4CPU *cpu) {{\n    uint32_t entry = {entry};", code, flags=re.M)
        # Portes d'entrée « { impl_X(cpu, 0x..u); } » : saut garanti.
        code = re.sub(r'\{ (impl_[0-9A-Fa-f]{8})\(cpu, ([^;()]+)\); \}',
                      lambda m: f"{{ {entry} = {m.group(2)}; __attribute__((musttail)) return {m.group(1)}(cpu); }}", code)
        # Tout autre appel d'une impl garde sa valeur d'entrée.
        code = re.sub(r'\b(impl_[0-9A-Fa-f]{8})\(cpu, ([^;()]+)\)',
                      lambda m: f"({entry} = {m.group(2)}, {m.group(1)}(cpu))", code)
        out = []
        lines = code.split("\n")
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.startswith(' '):
                if line.strip() == "sh4_jump_indirect(cpu);" and i + 1 < len(lines) and lines[i + 1].strip() == "return;":
                    out.append(line.replace("sh4_jump_indirect(cpu);", "__attribute__((musttail)) return sh4_jump_indirect(cpu);"))
                    i += 2
                    continue
                line = re.sub(r'\b(func_[0-9A-Fa-f]{8})\(cpu\); return;', r'__attribute__((musttail)) return \1(cpu);', line)
                # recompile_function emits this only for a terminal fall-through.
                line = re.sub(r'^(\s+)(func_[0-9A-Fa-f]{8})\(cpu\); /\* fall-through \*/$',
                              r'\1__attribute__((musttail)) return \2(cpu); /* fall-through */', line)
            out.append(line)
            i += 1
        return f"#include <stdint.h>\nstatic uint32_t {entry};\n\n" + "\n".join(out)

    # --stable-files : fichiers d'environ 128 fonctions (assez pour occuper
    # tous les cœurs), jamais plus de 512.
    STABLE_TARGET_FUNCTIONS = 128
    STABLE_MAX_FUNCTIONS = 512

    @classmethod
    def stable_boundary(cls, addr):
        """Vrai si un fichier se termine après la fonction à addr. Ne dépend que
        de l'adresse : une fonction ajoutée ailleurs ne déplace aucune frontière."""
        mixed = ((addr >> 1) * 2654435761) & 0xFFFFFFFF
        return (mixed >> 16) % cls.STABLE_TARGET_FUNCTIONS == 0

    @staticmethod
    def own_declarations(code):
        """Déclarations des seules fonctions nommées dans code : sans l'en-tête
        commun game_functions.h, qui change à chaque fonction ajoutée et ferait
        tout recompiler."""
        names = sorted(set(re.findall(r'\bfunc_[0-9A-Fa-f]{8}\b', code)))
        return ("void sh4_call_indirect(SH4CPU *cpu);\n"
                "void sh4_jump_indirect(SH4CPU *cpu);\n"
                "void (*phantom_checked_native_tail(SH4CPU *cpu))(SH4CPU*);\n"
                + "".join(f"void {name}(SH4CPU *cpu);\n" for name in names))

    def recompile_stable(self, output_dir):
        """Comme recompile_all, pour l'apprentissage : entre deux essais du jeu,
        seuls les fichiers dont le contenu change sont recompilés
        (apprentissage.sync_tree). Chaque fichier se termine à une frontière
        stable_boundary et porte l'adresse de sa dernière fonction ; le dernier
        s'appelle game_code_fin.c. Une fonction découverte ne change donc que
        son fichier (et celui d'avant, dont la dernière fonction continue dans
        la nouvelle)."""
        os.makedirs(output_dir, exist_ok=True)
        addresses = sorted(self.functions)
        plan, chunk = [], []
        for addr, next_addr in zip(addresses, addresses[1:] + [None]):
            chunk.append((addr, next_addr))
            if self.stable_boundary(addr) or len(chunk) >= self.STABLE_MAX_FUNCTIONS:
                plan.append((f"{addr:08X}", chunk))
                chunk = []
        if chunk:
            plan.append(("fin", chunk))

        light_files, proofs = [], []
        for heavy, file_proofs in self._write_stable_files(output_dir, plan):
            for name, message in heavy:
                light_files.append(name)
                print(message)
            proofs += file_proofs

        with open(os.path.join(output_dir, self.LIGHT_LIST), 'w') as f:
            f.write("".join(name + "\n" for name in light_files))
        self.write_emission_identity(output_dir, proofs)
        print(f"Total: {len(plan)} source files (stable), {len(addresses)} functions")
        return len(plan)

    def _write_stable_files(self, output_dir, plan):
        """write_stable_file pour chaque fichier, résultats dans l'ordre du plan.

        Un fichier ne dépend que de ses fonctions : avec --jobs, chacun est
        écrit par un autre processus. Toy Story 2 passait 2 min 20 par tour
        d'apprentissage à écrire sur un seul cœur (13/12/2026)."""
        jobs = min(JOBS, len(plan))
        if jobs < 2:
            return [self.write_stable_file(output_dir, name, members) for name, members in plan]
        from concurrent.futures import ProcessPoolExecutor
        etat = pickle.dumps(({name: globals()[name] for name in OPTIONS}, self.__dict__), pickle.HIGHEST_PROTOCOL)
        with ProcessPoolExecutor(jobs, initializer=_preparer_ouvrier, initargs=(etat,)) as equipe:
            # Les plus gros d'abord : le dernier à finir fixe l'attente.
            taille = lambda i: sum(self.functions[addr]['end'] - addr for addr, _ in plan[i][1])
            travaux = {i: equipe.submit(_ecrire_en_ouvrier, output_dir, *plan[i])
                       for i in sorted(range(len(plan)), key=taille, reverse=True)}
            return [travaux[i].result() for i in range(len(plan))]

    def write_stable_file(self, output_dir, name, members):
        """Un fichier de recompile_stable ; members : (fonction, suivante).
        Rend les fonctions géantes mises à part et les preuves des fonctions."""
        includes = ("/* Auto-generated - DO NOT EDIT */\n"
                    "#include \"recompiler/sh4_cpu.h\"\n"
                    "#include <math.h>\n\n")
        body, heavy_files, proofs = [], [], []
        for addr, next_addr in members:
            code = self.recompile_function(addr, self.functions[addr], next_func_addr=next_addr)
            identity = self.emission_identities.pop(addr, None)
            if identity:
                proofs.append(self._proof(addr, identity))
            if code and self.is_giant_function(code):
                heavy_name = f"game_code_lourd_{addr:08X}.c"
                heavy = self.output_code(code, heavy=True)
                with open(os.path.join(output_dir, heavy_name), 'w') as heavy_file:
                    heavy_file.write(includes + self.own_declarations(heavy) + heavy + "\n")
                heavy_files.append((heavy_name, f"  Giant function 0x{addr:08X} ({len(code) // 1024} KB) -> {heavy_name}, built without optimisation"))
            elif code:
                body.append(self.output_code(code) + "\n\n")
        text = "".join(body)
        with open(os.path.join(output_dir, f"game_code_{name}.c"), 'w') as f:
            f.write(f"/* Functions 0x{members[0][0]:08X} - 0x{members[-1][0]:08X} */\n")
            f.write(includes + self.own_declarations(text) + "\n" + text)
        return heavy_files, proofs

    def recompile_all(self, output_dir, batch_size=500):
        """Recompile all functions, split into multiple source files."""
        if STABLE_FILES:
            return self.recompile_stable(output_dir)
        os.makedirs(output_dir, exist_ok=True)

        sorted_funcs = sorted(self.functions.items())
        file_idx = 0
        func_idx = 0
        total_funcs = len(sorted_funcs)
        light_files = []
        header = ("/* Auto-generated - DO NOT EDIT */\n"
                  "#include \"recompiler/sh4_cpu.h\"\n"
                  "#include \"game/game_functions.h\"\n"
                  "#include <math.h>\n\n")

        while func_idx < total_funcs:
            batch = sorted_funcs[func_idx:func_idx + batch_size]
            filepath = os.path.join(output_dir, f"game_code_{file_idx:03d}.c")

            with open(filepath, 'w') as f:
                f.write(f"/* Auto-generated - DO NOT EDIT */\n")
                f.write(f"/* Functions 0x{batch[0][0]:08X} - 0x{batch[-1][0]:08X} */\n")
                f.write(f"#include \"recompiler/sh4_cpu.h\"\n")
                f.write(f"#include \"game/game_functions.h\"\n")
                f.write(f"#include <math.h>\n\n")

                for batch_idx, (addr, info) in enumerate(batch):
                    # Determine next function address for fall-through
                    global_idx = func_idx + batch_idx
                    next_addr = None
                    if global_idx + 1 < total_funcs:
                        next_addr = sorted_funcs[global_idx + 1][0]
                    code = self.recompile_function(addr, info, next_func_addr=next_addr)
                    if code and self.is_giant_function(code):
                        name = f"game_code_{file_idx:03d}_lourd_{addr:08X}.c"
                        with open(os.path.join(output_dir, name), 'w') as heavy:
                            heavy.write(header + self.output_code(code, heavy=True) + "\n")
                        light_files.append(name)
                        print(f"  Giant function 0x{addr:08X} ({len(code) // 1024} KB) -> {name}, built without optimisation")
                    elif code:
                        f.write(self.output_code(code))
                        f.write("\n\n")

            print(f"  Generated {filepath} ({len(batch)} functions)")
            func_idx += batch_size
            file_idx += 1

        with open(os.path.join(output_dir, self.LIGHT_LIST), 'w') as f:
            f.write("".join(name + "\n" for name in light_files))
        self.write_emission_identity(output_dir)
        print(f"Total: {file_idx} source files, {total_funcs} functions")
        return file_idx


IRQ_ON_SR = False
# Instructions qui sortent d'une boucle « sans mémoire » ou y font autre chose qu'attendre.
def _decode_sh4():
    """Le décodeur du désassembleur voisin (tools/sh4_disasm.py)."""
    tools = os.path.dirname(os.path.abspath(__file__))
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from sh4_disasm import decode_sh4
    return decode_sh4


def TICK_SI(oui):
    return 'sh4_tour_sans_memoire(cpu); ' if oui else ''


BOUCLE_INTERDITS = {'jsr', 'jmp', 'bsr', 'bsrf', 'braf', 'rts', 'rte', 'trapa', 'sleep', '.word'}
RUNTIME_LITERALS = False
# Stronger, explicit mode for loaded modules with virtual-address fixups.
# Keep the historical selective --runtime-literals policy unchanged.
RUNTIME_PC_LITERALS = False
GUARDED_NATIVE_CALLS = False
SP_LOADS = False
SETJMP_SITES = False
# --setjmp-externes : routines setjmp d'un autre programme, que ce code appelle.
SETJMP_EXTERNES = frozenset()
RELOCATABLE = False
# --stable-files : découpage pour l'apprentissage (SH4Recompiler.recompile_stable).
STABLE_FILES = False
# --continue-past-end : la dernière fonction continue après le binaire, par
# son relais (SH4Recompiler.recompile_function).
CONTINUE_PAST_END = False
# Sauts déjà décodés, par instruction (SH4Recompiler._flow).
_FLOW = {}
# --jobs n : écriture des fichiers C sur n cœurs (SH4Recompiler.recompile_stable).
JOBS = 1
# Text added to PC-relative addresses under --relocatable.
RELOC_TEXT = ' + sh4_reloc'


def _code_reloc():
    """Adresses de code constantes (PR d'un appel, base de BRAF/BSRF) sous
    --relocatable : celles de l'endroit où le code tourne. Windows CE exécute
    ses modules à leur adresse virtuelle (0x01E0D830 pour coredll), traduits à
    leur place physique (0x8C042830) ; en mode utilisateur, sauter à l'adresse
    P1 est une erreur d'adresse, et le noyau tuait la tâche (Sega Rally 2)."""
    return RELOC_TEXT if RELOCATABLE else ''


def load_entries(path):
    """Read an --entries file: one address per line, '#' starts a comment.

    Only the first token counts, so lines pasted from a run's
    `[DISPATCH] unresolved call to 0x...` log work once trimmed to the address.
    """
    out = set()
    with open(path) as f:
        for line in f:
            tok = line.split('#', 1)[0].split()
            if tok:
                out.add(int(tok[0], 0))
    return out


def main():
    # Une traduction ne fabrique presque aucun cycle : chercher des déchets
    # parmi des millions d'objets vivants prenait un sixième du temps.
    gc.disable()
    # Parse arguments
    positional = []
    base_addr = LOAD_ADDR
    entries = set()
    args = iter(sys.argv[1:])
    for arg in args:
        if arg == '--base':
            base_addr = int(next(args), 0)
        elif arg == '--entries':
            entries |= load_entries(next(args))
        elif arg == '--irq-on-sr':
            global IRQ_ON_SR
            IRQ_ON_SR = True
        elif arg == '--runtime-literals':
            global RUNTIME_LITERALS
            RUNTIME_LITERALS = True
        elif arg == '--runtime-pc-literals':
            global RUNTIME_PC_LITERALS
            RUNTIME_PC_LITERALS = True
        elif arg == '--sp-loads':
            global SP_LOADS
            SP_LOADS = True
        elif arg == '--setjmp-sites':
            global SETJMP_SITES
            SETJMP_SITES = True
        elif arg == '--setjmp-externes':
            global SETJMP_EXTERNES
            SETJMP_EXTERNES = frozenset(int(x, 16) for x in next(args).split(','))
        elif arg == '--guarded-native-calls':
            global GUARDED_NATIVE_CALLS
            GUARDED_NATIVE_CALLS = True
        elif arg == '--relocatable':
            global RELOCATABLE
            RELOCATABLE = True
        elif arg == '--stable-files':
            global STABLE_FILES
            STABLE_FILES = True
        elif arg == '--jobs':
            global JOBS
            JOBS = int(next(args))
        elif arg == '--continue-past-end':
            global CONTINUE_PAST_END
            CONTINUE_PAST_END = True
        else:
            positional.append(arg)

    binary_path = positional[0] if len(positional) > 0 else "disc_extract/1ST_READ.BIN"
    output_dir = positional[1] if len(positional) > 1 else "src/game"
    header_dir = positional[2] if len(positional) > 2 else "include/game"

    print(f"Loading {binary_path}...")
    with open(binary_path, 'rb') as f:
        data = f.read()

    print(f"Binary: {len(data):,} bytes")
    print(f"Base address: 0x{base_addr:08X}")

    recompiler = SH4Recompiler(data, base_addr, entries)

    print("Finding functions...")
    recompiler.find_functions()

    print("Generating function header...")
    os.makedirs(header_dir, exist_ok=True)
    recompiler.generate_header(os.path.join(header_dir, "game_functions.h"))

    print("Generating dispatch table...")
    os.makedirs(output_dir, exist_ok=True)
    recompiler.generate_dispatch_table(os.path.join(output_dir, "dispatch_table.c"))

    print("Recompiling functions to C...")
    num_files = recompiler.recompile_all(output_dir)

    print(f"\nStatic recompilation complete!")
    print(f"  Functions: {len(recompiler.functions)}")
    print(f"  Mid-function entries: {len(getattr(recompiler, 'mid_entry_addrs', ()))}")
    print(f"  Source files: {num_files}")
    print(f"  Output: {output_dir}/")


if __name__ == '__main__':
    main()
