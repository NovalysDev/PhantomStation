"""Journaux à la demande : vrai fichier du serveur (php -S sur ce PC), vrai code du logiciel. Rien ne sort du PC."""
import hashlib
import importlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
PHP = shutil.which('php')
CODE = 'ABCD-EFGH-JKLM-NPQR'


@unittest.skipUnless(PHP, 'php absent')
class JournauxADistance(unittest.TestCase):
    def setUp(self):
        self.avant = {k: os.environ.get(k) for k in ('LOCALAPPDATA', 'PHANTOM_JOURNAUX_URL')}
        self.addCleanup(self.remettre)
        temp = tempfile.TemporaryDirectory(prefix='phantom-journaux-'); self.addCleanup(temp.cleanup)
        self.dossier = Path(temp.name)
        self.serveur = self.dossier / 'serveur'; self.serveur.mkdir()
        (self.serveur / 'code.sha256').write_text(hashlib.sha256(CODE.replace('-', '').encode()).hexdigest() + '\n')
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
        p = subprocess.Popen([PHP, '-S', f'127.0.0.1:{port}', '-t', str(RACINE / 'serveur')],
                             env=dict(os.environ, PHANTOM_JOURNAUX=str(self.serveur)),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.terminate(), p.wait(10)))
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1', port), 0.2).close(); break
            except OSError: time.sleep(0.05)
        self.url = f'http://127.0.0.1:{port}/phantomstation-journaux.php'
        self.pc = self.dossier / 'pc'
        local = self.pc / 'PhantomStation'
        (local / 'Journaux/Jeux/Nightmare Creatures II - 1234').mkdir(parents=True)
        (local / 'Journaux/Jeux/Nightmare Creatures II - 1234/journal.log').write_bytes(b'[KYON] ch=50\n')
        (local / 'Journaux/demarrage-jeux.log').write_text('lancement\n', encoding='utf-8')
        (local / 'Dreamcast-apprentissage/7793ceb8').mkdir(parents=True)
        (local / 'Dreamcast-apprentissage/7793ceb8/profil.json').write_text('{"principal": []}', encoding='utf-8')
        (local / 'bibliotheque.json').write_text('{}', encoding='utf-8')
        (local / 'compteur.json').write_text('{"id": "secret-compteur"}', encoding='utf-8')

    def remettre(self):
        for k, v in self.avant.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def module(self):
        os.environ.update(LOCALAPPDATA=str(self.pc), PHANTOM_JOURNAUX_URL=self.url)
        import phantom_journaux
        return importlib.reload(phantom_journaux)

    def outil(self, *args):
        r = subprocess.run([PHP, str(RACINE / 'serveur/outils-journaux.php'), *args], capture_output=True, text=True,
                           env=dict(os.environ, PHANTOM_JOURNAUX=str(self.serveur)), timeout=30)
        return r.returncode, r.stdout + r.stderr

    def test_parcours_complet(self):
        j = self.module()
        self.assertFalse(j.inscrit())
        self.assertIsNone(j.demande_en_attente())          # pas inscrit : rien n'est demandé au serveur
        with self.assertRaises(j.Erreur): j.envoyer()
        with self.assertRaisesRegex(j.Erreur, 'refusé'): j.inscrire('FAUX-CODE', 'Portable')
        self.assertFalse(j.inscrit())
        j.inscrire(CODE.lower(), 'Portable')                # minuscules et tirets acceptés
        self.assertTrue(j.inscrit())
        self.assertIsNone(j.demande_en_attente())
        code, sortie = self.outil('liste'); self.assertEqual(code, 0); self.assertIn('Portable', sortie)
        code, sortie = self.outil('demander', 'portable'); self.assertEqual(code, 0, sortie)
        demande = j.demande_en_attente(); self.assertRegex(demande, r'^[0-9a-f]{16}$')
        self.assertTrue(j.verifier())
        self.assertIsNone(j.demande_en_attente())           # la demande est servie
        self.assertFalse(j.verifier())
        code, sortie = self.outil('dernier', 'Portable'); self.assertEqual(code, 0)
        envoi = Path(sortie.strip()); self.assertTrue(envoi.name.endswith(demande + '.zip'), sortie)
        with zipfile.ZipFile(envoi) as z:
            noms = set(z.namelist())
            self.assertIn('Journaux/Jeux/Nightmare Creatures II - 1234/journal.log', noms)
            self.assertIn('Journaux/demarrage-jeux.log', noms)
            self.assertIn('Dreamcast-apprentissage/7793ceb8/profil.json', noms)
            self.assertIn('Reglages/bibliotheque.json', noms)
            self.assertIn('infos.txt', noms)
            self.assertNotIn('Reglages/compteur.json', noms)
            self.assertNotIn('Reglages/assistance.json', noms)   # la clé du PC ne part jamais
            self.assertEqual(z.read('Journaux/Jeux/Nightmare Creatures II - 1234/journal.log'), b'[KYON] ch=50\n')
            cle = json.loads((self.pc / 'PhantomStation/assistance.json').read_text())['cle'].encode()
            self.assertFalse(any(cle in z.read(n) for n in noms))
        j.envoyer()                                          # envoi sans demande, depuis Paramètres
        self.assertEqual(len(list(envoi.parent.glob('*-manuel.zip'))), 1)
        j.desinscrire()
        self.assertFalse(j.inscrit())
        self.assertEqual(list((self.serveur / 'appareils').glob('*.json')), [])

    def test_le_serveur_refuse_les_intrus(self):
        j = self.module()
        j.inscrire(CODE, 'Portable')
        vrai = j.reglage()
        faux = dict(vrai, cle='0' * 64)
        j._enregistrer(faux)
        with self.assertRaisesRegex(j.Erreur, 'non inscrit'): j.demande_en_attente()
        with self.assertRaisesRegex(j.Erreur, 'non inscrit'): j.envoyer()
        j._enregistrer(vrai)
        entetes = {'Content-Type': 'application/zip', 'X-Phantom-Appareil': vrai['appareil'], 'X-Phantom-Cle': vrai['cle'],
                   'X-Phantom-Demande': 'manuel'}
        with self.assertRaisesRegex(j.Erreur, 'invalide'): j._poster(b'pas un zip du tout, vraiment pas', entetes, 10)
        with self.assertRaisesRegex(j.Erreur, 'non inscrit'): j._poster(b'PK\x05\x06' + bytes(18), dict(entetes, **{'X-Phantom-Demande': '../../x'}), 10)
        for corps in (b'', b'{}', b'[]', b'{"action":"inscrire"}', b'{"action":"attente","appareil":"../x","cle":"y"}'):
            with self.assertRaises(j.Erreur): j._poster(corps, {'Content-Type': 'application/json'}, 10)
        envois = self.serveur / 'envois' / vrai['appareil']
        self.assertEqual(list(envois.glob('*')) if envois.exists() else [], [])

    def test_trop_de_codes_faux(self):
        j = self.module()
        for _ in range(20):
            with self.assertRaisesRegex(j.Erreur, 'refusé'): j.inscrire('FAUX', 'Portable')
        with self.assertRaisesRegex(j.Erreur, 'essais'): j.inscrire(CODE, 'Portable')
        self.assertFalse(j.inscrit())

    def test_gros_journaux_tronques_par_la_fin(self):
        j = self.module()
        gros = self.pc / 'PhantomStation/Journaux/Jeux/Nightmare Creatures II - 1234/journal.log'
        gros.write_bytes(b'debut' + b'x' * (j.MAX_PAR_FICHIER + 100) + b'FIN')
        with zipfile.ZipFile(io.BytesIO(j.paquet())) as z:
            donnees = z.read('Journaux/Jeux/Nightmare Creatures II - 1234/journal.log.fin')
        self.assertEqual(len(donnees), j.MAX_PAR_FICHIER)
        self.assertTrue(donnees.endswith(b'FIN'))


if __name__ == '__main__':
    unittest.main()
