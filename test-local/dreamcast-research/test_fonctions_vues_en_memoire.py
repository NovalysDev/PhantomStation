"""Fonctions appelées sans sauvegarde de registres, et tables d'adresses de JMP.

Jet Set Radio et Quake III (12/12/2026) : le code existait en mémoire, mais
l'apprentissage le prenait pour des données et l'appel revenait à chaque essai.
Petits programmes SH-4 refaits ici ; aucun octet de jeu."""
import io
import random
import struct
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / 'dcrecomp/tools')]
import apprentissage as a
import static_recompile as sr

BASE = 0x8C0C4000
mots = lambda *m: struct.pack('<%dH' % len(m), *m)
# stc sr,r0 ; mov.w K,r3 ; shlr2 r0 (2 fois) ; and #15,r0 ; mov r0,r7 ; stc sr,r0 ;
# and r3,r0 ; or #-16,r0 ; ldc r0,sr ; rts ; nop ; K. Le RTS est trop loin pour un trampoline.
MASQUE = mots(0x0002, 0x9309, 0x4009, 0x4009, 0xC90F, 0x6703, 0x0002, 0x2039, 0xCBF0, 0x400E, 0x000B, 0x0009, 0xFF0F)
SAUT_FINAL = mots(0x6322, 0x5131, 0x412B, 0x0009)          # ... jmp @r1 ; nop
DONNEES = mots(0x0001, 0x8C12, 0x0000, 0x3F80, 0xCCCD, 0x3DCC, 0xFFFF, 0x0000)


def copie_deroulee(base=BASE):
    """mov.l r3,@-r15 ; mov.l T,r3 ; mov.l @(r0,r3),r3 ; add #-4,r0 ; jmp @r3 ;
    mov.l @(r0,r2),r0 ; T ; huit mots de copie ; rts ; mov.l @r15+,r3 ; table."""
    corps = [0x5325, 0x1106, 0x5024, 0x1135, 0x5323, 0x1104, 0x6322, 0x2132, 0x000B, 0x63F6]
    debut = 0x10                        # premier mot déroulé
    table = debut + 2 * len(corps)
    entrees = [debut + 16, debut + 8, debut + 4, debut]
    tete = mots(0x2F36, 0xD302, 0x033E, 0x70FC, 0x432B, 0x002E) + struct.pack('<I', base + table)
    return tete + mots(*corps) + struct.pack('<4I', *(base + e for e in entrees)) + DONNEES * 8, entrees


class CibleAppelee(unittest.TestCase):
    def accepte(self, avant, fonction, suite=DONNEES * 4, disque=False, virtuel=None):
        data = DONNEES * 2 + avant + fonction + suite
        return a.cible_appelee(data, BASE + 32 + len(avant), BASE, disque, virtuel)

    def test_feuille_apres_un_saut_sans_retour(self):
        self.assertTrue(self.accepte(SAUT_FINAL, MASQUE))
        self.assertFalse(a.plausible_entry(DONNEES * 2 + SAUT_FINAL + MASQUE, 40, False))

    def test_feuille_apres_une_reserve_lue_par_la_fonction_precedente(self):
        for decalage in (0, 2):       # la capture peut commencer au milieu d'un mot long
            # mov.l K,r2 ; jsr @r2 ; nop ; rts ; nop ; [0] ; K
            avant = mots(0xD202, 0x420B, 0x0009, 0x000B, 0x0009, 0x0000) + struct.pack('<I', 0x8C010080)
            data = bytes(decalage) + DONNEES * 2 + avant + MASQUE + DONNEES * 2
            with self.subTest(decalage=decalage):
                self.assertTrue(a.cible_appelee(data, BASE + 32 + len(avant), BASE - decalage, False))

    def test_feuille_apres_des_flottants_lus_par_mova(self):
        # mova K,r0 ; fmov.s @r0,fr3 ; mov.l C,r0 ; rts ; nop ; [0] ; K ; C (Jet Set Radio, avant 0x8C08A928)
        fin = mots(0xF308, 0xD002, 0x000B, 0x0009, 0x0000) + struct.pack('<2I', 0x3F28F5C3, 0xEC)
        for decalage in (0, 2):
            data = bytes(decalage) + DONNEES * 2 + mots(0xC702) + fin + MASQUE + DONNEES * 2
            with self.subTest(decalage=decalage):
                self.assertTrue(a.cible_appelee(data, BASE + 32 + 20, BASE - decalage, False))
                for o in (12, 14):                                        # le flottant lui-même
                    self.assertFalse(a.cible_appelee(data, BASE + 32 + o, BASE - decalage, False))
        self.assertFalse(self.accepte(mots(0xE002) + fin, MASQUE))       # personne ne lit ce flottant

    def test_reserve_que_personne_ne_lit(self):
        avant = mots(0xE200, 0x420B, 0x0009, 0x000B, 0x0009, 0x0000) + struct.pack('<I', 0x8C010080)
        self.assertFalse(self.accepte(avant, MASQUE))

    def test_milieu_d_une_copie_deroulee(self):
        data, entrees = copie_deroulee()
        for e in entrees:
            with self.subTest(entree=hex(e)):
                self.assertTrue(a.cible_appelee(data, BASE + e, BASE, False))
        self.assertFalse(a.cible_appelee(data, BASE + 0x0C, BASE, False))        # la constante T

    def test_donnees_refusees(self):
        self.assertFalse(self.accepte(SAUT_FINAL, DONNEES))                 # données après un saut
        self.assertFalse(self.accepte(DONNEES, MASQUE))                     # aucune fin de fonction avant
        self.assertFalse(self.accepte(SAUT_FINAL, MASQUE[:8], DONNEES))     # jamais de fin
        self.assertFalse(a.cible_appelee(mots(*[0xE001] * 20) + MASQUE, BASE + 40, BASE, False))   # aucune limite avant elle
        self.assertFalse(self.accepte(SAUT_FINAL, mots(*[0xE001] * 1100)))            # aucune fin
        self.assertFalse(self.accepte(SAUT_FINAL, mots(*[0xE001] * 8, 0, 0xE001, 0x000B, 9)))   # mot vide au milieu
        # mov.l K,r2 ; jmp @r2 ; nop ; [nop] ; K, qui ressemble à du code, puis du vrai code.
        self.assertFalse(a._dans_du_code(mots(0xD201, 0x422B, 0x0009, 0x0009, 0x6703, 0xC90F) + MASQUE, 8, BASE))
        hasard = random.Random(12)
        data = bytes(hasard.randrange(256) for _ in range(1 << 16))
        pris = sum(a._dans_du_code(data, hasard.randrange(2048, 60000) & ~1) for _ in range(1500))
        self.assertLess(pris, 75)                                   # moins de 5 % sur du hasard pur

    def test_disque_et_modules_windows_ce_gardent_leurs_regles(self):
        self.assertFalse(self.accepte(SAUT_FINAL, MASQUE, virtuel=0x01C00000))
        self.assertFalse(self.accepte(SAUT_FINAL, mots(0x0002, 0xFFFF, 0x000B, 0x0009), disque=True))


class AppelsDUnBlocALAutre(unittest.TestCase):
    def bloc(self, base, data, **plus):
        return {'base': base, 'data': data, 'file': f'b{base:x}.bin', 'targets': {base}, 'disc': False, **plus}

    def appel(self, cible, appeler=0x430B, entre=()):      # mov.l K,r3 ; ... ; jsr @r3 ; nop ; rts ; nop ; K
        code = [0xD300, *entre, appeler, 9, 0x000B, 9]
        code += [9] * (len(code) % 2)
        code[0] |= len(code) // 2 - 1
        return mots(*code) + struct.pack('<I', cible)

    def test_adresse_chargee_puis_appelee(self):
        f = lambda *x, **y: a.appels_par_constante(self.appel(*x, **y), BASE)
        self.assertEqual(f(0x8C200010), {0x8C200010})
        self.assertEqual(f(0xAC200010, entre=(0xE405, 0x6543)), {0x8C200010})     # par la zone sans cache
        self.assertEqual(f(0x8C200010, appeler=0x432B), {0x8C200010})             # jmp @r3
        self.assertEqual(f(0x8C200010, appeler=0x420B), set())                    # un autre registre
        self.assertEqual(f(0x8C200010, entre=(0x6342,)), set())                   # r3 relu depuis la mémoire
        self.assertEqual(f(0x8C200010, entre=(0x000B, 9, 9)), set())              # dans la fonction d'avant
        self.assertEqual(f(BASE + 4), set())                                      # sa propre zone
        self.assertEqual(f(0x8C200011) | f(0x90200010) | f(0xCC200010), set())    # ni impaire, ni hors mémoire

    def test_ajout_aux_blocs_et_au_programme_principal(self):
        feuille = SAUT_FINAL + MASQUE                                             # début en 8
        appris = a.Learned(Path('dossier-absent'))
        appelant = b''.join(self.appel(c) for c in (0x8C200008, 0x8C20000A, 0x8C300008, 0x8C010008))
        wince = self.bloc(0x8C300000, feuille, virtuel=0x01C00000)
        appris.blocks = [self.bloc(BASE, appelant), self.bloc(0x8C200000, feuille), wince]
        self.assertEqual(appris.add_known_calls(feuille), 2)
        self.assertEqual(appris.blocks[1]['targets'], {0x8C200000, 0x8C200008})   # pas 0x8C20000A, au milieu
        self.assertEqual(appris.main, {0x8C010008})
        self.assertEqual(wince['targets'], {0x8C300000})
        self.assertEqual(appris.add_known_calls(feuille), 0)


class TableDAdresses(unittest.TestCase):
    def test_la_copie_deroulee_donne_toutes_ses_entrees(self):
        data, entrees = copie_deroulee()
        c = sr.SH4Recompiler(data, BASE)
        self.assertEqual(c._address_jump_table_targets(), {BASE + e for e in entrees})
        with redirect_stdout(io.StringIO()):
            c.find_functions()
        self.assertLessEqual({BASE + e for e in entrees}, c.entry_hints)

    def test_table_par_mova(self):
        # mova T,r0 ; mov.l @(r0,r1),r2 ; jmp @r2 ; nop ; T : deux adresses ; rts ; nop ; rts ; nop
        code = mots(0xC701, 0x021E, 0x422B, 0x0009) + struct.pack('<2I', BASE + 16, BASE + 20) + mots(0x000B, 9, 0x000B, 9)
        self.assertEqual(sr.SH4Recompiler(code, BASE)._address_jump_table_targets(), {BASE + 16, BASE + 20})

    def test_saut_ordinaire_ou_adresse_lointaine(self):
        # mov.l K,r3 ; jmp @r3 : pas une table ; puis une « table » de pointeurs lointains.
        simple = mots(0xD301, 0x432B, 9, 9) + struct.pack('<I', BASE + 4) + DONNEES
        self.assertEqual(sr.SH4Recompiler(simple, BASE)._address_jump_table_targets(), set())
        loin = mots(0xC701, 0x021E, 0x422B, 0x0009) + struct.pack('<2I', BASE + 0x5000, BASE + 17) + bytes(0x6000)
        self.assertEqual(sr.SH4Recompiler(loin, BASE)._address_jump_table_targets(), set())
        impaire = mots(0xC701, 0x021E, 0x422B, 0x0009) + struct.pack('<2I', BASE + 17, BASE + 16) + DONNEES
        self.assertEqual(sr.SH4Recompiler(impaire, BASE)._address_jump_table_targets(), set())


if __name__ == '__main__':
    unittest.main()
