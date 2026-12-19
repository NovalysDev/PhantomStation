"""1.0.15 : la recherche de mise à jour dit ce qui se passe (version, à jour, cause d'un échec)
et peut vérifier GitHub avec les certificats fournis dans le paquet."""
import queue, socket, ssl, sys, tempfile, time, tkinter as tk, unittest, urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import phantom_updates as updates


class CauseVisibleTest(unittest.TestCase):
    def echec(self, exc):
        with mock.patch.object(updates, 'fetch', side_effect=exc):
            with self.assertRaises(updates.UpdateError) as ctx: updates.check_update()
        return str(ctx.exception)

    def test_cause_dans_le_message(self):
        cert = ssl.SSLCertVerificationError(1, 'verify failed'); cert.verify_message = 'unable to get local issuer certificate'
        self.assertIn('certificat du site refusé (unable to get local issuer certificate)', self.echec(urllib.error.URLError(cert)))
        self.assertIn('site introuvable', self.echec(urllib.error.URLError(socket.gaierror(11001, 'getaddrinfo failed'))))
        self.assertIn('pas de réponse à temps', self.echec(TimeoutError('timed out')))
        self.assertIn('le serveur répond 404', self.echec(urllib.error.HTTPError(updates.MANIFEST_URL, 404, 'Not Found', {}, None)))

    def test_telechargement_explique(self):
        manifeste = {'version': '1.0.16', 'fichier': 'PhantomStation-1.0.16.zip', 'taille': 10, 'sha256': '0' * 64}
        with mock.patch.object(updates, 'fetch', side_effect=urllib.error.URLError(socket.gaierror(11001, 'x'))):
            with self.assertRaises(updates.UpdateError) as ctx: updates.download_update(manifeste)
        self.assertIn('Téléchargement impossible : site introuvable', str(ctx.exception))


class CertificatsDuPaquetTest(unittest.TestCase):
    def test_chemin_dans_le_paquet(self):
        self.assertEqual(updates.CA_BUNDLES[0].relative_to(updates.BASE).as_posix(), 'toolchain/python/Lib/site-packages/pip/_vendor/certifi/cacert.pem')

    def test_ajoutes_a_ceux_de_windows(self):
        with tempfile.TemporaryDirectory() as d:
            pem = Path(d) / 'ca.pem'; pem.write_text('x')
            with mock.patch.object(updates, 'CA_BUNDLES', (pem, Path(d) / 'absent.pem')), \
                 mock.patch.object(ssl.SSLContext, 'load_verify_locations') as charge:
                contexte = updates.ssl_context()
            fichiers = [c.kwargs.get('cafile') for c in charge.call_args_list if c.kwargs.get('cafile')]
            self.assertEqual(fichiers, [str(pem)])               # celui du paquet, pas l'absent
            self.assertEqual(contexte.verify_mode, ssl.CERT_REQUIRED); self.assertTrue(contexte.check_hostname)
            with mock.patch.object(updates, 'CA_BUNDLES', (pem,)):
                updates.ssl_context()   # fichier abîmé : ignoré, rien ne casse

    def test_fetch_utilise_ce_contexte(self):
        contexte = ssl.create_default_context()
        with mock.patch.object(updates, 'ssl_context', return_value=contexte), \
             mock.patch.object(updates.urllib.request, 'HTTPSHandler', side_effect=RuntimeError('vu')) as handler:
            with self.assertRaises(RuntimeError): updates.fetch(updates.MANIFEST_URL, 10)
        self.assertIs(handler.call_args.kwargs['context'], contexte)


class EtatAfficheTest(unittest.TestCase):
    def lancer(self, **effet):
        import phantom_update_ui as ui
        root = tk.Tk(); root.withdraw()
        vus = []; journal = queue.Queue()
        app = type('App', (), {'busy': False, 'events': journal, 'show_update_status': lambda self, *a: vus.append(a)})()
        with mock.patch.object(ui.updates, 'check_update', **effet), mock.patch.object(ui, 'install_dialog') as dialogue:
            ui.start_update_check(root, app)
            fin = time.time() + 5
            while not vus and time.time() < fin: root.update(); time.sleep(0.02)
        root.destroy()
        return vus, journal, dialogue

    def test_echec_visible_et_dans_le_journal(self):
        vus, journal, dialogue = self.lancer(side_effect=updates.UpdateError('Impossible de vérifier les mises à jour : site introuvable.'))
        self.assertEqual(vus, [('failed', 'Impossible de vérifier les mises à jour : site introuvable.')])
        self.assertIn('site introuvable', journal.get_nowait()[1]); dialogue.assert_not_called()

    def test_a_jour(self):
        vus, _, dialogue = self.lancer(return_value=None)
        self.assertEqual(vus, [('current',)]); dialogue.assert_not_called()

    def test_disponible(self):
        vus, _, dialogue = self.lancer(return_value={'version': '1.0.16', 'taille': 1})
        self.assertEqual(vus, [('available', '1.0.16')]); dialogue.assert_called_once()


if __name__ == '__main__':
    unittest.main()
