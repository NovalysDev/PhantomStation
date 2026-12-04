"""Sauts lointains `braf` à cible constante : un simple saut dans la fonction.

Cas réel : 102 Dalmatiens (27/11/2026). Son compilateur écrit les sauts trop
lointains pour `bra` ainsi :

    mov.w  @(disp,PC), r7     ; r7 = déplacement constant
    braf   r7                 ; PC = braf + 4 + r7

Passé par le répartiteur, le saut devenait un appel imbriqué ; la fin de la
fonction y tournait, son retour (pile remontée de 0x280, pointeur rechargé)
passait pour un changement de tâche, et le jeu se figeait au lancement d'un
niveau sur une fausse tâche terminée (« has nowhere left to run »).
"""
import importlib.util
from pathlib import Path
import struct
import unittest

LAB = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('sr_braf', LAB / 'dcrecomp/tools/static_recompile.py')
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)

BASE = 0x8C010000


def programme(*mots):
    return b''.join(struct.pack('<H', m) for m in mots)


# 0x00 mov.w @(2,PC),r7 -> littéral en 0x08 ; 0x02 braf r7 ; 0x04 nop (délai)
# 0x06 nop ; 0x08 littéral 0x000A -> cible 0x02 + 4 + 0x0A = 0x10
# 0x10 mov #5,r0 ; 0x12 rts ; 0x14 nop
CODE = programme(0x9702, 0x0723, 0x0009, 0x0009, 0x000A, 0x0009, 0x0009, 0x0009,
                 0xE005, 0x000B, 0x0009)


def traducteur(code):
    rec = sr.SH4Recompiler(code, BASE, {BASE})
    rec.functions = {BASE: {'end': BASE + len(code)}}
    rec.mid_entries = {}
    return rec


class SautsLointains(unittest.TestCase):
    def test_cible_calculee(self):
        rec = traducteur(CODE)
        self.assertEqual(rec._braf_constant_target(2), BASE + 0x10)
        self.assertIsNone(rec._braf_constant_target(0))              # pas un braf

    def test_formes_reconnues(self):
        # mov #imm,r1 puis braf r1 : déplacement signé sur 8 bits
        rec = traducteur(programme(0xE1FC, 0x0123, 0x0009))      # r1 = -4
        self.assertEqual(rec._braf_constant_target(2), BASE + 2 + 4 - 4)
        # le chargement vise un autre registre : pas de cible constante
        rec = traducteur(programme(0x9602, 0x0723, 0x0009, 0x0009, 0x000A))
        self.assertIsNone(rec._braf_constant_target(2))

    def test_saut_dans_la_fonction(self):
        texte = traducteur(CODE).recompile_function(BASE, {'end': BASE + len(CODE)})
        self.assertIn(f'case 0x{BASE + 0x10:08X}u: goto L_{BASE + 0x10:08X};', texte)
        self.assertIn(f'L_{BASE + 0x10:08X}:;', texte)
        # Une cible inconnue passe toujours par le répartiteur.
        self.assertIn('sh4_jump_indirect(cpu);', texte)


if __name__ == '__main__':
    unittest.main()
