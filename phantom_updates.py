"""Mises à jour signées ; les données personnelles sont exclues.

Depuis la 1.0.13 elles passent par GitHub : le manifeste signé est dans le dépôt
(mises-a-jour/manifest.json, branche main) et l'archive est jointe à la version publiée.
Une version installée n'accepte que les fichiers du programme listés ci-dessous."""
import base64, ctypes, hashlib, hmac, io, json, os, re, shutil, socket, ssl, stat, subprocess, sys, tempfile, urllib.error, urllib.parse, urllib.request, uuid, zipfile
from pathlib import Path, PurePosixPath

BASE = Path(__file__).resolve().parent
VERSION_FILE = BASE / 'phantom_version.json'
MANIFEST_URL = 'https://raw.githubusercontent.com/NovalysDev/PhantomStation/main/mises-a-jour/manifest.json'
RELEASE_BASE = 'https://github.com/NovalysDev/PhantomStation/releases/download/'
# Hôtes vers lesquels GitHub renvoie le téléchargement d'une pièce jointe ; rien d'autre n'est suivi.
REDIRECT_HOSTS = frozenset({'github.com', 'objects.githubusercontent.com', 'release-assets.githubusercontent.com'})
PUBLIC_N = int('ae66af8b502c5b93b74df3fde11f57c649840a540e39384997ce27c7be5b06188c639618261082ee231dd11b21ceea8244c980bb3e3c54404d871782e7cfee7d610cf5cff2e5972c85824cec8d1ab64cbfdfd8cf52a3a09634e26d79236cc8cd48ac930ab49bb1e0c857b421e13674dfa6d633013e870bbe3e8a7b95c1d2c5691affe47eaa83cc4016853c4af51bb7836d2cc1b40440aa9e22dac95db4575e673ff92defde733b65d040d7caf7c60348bfb0d3163cfef8ce4681aecafd98b34dc1301b941c9d02894b9da593813b38da7720b9e4eefa0de35c46a19207ac420bd82de4d579bffd7bccd048364e19ab5d4f80a24be29a707b8a7c825ad0a809505c4df9cd92b1ad0ecb0b53082adcb8c4f153f6dacfaf7c30e97cf4320dd1842adbea12292144f08d6b53910d392f8eeb24ae3e32c29ec81294d46884bbbf412bc3bda8901b201498d432555180fd39c8b6d6ed42f94bba084345668b54a71a4612281e5cde92201f19f2f308179e315fbe0690e10db31779eaadcb5f04f69094924b5a234583a93c5b7fc795303d85b63fd97f09b20e998e7cda97b1e3588b5a932fab6084e99600c3c76a778c968642553c79809708ae4384126fa3394463b49a58e79bb1dbf7135fdb72718c12ccf7a81711e55b820164bd6159c466dad210673715e6938f147a98fdaaab55f37e8948bb89a9a66b40c210c55cb44ea9d84f', 16)
MAX_ARCHIVE = 400 * 1024 * 1024
MAX_EXTRACTED = 1500 * 1024 * 1024
MAX_ENTRIES = 30000
ROOT_FILES = frozenset('''lanceur.py phantom_startup_sound.py bibliotheque.py gestion_jeux.py cartes_memoire.py detection_doublons.py emballer.py diagnostic_jeu.py phantom_report_hotkey.py phantom_dc_autolearn.py phantom_ui.py phantom_intro.py phantom_library_ui.py phantom_report_ui.py rapport_erreur.py phantom_window_icon.py phantom_updates.py phantom_update_ui.py phantom_portable.py phantom_compiler_game.py phantom_embedded_game.cs phantom_n64_rom.py phantom_dreamcast.py phantom_dreamcast_launcher.cs phantom_dreamcast_vmu.cs phantom_nintendo.py phantom_nintendo_launcher.cs phantom_goldeneye_profile.cs phantom_ps2.py phantom_ps2_launcher.cs phantom_ps2_settings.cs ps2-source-manifest.txt sbi_support.py unique_launcher.cs unique_stub.exe phantom_compiler.cs PhantomStation.exe phantom_cheat_search_runtime.hpp phantom_cheat_search.hpp phantom_codes.hpp phantom_controller_auto.hpp phantom_sbi_support.hpp LISEZ-MOI.md installer_bios.py installer_bios_display.py installer_build_progress.py installer_cheat_search.py installer_codes.py installer_controller_auto.py installer_controller_database.py installer_disc_hotkey.py installer_disc_menu.py installer_easy_settings.py installer_fps.py installer_intro.py installer_menu_keyboard.py installer_play_button.py installer_save_directory.py installer_sbi_display.py installer_theme.py installer_window_icon.py'''.split())
EXTRA_FILES = frozenset({'psxrecomp/tools/new_project_layout/setup_project.ps1'} | {
    'assets/' + name for name in '''logo-dreamcast.png logo-n64.png logo-nes.png logo-ps2.png logo-snes.png silence-nintendo.wav son-demarrage.wav son-demarrage-ps2.wav son-demarrage-nes.wav son-demarrage-snes.wav son-demarrage-n64.wav son-demarrage-dreamcast.wav son-erreur-ps2.wav SOURCE-son-demarrage-ps2.txt SOURCE-son-erreur-ps2.txt codes-fr.json codes-libretro-fr.json gamecontrollerdb.txt LICENSE-CHTDB.txt LICENSE-LIBRETRO.txt LICENSE-SDL-GameControllerDB.txt phantom-startup.png phantomstation-symboles.png phantomstation.ico phantomstation.png playstation-logo.png playstation-logo.svg sbi-index.json carte-ps2-vierge.ps2 LICENSE-mymc-py.txt NOTICE-mymc-py.txt LICENSE-SDL2.txt LICENSE-wgpu-MIT.txt LICENSE-wgpu-APACHE.txt'''.split()
})
try:
    PS2_ENGINE_FILES = frozenset('ps2-native-recomp/' + line for line in
        (BASE / 'ps2-source-manifest.txt').read_text(encoding='utf-8-sig').splitlines()
        if line and not line.startswith('.') and '..' not in PurePosixPath(line).parts)
except OSError:
    PS2_ENGINE_FILES = frozenset()

# Moteurs et outils du programme : tout fichier sous ces dossiers peut être remplacé.
# runtime-python/ et toolchain/ n'en font pas partie (trop gros, en service pendant la mise à jour).
ENGINE_DIRS = ('test-local/dreamcast-research/', 'psxrecomp/', 'n64-recomp-lab/', 'n64-engine/', 'nintendo-recomp/',
               'ps2-native-recomp/', 'bios-personnalise/', 'vendor/', 'licenses/', 'outils/')
ROOT_SUFFIXES = ('.py', '.cs', '.hpp', '.h', '.md', '.txt', '.json', '.exe')

class UpdateError(Exception): pass

def parse_version(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,3})\.(?:0|[1-9][0-9]{0,3})\.(?:0|[1-9][0-9]{0,3})', value):
        raise UpdateError('Numéro de version invalide.')
    return tuple(map(int, value.split('.')))

def local_version():
    try: return parse_version(json.loads(VERSION_FILE.read_text(encoding='utf-8-sig'))['version'])
    except (OSError, KeyError, TypeError, ValueError, UpdateError): return (1, 0, 0)

def verify_signature(data, signature):
    size = (PUBLIC_N.bit_length() + 7) // 8
    if len(signature) != size or int.from_bytes(signature, 'big') >= PUBLIC_N: return False
    actual = pow(int.from_bytes(signature, 'big'), 65537, PUBLIC_N).to_bytes(size, 'big')
    digest_info = bytes.fromhex('3031300d060960864801650304020105000420') + hashlib.sha256(data).digest()
    expected = b'\x00\x01' + b'\xff' * (size - len(digest_info) - 3) + b'\x00' + digest_info
    return hmac.compare_digest(actual, expected)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None

class GitHubRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 5
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if target.scheme != 'https' or target.hostname not in REDIRECT_HOSTS: return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)

# Autorités de certification fournies avec le paquet, en plus de celles de Windows : un Windows
# fraîchement installé ne contient pas toujours celle de GitHub, et Python ne la télécharge pas.
CA_BUNDLES = (BASE / 'toolchain' / 'python' / 'Lib' / 'site-packages' / 'pip' / '_vendor' / 'certifi' / 'cacert.pem',)

def ssl_context():
    context = ssl.create_default_context()
    for bundle in CA_BUNDLES:
        if bundle.is_file():
            try: context.load_verify_locations(cafile=str(bundle))
            except (OSError, ssl.SSLError): pass
    return context

def reason(exc):
    """Cause lisible d'une recherche de mise à jour qui échoue."""
    cause = exc.reason if isinstance(exc, urllib.error.URLError) and not isinstance(exc, urllib.error.HTTPError) else exc
    if isinstance(exc, urllib.error.HTTPError): return 'le serveur répond ' + str(exc.code)
    if isinstance(cause, ssl.SSLCertVerificationError): return 'certificat du site refusé (' + str(cause.verify_message or cause) + ')'
    if isinstance(cause, ssl.SSLError): return 'connexion sécurisée impossible (' + str(cause) + ')'
    if isinstance(cause, (socket.timeout, TimeoutError)): return 'pas de réponse à temps'
    if isinstance(cause, socket.gaierror): return 'site introuvable (pas d’Internet ?)'
    if isinstance(cause, OSError): return 'connexion impossible (' + str(cause) + ')'
    return exc.__class__.__name__ + (' : ' + str(exc) if str(exc) else '')

def fetch(url, maximum, progress=None):
    request = urllib.request.Request(url, headers={'User-Agent': 'PhantomStation-Update/1', 'Accept': 'application/octet-stream'})
    with urllib.request.build_opener(GitHubRedirect(), urllib.request.HTTPSHandler(context=ssl_context())).open(request, timeout=20) as response:
        if urllib.parse.urlsplit(response.geturl()).hostname not in REDIRECT_HOSTS | {'raw.githubusercontent.com'}:
            raise UpdateError('Adresse de mise à jour inattendue.')
        chunks = []; received = 0
        while True:
            chunk = response.read(min(256 * 1024, maximum + 1 - received))
            if not chunk: break
            chunks.append(chunk); received += len(chunk)
            if received > maximum: raise UpdateError('La mise à jour dépasse la taille autorisée.')
            if progress is not None: progress(received)
    return b''.join(chunks)

# Personnes en ligne. Ce code reste dans ce fichier : les versions d'avant la 1.0.13
# refusaient toute mise à jour qui contenait un fichier qu'elles ne connaissaient pas.
ONLINE_URL = os.environ.get('PHANTOM_ONLINE_URL') or 'https://vps-0be6719e.vps.ovh.net/compteur.php'
ONLINE_FILE = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'PhantomStation' / 'compteur.json'

def _online_settings():
    try: value = json.loads(ONLINE_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError): value = None
    return value if isinstance(value, dict) else {}

def _save_online_settings(settings):
    ONLINE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = ONLINE_FILE.with_name(f'compteur-{os.getpid()}.tmp')
    try:
        temporary.write_text(json.dumps(settings), encoding='utf-8')
        os.replace(temporary, ONLINE_FILE)
    finally: temporary.unlink(missing_ok=True)

def online_counted():
    """Cette personne accepte-t-elle d'être comptée ? Oui, sauf choix contraire dans Paramètres."""
    return _online_settings().get('compter') is not False

def set_online_counted(counted):
    """Refuser efface aussi l'identifiant : revenir plus tard en tire un nouveau."""
    _save_online_settings({'compter': True} if counted else {'compter': False})

def online_identifier():
    """Nombre tiré au hasard une fois pour toutes ; il ne dit rien du PC ni de la personne."""
    settings = _online_settings()
    identifier = settings.get('id')
    if not isinstance(identifier, str) or not re.fullmatch(r'[0-9a-f]{32}', identifier):
        identifier = uuid.uuid4().hex
        _save_online_settings({**settings, 'id': identifier})
    return identifier

def online_count(leaving=False, timeout=8):
    """(personnes en ligne, installations comptées), ou None si le serveur ne répond pas.
    Une personne qui a refusé d'être comptée ne fait que lire."""
    try:
        data = None; headers = {'User-Agent': 'PhantomStation-Online/1', 'Accept': 'application/json'}
        if online_counted():
            body = {'id': online_identifier()}
            if leaving: body['fin'] = True
            data = json.dumps(body).encode('ascii'); headers['Content-Type'] = 'application/json'
        elif leaving: return None
        request = urllib.request.Request(ONLINE_URL, data=data, headers=headers)
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            answer = json.loads(response.read(1024))
        counts = answer['en_ligne'], answer['total']
        return counts if all(type(n) is int and 0 <= n < 10_000_000 for n in counts) else None
    except (OSError, ValueError, TypeError, KeyError): return None

def check_update():
    try:
        envelope = json.loads(fetch(MANIFEST_URL, 65536))
        content = base64.b64decode(envelope['contenu'], validate=True)
        signature = base64.b64decode(envelope['signature'], validate=True)
        if not verify_signature(content, signature): raise UpdateError('La signature de la mise à jour est invalide.')
        manifest = json.loads(content)
        version = parse_version(manifest['version'])
        if version <= local_version(): return None
        filename, digest, size = manifest['fichier'], manifest['sha256'], manifest['taille']
        if not isinstance(filename, str) or filename != 'PhantomStation-' + manifest['version'] + '.zip':
            raise UpdateError('Nom de fichier de mise à jour invalide.')
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest): raise UpdateError('Empreinte invalide.')
        if type(size) is not int or not 0 < size <= MAX_ARCHIVE: raise UpdateError('Taille invalide.')
        return manifest
    except UpdateError: raise
    except (OSError, ValueError, TypeError, KeyError) as exc: raise UpdateError('Impossible de vérifier les mises à jour : ' + reason(exc) + '.') from exc

def allowed(name):
    if not isinstance(name, str) or '\\' in name or '\x00' in name: return False
    p = PurePosixPath(name)
    if p.is_absolute() or name != p.as_posix() or any(x in ('', '.', '..') or ':' in x for x in p.parts): return False
    if name == 'phantom_version.json' or '__pycache__' in p.parts or '.git' in p.parts: return False
    if len(p.parts) == 1 and (name.endswith(ROOT_SUFFIXES) or name == 'LICENSE'): return True
    return name in ROOT_FILES or name in EXTRA_FILES or name in PS2_ENGINE_FILES or name.startswith(ENGINE_DIRS)

def download_update(manifest, progress=None):
    try: data = fetch(RELEASE_BASE + 'v' + manifest['version'] + '/' + manifest['fichier'], min(MAX_ARCHIVE, manifest['taille']), progress)
    except OSError as exc: raise UpdateError('Téléchargement impossible : ' + reason(exc) + '.') from exc
    if len(data) != manifest['taille'] or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), manifest['sha256']):
        raise UpdateError('Le téléchargement est incomplet ou son empreinte est incorrecte.')
    return data

def install_update(manifest, data, base=BASE):
    base = Path(base).resolve()
    parse_version(manifest['version'])
    if len(data) != manifest['taille'] or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), manifest['sha256']): raise UpdateError('Empreinte incorrecte.')
    changed = []
    temp = Path(tempfile.mkdtemp(prefix='.phantom-maj-', dir=base))
    preserve_backup = False
    try:
        staged = temp / 'nouveau'; backups = temp / 'precedent'
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                if not infos or len(infos) > MAX_ENTRIES: raise UpdateError('Contenu de mise à jour invalide.')
                names = set(); total = 0
                for info in infos:
                    name = info.filename; key = name.casefold()
                    if info.is_dir() or not allowed(name) or key in names or info.flag_bits & 1 or stat.S_ISLNK(info.external_attr >> 16): raise UpdateError('Fichier non autorisé dans la mise à jour.')
                    names.add(key); total += info.file_size
                    if total > MAX_EXTRACTED: raise UpdateError('La mise à jour est trop volumineuse.')
                    target = staged.joinpath(*PurePosixPath(name).parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as source, target.open('xb') as out: shutil.copyfileobj(source, out, 1024 * 1024)
            (staged / 'phantom_version.json').write_text(json.dumps({'version': manifest['version']}), encoding='utf-8')
            for name in [info.filename for info in infos] + ['phantom_version.json']:
                parts = PurePosixPath(name).parts; dest = base.joinpath(*parts); parent = base
                for part in parts[:-1]:
                    parent = parent / part
                    if parent.is_symlink(): raise UpdateError('Dossier de mise à jour non sécurisé.')
                    parent.mkdir(exist_ok=True)
                if dest.is_symlink() or (dest.exists() and not dest.is_file()): raise UpdateError('Fichier du programme non remplaçable.')
                existed = dest.is_file()
                if existed:
                    backup = backups.joinpath(*parts); backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dest, backup)
                os.replace(staged.joinpath(*parts), dest)
                changed.append((dest, backups.joinpath(*parts) if existed else None))
        except Exception as exc:
            errors = []
            for dest, backup in reversed(changed):
                try:
                    if backup is None: dest.unlink(missing_ok=True)
                    else: os.replace(backup, dest)
                except OSError: errors.append(str(dest))
            if errors:
                preserve_backup = True
                raise UpdateError('Restauration incomplète. Fichiers précédents conservés dans : ' + str(backups)) from exc
            if isinstance(exc, UpdateError): raise
            raise UpdateError('Installation impossible ; les fichiers précédents ont été restaurés.') from exc
    finally:
        if not preserve_backup:
            shutil.rmtree(temp, ignore_errors=True)


def _remove_deferred_files(folder):
    """Remove only the files created for this deferred update."""
    folder = Path(folder)
    for name in ('manifest.json', 'archive.zip'):
        try:
            (folder / name).unlink(missing_ok=True)
        except OSError:
            pass
    try:
        folder.rmdir()
    except OSError:
        pass


def _wait_for_parent(pid, timeout_ms=120000):
    """Wait until the running launcher releases its executable on Windows."""
    if os.name != 'nt':
        raise UpdateError('Le redémarrage différé nécessite Windows.')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.WaitForSingleObject.restype = ctypes.c_uint32
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # The parent has already exited.
            return
        raise ctypes.WinError(error)
    try:
        result = kernel.WaitForSingleObject(handle, timeout_ms)
        if result != 0:  # WAIT_OBJECT_0
            raise UpdateError('La fermeture du compilateur a pris trop de temps.')
    finally:
        kernel.CloseHandle(handle)


def apply_deferred_update(base, folder, parent_pid):
    """Apply a verified download after the launcher exits, then reopen it."""
    base, folder = Path(base).resolve(), Path(folder).resolve()
    try:
        _wait_for_parent(int(parent_pid))
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
        data = (folder / 'archive.zip').read_bytes()
        install_update(manifest, data, base)
        subprocess.Popen([str(base / 'PhantomStation.exe')], cwd=str(base), close_fds=True)
    finally:
        _remove_deferred_files(folder)


def defer_update(manifest, data, base=BASE, parent_pid=None, python=None):
    """Prepare an update and start a helper which waits for this process."""
    base = Path(base).resolve()
    if len(data) != manifest['taille'] or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), manifest['sha256']):
        raise UpdateError('Empreinte incorrecte.')
    folder = Path(tempfile.mkdtemp(prefix='phantom-update-'))
    try:
        (folder / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        (folder / 'archive.zip').write_bytes(data)
        code = (
            "import ctypes,sys;from pathlib import Path;"
            "sys.path.insert(0,sys.argv[1]);import phantom_updates as u;"
            "u.run_deferred_update(sys.argv[1],sys.argv[2],int(sys.argv[3]))"
        )
        return subprocess.Popen([str(python or sys.executable), '-c', code, str(base), str(folder),
                                 str(parent_pid if parent_pid is not None else os.getpid())],
                                cwd=str(base), close_fds=True,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except Exception:
        _remove_deferred_files(folder)
        raise


def run_deferred_update(base, folder, parent_pid):
    try:
        apply_deferred_update(base, folder, parent_pid)
    except Exception as exc:
        message = 'La mise à jour n’a pas pu être installée. Rouvre PhantomStation.\n\n' + str(exc)
        if os.name == 'nt':
            ctypes.windll.user32.MessageBoxW(None, message, 'PhantomStation — mise à jour', 0x10)
        else:
            raise
