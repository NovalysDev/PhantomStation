"""SDL3 device identities for PS1, with a locked, input-hashed native cache."""
from __future__ import annotations

import contextlib
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
import subprocess
import time

BASE = Path(__file__).resolve().parent
SOURCE = BASE / 'outils/lister_manettes_ps1.cpp'
CACHE = BASE / 'outils/cache-manettes-ps1'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LIBRARIES = ('SDL3', 'm', 'kernel32', 'user32', 'gdi32', 'winmm', 'imm32',
             'ole32', 'oleaut32', 'version', 'uuid', 'advapi32', 'setupapi', 'shell32', 'dinput8')


def _sdk():
    compiler = BASE / 'toolchain/bin/clang++.exe'
    sdk = BASE / 'toolchain/deps'
    include, library = sdk / 'include', sdk / 'lib'
    required = (SOURCE, compiler, include / 'SDL3/SDL.h', library / 'libSDL3.a')
    if not all(p.is_file() for p in required):
        raise OSError('Détection PS1 indisponible : compilateur et SDK SDL3 requis dans les outils PhantomStation.')
    return compiler, include, library


def _sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _inputs(compiler, include, library):
    paths = [SOURCE, compiler, library / 'libSDL3.a']
    backend = compiler.with_name('clang-22.exe')
    if backend.is_file():
        paths.append(backend)
    paths.extend(sorted((include / 'SDL3').rglob('*.h')))
    rows = [(p.relative_to(BASE).as_posix(), _sha(p)) for p in paths]
    return hashlib.sha256(json.dumps([2, LIBRARIES, rows], ensure_ascii=True).encode()).hexdigest()


@contextlib.contextmanager
def _build_lock():
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / 'construction.lock').open('a+b') as stream:
        # Windows can lock beyond EOF. Writing an initial byte races with a
        # second opener after the first has already locked that byte.
        deadline = time.monotonic() + 30
        while True:
            try:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise OSError('Détection PS1 : une construction de l’inventaire SDL3 est encore en cours.') from None
                time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def _ready(executable, receipt, fingerprint):
    try:
        recorded = json.loads(receipt.read_text(encoding='utf-8'))
        return recorded.get('inputs') == fingerprint and recorded.get('executable') == _sha(executable)
    except (OSError, ValueError, AttributeError):
        return False


def ensure_helper():
    compiler, include, library = _sdk()
    fingerprint = _inputs(compiler, include, library)
    folder = CACHE / fingerprint[:20]
    executable, receipt = folder / 'lister_manettes_ps1.exe', folder / 'empreinte.json'
    if _ready(executable, receipt, fingerprint):
        return executable
    with _build_lock():
        if _ready(executable, receipt, fingerprint):
            return executable
        folder.mkdir(parents=True, exist_ok=True)
        temporary = folder / f'construction-{os.getpid()}.exe'
        command = [str(compiler), '-std=c++17', '-O2', '-I' + str(include), str(SOURCE),
                   '-o', str(temporary), '-L' + str(library)] + ['-l' + n for n in LIBRARIES]
        environment = dict(os.environ)
        environment['PATH'] = str(compiler.parent) + os.pathsep + environment.get('PATH', '')
        environment['TEMP'] = environment['TMP'] = str(folder)
        try:
            result = subprocess.run(command, cwd=BASE, env=environment,
                stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW, timeout=60)
            if result.returncode:
                raise OSError('Impossible de préparer l’inventaire PS1 SDL3 : ' +
                              result.stderr.decode('utf-8', errors='replace')[-1600:])
            os.replace(temporary, executable)
            receipt.write_text(json.dumps({'inputs': fingerprint, 'executable': _sha(executable)}), encoding='utf-8')
        except subprocess.TimeoutExpired:
            raise OSError('La préparation de l’inventaire PS1 SDL3 a dépassé le délai prévu.') from None
        finally:
            temporary.unlink(missing_ok=True)
    return executable


def _decode_devices(raw):
    try:
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) > 1024:
            raise ValueError()
        result = []
        for row in rows:
            guid, ordinal = row['guid'], row['ordinal']
            path, name = row['path'], row['name']
            if (not isinstance(guid, str) or re.fullmatch('[0-9a-f]{32}', guid) is None or
                type(ordinal) is not int or not 0 <= ordinal <= 999 or
                not isinstance(path, str) or not isinstance(name, str)):
                raise ValueError()
            identity = ('path:' + path if path and len(path) <= 2043 and
                        not any(c in path for c in ('\0', '\n', '\r')) else f'guid:{guid}:{ordinal}')
            result.append(dict(id=identity, name=name or 'Gamepad', guid=guid, ordinal=ordinal))
        return result
    except (ValueError, KeyError, TypeError):
        raise OSError('L’inventaire PS1 SDL3 a renvoyé une réponse invalide.') from None


def enumerate_devices():
    executable = ensure_helper()
    environment = dict(os.environ)
    environment['PATH'] = str(BASE / 'toolchain/bin') + os.pathsep + environment.get('PATH', '')
    try:
        result = subprocess.run([str(executable)], cwd=BASE, env=environment,
            stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW, timeout=8)
    except subprocess.TimeoutExpired:
        raise OSError('La détection des manettes PS1 SDL3 a dépassé le délai prévu.') from None
    if result.returncode:
        raise OSError('Détection des manettes PS1 SDL3 impossible : ' + result.stderr.decode('utf-8', errors='replace')[-800:])
    try:
        return _decode_devices(result.stdout.decode('utf-8'))
    except UnicodeError:
        raise OSError('L’inventaire PS1 SDL3 a renvoyé un texte invalide.') from None
