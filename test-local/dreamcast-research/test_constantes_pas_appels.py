"""Une constante rangée entre deux fonctions n'est pas un appel.

F355 Challenge (12/12/2026) : des constantes 0xBxxx lues comme des BSR
coupaient ses fonctions, dont l'ordonnanceur de tâches entre son setjmp et sa
boucle. Programmes SH-4 refaits ici."""
import contextlib
import io
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / 'dcrecomp/tools')]
import static_recompile as sr

BASE = 0x8C010000
# 0x00 mov.l r14,@-r15 ; 0x02 mov #0,r1 ; 0x04 add #1,r1 ; 0x06 mov r1,r2
# 0x08 cmp/eq r1,r2 ; 0x0A bf 0x04 ; 0x0C rts ; 0x0E mov.l @r15+,r14
BOUCLE = [0x2FE6, 0xE100, 0x7101, 0x6213, 0x3210, 0x8BFB, 0x000B, 0x6EF6]
CIBLE = BASE + 6                         # au milieu de la boucle


def bsr(depuis, vers):
    return 0xB000 | (((vers - depuis - 4) >> 1) & 0xFFF)


def traduire(mots, base=BASE):
    c = sr.SH4Recompiler(struct.pack('<%dH' % len(mots), *mots), base)
    with contextlib.redirect_stdout(io.StringIO()), patch.object(sr, 'SETJMP_SITES', True):
        c.find_functions()
        ordre = sorted(c.functions)
        code = ''.join(c.recompile_function(a, c.functions[a], n) or '' for a, n in zip(ordre, ordre[1:] + [None]))
    return c, code


class ConstantesPasAppels(unittest.TestCase):
    def test_une_constante_longue_ne_coupe_pas(self):
        # 0x10 mov.l @(0x18),r3 ; rts ; nop ; nop ; 0x18 constante 0x8C01Bxxx
        for rang in (0, 1):                             # demi-mot bas, puis haut
            k = [0x1234, 0x8C01]; k[rang] = bsr(BASE + 0x18 + 2 * rang, CIBLE)
            c, code = traduire(BOUCLE + [0xD301, 0x000B, 9, 9] + k)
            self.assertNotIn(CIBLE, c.functions)
            self.assertIn('goto L_8C010004', code)      # la boucle reste une boucle
            self.assertIn(CIBLE, c.mid_entry_addrs)     # et l'adresse reste appelable
            self.assertIn(f'void func_{CIBLE:08X}(', code)

    def test_une_constante_courte_ne_coupe_pas(self):
        # 0x10 mov.w @(0x18),r3 ; rts ; nop ; nop ; 0x18 constante
        c, code = traduire(BOUCLE + [0x9302, 0x000B, 9, 9, bsr(BASE + 0x18, CIBLE), 9])
        self.assertNotIn(CIBLE, c.functions)
        self.assertIn(CIBLE, c.mid_entry_addrs)

    def test_un_vrai_appel_coupe_toujours(self):
        c, _ = traduire(BOUCLE + [bsr(BASE + 0x10, CIBLE), 9, 0x000B, 9])
        self.assertIn(CIBLE, c.functions)
        # Le même appel, vrai à un endroit et constante à un autre.
        c, _ = traduire(BOUCLE + [bsr(BASE + 0x10, CIBLE), 9, 0xD300, 0x000B, bsr(BASE + 0x18, CIBLE), 0x8C01])
        self.assertIn(CIBLE, c.functions)

    def test_un_chargement_dans_une_constante_ne_prouve_rien(self):
        # 0x10 mov.l @(0x18),r3 ; rts ; nop ; nop ; 0x18 constante dont le bas
        # se lit « mov.l @(0x1C),r3 » ; 0x1C un vrai appel.
        c, _ = traduire(BOUCLE + [0xD301, 0x000B, 9, 9, 0xD300, 0x8C01, bsr(BASE + 0x1C, CIBLE), 9, 0x000B, 9])
        self.assertIn(CIBLE, c.functions)

    def test_bloc_decale_de_deux_octets(self):
        # Un bloc de mémoire capturé peut commencer au milieu d'un mot : la
        # constante se calcule depuis l'adresse, pas depuis le début du bloc.
        base, cible = BASE + 2, CIBLE + 2
        # 0x12 mov.l @(0x18),r3 -> adresse 0x8C010018
        c, _ = traduire(BOUCLE + [0xD301, 0x000B, 9, bsr(BASE + 0x18, cible), 0x8C01, 9], base)
        self.assertNotIn(cible, c.functions)
        self.assertIn(cible, c.mid_entry_addrs)


if __name__ == '__main__':
    unittest.main()
