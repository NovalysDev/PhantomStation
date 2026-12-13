"""Tables d'adresses d'un bloc qui ne commence pas sur un mot long.

Quake III (12/12/2026) : le bloc capturé commence en 0x8C03340E. Lues tous les
quatre octets depuis le début du bloc, ses tables ne montraient aucune adresse,
et chaque essai de 90 s ne découvrait que quatre ou cinq fonctions. Programmes
SH-4 refaits ici ; aucun octet de jeu."""
import io
import struct
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / 'dcrecomp/tools')]
import apprentissage as a
import static_recompile as sr

mots = lambda *m: struct.pack('<%dH' % len(m), *m)
BOOT = 0x8C010000
BLOC = 0x8C100000
AUTRE = 0x8C200000
# mov.l r14,@-r15 ; sts.l pr,@-r15 ; mov #1,r0 ; lds.l @r15+,pr ; rts ; mov.l @r15+,r14
FONCTION = mots(0x2FE6, 0x4F22, 0xE001, 0x4F26, 0x000B, 0x6EF6)
N = 6


def bloc(decalage, vers=None, entre=()):
    """N fonctions puis la table de leurs adresses, rangée sur un mot long.
    Décalé, le bloc commence deux octets avant, comme une capture."""
    tete = mots(0x0009) if decalage else b''
    adresses = [(vers or BLOC) + 12 * i for i in range(N)]
    table = b''.join(struct.pack('<I', x) for i, x in enumerate(adresses) for x in ([i] if entre else []) + [x])
    return BLOC - len(tete), tete + FONCTION * N + bytes(-len(FONCTION) * N % 4) + table, set(adresses)


class BlocsDecales(unittest.TestCase):
    def pour_chaque(self, **plus):
        return [bloc(decalage, **plus) for decalage in (0, 2)]

    def test_le_traducteur_lit_les_tables(self):
        for base, data, adresses in self.pour_chaque():
            c = sr.SH4Recompiler(data, base)
            c.functions = {base: {'end': BLOC + 12 * N}}
            c.entry_hints = set()
            with redirect_stdout(io.StringIO()): c._resolve_mid_entries()
            self.assertEqual(c.mid_entry_addrs | {BLOC}, adresses)

    def test_une_constante_que_le_jeu_modifie_reste_lue_en_memoire(self):
        # L'adresse de la constante apparaît dans les données du bloc.
        with patch.object(sr, 'RUNTIME_LITERALS', True):
            for base, data, adresses in self.pour_chaque():
                self.assertEqual(sr.SH4Recompiler(data, base).runtime_literals(), {x for x in adresses if not x & 3})

    def test_l_apprentissage_lit_les_tables(self):
        for base, data, adresses in self.pour_chaque():
            self.assertEqual(a.table_pointers(data, base), adresses)
        for base, data, adresses in self.pour_chaque(entre=True):
            self.assertEqual(a.indexed_table_pointers(data, base), adresses)

    def test_les_tables_vers_un_autre_programme(self):
        cible = FONCTION * N
        for base, data, adresses in self.pour_chaque(vers=AUTRE):
            blocs = [{'base': base, 'data': data, 'file': 'a', 'disc': True},
                     {'base': AUTRE, 'data': cible, 'file': 'b', 'disc': True}]
            self.assertEqual(a.pointeurs_entre_programmes(blocs), {'b': adresses})
        for base, data, adresses in self.pour_chaque(vers=BOOT):
            self.assertEqual(a.block_pointers([{'base': base, 'data': data, 'disc': True}], cible), adresses)


if __name__ == '__main__':
    unittest.main()
