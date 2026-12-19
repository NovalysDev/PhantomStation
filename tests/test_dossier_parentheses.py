"""Compilation Dreamcast depuis un dossier « …(1) » (rapport du 19/12/2026).

cmd.exe coupe à la parenthèse un chemin d'outil non entouré de guillemets :
le compilateur doit recevoir des chemins sans parenthèses, puis tout rendre.
"""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import phantom_portable


def faux_compilateur(vus):
    module = types.SimpleNamespace(TOOLS=Path('outils-origine'), LAB=Path('labo-origine'),
                                   PROTOTYPE=Path('sources-origine'))

    def build(image, destination, log=print):
        vus.update(outils=module.TOOLS, labo=module.LAB, sources=module.PROTOTYPE, destination=destination,
                   garde=os.environ.get('PHANTOM_DC_KEEP_WORK'))
        (module.TOOLS / 'clang.exe').read_bytes()   # le lecteur temporaire mène bien aux outils
        destination.mkdir()
        (destination / 'jeu.exe').write_bytes(b'ok')
        return destination
    module.build = build
    return module


@unittest.skipUnless(os.name == 'nt', 'lecteurs temporaires Windows')
class DossierAParentheses(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.racine = Path(dossier.name)
        self.base = self.racine / 'PhantomStation-portable-essai(1)'
        (self.base / 'toolchain' / 'bin').mkdir(parents=True)
        (self.base / 'toolchain' / 'bin' / 'clang.exe').write_bytes(b'clang')
        self.travail = self.racine / 'travail(2)'
        self.travail.mkdir()

    def test_outils_sources_et_travail_sans_parentheses(self):
        vus = {}
        module = faux_compilateur(vus)
        resultat = phantom_portable.build_dreamcast_safely(module, 'disque.chd', self.travail / 'native',
                                                           self.base, log=lambda _: None)
        for cle in ('outils', 'labo', 'sources', 'destination'):
            self.assertNotIn('(', str(vus[cle]), cle)
            self.assertNotIn(')', str(vus[cle]), cle)
        self.assertEqual(vus['outils'].name, 'bin')
        self.assertEqual(vus['sources'].parts[-3:], ('test-local', 'dreamcast-research', 'pal-prototype'))
        # L'empreinte du moteur exige les sources sous LAB, du même côté.
        self.assertEqual(vus['sources'].relative_to(vus['labo']), Path('pal-prototype'))
        # Rendu : le vrai chemin, les valeurs d'origine, aucun lecteur oublié.
        self.assertEqual(resultat, self.travail / 'native')
        self.assertEqual((resultat / 'jeu.exe').read_bytes(), b'ok')
        self.assertEqual((module.TOOLS, module.LAB, module.PROTOTYPE),
                         (Path('outils-origine'), Path('labo-origine'), Path('sources-origine')))
        self.assertFalse(Path(vus['outils'].anchor).exists())

    def test_dossier_de_travail_garde_aussi_protege(self):
        vus = {}
        garde = str(self.travail / 'travail')
        with mock.patch.dict(os.environ, {'PHANTOM_DC_KEEP_WORK': garde}):
            phantom_portable.build_dreamcast_safely(faux_compilateur(vus), 'disque.chd', self.travail / 'resultat',
                                                    self.base, log=lambda _: None)
            self.assertEqual(os.environ['PHANTOM_DC_KEEP_WORK'], garde)
        self.assertNotIn('(', vus['garde'])
        self.assertTrue(vus['garde'].endswith('\\travail'))

    def test_dossier_normal_inchange(self):
        vus = {}
        base = self.racine / 'PhantomStation'
        (base / 'toolchain' / 'bin').mkdir(parents=True)
        (base / 'toolchain' / 'bin' / 'clang.exe').write_bytes(b'clang')
        travail = self.racine / 'travail'
        travail.mkdir()
        phantom_portable.build_dreamcast_safely(faux_compilateur(vus), 'disque.chd', travail / 'native',
                                                base, log=lambda _: None)
        self.assertEqual(vus['outils'], base.resolve() / 'toolchain' / 'bin')
        self.assertEqual(vus['destination'], travail.resolve() / 'native')

    def test_echec_rend_quand_meme_les_chemins(self):
        module = faux_compilateur({})
        def casse(image, destination, log=print):
            raise RuntimeError('compilation cassée')
        module.build = casse
        with self.assertRaises(RuntimeError):
            phantom_portable.build_dreamcast_safely(module, 'disque.chd', self.travail / 'native',
                                                    self.base, log=lambda _: None)
        self.assertEqual((module.TOOLS, module.LAB, module.PROTOTYPE),
                         (Path('outils-origine'), Path('labo-origine'), Path('sources-origine')))


class NomDuDossier(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.racine = Path(dossier.name).resolve()

    def test_detection(self):
        essai = self.racine / 'PhantomStation-portable-essai(1)'
        essai.mkdir()
        self.assertEqual(phantom_portable.unsafe_folder_part(essai), essai)
        dedans = self.racine / 'Jeux (PC)' / 'PhantomStation'
        dedans.mkdir(parents=True)
        self.assertEqual(phantom_portable.unsafe_folder_part(dedans), dedans.parent)
        normal = self.racine / 'PhantomStation portable'
        normal.mkdir()
        self.assertIsNone(phantom_portable.unsafe_folder_part(normal))

    def test_nouveau_nom_sans_ecraser(self):
        self.assertEqual(phantom_portable.safe_folder_name('PhantomStation-portable-essai(1)', self.racine),
                         'PhantomStation-portable-essai-1')
        (self.racine / 'PhantomStation-portable-essai-1').mkdir()
        self.assertEqual(phantom_portable.safe_folder_name('PhantomStation-portable-essai(1)', self.racine),
                         'PhantomStation-portable-essai-1-2')
        self.assertEqual(phantom_portable.safe_folder_name('(((', self.racine), 'PhantomStation')

    @unittest.skipUnless(os.name == 'nt', 'PowerShell')
    def test_script_reel_renomme_et_met_a_jour_les_raccourcis(self):
        import base64, subprocess
        ancien = self.racine / "Phantom'Station(1)"
        (ancien / 'sous').mkdir(parents=True)
        (ancien / 'PhantomStation.exe').write_bytes(b'faux')
        raccourcis = self.racine / 'Bureau'
        raccourcis.mkdir()
        lien = raccourcis / 'PhantomStation.lnk'
        autre = raccourcis / 'Autre.lnk'
        creer = (f"$s = New-Object -ComObject WScript.Shell; $l = $s.CreateShortcut('{lien}'); "
                 f"$l.TargetPath = '{str(ancien).replace(chr(39), chr(39) * 2)}\\PhantomStation.exe'; "
                 f"$l.WorkingDirectory = '{str(ancien).replace(chr(39), chr(39) * 2)}'; $l.Save(); "
                 f"$a = $s.CreateShortcut('{autre}'); $a.TargetPath = 'C:\\Windows\\notepad.exe'; $a.Save()")
        subprocess.run(['powershell.exe', '-NoProfile', '-Command', creer], check=True, capture_output=True)
        fini = subprocess.Popen([sys.executable, '-c', 'pass'])
        fini.wait()
        script = phantom_portable.folder_rename_script(ancien, 'PhantomStation-1', fini.pid, program=None,
                                                       shortcut_folders=[(raccourcis, False)])
        resultat = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                                   '-EncodedCommand', base64.b64encode(script.encode('utf-16-le')).decode('ascii')],
                                  capture_output=True, text=True, timeout=120, cwd=str(self.racine))
        self.assertEqual(resultat.returncode, 0, resultat.stderr)
        nouveau = self.racine / 'PhantomStation-1'
        self.assertFalse(ancien.exists())
        self.assertTrue((nouveau / 'sous').is_dir())
        lire = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
                               f"$s = New-Object -ComObject WScript.Shell; foreach ($f in '{lien}', '{autre}') "
                               "{ $l = $s.CreateShortcut($f); $l.TargetPath; $l.WorkingDirectory }"],
                              capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(lire[0].lower(), str(nouveau / 'PhantomStation.exe').lower())
        self.assertEqual(lire[1].lower(), str(nouveau).lower())
        self.assertEqual(lire[2].lower(), r'c:\windows\notepad.exe')   # raccourci étranger intact

    def test_script_relance_et_prevoit_l_echec(self):
        script = phantom_portable.folder_rename_script(self.racine / 'A(1)', 'A-1', 42)
        self.assertIn('Wait-Process -Id 42', script)
        self.assertIn("Join-Path $nouveau 'PhantomStation.exe'", script)
        self.assertIn("Join-Path $ancien 'PhantomStation.exe'", script)   # échec : l'ancien est relancé
        self.assertIn('MessageBox', script)


class QuestionAuDemarrage(unittest.TestCase):
    def setUp(self):
        import lanceur
        self.lanceur = lanceur
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.racine = Path(dossier.name).resolve()
        self.fenetre = mock.Mock()

    def lancer(self, base, reponse=True):
        with mock.patch.object(self.lanceur, 'BASE', base), \
             mock.patch.object(self.lanceur, 'load_language', return_value='fr'), \
             mock.patch.object(self.lanceur.messagebox, 'askyesno', return_value=reponse) as question, \
             mock.patch.object(self.lanceur.messagebox, 'showwarning') as avertissement, \
             mock.patch('phantom_portable.start_folder_rename') as renommer:
            ferme = self.lanceur.propose_folder_rename(self.fenetre)
        return ferme, question, avertissement, renommer

    def test_dossier_normal_aucune_question(self):
        base = self.racine / 'PhantomStation'
        base.mkdir()
        ferme, question, avertissement, renommer = self.lancer(base)
        self.assertFalse(ferme)
        question.assert_not_called(); avertissement.assert_not_called(); renommer.assert_not_called()

    def test_oui_lance_le_renommage_et_ferme(self):
        base = self.racine / 'PhantomStation-portable-essai(1)'
        base.mkdir()
        (base / 'PhantomStation.exe').write_bytes(b'faux')
        ferme, question, _, renommer = self.lancer(base, True)
        self.assertTrue(ferme)
        self.assertIn('« PhantomStation-portable-essai-1 »', question.call_args[0][1])
        renommer.assert_called_once_with(base, 'PhantomStation-portable-essai-1', os.getpid(), 'PhantomStation.exe')
        self.fenetre.deiconify.assert_not_called()

    def test_non_continue_normalement(self):
        base = self.racine / 'PhantomStation(1)'
        base.mkdir()
        ferme, _, _, renommer = self.lancer(base, False)
        self.assertFalse(ferme)
        renommer.assert_not_called()
        self.fenetre.deiconify.assert_called()

    def test_parent_genant_seulement_explique(self):
        base = self.racine / 'Jeux (PC)' / 'PhantomStation'
        base.mkdir(parents=True)
        ferme, question, avertissement, renommer = self.lancer(base)
        self.assertFalse(ferme)
        question.assert_not_called(); renommer.assert_not_called()
        self.assertIn('Jeux (PC)', avertissement.call_args[0][1])

    def test_question_posee_avant_le_reste(self):
        texte = (Path(__file__).resolve().parents[1] / 'lanceur.py').read_text(encoding='utf-8')
        principal = texte[texte.index("if __name__ == '__main__':"):]
        self.assertLess(principal.index('propose_folder_rename(app)'), principal.index('accept_responsible_use(app)'))


class BranchementsDreamcast(unittest.TestCase):
    def test_compilation_et_reapprentissage_passent_par_la_protection(self):
        racine = Path(__file__).resolve().parents[1]
        dreamcast = (racine / 'phantom_dreamcast.py').read_text(encoding='utf-8')
        self.assertIn("native=build_dreamcast_safely(module,image,work/'native',BASE,log=log)", dreamcast)
        self.assertNotIn("module.build(image,work/'native'", dreamcast)
        apprentissage = (racine / 'phantom_dc_autolearn.py').read_text(encoding='utf-8')
        self.assertIn('build_dreamcast_safely(build_pal_prototype, image, sortie, BASE, log=log)', apprentissage)


if __name__ == '__main__':
    unittest.main()
