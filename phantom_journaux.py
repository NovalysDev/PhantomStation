"""Journaux récupérables à la demande par Novalys.

Rien n'est envoyé tant que ce PC n'a pas été inscrit avec le code d'assistance (Paramètres).
Une fois inscrit, PhantomStation demande de temps en temps au serveur s'il attend ses journaux ;
si oui, il envoie un zip : journaux des jeux, rapports d'erreur, profils d'apprentissage Dreamcast,
réglages et quelques informations sur le système. Jamais le fichier qui contient la clé de ce PC."""
import io, json, os, platform, re, secrets, shutil, sys, urllib.error, urllib.request, zipfile
from datetime import datetime
from pathlib import Path

import phantom_updates as updates

URL = os.environ.get('PHANTOM_JOURNAUX_URL') or 'https://vps-0be6719e.vps.ovh.net/journaux.php'
BASE = Path(__file__).resolve().parent
MAX_LU = 30 * 1024 * 1024        # octets lus au total, avant compression
MAX_PAR_FICHIER = 8 * 1024 * 1024  # au-delà, seule la fin du fichier part (la plus utile)
MAX_RAPPORTS = 20


class Erreur(Exception): pass


def dossier_local():
    return Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'PhantomStation'


def fichier_reglage():
    return dossier_local() / 'assistance.json'


def reglage():
    """{'appareil', 'cle', 'nom'} si ce PC est inscrit, sinon None."""
    try: valeur = json.loads(fichier_reglage().read_text(encoding='utf-8'))
    except (OSError, ValueError): return None
    if (isinstance(valeur, dict) and isinstance(valeur.get('appareil'), str) and re.fullmatch(r'[0-9a-f]{32}', valeur['appareil'])
            and isinstance(valeur.get('cle'), str) and re.fullmatch(r'[0-9a-f]{64}', valeur['cle']) and isinstance(valeur.get('nom'), str)):
        return valeur
    return None


def inscrit():
    return reglage() is not None


def _enregistrer(valeur):
    chemin = fichier_reglage(); chemin.parent.mkdir(parents=True, exist_ok=True)
    provisoire = chemin.with_name(f'assistance-{os.getpid()}.tmp')
    try:
        provisoire.write_text(json.dumps(valeur), encoding='utf-8')
        os.replace(provisoire, chemin)
    finally: provisoire.unlink(missing_ok=True)


def _poster(corps, entetes, delai):
    entetes = {'User-Agent': 'PhantomStation-Journaux/1', 'Accept': 'application/json', **entetes}
    requete = urllib.request.Request(URL, data=corps, headers=entetes, method='POST')
    ouvreur = urllib.request.build_opener(updates.NoRedirect(), urllib.request.HTTPSHandler(context=updates.ssl_context()))
    try:
        with ouvreur.open(requete, timeout=delai) as reponse:
            return json.loads(reponse.read(4096))
    except urllib.error.HTTPError as exc:
        try: message = json.loads(exc.read(4096)).get('erreur')
        except (OSError, ValueError, AttributeError): message = None
        raise Erreur(message if isinstance(message, str) else 'le serveur répond ' + str(exc.code)) from exc
    except (OSError, ValueError) as exc:
        raise Erreur(updates.reason(exc)) from exc


def _json(valeur, delai=15):
    reponse = _poster(json.dumps(valeur).encode('utf-8'), {'Content-Type': 'application/json'}, delai)
    if not isinstance(reponse, dict): raise Erreur('réponse du serveur invalide')
    return reponse


def nettoyer_nom(nom):
    nom = re.sub(r'[^\w .\'-]', '', str(nom or ''), flags=re.UNICODE).strip()[:40]
    return nom or 'PC'


def inscrire(code, nom):
    """Inscrit ce PC ; lève Erreur si le code est refusé ou le serveur injoignable."""
    valeur = {'appareil': secrets.token_hex(16), 'cle': secrets.token_hex(32), 'nom': nettoyer_nom(nom)}
    _json({'action': 'inscrire', 'code': str(code or '').strip()[:64], **valeur})
    _enregistrer(valeur)
    return valeur


def desinscrire():
    """Oublie ce PC ici, et sur le serveur s'il répond."""
    valeur = reglage()
    if valeur:
        try: _json({'action': 'retirer', 'appareil': valeur['appareil'], 'cle': valeur['cle']}, delai=5)
        except Erreur: pass
    fichier_reglage().unlink(missing_ok=True)


def demande_en_attente():
    """Identifiant de la demande du serveur, ou None (rien demandé, ou PC pas inscrit)."""
    valeur = reglage()
    if not valeur: return None
    reponse = _json({'action': 'attente', 'appareil': valeur['appareil'], 'cle': valeur['cle']})
    demande = reponse.get('demande')
    return demande if isinstance(demande, str) and re.fullmatch(r'[0-9a-f]{16}', demande) else None


def _fichiers():
    """(nom dans le zip, chemin) des fichiers utiles, les plus récents d'abord dans chaque groupe."""
    local = dossier_local(); groupes = []
    def recents(chemins):
        vus = []
        for chemin in chemins:
            try:
                if chemin.is_file() and not chemin.is_symlink(): vus.append((chemin.stat().st_mtime, chemin))
            except OSError: pass
        return [chemin for _, chemin in sorted(vus, key=lambda x: x[0], reverse=True)]
    journaux = local / 'Journaux'
    groupes.append([('Journaux/' + c.relative_to(journaux).as_posix(), c) for c in recents(journaux.rglob('*'))])
    reglages = [c for c in recents(local.glob('*.json')) if c.name not in ('assistance.json', 'compteur.json')]
    reglages += recents(local.glob('*.txt'))
    groupes.append([('Reglages/' + c.name, c) for c in reglages])
    apprentissage = local / 'Dreamcast-apprentissage'
    groupes.append([('Dreamcast-apprentissage/' + c.relative_to(apprentissage).as_posix(), c) for c in recents(apprentissage.glob('*/profil.json'))])
    try:
        from bibliotheque import documents_folder
        rapports = documents_folder() / 'PhantomStation' / 'Rapports'
        groupes.append([('Rapports/' + c.name, c) for c in recents(rapports.glob('*.txt'))[:MAX_RAPPORTS]])
    except Exception: pass
    groupes.append([('Programme/' + n, BASE / n) for n in ('phantom_version.json', 'moteur.txt') if (BASE / n).is_file()])
    # Les petits groupes passent avant les journaux, qui peuvent remplir tout le budget.
    return [x for groupe in groupes[1:] + groupes[:1] for x in groupe]


def _infos():
    try: libre = shutil.disk_usage(BASE).free // (1024 * 1024)
    except OSError: libre = -1
    return '\n'.join((
        'Date : ' + datetime.now().isoformat(timespec='seconds'),
        'PhantomStation : ' + '.'.join(map(str, updates.local_version())),
        'Système : ' + platform.platform(),
        'Processeurs : ' + str(os.cpu_count()),
        'Python : ' + sys.version.split()[0],
        'Dossier du programme : ' + str(BASE),
        'Place libre : ' + str(libre) + ' Mo',
    )) + '\n'


def paquet():
    """Le zip envoyé, en octets."""
    tampon = io.BytesIO(); lu = 0; omis = []
    with zipfile.ZipFile(tampon, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr('infos.txt', _infos())
        for nom, chemin in _fichiers():
            try:
                taille = chemin.stat().st_size
                garde = min(taille, MAX_PAR_FICHIER, MAX_LU - lu)
                if garde <= 0 and taille: omis.append(nom); continue
                with chemin.open('rb') as source:
                    if garde < taille: source.seek(taille - garde)
                    donnees = source.read(garde)
            except OSError: omis.append(nom); continue
            lu += len(donnees)
            archive.writestr(nom + ('.fin' if len(donnees) < taille else ''), donnees)
        if omis: archive.writestr('omis.txt', '\n'.join(omis) + '\n')
    return tampon.getvalue()


def envoyer(demande='manuel'):
    """Envoie les journaux de ce PC ; lève Erreur si ce n'est pas possible."""
    valeur = reglage()
    if not valeur: raise Erreur('ce PC n’est pas inscrit')
    if demande != 'manuel' and not re.fullmatch(r'[0-9a-f]{16}', str(demande)): raise Erreur('demande invalide')
    reponse = _poster(paquet(), {'Content-Type': 'application/zip', 'X-Phantom-Appareil': valeur['appareil'],
                                 'X-Phantom-Cle': valeur['cle'], 'X-Phantom-Demande': demande}, 120)
    if not isinstance(reponse, dict) or reponse.get('ok') is not True: raise Erreur('réponse du serveur invalide')


def verifier():
    """Envoie les journaux si le serveur les attend. Retourne True si un envoi a été fait."""
    demande = demande_en_attente()
    if demande is None: return False
    envoyer(demande)
    return True
