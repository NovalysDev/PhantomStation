"""Fonctions qu'un module Windows CE range dans ses tables de mots.

Une bibliothèque C++ ou COM appelle ses méthodes par ses tables virtuelles :
des suites de mots alignés, adresses virtuelles des fonctions du module, que
rien ne charge par MOV.L @(disp,PC). Sega Rally 2 appelle ainsi 0x01B0364C,
rangée en 0x01B012F4 (03/12/2026) : aucune de ces méthodes n'était trouvée
d'avance, et l'essai s'arrêtait sur la première. Code SH-4 synthétique ;
aucun jeu, aucune donnée de jeu."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / 'dcrecomp/tools'), str(HERE)]
import apprentissage as learning

VIRTUEL = 0x01C80000            # le module, vu par son processus
PLACE = 0x8C120000              # où ses pages étaient en mémoire physique
AUTRE_MODULE = 0x01C90000
A, E, F = 0x00, 0x0C, 0x64      # débuts de fonction
MILIEU, MILIEU_2 = 0x40, 0x44   # au milieu de E, loin de toute fin
TABLE = 0x70


def module(table=None) -> bytes:
    """A, E et F ne sont chargées par aucune constante ; seule la table les
    désigne."""
    mots = [0x4F22, 0xE000, 0x4F26, 0x000B, 0x0009, 0x0009]          # 00 A
    mots += [0x4F22] + [0x7101] * 40 + [0x4F26, 0x000B, 0x0009]     # 0C E
    mots += [0x2F86, 0xE801, 0x6083, 0x68F6, 0x000B, 0x0009]        # 64 F
    data = struct.pack('<%dH' % len(mots), *mots)
    assert len(data) == TABLE
    if table is None:
        table = [VIRTUEL + E, VIRTUEL + F, VIRTUEL + MILIEU, VIRTUEL + A]
    table = (list(table) + [0] * 4)[:4]
    return data + struct.pack('<5I', *table, 0)


class Recherche(unittest.TestCase):
    def test_preconditions(self):
        data = module()
        bon = learning._function_start(data)
        for ecart in (A, E, F):
            self.assertTrue(bon(ecart), hex(ecart))
        for ecart in (MILIEU, MILIEU_2):
            self.assertFalse(bon(ecart), hex(ecart))
        # Rien ne les charge : sans les tables, rien n'était trouvé.
        sans_table = module([0, 0, 0, 0])
        self.assertEqual(learning.fonctions_du_module(sans_table, PLACE, VIRTUEL), set())
        self.assertEqual(learning.code_constants(data, PLACE), set())
        self.assertEqual(learning.table_pointers(data, PLACE), set())

    def test_les_debuts_de_fonction_d_une_table_virtuelle(self):
        trouves = learning.fonctions_du_module(module(), PLACE, VIRTUEL)
        self.assertEqual(trouves, {PLACE + A, PLACE + E, PLACE + F})

    def test_le_meme_module_vu_dans_un_autre_emplacement(self):
        table = [0x06000000 + VIRTUEL + e for e in (E, F, MILIEU, A)]
        self.assertEqual(learning.fonctions_du_module(module(table), PLACE, 0x07C80000),
                         {PLACE + A, PLACE + E, PLACE + F})

    def test_moins_de_la_moitie_de_debuts_n_est_pas_une_table(self):
        table = [VIRTUEL + E, VIRTUEL + MILIEU, VIRTUEL + MILIEU_2]
        self.assertEqual(learning.fonctions_du_module(module(table), PLACE, VIRTUEL), set())

    def test_un_mot_seul_n_est_pas_une_table(self):
        self.assertEqual(learning.fonctions_du_module(module([VIRTUEL + E]), PLACE, VIRTUEL), set())
        self.assertEqual(learning.fonctions_du_module(module([VIRTUEL + E, 0, VIRTUEL + F]), PLACE, VIRTUEL),
                         set())

    def test_une_table_d_un_autre_module_ou_hors_des_processus(self):
        for table in ([AUTRE_MODULE + E, AUTRE_MODULE + F],
                      [0x8C120000 + E, 0x8C120000 + F],         # adresses du noyau (P1)
                      [VIRTUEL + E + 1, VIRTUEL + F + 1]):      # impaires
            with self.subTest(table=[hex(m) for m in table]):
                self.assertEqual(learning.fonctions_du_module(module(table), PLACE, VIRTUEL), set())


class Traduction(unittest.TestCase):
    """Vrai traducteur, mêmes options que le constructeur pendant l'apprentissage."""

    def traduire(self, virtuel):
        import build_pal_prototype as builder
        data = module()
        bloc = {'base': PLACE, 'data': data, 'targets': {PLACE}, 'disc': False,
                'file': learning._nom_bloc(PLACE, data)}
        if virtuel is not None: bloc['virtuel'] = virtuel
        with tempfile.TemporaryDirectory(prefix='tables-module-') as nom:
            dossier = Path(nom)
            etape = dossier / 'etape'
            (etape / 'src/game').mkdir(parents=True)
            (etape / 'include/game').mkdir(parents=True)
            def recompile(binary, src, inc, base, entries, *, runtime_pc_literals=False):
                lance = subprocess.run([sys.executable, str(HERE / 'dcrecomp/tools/static_recompile.py'), str(binary),
                                        str(src), str(inc), '--base', hex(base), '--entries', str(entries),
                                        *builder.LEARNING_OPTIONS,
                                        *(['--runtime-pc-literals'] if runtime_pc_literals else [])], capture_output=True, text=True, timeout=120,
                                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
                self.assertEqual(lance.returncode, 0, lance.stdout + lance.stderr)
            lignes = learning.translate_block(bloc, dossier, recompile, etape, 'essai-tables')
            entrees = (dossier / 'blocs' / learning._key(bloc) / 'entrees.txt').read_text(encoding='ascii')
            learning.write_learned_table(etape, lignes, [bloc])
            table = (etape / 'src/game/learned_table.c').read_text(encoding='utf-8')
        return lignes, entrees, table

    def test_les_methodes_sont_traduites_et_dans_la_table(self):
        lignes, entrees, table = self.traduire(VIRTUEL)
        par_adresse = {l['address']: l for l in lignes}
        for ecart in (E, F):
            with self.subTest(ecart=hex(ecart)):
                self.assertIn('0x%08X\n' % (PLACE + ecart), entrees)
                self.assertIn(par_adresse[PLACE + ecart]['name'], table)
        self.assertNotIn('0x%08X\n' % (PLACE + MILIEU), entrees)
        self.assertNotIn(PLACE + MILIEU, par_adresse)

    def test_sans_adresse_virtuelle_les_methodes_restaient_sans_code(self):
        lignes, entrees, _ = self.traduire(None)
        for ecart in (E, F):
            self.assertNotIn('0x%08X\n' % (PLACE + ecart), entrees)
        # E suit A : le traducteur y passe de lui-même. F, non.
        self.assertNotIn(PLACE + F, {l['address'] for l in lignes})


if __name__ == '__main__':
    unittest.main()
