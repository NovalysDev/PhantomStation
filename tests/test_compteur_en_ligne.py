"""Compteur « en ligne » : vrai fichier du serveur (php -S sur ce PC), vrai code du logiciel. Rien ne sort du PC."""
import importlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
PHP = shutil.which('php')


def module(dossier, url):
    """Le module tel que le voit une personne : son propre dossier, donc son propre numéro."""
    os.environ.update(LOCALAPPDATA=str(dossier), PHANTOM_ONLINE_URL=url)
    import phantom_updates
    return importlib.reload(phantom_updates)


class Compteur(unittest.TestCase):
    def setUp(self):
        self.avant = {k: os.environ.get(k) for k in ('LOCALAPPDATA', 'PHANTOM_ONLINE_URL')}
        temp = tempfile.TemporaryDirectory(prefix='phantom-compteur-'); self.addCleanup(temp.cleanup)
        self.dossier = Path(temp.name)
        self.addCleanup(self.remettre)

    def remettre(self):
        for k, v in self.avant.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        import phantom_updates
        importlib.reload(phantom_updates)

    def serveur_php(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
        p = subprocess.Popen([PHP, '-S', f'127.0.0.1:{port}', '-t', str(RACINE / 'serveur')],
                             env=dict(os.environ, PHANTOM_COMPTEUR=str(self.dossier / 'serveur')),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.terminate(), p.wait(10)))
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1', port), 0.2).close(); break
            except OSError: time.sleep(0.05)
        return f'http://127.0.0.1:{port}/phantomstation-en-ligne.php'

    def serveur_faux(self, code, corps, entetes=()):
        recus = []
        class Reponse(BaseHTTPRequestHandler):
            def do_GET(self):
                recus.append(self.path); self.send_response(code)
                for k, v in entetes: self.send_header(k, v)
                self.end_headers(); self.wfile.write(corps)
            do_POST = do_GET
            def log_message(self, *a): pass
        s = HTTPServer(('127.0.0.1', 0), Reponse); threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (s.shutdown(), s.server_close()))
        return f'http://127.0.0.1:{s.server_address[1]}/', recus

    @unittest.skipUnless(PHP, 'php absent')
    def test_plusieurs_personnes(self):
        url = self.serveur_php()
        self.assertEqual(module(self.dossier / 'a', url).online_count(), (1, 1))
        a = json.loads((self.dossier / 'a/PhantomStation/compteur.json').read_text(encoding='utf-8'))['id']
        self.assertEqual(module(self.dossier / 'b', url).online_count(), (2, 2))
        self.assertEqual(module(self.dossier / 'a', url).online_count(), (2, 2))      # même personne, même numéro
        self.assertEqual(json.loads((self.dossier / 'a/PhantomStation/compteur.json').read_text(encoding='utf-8'))['id'], a)
        self.assertEqual(module(self.dossier / 'b', url).online_count(leaving=True), (1, 2))
        gardes = ''.join(p.read_text(encoding='utf-8') for p in (self.dossier / 'serveur').iterdir())
        self.assertNotIn(a, gardes); self.assertNotIn('127.0.0.1', gardes)

    @unittest.skipUnless(PHP, 'php absent')
    def test_refuser_d_etre_compte(self):
        url = self.serveur_php(); m = module(self.dossier / 'a', url)
        self.assertTrue(m.online_counted()); self.assertEqual(m.online_count(), (1, 1))
        m.online_count(leaving=True); m.set_online_counted(False)
        self.assertEqual(json.loads(m.ONLINE_FILE.read_text(encoding='utf-8')), {'compter': False})
        self.assertEqual(m.online_count(), (0, 1))                 # il voit le nombre sans y être
        self.assertIsNone(m.online_count(leaving=True))
        m.set_online_counted(True); self.assertEqual(m.online_count(), (1, 2))        # nouveau numéro

    def test_serveur_absent_ou_bizarre(self):
        self.assertIsNone(module(self.dossier, 'http://127.0.0.1:9/').online_count(timeout=2))
        for corps in (b'', b'<html>', b'[]', b'{"en_ligne":"3","total":4}', b'{"en_ligne":-1,"total":4}', b'{"en_ligne":true,"total":4}', b'{"en_ligne":3}', b'x' * 5000):
            with self.subTest(corps=corps[:30]):
                self.assertIsNone(module(self.dossier, self.serveur_faux(200, corps)[0]).online_count())
        self.assertIsNone(module(self.dossier, self.serveur_faux(503, b'{"en_ligne":3,"total":4}')[0]).online_count())
        ailleurs, recus = self.serveur_faux(200, b'{"en_ligne":3,"total":4}')
        self.assertIsNone(module(self.dossier, self.serveur_faux(302, b'', [('Location', ailleurs)])[0]).online_count())
        self.assertEqual(recus, [])

    def test_numero_abime(self):
        m = module(self.dossier, 'http://127.0.0.1:9/'); m.ONLINE_FILE.parent.mkdir(parents=True)
        for contenu in ('', '[]', '{"id":5}', '{"id":"../../x"}'):
            m.ONLINE_FILE.write_text(contenu, encoding='utf-8')
            numero = m.online_identifier(); self.assertRegex(numero, r'\A[0-9a-f]{32}\Z'); self.assertEqual(m.online_identifier(), numero)

    def test_affichage(self):
        import tkinter as tk
        import phantom_update_ui as ui
        reponses = [(1, 5), None, (2, 5), None, None, None]; demandes = []
        class Faux:
            @staticmethod
            def online_count(leaving=False, timeout=8):
                demandes.append(leaving)
                return None if leaving or not reponses else reponses.pop(0)
        avant, ui.updates = ui.updates, Faux; self.addCleanup(lambda: setattr(ui, 'updates', avant))
        racine = tk.Tk(); racine.withdraw(); cadre = tk.Frame(racine); vus = []
        ui.start_online_counter(racine, lambda c: vus.append((c, threading.current_thread() is threading.main_thread())), period=0.7)
        racine.after(1500, cadre.destroy)                          # fermer un morceau n'est pas quitter
        racine.after(5500, racine.destroy); racine.mainloop(); time.sleep(0.5)
        # Une réponse manquée garde le dernier nombre ; à la deuxième, il s'efface.
        self.assertEqual([c for i, (c, _) in enumerate(vus) if not i or c != vus[i-1][0]], [(1, 5), (2, 5), None])
        self.assertTrue(all(principal for _, principal in vus))
        self.assertEqual(demandes.count(True), 1); self.assertTrue(demandes[-1])


if __name__ == '__main__':
    unittest.main()
