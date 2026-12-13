"""Tables de `switch` chargées autrement que par une mova juste avant le saut.

Vigilante 8 (0x8C06A872, 13/12/2026) : ses sept branches étaient découvertes une
par une pendant les essais ; la dernière arrêtait la partie après une minute.
Jedi Power Battles (0x8C0BD364) : 28 instructions entre la mova et le braf.
Windows CE et Shenmue : table bornée par un masque, parfois placée avant le saut.
Faux programme SH-4 écrit à la main ; aucun fichier de jeu n'est utilisé."""
import importlib.util
from pathlib import Path
import struct
import unittest

LAB = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('sh4_recomp_constante', LAB / 'dcrecomp/tools/static_recompile.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
BASE = 0x8C010000
RTS = [0x000B, 0x0009]


def programme(entre=(), avant=(), table=BASE + 0x1C, ecarts=(0x10, 0x14, 0x18, 0x20)):
    """mov.l table,r0 ; [avant] ; mov.w @(r0,r3),r1 ; [entre] ; braf r1 (en BASE+0x0E) ; nop ; constantes ; table ; bras."""
    # braf toujours en 0x0E : la base des écarts est BASE + 0x12.
    tete = [0xD005, *avant, 0x013D, *entre]                  # mov.l @(0x18), r0
    while len(tete) < 7:
        tete.insert(1, 0x0009)
    assert len(tete) == 7
    mots = tete + [0x0123, 0x0009, 0x0009, 0x0009, 0x0009]
    corps = struct.pack('<12H', *mots) + struct.pack('<I', table & 0xFFFFFFFF)
    corps += struct.pack('<%dh' % len(ecarts), *ecarts)      # en 0x1C
    while len(corps) < 0x22 + 2:
        corps += b'\x09\0'
    return corps + struct.pack('<8H', *(RTS * 4)) + b'\x09\0' * 8


class TablesParConstante(unittest.TestCase):
    attendu = {BASE + 0x12 + e for e in (0x12, 0x16, 0x1A, 0x1E)}

    def cibles(self, **k):
        k.setdefault('ecarts', (0x12, 0x16, 0x1A, 0x1E))
        r = module.SH4Recompiler(programme(**k), BASE)
        return r._literal_jump_table_targets(), r._switch_arms(0x0E), r

    def test_la_table_est_lue(self):
        # Vigilante 8 : add r3,r3 avant la lecture, et un autre chargement avant le braf.
        trouvees, bras, r = self.cibles(avant=[0x333C], entre=[0xD901])
        self.assertEqual(trouvees, self.attendu)
        self.assertEqual(bras, self.attendu)
        self.assertEqual(r._jump_table_targets() | r._byte_jump_table_targets(), set())

    def test_les_bras_sont_des_entrees(self):
        _, _, r = self.cibles()
        sortie = r.find_functions()
        tout = set(sortie if isinstance(sortie, (set, list, dict)) else ()) | set(getattr(r, 'entry_hints', ()))
        self.assertTrue(self.attendu <= tout, sorted(map(hex, tout)))

    def test_un_registre_change_entre_temps(self):
        self.assertEqual(self.cibles(entre=[0x311C])[0], set())      # add r1,r1 : écart modifié
        self.assertEqual(self.cibles(avant=[0x7004])[0], set())      # add #4,r0 : table déplacée
        self.assertEqual(self.cibles(avant=[0xC901])[0], set())      # and #1,r0

    def test_pas_de_chemin_direct(self):
        self.assertEqual(self.cibles(avant=[0x8901])[0], set())      # bt entre les deux
        self.assertEqual(self.cibles(avant=[0x410B, 0x0009])[0], set())  # jsr : r0 rendu par l'appelée

    def test_une_constante_qui_n_est_pas_une_table_proche(self):
        for table in (0x3F800000, BASE, BASE + 0x1D, BASE + 0x2000):
            with self.subTest(table=hex(table)):
                trouvees, _, r = self.cibles(table=table)
                self.assertEqual(trouvees, set())
                self.assertIsNone(r._far_table(0x0E))



def loin(entre, charge=0x013D, ecarts=(0x20, 0x24, 0x28), forme='h', avant=(), fin=0):
    """mova table,r0 ; [avant] ; charge ; entre ; braf r1 ; nop ; table ; bras. Renvoie (programme, place du braf)."""
    tete = [0xC700, *avant, charge, *entre, 0x0123, 0x0009]
    if len(tete) & 1:
        tete.insert(1, 0x0009)
    braf = 2 * (len(tete) - 2)
    tete[0] |= len(tete) * 2 // 4 - 1                        # la table suit le délai
    corps = struct.pack('<%dH' % len(tete), *tete) + struct.pack('<%d%s' % (len(ecarts), forme), *ecarts)
    corps += b'\x09\0' * ((braf + 4 + max(ecarts) + 8 + fin - len(corps)) // 2)
    return corps, braf


class TablesLointaines(unittest.TestCase):
    def bras(self, *a, **k):
        corps, braf = loin(*a, **k)
        r = module.SH4Recompiler(corps, BASE)
        trouves = r._switch_arms(braf)
        self.assertTrue(trouves <= r._literal_jump_table_targets() | r._byte_jump_table_targets())
        return {x - BASE - braf - 4 for x in trouves}

    def test_trente_instructions_entre_la_table_et_le_saut(self):
        # Jedi : r0 resservi après la lecture, rangements en pile, r1 jamais touché.
        entre = [0x50E2, 0x7706, 0x1E75, 0x70FA] * 7
        self.assertEqual(self.bras(entre), {0x20, 0x24, 0x28})
        self.assertEqual(self.bras(entre, avant=[0x57E2, 0x322C]), {0x20, 0x24, 0x28})

    def test_trop_loin(self):
        self.assertEqual(self.bras([0x0009] * 40), set())

    def test_octets(self):
        octets = dict(charge=0x013C, ecarts=(0x10, 0x14, 0x18, 0x1C), forme='b')
        self.assertEqual(self.bras([0x0009, 0x7706], **octets), {0x10, 0x14, 0x18, 0x1C})
        signe = dict(charge=0x013C, ecarts=(0x10, -0x70, 0x14, 0x18), forme='b', fin=0x90)
        self.assertEqual(self.bras([0x7706, 0x611C], **signe), {0x10, 0x90, 0x14, 0x18})
        self.assertEqual(self.bras([0x7706, 0x0009], **signe), {0x10})    # signé : avant le programme, fin de table
        self.assertEqual(self.bras([0x7706, 0x311C], **octets), set())    # add r1,r1 : écart doublé, lu ailleurs
        self.assertEqual(self.bras([0x7706, 0x611C, 0x611C], **octets), set())
        self.assertEqual(self.bras([0x7706, 0x611C]), set())              # extu.b d'un mot : autre chose

    def test_registre_change(self):
        for op in (0x7104, 0xE100, 0x6123, 0x6216, 0x5121, 0x911C, 0x4100, 0x0129, 0x015A, 0x412C, 0x4126, 0x412F, 0x421F, 0x2126):
            with self.subTest(op=hex(op)):
                self.assertEqual(self.bras([op, 0x0009]), set())          # r1, l'écart
        for op in (0x7004, 0xC901, 0x8452, 0x6023, 0x6206, 0x0029, 0x300C):
            with self.subTest(op=hex(op)):
                self.assertEqual(self.bras([0x0009], avant=[op, 0x0009]), set())  # r0, la table

    def test_registre_seulement_lu(self):
        for op in (0x2122, 0x1124, 0x3120, 0x2128, 0x4111, 0x6213, 0x0126, 0x410A, 0xF12A, 0x412A, 0x4115, 0x411E):
            with self.subTest(op=hex(op)):
                self.assertEqual(self.bras([op, 0x0009]), {0x20, 0x24, 0x28})

    def test_un_saut_entre_les_deux(self):
        for op in (0x8900, 0x8B00, 0x8D00, 0xA000, 0xB000, 0x420B, 0x422B, 0x000B, 0x002B, 0xC310):
            with self.subTest(op=hex(op)):
                self.assertEqual(self.bras([op, 0x0009]), set())


def masque(ops, table, constante, ecarts, forme='b', taille=0x80):
    """Les instructions en BASE+0x40, la constante en BASE+0x60, la table où l'on veut."""
    corps = bytearray(b'\x09\0' * (taille // 2))
    corps[0x40:0x40 + 2 * len(ops)] = struct.pack('<%dH' % len(ops), *ops)
    corps[0x60:0x64] = struct.pack('<I', constante)
    corps[table:table + struct.calcsize('<%d%s' % (len(ecarts), forme))] = struct.pack('<%d%s' % (len(ecarts), forme), *ecarts)
    return module.SH4Recompiler(bytes(corps), BASE), 0x40 + 2 * ops.index(0x0023)


class TablesBorneesParUnMasque(unittest.TestCase):
    # and #3,r0 ; mov.l table,r1 ; mov.b @(r0,r1),r0 ; mov #0,r1 ; braf r0 ; mov r4,r0
    CE = [0xC903, 0xD107, 0x001C, 0xE100, 0x0023, 0x6043]

    def bras(self, ops=None, table=0x10, constante=BASE + 0x10, ecarts=(0x18, 6, 12, 18), **k):
        r, braf = masque(ops or self.CE, table, constante, ecarts, **k)
        trouves = r._switch_arms(braf)
        self.assertEqual(trouves, r._literal_jump_table_targets())
        return {x - BASE - braf - 4 for x in trouves}

    def test_windows_ce(self):
        # La table est avant le saut, et vaut ses quatre octets, pas un de plus.
        self.assertEqual(self.bras(ecarts=(0x18, 6, 12, 18, 2)), {0x18, 6, 12, 18})
        self.assertEqual(self.bras(ecarts=(-0x18, 6, 12, 18)), {-0x18, 6, 12, 18})

    def test_shenmue(self):
        # Constante avant le masque, mots, shll r0 ; adresse vue par 0x0C000000.
        ops = [0xD107, 0x6043, 0x205B, 0xC903, 0x4000, 0x001D, 0x0023, 0x0009]
        mots = dict(ecarts=(0x1C, 8, 0x18, 8), forme='h')
        self.assertEqual(self.bras(ops, constante=(BASE + 0x10) & 0x1FFFFFFF, **mots), {0x1C, 8, 0x18})
        self.assertEqual(self.bras([x if x != 0x4000 else 0x0009 for x in ops], **mots), set())
        self.assertEqual(self.bras([0x4000 if x == 0x6043 else x for x in self.CE[:2]] + [0x4000] + self.CE[2:]), set())

    def test_branchement_non_pris_entre_les_deux(self):
        ops = [0xC903, 0x8B20, 0xD106, 0x001C, 0x0023, 0x0009]
        self.assertEqual(self.bras(ops), {0x18, 6, 12, 18})
        self.assertEqual(self.bras([0x8F20 if x == 0x8B20 else x for x in ops]), set())

    def test_rien_de_sur(self):
        self.assertEqual(self.bras([0xC905] + self.CE[1:], ecarts=(6, 8, 10, 12, 14, 16)), set())          # masque qui n'est pas 2^n - 1
        self.assertEqual(self.bras([0x0009] + self.CE[1:]), set())          # pas de masque
        self.assertEqual(self.bras([0xC903, 0x7001] + [0xD106] + self.CE[2:]), set())   # indice changé
        self.assertEqual(self.bras([0xC903, 0xD107, 0x7102] + self.CE[2:]), set())      # table changée
        self.assertEqual(self.bras(ecarts=(0x18, 6, 11, 18)), set())        # un bras impair
        self.assertEqual(self.bras(ecarts=(0x18, 6, 0x7E, 18)), set())      # un bras hors du programme
        self.assertEqual(self.bras(constante=0x3F800000), set())
        self.assertEqual(self.bras(table=0x7E, constante=BASE + 0x7E, ecarts=(6, 12)), set())   # table coupée


if __name__ == '__main__':
    unittest.main()
