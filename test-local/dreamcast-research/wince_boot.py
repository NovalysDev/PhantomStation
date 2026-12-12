"""Keep a Windows CE GD-ROM boot header separate from executable SH-4 code.

The existing package and learning identity is the SHA-1 of the complete boot
file. Its first 2048 bytes are a descriptor loaded at 0x8CE01000; the remaining
bytes are executable code loaded at 0x8C010000. Translating the descriptor as
code shifts every PC-relative address by 0x800 and starts in data.

Reference for the memory layout (not copied implementation):
https://github.com/flyinghead/flycast/blob/master/core/reios/reios.cpp
"""
from dataclasses import dataclass
import hashlib
import struct


HEADER_SIZE = 0x800
HEADER_ADDRESS = 0x8CE01000
CODE_ADDRESS = 0x8C010000
MAGIC = 0x1AD6


@dataclass(frozen=True)
class BootLayout:
    code: bytes
    header: bytes
    raw_sha1: str

    @property
    def is_wince(self) -> bool:
        return bool(self.header)


def split_boot(raw: bytes) -> BootLayout:
    """Validate the CE descriptor, preserving the SHA-1 of the original file.

    Native boots are returned unchanged. A file with the CE magic but a
    truncated/inconsistent descriptor is refused rather than translated as
    instructions. The C helper wince_boot.h enforces the same runtime checks.
    """
    raw_sha1 = hashlib.sha1(raw).hexdigest()
    if len(raw) < 4 or int.from_bytes(raw[:4], 'little') != MAGIC:
        return BootLayout(code=raw, header=b'', raw_sha1=raw_sha1)
    if len(raw) < HEADER_SIZE + 16:
        raise ValueError('Programme Windows CE tronqué avant son point d’entrée.')
    source_base, offset, size, destination = struct.unpack_from('<IIII', raw, 0x14)
    if (source_base != CODE_ADDRESS & 0x1fffffff or destination != source_base
            or offset != HEADER_SIZE or size != len(raw) - HEADER_SIZE):
        raise ValueError('Descripteur du programme Windows CE invalide.')
    if size > 16 * 1024 * 1024 - (CODE_ADDRESS & 0xffffff):
        raise ValueError('Le programme Windows CE dépasse la mémoire du jeu.')
    return BootLayout(code=raw[HEADER_SIZE:], header=raw[:HEADER_SIZE], raw_sha1=raw_sha1)


# Image ROM de Windows CE (2 décembre 2026). Le programme de démarrage des
# jeux Windows CE est une image ROM complète : noyau (nk.exe) et modules
# « XIP », exécutés là où ils sont dans l'image (coredll.dll, filesys.exe,
# gwes.exe, ddraw.dll, les DLL du jeu...). Chaque module tourne à son adresse
# virtuelle (0x00011000 pour un programme, 0x01E01000 pour coredll), que la
# MMU fait correspondre à sa place dans l'image. Le répartiteur cherche la
# traduction à l'adresse physique : ces fonctions ne se trouvaient qu'une par
# une, un essai d'apprentissage à la fois (Sega Rally 2 en était encore à 7
# tâches après 5 essais). La table des modules de l'image les donne toutes.
#
# ROMHDR (romldr.h) : dllfirst, dlllast, physfirst, physlast, nummods, ...,
# 0x54 octets, suivi de nummods TOCentry de 32 octets (attributs, date, taille,
# nom, e32, o32, chargement). e32_rom : objcnt (16 bits), imageflags (16 bits),
# entryrva, vbase, version, stackmax, vsize, subsys, puis les unités {rva,
# taille} (0 exports, 3 exceptions). o32_rom (24 octets) : vsize, rva, psize,
# dataptr (place dans l'image), realaddr, flags. Une section marquée 0x2000
# est compressée : jamais lue ici.
ROMHDR_SIZE = 0x54
TOC_ENTRY_SIZE = 32
O32_SIZE = 24
E32_UNITS = 28
SECTION_CODE = 0x20
SECTION_EXECUTE = 0x20000000
SECTION_COMPRESSED = 0x2000


@dataclass(frozen=True)
class RomSection:
    virtual: int      # adresse de liaison (vbase + rva)
    physical: int     # adresse P1 dans l'image
    size: int         # octets présents dans l'image
    code: bool


@dataclass(frozen=True)
class RomModule:
    name: str
    vbase: int
    entry: int                    # adresse virtuelle du point d'entrée
    exports: tuple[int, int]      # (rva, taille) ; (0, 0) sans exports
    sections: tuple[RomSection, ...]

    def physical(self, virtual: int, code_only: bool = True) -> int:
        """Adresse P1 d'une adresse virtuelle du module ; -1 hors de l'image."""
        for s in self.sections:
            if (s.code or not code_only) and s.virtual <= virtual < s.virtual + s.size:
                return s.physical + (virtual - s.virtual)
        return -1


def _u32(code: bytes, offset: int) -> int:
    return int.from_bytes(code[offset:offset + 4], 'little') if 0 <= offset <= len(code) - 4 else -1


def _image_offset(code: bytes, address: int, length: int = 1) -> int:
    offset = (address & 0x1fffffff) - (CODE_ADDRESS & 0x1fffffff)
    # Adresse P1, P2 ou physique brute (0x0C...) : la même mémoire.
    return offset if address >= 0 and address >> 29 in (0, 4, 5) and 0 <= offset <= len(code) - length else -1


def rom_modules(code: bytes) -> list[RomModule]:
    """Modules d'une image ROM Windows CE ; vide pour un autre jeu.

    L'en-tête n'a pas d'adresse fixe (pas de signature « ECEC » ici) : il est
    reconnu à son contenu - début physique 0x8C010000, fin dans l'image, et une
    table de modules dont chaque nom, e32 et o32 tombe dans l'image."""
    for start in range(0, len(code) - ROMHDR_SIZE, 4):
        if _u32(code, start + 8) != CODE_ADDRESS:
            continue
        dllfirst, dlllast, physfirst, physlast, count = struct.unpack_from('<IIIII', code, start)
        if not (physfirst < physlast <= CODE_ADDRESS + len(code) and 0 < count < 256
                and dllfirst < dlllast <= 0x02000000):
            continue
        modules = _toc_modules(code, start + ROMHDR_SIZE, count)
        if modules is not None:
            return modules
    return []


def _toc_modules(code: bytes, toc: int, count: int) -> list[RomModule] | None:
    modules = []
    for index in range(count):
        entry = toc + TOC_ENTRY_SIZE * index
        if entry + TOC_ENTRY_SIZE > len(code):
            return None
        name_offset, e32, o32 = (_image_offset(code, _u32(code, entry + k), 4) for k in (16, 20, 24))
        if min(name_offset, e32, o32) < 0:
            return None
        end = code.find(b'\0', name_offset, name_offset + 64)
        if end < 0:
            return None
        objects, _flags, entry_rva, vbase = struct.unpack_from('<HHII', code, e32)
        if not 0 < objects < 32 or o32 + O32_SIZE * objects > len(code):
            return None
        sections = []
        for k in range(objects):
            vsize, rva, psize, dataptr, _real, flags = struct.unpack_from('<IIIIII', code, o32 + O32_SIZE * k)
            present = min(vsize, psize)
            if not present or flags & SECTION_COMPRESSED or _image_offset(code, dataptr, present) < 0:
                continue
            sections.append(RomSection(vbase + rva, dataptr | 0x80000000, present,
                                       bool(flags & SECTION_CODE and flags & SECTION_EXECUTE)))
        modules.append(RomModule(code[name_offset:end].decode('ascii', 'replace'), vbase, vbase + entry_rva,
                                 struct.unpack_from('<II', code, e32 + E32_UNITS), tuple(sections)))
    return modules


def module_entries(code: bytes, function_start=None) -> set[int]:
    """Entrées (adresses P1) des fonctions des modules XIP de l'image ROM.

    Le point d'entrée de chaque module et ses exports, quand leur table est en
    clair ; puis chaque constante d'une réserve de littéraux (MOV.L @(d,PC))
    et chaque mot aligné d'une section de données en clair (tables virtuelles
    des DLL du jeu, tables de rappels) qui désigne le code de son module, si
    function_start(offset dans l'image) l'accepte comme début de fonction
    (apprentissage._function_start). Les tables des services de filesys ou
    gwes sont dans des sections compressées : l'apprentissage les trouve."""
    found: set[int] = set()

    def forwarded(module: RomModule, virtual: int) -> bool:
        rva,size=module.exports
        return bool(size and module.vbase+rva <= virtual < module.vbase+rva+size)

    def candidate(module: RomModule, virtual: int) -> None:
        if forwarded(module,virtual): return
        target = module.physical(virtual)
        if target >= 0 and not target & 1 and (function_start is None
                                                or function_start(_image_offset(code, target))):
            found.add(target)

    for module in rom_modules(code):
        named = [module.entry]
        exports_rva, exports_size = module.exports
        table = -1
        if exports_size:
            table = _image_offset(code, module.physical(module.vbase + exports_rva, code_only=False), 0x28)
        if table >= 0:
            count, functions = _u32(code, table + 0x14), _u32(code, table + 0x1C)
            functions = _image_offset(code, module.physical(module.vbase + functions, code_only=False),
                                      4 * max(count, 1))
            if functions >= 0 and 0 < count < 4096:
                # Export RVAs inside the export directory are strings naming
                # another DLL/function, including when its section has CODE
                # flags. Zero RVAs are empty ordinal slots, not functions.
                named += [module.vbase+rva for k in range(count)
                          if (rva:=_u32(code,functions+4*k))>0
                          and not forwarded(module,module.vbase+rva)]
        for virtual in named:
            if forwarded(module,virtual): continue
            target = module.physical(virtual)
            if target >= 0 and not target & 1:
                found.add(target)
        for s in module.sections:
            start = _image_offset(code, s.physical, s.size)
            if not s.code:
                for o in range(start, start + s.size - 3, 4):
                    candidate(module, _u32(code, o))
                continue
            for o in range(start, start + s.size - 1, 2):
                op = int.from_bytes(code[o:o + 2], 'little')
                if op & 0xF000 == 0xD000:
                    candidate(module, _u32(code, ((o + 4) & ~3) + (op & 0xFF) * 4))
    return found
