"""Identify protected discs and obtain their matching SBI data."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
MAX_SBI = 64 * 1024


def validate_sbi(data):
    if not data.startswith(b'SBI\0') or len(data) <= 4 or len(data) > MAX_SBI or (len(data) - 4) % 14:
        raise ValueError('Le fichier SBI est invalide ou incompatible avec le moteur.')
    seen = set()
    for i in range(4, len(data), 14):
        record = data[i:i + 14]
        if record[3] != 1 or any((v & 15) > 9 or (v >> 4) > 9 for v in record[:3]):
            raise ValueError('Le fichier SBI contient un format non pris en charge.')
        mm, ss, ff = [(v >> 4) * 10 + (v & 15) for v in record[:3]]
        if ss >= 60 or ff >= 75 or mm * 4500 + ss * 75 + ff < 150:
            raise ValueError('Le fichier SBI contient une position de disque invalide.')
        if record[:3] in seen:
            raise ValueError('Le fichier SBI contient des secteurs en double.')
        seen.add(record[:3])
    return data


def read_sbi_file(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > MAX_SBI:
        raise ValueError('Le fichier SBI est introuvable ou trop volumineux.')
    return validate_sbi(path.read_bytes())


def identify_disc(cue, python, environment):
    probe = BASE / 'psxrecomp/tools/new_project_layout/probe_disc.py'
    result = subprocess.run([str(python), str(probe), str(cue), '--identity-only'], env=environment,
                            capture_output=True, text=True, encoding='utf-8', errors='replace',
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=45)
    if result.returncode:
        raise ValueError('Impossible de reconnaître le disque : ' + (result.stderr or result.stdout).strip()[-500:])
    serial = str(json.loads(result.stdout).get('serial', '')).upper()
    return serial if re.fullmatch(r'(?:SLES|SCES|SLUS|SCUS|SLPS|SLPM|SCPS)-\d{5}', serial) else ''


def catalogue():
    return json.loads((BASE / 'assets/sbi-index.json').read_text(encoding='utf-8'))['games']


def manual_match(paths, cue, serial, disc_count):
    matches = []
    needle = re.sub(r'[^A-Z0-9]', '', serial.upper())
    for raw in paths:
        path = Path(raw)
        normalized = re.sub(r'[^A-Z0-9]', '', path.stem.upper())
        embedded = re.search(r'(?:SLES|SCES|SLUS|SCUS|SLPS|SLPM|SCPS)\d{5}', normalized)
        if embedded and needle and embedded.group() != needle:
            continue
        if path.stem.casefold() == Path(cue).stem.casefold() or (needle and needle in normalized):
            matches.append(path)
    if len(matches) == 1:
        return matches[0]
    if not matches and len(paths) == 1 and disc_count == 1:
        normalized = re.sub(r'[^A-Z0-9]', '', Path(paths[0]).stem.upper())
        embedded = re.search(r'(?:SLES|SCES|SLUS|SCUS|SLPS|SLPM|SCPS)\d{5}', normalized)
        if embedded and needle and embedded.group() != needle:
            raise ValueError('Le numéro indiqué dans le fichier SBI ne correspond pas à ce disque.')
        return Path(paths[0])
    return None


def _sevenzip():
    candidates = [shutil.which('7z'), str(Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / '7-Zip/7z.exe'),
                  str(BASE / 'toolchain/bin/7z.exe')]
    return next((p for p in candidates if p and Path(p).is_file()), None)


def _windows_tar():
    system = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'tar.exe'
    if system.is_file():
        return str(system)
    return None


def _bounded_output(command, maximum, timeout=20):
    """Read a bounded amount from an archive tool and stop stalled processes."""
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    expired = threading.Event()
    def stop():
        expired.set()
        try:
            process.kill()
        except OSError:
            pass
    timer = threading.Timer(timeout, stop)
    timer.daemon = True
    timer.start()
    try:
        output = process.stdout.read(maximum + 1)
        if len(output) > maximum:
            try:
                process.kill()
            except OSError:
                pass
            raise ValueError('Contenu de l’archive SBI trop volumineux.')
        code = process.wait()
        if expired.is_set():
            raise ValueError('Lecture de l’archive SBI trop longue.')
        if code:
            raise ValueError('Impossible de lire l’archive SBI.')
        return output
    finally:
        timer.cancel()
        process.stdout.close()
        if process.poll() is None:
            process.kill()
        process.wait()


def _select_archive_entry(entries, serial):
    entries = [name for name in entries if name.lower().endswith('.sbi')]
    if not entries or len(entries) > 40:
        raise ValueError('Aucun fichier SBI adapté dans l’archive.')
    needle = re.sub(r'[^A-Z0-9]', '', serial.upper())
    exact = [name for name in entries if needle in re.sub(r'[^A-Z0-9]', '', Path(name).stem.upper())]
    if len(exact) == 1:
        return exact[0]
    if not exact and len(entries) == 1:
        return entries[0]
    raise ValueError('Plusieurs fichiers SBI possibles : sélection manuelle nécessaire.')


def download_sbi(serial, urls):
    if len(urls) != 1:
        raise ValueError('Plusieurs éditions existent : sélectionne le SBI correspondant à ton disque.')
    parts = urllib.parse.urlsplit(urls[0])
    if parts.scheme != 'https' or parts.hostname != 'psxdatacenter.com' or not parts.path.startswith('/sbifiles/') or not parts.path.lower().endswith('.7z'):
        raise ValueError('Adresse du fichier SBI non reconnue.')
    sevenzip = _sevenzip()
    tar = _windows_tar() if not sevenzip else None
    if not sevenzip and not tar:
        raise ValueError('Impossible d’ouvrir automatiquement l’archive SBI sur ce PC.')
    url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, urllib.parse.quote(urllib.parse.unquote(parts.path), safe='/'), '', ''))
    request = urllib.request.Request(url, headers={'User-Agent': 'PhantomStation/1.0'})
    with urllib.request.urlopen(request, timeout=15) as response:
        blob = response.read(1024 * 1024 + 1)
    if len(blob) > 1024 * 1024:
        raise ValueError('Archive SBI trop volumineuse.')
    with tempfile.TemporaryDirectory(prefix='phantom-sbi-') as tmp:
        archive = Path(tmp) / 'source.7z'
        archive.write_bytes(blob)
        if tar:
            listing = _bounded_output([tar, '-tf', str(archive)], 256 * 1024).decode('utf-8', errors='strict')
            selected = _select_archive_entry(listing.splitlines(), serial)
            output = _bounded_output([tar, '-xOf', str(archive), '--', selected], MAX_SBI)
            return validate_sbi(output)
        listing = _bounded_output([sevenzip, 'l', '-slt', str(archive)], 256 * 1024)
        listings = listing.decode('utf-8', errors='replace').split('----------', 1)
        if len(listings) != 2:
            raise ValueError('Contenu de l’archive SBI illisible.')
        entries = []
        for block in re.split(r'\r?\n\s*\r?\n', listings[1].strip()):
            fields = dict(line.split(' = ', 1) for line in block.splitlines() if ' = ' in line)
            name, size = fields.get('Path', ''), fields.get('Size', '')
            if name.lower().endswith('.sbi') and size.isdigit() and 0 < int(size) <= MAX_SBI:
                entries.append(name)
        selected = _select_archive_entry(entries, serial)
        output = _bounded_output([sevenzip, 'x', '-so', '-bd', str(archive), '--', selected], MAX_SBI)
        return validate_sbi(output)


def stage_sbi_cues(cues, payloads, destination, records=None):
    """Stage only private CUE/SBI metadata; every track stays at its original path.

    Stable numbered names keep multi-disc basenames distinct and match the
    package's final CUE names. The caller owns the new destination directory.
    """
    if len(cues) != len(payloads):
        raise ValueError('Le nombre de fichiers SBI ne correspond pas aux disques.')
    if not any(data is not None for data in payloads):
        return [Path(cue) for cue in cues]
    plans = []
    pattern = re.compile(r'^(\s*FILE\s+)(?:"([^"]+)"|(\S+))(\s+\S+[^\r\n]*)$', re.I | re.M)
    for cue, payload in zip(cues, payloads):
        cue = Path(cue).resolve(strict=True)
        count = 0

        def absolute_track(match):
            nonlocal count
            path = Path((match.group(2) or match.group(3)).replace('\\', '/'))
            if not path.is_absolute():
                path = cue.parent / path
            path = path.resolve(strict=True)
            if not path.is_file():
                raise ValueError('Fichier de piste introuvable : ' + str(path))
            count += 1
            return match.group(1) + '"' + path.as_posix() + '"' + match.group(4)

        text = pattern.sub(absolute_track, cue.read_text(encoding='utf-8-sig'))
        if not count:
            raise ValueError('Aucune piste trouvée dans ' + cue.name + '.')
        plans.append((text.encode('utf-8'), validate_sbi(payload) if payload is not None else None))
    root = Path(destination).absolute()
    root.mkdir(parents=True, exist_ok=False)
    staged = []
    for number, (text, payload) in enumerate(plans, 1):
        folder = root / f'cd{number:02d}'
        folder.mkdir()
        cue = folder / f'disque-{number:02d}.cue'
        files = [(cue, text)]
        if payload is not None:
            files.append((cue.with_suffix('.sbi'), payload))
        for path, data in files:
            with path.open('xb') as output:
                output.write(data)
            if records is not None:
                stat = path.stat()
                records.append((path, (stat.st_size, stat.st_mtime_ns, stat.st_ino)))
        staged.append(cue)
    return staged


def resolve_sbi(cue, serial, manual, disc_count, index, log, *, original_image=None):
    chosen = manual_match(manual, cue, serial, disc_count)
    if chosen:
        log('SBI choisi : ' + str(chosen) + '\n')
        return read_sbi_file(chosen)
    siblings = [Path(cue).with_suffix('.sbi')]
    # Only a caller-created descriptor may use the original BIN/ISO's sidecar.
    # A genuine selected CUE keeps its own companion naming contract.
    if original_image is not None:
        source = Path(original_image)
        if source.suffix.lower() not in ('.bin', '.iso'):
            raise ValueError('Le fichier d’origine du descripteur doit être un BIN ou un ISO.')
        original_sbi = source.with_suffix('.sbi')
        if original_sbi not in siblings:
            siblings.append(original_sbi)
    for sibling in siblings:
        if not sibling.is_file():
            continue
        try:
            data = read_sbi_file(sibling)
        except (OSError, ValueError) as exc:
            log('SBI à côté du disque inutilisable, recherche poursuivie : ' + str(exc) + '\n')
        else:
            log('SBI trouvé à côté du disque : ' + str(sibling) + '\n')
            return data
    if serial not in index:
        return None
    cached = BASE / 'assets/sbi' / (serial + '.sbi')
    if cached.is_file():
        try:
            data = read_sbi_file(cached)
        except (OSError, ValueError) as exc:
            log('SBI local inutilisable, recherche poursuivie : ' + str(exc) + '\n')
        else:
            log('SBI trouvé dans le catalogue local pour ' + serial + '.\n')
            return data
    urls = index[serial].get('urls', [])
    if not urls or len(urls) > 8:
        raise ValueError('Aucun téléchargement SBI fiable n’est répertorié.')
    log('Recherche automatique du SBI pour ' + serial + ' auprès de PSX Data Center…\n')
    if len(urls) == 1:
        return download_sbi(serial, urls)
    # A shared serial can identify several editions. Only use the automatic
    # result if every listed edition supplies the exact same validated bytes.
    variants = [download_sbi(serial, [url]) for url in urls]
    if any(data != variants[0] for data in variants[1:]):
        raise ValueError('Plusieurs versions SBI différentes existent : choisis celle de ton disque.')
    log('Les versions SBI disponibles sont identiques.\n')
    return variants[0]
