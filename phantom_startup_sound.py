"""Console startup sounds, with a persistent switch and optional personal WAVs."""
import io
import json
import os
from pathlib import Path
import tempfile
import wave

PLATFORMS = ('PS1', 'PS2', 'NES', 'SNES', 'N64', 'DC')
MAX_BYTES = 10 * 1024 * 1024
ASSETS = Path(__file__).resolve().parent / 'assets'
UPDATE_AUDIO_DIRECTORY = 'outils/sons-demarrage'
DEFAULT_SOUNDS = {
    'PS1': 'son-demarrage.wav', 'PS2': 'son-demarrage-ps2.wav',
    'NES': 'son-demarrage-nes.wav', 'SNES': 'son-demarrage-snes.wav',
    'N64': 'son-demarrage-n64.wav', 'DC': 'son-demarrage-dreamcast.wav',
}


def _settings_path():
    local = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local')
    return local / 'PhantomStation' / 'compilateur.json'


def _read():
    try:
        value = json.loads(_settings_path().read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(settings):
    target = _settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(settings, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def enabled():
    return _read().get('son_demarrage_actif', True) is True


def set_enabled(value):
    settings = _read()
    settings['son_demarrage_actif'] = bool(value)
    _write(settings)


def _platform(value):
    value = str(value).upper()
    if value not in PLATFORMS:
        raise ValueError('Console inconnue.')
    return value


def _validate(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError('Choisis un fichier WAV PCM de 10 Mo maximum.')
    with wave.open(str(path), 'rb') as sound:
        if sound.getcomptype() != 'NONE' or sound.getnchannels() not in (1, 2) or sound.getsampwidth() not in (1, 2):
            raise ValueError('Le fichier doit être un WAV PCM mono ou stéréo.')
        if sound.getnframes() < 1:
            raise ValueError('Le fichier WAV est vide.')
        expected = sound.getnframes() * sound.getnchannels() * sound.getsampwidth()
        if expected > MAX_BYTES or len(sound.readframes(sound.getnframes())) != expected:
            raise ValueError('Le fichier WAV est incomplet ou trop volumineux.')
    return path


def selected_path(platform):
    platform = _platform(platform)
    paths = _read().get('sons_demarrage_personnels', {})
    if not isinstance(paths, dict) or not isinstance(paths.get(platform), str):
        return None
    try:
        return _validate(paths[platform])
    except (OSError, ValueError, EOFError, wave.Error):
        return None


def default_path(platform):
    """The console's existing sound remains usable without choosing a file."""
    platform = _platform(platform)
    # The 1.0.13 updater accepts program files in outils/ but not the
    # startup WAVs in assets/. Cumulative signed updates use this directory.
    name = DEFAULT_SOUNDS[platform]
    for folder in (ASSETS.parent / UPDATE_AUDIO_DIRECTORY, ASSETS):
        try:
            return _validate(folder / name)
        except (OSError, ValueError, EOFError, wave.Error):
            continue
    return None


def set_file(platform, source):
    platform = _platform(platform)
    source = _validate(source)
    data = source.read_bytes()
    if len(data) > MAX_BYTES:
        raise ValueError('Le fichier dépasse 10 Mo.')
    folder = _settings_path().parent / 'Sons'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ('personnel-' + platform.lower() + '.wav')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('wb', dir=folder, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        _validate(temporary)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    settings = _read()
    paths = settings.get('sons_demarrage_personnels', {})
    if not isinstance(paths, dict):
        paths = {}
    settings['sons_demarrage_personnels'] = dict(paths, **{platform: str(target)})
    settings['son_demarrage_actif'] = True
    _write(settings)
    return target


def _silence():
    folder = _settings_path().parent / 'Sons'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / 'silence.wav'
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as sound:
        sound.setparams((1, 2, 22050, 0, 'NONE', 'not compressed'))
        sound.writeframes(b'\0\0' * 2205)
    silent_bytes = buffer.getvalue()
    if not target.is_file() or target.read_bytes() != silent_bytes:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile('wb', dir=folder, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(silent_bytes)
            os.replace(temporary, target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return target


def sound_path(platform):
    platform = _platform(platform)
    if not enabled():
        return _silence()
    return selected_path(platform) or default_path(platform) or _silence()


def preview_path(hint=None):
    name = Path(hint).name.lower() if hint else 'son-demarrage.wav'
    if name == 'son-demarrage-dreamcast.wav':
        return sound_path('DC')
    platform = next((p for p in PLATFORMS if name == 'son-demarrage-' + p.lower() + '.wav'), 'PS1')
    return sound_path(platform)
