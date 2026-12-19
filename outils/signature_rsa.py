"""Clé RSA de signature des mises à jour, en Python seul (aucun module à installer).

La clé privée reste sur le PC de l'auteur : jamais dans le dépôt, une archive ou un site.
Emplacement : variable PHANTOM_CLE_SIGNATURE, sinon %LOCALAPPDATA%\\PhantomStation-signature\\cle-privee.json.
"""
import hashlib, json, os, secrets
from pathlib import Path

E = 65537
DEFAUT = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local') / 'PhantomStation-signature' / 'cle-privee.json'
PETITS = [p for p in range(3, 2000, 2) if all(p % d for d in range(3, int(p ** 0.5) + 1, 2))]


def chemin_cle():
    return Path(os.environ.get('PHANTOM_CLE_SIGNATURE') or DEFAUT)


def _premier_probable(n, tours=48):
    if n < 2: return False
    for p in PETITS:
        if n % p == 0: return n == p
    d, s = n - 1, 0
    while d % 2 == 0: d //= 2; s += 1
    for _ in range(tours):
        x = pow(secrets.randbelow(n - 3) + 2, d, n)
        if x in (1, n - 1): continue
        for _ in range(s - 1):
            x = pow(x, 2, n)
            if x == n - 1: break
        else: return False
    return True


def _premier(bits):
    while True:
        n = secrets.randbits(bits) | (3 << (bits - 2)) | 1
        if n % E != 1 and _premier_probable(n): return n


def nouvelle_cle(bits=4096):
    while True:
        p, q = _premier(bits // 2), _premier(bits // 2)
        n = p * q
        if p != q and n.bit_length() == bits: break
    d = pow(E, -1, (p - 1) * (q - 1))
    return {'n': format(n, 'x'), 'e': E, 'd': format(d, 'x'), 'p': format(p, 'x'), 'q': format(q, 'x')}


def lire_cle(chemin=None):
    k = json.loads(Path(chemin or chemin_cle()).read_text(encoding='utf-8'))
    n, d, p, q = (int(k[x], 16) for x in ('n', 'd', 'p', 'q'))
    if k.get('e') != E or p * q != n or pow(pow(2, E, n), d, n) != 2: raise ValueError('Clé de signature abîmée.')
    return n, d


def signer(donnees, cle):
    """Signature PKCS#1 v1.5 avec SHA-256, celle que phantom_updates.verify_signature contrôle."""
    n, d = cle
    taille = (n.bit_length() + 7) // 8
    info = bytes.fromhex('3031300d060960864801650304020105000420') + hashlib.sha256(donnees).digest()
    bloc = b'\x00\x01' + b'\xff' * (taille - len(info) - 3) + b'\x00' + info
    return pow(int.from_bytes(bloc, 'big'), d, n).to_bytes(taille, 'big')


if __name__ == '__main__':
    import sys
    cible = chemin_cle()
    if '--creer' not in sys.argv: raise SystemExit('usage : signature_rsa.py --creer   (crée ' + str(cible) + ')')
    if cible.exists(): raise SystemExit('Une clé existe déjà : ' + str(cible))
    cible.parent.mkdir(parents=True, exist_ok=True)
    cle = nouvelle_cle()
    with open(cible, 'x', encoding='utf-8') as f: json.dump(cle, f)
    print('Clé créée :', cible)
    print('PUBLIC_N =', cle['n'])
