"""Les fonctions que rien ne désigne sont trouvées à leur place, sans essai du jeu.

Sonic Adventure (13/12/2026) : le module d'un niveau appelle 0x8C049F40 et
0x8C02E26E du programme principal, qui ne les appelle jamais lui-même. Elles
n'étaient traduites qu'après un essai qui les avait atteintes."""
import unittest
from pathlib import Path

import test_complete_guards as guards
import apprentissage as learning

HERE = Path(__file__).resolve().parent
B = guards.BASE
NOP, RTS, PUSH, POP = 0x0009, 0x000B, 0x2FE6, 0x6EF6


class FonctionsApresFin(unittest.TestCase):
    def debuts(self, *mots, base=B):
        return {(a - base) // 2 for a in learning.fonctions_apres_fin(guards.words(*mots), base)}

    def test_colle_a_la_precedente(self):
        # rts et son délai, puis tst r4,r4 ; bt +1 ; mov #64,r2 ; rts ; nop (0x8C049F40).
        self.assertEqual(self.debuts(0xE001, RTS, NOP, 0x2448, 0x8901, 0xE240, RTS, NOP), {3})

    def test_chaque_saut_sans_retour_est_une_fin(self):
        for saut in (RTS, 0x002B, 0x432B, 0x0323, 0xAFFD):     # rts, rte, jmp @r3, braf r3, bra -3 (mot 0)
            self.assertEqual(self.debuts(0xE001, saut, NOP, 0x2448, RTS, NOP), {3}, hex(saut))
        for autre in (0x430B, 0xB002, 0x8902, 0x0029):          # jsr, bsr, bt, movt
            self.assertEqual(self.debuts(0xE001, autre, NOP, 0x2448, RTS, NOP), set(), hex(autre))

    def test_apres_les_constantes_et_le_bourrage(self):
        # mov.l @(0,pc),r1 lit les mots 4 et 5 ; puis du bourrage.
        for vide in (0x0000, 0x0009, 0x0900):
            self.assertEqual(self.debuts(0xD101, 0x611B, RTS, NOP, 0x5678, 0x8C01, vide, vide, 0x2448, RTS, NOP), {8}, hex(vide))
        # Un mot que personne ne lit n'est pas une constante : la fonction commencerait par lui.
        self.assertEqual(self.debuts(0xE101, 0x611B, RTS, NOP, 0x0001, 0x8C01, NOP, NOP, 0x2448, RTS, NOP), set())

    def test_constantes_lues_selon_l_adresse(self):
        # mov.l @(4,pc) lit les mots 4 et 5 ; en 2 modulo 4, les mots 3 et 4.
        mots = (0xD101, RTS, NOP, 0xE101, 0xE102, 0xE103, 0xE104, RTS, NOP)
        self.assertEqual(self.debuts(*mots), set())          # le code traverserait une constante
        self.assertEqual(self.debuts(*mots, base=B + 2), {5})

    def test_une_constante_qui_se_lit_comme_un_chargement(self):
        # Le mot 4, constante, se lit « mov.l » des mots 8 et 9, qui sont du code.
        self.assertEqual(self.debuts(0xD101, RTS, NOP, NOP, 0xD101, 0x8C01, 0xE001, 0xE002, 0xE003, 0xE004, RTS, NOP), {6})

    def test_une_constante_n_est_pas_une_fin(self):
        # mov.w @(2,pc),r0 lit le mot 3 : un rts, puis le délai d'un vrai rts.
        self.assertEqual(self.debuts(0x9001, 0xE001, 0xE002, RTS, NOP, 0xE003, RTS, NOP), set())
        self.assertEqual(self.debuts(0x9001, 0xE001, RTS, NOP, 0xE003, RTS, NOP), set())

    def test_un_bra_doit_mener_a_une_instruction(self):
        self.assertEqual(self.debuts(0x9004, 0xA003, NOP, 0xE001, RTS, NOP, 0xE005), set())      # une constante
        self.assertEqual(self.debuts(0xA003, NOP, 0xE001, RTS, NOP, 0x0001), set())              # un mot inconnu

    def test_mot_court_et_flottants(self):
        self.assertEqual(self.debuts(0x9102, RTS, NOP, NOP, 0x2448, 0xE001, RTS, NOP), {5})       # mov.w lit le mot 4
        self.assertEqual(self.debuts(0xC701, RTS, NOP, NOP, 0x2448, 0xE001, 0xE002, RTS, NOP), {6})   # mova

    def test_la_cible_d_une_branche_n_est_pas_un_debut(self):
        # bt vers le mot 4 : la suite de la même fonction, sauf si elle empile un registre.
        self.assertEqual(self.debuts(0x2448, 0x8901, RTS, NOP, 0xE001, RTS, NOP), set())
        self.assertEqual(self.debuts(0x2448, 0x8901, RTS, NOP, PUSH, POP, RTS, NOP), {4})
        self.assertEqual(self.debuts(0x2448, 0x8901, RTS, NOP, 0x4F22, 0x4F26, RTS, NOP), {4})
        # Branches arrière (bt, bra) : même règle.
        self.assertEqual(self.debuts(0xE001, RTS, NOP, 0xE002, 0x2448, 0x89FC, RTS, NOP), set())
        self.assertEqual(self.debuts(0xE001, RTS, NOP, 0xE002, 0xAFFD, NOP), set())

    def test_une_branche_lue_dans_une_constante_ne_compte_pas(self):
        # Le mot 4, constante, se lit « bt » vers le mot 6.
        self.assertEqual(self.debuts(0xD101, RTS, NOP, NOP, 0x8900, 0x8C01, 0xE001, RTS, NOP), {6})

    def test_du_code_jusqu_au_bout(self):
        self.assertEqual(self.debuts(RTS, NOP, 0xE001, 0xE002), set())                 # pas de fin
        self.assertEqual(self.debuts(RTS, NOP, 0xE001, 0x0001, RTS, NOP), set())       # mot inconnu
        self.assertEqual(self.debuts(RTS, NOP, 0xE001, RTS, 0x0001), set())            # délai inconnu
        self.assertEqual(self.debuts(RTS, NOP, 0xE001, RTS), set())                    # délai absent
        self.assertEqual(self.debuts(RTS, NOP, 0xE001, RTS, RTS, NOP), set())          # saut dans un délai
        self.assertEqual(self.debuts(RTS, NOP, 0xE001, 0xA7FF, NOP), set())            # bra hors du programme
        self.assertEqual(self.debuts(RTS, NOP, 0xE001, 0xD100, 0xE002, NOP, RTS, NOP), set())   # traverse sa constante

    def test_bourrage_sans_fin_connue(self):
        vide = [0xFFFF] + [0x0000] * 7
        self.assertEqual(self.debuts(*vide, 0xE002, 0x4F22, 0x4F26, RTS, NOP), {8})    # aligné sur 16, empile PR
        self.assertEqual(self.debuts(*vide, 0xE002, 0x7FFC, 0x7F04, RTS, NOP), {8})    # ou agrandit la pile
        self.assertEqual(self.debuts(*vide, 0xE002, 0xE003, RTS, NOP), set())          # rien ne dit que c'est du code
        self.assertEqual(self.debuts(*vide[:-1], 0xE002, 0x4F22, 0x4F26, RTS, NOP), set())      # pas aligné
        self.assertEqual(self.debuts(*vide[:-1], PUSH, POP, RTS, NOP), {7})            # commence par empiler
        self.assertEqual(self.debuts(0xFFFF, 0x0000, 0xE001, PUSH, POP, RTS, NOP), set())       # un seul mot vide

    def test_programme_vide_ou_impair(self):
        self.assertEqual(learning.fonctions_apres_fin(b''), set())
        self.assertEqual(learning.fonctions_apres_fin(b'\x0b'), set())
        self.assertEqual(learning.fonctions_apres_fin(guards.words(RTS, NOP, 0xE001, RTS, NOP) + b'\x01'), {B + 4})

    def test_le_traducteur_les_rend_appelables(self):
        import contextlib
        import io
        mots = guards.words(0xE001, RTS, NOP, 0x2448, 0x8901, 0xE240, RTS, NOP)
        trouves = learning.fonctions_apres_fin(mots)
        c = guards.sr.SH4Recompiler(mots, B, trouves)
        with contextlib.redirect_stdout(io.StringIO()):
            c.find_functions()
        self.assertIn(B + 6, set(c.functions) | c.mid_entry_addrs)

    def test_un_bloc_du_disque_en_profite(self):
        import tempfile
        recus = []
        def recompile(binaire, src, inc, base, entrees, **_):
            recus.append(Path(entrees).read_text(encoding='ascii'))
        donnees = guards.words(0xE001, RTS, NOP, 0x2448, 0x8901, 0xE240, RTS, NOP)
        for disque in (True, False):
            with tempfile.TemporaryDirectory() as dossier:
                learning._traduire_bloc({'base': 0x8CB80000, 'data': donnees, 'targets': {0x8CB80000}, 'disc': disque,
                                         'virtuel': None, 'file': 'bloc-essai.bin'}, Path(dossier), recompile)
        self.assertIn('0x8CB80006', recus[0])
        self.assertNotIn('0x8CB80006', recus[1])

    def test_la_construction_les_demande(self):
        source = (HERE / 'build_pal_prototype.py').read_text(encoding='utf-8')
        self.assertIn('sans_appel=learn.fonctions_apres_fin(boot)', source)
        self.assertIn('|modules|sans_appel)', source)


if __name__ == '__main__':
    unittest.main()
