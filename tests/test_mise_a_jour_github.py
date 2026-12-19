"""Mises à jour par GitHub (1.0.13) : adresses, signature, redirections et fichiers acceptés.

La clé d'essai ci-dessous ne sert qu'à ce test ; la vraie clé privée n'est jamais dans le dépôt."""
import base64, hashlib, io, json, sys, tempfile, unittest, urllib.request, zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import phantom_updates as updates

TEST_N = int('e3636bede55373137223bcef7c6dcc307040d861d57a2e5ea10943b82113e72291ff07f17246b2a25276bdc5619b74d79f4eb12110b8209a0e5c64d0f669266475074e8d47bdf0b11d4da0f25b8062eec521e77270fcd43b81d90ec4af5f40029922fa7df3ba37a9638242059da3ac65356c68ba85a2061f697d457b80c96493bf54de2042fb8bc8b4a4215980af7e2bc6f6b050514ef14f9a694bcd3bc8cfb4ebb19d3e975f8c8455ff0618ea9b63d98e020f8f891b846c542bc11bb262590fd498d50d36573bf21469cac0ed10825e9e6d99680540b34a3dd768ff07b32de57bcaa8e0d77992f081ab39fb46e4a1ee00360e3c97443e84978ac8eec934adeb', 16)
TEST_D = int('248e4f43a7a28ad58d7c015bdefd27de81ad6b1c0f5ddd26896d1bddf63364ed41db664382c3aae43dada9449a348bcc3e684041b896616762f7a79d907fc7144f5c255cc133e0061957e9900cf5cef1e3ef576e268bfef2b2255b2273af3473367b5119fe9ce965ea017eebb8341ffb0563b0528c394812b4bad6f8cbf3949f7e833b6c093f4f9f56cd132b5924eb85a7a56638650e7f1738e26cdb9afd70ed730b6a5ce1f0ee7aa312120f833dd819a0c50bb496b0e5079e7213b72bc59f693505f291a46c9602065b41d4e8482b913f9d65ea9b304e77e4730dd5f834faaa9854eab7845cfc62d9bad6a666f8ebd6839668701e694819869b8f0ed6847781', 16)


def signe(donnees):
    taille = (TEST_N.bit_length() + 7) // 8
    info = bytes.fromhex('3031300d060960864801650304020105000420') + hashlib.sha256(donnees).digest()
    bloc = b'\x00\x01' + b'\xff' * (taille - len(info) - 3) + b'\x00' + info
    return pow(int.from_bytes(bloc, 'big'), TEST_D, TEST_N).to_bytes(taille, 'big')


def enveloppe(manifeste, signature=None):
    brut = json.dumps(manifeste, separators=(',', ':')).encode()
    sig = signature if signature is not None else signe(brut)
    return json.dumps({'contenu': base64.b64encode(brut).decode(), 'signature': base64.b64encode(sig).decode()}).encode()


def archive(fichiers, version='1.0.14'):
    flux = io.BytesIO()
    with zipfile.ZipFile(flux, 'w') as z:
        for nom, contenu in fichiers.items(): z.writestr(nom, contenu)
    data = flux.getvalue()
    return {'version': version, 'fichier': 'PhantomStation-' + version + '.zip', 'taille': len(data), 'sha256': hashlib.sha256(data).hexdigest()}, data


class GitHubUpdateTest(unittest.TestCase):
    def test_adresses_github_seulement(self):
        self.assertEqual(updates.MANIFEST_URL, 'https://raw.githubusercontent.com/NovalysDev/PhantomStation/main/mises-a-jour/manifest.json')
        self.assertTrue(updates.RELEASE_BASE.startswith('https://github.com/NovalysDev/PhantomStation/releases/download/'))
        source = Path(updates.__file__).read_text(encoding='utf-8')
        self.assertNotIn('gears', source.lower())

    def test_manifeste_signe_annonce_une_version_plus_recente(self):
        manifeste, _ = archive({'lanceur.py': b'x'})
        with mock.patch.object(updates, 'PUBLIC_N', TEST_N), mock.patch.object(updates, 'local_version', return_value=(1, 0, 13)), \
             mock.patch.object(updates, 'fetch', return_value=enveloppe(manifeste)) as lecture:
            self.assertEqual(updates.check_update(), manifeste)
        self.assertEqual(lecture.call_args[0][0], updates.MANIFEST_URL)
        with mock.patch.object(updates, 'PUBLIC_N', TEST_N), mock.patch.object(updates, 'local_version', return_value=(1, 0, 14)), \
             mock.patch.object(updates, 'fetch', return_value=enveloppe(manifeste)):
            self.assertIsNone(updates.check_update())

    def test_signature_fausse_ou_autre_cle_refusee(self):
        manifeste, _ = archive({'lanceur.py': b'x'})
        brut = json.dumps(dict(manifeste, taille=manifeste['taille'] + 1), separators=(',', ':')).encode()
        for env, cle in ((enveloppe(manifeste, signe(brut)), TEST_N), (enveloppe(manifeste), updates.PUBLIC_N)):
            with self.subTest(cle=cle == TEST_N), mock.patch.object(updates, 'PUBLIC_N', cle), \
                 mock.patch.object(updates, 'local_version', return_value=(1, 0, 13)), mock.patch.object(updates, 'fetch', return_value=env):
                with self.assertRaises(updates.UpdateError): updates.check_update()

    def test_archive_lue_sur_la_version_github(self):
        manifeste, data = archive({'lanceur.py': b'x'})
        with mock.patch.object(updates, 'fetch', return_value=data) as lecture:
            self.assertEqual(updates.download_update(manifeste), data)
        self.assertEqual(lecture.call_args[0][0], 'https://github.com/NovalysDev/PhantomStation/releases/download/v1.0.14/PhantomStation-1.0.14.zip')

    def test_redirections_limitees_aux_hotes_github(self):
        r = updates.GitHubRedirect(); req = urllib.request.Request(updates.RELEASE_BASE + 'v1.0.14/PhantomStation-1.0.14.zip')
        for cible, accepte in (('https://release-assets.githubusercontent.com/x', True), ('https://objects.githubusercontent.com/x', True),
                               ('http://objects.githubusercontent.com/x', False), ('https://exemple.invalid/x', False),
                               ('https://gears.novalysdev.fr/x', False)):
            with self.subTest(cible=cible):
                self.assertEqual(r.redirect_request(req, None, 302, 'Found', {}, cible) is not None, accepte)

    def test_sons_de_demarrage_acceptes(self):
        names = ('son-demarrage.wav', 'son-demarrage-ps2.wav', 'son-demarrage-nes.wav',
                 'son-demarrage-snes.wav', 'son-demarrage-n64.wav', 'son-demarrage-dreamcast.wav',
                 'son-erreur-ps2.wav')
        for name in names:
            self.assertTrue(updates.allowed('assets/' + name))
            self.assertTrue(updates.allowed('outils/sons-demarrage/' + name))
        self.assertFalse(updates.allowed('assets/son-personnel.wav'))

    def test_moteurs_installes_mais_pas_python_ni_outils_de_compilation(self):
        moteurs = {'test-local/dreamcast-research/dcrecomp/src/recompiler/sh4_cpu.c': b'nouveau',
                   'test-local/dreamcast-research/dcrecomp/tools/static_recompile.py': b'nouveau',
                   'erreurs_connues.py': b'nouveau', 'erreurs-connues.json': b'{}', 'assets/logo-n64.png': b'png'}
        manifeste, data = archive(moteurs)
        with tempfile.TemporaryDirectory() as dossier:
            updates.install_update(manifeste, data, dossier)
            for nom, contenu in moteurs.items(): self.assertEqual((Path(dossier) / nom).read_bytes(), contenu)
            self.assertEqual(json.loads((Path(dossier) / 'phantom_version.json').read_text())['version'], '1.0.14')
        for interdit in ('toolchain/bin/clang.exe', 'runtime-python/python.exe', 'phantom_version.json', 'outils/__pycache__/a.pyc',
                         'sauvegardes/jeu.mcd', 'assets/image-personnelle.png', 'test-local/../x.py'):
            self.assertFalse(updates.allowed(interdit), interdit)
            with self.subTest(interdit=interdit), tempfile.TemporaryDirectory() as dossier:
                (Path(dossier) / 'lanceur.py').write_bytes(b'ancien')
                manifeste, data = archive({'lanceur.py': b'nouveau', interdit: b'mauvais'})
                with self.assertRaises(updates.UpdateError): updates.install_update(manifeste, data, dossier)
                self.assertEqual((Path(dossier) / 'lanceur.py').read_bytes(), b'ancien')


if __name__ == '__main__':
    unittest.main()
