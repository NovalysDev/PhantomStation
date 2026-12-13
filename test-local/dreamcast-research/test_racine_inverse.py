"""FSRRA (1 / racine carrée) dans le code traduit, aux valeurs limites du SH-4.

Vigilante 8 (12/12/2026) calcule la racine par 1 / FSRRA(x), sans tester 0 :
le SH-4 rend l'infini pour 0, et 1 / infini redonne 0. Notre traduction rendait
0 : vitesse infinie pour un véhicule arrêté, puis caméra invalide et écran noir.

Les suites d'instructions sont celles du jeu, écrites à la main ; aucun fichier
de jeu n'est utilisé."""
import struct
import unittest

from test_double_precision import BASE, TEMPLATE, executer, module

# 0x8C0A4740 : racine(fr4) dans fr0.
RACINE = [0xF14C,   # fmov fr4, fr1
          0xF17D,   # fsrra fr1
          0xF09D,   # fldi1 fr0
          0x000B,   # rts
          0xF013]   # fdiv fr1, fr0
# FSRRA seule, sur fr4.
SEULE = [0xF47D, 0x000B, 0x0009]
DN = 0x00040001
COPIE = 'void sh4_fmov_reg(SH4CPU *cpu, int n, int m) { cpu->fr[n] = cpu->fr[m]; }\n'


def bits(f):
    return struct.unpack('<I', struct.pack('<f', f))[0]


class RacineInverse(unittest.TestCase):
    def calculer(self, mots, registre, entree, fpscr=DN):
        binaire = struct.pack('<' + 'H' * len(mots), *mots)
        c = module.SH4Recompiler(binaire, BASE).recompile_function(BASE, {'end': BASE + len(binaire)})
        fait = executer(TEMPLATE + COPIE + c, f'''
    static SH4CPU cpu; uint32_t v = 0x{entree:08X}u;
    cpu.sr = 0x40000000u; cpu.fpscr = 0x{fpscr:08X}u; cpu.r[15] = 0x8C00F020u; cpu.pr = 0x8C0F0000u;
    memcpy(&cpu.fr[4], &v, 4);
    func_8C010000(&cpu);
    memcpy(&v, &cpu.fr[{registre}], 4); printf("%08X", v); return 0;''')
        self.assertEqual(fait.returncode, 0, fait.stdout + fait.stderr)
        return int(fait.stdout, 16)

    def test_la_racine_de_zero_vaut_zero(self):
        self.assertEqual(self.calculer(RACINE, 0, bits(0.0)), bits(0.0))

    def test_la_racine_des_nombres_ordinaires(self):
        for x in (4.0, 0.25, 65536.0):
            with self.subTest(x=x):
                self.assertEqual(self.calculer(RACINE, 0, bits(x)), bits(x ** 0.5))

    def test_les_limites(self):
        plus, moins = 0x7F800000, 0xFF800000
        for entree, attendu in ((bits(0.0), plus), (bits(-0.0), moins), (plus, bits(0.0)), (bits(4.0), bits(0.5))):
            with self.subTest(entree=hex(entree)):
                self.assertEqual(self.calculer(SEULE, 4, entree), attendu)

    def test_un_nombre_negatif_n_a_pas_de_racine(self):
        r = self.calculer(SEULE, 4, bits(-4.0))
        self.assertEqual(r & 0x7F800000, 0x7F800000)
        self.assertNotEqual(r & 0x007FFFFF, 0)

    def test_les_denormalises_suivent_DN(self):
        self.assertEqual(self.calculer(SEULE, 4, 0x00000001), 0x7F800000)
        self.assertEqual(self.calculer(SEULE, 4, 0x80000001), 0xFF800000)
        r = self.calculer(SEULE, 4, 0x00400000, fpscr=0)
        self.assertLess(r, 0x7F800000)


if __name__ == '__main__':
    unittest.main()
