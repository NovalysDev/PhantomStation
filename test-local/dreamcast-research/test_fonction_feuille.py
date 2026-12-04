"""Fonctions feuilles reconnues comme cibles d'apprentissage (apprentissage.plausible_entry).

Octets synthétiques, pris de la fonction 0x8C3028E0 de Rainbow Six, et des
fonctions 0x01C311F4 et 0x01BF18C0 de modules Windows CE de Sega Rally 2
(premiers mots seulement, réserve de constantes refaite). Aucun jeu."""
import struct
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apprentissage as a

# mov.w @(disp,PC),r0 ; mov #30,r3 ; mov.l @(disp,PC),r5 ; cmp/pl r4 ;
# mov.l r3,@(r0,r5) ; bt ... ; neg r4,r4 ; mov r4,r2
FEUILLE = struct.pack('<8H', 0x900E, 0xE31E, 0xD507, 0x4415, 0x0536, 0x8903, 0x644B, 0x6243)

# mov #0,r4 ; add #-1,r6 ; mov r6,r5 ; mov #14,r1 ; cmp/hi r1,r5 ; bt ... ;
# mova ...,r0 ; mov.b @(r0,r5),r0 - puis braf r0 ; nop (table de cas).
FEUILLE_MODULE = struct.pack('<10H', 0xE400, 0x76FF, 0x6563, 0xE10E, 0x3516, 0x8916, 0xC701, 0x005C,
                             0x0023, 0x0009)
VIRTUEL = 0x01C31000
DEBUT = 0x1F4


def fenetre(avant: bytes) -> tuple[bytes, int]:
    data = b'\x11\x22' * 8 + avant + FEUILLE + b'\x09\x00' * 8
    return data, 16 + len(avant)


def module(reserve: bytes, fonction: bytes = FEUILLE_MODULE, debut: int = DEBUT) -> bytes:
    """Pages d'un module : la réserve de constantes de la fonction précédente
    finit juste avant la fonction feuille, en debut."""
    return bytes(debut - len(reserve)) + reserve + fonction + b'\x09\x00' * 8


# Adresses du même module, comme dans la réserve de 0x01C311F4 ; puis une
# constante de 16 bits et le nop qui aligne la fonction suivante.
RESERVE = struct.pack('<3I', 0x01C321FC, 0x01C3409C, 0x01C340E0)
RESERVE_ET_MOT = RESERVE + struct.pack('<2H', 0x01FF, 0x0009)


class FonctionFeuille(unittest.TestCase):
    def test_apres_bourrage(self):
        data, off = fenetre(b'\x00\x00\x00\x00')
        self.assertTrue(a.plausible_entry(data, off, False))

    def test_apres_la_fin_d_une_fonction(self):
        data, off = fenetre(struct.pack('<2H', 0x000B, 0x6EF6))   # rts ; mov.l @r15+,r14
        self.assertTrue(a.plausible_entry(data, off, False))

    def test_apres_la_fin_d_une_fonction_et_un_bourrage(self):
        # rts ; mov.l r3,@r2 ; nop (alignement), comme avant 0x01AEA230 de Sega Rally 2.
        data, off = fenetre(struct.pack('<3H', 0x000B, 0x2232, 0x0009))
        self.assertTrue(a.plausible_entry(data, off, False))
        # tst r5,r5 ; bt ... ; mov.l ... ; mov.l ... ; mov.l @r3,r3 ; mov.l r3,@r2 ; bra ... ; nop
        sr2 = struct.pack('<8H', 0x2558, 0x8905, 0xD328, 0xD22A, 0x6332, 0x2232, 0xA003, 0x0009)
        data = b'\x11\x22' * 8 + struct.pack('<3H', 0x000B, 0x2232, 0x0009) + sr2 + b'\x09\x00' * 8
        self.assertTrue(a.plausible_entry(data, 22, False))

    def test_bourrage_sans_fin_de_fonction(self):
        for avant in (struct.pack('<3H', 0x1234, 0x2232, 0x0009),    # pas de rts avant le délai
                      struct.pack('<3H', 0x000B, 0x2232, 0x1234)):   # pas de bourrage juste avant
            with self.subTest(avant=avant.hex()):
                data, off = fenetre(avant)
                self.assertFalse(a.plausible_entry(data, off, False))

    def test_apres_des_donnees(self):
        # Rien ne montre une limite de fonction : on garde l'ancienne prudence.
        data, off = fenetre(struct.pack('<2H', 0x1234, 0x5678))
        self.assertFalse(a.plausible_entry(data, off, False))

    def test_mot_vide_dans_les_huit_premiers(self):
        data = b'\x00' * 4 + FEUILLE[:6] + b'\x00\x00' + FEUILLE[8:] + b'\x09\x00' * 8
        self.assertFalse(a.plausible_entry(data, 4, False))


class FeuilleApresReserve(unittest.TestCase):
    """Module Windows CE : fonction feuille juste après la réserve de constantes
    de la précédente (Sega Rally 2, 02/12/2026)."""

    def test_apres_des_adresses_du_module(self):
        for reserve in (RESERVE, RESERVE_ET_MOT):
            with self.subTest(octets=len(reserve)):
                data = module(reserve)
                self.assertTrue(a.plausible_entry(data, DEBUT, False, VIRTUEL))
                # Sans adresse virtuelle (mémoire vue en ligne), rien ne change.
                self.assertFalse(a.plausible_entry(data, DEBUT, False))

    def test_la_reserve_doit_designer_le_meme_module(self):
        for reserve in (struct.pack('<3I', 0x12345678, 0x9ABCDEF0, 0x0F0F0F0F),
                        struct.pack('<3I', 0x01C321FC, 0x12345678, 0x01C340E0),   # un seul mot juste avant
                        struct.pack('<3I', 0x01C321FC, 0x01C3409C, 0x01C340E0 + a.VOISINAGE_MODULE)):
            with self.subTest(reserve=reserve.hex()):
                self.assertFalse(a.plausible_entry(module(reserve), DEBUT, False, VIRTUEL))

    def test_une_table_d_adresses_n_est_pas_une_fonction(self):
        # Le premier mot long désigne lui-même le module : c'est la suite de la
        # table, pas une fonction.
        table = struct.pack('<5I', 0x01C31200, 0x01C31300, 0x01C31400, 0x01C31500, 0x01C31600)
        self.assertFalse(a.plausible_entry(module(RESERVE, table), DEBUT, False, VIRTUEL))

    def test_alignement_et_instructions(self):
        decale = module(RESERVE, debut=DEBUT + 2)
        self.assertFalse(a.plausible_entry(decale, DEBUT + 2, False, VIRTUEL))
        invalide = FEUILLE_MODULE[:6] + struct.pack('<H', 0x40E0) + FEUILLE_MODULE[8:]   # .word
        self.assertFalse(a.plausible_entry(module(RESERVE, invalide), DEBUT, False, VIRTUEL))

    def test_apprise_gardee_au_rechargement_et_acceptee_par_le_validateur(self):
        data = module(RESERVE_ET_MOT) + bytes(0x400 - DEBUT - len(FEUILLE_MODULE) - 16)
        data = data[:0x400]
        base, cible = 0x8CD37000, 0x8CD37000 + DEBUT
        with tempfile.TemporaryDirectory(prefix='phantom-feuille-module-') as temporaire:
            racine = Path(temporaire)
            essai = racine / 'essai'
            essai.mkdir()
            (essai / 'bloc-000.bin').write_bytes(data)
            ligne = f'bloc 0x{cible:08X} 0x01C4158A 0x{base:08X} 0x{len(data):08X} bloc-000.bin fenetre 0x{VIRTUEL:08X}\n'
            (essai / 'appels.txt').write_text(ligne, encoding='ascii')
            self.assertTrue(a._valid_learning_records(essai, b''))
            appris = a.Learned(racine / 'profil')
            self.assertEqual(appris.merge_run(essai, 0x8C020000), 1)
            appris.save()
            relu = a.Learned(racine / 'profil')
            self.assertEqual([(b['base'], b['virtuel'], b['targets']) for b in relu.blocks],
                             [(base, VIRTUEL, {cible})])
            # La même capture sans adresse virtuelle reste écartée.
            (essai / 'appels.txt').write_text(ligne.rsplit(' ', 1)[0] + '\n', encoding='ascii')
            self.assertFalse(a._valid_learning_records(essai, b''))
            self.assertEqual(a.Learned(racine / 'autre').merge_run(essai, 0x8C020000), 0)


if __name__ == '__main__':
    unittest.main()
