"""Fonctions des modules XIP d'une image ROM Windows CE (wince_boot.module_entries).

Image entièrement synthétique : en-tête ROMHDR, table des modules, e32/o32,
un programme et une DLL. Aucun jeu ni BIOS."""
import struct
import unittest

from wince_boot import CODE_ADDRESS, module_entries, rom_modules

SIZE = 0x4000
ROMHDR = 0x3000


def image(compressed_exports=False, romhdr=True):
    code = bytearray(SIZE)

    def put(address, data):
        offset = address - CODE_ADDRESS
        code[offset:offset + len(data)] = data

    # prog.exe : code virtuel 0x00011000 -> 0x8C011000. Son point d'entrée
    # (0x00011010) charge l'adresse virtuelle 0x00011040 et l'appelle.
    put(0x8C011010, struct.pack('<4H', 0xD101, 0x410B, 0x0009, 0x0009))   # mov.l @(4,PC),r1 ; jsr @r1
    put(0x8C011018, struct.pack('<I', 0x00011040))                       # réserve de littéraux
    put(0x8C01101C, struct.pack('<2H', 0xD100, 0x0009))                  # littéral hors du module
    put(0x8C011020, struct.pack('<I', 0x00099999))
    put(0x8C011040, struct.pack('<2H', 0x000B, 0x0009))
    put(0x8C011060, struct.pack('<2H', 0x000B, 0x0009))                  # désignée par une table
    put(0x8C011800, struct.pack('<2I', 0x00011060, 0x00011061))          # données : pointeur, puis impair
    # lib.dll : code 0x01E01000 -> 0x8C012000, exports en 0x01E02000 -> 0x8C012800.
    put(0x8C012000, struct.pack('<2H', 0x000B, 0x0009))
    put(0x8C012020, struct.pack('<2H', 0x000B, 0x0009))
    exports = bytearray(0x28)
    struct.pack_into('<II', exports, 0x14, 2, 2)                         # 2 fonctions
    struct.pack_into('<I', exports, 0x1C, 0x2030)                        # tableau en rva 0x2030
    put(0x8C012800, bytes(exports))
    put(0x8C012830, struct.pack('<2I', 0x1000, 0x1020))
    # e32 (28 octets puis les unités) et o32 de chaque module.
    put(0x8C013000 + 0x100, struct.pack('<HHIIIII', 2, 0, 0x1010, 0x00010000, 0, 0x10000, 0x3000))
    put(0x8C013000 + 0x200, struct.pack('<6I', 0x100, 0x1000, 0x100, 0x0C011000, 0x00011000, 0x60000020)
        + struct.pack('<6I', 0x10, 0x2000, 0x10, 0x0C011800, 0x00012000, 0x40000040))
    put(0x8C013000 + 0x300, struct.pack('<HHIIIIIII', 2, 0, 0x1000, 0x01E00000, 0, 0x10000, 0x3000, 0, 0x2000))
    put(0x8C013000 + 0x320, struct.pack('<I', 0x40))                     # taille de la table d'exports
    put(0x8C013000 + 0x400, struct.pack('<6I', 0x100, 0x1000, 0x100, 0x0C012000, 0x03E01000, 0x60000020)
        + struct.pack('<6I', 0x100, 0x2000, 0x100, 0x0C012800, 0x03E02000,
                      0x40002040 if compressed_exports else 0x40000040))
    put(0x8C013000 + 0x500, b'prog.exe\0')
    put(0x8C013000 + 0x510, b'lib.dll\0')
    if romhdr:
        hdr = struct.pack('<5I', 0x01C00000, 0x02000000, CODE_ADDRESS, CODE_ADDRESS + SIZE, 2) + bytes(0x54 - 20)
        toc = b''
        for name, e32, o32 in ((0x8C013500, 0x8C013100, 0x8C013200), (0x8C013510, 0x8C013300, 0x8C013400)):
            toc += struct.pack('<8I', 7, 0, 0, 0x100, name, e32, o32, 0)
        put(CODE_ADDRESS + ROMHDR, hdr + toc)
    return bytes(code)


class WinceModules(unittest.TestCase):
    def test_forwarder_in_code_section_is_not_an_export_function(self):
        code=bytearray(image())
        # A PE export points inside the export directory: this is a forwarder
        # string, even when the image marks that entire section executable.
        struct.pack_into('<I',code,0x3400+24+20,0x60000020)
        struct.pack_into('<I',code,0x2834,0x2028)
        code[0x2828:0x282c]=b'X.f\0'
        found=module_entries(bytes(code))
        self.assertNotIn(0x8c012828,found)
        self.assertIn(0x8c012000,found)

    def test_export_directory_end_is_exclusive(self):
        code=bytearray(image())
        struct.pack_into('<I',code,0x3400+24+20,0x60000020)
        struct.pack_into('<I',code,0x2834,0x2040)
        struct.pack_into('<2H',code,0x2840,0x000b,0x0009)
        self.assertIn(0x8c012840,module_entries(bytes(code)))

    def test_named_export_holes_odd_and_forwarded_targets_are_excluded(self):
        code=bytearray(image())
        struct.pack_into('<I',code,0x3400+24+20,0x60000020)
        struct.pack_into('<I',code,0x2814,5)
        struct.pack_into('<5I',code,0x2830,0x1000,0,0x1021,0x2028,0x2050)
        struct.pack_into('<2H',code,0x2850,0x000b,0x0009)
        found=module_entries(bytes(code))
        self.assertIn(0x8c012000,found)
        self.assertIn(0x8c012850,found)
        self.assertNotIn(0x8c012021,found)
        self.assertNotIn(0x8c012828,found)

    def test_lit_la_table_des_modules(self):
        modules = rom_modules(image())
        self.assertEqual([m.name for m in modules], ['prog.exe', 'lib.dll'])
        self.assertEqual(modules[0].physical(0x00011010), 0x8C011010)
        self.assertEqual(modules[1].physical(0x01E01020), 0x8C012020)
        self.assertEqual(modules[1].physical(0x01E02000), -1)                 # données, pas du code
        self.assertEqual(modules[1].physical(0x01E02000, code_only=False), 0x8C012800)

    def test_point_d_entree_exports_littéraux_et_tables(self):
        self.assertEqual(module_entries(image()), {0x8C011010, 0x8C011040, 0x8C011060, 0x8C012000, 0x8C012020})

    def test_exports_compresses_ignores(self):
        self.assertEqual(module_entries(image(compressed_exports=True)),
                         {0x8C011010, 0x8C011040, 0x8C011060, 0x8C012000})

    def test_filtre_des_debuts_de_fonction_pour_les_littéraux(self):
        refuse = 0x8C011040 - CODE_ADDRESS
        found = module_entries(image(), lambda offset: offset != refuse)
        self.assertNotIn(0x8C011040, found)
        self.assertIn(0x8C011010, found)                                     # le point d'entrée reste

    def test_jeu_sans_image_rom(self):
        self.assertEqual(rom_modules(image(romhdr=False)), [])
        self.assertEqual(module_entries(image(romhdr=False)), set())


if __name__ == '__main__':
    unittest.main()
