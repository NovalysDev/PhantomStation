"""Rebuild one of the user's Dreamcast games with the learning compiler and
replace it in place: same identity and save folder, old file kept aside."""
import hashlib
import os
from pathlib import Path
import shutil
import sys
import uuid
import zipfile

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
from bibliotheque import game_info, game_running
import phantom_dreamcast

old, disc = Path(sys.argv[1]), Path(sys.argv[2])
original = game_info(old)
if game_running(original): raise RuntimeError('Le jeu est ouvert : installation reportée.')
# Le jeu est créé dans ce dossier sous son propre nom : un titre long y
# figurant deux fois dépassait la limite des chemins de Windows, et le
# compilateur du lanceur refusait le fichier (Rainbow Six, CS2021, 01/12/2026).
dossier = old.stem if len(old.stem) <= 40 else \
    old.stem[:32].rstrip(' -.') + '-' + hashlib.sha1(old.stem.encode('utf-8')).hexdigest()[:6]
folder = Path(__file__).resolve().parent / 'correction-apprentissage' / dossier
folder.mkdir(parents=True, exist_ok=True)
# Jeu sur plusieurs disques : les disques suivants sont à côté du premier.
others = [disc.parent / f'disque-{n}.chd' for n in range(2, 9) if (disc.parent / f'disque-{n}.chd').is_file()]
# Le disque du dossier de travail s'appelle « disque.chd » : la jaquette ne se
# retrouverait pas d'après ce nom. Le jeu garde donc la sienne (ou celle donnée
# en 3e argument, par exemple celle de avant-correction.exe).
cover = Path(sys.argv[3]) if len(sys.argv) > 3 else folder / 'jaquette.png'
if len(sys.argv) <= 3:
    with zipfile.ZipFile(old) as current:
        if 'assets/img/boxart.png' in current.namelist():
            cover.write_bytes(current.read('assets/img/boxart.png'))
        else:
            cover = None
# Un jeu créé par une correction précédente est déjà dans la bibliothèque :
# laissé ici, il prenait de la place et le nouveau devenait « ... (2).exe »,
# assez long pour dépasser la limite des chemins (Rainbow Six, 01/12/2026).
for ancien in folder.glob('*.exe'):
    if ancien.name != 'avant-correction.exe': ancien.unlink()
candidate = phantom_dreamcast.build(disc, original['name'], folder, icon=cover, package_id=original['id'], autres_disques=others)
updated = game_info(candidate)
if original['id'] != updated['id'] or original['name'] != updated['name']:
    raise RuntimeError('Le jeu ou son dossier de sauvegarde ne correspond pas.')
with zipfile.ZipFile(old) as before, zipfile.ZipFile(candidate) as after:
    if after.testzip(): raise RuntimeError('Le fichier créé est endommagé.')
    for name in ('disque.chd', '1ST_READ.BIN'):
        with before.open(name) as a, after.open(name) as b:
            if hashlib.file_digest(a, 'sha256').digest() != hashlib.file_digest(b, 'sha256').digest():
                raise RuntimeError('Les données du disque ne correspondent pas : ' + name)
backup = folder / 'avant-correction.exe'
if not backup.exists(): shutil.copy2(old, backup)
stat = old.stat()
temporary = old.with_name('.phantom-' + uuid.uuid4().hex + '.exe')
try:
    shutil.copy2(candidate, temporary)
    if game_running(original): raise RuntimeError('Le jeu vient de démarrer : installation reportée.')
    current = old.stat()
    if (current.st_size, current.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
        raise RuntimeError('Le fichier a changé pendant la vérification : installation reportée.')
    os.replace(temporary, old)
finally:
    temporary.unlink(missing_ok=True)
candidate.unlink(missing_ok=True)   # copié dans la bibliothèque
print('Correction installée ; ancien fichier conservé :', backup)
