"""Fonctions qu'un module Windows CE désigne par son adresse virtuelle.

Le code d'un module (DLL, programme d'un processus) charge l'adresse de ses
propres fonctions dans une constante, puis les appelle par JSR @Rn ou les
installe comme rappel. Ces constantes sont des adresses virtuelles
(0x01B61360 dans Sega Rally 2, 03/12/2026) : comparées à la place physique du
bloc appris (0x8CBEE000), elles n'étaient jamais trouvées d'avance, et chaque
fonction attendait un essai où le jeu l'appelait. Code SH-4 synthétique ;
aucun jeu, aucune donnée de jeu."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / 'dcrecomp/tools'), str(HERE)]
import apprentissage as learning

VIRTUEL = 0x01C80000            # le module, vu par son processus
PLACE = 0x8C120000              # où ses pages étaient en mémoire physique
AUTRE_MODULE = 0x01C90000


def module() -> bytes:
    mots = [
        0x4F22,             # 00 A : sts.l pr,@-r15
        0xD105,             # 02     mov.l @(0x18),r1   rappel C (vu dans l'emplacement 3)
        0x2412,             # 04     mov.l r1,@r4       installé, pas appelé
        0xD003,             # 06     mov.l @(0x14),r0   B
        0x400B,             # 08     jsr @r0            appel de B
        0x0009,             # 0A     nop
        0x4F26,             # 0C     lds.l @r15+,pr
        0x000B,             # 0E     rts                (adresse impaire de mot long)
        0x0009,             # 10     nop
        0x0000,             # 12     bourrage
    ]
    data = struct.pack('<%dH' % len(mots), *mots)
    data += struct.pack('<2I', VIRTUEL + 0x1C, 0x07C80038)          # 14, 18 : réserve
    data += struct.pack('<14H',
        0xE101,             # 1C B : mov #1,r1 (ne sauvegarde rien)
        *([0x7101] * 7),    # 1E..2A add #1,r1
        0x000B,             # 2C     rts
        0xE007,             # 2E     mov #7,r0
        0x0009, 0x0009, 0x0009, 0x0009)                             # 30..36 bourrage
    data += struct.pack('<4H',
        0xE007,             # 38 C : mov #7,r0
        0x000B,             # 3A     rts
        0x0009, 0x0009)     # 3C, 3E
    data += struct.pack('<6H',
        0xD102,             # 40 D : mov.l @(0x4C),r1  adresse de données du module
        0xD303,             # 42     mov.l @(0x50),r3  une fonction d'un autre module
        0x430B,             # 44     jsr @r3
        0x0009,             # 46     nop
        0x000B,             # 48     rts
        0x0009)             # 4A     nop
    data += struct.pack('<2I', VIRTUEL + 0x14, AUTRE_MODULE + 0x10)  # 4C, 50
    return data


class Recherche(unittest.TestCase):
    def test_appel_et_rappel_trouves_par_l_adresse_virtuelle(self):
        data = module()
        self.assertEqual(learning.fonctions_du_module(data, PLACE, VIRTUEL), {PLACE + 0x1C, PLACE + 0x38})

    def test_sans_adresse_virtuelle_rien_n_etait_trouve(self):
        # Le défaut : comparées à la place physique, ces constantes ne
        # désignent rien du bloc.
        data = module()
        self.assertEqual(learning.code_constants(data, PLACE), set())
        self.assertEqual(learning.table_pointers(data, PLACE), set())

    def test_le_meme_module_vu_dans_un_autre_emplacement(self):
        self.assertEqual(learning.fonctions_du_module(module(), PLACE, 0x07C80000), {PLACE + 0x1C, PLACE + 0x38})

    def test_seul_l_appel_ne_demande_pas_un_debut_de_fonction(self):
        # B ne ressemble pas à un début de fonction (pas de sauvegarde, la
        # fin de A n'est pas juste avant) : seul l'appel le prouve.
        data = bytearray(module())
        self.assertFalse(learning._function_start(bytes(data))(0x1C))
        data[0x08:0x0A] = struct.pack('<H', 0x0009)      # plus d'appel : seulement chargé
        self.assertEqual(learning.fonctions_du_module(bytes(data), PLACE, VIRTUEL), {PLACE + 0x38})

    def test_adresses_hors_du_module_ou_impossibles(self):
        data = bytearray(module())
        for mot in (VIRTUEL + 0x1D,          # impaire
                    VIRTUEL + len(data),     # juste après le module
                    0x8C12001C,              # adresse du noyau (P1), pas une adresse de processus
                    0x43C8001C):             # au-delà des emplacements de processus
            with self.subTest(mot=hex(mot)):
                data[0x14:0x18] = struct.pack('<I', mot)
                self.assertNotIn(PLACE + 0x1C, learning.fonctions_du_module(bytes(data), PLACE, VIRTUEL))


class Traduction(unittest.TestCase):
    """Vrai traducteur, mêmes options que le constructeur pendant l'apprentissage."""

    def traduire(self, virtuel):
        import build_pal_prototype as builder
        data = module()
        bloc = {'base': PLACE, 'data': data, 'targets': {PLACE}, 'disc': False,
                'file': learning._nom_bloc(PLACE, data)}
        if virtuel is not None: bloc['virtuel'] = virtuel
        with tempfile.TemporaryDirectory(prefix='fonctions-module-') as nom:
            dossier = Path(nom)
            etape = dossier / 'etape'
            (etape / 'src/game').mkdir(parents=True)
            (etape / 'include/game').mkdir(parents=True)
            def recompile(binary, src, inc, base, entries, *, runtime_pc_literals=False):
                lance = subprocess.run([sys.executable, str(HERE / 'dcrecomp/tools/static_recompile.py'), str(binary),
                                        str(src), str(inc), '--base', hex(base), '--entries', str(entries),
                                        *builder.LEARNING_OPTIONS,
                                        *(['--runtime-pc-literals'] if runtime_pc_literals else [])], capture_output=True, text=True, timeout=120,
                                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
                self.assertEqual(lance.returncode, 0, lance.stdout + lance.stderr)
            lignes = learning.translate_block(bloc, dossier, recompile, etape, 'essai-modules')
            entrees = (dossier / 'blocs' / learning._key(bloc) / 'entrees.txt').read_text(encoding='ascii')
            learning.write_learned_table(etape, lignes, [bloc])
            table = (etape / 'src/game/learned_table.c').read_text(encoding='utf-8')
            registre = json.loads((etape / 'src/game' / ('guards-' + learning._key(bloc) + '.json'))
                                  .read_text(encoding='utf-8'))
        return data, lignes, entrees, table, registre

    def test_les_fonctions_du_module_sont_traduites_et_dans_la_table(self):
        data, lignes, entrees, table, registre = self.traduire(VIRTUEL)
        self.assertIn('0x%08X\n' % (PLACE + 0x1C), entrees)
        self.assertIn('0x%08X\n' % (PLACE + 0x38), entrees)
        par_adresse = {l['address']: l for l in lignes}
        gardes = registre['guards']
        for ecart in (0x1C, 0x38):
            with self.subTest(ecart=hex(ecart)):
                ligne = par_adresse[PLACE + ecart]
                self.assertIn(ligne['name'], table)
                # La garde de l'entrée prouve les octets qu'elle exécute, à
                # partir de l'entrée elle-même.
                en_attente, vus, morceaux = [ligne['guard']], set(), []
                while en_attente:
                    cle = en_attente.pop()
                    if cle in vus: continue
                    vus.add(cle)
                    self.assertFalse(gardes[cle]['missing'])
                    morceaux += gardes[cle]['samples']
                    en_attente += gardes[cle]['dependencies']
                debut = min(a for a, _ in morceaux)
                prouve = b''.join(bytes.fromhex(v) for _, v in sorted(morceaux))
                self.assertEqual(debut, PLACE + ecart)
                self.assertEqual(prouve, data[ecart:ecart + len(prouve)])
                self.assertGreaterEqual(len(prouve), 6)
        self.assertIn('{0x%08Xu,0x%08Xu,0x%Xu}' % (VIRTUEL, PLACE, len(data)), table)

    def test_sans_adresse_virtuelle_l_appel_restait_sans_code(self):
        _, lignes, entrees, _, _ = self.traduire(None)
        self.assertNotIn('0x%08X\n' % (PLACE + 0x1C), entrees)
        self.assertNotIn(PLACE + 0x1C, {l['address'] for l in lignes})


if __name__ == '__main__':
    unittest.main()
