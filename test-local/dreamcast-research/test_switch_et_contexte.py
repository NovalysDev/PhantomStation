"""Une fonction qui garde un contexte (setjmp) ne se quitte pas par son switch.

F355 Challenge (12/12/2026) : son ordonnanceur appelle setjmp, puis boucle sur
ses tâches avec un `switch` (mova, table, braf). Chaque tour sortait de la
fonction traduite et retirait le point de reprise ; l'interruption où il tourne
ne revenait plus à la tâche interrompue. Programme SH-4 refait ici."""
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
mots = lambda *m: struct.pack('<%dH' % len(m), *m)
SETJMP = mots(0x24F2, 0x14E1, 0x002A, 0x1402, 0x000B, 0xE000)
AUTRE = mots(0x24E2, 0x14E1, 0x002A, 0x1402, 0x000B, 0xE000)      # ne garde pas la pile


def programme(appelee, table=(4, 8, 4, 8), charge=0x012C):
    return (mots(0x4F22, 0xD107, 0x410B, 9,      # 00 sts.l pr ; mov.l K,r1 ; jsr @r1 ; nop
                 0xC701, charge, 0x0123, 9)      # 08 mova table,r0 ; mov.b @(r0,r2),r1 ; braf r1 ; nop
            + bytes(table)                       # 10 la table : bras 14 et 18
            + mots(0xAFF8, 9,                    # 14 bra 08 ; nop
                   0x4F26, 0x000B, 9, 9)         # 18 lds.l pr ; rts ; nop
            + struct.pack('<I', BASE + 0x24)     # 20 K
            + appelee)                           # 24


def traduire(data, reloge=False):
    with patch.object(sr, 'SETJMP_SITES', True), patch.object(sr, 'RELOCATABLE', reloge):
        c = sr.SH4Recompiler(data, BASE)
        c.guarded_native_calls = True
        with contextlib.redirect_stdout(io.StringIO()):
            c.find_functions()
        ordre = sorted(c.functions)
        suivante = dict(zip(ordre, ordre[1:] + [None]))
        return c, c.recompile_function(BASE, c.functions[BASE], suivante[BASE])


class SwitchEtContexte(unittest.TestCase):
    def test_les_bras_restent_dans_la_fonction(self):
        c, code = traduire(programme(SETJMP))
        saut = code.index('/* braf r1 */')
        bras = code.index('switch (cpu->pc)', saut)
        garde = code.index('phantom_checked_native_tail', saut)
        self.assertLess(bras, garde)                         # le reste passe par la garde
        entre = code[bras:garde]
        self.assertEqual(entre.count('case 0x'), 2)
        for a in (BASE + 0x14, BASE + 0x18):
            self.assertIn(f'case 0x{a:08X}u: goto L_{a:08X};', entre)
            self.assertIn(f'\nL_{a:08X}:', code)

    def test_les_bras_entrent_dans_la_preuve(self):
        # Sinon un bras changé en mémoire serait exécuté sans être vérifié : on
        # part de la seule entrée de la fonction, pas des entrées des bras.
        c, _ = traduire(programme(SETJMP))
        suite = {ligne[0]: ligne[2] for ligne in c.emission_identities[BASE]['instructions']}
        self.assertEqual(sorted(suite[BASE + 0x0C]), [BASE + 0x14, BASE + 0x18])
        vus, reste = set(), [BASE]
        while reste:
            a = reste.pop()
            if a not in vus:
                vus.add(a); reste.extend(suite[a])
        self.assertLessEqual({BASE + 0x14, BASE + 0x18, BASE + 0x1A}, vus)

    def test_adresse_deplacee(self):
        self.assertIn('switch (cpu->pc - sh4_reloc)', traduire(programme(SETJMP), reloge=True)[1])

    def test_une_fonction_sans_contexte_ne_change_pas(self):
        _, code = traduire(programme(AUTRE))
        self.assertIn('phantom_checked_native_tail', code)
        self.assertNotIn('switch (cpu->pc', code)

    def test_table_de_mots(self):
        c, code = traduire(programme(SETJMP, table=mots(4, 8), charge=0x012D))
        self.assertEqual(c._switch_arms(0x0C), {BASE + 0x14, BASE + 0x18})
        self.assertEqual(c._switch_arms(0x0C, words=False), set())
        self.assertIn(f'case 0x{BASE + 0x18:08X}u: goto', code[code.index('/* braf r1 */'):])

    def test_bras_en_arriere(self):
        # Écart signé : un bras placé avant la table, en mots comme en octets.
        c, _ = traduire(programme(SETJMP, table=(4, 0xF8, 4, 8)))
        self.assertEqual(c._switch_arms(0x0C), {BASE + 0x14, BASE + 0x08, BASE + 0x18})
        c, _ = traduire(programme(SETJMP, table=mots(4, 0xFFF8), charge=0x012D))
        self.assertEqual(c._switch_arms(0x0C), {BASE + 0x14, BASE + 0x08})


if __name__ == '__main__':
    unittest.main()
