"""Tables de fonctions des modules Windows CE lues dans la mémoire du jeu à la
fin d'un essai d'apprentissage.

Un module range ses tables virtuelles dans ses pages de données, que
l'apprentissage ne capture pas. Sega Rally 2 appelle ainsi les méthodes de son
module 0x01BA1000 (0x01BA43D0...) par des tables posées en 0x8CC0C2E0 : aucun
mot du code ne les désigne, et chaque essai n'en apprenait qu'une
(03/12/2026). Code SH-4 synthétique (celui de test_tables_module) ; aucun jeu,
aucune donnée de jeu."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / 'dcrecomp/tools'), str(HERE)]
import apprentissage as learning
from test_tables_module import module, VIRTUEL, PLACE, AUTRE_MODULE, A, E, F, MILIEU, MILIEU_2

CODE = module([0, 0, 0, 0])     # aucune table dans le code : seule la mémoire les désigne


def suites(*morceaux) -> bytes:
    """Le fichier de garder_mots_memoire : (rang, nombre, mots) par suite."""
    sortie, rang = b'', 0
    for mots in morceaux:
        sortie += struct.pack('<2I', rang, len(mots)) + struct.pack('<%dI' % len(mots), *mots)
        rang += len(mots) + 1
    return sortie


def bloc(virtuel=VIRTUEL, disc=True):
    b = {'base': PLACE, 'data': CODE, 'targets': {PLACE}, 'disc': disc,
         'file': learning._nom_bloc(PLACE, CODE, virtuel)}
    if virtuel is not None: b['virtuel'] = virtuel
    return b


class Reduction(unittest.TestCase):
    MEMOIRE = [0, VIRTUEL + E, VIRTUEL + F, 0x8C120000, VIRTUEL + A, 7, VIRTUEL + E + 1, 0x400,
               VIRTUEL + F, 0x07C80000 + E, 0]

    def test_seules_les_suites_de_mots_candidats_sont_gardees(self):
        with tempfile.TemporaryDirectory(prefix='tables-memoire-') as nom:
            memoire, sortie = Path(nom) / 'memoire.bin', Path(nom) / learning.MOTS_MEMOIRE
            memoire.write_bytes(struct.pack('<%dI' % len(self.MEMOIRE), *self.MEMOIRE) + b'\x01\x02')
            learning.garder_mots_memoire(memoire, sortie)
            self.assertEqual(sortie.read_bytes(),
                             struct.pack('<4I', 1, 2, VIRTUEL + E, VIRTUEL + F)
                             + struct.pack('<4I', 8, 2, VIRTUEL + F, 0x07C80000 + E))
            self.assertFalse(memoire.exists())

    def test_une_memoire_demandee_ailleurs_est_gardee(self):
        with tempfile.TemporaryDirectory(prefix='tables-memoire-') as nom:
            memoire, sortie = Path(nom) / 'ram-fin.bin', Path(nom) / learning.MOTS_MEMOIRE
            memoire.write_bytes(struct.pack('<3I', VIRTUEL + E, VIRTUEL + F, 0))
            learning.garder_mots_memoire(memoire, sortie, effacer=False)
            self.assertTrue(memoire.exists())
            self.assertEqual(sortie.read_bytes(), struct.pack('<4I', 0, 2, VIRTUEL + E, VIRTUEL + F))

    def test_sans_memoire_rien(self):
        with tempfile.TemporaryDirectory(prefix='tables-memoire-') as nom:
            sortie = Path(nom) / learning.MOTS_MEMOIRE
            learning.garder_mots_memoire(Path(nom) / 'absente.bin', sortie)
            self.assertFalse(sortie.exists())


class Tables(unittest.TestCase):
    def trouver(self, *morceaux, blocs=None):
        return learning.tables_en_memoire(suites(*morceaux), blocs if blocs is not None else [bloc()])

    def test_une_table_virtuelle_en_memoire(self):
        self.assertEqual(self.trouver([VIRTUEL + E, VIRTUEL + F, VIRTUEL + MILIEU]), {0: {PLACE + E, PLACE + F}})

    def test_le_meme_module_vu_dans_un_autre_emplacement(self):
        self.assertEqual(self.trouver([0x06000000 + VIRTUEL + E, 0x06000000 + VIRTUEL + F]),
                         {0: {PLACE + E, PLACE + F}})

    def test_moins_de_la_moitie_de_debuts_n_est_pas_une_table(self):
        self.assertEqual(self.trouver([VIRTUEL + E, VIRTUEL + MILIEU, VIRTUEL + MILIEU_2]), {})

    def test_un_mot_seul_ou_un_autre_module(self):
        self.assertEqual(self.trouver([VIRTUEL + E, AUTRE_MODULE + F], [AUTRE_MODULE + E, AUTRE_MODULE + F]), {})

    def test_une_suite_coupee_par_un_autre_module(self):
        self.assertEqual(self.trouver([VIRTUEL + E, VIRTUEL + F, AUTRE_MODULE + E, VIRTUEL + A, VIRTUEL + MILIEU]),
                         {0: {PLACE + E, PLACE + F, PLACE + A}})

    def test_chaque_bloc_juge_sur_ses_octets(self):
        # Un bloc sans adresse virtuelle n'est pas un module ; un autre bloc à
        # la même adresse virtuelle, aux octets différents, n'a pas ces débuts.
        autres = bytes(len(CODE))
        blocs = [bloc(None), {'base': 0x8C200000, 'data': autres, 'targets': {0x8C200000}, 'disc': True,
                              'file': learning._nom_bloc(0x8C200000, autres, VIRTUEL), 'virtuel': VIRTUEL}, bloc()]
        self.assertEqual(self.trouver([VIRTUEL + E, VIRTUEL + F], blocs=blocs), {2: {PLACE + E, PLACE + F}})

    def test_un_fichier_tronque_s_arrete_sans_erreur(self):
        brut = suites([VIRTUEL + E, VIRTUEL + F]) + struct.pack('<2I', 9, 100) + b'\0' * 12
        self.assertEqual(learning.tables_en_memoire(brut, [bloc()]), {0: {PLACE + E, PLACE + F}})


class Fusion(unittest.TestCase):
    def test_sans_appel_inconnu_les_tables_de_memoire_sont_apprises(self):
        # Le moteur ne crée appels.txt qu'au premier appel inconnu. Même si
        # tous les appels de cet essai sont déjà traduits, sa mémoire peut
        # désigner d'autres méthodes, utiles à une prochaine partie.
        with tempfile.TemporaryDirectory(prefix='tables-memoire-') as nom:
            racine, essai = Path(nom) / 'profil', Path(nom) / 'essai'
            essai.mkdir()
            appris = learning.Learned(racine)
            appris.blocks.append(bloc())
            self.assertEqual(appris.merge_run(essai, 0x8C020000), 0)
            (essai / learning.MOTS_MEMOIRE).write_bytes(suites([VIRTUEL + E, VIRTUEL + F]))
            self.assertEqual(appris.merge_run(essai, 0x8C020000), 2)
            self.assertEqual(appris.merge_run(essai, 0x8C020000), 0)
            self.assertFalse((essai / 'appels.txt').exists())
            appris.save()
            relu = learning.Learned(racine)
            self.assertEqual(relu.blocks[0]['targets'], {PLACE, PLACE + E, PLACE + F})
            self.assertEqual(relu.merge_run(essai, 0x8C020000), 0)

    def test_l_essai_apprend_les_methodes_d_un_coup_et_le_profil_les_garde(self):
        with tempfile.TemporaryDirectory(prefix='tables-memoire-') as nom:
            racine, essai = Path(nom) / 'profil', Path(nom) / 'essai'
            essai.mkdir()
            (essai / 'appels.txt').write_text('', encoding='ascii')
            appris = learning.Learned(racine)
            appris.blocks.append(bloc())
            self.assertEqual(appris.merge_run(essai, 0x8C020000), 0)          # sans mémoire : rien
            (essai / learning.MOTS_MEMOIRE).write_bytes(suites([VIRTUEL + E, VIRTUEL + F, VIRTUEL + MILIEU]))
            self.assertEqual(appris.merge_run(essai, 0x8C020000), 2)
            self.assertEqual(appris.merge_run(essai, 0x8C020000), 0)          # rien de nouveau ensuite
            appris.save()
            relu = learning.Learned(racine)
            self.assertEqual(relu.blocks[0]['targets'], {PLACE, PLACE + E, PLACE + F})
            self.assertEqual(relu.merge_run(essai, 0x8C020000), 0)


class Essai(unittest.TestCase):
    """learning_run garde la mémoire du jeu et la réduit (moteur simulé)."""

    def lancer(self, dossier: Path, environnement: dict, delai=False):
        memoire = struct.pack('<4I', 0, VIRTUEL + E, VIRTUEL + F, 0)
        vus = []
        def faux(cmd, cwd, env, stdout, stderr, timeout, creationflags):
            vus.append(env['PHANTOM_DC_RAM'])
            Path(env['PHANTOM_DC_RAM']).write_bytes(memoire)
            if delai: raise subprocess.TimeoutExpired(cmd, timeout)
            return subprocess.CompletedProcess(cmd, 0)
        out = dossier / 'essai'
        with mock.patch.dict(os.environ, environnement), mock.patch.object(learning.subprocess, 'run', faux):
            os.environ.pop('PHANTOM_DC_STRICT_LEARN', None)
            learning.learning_run(dossier / 'jeu.exe', dossier / '1ST_READ.BIN', dossier / 'disque.chd', out, seconds=1)
        self.assertEqual((out / learning.MOTS_MEMOIRE).read_bytes(), struct.pack('<4I', 1, 2, VIRTUEL + E, VIRTUEL + F))
        return out, vus[0]

    def test_la_memoire_de_l_essai_est_reduite_puis_effacee(self):
        with tempfile.TemporaryDirectory(prefix='tables-memoire-') as nom:
            with mock.patch.dict(os.environ):
                os.environ.pop('PHANTOM_DC_RAM', None)
                out, memoire = self.lancer(Path(nom), {})
            self.assertEqual(Path(memoire), out / 'memoire.bin')
            self.assertFalse(Path(memoire).exists())

    def test_un_essai_arrete_par_le_delai_garde_aussi_ses_tables(self):
        with tempfile.TemporaryDirectory(prefix='tables-memoire-') as nom:
            with mock.patch.dict(os.environ):
                os.environ.pop('PHANTOM_DC_RAM', None)
                self.lancer(Path(nom), {}, delai=True)

    def test_une_memoire_demandee_par_l_appelant_reste_a_sa_place(self):
        with tempfile.TemporaryDirectory(prefix='tables-memoire-') as nom:
            demandee = Path(nom) / 'ram-fin.bin'
            _, memoire = self.lancer(Path(nom), {'PHANTOM_DC_RAM': str(demandee)})
            self.assertEqual(Path(memoire), demandee)
            self.assertTrue(demandee.exists())


if __name__ == '__main__':
    unittest.main()
