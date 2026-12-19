"""Prepare Dreamcast learning candidates without changing a running game.

A candidate is tried on the next launch and kept after it has been used.
Launching a game does not prove that a missing boss or scene now works.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile
from contextlib import contextmanager

import bibliotheque

BASE = Path(__file__).resolve().parent
LAB = BASE / 'test-local/dreamcast-research'

# Une seule passe ne suffit pas : mesuree sur Jet Set Radio le 01/12/2026, chaque
# passe d'apprentissage revele une nouvelle fenetre de RAM (0x8C220F54, puis
# 0x8C2854F2, puis 0x8C28C864...). Le build s'arrete de lui-meme des qu'une
# passe ne decouvre plus rien, donc ce nombre est un plafond, pas un cout.
CANDIDATE_LEARNING_ROUNDS = '4'


def _local():
    return Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'PhantomStation'


def _identity(game):
    ident = str(game.get('id', ''))
    if game.get('platform') != 'DC' or not re.fullmatch(r'[0-9a-f]{32}', ident):
        raise ValueError('Jeu Dreamcast invalide.')
    return ident


def _paths(game):
    ident = _identity(game)
    local = _local()
    cache = local / 'Jeux' / ident
    state = local / 'Apprentissage-candidats' / ident
    return cache, state


def _sha(path):
    with Path(path).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def _boot_id(boot):
    with Path(boot).open('rb') as source:
        return hashlib.file_digest(source, 'sha1').hexdigest()


def _learn_module():
    if str(LAB) not in sys.path: sys.path.insert(0, str(LAB))
    import apprentissage
    return apprentissage


def _baseline(cache):
    original = cache / 'dreamcast.exe'
    original_hash = _sha(original)
    marker, fixed = cache / 'dreamcast-correction.sha256', cache / 'dreamcast-correction.exe'
    if not marker.exists(): return original_hash, original_hash
    if marker.is_symlink() or marker.stat().st_size > 256: raise ValueError('Correction existante invalide.')
    lines = marker.read_text(encoding='ascii').splitlines()
    if len(lines) != 2 or any(not re.fullmatch(r'[0-9a-f]{64}', x) for x in lines):
        raise ValueError('Correction existante invalide.')
    if lines[0] != original_hash: return original_hash, original_hash
    if not fixed.is_file() or fixed.is_symlink() or _sha(fixed) != lines[1]:
        raise ValueError('Correction existante endommagée.')
    return original_hash, lines[1]


def _status(game, state, detail=''):
    try:
        folder = _local() / 'Apprentissage-etat'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (_identity(game) + '.json')
        tmp = folder / (path.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            tmp.write_text(json.dumps({'etat': state, 'detail': detail}, ensure_ascii=False), encoding='utf-8')
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


@contextmanager
def _lock(game):
    import msvcrt
    folder = _local() / 'Apprentissage-etat'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (_identity(game) + '.lock')
    with path.open('a+b') as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def _delta(before, after):
    old_main = before.main
    old_blocks = {b['file']: b for b in before.blocks}
    items = [('principal', a) for a in sorted(after.main - old_main)]
    for b in after.blocks:
        old = old_blocks.get(b['file'])
        previous = old['targets'] if old and old['data'] == b['data'] else set()
        items.extend((b['file'], t) for t in sorted(b['targets'] - previous))
    fingerprint = hashlib.sha256(json.dumps(items, separators=(',', ':')).encode('ascii')).hexdigest()
    return items, fingerprint


def _snapshot_profile(learned, destination):
    destination.mkdir(parents=True, exist_ok=False)
    learned.root = destination
    learned.save()


def _proof_files(folder):
    """Only complete, replayed WinCE proofs referenced by this profile."""
    profile=folder/'profil.json'
    if not profile.is_file(): return []
    data=json.loads(profile.read_text(encoding='utf-8'))
    if not isinstance(data,dict): raise ValueError('Profil d’apprentissage invalide.')
    _learn_module()
    import wince_loaded_modules as wince
    refs=data.get('wince_proofs',[])
    if (not isinstance(refs,list) or len(refs)>wince.MAX_PROOFS or
            any(not isinstance(x,str) or not re.fullmatch(r'[0-9a-f]{64}',x) for x in refs)):
        raise ValueError('Provenance Windows CE invalide.')
    # Check before replay: even a correctly named file must stay in this root.
    for item in folder.iterdir():
        if item.name.startswith(('wince-proof-','wince-chunk-')) and (
                item.is_symlink() or not item.is_file() or getattr(item.lstat(),'st_file_attributes',0)&0x400):
            raise ValueError('Fichier de provenance Windows CE invalide.')
    valid=wince.load_proofs(folder,refs)
    if set(valid)!=set(refs): raise ValueError('Preuve Windows CE incomplète ou modifiée.')
    return [path for path,_name in wince.proof_files(folder,refs)]


def _check_snapshot(folder, *, validate_proofs=True):
    if not folder.is_dir() or folder.is_symlink() or getattr(folder.lstat(), 'st_file_attributes', 0) & 0x400:
        raise ValueError('Dossier du moteur d’essai invalide.')
    for item in folder.iterdir():
        if (item.is_symlink() or not item.is_file() or getattr(item.lstat(), 'st_file_attributes', 0) & 0x400 or
            not (item.name in ('profil.json', 'metadata.json') or re.fullmatch(r'bloc-[0-9a-f]{12}\.bin', item.name)
                 or re.fullmatch(r'wince-(?:proof-[0-9a-f]{64}\.json|chunk-[0-9a-f]{64}\.bin)',item.name))):
            raise ValueError('Contenu inattendu dans le dossier d’apprentissage.')
    if validate_proofs:
        expected={path.name for path in _proof_files(folder)}
        actual={p.name for p in folder.iterdir() if p.name.startswith(('wince-proof-','wince-chunk-'))}
        if actual!=expected: raise ValueError('Provenance Windows CE non référencée.')


def _copy_learning_files(source, destination):
    dependencies=_proof_files(source)
    files=[p for p in source.iterdir() if p.name=='profil.json' or re.fullmatch(r'bloc-[0-9a-f]{12}\.bin',p.name)]
    for item in files+dependencies:
        if item.is_symlink() or not item.is_file() or getattr(item.lstat(),'st_file_attributes',0)&0x400:
            raise ValueError('Bloc d’apprentissage invalide.')
        shutil.copy2(item,destination/item.name)


def _snapshot_digest(folder):
    digest = hashlib.sha256()
    for item in sorted(folder.iterdir(), key=lambda p: p.name):
        if item.name == 'metadata.json': continue
        digest.update(item.name.encode('ascii') + b'\0')
        digest.update(bytes.fromhex(_sha(item)))
    return digest.hexdigest()


def _remove_snapshot(folder):
    parent = (_local() / 'Apprentissage-candidats').resolve(strict=True)
    resolved = folder.resolve(strict=True)
    if resolved.parent != parent or not re.fullmatch(r'[0-9a-f]{32}', resolved.name):
        raise ValueError('Suppression du candidat refusée.')
    _check_snapshot(resolved,validate_proofs=False)
    for item in resolved.iterdir(): item.unlink()
    resolved.rmdir()


def candidate(game):
    """Return verified candidate metadata, or None when no trial is ready."""
    cache, state = _paths(game)
    marker, exe = cache / 'dreamcast-candidat.sha256', cache / 'dreamcast-candidat.exe'
    if not marker.is_file() or not exe.is_file() or not state.is_dir(): return None
    if marker.is_symlink() or exe.is_symlink() or marker.stat().st_size > 256: return None
    _check_snapshot(state)
    data = json.loads((state / 'metadata.json').read_text(encoding='utf-8'))
    if data.get('id') != _identity(game) or data.get('version') != 1: return None
    if _snapshot_digest(state) != data.get('profil'): return None
    lines = marker.read_text(encoding='ascii').splitlines()
    if len(lines) != 3 or lines != [data.get('original'), data.get('base'), data.get('candidat')]: return None
    original, base = _baseline(cache)
    if (original, base, _sha(exe)) != tuple(lines): return None
    if _boot_id(cache / '1ST_READ.BIN') != data.get('disque'): return None
    return data


def _rejected(game):
    path = _local() / 'Apprentissage-etat' / (_identity(game) + '-refuse.json')
    try: return json.loads(path.read_text(encoding='utf-8')).get('empreinte')
    except (OSError, ValueError, AttributeError): return None


def _archive_siblings(learned, disc):
    """Programmes du disque rangés avec un programme déjà appris (archive AFS) :
    les autres boss ou niveaux chargés à la même adresse. 0 si illisible."""
    if str(LAB) not in sys.path: sys.path.insert(0, str(LAB))
    try:
        import build_pal_prototype
    except (ImportError, OSError):
        return 0
    return build_pal_prototype.archive_siblings(learned, disc, log=lambda _: None)


def _moteur_actuel():
    """Empreinte du moteur que le compilateur construirait aujourd'hui."""
    if str(LAB) not in sys.path: sys.path.insert(0, str(LAB))
    try:
        import build_pal_prototype
        return build_pal_prototype.moteur_empreinte()
    except (ImportError, OSError):
        return None


def _moteur_du_jeu(game, cache):
    """Empreinte du moteur que ce jeu utilise : celui de la correction gardée,
    sinon celui rangé dans le jeu compilé ; None pour un jeu plus ancien."""
    try:
        original, base = _baseline(cache)
        marque = cache / 'dreamcast-correction.moteur'
        if base != original and marque.is_file() and not marque.is_symlink():
            return marque.read_text(encoding='ascii').strip() or None
    except (OSError, ValueError):
        pass
    try:
        with zipfile.ZipFile(game['path']) as z:
            return z.read('moteur.txt').decode('ascii').strip() or None
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None


def _reprendre_apprentissage(learn, game, source, boot_id):
    """L'apprentissage rangé dans le jeu compilé est remis en place s'il manque
    sur ce PC (copie du jeu sur un autre PC)."""
    try:
        actuel = learn.Learned(source)
        if learn.fusionner_paquet(actuel, Path(game['path']), boot_id): actuel.save()
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        pass


def _mises_a_jour_moteur_auto():
    """Reconstruire un jeu après une partie pour la seule mise à jour du moteur ?
    Non par défaut ; clé « mises_a_jour_moteur_auto » de compilateur.json."""
    try:
        reglages = json.loads((_local() / 'compilateur.json').read_text(encoding='utf-8'))
        return reglages.get('mises_a_jour_moteur_auto') is True
    except (OSError, ValueError, AttributeError):
        return False


def prepare(game, builder=None, smoke=None, siblings=None):
    """Build an isolated candidate; never replace the player's current engine."""
    cache, state = _paths(game)
    with _lock(game) as acquired:
        if not acquired: return False
        if bibliotheque.game_running(game):
            _status(game, 'attente', 'Le jeu est ouvert ; réessai à sa fermeture.')
            return False
        if candidate(game) is not None:
            _status(game, 'pret', 'Version d’essai prête pour la prochaine partie.')
            return False
        if state.exists() or (cache / 'dreamcast-candidat.exe').exists() or (cache / 'dreamcast-candidat.sha256').exists():
            raise ValueError('Un ancien candidat incomplet doit être vérifié.')
        boot, disc = cache / '1ST_READ.BIN', cache / 'disque.chd'
        if not boot.is_file() or not disc.is_file(): return False
        boot_id = _boot_id(boot)
        source = _local() / 'Dreamcast-apprentissage' / boot_id
        learn = _learn_module()
        from wince_boot import split_boot
        boot_code=split_boot(boot.read_bytes()).code
        if game.get('path'): _reprendre_apprentissage(learn, game, source, boot_id)
        before, merged = learn.Learned(source), learn.Learned(source)
        for session in sorted(source.glob('partie-*')):
            if session.is_dir() and not session.is_symlink():
                merged.merge_run(session, 0x8c010000 + len(boot_code),boot_code=boot_code)
        # Un programme appris en jouant (un boss) amène ses voisins de la même
        # archive du disque : ils sont préparés ensemble, sans attendre de les
        # avoir tous atteints, une partie à chaque fois.
        (siblings or _archive_siblings)(merged, disc)
        if bibliotheque.game_running(game):
            _status(game, 'attente', 'Le jeu est ouvert ; réessai à sa fermeture.')
            return False
        entries, fingerprint = _delta(before, merged)
        # Les corrections du compilateur arrivent aussi dans les jeux déjà
        # compilés : un moteur plus ancien que celui du compilateur est
        # reconstruit en version d'essai, même sans rien de nouveau appris.
        moteur = _moteur_actuel() if game.get('path') else None
        mise_a_jour = moteur is not None and _moteur_du_jeu(game, cache) != moteur
        # Une simple mise à jour du moteur (rien de nouveau appris) n'est plus
        # reconstruite après chaque partie : pendant les corrections du moteur,
        # chaque jeu lancé se recompilait. Elle se fera à la recompilation
        # voulue, une fois les corrections validées (réglage
        # « mises_a_jour_moteur_auto » de compilateur.json pour la rétablir).
        if mise_a_jour and not entries and not _mises_a_jour_moteur_auto():
            _status(game, 'aucun', 'Moteur plus récent disponible : il sera appliqué à la prochaine recompilation du jeu.')
            return False
        if mise_a_jour:
            fingerprint = hashlib.sha256((fingerprint + moteur).encode('ascii')).hexdigest()
        if (not entries and not mise_a_jour) or fingerprint == _rejected(game):
            _status(game, 'aucun', 'Aucune nouvelle fonction à préparer.')
            return False
        original_hash, base_hash = _baseline(cache)
        _status(game, 'preparation', 'Mise à jour du moteur : une version d’essai est en cours de compilation.'
                if mise_a_jour and not entries else 'Une version d’essai est en cours de compilation.')
        scratch_parent = _local() / 'Apprentissage-temp'
        scratch_parent.mkdir(parents=True, exist_ok=True)
        if scratch_parent.is_symlink() or getattr(scratch_parent.lstat(), 'st_file_attributes', 0) & 0x400:
            raise ValueError('Dossier temporaire invalide.')
        scratch_root = scratch_parent.resolve(strict=True)
        folder = Path(tempfile.mkdtemp(prefix='jeu-' + _identity(game) + '-', dir=scratch_root)).resolve(strict=True)
        if folder.parent != scratch_root: raise ValueError('Dossier temporaire hors emplacement.')
        previous_local = os.environ.get('LOCALAPPDATA')
        previous_rounds = os.environ.get('PHANTOM_DC_LEARN_ROUNDS')
        previous_strict = os.environ.get('PHANTOM_DC_STRICT_LEARN')
        previous_keep = os.environ.get('PHANTOM_DC_KEEP_WORK')
        pending = cache / ('candidat-' + uuid.uuid4().hex + '.tmp')
        pending_marker = cache / ('candidat-' + uuid.uuid4().hex + '.sha.tmp')
        stage = state.with_name(state.name + '-' + uuid.uuid4().hex + '.part')
        published_state = published_exe = published_marker = False
        try:
            sandbox_local = folder / 'local'
            _snapshot_profile(merged, sandbox_local / 'PhantomStation/Dreamcast-apprentissage' / boot_id)
            os.environ['LOCALAPPDATA'] = str(sandbox_local)
            os.environ['PHANTOM_DC_LEARN_ROUNDS'] = previous_rounds or CANDIDATE_LEARNING_ROUNDS
            os.environ['PHANTOM_DC_STRICT_LEARN'] = '1'
            os.environ['PHANTOM_DC_KEEP_WORK'] = str(folder / 'travail')
            if builder is None:
                import build_pal_prototype
                from phantom_portable import build_dreamcast_safely
                # Dossier à parenthèses (« …(1) ») : même chemin sûr qu'à la compilation.
                builder = lambda image, sortie, log: build_dreamcast_safely(build_pal_prototype, image, sortie, BASE, log=log)
            result = builder(disc, folder / 'resultat', log=lambda _: None)
            binary = result / 'Crazy Taxi - prototype.exe'
            if not binary.is_file(): raise ValueError('Moteur d’essai manquant.')
            table = (folder / 'travail/game/src/game/learned_table.c').read_text(encoding='utf-8')
            dispatch = (folder / 'travail/game/src/game/dispatch_table.c').read_text(encoding='utf-8')
            for owner, addr in entries:
                marker = f'0x{addr:08X}u'
                if owner == 'principal':
                    if marker not in dispatch: raise ValueError('Une entrée du programme principal manque.')
                else:
                    key = owner[5:-4]
                    if f'{marker}, L{key}_func_{addr:08X}' not in table:
                        raise ValueError('Une fonction découverte manque dans le moteur d’essai.')
            if smoke is None:
                smoke_dir = folder / 'verification'
                learn.learning_run(binary, boot, disc, smoke_dir, seconds=75)
                log = (smoke_dir / 'journal.log').read_text(encoding='utf-8', errors='replace')
                # Un jeu qui se bloque plus loin (écran noir) est fermé par la
                # garde de l'essai (« fermeture forcee ») : il a bien démarré, et
                # c'est ce blocage que l'apprentissage doit réparer (102 Dalmatiens,
                # 27/11/2026). Il faut seulement qu'il ait affiché ses images.
                fermeture = '[PLATFORM] SDL2 shutdown' in log or '[TEST] fermeture forcee' in log
                if '[FRAME] 120 rendered' not in log or not fermeture:
                    # Un essai qui ne demarre pas reste instructif : ce qu'il a
                    # appris est garde, sinon chaque tentative repart du meme
                    # point et le jeu ne progresse jamais (Jet Set Radio,
                    # 01/12/2026 : une fenetre de RAM par passe).
                    _garder_appris(sandbox_local / 'PhantomStation/Dreamcast-apprentissage' / boot_id,
                                   boot_id, game, previous_local)
                    raise ValueError('Le moteur d’essai n’a pas passé la vérification de démarrage.')
            else:
                smoke(binary, boot, disc)
            if _baseline(cache) != (original_hash, base_hash): raise ValueError('Le moteur de départ a changé.')
            if _boot_id(boot) != boot_id: raise ValueError('Le disque a changé.')
            candidate_hash = _sha(binary)
            snapshot = sandbox_local / 'PhantomStation/Dreamcast-apprentissage' / boot_id
            state.parent.mkdir(parents=True, exist_ok=True)
            stage.mkdir(exist_ok=False)
            _copy_learning_files(snapshot,stage)
            metadata = {'version': 1, 'id': _identity(game), 'disque': boot_id, 'original': original_hash,
                        'base': base_hash, 'candidat': candidate_hash, 'empreinte': fingerprint,
                        'profil': _snapshot_digest(stage), 'moteur': moteur or _moteur_actuel() or ''}
            (stage / 'metadata.json').write_text(json.dumps(metadata), encoding='utf-8')
            _check_snapshot(stage)
            with binary.open('rb') as src, pending.open('xb') as dst: shutil.copyfileobj(src, dst, 1024*1024)
            if _sha(pending) != candidate_hash: raise ValueError('Copie du candidat incomplète.')
            pending_marker.write_text('\n'.join((original_hash, base_hash, candidate_hash)) + '\n', encoding='ascii')
            # The marker is published last: no launcher can see an incomplete candidate.
            os.rename(stage, state); published_state = True
            os.rename(pending, cache / 'dreamcast-candidat.exe'); published_exe = True
            os.rename(pending_marker, cache / 'dreamcast-candidat.sha256'); published_marker = True
            if previous_local is None: os.environ.pop('LOCALAPPDATA', None)
            else: os.environ['LOCALAPPDATA'] = previous_local
            _status(game, 'pret', 'Version d’essai prête pour la prochaine partie.')
            return True
        except Exception:
            if previous_local is None: os.environ.pop('LOCALAPPDATA', None)
            else: os.environ['LOCALAPPDATA'] = previous_local
            if published_marker: (cache / 'dreamcast-candidat.sha256').unlink(missing_ok=True)
            if published_exe: (cache / 'dreamcast-candidat.exe').unlink(missing_ok=True)
            if published_state: _remove_snapshot(state)
            raise
        finally:
            for key, value in (('LOCALAPPDATA', previous_local), ('PHANTOM_DC_LEARN_ROUNDS', previous_rounds),
                               ('PHANTOM_DC_STRICT_LEARN', previous_strict), ('PHANTOM_DC_KEEP_WORK', previous_keep)):
                if value is None: os.environ.pop(key, None)
                else: os.environ[key] = value
            pending.unlink(missing_ok=True); pending_marker.unlink(missing_ok=True)
            # Only remove our newly created work directory after checking its resolved parent.
            if folder.exists():
                resolved = folder.resolve(strict=True)
                if resolved != folder or resolved.parent != scratch_root: raise ValueError('Nettoyage temporaire refusé.')
                shutil.rmtree(resolved)
            if stage.exists():
                _check_snapshot(stage,validate_proofs=False)
                for item in stage.iterdir(): item.unlink()
                stage.rmdir()


def _garder_appris(snapshot, boot_id, jeu, local_reel):
    """Fusionne dans la vraie memoire ce qu'un moteur d'essai rejete a appris.

    Le build d'essai tourne avec LOCALAPPDATA redirige vers un bac a sable ; sans
    cette fusion, tout ce qu'il a decouvert disparait avec le candidat refuse.
    """
    if not (snapshot / 'profil.json').is_file():
        return
    ancien = os.environ.get('LOCALAPPDATA')
    if local_reel is None:
        os.environ.pop('LOCALAPPDATA', None)
    else:
        os.environ['LOCALAPPDATA'] = str(local_reel)
    try:
        _merge_confirmed_profile(jeu, snapshot, boot_id)
    except (OSError, ValueError):
        pass                      # un profil en conflit ne doit pas masquer l'echec d'essai
    finally:
        if ancien is None:
            os.environ.pop('LOCALAPPDATA', None)
        else:
            os.environ['LOCALAPPDATA'] = ancien


def _merge_confirmed_profile(game, state, boot_id):
    """Merge the retained candidate, preserving later discoveries."""
    actual = _local() / 'Dreamcast-apprentissage' / boot_id
    actual.mkdir(parents=True, exist_ok=True)
    path = actual / 'profil.json'
    prior = path.read_bytes() if path.exists() else None
    old = json.loads(prior) if prior is not None else {'principal': [], 'blocs': []}
    incoming = json.loads((state / 'profil.json').read_text(encoding='utf-8'))
    # Copy only replayed dependencies before publishing the profile that names
    # them. Concurrent/later discoveries keep their own valid proof references.
    _proof_files(actual)
    dependencies=_proof_files(state)
    references=sorted(set(old.get('wince_proofs',[]))|set(incoming.get('wince_proofs',[])))
    import wince_loaded_modules as wince
    if len(references)>wince.MAX_PROOFS:
        raise ValueError('Trop de preuves Windows CE : le profil précédent est conservé.')
    for source in dependencies:
        target=actual/source.name
        if target.exists():
            if target.is_symlink() or getattr(target.lstat(),'st_file_attributes',0)&0x400 or _sha(target)!=_sha(source):
                raise ValueError('Conflit entre preuves Windows CE enregistrées.')
        else:
            with source.open('rb') as src,target.open('xb') as dst: shutil.copyfileobj(src,dst,1024*1024)
    if references: old['wince_proofs']=references
    if not isinstance(old.get('principal'), list) or not isinstance(old.get('blocs'), list):
        raise ValueError('Profil d’apprentissage invalide.')
    old['principal'] = sorted(set(old['principal']) | set(incoming['principal']))
    by_name = {b['fichier']: b for b in old['blocs']}
    for entry in incoming['blocs']:
        name = entry.get('fichier', '')
        if not re.fullmatch(r'bloc-[0-9a-f]{12}\.bin', name): raise ValueError('Nom de bloc invalide.')
        source, target = state / name, actual / name
        if not source.is_file() or source.is_symlink(): raise ValueError('Bloc confirmé manquant.')
        if target.exists():
            if target.is_symlink() or _sha(source) != _sha(target): raise ValueError('Conflit entre blocs enregistrés.')
        else:
            with source.open('rb') as src, target.open('xb') as dst: shutil.copyfileobj(src, dst, 1024*1024)
        previous = by_name.get(name)
        if previous:
            if any(previous.get(k) != entry.get(k) for k in ('base', 'taille', 'source', 'virtuel')):
                raise ValueError('Conflit dans le profil d’apprentissage.')
            previous['cibles'] = sorted(set(previous['cibles']) | set(entry['cibles']))
        else:
            old['blocs'].append(entry)
            by_name[name] = entry
    tmp = actual / ('profil-' + uuid.uuid4().hex + '.tmp')
    try:
        tmp.write_text(json.dumps(old, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        if (path.read_bytes() if path.exists() else None) != prior:
            raise ValueError('Le profil a changé pendant sa vérification.')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def decide(game, expected_hash, accepted):
    """Keep or discard a candidate after checking its identity and integrity."""
    cache, state = _paths(game)
    with _lock(game) as acquired:
        if not acquired: raise ValueError('L’apprentissage de ce jeu est encore en cours.')
        if bibliotheque.game_running(game): raise ValueError('Ferme le jeu avant de choisir.')
        data = candidate(game)
        if not data or data['candidat'] != expected_hash:
            raise ValueError('La version d’essai a changé ; elle n’a pas été modifiée.')
        trial = cache / 'dreamcast-candidat.exe'
        trial_marker = cache / 'dreamcast-candidat.sha256'
        if accepted:
            _merge_confirmed_profile(game, state, data['disque'])
            fixed, fixed_marker = cache / 'dreamcast-correction.exe', cache / 'dreamcast-correction.sha256'
            old_marker = fixed_marker.read_bytes() if fixed_marker.exists() else None
            backup = cache / ('ancien-' + uuid.uuid4().hex + '.tmp')
            pending = cache / ('nouveau-' + uuid.uuid4().hex + '.tmp')
            pending_marker = cache / ('empreinte-' + uuid.uuid4().hex + '.tmp')
            existed = fixed.exists()
            swapped = False
            try:
                if existed: shutil.copy2(fixed, backup)
                with trial.open('rb') as src, pending.open('xb') as dst: shutil.copyfileobj(src, dst, 1024*1024)
                if _sha(pending) != expected_hash: raise ValueError('Copie du moteur d’essai invalide.')
                pending_marker.write_text(data['original'] + '\n' + expected_hash + '\n', encoding='ascii')
                if bibliotheque.game_running(game) or _baseline(cache) != (data['original'], data['base']):
                    raise ValueError('Le jeu ou son moteur a changé.')
                os.replace(pending, fixed); swapped = True
                os.replace(pending_marker, fixed_marker)
                if _sha(fixed) != expected_hash: raise ValueError('Vérification du moteur conservé impossible.')
                swapped = False
            except Exception:
                if swapped:
                    if existed: os.replace(backup, fixed)
                    else: fixed.unlink(missing_ok=True)
                    if old_marker is None:
                        fixed_marker.unlink(missing_ok=True)
                    else:
                        pending_marker.write_bytes(old_marker)
                        os.replace(pending_marker, fixed_marker)
                raise
            finally:
                backup.unlink(missing_ok=True); pending.unlink(missing_ok=True); pending_marker.unlink(missing_ok=True)
            # Le moteur gardé est celui du compilateur au moment de l'essai.
            if re.fullmatch(r'[0-9a-f]{64}', str(data.get('moteur', ''))):
                try: (cache / 'dreamcast-correction.moteur').write_text(data['moteur'], encoding='ascii')
                except OSError: pass
            _status(game, 'confirme', 'Version utilisée conservée ; le passage reste à vérifier en jeu.')
        else:
            rejected = _local() / 'Apprentissage-etat' / (_identity(game) + '-refuse.json')
            tmp = rejected.with_name(rejected.name + '.' + uuid.uuid4().hex + '.tmp')
            try:
                tmp.write_text(json.dumps({'empreinte': data['empreinte']}), encoding='utf-8')
                os.replace(tmp, rejected)
            finally:
                tmp.unlink(missing_ok=True)
            _status(game, 'refuse', 'Le moteur précédent est conservé.')
        # The current runtime was never changed during the trial. Remove only
        # the verified candidate and the specifically owned snapshot files.
        _check_snapshot(state)
        trial_marker.unlink(); trial.unlink(); _remove_snapshot(state)


def queue(game):
    """Start a detached worker, leaving the game and UI responsive."""
    if game.get('platform') != 'DC': return
    ident = _identity(game)
    _status(game, 'verification', 'Recherche de nouvelles fonctions à préparer.')
    try:
        return subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--worker', str(game['path']), ident],
                                cwd=str(BASE), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        _status(game, 'echec', 'Le travail d’apprentissage n’a pas pu démarrer.')
        raise


def _worker(path, ident):
    game = {'id': ident, 'platform': 'DC'}
    try:
        current = bibliotheque.game_info(path, include_cover=False)
        if current['id'] != _identity(game) or current['platform'] != 'DC':
            raise ValueError('Le fichier du jeu a changé.')
        game = current
        prepare(game)
    except Exception as exc:
        _status(game, 'echec', type(exc).__name__ + ' : ' + str(exc)[:300])


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--worker': _worker(Path(sys.argv[2]), sys.argv[3])
