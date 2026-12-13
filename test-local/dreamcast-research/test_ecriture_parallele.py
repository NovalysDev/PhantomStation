"""Le programme principal s'écrit sur plusieurs cœurs (--jobs), même résultat.

Toy Story 2 (13/12/2026) : 2 min 20 d'écriture par tour d'apprentissage, sur un
seul cœur, et 6 Go de preuves gardées jusqu'à la fin."""
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
OUTILS = Path(os.environ.get('PHANTOM_TEST_OUTILS') or LAB / 'dcrecomp/tools')
SOURCE = OUTILS / 'static_recompile.py'
BASE = 0x8C010000
REGLAGES = ['--irq-on-sr', '--runtime-literals', '--sp-loads', '--setjmp-sites', '--relocatable',
            '--stable-files', '--guarded-native-calls', '--continue-past-end']


def programme(n=1200):
    """n fonctions de 8 mots : constante, saut, appel de la suivante, retour."""
    mots = []
    for i in range(n):
        appel = 2 if i + 1 < n else -8 * i - 6          # bsr vers la suivante, ou la première
        mots += [0x4F22, 0xE000 | i & 0xFF, 0x8B00, 0x7001,
                 0xB000 | appel & 0xFFF if abs(appel) < 2048 else 0x0009, 0x0009, 0x000B, 0x4F26]
    return struct.pack('<%dH' % len(mots), *mots), [BASE + 16 * i for i in range(n)]


def empreinte(dossier):
    return {str(f.relative_to(dossier)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(Path(dossier).rglob('*')) if f.is_file()}


class EcritureParallele(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporaire = tempfile.TemporaryDirectory(prefix='phantom-jobs-')
        cls.addClassCleanup(cls.temporaire.cleanup)
        cls.dossier = Path(cls.temporaire.name)
        octets, entrees = programme()
        (cls.dossier / 'boot.bin').write_bytes(octets)
        (cls.dossier / 'entrees.txt').write_text(''.join(f'0x{a:08X}\n' for a in entrees))

    def traduire(self, nom, *options, reglages=REGLAGES):
        sortie = self.dossier / nom
        fait = subprocess.run([sys.executable, str(SOURCE), str(self.dossier / 'boot.bin'), str(sortie / 'src'),
                               str(sortie / 'inc'), '--base', hex(BASE), '--entries', str(self.dossier / 'entrees.txt'),
                               *reglages, *options], capture_output=True, text=True, timeout=300)
        self.assertEqual(fait.returncode, 0, fait.stderr[-1500:])
        return empreinte(sortie), fait.stdout.replace(nom, 'X')

    def test_meme_resultat_sur_un_ou_plusieurs_coeurs(self):
        seul, texte = self.traduire('seul')
        for n in ('1', '3'):
            fichiers, messages = self.traduire('avec' + n, '--jobs', n)
            self.assertEqual(fichiers, seul)
            self.assertEqual(messages, texte)
        self.assertGreater(sum('game_code_' in f for f in seul), 4)

    def test_les_reglages_suivent_chez_les_ouvriers(self):
        sans = [r for r in REGLAGES if r not in ('--relocatable', '--setjmp-sites', '--guarded-native-calls')]
        seul, _ = self.traduire('sans1', reglages=sans)
        trois, _ = self.traduire('sans3', '--jobs', '3', reglages=sans)
        complet, _ = self.traduire('complet3', '--jobs', '3')
        self.assertEqual(seul, trois)
        code = next(f for f in seul if 'game_code_' in f)
        self.assertNotEqual(seul[code], complet[code])

    def test_tous_les_reglages_sont_transmis(self):
        arbre = ast.parse(SOURCE.read_text(encoding='utf-8'))
        main = next(n for n in arbre.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
        regles = {nom for n in ast.walk(main) if isinstance(n, ast.Global) for nom in n.names}
        self.assertEqual(regles - {'JOBS'}, set(charger().OPTIONS))

    def test_les_preuves_sont_celles_de_chaque_fonction(self):
        self.traduire('preuves', '--jobs', '3')
        lu = (self.dossier / 'preuves/src/emission-identity-v3.json').read_text(encoding='utf-8')
        data = json.loads(lu)
        self.assertEqual(lu, json.dumps(data, sort_keys=True, separators=(',', ':')))
        owners = [o['owner'] for o in data['owners']]
        self.assertEqual(owners, sorted(owners))
        self.assertEqual(len(owners), 1200)
        self.assertEqual(data['source_size'], (self.dossier / 'boot.bin').stat().st_size)

    def test_une_suite_sans_entree_est_refusee(self):
        sr = charger()
        r = sr.SH4Recompiler(b'\x09\0' * 64, BASE)
        r.guarded_native_calls = True
        from array import array
        bonne = [(BASE, '{}', [BASE, BASE + 8], [BASE + 8, 0x8C900000], array('L', [BASE, BASE + 8]))]
        r.write_emission_identity(self.dossier / 'bonne', bonne)
        r.guarded_native_calls = False
        r.write_emission_identity(self.dossier / 'libre', [(BASE, '{}', [BASE], [BASE + 8], array('L', [BASE, BASE + 8]))])
        r.guarded_native_calls = True
        with self.assertRaisesRegex(ValueError, '0x8C010008'):
            # La suite est une instruction d'une autre fonction, écrite dans un autre fichier.
            r.write_emission_identity(self.dossier / 'refus', [
                (BASE + 4, '{}', [BASE + 4], [], array('L', [BASE + 4, BASE + 8])),
                (BASE, '{}', [BASE], [BASE + 8], array('L', [BASE]))])

    def test_les_preuves_ne_s_accumulent_pas(self):
        sr = charger()
        octets, entrees = programme(40)
        r = sr.SH4Recompiler(octets, BASE, entrees)
        r.find_functions()
        (self.dossier / 'seule').mkdir()
        _, preuves = r.write_stable_file(str(self.dossier / 'seule'), 'fin', [(a, None) for a in entrees])
        self.assertEqual(r.emission_identities, {})
        self.assertEqual([p[0] for p in preuves], entrees)

    def avec_deux_ouvriers(self, plan):
        sr = charger()
        octets, entrees = programme(40)
        r = sr.SH4Recompiler(octets, BASE, entrees)
        r.find_functions()
        ancien = sr.JOBS
        try:
            sr.JOBS = 2
            return r._write_stable_files(str(self.dossier), plan)
        finally:
            sr.JOBS = ancien

    def test_les_resultats_gardent_l_ordre_des_fichiers(self):
        # Le plus petit d'abord : il est écrit en dernier, mais rendu en premier.
        place = lambda *rangs: [(BASE + 16 * i, None) for i in rangs]
        rendu = self.avec_deux_ouvriers([('p', place(1)), ('g', place(*range(2, 30))), ('m', place(30, 31, 32))])
        self.assertEqual([[preuve[0] for preuve in preuves][0] for _, preuves in rendu],
                         [BASE + 16, BASE + 32, BASE + 480])

    def test_une_erreur_d_ouvrier_arrete_la_traduction(self):
        with self.assertRaises(OSError):
            self.avec_deux_ouvriers([('a', [(BASE, None)]), ('dossier/absent', [(BASE + 16, None)])])


def charger():
    # Le dossier reste dans sys.path : les ouvriers reçoivent ce chemin et rechargent le module par son nom.
    if str(OUTILS) not in sys.path:
        sys.path.insert(0, str(OUTILS))
    spec = importlib.util.spec_from_file_location('static_recompile', SOURCE)
    module = importlib.util.module_from_spec(spec)
    sys.modules['static_recompile'] = module
    spec.loader.exec_module(module)
    return module


if __name__ == '__main__':
    unittest.main()
