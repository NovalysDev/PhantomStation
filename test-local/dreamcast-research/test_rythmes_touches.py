"""Rythmes des touches des essais d'apprentissage (apprentissage.RYTHMES_TOUCHES).

Un petit programme Python remplace le moteur : il affiche les variables de
touches qu'il reçoit. Aucun jeu n'est lancé."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apprentissage

CLES = ('DCRECOMP_TEST_START_MS', 'DCRECOMP_TEST_START_EVERY_MS', 'DCRECOMP_TEST_START_COUNT',
        'DCRECOMP_TEST_A_MS', 'DCRECOMP_TEST_A_EVERY_MS')


class RythmesTouches(unittest.TestCase):
    def essai(self, **options):
        with tempfile.TemporaryDirectory(prefix='phantom-rythme-') as dossier:
            racine = Path(dossier)
            moteur = racine / 'moteur.py'
            moteur.write_text('import json, os\nprint(json.dumps({k: os.environ.get(k) for k in %r}))\n' % (CLES,),
                              encoding='utf-8')
            sortie = racine / 'essai'
            # Un nombre de pressions hérité ne doit pas limiter le rythme rapide.
            with patch.dict(os.environ, {'DCRECOMP_TEST_START_COUNT': '1'}):
                apprentissage.learning_run(Path(sys.executable), moteur, racine / 'disque.chd', sortie, seconds=1, **options)
            return json.loads((sortie / 'journal.log').read_text(encoding='utf-8'))

    def test_rythme_rapide_par_defaut(self):
        vu = self.essai()
        self.assertEqual((vu['DCRECOMP_TEST_START_MS'], vu['DCRECOMP_TEST_START_EVERY_MS']), ('12000', '3000'))
        self.assertEqual((vu['DCRECOMP_TEST_A_MS'], vu['DCRECOMP_TEST_A_EVERY_MS']), ('14000', '2500'))
        self.assertIsNone(vu['DCRECOMP_TEST_START_COUNT'])

    def test_rythme_lent(self):
        vu = self.essai(rythme=1)
        self.assertEqual((vu['DCRECOMP_TEST_START_MS'], vu['DCRECOMP_TEST_START_EVERY_MS'],
                          vu['DCRECOMP_TEST_START_COUNT']), ('15000', '5000', '3'))
        self.assertEqual((vu['DCRECOMP_TEST_A_MS'], vu['DCRECOMP_TEST_A_EVERY_MS']), ('30000', '10000'))


if __name__ == '__main__':
    unittest.main()
