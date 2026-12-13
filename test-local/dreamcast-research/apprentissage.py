"""What a Dreamcast disc needs, found by running it rather than written by hand.

The boot program is translated as before. The compiler then runs the result
hidden, presses Start and A, and the engine writes down every call to code it
has no translation for, with a copy of the RAM holding it (pal-prototype/learn.c).
That code is translated in turn and the game built again, until a run finds
nothing new. What was learned is kept per disc, so the next compilation starts
from it.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import sys
# Shared with the static recompiler CLI in its real installed layout.
_identity_tools = Path(__file__).resolve().parent / 'dcrecomp/tools'
if _identity_tools.is_dir() and str(_identity_tools) not in sys.path:
    sys.path.insert(0, str(_identity_tools))
from emission_identity import FORMAT, FILENAME, GATE_POLICY, registry_from_metadata, write_table, add_checked_tail_resolver
import wince_loaded_modules as wince_loaded

SIGNATURE_BYTES = 32
MAX_BLOCK_TARGETS = 4096

# Interrupt dispatcher of Sega's Katana library, which most Dreamcast games
# link. Register numbers and the call offset vary between titles; checked on
# Crazy Taxi, House of the Dead 2, Grandia II and Soulcalibur (Europe).
_KATANA_IRQ = bytes.fromhex('e62fd62fc62fb62fa62f962f862f224f2edcc26dd36326de08e888230689c7bc09000364482401890b4e0900d36220e4')
_KATANA_MASK = bytes.fromhex('fffffffffffffffffffffffffffffffffff00ff00ffffffffff00fffffff00f0ffffffffffffffffffffffff0fffffff')
_KATANA_PATTERN = bytes(b & m for b, m in zip(_KATANA_IRQ, _KATANA_MASK))


def find_katana_irq(boot: bytes, base: int = 0x8c010000) -> int | None:
    first = _KATANA_PATTERN[:16]
    hits = []
    start = 0
    while True:
        off = boot.find(first, start)
        if off < 0: break
        start = off + 2
        if off & 1: continue
        window = boot[off:off+len(_KATANA_PATTERN)]
        if len(window) == len(_KATANA_PATTERN) and all(w & m == p for w, m, p in zip(window, _KATANA_MASK, _KATANA_PATTERN)):
            hits.append(base + off)
    return hits[0] if len(hits) == 1 else None


def plausible_entry(data: bytes, off: int, from_disc: bool, virtuel: int | None = None) -> bool:
    """Whether a call target looks like code rather than a stray pointer.

    Calls made with corrupted registers land in data; learning those would
    compile tables and stacks as programs. A program read from the disc must
    start with decodable instructions, not empty words or invalid opcodes. RAM copied around an
    address with no disc read behind it must start like a function: a
    register push, a return-address push, a stack adjustment or a jump stub.

    virtuel : adresse virtuelle de data[0] pour une capture faite par les pages
    d'un processus Windows CE (learn.c) ; voir _apres_reserve.
    """
    if off < 0 or off & 1 or off + 4 > len(data): return False
    ops = [int.from_bytes(data[off+i:off+i+2], 'little') for i in range(0, 16, 2) if off+i+2 <= len(data)]
    if len(ops) < 2 or ops[0] in (0x0000, 0xFFFF) or ops[1] in (0x0000, 0xFFFF): return False
    if from_disc:
        # A disc read proves the bytes' origin, not that every byte is code.
        # Do not compile a corrupt callback into an asset/literal table.
        # Stop after a real terminal branch and its delay slot: a small leaf
        # can be followed immediately by a pool that must not be decoded.
        import sys
        tools = str(Path(__file__).resolve().parent / 'dcrecomp' / 'tools')
        if tools not in sys.path: sys.path.insert(0, tools)
        from sh4_disasm import decode_sh4
        for index, op in enumerate(ops[:4]):
            mnemonic = decode_sh4(op, off + index * 2)[0]
            if mnemonic == '.word': return False
            if mnemonic in ('rts', 'rte', 'bra', 'jmp', 'braf'):
                return index + 1 < len(ops) and decode_sh4(ops[index+1], off+(index+1)*2)[0] != '.word'
        return len(ops) >= 4
    if any((o & 0xFF0F) == 0x2F06 or o in (0x4F22, 0x4F12) or (o & 0xFF80) == 0x7F80
           or (o & 0xF0FF) == 0x402B for o in ops[:4]):
        return True
    # Une fonction feuille appelée par pointeur ne sauvegarde rien. Rainbow Six
    # appelle 0x8C3028E0 (mov.w @(disp,PC),r0 ; mov #30,r3 ; ...), juste après
    # le bourrage qui aligne les fonctions : écartée, elle n'était jamais
    # apprise et le jeu restait figé (02/12/2026). Il faut qu'elle suive la fin
    # d'une fonction (rts et son délai) ou un bourrage (0 ou nop), et que ses
    # huit premiers mots soient tous des instructions.
    if off >= 4 and len(ops) == 8 and 0 not in ops:
        avant, juste_avant = (int.from_bytes(data[off-4+i:off-2+i], 'little') for i in (0, 2))
        # Ou rts, son délai, puis un seul mot de bourrage qui aligne la fonction
        # sur 4 octets. Sega Rally 2 appelle ainsi 0x01AEA230 (tst r5,r5 ; bt
        # ...) depuis son programme : écartée, elle restait le seul appel non
        # résolu et le jeu ne rendait aucune image (03/12/2026).
        apres_rts_aligne = (off >= 6 and juste_avant in (0x0000, 0x0009)
                            and int.from_bytes(data[off-6:off-4], 'little') == 0x000B)
        if (avant == 0x000B or (avant in (0x0000, 0x0009) and juste_avant in (0x0000, 0x0009))
                or apres_rts_aligne):
            import sys
            tools = str(Path(__file__).resolve().parent / 'dcrecomp' / 'tools')
            if tools not in sys.path: sys.path.insert(0, tools)
            from sh4_disasm import decode_sh4
            if all(decode_sh4(o, off + 2 * i)[0] != '.word' for i, o in enumerate(ops)):
                return True
    if virtuel is not None and _apres_reserve(data, off, virtuel, ops):
        return True
    if virtuel is not None and _apres_retour_constant(data, off, virtuel, ops):
        return True
    # A trampoline: a few loads and an RTE or RTS, with no empty word before
    # it. Crazy Taxi's boot stub leaves the game through one it copies to
    # 0x8C00FA20 (four loads, then RTE to the game's entry).
    for o in ops:
        if o in (0x0000, 0xFFFF): return False
        if o in (0x002B, 0x000B): return True
    return False


def _apres_retour_constant(data: bytes, off: int, virtuel: int, ops: list[int]) -> bool:
    """Leaf after a proved constant-return function and its single literal.

    SH-4 compilers can emit MOV.L @(PC),R0; RTS; NOP, alignment, one
    four-byte return constant, then the next function. Require the exact
    PC-relative literal reference and eight decoded candidate instructions;
    merely preceding an arbitrary constant does not establish a boundary.
    """
    if (off < 10 or (virtuel + off) & 3 or len(ops) != 8
            or any(op in (0, 0xFFFF) for op in ops)):
        return False
    literal = off - 4
    word = lambda index: int.from_bytes(data[index:index + 2], 'little')
    boundary = False
    for start in (off - 10, off - 12):
        if start < 0:
            continue
        load = word(start)
        if load & 0xFF00 != 0xD000 or word(start + 2) != 0x000B or word(start + 4) != 0x0009:
            continue
        destination = ((virtuel + start + 4) & ~3) + (load & 255) * 4
        if destination != virtuel + literal:
            continue
        if any(word(index) not in (0, 0x0009) for index in range(start + 6, literal, 2)):
            continue
        boundary = True
        break
    if not boundary:
        return False
    import sys
    tools = str(Path(__file__).resolve().parent / 'dcrecomp/tools')
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from sh4_disasm import decode_sh4
    return all(decode_sh4(op, virtuel + off + 2 * i)[0] != '.word' for i, op in enumerate(ops))


# Rayon autour d'une fonction dans lequel les mots de sa réserve de constantes
# désignent le même module (code, données, chaînes) : 256 Ko.
VOISINAGE_MODULE = 0x40000


def _apres_reserve(data: bytes, off: int, virtuel: int, ops: list[int]) -> bool:
    """Fonction feuille d'un module Windows CE placée juste après la réserve de
    constantes de la fonction précédente.

    Le compilateur range cette réserve (adresses du même module, parfois une
    constante de 16 bits suivie d'un nop d'alignement) après le RTS ; la
    fonction suivante, si elle ne sauvegarde rien, commence directement après.
    Sega Rally 2 appelle ainsi 0x01C311F4 et 0x01BF18C0 (02/12/2026) :
    écartées, elles revenaient à chaque essai et l'appel restait sans code.
    Exigé : adresse alignée sur 4, deux mots longs juste avant qui désignent le
    même module, un premier mot long qui n'en désigne pas (une table
    d'adresses n'est pas une fonction), huit premiers mots tous des
    instructions. Seulement quand l'adresse virtuelle est connue."""
    adresse = (virtuel + off) & 0xFFFFFFFF
    if adresse & 3 or off < 12 or len(ops) != 8 or any(o in (0x0000, 0xFFFF) for o in ops):
        return False
    mot = lambda o: int.from_bytes(data[o:o + 4], 'little')
    proche = lambda valeur: abs(valeur - adresse) < VOISINAGE_MODULE
    if proche(mot(off)):
        return False
    fin = off - 4
    if not proche(mot(fin)) and mot(fin) >> 16 == 0x0009:
        fin -= 4      # constante de 16 bits, puis nop d'alignement
    if fin < 4 or not (proche(mot(fin)) and proche(mot(fin - 4))):
        return False
    import sys
    tools = str(Path(__file__).resolve().parent / 'dcrecomp' / 'tools')
    if tools not in sys.path: sys.path.insert(0, tools)
    from sh4_disasm import decode_sh4
    return all(decode_sh4(o, adresse + 2 * i)[0] != '.word' for i, o in enumerate(ops))


def _dans_du_code(data: bytes, off: int, base: int = 0, debut: bool = False) -> bool:
    """Cible d'un appel, dans du code qui se lit d'un bout à l'autre.

    La bibliothèque Katana masque les interruptions par une fonction feuille
    (stc sr,r0 ; mov.w ...) placée après un « jmp @r1 » final : Jet Set Radio
    (0x8C28EFD8) et Quake III (0x8C1169CC) l'appellent, et aucun n'allait plus
    loin. Jet Set Radio appelle aussi 0x8C272A4C, juste après la réserve de
    constantes de la fonction précédente, et Quake III saute au milieu d'une
    copie déroulée (0x8C0C4586). Écartées faute de sauvegarde de registres,
    elles revenaient à chaque essai (12/12/2026). Jet Set Radio lit aussi ses
    flottants par mova : la réserve avant 0x8C08A928 et 0x8C0FF920 en contient.

    Exigé : en remontant, uniquement des instructions jusqu'à la fin d'une
    autre fonction ou d'une branche (saut sans retour et son délai), suivie au
    plus de bourrage et de constantes que le code précédent lit vraiment ; en
    avançant, uniquement des instructions jusqu'à un saut sans retour et son
    délai, jamais une constante lue par ce code. Un registre abîmé tombe dans
    des données, qui ne passent pas les deux. base : adresse de data[0], qui
    n'est pas toujours celle d'un mot long. debut : seulement juste après la
    limite, jamais au milieu d'une fonction."""
    phase = base & 2
    if off & 1 or off < 4 or off + 4 > len(data): return False
    tools = str(Path(__file__).resolve().parent / 'dcrecomp' / 'tools')
    if tools not in sys.path: sys.path.insert(0, tools)
    from sh4_disasm import decode_sh4
    def mot(o): return int.from_bytes(data[o:o + 2], 'little') if 0 <= o <= len(data) - 2 else 0
    def valide(o): return mot(o) not in (0x0000, 0xFFFF) and decode_sh4(mot(o), 0)[0] != '.word'
    def sans_retour(op):      # rts, rte, jmp @Rn, braf Rn, bra
        return op in (0x000B, 0x002B) or op & 0xF0FF in (0x402B, 0x0023) or op & 0xF000 == 0xA000
    def constantes(o):          # ce que lit l'instruction en o
        op = mot(o)
        if op & 0xF000 == 0xD000 or op & 0xFF00 == 0xC700:     # mov.l, ou mova des flottants
            la = ((o + phase + 4) & ~3) - phase + (op & 0xFF) * 4
            return (la, la + 2)
        return (o + 4 + (op & 0xFF) * 2,) if op & 0xF000 == 0x9000 else ()
    lues = set()
    for o in range(max(0, off - 4096) & ~1, off, 2):
        if o not in lues: lues.update(constantes(o))   # une constante n'est pas une instruction
    if off in lues: return False
    o, avant, reserve = off, 0, False
    while True:
        if o < 4 or off - o > 2048: return False
        if (sans_retour(mot(o - 4)) and valide(o - 2) and o - 4 not in lues and o - 2 not in lues): break
        if o - 2 in lues or mot(o - 2) == 0x0000: reserve = True
        elif mot(o - 2) != 0x0009:
            if reserve or not valide(o - 2): return False
            if debut: return False
            avant += 1
        o -= 2
    for n in range(1024):
        o = off + 2 * n
        if o in lues or not valide(o): return False
        if sans_retour(mot(o)):
            return o + 2 not in lues and valide(o + 2) and (not avant or avant + n + 2 >= 8)
        lues.update(constantes(o))
    return False


def cible_appelee(data: bytes, cible: int, base: int, from_disc: bool, virtuel: int | None = None) -> bool:
    """Une cible qu'un essai a vraiment vu appeler : plausible_entry, ou du
    code lisible d'un bout à l'autre (_dans_du_code). Les recherches de
    constantes et de tables gardent plausible_entry, plus prudente : elles
    n'ont pas vu d'appel."""
    return plausible_entry(data, cible - base, from_disc, virtuel) or (
        virtuel is None and not from_disc and _dans_du_code(data, cible - base, base))


def _function_start(boot: bytes):
    """Whether an offset of the main program can start a function: it starts
    like one (a push, a stack adjustment, a jump stub), or it sits right after
    the end of another (RTS or a jump that does not come back, nop padding, or
    a literal pool after them) and does not start with empty words.

    Never inside a literal pool: an address the program reads as a constant
    is data. BRA does not end a function here - pools are full of register
    addresses whose upper half reads as one (0xA05F...), and that sent an
    entry into Maple code's pool at 0x8C0D00FC that stopped House's VBlank."""
    def half(o): return int.from_bytes(boot[o:o+2], 'little') if 0 <= o < len(boot) - 1 else None
    pool = set()
    for o in range(0, len(boot) - 1, 2):
        op = half(o)
        if op & 0xF000 == 0xD000:
            la = ((o + 4) & ~3) + (op & 0xFF) * 4; pool.update((la, la + 2))
        elif op & 0xF000 == 0x9000:
            pool.add(o + 4 + (op & 0xFF) * 2)
    def ends(op):   # RTS, or a jump that does not come back: JMP @Rn
        return op is not None and (op == 0x000B or op & 0xF0FF == 0x402B)
    def after_function(o):
        if ends(half(o - 4)) or half(o - 2) == 0x0009: return True
        return not o & 3 and any(ends(half(o - k - 4)) for k in range(4, 64, 4))
    import sys
    tools = str(Path(__file__).resolve().parent / 'dcrecomp' / 'tools')
    if tools not in sys.path: sys.path.insert(0, tools)
    from sh4_disasm import decode_sh4
    def decodes(o):  # four real SH-4 instructions: 0x0100 is none (House's Maple pool)
        return all(half(o + 2 * k) is not None and decode_sh4(half(o + 2 * k), 0)[0] != '.word' for k in range(4))
    return lambda o: o not in pool and decodes(o) and (plausible_entry(boot, o, False)
                                                       or (plausible_entry(boot, o, True) and after_function(o)))


def code_constants(boot: bytes, base: int = 0x8C010000) -> set[int]:
    """Main-program functions the main program itself names in a constant.

    A task, a callback or a state handler is installed by loading its address
    from a literal pool (MOV.L @(disp,PC)) and storing it, never by calling
    it, so no call leads the translator there: House of the Dead 2's task
    functions turned up one per hidden run, the action stopping each time on
    the next one. A loaded constant that points at a function start is one.
    Pareil pour un programme lu sur le disque (base = son adresse) : les tâches
    de ses zombies et de ses scènes s'installent de la même façon - non
    traduites, un zombie restait invisible et la scène suivante ne venait pas."""
    lo = base & 0x1FFFFFFF
    hi = lo + len(boot)
    good = _function_start(boot)
    found = set()
    for o in range(0, len(boot) - 1, 2):
        op = int.from_bytes(boot[o:o+2], 'little')
        if op & 0xF000 != 0xD000: continue
        la = ((o + 4) & ~3) + (op & 0xFF) * 4
        if la + 4 > len(boot): continue
        a = int.from_bytes(boot[la:la+4], 'little') & 0x1FFFFFFF
        if lo <= a < hi and not a & 1 and good(a - lo):
            found.add(a | 0x80000000)
    return found


def fonctions_apres_fin(data: bytes, base: int = 0x8C010000) -> set[int]:
    """Débuts de fonction qui suivent la fin d'une autre, sans rien qui les désigne.

    Une fonction que seul un autre programme appelle (le module d'un niveau, une
    table remplie en jouant) n'a ni appel ni constante dans ce programme : il
    fallait qu'un essai l'atteigne. Un niveau que l'essai ne joue pas s'arrêtait
    donc chez le joueur. Or leur place se lit : après un saut sans retour et son
    délai, des constantes et du bourrage. 482 des 512 fonctions que Sonic
    Adventure n'apprenait qu'en jouant commencent là, 300 sur 306 chez Tony
    Hawk's Pro Skater 2, 260 sur 266 chez Vigilante 8 (13/12/2026).

    Exigé, comme _dans_du_code : uniquement des instructions, jamais une
    constante lue par le programme, jusqu'à un autre saut sans retour et son
    délai. Une adresse où une branche du programme arrive est d'ordinaire le
    milieu d'une fonction : elle doit commencer par empiler un registre. Du
    bourrage seul ne prouve pas une fin : il faut qu'il aligne la suite sur 16
    octets et qu'elle touche à la pile dans ses quatre premières instructions."""
    import struct
    n = len(data) // 2
    mots = struct.unpack(f'<{n}H', data[:2 * n])
    valide, phase, bourrage = _instructions_valides(), base & 2, (0x0000, 0x0009, 0x0900)
    def lues(sauf):
        trouvees = set()
        for i, op in enumerate(mots):
            if i in sauf: continue
            if op & 0xF000 == 0xD000 or op & 0xFF00 == 0xC700:     # mov.l, ou mova des flottants
                la = (((2 * i + phase + 4) & ~3) - phase) // 2 + (op & 0xFF) * 2
                trouvees.update((la, la + 1))
            elif op & 0xF000 == 0x9000:
                trouvees.add(i + 2 + (op & 0xFF))
        return trouvees
    constantes = lues(lues(()))   # une constante qui se lit comme un chargement n'en est pas un
    def arrivee(i):               # où va la branche directe en i
        op = mots[i]
        if op & 0xE000 == 0xA000: return i + 2 + ((op & 0xFFF) ^ 0x800) - 0x800
        return i + 2 + ((op & 0xFF) ^ 0x80) - 0x80 if op & 0xF900 == 0x8900 else None
    cibles = {arrivee(i) for i in range(n) if i not in constantes}
    def sans_retour(op):          # rts, rte, jmp @Rn, braf Rn, bra
        return op in (0x000B, 0x002B) or op & 0xF0FF in (0x402B, 0x0023) or op & 0xF000 == 0xA000
    def fin(i):                   # un saut sans retour et son délai
        if not sans_retour(mots[i]) or i in constantes or i + 1 in constantes or i + 1 >= n: return False
        if not valide[mots[i + 1]] or sans_retour(mots[i + 1]): return False
        cible = arrivee(i)
        return cible is None or (0 <= cible < n and cible not in constantes and valide[mots[cible]])
    def complete(i):
        for k in range(i, min(n, i + 1024)):
            if k in constantes or not valide[mots[k]]: return False
            if sans_retour(mots[k]): return fin(k)
        return False
    def empile(op): return op & 0xFF0F == 0x2F06 or op == 0x4F22
    trouves, i = set(), 0
    while i < n - 1:
        apres = fin(i)
        if not apres and (i in constantes or mots[i] not in bourrage or mots[i + 1] not in bourrage):
            i += 1
            continue
        i += 2
        while i < n and (i in constantes or mots[i] in bourrage): i += 1
        if i >= n: break
        debut = empile(mots[i]) or i not in cibles and (apres or not (base + 2 * i) & 15 and any(
            empile(op) or op & 0xFF80 == 0x7F80 for op in mots[i:i + 4]))
        if debut and complete(i): trouves.add(base + 2 * i)
    return trouves


def _instructions_valides(_memoire=[]) -> list[bool]:
    """Pour chaque mot de 16 bits : est-ce une instruction (ni vide, ni inconnue) ?"""
    if not _memoire:
        tools = str(Path(__file__).resolve().parent / 'dcrecomp' / 'tools')
        if tools not in sys.path: sys.path.insert(0, tools)
        from sh4_disasm import decode_sh4
        _memoire.append([decode_sh4(op, 0)[0] != '.word' for op in range(0x10000)])
    return _memoire[0]


def table_pointers(data: bytes, base: int) -> set[int]:
    """Fonctions d'un programme lu sur le disque rangées dans ses propres tables.

    Un programme choisit souvent l'étape à faire dans une table d'adresses
    (« étape n -> fonction ») qu'il lit avec un index : aucun appel direct ni
    aucune constante ne mène le traducteur à ces fonctions. Le programme de
    sauvegarde de House of the Dead 2 (0x8C42E800) range ainsi ses 19 étapes
    en 0x8C43A704 ; l'étape « relire une sauvegarde » (0x8C42ED88) n'était
    jamais traduite et le jeu restait sur un écran noir dès qu'une sauvegarde
    existait. Une suite d'au moins deux mots consécutifs pointant dans le
    programme est une table quand la moitié au moins de ses cases tombent sur
    un début de fonction : celles-là se portent garantes des autres."""
    lo = base & 0x1FFFFFFF
    hi = lo + len(data)
    good = _function_start(data)
    words = [int.from_bytes(data[i:i+4], 'little') & 0x1FFFFFFF for i in range(-base & 3, len(data) - 3, 4)]
    inside = [lo <= a < hi and not a & 1 for a in words]
    found = set()
    k = 0
    while k < len(words):
        if not inside[k]: k += 1; continue
        j = k
        while j < len(words) and inside[j]: j += 1
        run = words[k:j]
        if len(run) >= 2:
            sures = [a for a in run if good(a - lo)]
            if 2 * len(sures) >= len(run):
                found.update(a | 0x80000000 for a in run if a in sures or plausible_entry(data, a - lo, True))
        k = j
    return found


def indexed_table_pointers(data: bytes, base: int) -> set[int]:
    """Find indexed callback tables that alternate small IDs and code pointers.

    Require a run of increasing IDs and several plausible function starts;
    random data must not become an entry and split an existing function.
    Pointers to a separately loaded program can occur in the same table but
    are left to that program's own translation and RAM signature.
    """
    lo, hi = base & 0x1FFFFFFF, (base & 0x1FFFFFFF) + len(data)
    good = _function_start(data)
    words = [int.from_bytes(data[i:i+4], 'little') for i in range(-base & 3, len(data)-3, 4)]
    found = set()
    i = 0
    while i + 1 < len(words):
        j, previous, targets = i, -1, []
        while j + 1 < len(words):
            key, raw = words[j], words[j+1]
            addr = raw & 0x1FFFFFFF
            if (key > 255 or key <= previous or raw >> 29 not in (0, 4, 5) or
                    not 0x0C000000 <= addr < 0x0D000000 or addr & 1):
                break
            previous = key
            targets.append(addr)
            j += 2
        if len(targets) >= 4:
            inside = [addr for addr in targets if lo <= addr < hi]
            sure = [addr for addr in inside if plausible_entry(data, addr-lo, False) and good(addr-lo)]
            if len(sure) >= 3 and len(sure) * 4 >= len(inside) * 3:
                found.update(addr | 0x80000000 for addr in sure)
            i = j
        else:
            i += 1
    return found


def fonctions_du_module(data: bytes, base: int, virtuel: int) -> set[int]:
    """Fonctions qu'un module Windows CE appelle ou nomme lui-même, rendues à
    leur place traduite (base + écart).

    Le code d'un module (DLL ou programme d'un processus) désigne ses propres
    fonctions par leur adresse virtuelle : Sega Rally 2 charge 0x01B61360 par
    MOV.L @(disp,PC) puis l'appelle par JSR @R0 en 0x01B6120E. Le traducteur
    et code_constants comparent ces constantes à la place physique du bloc
    (0x8CBEE000) : aucune n'était trouvée d'avance. Chacune attendait un essai
    où le jeu l'appelait, et chaque essai s'arrête au premier appel inconnu
    (25 essais d'une heure au total pour atteindre ce module, 03/12/2026).

    Comparées ici à l'adresse virtuelle du bloc (au même emplacement de
    processus de 32 Mo près, comme phantom_learned_virtual) :
    - la constante chargée avant un JSR/JMP @Rn, lue comme le traducteur le
      fait pour un bloc physique (le MOV.L @(disp,PC),Rn le plus proche, dix
      instructions au plus) : un appel ;
    - toute autre constante chargée qui tombe sur un début de fonction
      (_function_start) : une fonction installée pour être rappelée, comme
      code_constants.
    - les tables de mots du module : une suite d'au moins deux mots alignés
      qui désignent tous le module, dont la moitié au moins tombent sur un
      début de fonction. Ce sont ses tables virtuelles (C++, interfaces COM) :
      Sega Rally 2 appelle les méthodes de sa bibliothèque graphique
      (0x01B0364C, 0x01B03658...) par celles qu'elle range en 0x01B012E8 et
      0x01B01608 ; aucune n'était trouvée d'avance et l'essai s'arrêtait sur
      la première (03/12/2026). 22 des 39 fonctions de ce module que le jeu
      avait déjà appelées sont dans ces tables, aucune dans ses constantes.
      Seuls les débuts de fonction d'une telle suite sont pris : ses autres
      cases sont des données, des milieux de fonctions ou de petites
      fonctions sans fin visible (3 sur 411 seulement avaient été appelées,
      sur les 23 blocs de Sega Rally 2), et une entrée au milieu des données
      couperait une fonction.
    Une fonction appelée par une table rangée dans une page de données non
    capturée reste à apprendre (0x01B61324)."""
    taille = len(data)
    def cible(o):
        if not 0 <= o <= taille - 4: return None
        mot = int.from_bytes(data[o:o + 4], 'little')
        if mot >= 0x42000000 or mot & 1: return None   # hors des emplacements de processus
        ecart = (mot - virtuel) & 0x01FFFFFF
        return ecart if ecart < taille else None
    def constante(o, op):   # MOV.L @(disp,PC),Rn en o : écart de sa constante
        return ((virtuel + o + 4) & ~3) + (op & 0xFF) * 4 - virtuel
    half = lambda o: int.from_bytes(data[o:o + 2], 'little')
    good = _function_start(data)
    trouves = set()
    for i in range(0, taille - 1, 2):
        op = half(i)
        if op & 0xF000 == 0xD000:
            ecart = cible(constante(i, op))
            if ecart is not None and good(ecart): trouves.add(base + ecart)
        if op & 0xF0FF not in (0x400B, 0x402B): continue
        rn = op >> 8 & 0xF
        for j in range(i - 2, max(-2, i - 22), -2):
            if j < 0: break
            avant = half(j)
            if avant & 0xF000 == 0xD000 and avant >> 8 & 0xF == rn:
                ecart = cible(constante(j, avant))
                if ecart is not None: trouves.add(base + ecart)
                break
    # Tables de mots : suites de mots alignés qui désignent tous le module.
    suite = []
    for ecart in [cible(o) for o in range(0, taille - 3, 4)] + [None]:
        if ecart is not None:
            suite.append(ecart)
            continue
        debuts = [e for e in suite if good(e)]
        if len(suite) >= 2 and 2 * len(debuts) >= len(suite):
            trouves.update(base + e for e in debuts)
        suite = []
    return trouves


# Mots de la mémoire du jeu gardés à la fin d'un essai (garder_mots_memoire).
MOTS_MEMOIRE = 'mots-memoire.bin'


def _mot_candidat(mot: int) -> bool:
    """Un mot qui peut être l'adresse d'une fonction d'un processus Windows CE :
    pair, dans les emplacements de processus, au-delà de la première page."""
    return mot < 0x42000000 and not mot & 1 and mot & 0x01FFFFFF >= 0x10000


def garder_mots_memoire(memoire: Path, sortie: Path, effacer: bool = True) -> None:
    """Réduit la mémoire du jeu, gardée à la fin d'un essai (16 Mo), à ses
    suites d'au moins deux mots alignés candidats (_mot_candidat) : environ
    700 Ko pour Sega Rally 2. Format : pour chaque suite, son rang en mots et
    son nombre de mots (deux mots longs), puis ses mots, en petit-boutiste.
    Indépendant du profil : relu par merge_run (tables_en_memoire)."""
    import array, struct
    try:
        brut = memoire.read_bytes()
    except OSError:
        return
    mots = array.array('I')
    mots.frombytes(brut[:len(brut) & ~3])
    if sys.byteorder != 'little': mots.byteswap()
    morceaux = []
    i, n = 0, len(mots)
    while i < n:
        if not _mot_candidat(mots[i]):
            i += 1; continue
        j = i + 1
        while j < n and _mot_candidat(mots[j]): j += 1
        if j - i >= 2:
            suite = mots[i:j]
            if sys.byteorder != 'little': suite.byteswap()
            morceaux.append(struct.pack('<2I', i, j - i) + suite.tobytes())
        i = j
    provisoire = sortie.with_name(sortie.name + '.tmp')
    provisoire.write_bytes(b''.join(morceaux))
    os.replace(provisoire, sortie)
    if effacer: memoire.unlink(missing_ok=True)


def tables_en_memoire(suites: bytes, blocks: list[dict]) -> dict[int, set[int]]:
    """Fonctions des modules Windows CE appris que désignent les tables gardées
    dans la mémoire du jeu ; rang du bloc dans blocks -> entrées (base + écart).

    Un module range ses tables virtuelles (C++, interfaces COM) dans ses pages
    de données, que l'apprentissage ne capture pas : il ne capture que les
    pages de code atteintes. Sega Rally 2 appelle ainsi les méthodes 0x01BA43D0,
    0x01BA4410... de son module 0x01BA1000 par des tables posées en mémoire
    physique en 0x8CC0C2E0, 0x8CC0F42C... ; aucun mot du code ne les désigne, et
    chaque essai n'en apprenait qu'une (03/12/2026). À la fin d'un essai, la
    mémoire du jeu les contient : une suite d'au moins deux mots alignés qui
    désignent tous le même module (au même emplacement de processus près), dont
    la moitié au moins tombent sur un début de fonction (_function_start), est
    une table ; ses débuts de fonction que le profil garde (plausible_entry)
    sont pris. Sur la mémoire d'un essai de Sega Rally 2, ces tables désignaient
    d'avance presque toutes les fonctions apprises une à une : 17 sur 19 pour
    le module 0x01C01000, 15 sur 18 pour 0x01B81000, 36 sur 38 pour le
    programme du jeu. Une même adresse virtuelle peut avoir porté d'autres
    octets (autre module, autre moment) : chaque bloc est jugé sur ses propres
    octets, et la garde de chaque entrée vérifie encore les octets exécutés."""
    import struct
    modules = [(i, b['virtuel'], len(b['data'])) for i, b in enumerate(blocks) if b.get('virtuel') is not None]
    trouves: dict[int, set[int]] = {}
    bons = {}
    def fermer(i, suite):
        if len(suite) < 2: return
        b = blocks[i]
        if i not in bons: bons[i] = _function_start(b['data'])
        debuts = [e for e in suite if bons[i](e)]
        if 2 * len(debuts) < len(suite): return
        gardes = {b['base'] + e for e in debuts
                  if plausible_entry(b['data'], e, bool(b.get('disc')), b['virtuel'])}
        if gardes: trouves.setdefault(i, set()).update(gardes)
    o = 0
    while modules and o + 8 <= len(suites):
        _, n = struct.unpack_from('<2I', suites, o); o += 8
        if not n or o + 4 * n > len(suites): break
        mots = struct.unpack_from('<%dI' % n, suites, o); o += 4 * n
        for i, virtuel, taille in modules:
            suite = []
            for mot in mots:
                ecart = (mot - virtuel) & 0x01FFFFFF
                if _mot_candidat(mot) and ecart < taille:
                    suite.append(ecart); continue
                fermer(i, suite); suite = []
            fermer(i, suite)
    return trouves


def block_pointers(blocks: list[dict], boot: bytes) -> set[int]:
    """Main-program functions the programs read from the disc point at.

    A program the game loads calls back into the main one through pointers
    in its data; each of those is an entry the main translation needs, and
    finding them one hidden run at a time took House of the Dead 2 five runs
    for fifteen of them. An aligned word into the main program is taken
    straight away when its target starts like a function, or sits right after
    the end of one (an RTS and its delay slot, nop padding, or a literal pool
    after them): callbacks are often leaf functions with no prologue - House's
    0x8C018B00 starts with a load. Taking any target that was not empty words
    also took pointers into data in the middle of functions, and the
    translation split there broke House before its title screen."""
    lo, hi = 0x0C010000, 0x0C010000 + len(boot)
    good = _function_start(boot)
    found = set()
    for b in blocks:
        if not b.get('disc'): continue
        data = b['data']
        words = [int.from_bytes(data[i:i+4], 'little') & 0x1FFFFFFF for i in range(-b['base'] & 3, len(data) - 3, 4)]
        inside = [lo <= a < hi and not a & 1 for a in words]
        k = 0
        while k < len(words):
            if not inside[k]: k += 1; continue
            # A run of consecutive words into the main program is a table:
            # one real function in it vouches for the others (House's state
            # table at 0x8C4A91B0 mixes 0x8C018AD0, after a BRA, with 0x8C018B00).
            j = k
            while j < len(words) and inside[j]: j += 1
            run = words[k:j]
            table = j - k >= 2 and any(good(a - lo) for a in run)
            for a in run:
                if good(a - lo) or (table and plausible_entry(boot, a - lo, True)):
                    found.add(a | 0x80000000)
            k = j
    return found


# Programmes voisins rangés dans une archive AFS du disque (voir programmes_voisins).
_SECTEUR = 2048
_DEBUT_HD = 45000
AFS_MAX_ENTREES = 64
AFS_MAX_OCTETS = 4 * 1024 * 1024


def _lire(disc, lba: int, secteurs: int) -> bytes:
    return b''.join(disc.sector(lba + i) for i in range(secteurs))


def _fichiers_iso(disc) -> list[tuple[str, int, int]]:
    """(chemin, premier secteur, octets) de chaque fichier de la zone haute densité."""
    pvd = disc.sector(_DEBUT_HD + 16)
    if pvd[0] != 1 or pvd[1:6] != b'CD001': return []
    fichiers, vus = [], set()
    def parcourir(lba, taille, chemin, profondeur):
        if profondeur > 8 or lba in vus or not 0 < taille <= 8 << 20: return
        vus.add(lba)
        d = _lire(disc, lba, (taille + _SECTEUR - 1) // _SECTEUR)[:taille]
        pos = 0
        while pos < len(d):
            n = d[pos]
            if not n:
                pos = (pos // _SECTEUR + 1) * _SECTEUR
                continue
            if n < 34 or pos + n > len(d) or 33 + d[pos + 32] > n: return
            r = d[pos:pos + n]
            nom = r[33:33 + r[32]]
            debut, octets = int.from_bytes(r[2:6], 'little'), int.from_bytes(r[10:14], 'little')
            if nom not in (b'\0', b'\1'):
                texte = nom.decode('ascii', 'replace').split(';')[0]
                if r[25] & 2: parcourir(debut, octets, chemin + texte + '/', profondeur + 1)
                else: fichiers.append((chemin + texte, debut, octets))
            pos += n
    racine = pvd[156:190]
    parcourir(int.from_bytes(racine[2:6], 'little'), int.from_bytes(racine[10:14], 'little'), '/', 0)
    return fichiers


def _entrees_afs(disc, debut: int, taille: int) -> list[tuple[int, int] | None]:
    """Entrées (premier secteur, octets) d'une archive AFS ; [] si ce n'en est pas une."""
    if taille < 16: return []
    tete = disc.sector(debut)
    if tete[:4] != b'AFS\0': return []
    n = int.from_bytes(tete[4:8], 'little')
    if not 0 < n <= 65536 or 8 + 8 * n > taille: return []
    table = _lire(disc, debut, (8 + 8 * n + _SECTEUR - 1) // _SECTEUR)
    entrees = []
    for i in range(n):
        off = int.from_bytes(table[8 + 8 * i:12 + 8 * i], 'little')
        octets = int.from_bytes(table[12 + 8 * i:16 + 8 * i], 'little')
        # Le jeu lit des secteurs entiers : seule une entrée qui commence sur un
        # secteur arrive en mémoire telle qu'on peut la relire ici.
        ok = octets and not off % _SECTEUR and off + octets <= taille
        entrees.append((debut + off // _SECTEUR, octets) if ok else None)
    return entrees


def programmes_voisins(blocks: list[dict], disc) -> list[dict]:
    """Programmes rangés dans la même archive AFS qu'un programme déjà appris.

    Beaucoup de jeux Dreamcast rangent leurs programmes interchangeables (un
    par boss, par niveau...) dans une archive AFS et les chargent tous à la
    même adresse. Une partie n'en charge qu'un à la fois : appris un par un,
    ils restaient non traduits tant qu'on ne les avait pas atteints en jouant,
    et ce qui avait été appris restait sur le PC où l'on avait joué. House of
    the Dead 2 range ainsi ses six boss dans BOSS.AFS, tous chargés en
    0x8C4ACA20 : sur un nouveau PC, les boss non encore atteints ne
    marchaient plus. Quand un bloc appris, qui commence à son point d'entrée,
    est exactement une entrée d'une archive, chacune de ses voisines qui
    commence comme une fonction est ajoutée à la même adresse, avec le même
    point d'entrée. Les octets sont ceux que le jeu mettra en mémoire (secteurs
    entiers) : à l'exécution, la signature en RAM choisit le bon programme.
    """
    candidats = [b for b in blocks if b.get('disc') and b['base'] in b['targets']
                 and b['data'] and not len(b['data']) % _SECTEUR]
    if not candidats: return []
    archives = []
    for _, debut, taille in _fichiers_iso(disc):
        entrees = _entrees_afs(disc, debut, taille)
        if entrees: archives.append(entrees)
    connus = {b['file'] for b in blocks}
    nouveaux = []
    for b in candidats:
        secteurs = len(b['data']) // _SECTEUR
        for entrees in archives:
            if not any(e and (e[1] + _SECTEUR - 1) // _SECTEUR == secteurs and
                       disc.sector(e[0]) == b['data'][:_SECTEUR] and _lire(disc, e[0], secteurs) == b['data']
                       for e in entrees):
                continue
            valides = [e for e in entrees if e and e[1] <= AFS_MAX_OCTETS]
            if len(valides) > AFS_MAX_ENTREES: break
            for lba, octets in valides:
                data = _lire(disc, lba, (octets + _SECTEUR - 1) // _SECTEUR)
                if not plausible_entry(data, 0, False): continue
                nom = f"bloc-{hashlib.sha1(b['base'].to_bytes(4, 'little') + data).hexdigest()[:12]}.bin"
                if nom in connus: continue
                connus.add(nom)
                nouveaux.append({'base': b['base'], 'data': data, 'file': nom, 'targets': {b['base']}, 'disc': True})
            break
    return nouveaux


def _prologue(data: bytes, off: int) -> bool:
    """Une vraie entrée de fonction SH-4 : dans ses quatre premières
    instructions, un registre ou PR poussé sur la pile, ou la pile agrandie.
    Plus strict que plausible_entry : une fin de fonction (LDS.L @R15+,PR ;
    RTS) n'en est pas une."""
    ops = [int.from_bytes(data[off + i:off + i + 2], 'little') for i in range(0, 8, 2) if 0 <= off and off + i + 2 <= len(data)]
    return len(ops) == 4 and any((o & 0xFF0F) == 0x2F06 or o == 0x4F22 or (o & 0xFF80) == 0x7F80 for o in ops)


def pointeurs_entre_programmes(blocks: list[dict]) -> dict[str, set[int]]:
    """Fonctions d'un programme du disque que les autres programmes désignent.

    Un programme chargé à part (un boss) rappelle le programme du jeu chargé
    en même temps par des adresses rangées dans ses données. Aucune n'est
    visible depuis le programme du jeu lui-même : chacune n'était traduite
    qu'après une partie où on l'avait atteinte. House of the Dead 2 : les six
    boss (0x8C4ACA20) désignent 0x8C42FE58, 0x8C43A564... du programme de jeu
    (0x8C42E800) ; sans 0x8C43A564, le boss démarrait sans viseur ni tirs.

    Un mot d'un programme qui tombe dans un autre programme (hors de sa propre
    zone, et pas dans un programme chargé à la même adresse, qui le remplace)
    y devient une entrée seulement si c'est un vrai début de fonction : après
    la fin d'une autre ou en tête de code, et commençant par une sauvegarde de
    registres. Une adresse au milieu d'une fonction la couperait en deux.
    Renvoie {fichier du bloc désigné: entrées}."""
    programmes = [b for b in blocks if b.get('disc') and b['data']]
    debuts = {}
    trouves: dict[str, set[int]] = {}
    for a in programmes:
        a_lo = a['base'] & 0x1FFFFFFF
        a_hi = a_lo + len(a['data'])
        mots = set()
        for i in range(-a['base'] & 3, len(a['data']) - 3, 4):
            brut = int.from_bytes(a['data'][i:i + 4], 'little')
            m = brut & 0x1FFFFFFF
            if brut >> 29 in (0, 4, 5) and not m & 1 and not a_lo <= m < a_hi:
                mots.add(m)
        for b in programmes:
            if b is a or b['base'] == a['base']: continue
            lo = b['base'] & 0x1FFFFFFF
            dedans = [m for m in mots if lo <= m < lo + len(b['data'])]
            if not dedans: continue
            if b['file'] not in debuts: debuts[b['file']] = _function_start(b['data'])
            good = debuts[b['file']]
            for m in dedans:
                if good(m - lo) and _prologue(b['data'], m - lo):
                    trouves.setdefault(b['file'], set()).add(m | 0x80000000)
    return trouves


def appels_par_constante(data: bytes, base: int) -> set[int]:
    """Adresses que ce code charge par MOV.L @(disp,PC),Rn puis appelle par
    JSR ou JMP @Rn, hors de sa propre zone.

    Jet Set Radio appelle ainsi 0x8C0B2DE0 depuis 0x8C0143CC, d'un programme
    à l'autre : chaque essai de 90 s ne découvrait que les fonctions une étape
    plus loin (13 de plus au dernier, 12/12/2026). Le registre est suivi en
    remontant jusqu'à sa dernière écriture, sans dépasser la fin d'une autre
    fonction."""
    mots = [int.from_bytes(data[i:i + 2], 'little') for i in range(0, len(data) - 1, 2)]
    lo, hi = base & 0x1FFFFFFF, (base & 0x1FFFFFFF) + len(data)
    trouves = set()
    for k, op in enumerate(mots):
        if op & 0xF0FF not in (0x400B, 0x402B): continue      # jsr, jmp
        n = op & 0x0F00
        for j in range(k - 1, max(-1, k - 100), -1):
            prev = mots[j]
            if prev & 0xFF00 == 0xD000 | n:
                la = ((base + 2 * j + 4) & ~3) + (prev & 0xFF) * 4 - base
                if la + 4 <= len(data):
                    brut = int.from_bytes(data[la:la + 4], 'little')
                    a = brut & 0x1FFFFFFF
                    if (brut >> 29 in (0, 4, 5) and not a & 1 and 0x0C000000 <= a < 0x0D000000
                            and not lo <= a < hi):
                        trouves.add(a | 0x80000000)
                break
            if prev & 0x0F00 == n and (prev >> 12 in (3, 5, 6, 7, 9, 0xE)
                                       or prev >> 12 == 0 and prev & 0xF in (2, 0xA, 0xC, 0xD, 0xE)):
                break                                          # Rn vient d'ailleurs
            if prev in (0x000B, 0x002B) and j < k - 1: break    # fin d'une autre fonction
    return trouves


def setjmp_entre_blocs(blocks: list[dict], boot: bytes, boot_base: int = 0x8C010000) -> dict[str, list[int]]:
    """Routines setjmp qu'un bloc appelle dans un autre (--setjmp-externes),
    rendues par bloc appelant ; '' pour le programme principal."""
    from static_recompile import SH4Recompiler
    codes = [('', boot, boot_base)] + [(_key(b), b['data'], b['base']) for b in blocks
                                      if b.get('virtuel') is None and b['data']]
    lecteurs = [(base, len(data), SH4Recompiler(data, base)) for _, data, base in codes]
    connus: dict[int, bool] = {}
    trouves = {}
    for nom, data, base in codes:
        externes = []
        for t in sorted(appels_par_constante(data, base)):
            if t not in connus:
                connus[t] = any(lo <= t < lo + taille and lecteur._setjmp_like(t) for lo, taille, lecteur in lecteurs)
            if connus[t]: externes.append(t)
        if externes: trouves[nom] = externes
    return trouves


def _meme_memoire(a: dict, b: dict, debut: int, fin: int) -> bool:
    """La partie commune [debut, fin) de deux blocs appris est-elle la même mémoire ?

    Identique octet pour octet, ou presque : la pile change entre deux
    captures. Les 8 fenêtres de Rainbow Six autour de son programme rechargé
    ne différaient que de 5 à 428 octets, tous entre 0x8C00B000 et 0x8C00FFFF.
    Au plus 0,5 % d'octets différents, et aucun dans les 256 octets qui suivent
    une cible apprise de l'un ou l'autre bloc. Le bloc fusionné garde les
    octets de a ; le moteur ne prend une fonction apprise que si ses
    instructions en mémoire sont celles de sa signature, si bien qu'un octet
    retenu à tort ne peut que faire réapprendre une fonction."""
    x = a['data'][debut - a['base']:fin - a['base']]
    y = b['data'][debut - b['base']:fin - b['base']]
    if x == y: return True
    if len(x) < 0x1000: return False
    permis, ecarts = len(x) // 200, []
    for o in range(0, len(x), 64):
        if x[o:o + 64] != y[o:o + 64]:
            ecarts.extend(debut + o + i for i, (u, v) in enumerate(zip(x[o:o + 64], y[o:o + 64])) if u != v)
            if len(ecarts) > permis: return False
    import bisect
    for t in a['targets'] | b['targets']:
        i = bisect.bisect_left(ecarts, t)
        if i < len(ecarts) and ecarts[i] < t + 0x100: return False
    return True


def cache_root(boot_sha1: str) -> Path:
    local = os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()
    return Path(local) / 'PhantomStation' / 'Dreamcast-apprentissage' / boot_sha1


def _recorder_lines(listing: Path) -> list[str]:
    """Only complete recorder records: a killed process may leave a partial tail.

    learn.c ends each record with a newline after its snapshot was closed.
    An unterminated last record is not committed, even if its address parses.
    """
    return [line for line in listing.read_text(encoding='ascii', errors='replace').splitlines(keepends=True)
            if line.endswith('\n')]


class Learned:
    """Main-program entries and RAM blocks learned for one disc."""

    def __init__(self, root: Path):
        self.root = root
        self.main: set[int] = set()
        self.blocks: list[dict] = []
        self.wince_proofs: dict = {}
        state = root / 'profil.json'
        if state.is_file():
            data = json.loads(state.read_text(encoding='utf-8'))
            self.main = {int(x, 16) for x in data.get('principal', [])}
            self.wince_proofs = wince_loaded.load_proofs(root, data.get('wince_proofs', []))
            for b in data.get('blocs', []):
                path = root / b['fichier']
                if path.is_file():
                    data = path.read_bytes(); base = int(b['base'], 16); disc = b.get('source') != 'fenetre'
                    virtuel = int(b['virtuel'], 16) if b.get('virtuel') is not None else None
                    targets = {int(x, 16) for x in b['cibles']}
                    named = wince_loaded.named_targets(data, base, virtuel, self.wince_proofs)
                    targets = {x for x in targets if cible_appelee(data, x, base, disc, virtuel) or x in named}
                    if targets:
                        bloc = {'base': base, 'data': data, 'file': b['fichier'], 'targets': targets, 'disc': disc}
                        if virtuel is not None: bloc['virtuel'] = virtuel
                        self.blocks.append(bloc)
        self.compact_windows()

    def compact_windows(self) -> int:
        """Fusionne les fenêtres de mémoire qui se recouvrent avec les mêmes octets.

        Chaque appel inconnu capture une fenêtre de 384 Ko autour de sa cible.
        Deux cibles voisines donnaient deux fenêtres presque identiques, toutes
        deux traduites, compilées et signées dans learned_table.c : Rainbow Six
        avait 48 fenêtres (18 Mo) pour 3 Mo de mémoire, une table de 288 Mo de
        C, et l'exécutable produit n'était plus valide (01/12/2026). Une
        fenêtre dont la partie commune avec une autre est identique octet pour
        octet est la même mémoire : elles deviennent un seul bloc, avec toutes
        leurs cibles. Des octets différents (mémoire réécrite entre deux
        captures, comme la pile) gardent les fenêtres séparées. Seuls des blocs
        de même confiance sont fusionnés : les fenêtres autour d'un programme
        rechargé (« programme », de confiance disque) entre elles, les fenêtres
        ordinaires entre elles. Des programmes différents chargés à la même
        adresse (boss de House of the Dead 2) n'ont pas les mêmes octets et
        restent distincts. Renvoie le nombre de fusions.

        Un bloc capturé par les pages virtuelles d'un processus (« virtuel »,
        voir learn.c) ne se fusionne qu'avec un bloc de même disposition
        (_classe) : ailleurs, ses pages voisines ne sont pas celles du bloc.
        Puis la mémoire qu'il couvre est retirée des blocs vus en ligne
        (_retirer_pages)."""
        fusions = 0
        while True:
            paire = None
            for confiance in (False, True):
                blocs = sorted((b for b in self.blocks if bool(b.get('disc')) == confiance), key=lambda b: b['base'])
                for i, a in enumerate(blocs):
                    fin_a = a['base'] + len(a['data'])
                    for b in blocs[i + 1:]:
                        if b['base'] >= fin_a: break
                        if _classe(a) != _classe(b): continue
                        fin = min(fin_a, b['base'] + len(b['data']))
                        if (len(a['targets'] | b['targets']) <= MAX_BLOCK_TARGETS
                                and _meme_memoire(a, b, b['base'], fin)):
                            paire = (a, b); break
                    if paire: break
                if paire: break
            if not paire: break
            a, b = paire
            fin_a, fin_b = a['base'] + len(a['data']), b['base'] + len(b['data'])
            data = a['data'] + (b['data'][fin_a - b['base']:] if fin_b > fin_a else b'')
            fusion = {'base': a['base'], 'data': data, 'file': _nom_bloc(a['base'], data, a.get('virtuel')),
                      'targets': a['targets'] | b['targets'], 'disc': bool(a.get('disc'))}
            if a.get('virtuel') is not None: fusion['virtuel'] = a['virtuel']
            self.blocks = [x for x in self.blocks if x is not a and x is not b] + [fusion]
            fusions += 1
        self._retirer_pages()
        return fusions

    def _retirer_pages(self) -> None:
        """Une seule traduction par mémoire : celle de ses pages virtuelles.

        Un bloc « virtuel » et une fenêtre ou un programme vus en ligne qui
        contiennent les mêmes octets traduisaient deux fois les mêmes adresses.
        Quand leurs deux gardes passent avec des contrats différents (la
        fonction coupée au bout de la page d'un côté, continuée de l'autre),
        phantom_learned_function n'en choisit aucune et l'appel reste sans
        code. La région du bloc virtuel est donc retirée du bloc en ligne, qui
        garde ses morceaux de part et d'autre avec leurs entrées ; les entrées
        de la région passent au bloc virtuel, de confiance disque si ces octets
        étaient ceux d'un programme du disque (comme dans merge_run). Le code
        qui passe d'un morceau à l'autre continue par le répartiteur
        (--continue-past-end)."""
        for p in [b for b in self.blocks if _classe(b) is not None]:
            debut, fin = p['base'], p['base'] + len(p['data'])
            named = wince_loaded.named_targets(p['data'], debut, p['virtuel'], self.wince_proofs)
            reste = []
            for b in self.blocks:
                b_fin = b['base'] + len(b['data'])
                lo, hi = max(debut, b['base']), min(fin, b_fin)
                if _classe(b) is not None or lo >= hi or not _meme_memoire(p, b, lo, hi):
                    reste.append(b); continue
                if b.get('disc'): p['disc'] = True
                for t in sorted(b['targets']):
                    if (lo <= t < hi and len(p['targets']) < MAX_BLOCK_TARGETS
                            and (cible_appelee(p['data'], t, debut, bool(p.get('disc')), p['virtuel']) or t in named)):
                        p['targets'].add(t)
                for a, z in ((b['base'], lo), (hi, b_fin)):
                    cibles = {t for t in b['targets'] if a <= t < z}
                    if not cibles: continue
                    morceau = b['data'][a - b['base']:z - b['base']]
                    reste.append({'base': a, 'data': morceau, 'file': _nom_bloc(a, morceau),
                                  'targets': cibles, 'disc': bool(b.get('disc'))})
            self.blocks = reste

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.wince_proofs = wince_loaded.save_proofs(self.root, self.wince_proofs)
        blocks = []
        for b in self.blocks:
            path = self.root / b['file']
            if not path.exists(): path.write_bytes(b['data'])
            bloc = {'base': f"0x{b['base']:08X}", 'taille': len(b['data']), 'fichier': b['file'],
                    'source': 'disque' if b.get('disc', True) else 'fenetre',
                    'cibles': [f'0x{t:08X}' for t in sorted(b['targets'])]}
            if b.get('virtuel') is not None: bloc['virtuel'] = f"0x{b['virtuel']:08X}"
            blocks.append(bloc)
        tmp = self.root / 'profil.json.tmp'
        state = {'principal': [f'0x{t:08X}' for t in sorted(self.main)], 'blocs': blocks}
        if self.wince_proofs:
            state['wince_proofs'] = sorted(self.wince_proofs)
        tmp.write_text(json.dumps(state,
                                  indent=1) + '\n', encoding='utf-8')
        os.replace(tmp, self.root / 'profil.json')

    def add_archive_siblings(self, disc) -> int:
        """Ajoute les programmes voisins des blocs appris ; renvoie leur nombre."""
        nouveaux = programmes_voisins(self.blocks, disc)
        self.blocks.extend(nouveaux)
        return len(nouveaux)

    def add_cross_pointers(self) -> int:
        """Ajoute les fonctions qu'un programme désigne dans un autre ; renvoie
        le nombre de nouvelles entrées."""
        nouveau = 0
        trouves = pointeurs_entre_programmes(self.blocks)
        for b in self.blocks:
            for t in sorted(trouves.get(b['file'], ())):
                if t not in b['targets'] and len(b['targets']) < MAX_BLOCK_TARGETS:
                    b['targets'].add(t); nouveau += 1
        return nouveau

    def add_known_calls(self, boot: bytes, boot_base: int = 0x8C010000) -> int:
        """Ajoute les fonctions qu'un code connu appelle dans un autre bloc ou
        dans le programme principal (appels_par_constante) ; renvoie leur nombre.
        Deux blocs peuvent venir de moments différents de la partie : la cible
        doit être un début de fonction dans le bloc où elle tombe."""
        def debut(data, t, base):
            return plausible_entry(data, t - base, False) or _dans_du_code(data, t - base, base, True)
        blocs = [b for b in self.blocks if b.get('virtuel') is None and b['data']]
        appels = appels_par_constante(boot, boot_base)
        for b in blocs: appels |= appels_par_constante(b['data'], b['base'])
        nouveau = 0
        for t in sorted(appels):
            for b in blocs:
                if (b['base'] <= t < b['base'] + len(b['data']) and t not in b['targets']
                        and len(b['targets']) < MAX_BLOCK_TARGETS
                        and debut(b['data'], t, b['base'])):
                    b['targets'].add(t); nouveau += 1
            if (boot_base <= t < boot_base + len(boot) - 4 and t not in self.main
                    and debut(boot, t, boot_base)):
                self.main.add(t); nouveau += 1
        return nouveau

    def merge_sessions(self, boot_end: int, *, boot_code: bytes | None = None) -> int:
        """Take in what the game met during normal play (see the launcher)."""
        new = 0
        if not self.root.is_dir(): return 0
        for session in sorted(self.root.glob('partie-*')):
            if not session.is_dir(): continue
            new += self.merge_run(session, boot_end, boot_code=boot_code)
            session.rename(session.with_name('fusionnee-' + session.name[len('partie-'):]))
        if new: self.save()
        return new

    def merge_run(self, run_dir: Path, boot_end: int, *, boot_code: bytes | None = None,
                  persist_proofs: bool = True) -> int:
        """Add what one hidden run reported; returns how many things were new."""
        listing = run_dir / 'appels.txt'
        # Le recorder ne crée le relevé qu'au premier appel inconnu. Même
        # sans cet appel, les tables gardées dans la mémoire de l'essai
        # peuvent désigner de nouvelles méthodes des modules déjà connus.
        lines = _recorder_lines(listing) if listing.is_file() and listing.resolve().parent == run_dir.resolve() else ()
        new = wince_loaded.merge_capture(self, run_dir, _nom_bloc, MAX_BLOCK_TARGETS,
                                         persist=persist_proofs, boot_code=boot_code)
        for line in lines:
            parts = line.split()
            if len(parts) in (2, 3) and parts[0] == 'principal':
                try:
                    t = int(parts[1], 16)
                    if len(parts) == 3 and not 0 <= int(parts[2], 16) <= 0xFFFFFFFF: continue
                except ValueError:
                    continue
                if t not in self.main and not t & 1 and 0x8c010000 <= t and t + 4 <= boot_end:
                    self.main.add(t); new += 1
            elif len(parts) in (7, 8) and parts[0] == 'bloc':
                try:
                    t, caller, base, size = (int(value, 16) for value in parts[1:5])
                    if (not 0 <= caller <= 0xFFFFFFFF or t & 1 or base & 1
                            or not 0x8C001000 <= base <= t < base + size <= 0x8D000000
                            or parts[6] not in ('disque', 'vecteur', 'programme', 'fenetre')
                            or Path(parts[5]).name != parts[5]):
                        continue
                    virtuel = None
                    if len(parts) == 8:
                        if not re.fullmatch(r'0x[0-9A-Fa-f]{8}', parts[7]): continue
                        virtuel = int(parts[7], 16)
                        if (0x80000000 <= virtuel < 0xC0000000 or (virtuel ^ base) & 0x3FF
                                or virtuel + size > 0x100000000): continue
                    dump = run_dir / parts[5]
                    if dump.resolve().parent != run_dir.resolve() or dump.stat().st_size != size: continue
                    data = dump.read_bytes()
                    if len(data) != size: continue
                except (OSError, ValueError, OverflowError):
                    # A missing/truncated snapshot or incomplete record must
                    # not discard the earlier complete discoveries of a run.
                    continue
                # Exception vectors are entry points by definition.
                disc = parts[6] in ('disque', 'vecteur', 'programme')
                # 8e champ : adresse virtuelle du début, pour une capture faite
                # par les pages d'un processus (learn.c). Elle ne se range que
                # dans un bloc de même disposition (_classe).
                capture = {'base': base, 'virtuel': virtuel}
                if not data: continue
                if virtuel is not None:
                    # The verified module chain can already have projected a
                    # named export into an existing complete CODE section.
                    # Physical page relocation must not create another copy.
                    named_live = (virtuel + t-base) & 0x01ffffff
                    already_projected = False
                    for block in self.blocks:
                        if block.get('virtuel') is None: continue
                        projected = block['base'] + ((named_live-block['virtuel']) & 0x01ffffff)
                        if (projected in block['targets'] and projected in wince_loaded.named_targets(
                                block['data'], block['base'], block['virtuel'], self.wince_proofs)):
                            already_projected = True; break
                    if already_projected: continue
                if virtuel is not None and not disc:
                    # Mêmes octets qu'un programme du disque vu en ligne : même
                    # confiance, comme ci-dessous pour un bloc trouvé.
                    for b in self.blocks:
                        off = base - b['base']
                        if (b.get('disc') and _classe(b) is None and 0 <= off
                                and off + len(data) <= len(b['data'])
                                and b['data'][off:off + len(data)] == data):
                            disc = True; break
                owner = None
                for b in self.blocks:
                    if _classe(b) != _classe(capture): continue
                    # Sharing the first 32 bytes at the target does not prove
                    # the rest of a captured RAM window belongs to that disc
                    # program. Use the same complete-window proof as the
                    # strict retry validator, including direct batch imports.
                    off = base - b['base']
                    if (0 <= off and off + len(data) <= len(b['data'])
                            and b['data'][off:off+len(data)] == data):
                        owner = b; break
                    # A larger RAM window can contain a complete known disc
                    # program. Prove ALL that program's bytes, then add the
                    # entry to that existing program, never to the window.
                    # Bytes outside the proven program gain no trust.
                    within = b['base'] - base
                    if (b.get('disc') and 0 <= within
                            and within + len(b['data']) <= len(data)
                            and b['base'] <= t and t + 4 <= b['base'] + len(b['data'])
                            and data[within:within+len(b['data'])] == b['data']):
                        owner = b; break
                # Une fenêtre de mémoire dont les octets sont ceux d'un programme
                # lu sur le disque est ce programme : même confiance. Grandia II
                # revient après un appel en 0x8C392230 (dans son programme
                # 0x8C380000) par le répartiteur ; noté « fenêtre », ce point de
                # retour était écarté et le jeu restait figé après le 1er combat.
                if owner is not None and owner.get('disc'): disc = True
                entry_data = owner['data'] if owner is not None else data
                entry_base = owner['base'] if owner is not None else base
                entry_virtuel = owner.get('virtuel') if owner is not None else virtuel
                named = wince_loaded.named_targets(entry_data, entry_base, entry_virtuel, self.wince_proofs)
                if not cible_appelee(entry_data, t, entry_base, disc, entry_virtuel) and t not in named:
                    continue
                if owner is None:
                    owner = {'base': base, 'data': data, 'file': _nom_bloc(base, data, virtuel),
                             'targets': set(), 'disc': disc}
                    if virtuel is not None: owner['virtuel'] = virtuel
                    self.blocks.append(owner)
                if t not in owner['targets'] and len(owner['targets']) < MAX_BLOCK_TARGETS:
                    owner['targets'].add(t); new += 1
        # Tables des modules gardées dans la mémoire du jeu à la fin de l'essai
        # (tables_en_memoire) : leurs fonctions sont apprises d'un coup.
        mots = run_dir / MOTS_MEMOIRE
        if mots.is_file():
            for i, cibles in sorted(tables_en_memoire(mots.read_bytes(), self.blocks).items()):
                b = self.blocks[i]
                for t in sorted(cibles - b['targets']):
                    if len(b['targets']) >= MAX_BLOCK_TARGETS: break
                    b['targets'].add(t); new += 1
        self.compact_windows()
        return new


def fichiers_a_ranger(boot_sha1: str) -> list[tuple[Path, str]]:
    """Fichiers de l'apprentissage de ce disque à ranger dans le jeu compilé,
    sous apprentissage/ : l'apprentissage voyage alors avec le jeu (copie sur
    un autre PC, recompilation), au lieu de rester dans %LOCALAPPDATA%."""
    racine = cache_root(boot_sha1)
    profil = racine / 'profil.json'
    if not profil.is_file(): return []
    try:
        state = json.loads(profil.read_text(encoding='utf-8'))
        blocs = state.get('blocs', [])
    except ValueError: return []
    fichiers = [(profil, 'apprentissage/profil.json')]
    for b in blocs:
        nom = str(b.get('fichier', ''))
        if re.fullmatch(r'bloc-[0-9a-f]{12}\.bin', nom) and (racine / nom).is_file():
            fichiers.append((racine / nom, 'apprentissage/' + nom))
    fichiers.extend(wince_loaded.proof_files(racine, state.get('wince_proofs', [])))
    return fichiers


def fusionner_paquet(learned: 'Learned', paquet: Path, boot_sha1: str) -> int:
    """Ajoute à learned l'apprentissage rangé dans un jeu compilé de ce disque.
    Rien n'est retiré : les entrées déjà connues restent. Renvoie le nombre
    d'entrées nouvelles."""
    import zipfile
    with zipfile.ZipFile(paquet) as z:
        try:
            if z.read('apprentissage/disque.txt').decode('ascii').strip() != boot_sha1: return 0
            data = json.loads(z.read('apprentissage/profil.json').decode('utf-8'))
        except (KeyError, ValueError, UnicodeError):
            return 0
        incoming_proofs = wince_loaded.zip_proofs(z, data.get('wince_proofs', []), learned.root, persist=False)
        combined_proofs = wince_loaded.combine_proofs(learned.wince_proofs, incoming_proofs)
        learned.wince_proofs = wince_loaded.save_proofs(learned.root, combined_proofs)
        nouveau = 0
        for t in data.get('principal', []):
            v = int(t, 16)
            if v not in learned.main: learned.main.add(v); nouveau += 1
        for b in data.get('blocs', []):
            nom = str(b.get('fichier', ''))
            if not re.fullmatch(r'bloc-[0-9a-f]{12}\.bin', nom): continue
            cibles = {int(x, 16) for x in b.get('cibles', [])}
            existant = next((x for x in learned.blocks if x['file'] == nom), None)
            if existant is None:
                try: octets = z.read('apprentissage/' + nom)
                except KeyError: continue
                base = int(b['base'], 16)
                virtuel = b.get('virtuel')
                if virtuel is not None and not (isinstance(virtuel, str) and re.fullmatch(r'0x[0-9A-Fa-f]{8}', virtuel)):
                    continue
                virtuel = int(virtuel, 16) if virtuel is not None else None
                if nom != _nom_bloc(base, octets, virtuel): continue
                disc = b.get('source') != 'fenetre'
                named = wince_loaded.named_targets(octets, base, virtuel, learned.wince_proofs)
                cibles = {t for t in cibles if cible_appelee(octets, t, base, disc, virtuel) or t in named}
                if not cibles: continue
                bloc = {'base': base, 'data': octets, 'file': nom,
                        'targets': cibles, 'disc': disc}
                if virtuel is not None: bloc['virtuel'] = virtuel
                learned.blocks.append(bloc)
                nouveau += len(cibles)
            else:
                named = wince_loaded.named_targets(existant['data'], existant['base'], existant.get('virtuel'), learned.wince_proofs)
                cibles = {t for t in cibles if cible_appelee(existant['data'], t, existant['base'],
                          bool(existant.get('disc')), existant.get('virtuel')) or t in named}
                plus = cibles - existant['targets']
                existant['targets'] |= plus; nouveau += len(plus)
    # Un jeu compilé avant la fusion des fenêtres en apporte encore des copies.
    learned.compact_windows()
    return nouveau


def _key(block: dict) -> str:
    return block['file'][5:-4]


def _classe(block: dict) -> int | None:
    """Disposition d'un bloc capturé par les pages virtuelles d'un processus
    (« virtuel », adresse virtuelle de son début) : l'écart entre adresse
    virtuelle et place physique, à l'emplacement de processus de 32 Mo près
    (Windows CE voit le processus courant aussi en 0x00000000). None pour la
    mémoire vue en ligne (fenêtre, programme du disque)."""
    virtuel = block.get('virtuel')
    if virtuel is None: return None
    return (virtuel - (block['base'] & 0x1FFFFFFF)) & 0x01FFFFFF


def _nom_bloc(base: int, data: bytes, virtuel: int | None = None) -> str:
    """Nom du fichier d'un bloc : ses octets et sa place, et pour un bloc
    virtuel son adresse virtuelle (même mémoire, autre disposition)."""
    graine = base.to_bytes(4, 'little') + data
    if virtuel is not None: graine += b'virtuel' + virtuel.to_bytes(4, 'little')
    return f"bloc-{hashlib.sha1(graine).hexdigest()[:12]}.bin"


def _write_if_changed(path: Path, text: str):
    if path.is_file() and path.read_text(encoding='utf-8') == text: return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8', newline='\n')


def sync_tree(src: Path, dst: Path):
    """Copy only what changed, so the next build recompiles only that."""
    seen = set()
    for f in src.rglob('*'):
        if not f.is_file(): continue
        rel = f.relative_to(src); seen.add(rel)
        out = dst / rel
        if out.is_file() and out.stat().st_size == f.stat().st_size and out.read_bytes() == f.read_bytes():
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, out)
    for f in list(dst.rglob('*')):
        if f.is_file() and f.relative_to(dst) not in seen: f.unlink()


FUNC_DEF = re.compile(r'^void (L[0-9a-f]{12}_func_8C[0-9A-F]{6})\(SH4CPU \*cpu\) \{', re.M)


_REGISTRES: dict[str, tuple[str, bytes, str]] = {}


def _registre(metadonnees: bytes, data: bytes, prefix: str) -> tuple[dict, str]:
    """registry_from_metadata et son texte, gardés tant que ni les métadonnées
    ni les octets du bloc ne changent. 5 s par gros bloc : à chaque essai, les
    11 blocs de Jet Set Radio étaient refaits pour un ou deux vraiment changés."""
    import pickle
    h = hashlib.sha256(len(metadonnees).to_bytes(8, 'little') + metadonnees)
    h.update(data)
    garde = _REGISTRES.get(prefix)
    if garde is None or garde[0] != h.hexdigest():
        registry = registry_from_metadata(json.loads(metadonnees.decode('utf-8')), data, prefix)
        garde = (h.hexdigest(), pickle.dumps(registry), json.dumps(registry, sort_keys=True, separators=(',', ':')))
        _REGISTRES[prefix] = garde
    return pickle.loads(garde[1]), garde[2]


def translate_blocks(blocks: list[dict], work: Path, recompile, stage: Path, translator: str = '',
                     setjmp: dict | None = None, taches: int = 1) -> list:
    """Traduit les blocs, plusieurs à la fois : chacun est un programme à part.

    Jet Set Radio a 11 blocs de 20 à 40 s chacun, traduits l'un après l'autre
    sur un seul cœur. Le rangement dans stage reste dans l'ordre des blocs :
    le résultat ne dépend pas de celui qui finit le premier."""
    setjmp = setjmp or {}
    if taches > 1 and len(blocks) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(min(taches, len(blocks))) as equipe:
            # Les plus gros d'abord : le dernier à finir fixe l'attente.
            ordre = sorted(blocks, key=lambda b: -len(b['data']))
            list(equipe.map(lambda b: _traduire_bloc(b, work, recompile, translator, setjmp.get(_key(b), ())), ordre))
    lignes = []
    for block in blocks:
        lignes += translate_block(block, work, recompile, stage, translator, setjmp.get(_key(block), ()))
    return lignes


def _traduire_bloc(block: dict, work: Path, recompile, translator: str = '', setjmp=()) -> Path:
    """Traduction d'un bloc dans son propre dossier ; rien à faire s'il n'a pas changé."""
    key = _key(block)
    out = work / 'blocs' / key
    # Un programme lu sur le disque nomme lui-même ses fonctions de tâche dans
    # ses constantes : on les traduit toutes d'un coup (voir code_constants).
    targets = set(block['targets'])
    if block.get('disc'):
        targets |= code_constants(block['data'], block['base'])
        targets |= table_pointers(block['data'], block['base'])
        targets |= indexed_table_pointers(block['data'], block['base'])
        targets |= fonctions_apres_fin(block['data'], block['base'])
    if block.get('virtuel') is not None:
        # Un module Windows CE nomme ses fonctions par leur adresse virtuelle.
        targets |= fonctions_du_module(block['data'], block['base'], block['virtuel'])
    targets_text = ''.join(f'0x{t:08X}\n' for t in sorted(targets))
    marker = out / 'cibles.txt'
    runtime_pc_literals = block.get('virtuel') is not None
    externes = ','.join(f'{x:08X}' for x in setjmp)
    stamp = (f'# {translator} {FORMAT} {GATE_POLICY} runtime-pc-literals={int(runtime_pc_literals)}'
             + (f' setjmp={externes}' if externes else '') + '\n' + targets_text)
    if not (marker.is_file() and marker.read_text(encoding='ascii') == stamp):
        if out.exists(): shutil.rmtree(out)
        out.mkdir(parents=True)
        (out / 'bloc.bin').write_bytes(block['data'])
        (out / 'entrees.txt').write_text(targets_text, encoding='ascii')
        if runtime_pc_literals:
            recompile(out / 'bloc.bin', out / 'src/game', out / 'include/game', block['base'],
                      out / 'entrees.txt', runtime_pc_literals=True)
        else:
            recompile(out / 'bloc.bin', out / 'src/game', out / 'include/game', block['base'], out / 'entrees.txt',
                      **({'setjmp_externes': externes} if externes else {}))
        marker.write_text(stamp, encoding='ascii')
    return out


def translate_block(block: dict, work: Path, recompile, stage: Path, translator: str = '',
                    setjmp=()) -> list[tuple[int, str, bytes, bytes]]:
    """Translate one learned RAM block into renamed sources inside stage."""
    key = _key(block)
    out = _traduire_bloc(block, work, recompile, translator, setjmp)
    runtime_pc_literals = block.get('virtuel') is not None
    import json
    metadata_path = out / 'src/game' / FILENAME
    if not metadata_path.is_file():
        raise ValueError('Complete emitted identity metadata is required; regenerate this translation.')
    registry, registry_text = _registre(metadata_path.read_bytes(), block['data'], f'L{key}')
    by_name = {entry['name']: entry for entry in registry['entries']}
    header = (out / 'include/game/game_functions.h').read_text(encoding='utf-8')
    defined = set(re.findall(r'\bvoid func_(8C[0-9A-F]{6})\(', header))
    prefix = f'L{key}_'
    rename = re.compile(r'\b(func|impl)_(8C[0-9A-F]{6})\b')
    # Data compiled as code can branch outside RAM; no stub exists for that.
    outside = re.compile(r'\bfunc_((?!8C)[0-9A-F]{8})\(cpu\)')
    outside_tail = re.compile(
        r'__attribute__\(\(musttail\)\)\s+return\s+func_((?!8C)[0-9A-F]{8})\(cpu\);')
    def swap(m):
        if m.group(1) == 'impl' or m.group(2) in defined: return prefix + m.group(0)
        return m.group(0)
    decls = ''.join(f'void {prefix}func_{a}(SH4CPU *cpu);\n' for a in sorted(defined))
    _write_if_changed(stage / 'include/game' / f'learned_{key}.h',
                      '#pragma once\n#include "recompiler/sh4_cpu.h"\n' + decls)
    entries = []
    # Le nom vient de celui du fichier traduit (game_code_000.c, ou
    # game_code_8C0123A0.c avec --stable-files) : il ne change pas d'un essai à
    # l'autre, et sync_tree ne fait recompiler que ce qui a changé.
    legers = {n.strip() for n in (out / 'src/game/compilation-legere.txt').read_text(encoding='utf-8').split()} \
        if (out / 'src/game/compilation-legere.txt').is_file() else set()
    nouveaux_legers = []
    for source in sorted((out / 'src/game').glob('game_code_*.c')):
        text = rename.sub(swap, source.read_text(encoding='utf-8'))
        # A terminal call must remain a jump after moving to the dispatcher.
        # Replace the whole return statement before handling ordinary calls;
        # a C compound block cannot be used as the return expression.
        text = outside_tail.sub(lambda m:
            f'{{ cpu->pc = 0x{m.group(1)}u; __attribute__((musttail)) return sh4_jump_indirect(cpu); }}', text)
        text = outside.sub(lambda m: f'{{ cpu->pc = 0x{m.group(1)}u; sh4_call_indirect(cpu); }}', text)
        text = text.replace('#include "game/game_functions.h"\n',
                            f'#include "game/game_functions.h"\n#include "game/learned_{key}.h"\n', 1)
        nom = f'game_code_L{key}_{source.stem[len("game_code_"):]}.c'
        _write_if_changed(stage / 'src/game' / nom, text)
        if source.name in legers: nouveaux_legers.append(nom)
        for name in FUNC_DEF.findall(text):
            if name not in by_name:
                raise ValueError('An emitted function has no complete identity proof')
            row = by_name[name]
            if runtime_pc_literals:
                # Only this path supplies runtime PC-relative literals and
                # permits the separately guarded virtual-relocation fallback.
                row = dict(row, virtual_block=True)
            entries.append(row)
    registry_path = stage / 'src/game' / ('guards-' + key + '.json')
    _write_if_changed(registry_path, registry_text)
    if nouveaux_legers:
        # Une fonction géante du bloc reste compilée sans optimisation (voir
        # pal-prototype/CMakeLists.txt) : sous son nouveau nom aussi.
        liste = stage / 'src/game/compilation-legere.txt'
        deja = liste.read_text(encoding='utf-8').split() if liste.is_file() else []
        _write_if_changed(liste, ''.join(n + '\n' for n in deja + [n for n in nouveaux_legers if n not in deja]))
    return entries


def write_learned_table(stage: Path, entries, blocks=()):
    """Complete parent guards for new entries; legacy three/four tuples remain supported.

    blocks : les blocs appris traduits ; ceux capturés par les pages d'un
    processus donnent leur disposition (adresse virtuelle, place, taille) à
    phantom_learned_virtual, qui retrouve leur code quand Windows CE a posé ces
    pages ailleurs dans un autre lancement."""
    layouts = [(b['virtuel'], b['base'], len(b['data'])) for b in blocks if b.get('virtuel') is not None]
    return write_table(stage, entries, layouts=layouts)


def patch_dispatch(stage: Path):
    path = stage / 'src/game/dispatch_table.c'
    text = path.read_text(encoding='utf-8')
    if 'phantom_learned_function' in text:
        checked = _interprete(_call_frames(_guard_memo(_test_stop_on_unresolved(add_checked_tail_resolver(_virtual_lookup(text))))))
        if checked != text:
            path.write_text(checked, encoding='utf-8', newline='\n')
        return
    hook = '#ifdef DCRECOMP_ABI_CHECK\n    /* SH-4 keeps'
    miss = '    else {\n        /* BIOS/Boot ROM calls and null pointers are a no-op'
    if text.count(hook) != 1 or text.count(miss) != 1:
        raise RuntimeError('Table de répartition Dreamcast inattendue.')
    checked = '        fn(cpu);\n        static int abi_log = 0;\n'
    plain = '    if (fn) { fn(cpu); }\n'
    if text.count(checked) != 1 or text.count(plain) != 1:
        raise RuntimeError('Table de répartition Dreamcast inattendue.')
    # The emitter tracks the compiled key before any profile selection.
    # An overlay selector may replace find_function's declaration, but cannot
    # remove or reconstruct these explicit translation coordinates.
    compiled = '    uint32_t translated_lookup = lookup;\n'
    bootstrap = '            translated_lookup = (phys + 0xC100) | 0x80000000;\n'
    if text.count(compiled) != 1 or text.count(bootstrap) != 1:
        raise RuntimeError('Coordonnées de répartition Dreamcast inattendues.')
    text = text.replace('#include <stddef.h>\n', '#include <stddef.h>\n'
                        'void (*phantom_learned_function(SH4CPU *cpu, uint32_t addr))(SH4CPU *cpu);\n'
                        'void phantom_unresolved(SH4CPU *cpu);\n'
                        'void phantom_replaced_boot(SH4CPU *cpu);\n'
                        'int phantom_original_matches(SH4CPU *cpu, uint32_t translated, uint32_t live);\n'
                        'void phantom_stack_switched(SH4CPU *cpu, uint32_t sp0, uint32_t ret, int sp_loaded);\n', 1)
    text = text.replace(hook,
                        '    int original_changed = fn && !phantom_original_matches(cpu, translated_lookup, lookup);\n'
                        '    if (original_changed) fn = NULL;\n'
                        # A rejected BOOT copy may have left its -C100 or VA
                        # relocation. Learned code is compiled at lookup, so
                        # always derive its coordinates afresh when selected.
                        '    if (!fn) {\n'
                        '        fn = phantom_learned_function(cpu, lookup);\n'
                        '        sh4_reloc = fn && (cpu->mmucr & 1u) && (cpu->pc < 0x80000000u || cpu->pc >= 0xC0000000u) ? cpu->pc - lookup : 0;\n'
                        '    }\n'
                        '    if (original_changed && !fn) phantom_replaced_boot(cpu);\n' + hook, 1)
    # A call that comes back on another stack is a game thread switch.
    text = text.replace(checked, '        uint32_t sp_loads = sh4_sp_loads;\n        fn(cpu);\n'
                        '        if (cpu->r[15] != saved[7] || (sh4_sp_loads != sp_loads && cpu->pr != from))\n'
                        '            phantom_stack_switched(cpu, saved[7], from, sh4_sp_loads != sp_loads);\n'
                        '        static int abi_log = 0;\n', 1)
    text = text.replace(plain, '    if (fn) { uint32_t sp0 = cpu->r[15], ret = cpu->pr, sp_loads = sh4_sp_loads; fn(cpu);\n'
                        '              if (cpu->r[15] != sp0 || (sh4_sp_loads != sp_loads && cpu->pr != ret))\n'
                        '                  phantom_stack_switched(cpu, sp0, ret, sh4_sp_loads != sp_loads); }\n', 1)
    text = text.replace(miss, '    else {\n        phantom_unresolved(cpu);\n' + miss[len('    else {\n'):], 1)
    text = _interprete(_call_frames(_guard_memo(_test_stop_on_unresolved(add_checked_tail_resolver(_virtual_lookup(text))))))
    path.write_text(text, encoding='utf-8', newline='\n')


def _test_stop_on_unresolved(text: str) -> str:
    """Optional first-failure boundary, after the recorder closed its files.

    The normal dispatcher and its terminal copy both record before calling
    this helper. It never returns to guest callers in this explicitly enabled
    test mode; exit runs the existing RAM/AICA atexit hook instead of inventing
    a guest RTS, unwinding a partial prologue, or jumping across native fibers.
    """
    recorder = '        phantom_unresolved(cpu);\n'
    guarded = recorder + '        phantom_test_stop_on_unresolved(cpu);\n'
    signature = 'static void phantom_test_stop_on_unresolved(SH4CPU *cpu) {'
    if signature in text:
        if text.count(guarded) != text.count(recorder):
            raise RuntimeError('Arrêt de diagnostic incomplet dans le répartiteur Dreamcast.')
        return text
    anchor = 'void sh4_call_indirect(SH4CPU *cpu) {\n'
    if text.count(anchor) != 1 or text.count(recorder) != 2:
        raise RuntimeError('Table de répartition Dreamcast inattendue pour le diagnostic.')
    helper = r'''#include <stdlib.h>
/* Test-only: capture first, then terminate without returning to guest code. */
static void phantom_test_stop_on_unresolved(SH4CPU *cpu) {
    const char *stop = getenv("DCRECOMP_TEST_STOP_ON_UNRESOLVED");
    if (stop && stop[0] == '1' && stop[1] == '\0') {
        fprintf(stderr, "[DISPATCH] unresolved call to 0x%08X (pr=0x%08X) [test stop]\n",
                cpu->pc, cpu->pr);
        fflush(NULL);
        exit(1);
    }
}

'''
    return text.replace(recorder, guarded).replace(anchor, helper + anchor, 1)


def _guard_memo(text: str) -> str:
    """Le répartiteur réutilise la dernière preuve tant que rien n'a changé
    (recompiler/sh4_guard_memo.h). La sélection complète, inchangée, n'est
    refaite que sinon ; dans l'appel ordinaire comme dans le saut terminal."""
    if 'sh4_memo_find' in text:
        return text
    include = '#include <stddef.h>\n'
    select = '    void (*fn)(SH4CPU *cpu) = find_function(lookup);\n'
    outer = '    uint32_t outer_reloc = sh4_reloc;\n'
    changed = '    int original_changed = fn && '
    done = '    if (original_changed && !fn) phantom_replaced_boot(cpu);\n'
    if text.count(include) != 1 or any(text.count(part) != 2 for part in (select, outer, changed, done)):
        raise RuntimeError('Table de répartition Dreamcast inattendue pour les gardes mémorisées.')
    text = text.replace(include, include + '#include "recompiler/sh4_guard_memo.h"\n', 1)
    text = text.replace(select, '    const uint32_t memo_lookup = lookup;\n'
                        '    uint32_t memo_reloc = 0;\n'
                        '    int original_changed = 0;\n'
                        '    void (*fn)(SH4CPU *cpu) = sh4_memo_find ? sh4_memo_find(cpu, lookup, &memo_reloc) : NULL;\n'
                        '    void (*const memo_fn)(SH4CPU *cpu) = fn;\n'
                        '    if (!fn) {\n'
                        '        if (sh4_memo_begin) sh4_memo_begin(cpu);\n'
                        '        fn = find_function(lookup);\n'
                        '    }\n')
    text = text.replace(outer, outer + '    if (memo_fn) sh4_reloc = memo_reloc;\n    else {\n')
    text = text.replace(changed, '    original_changed = fn && ')
    return text.replace(done, '    if (sh4_memo_store) sh4_memo_store(cpu, memo_lookup, sh4_reloc, fn);\n    }\n' + done)


def _call_frames(text: str) -> str:
    """Chaque appel du répartiteur garde son adresse de retour et sa pile
    (recompiler/sh4_call_frame.h) : un saut calculé vers les deux est un retour
    (jmp @r2 après sts pr,r2), et un RTS qui vise une autre adresse continue
    là-bas avant de rendre la main à l'appelant."""
    if 'sh4_call_frame_open' in text:
        return text
    include = '#include <stddef.h>\n'
    handled = '    if (sh4_handle_instruction_exception(cpu)) return;\n'
    tail = '    if (sh4_handle_instruction_exception(cpu)) return phantom_native_handled;\n'
    noop = 'static void phantom_native_handled(SH4CPU *cpu) {(void)cpu;}\n'
    switched = ('cpu->r[15] != {sp} || (sh4_sp_loads != sp_loads && cpu->pr != {ret}))\n'
                '{pad}    phantom_stack_switched(cpu, {sp}, {ret}, sh4_sp_loads != sp_loads);')
    plain = ('    if (fn) { uint32_t sp0 = cpu->r[15], ret = cpu->pr, sp_loads = sh4_sp_loads; fn(cpu);\n'
             '              if (' + switched.format(sp='sp0', ret='ret', pad=' ' * 14) + ' }\n')
    # La variante des jeux livrés (DCRECOMP_ABI_CHECK, pal-prototype/CMakeLists.txt).
    checked = ('        fn(cpu);\n        if (' + switched.format(sp='saved[7]', ret='from', pad=' ' * 8) + '\n')
    if any(text.count(part) != 1 for part in (include, handled, tail, noop, plain, checked)):
        raise RuntimeError('Table de répartition Dreamcast inattendue pour les appels en cours.')
    # Une remontée native (retour d'appel système de Windows CE) revient ici
    # sans passer par la fin des appels plus bas.
    restore = '    { Sh4CallFrame *outer_frames = sh4_call_frames;\n' \
              '      if (sh4_handle_instruction_exception(cpu)) { sh4_call_frames = outer_frames; return; } }\n'
    text = text.replace(include, include + '#include "recompiler/sh4_call_frame.h"\n'
                        'void (*phantom_checked_native_tail(SH4CPU *cpu))(SH4CPU*);\n', 1)
    text = text.replace(handled, restore, 1)
    text = text.replace(tail, restore.replace('return;', 'return phantom_native_handled;')
                        + '    if (sh4_jump_returns(cpu)) return phantom_native_returned;\n', 1)
    text = text.replace(noop, noop + '/* Le saut rend la main : mêmes registres qu\'après un RTS. */\n'
                        'static void phantom_native_returned(SH4CPU *cpu) {cpu->pr = cpu->pc; sh4_rts_completed(cpu);}\n'
                        '/* Il part chez une autre tâche : phantom_stack_switched prend PC, PR est déjà le sien. */\n'
                        'int sh4_jump_switches(SH4CPU *cpu) {return sh4_jump_to_task(cpu) && (sh4_jump_switched = 1);}\n', 1)

    def loop(sp, ret):
        return ('        Sh4CallFrame frame;\n'
                '        sh4_call_frame_open(&frame, cpu);\n'
                '        for (;;) {\n'
                '            fn(cpu);\n'
                '            unsigned switches = sh4_stack_switches;   /* cette fin d\'appel-ci change-t-elle de tâche ? */\n'
                '            if (' + switched.format(sp=sp, ret=ret, pad=' ' * 12) + '\n'
                '            if (sh4_stack_switches != switches || !sh4_return_elsewhere(cpu, &frame)) break;\n'
                '            /* Cible inconnue : signalée et apprise, puis retour comme avant. */\n'
                '            uint32_t unknown = sh4_unresolved_count;\n'
                '            fn = phantom_checked_native_tail(cpu);\n'
                '            if (sh4_unresolved_count != unknown) break;\n'
                '        }\n'
                '        sh4_call_frame_close(&frame);\n')
    text = text.replace(checked, loop('saved[7]', 'from'), 1)
    return text.replace(plain, '    if (fn) {\n'
                        '        uint32_t sp0 = cpu->r[15], ret = cpu->pr, sp_loads = sh4_sp_loads;\n'
                        + loop('sp0', 'ret') + '    }\n', 1)


# Code appris dans une autre disposition des pages Windows CE (voir
# emission_identity.layout_source) : même adresse virtuelle, autre place
# physique. lookup devient la place traduite choisie, donc sh4_reloc aussi.
def _interprete(text: str) -> str:
    """Un appel que rien ne traduit est exécuté instruction par instruction
    (pal-prototype/interprete.c) au lieu d'être sauté. Le choix se fait dans la
    sélection complète : la mémoire des preuves le garde comme une traduction."""
    if 'sh4_interprete_choix' in text:
        return text
    include = '#include "recompiler/sh4_guard_memo.h"\n'
    chosen = ("        sh4_reloc = fn && (cpu->mmucr & 1u) && (cpu->pc < 0x80000000u || cpu->pc >= 0xC0000000u) "
              "? cpu->pc - lookup : 0;\n    }\n    if (sh4_memo_store)")
    if text.count(include) != 1 or text.count(chosen) != 2:
        raise RuntimeError('Table de répartition Dreamcast inattendue pour l’interpréteur.')
    # Référence faible : une table liée sans le moteur complet (essais) signale
    # l'appel inconnu comme avant.
    text = text.replace(include, include + 'extern void (*sh4_interprete_choix(SH4CPU *cpu, uint32_t lookup, int replaced))(SH4CPU *cpu) '
                                           '__attribute__((weak));\n')
    stored = '    }\n    if (sh4_memo_store)'
    return text.replace(chosen, chosen[:-len(stored)]
                        + '        if (!fn && sh4_interprete_choix) fn = sh4_interprete_choix(cpu, lookup, original_changed);\n' + stored)


LEARNED_LOOKUP = '        fn = phantom_learned_function(cpu, lookup);\n'
VIRTUAL_LOOKUP = '        if (!fn) fn = phantom_learned_virtual(cpu, &lookup);\n'
VIRTUAL_DECLARATION = 'void (*phantom_learned_virtual(SH4CPU *cpu, uint32_t *key))(SH4CPU *cpu);\n'


def _virtual_lookup(text: str) -> str:
    '''Ajoute la recherche par disposition à un répartiteur déjà relié au code
    appris, dans sa sélection et dans la copie du résolveur terminal.'''
    if 'phantom_learned_virtual' in text:
        return text
    if LEARNED_LOOKUP not in text:
        raise RuntimeError('Table de répartition Dreamcast inattendue.')
    text = text.replace(LEARNED_LOOKUP, LEARNED_LOOKUP + VIRTUAL_LOOKUP)
    declaration = 'void (*phantom_learned_function(SH4CPU *cpu, uint32_t addr))(SH4CPU *cpu);\n'
    if text.count(declaration) != 1:
        raise RuntimeError('Table de répartition Dreamcast inattendue.')
    return text.replace(declaration, declaration + VIRTUAL_DECLARATION, 1)


STUB = re.compile(r'(void func_(8C[0-9A-F]{6})\(SH4CPU \*cpu\) \{\n    /\* Stub:[^\n]*\*/\n)    \(void\)cpu;\n')


def dynamic_stubs(stage: Path):
    """Direct calls to code outside the translation go through the dispatcher,
    where learned code is found and anything still missing is reported."""
    path = stage / 'src/game/game_stubs.c'
    if not path.is_file(): return
    text = path.read_text(encoding='utf-8')
    # + sh4_reloc : le relais part de l'adresse où tourne son appelant (adresse
    # virtuelle d'un module Windows CE, voir static_recompile._code_reloc).
    text = STUB.sub(lambda m: m.group(1) + f'    cpu->pc = 0x{m.group(2)}u + sh4_reloc; sh4_call_indirect(cpu);\n', text)
    path.write_text(text, encoding='utf-8', newline='\n')


def write_profile(stage: Path, irq: int | None, flags: int):
    _write_if_changed(stage / 'src/game/phantom_profile.c',
                      '/* Generated by the compiler from this disc. */\n#include <stdint.h>\n'
                      f'const uint32_t phantom_profile_irq = 0x{(irq or 0):08X}u;\n'
                      f'const unsigned phantom_profile_flags = {flags}u;\n')


def _retry_cache_paths_valid(root: Path) -> bool:
    """A retry may read existing knowledge, but only files inside its cache."""
    state = root / 'profil.json'
    if not state.exists():
        return True
    cache = root.resolve()
    if state.resolve().parent != cache:
        return False
    profile = json.loads(state.read_text(encoding='utf-8'))
    if (not isinstance(profile, dict)
            or not isinstance(profile.get('principal', []), list)
            or not isinstance(profile.get('blocs', []), list)):
        return False
    for block in profile.get('blocs', []):
        if not isinstance(block, dict):
            return False
        filename = block.get('fichier', '')
        if (not isinstance(filename, str)
                or not re.fullmatch(r'bloc-[0-9a-f]{12}\.bin', filename)
                or block.get('source', 'disque') not in ('disque', 'fenetre')
                or (block.get('virtuel') is not None
                    and not (isinstance(block['virtuel'], str)
                             and re.fullmatch(r'0x[0-9A-Fa-f]{8}', block['virtuel'])))
                or (root / filename).resolve().parent != cache):
            return False
    return True


def _valid_learning_records(out: Path, code: bytes, known_blocks: list[dict] | None = None) -> bool:
    """Check the current recorder's RAM ranges and files before a retry.

    A process error is not progress merely because a listing exists. In
    particular, never open a dump outside this run or count an empty/data
    target as newly discovered executable code.
    """
    run = out.resolve()
    listing = out / 'appels.txt'
    if listing.resolve().parent != run:
        return False
    lines = _recorder_lines(listing)
    proofs = {}
    pointer = out / wince_loaded.RUN_MANIFEST
    try:
        if pointer.resolve().parent == run and pointer.is_file():
            state = json.loads(pointer.read_bytes())
            if isinstance(state, dict) and state.get('format') == 'phantom-wince-module-run-v1':
                proofs = wince_loaded.load_proofs(out, state.get('proofs'))
    except (OSError, ValueError, TypeError):
        pass
    found = False
    for line in lines:
        parts = line.split()
        if not parts:
            continue
        if parts[0] == 'principal' and len(parts) in (2, 3):
            target = int(parts[1], 16)
            if len(parts) == 3 and not 0 <= int(parts[2], 16) <= 0xFFFFFFFF:
                return False
            off = target - 0x8C010000
            if (target & 1 or not 0 <= off < len(code)
                    or not plausible_entry(code, off, True)):
                return False
        elif parts[0] == 'bloc' and len(parts) in (7, 8):
            target, caller, base, size = (int(value, 16) for value in parts[1:5])
            if (not 0 <= caller <= 0xFFFFFFFF or target & 1 or base & 1
                    or not 0x8C001000 <= base <= target < base + size <= 0x8D000000
                    or not re.fullmatch(r'bloc-[0-9]{3}\.bin', parts[5])
                    or parts[6] not in ('disque', 'vecteur', 'programme', 'fenetre')):
                return False
            virtual = None
            if len(parts) == 8:
                # Adresse virtuelle du début (learn.c, sous la MMU) : hors de
                # P1/P2, même décalage dans la page que la place physique.
                if not re.fullmatch(r'0x[0-9A-Fa-f]{8}', parts[7]):
                    return False
                virtual = int(parts[7], 16)
                if (0x80000000 <= virtual < 0xC0000000 or (virtual ^ base) & 0x3FF
                        or virtual + size > 0x100000000):
                    return False
            dump = (out / parts[5]).resolve()
            if dump.parent != run:
                return False
            data = dump.read_bytes()
            if len(data) != size:
                return False
            disc = parts[6] != 'fenetre'
            if not disc:
                # A return into a loaded disc program may have no prologue.
                # As in merge_run, that is still disc code, but only when the
                # complete captured window matches bytes already known from
                # the disc. A partial signature alone does not grant trust.
                for block in known_blocks or ():
                    off = base - block['base']
                    if (block.get('disc') and 0 <= off
                            and off + len(data) <= len(block['data'])
                            and block['data'][off:off + len(data)] == data):
                        disc = True
                        break
            named = wince_loaded.named_targets(data, base, virtual, proofs)
            if not cible_appelee(data, target, base, disc, virtual) and target not in named:
                return False
        else:
            return False
        found = True
    return found


def _learning_progress_after_error(out: Path, boot: Path) -> int:
    """Validate a retry against this raw boot's cache, without saving it."""
    try:
        from wince_boot import split_boot
        layout = split_boot(boot.read_bytes())
        root = cache_root(layout.raw_sha1)
        if not _retry_cache_paths_valid(root):
            return 0
        learned = Learned(root)
        if not _valid_learning_records(out, layout.code, learned.blocks):
            return 0
        return learned.merge_run(out, 0x8C010000 + len(layout.code), boot_code=layout.code,
                                 persist_proofs=False)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        # A missing/corrupt record, boot or cache cannot turn an error into
        # a successful learning step. The caller keeps its strict failure.
        return 0


# Rythmes des touches pendant un essai d'apprentissage. Le premier, rapide,
# traverse vite les écrans ; le second laisse les menus se charger : Start
# trois fois pour les écrans titres, puis A toutes les 10 s. Des essais faits
# au second rythme atteignaient du code que le premier ne voyait jamais
# (Rainbow Six, Shenmue II, Jet Set Radio, 01/12/2026).
RYTHMES_TOUCHES = (
    dict(DCRECOMP_TEST_START_MS='12000', DCRECOMP_TEST_START_EVERY_MS='3000',
         DCRECOMP_TEST_A_MS='14000', DCRECOMP_TEST_A_EVERY_MS='2500'),
    dict(DCRECOMP_TEST_START_MS='15000', DCRECOMP_TEST_START_EVERY_MS='5000', DCRECOMP_TEST_START_COUNT='3',
         DCRECOMP_TEST_A_MS='30000', DCRECOMP_TEST_A_EVERY_MS='10000'),
)


def learning_run(exe: Path, boot: Path, disc: Path, out: Path, seconds: int = 75, rythme: int = 0) -> None:
    """Run the game hidden, with Start and A pressed now and then."""
    if out.exists(): shutil.rmtree(out)
    out.mkdir(parents=True)
    # Without EXACT the Windows runtime can recover a populated VMU from a
    # sibling folder and open that player's card instead of this fresh one.
    env = dict(os.environ, PHANTOM_DC_LEARN_DIR=str(out), DCRECOMP_TEST_HIDDEN='1', SDL_AUDIODRIVER='dummy',
               DCRECOMP_TEST_NO_CONTROLLERS='1',
               DCRECOMP_NO_PRESENT='1', DCRECOMP_TEST_VMU=str(out / 'carte.vmu'), PHANTOM_DC_VMU_EXACT='1',
               PHANTOM_DC_SON_ANALYSE='0',
               DCRECOMP_TEST_CLOSE_MS=str(seconds * 1000))
    for k in ('DCRECOMP_TEST_START_COUNT', 'DCRECOMP_TEST_CONTROLLER_DESCRIPTOR'): env.pop(k, None)
    env.update(RYTHMES_TOUCHES[rythme % len(RYTHMES_TOUCHES)])
    # Learning always uses its synthetic keyboard, independently of any
    # controller assignments inherited from a user's game session.
    for key in list(env):
        if key.startswith('PHANTOM_CONTROLLER_P') and key[len('PHANTOM_CONTROLLER_P'):].isdigit():
            env.pop(key)
    env.update(PHANTOM_CONTROLLER_P1='keyboard', PHANTOM_CONTROLLER_P2='none',
               PHANTOM_CONTROLLER_P3='none', PHANTOM_CONTROLLER_P4='none')
    for k in ('PHANTOM_DC_VMU', 'DCRECOMP_TEST_IRQ_ADDR'): env.pop(k, None)
    # La mémoire du jeu à la fin de l'essai, réduite à ses suites de mots
    # (garder_mots_memoire) pour tables_en_memoire. Une mémoire déjà demandée
    # par l'appelant (atelier, observation) reste où il l'a demandée.
    memoire_propre = not env.get('PHANTOM_DC_RAM')
    memoire = out / 'memoire.bin' if memoire_propre else Path(env['PHANTOM_DC_RAM'])
    env['PHANTOM_DC_RAM'] = str(memoire)
    with (out / 'journal.log').open('wb') as log:
        try:
            result = subprocess.run([str(exe), str(boot), str(disc)], cwd=exe.parent, env=env, stdout=log,
                                    stderr=subprocess.STDOUT, timeout=seconds + 20,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            wince_loaded.capture_ram(memoire, out)
            garder_mots_memoire(memoire, out / MOTS_MEMOIRE, memoire_propre)
            if os.getenv('PHANTOM_DC_STRICT_LEARN') == '1' and result.returncode:
                progress = _learning_progress_after_error(out, boot) if result.returncode == 1 else 0
                if progress:
                    log.write(('[LEARN] Runtime stopped with code 1 after recording '
                               f'{progress} new valid entries; rebuild required.\n').encode('ascii'))
                    return
                raise RuntimeError('Le moteur d’essai s’est arrêté avec le code ' + str(result.returncode) + '.')
        except subprocess.TimeoutExpired:
            wince_loaded.capture_ram(memoire, out)
            garder_mots_memoire(memoire, out / MOTS_MEMOIRE, memoire_propre)
            if os.getenv('PHANTOM_DC_STRICT_LEARN') == '1':
                raise RuntimeError('Le moteur d’essai ne s’est pas fermé dans le délai prévu.')
