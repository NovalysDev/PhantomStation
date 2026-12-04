"""Learning runs must select their own card even from a player's environment.

A small Python child replaces the runtime: no game or native build is used.
The process boundary matters because the runtime selects a VMU using these
environment variables before opening it for both reads and writes.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apprentissage


class LearningRunIsolation(unittest.TestCase):
    def test_exact_test_card_overrides_inherited_session(self):
        with tempfile.TemporaryDirectory(prefix='phantom-learning-isolation-') as temporary:
            root = Path(temporary)
            boot = root / 'runtime.py'
            boot.write_text(
                'import json, os\n'
                'keys = ("PHANTOM_DC_VMU", "PHANTOM_DC_VMU_EXACT", "DCRECOMP_TEST_VMU", "DCRECOMP_TEST_CONTROLLER_DESCRIPTOR")\n'
                'print(json.dumps({key: os.environ.get(key) for key in keys}))\n',
                encoding='utf-8')
            output = root / 'verification'
            inherited = {
                'PHANTOM_DC_VMU': str(root / 'carte-du-joueur.vmu'),
                'PHANTOM_DC_VMU_EXACT': '0',
                'DCRECOMP_TEST_VMU': str(root / 'ancienne-carte-de-test.vmu'),
                'DCRECOMP_TEST_CONTROLLER_DESCRIPTOR': '1',
            }
            with patch.dict(os.environ, inherited):
                apprentissage.learning_run(Path(sys.executable), boot, root / 'disque.chd', output, seconds=1)
                # Setting up a test must not alter the launcher's environment.
                self.assertEqual({key: os.environ[key] for key in inherited}, inherited)
            selected = json.loads((output / 'journal.log').read_text(encoding='utf-8'))
            self.assertIsNone(selected['PHANTOM_DC_VMU'])
            self.assertEqual(selected['PHANTOM_DC_VMU_EXACT'], '1')
            self.assertEqual(Path(selected['DCRECOMP_TEST_VMU']), output / 'carte.vmu')
            self.assertIsNone(selected['DCRECOMP_TEST_CONTROLLER_DESCRIPTOR'])


if __name__ == '__main__':
    unittest.main()
