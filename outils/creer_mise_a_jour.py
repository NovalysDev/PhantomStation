"""Préparer une mise à jour signée de PhantomStation, distribuée par GitHub (la clé privée ne quitte jamais ce PC).

usage : creer_mise_a_jour.py <version> --paquet <paquet portable extrait> --reference <zip portable de référence> --dossier <sortie vide>

L'archive PhantomStation-<version>.zip contient les fichiers du programme que le paquet a changés ou ajoutés
par rapport au zip de référence. Référence = la plus ancienne version capable de se mettre à jour par GitHub
(la 1.0.13) : chaque archive cumule alors tout ce qui a changé depuis, et convient à toute version installée
depuis la 1.0.13. manifest.json (signé) va dans le dépôt, mises-a-jour/manifest.json sur main ; l'archive est
jointe à la version GitHub v<version>. Rien n'est envoyé par cet outil.
"""
import argparse, base64, hashlib, json, sys, zipfile, zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import signature_rsa

parser = argparse.ArgumentParser(description='Préparer une mise à jour PhantomStation signée')
parser.add_argument('version', help='Numéro de version, par exemple 1.0.14')
parser.add_argument('--paquet', required=True, help='Dossier du paquet portable extrait de cette version')
parser.add_argument('--reference', required=True, help='Zip portable de la version de référence')
parser.add_argument('--dossier', required=True, help='Dossier de sortie, vide ou absent')
parser.add_argument('--cle', help='Clé privée (par défaut : ' + str(signature_rsa.chemin_cle()) + ')')
args = parser.parse_args()

paquet = Path(args.paquet).resolve()
sys.path.insert(0, str(paquet))
import phantom_updates as updater
import phantom_startup_sound as audio
if Path(updater.__file__).resolve().parent != paquet: raise SystemExit('phantom_updates ne vient pas du paquet.')
if getattr(audio, 'UPDATE_AUDIO_DIRECTORY', None) != 'outils/sons-demarrage':
    raise SystemExit('Le paquet doit inclure le nouveau module phantom_startup_sound.py.')
updater.parse_version(args.version)
if json.loads((paquet / 'phantom_version.json').read_text(encoding='utf-8-sig'))['version'] != args.version:
    raise SystemExit('Le paquet ne porte pas le numéro ' + args.version + '.')
cle = signature_rsa.lire_cle(args.cle)
if cle[0] != updater.PUBLIC_N: raise SystemExit('La clé privée ne correspond pas à la clé publique du paquet.')

with zipfile.ZipFile(args.reference) as ref:
    connus = {i.filename: (i.file_size, i.CRC) for i in ref.infolist() if not i.is_dir()}
out = Path(args.dossier).resolve()
if out.exists() and any(out.iterdir()): raise SystemExit('Le dossier de sortie n’est pas vide.')
out.mkdir(parents=True, exist_ok=True)
zip_path = out / ('PhantomStation-' + args.version + '.zip')
# Keep cumulative archives installable by 1.0.13: it rejects assets/*.wav
# except its explicitly listed silence file, but permits program resources
# under outils/. The new audio resolver reads these exact filenames there.
audio_names = set(audio.DEFAULT_SOUNDS.values()) | {'son-erreur-ps2.wav'}
audio_files = {'assets/' + name: 'outils/sons-demarrage/' + name for name in audio_names}
# Preserve the credits too; the error-sound notice was also absent from
# the 1.0.13 allowlist. The source notice for PS2 can remain in assets/.
audio_files['assets/SOURCE-son-erreur-ps2.txt'] = 'outils/sons-demarrage/SOURCE-son-erreur-ps2.txt'
for name in audio_names:
    source = paquet / 'assets' / name
    try:
        audio._validate(source)
    except (OSError, ValueError, EOFError, audio.wave.Error) as exc:
        raise SystemExit('Son de démarrage manquant ou invalide dans le paquet : ' + name) from exc
choisis = []
for path in sorted(p for p in paquet.rglob('*') if p.is_file()):
    name = path.relative_to(paquet).as_posix()
    # Never include an older cached copy under the compatibility directory.
    if name in audio_files.values(): continue
    archive_name = audio_files.get(name, name)
    if not updater.allowed(archive_name): continue
    if path.is_symlink(): raise SystemExit('Lien symbolique interdit : ' + name)
    data = path.read_bytes()
    if name in audio_files or connus.get(archive_name) != (len(data), zlib.crc32(data)):
        choisis.append((archive_name, data))
if not choisis: raise SystemExit('Aucun fichier changé par rapport à la référence.')
with zipfile.ZipFile(zip_path, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
    for name, data in choisis: archive.writestr(name, data)
data = zip_path.read_bytes()
if len(data) > updater.MAX_ARCHIVE or len(choisis) > updater.MAX_ENTRIES: raise SystemExit('Archive trop volumineuse.')
manifest = {'version': args.version, 'fichier': zip_path.name, 'taille': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
raw = json.dumps(manifest, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
sig = signature_rsa.signer(raw, cle)
if not updater.verify_signature(raw, sig): raise SystemExit('La signature ne passe pas le contrôle.')
envelope = {'contenu': base64.b64encode(raw).decode(), 'signature': base64.b64encode(sig).decode()}
(out / 'manifest.json').write_text(json.dumps(envelope, ensure_ascii=False), encoding='utf-8')
(out / 'fichiers.txt').write_text('\n'.join(n for n, _ in choisis) + '\n', encoding='utf-8')
print(len(choisis), 'fichiers,', len(data), 'octets :', zip_path)
print('À faire : joindre', zip_path.name, 'à la version GitHub v' + args.version + ', puis poser manifest.json dans mises-a-jour/ sur main.')
