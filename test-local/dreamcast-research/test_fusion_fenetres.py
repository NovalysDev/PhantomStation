"""Fenêtres de mémoire apprises qui se recouvrent (apprentissage.Learned.compact_windows).

Données synthétiques : aucun jeu n'est lancé ni compilé."""
import json
import tempfile
import unittest
from pathlib import Path

import apprentissage as a

# Une vraie fonction pour plausible_entry : sts.l pr,@-r15 ; ... ; rts ; nop.
FONCTION = bytes.fromhex('224f') + bytes.fromhex('0900') * 6 + bytes.fromhex('0b000900')


def memoire(taille, graine):
    """Octets variés, avec une fonction plausible tous les 0x400 octets."""
    data = bytearray((i * 7 + graine) & 0xFF for i in range(taille))
    for o in range(0, taille - len(FONCTION), 0x400):
        data[o:o + len(FONCTION)] = FONCTION
    return bytes(data)


def fenetre(learned, base, data, cibles, disque=False):
    nom = f'bloc-{base:08x}{len(learned.blocks):04x}.bin'
    learned.blocks.append({'base': base, 'data': data, 'file': nom, 'targets': set(cibles), 'disc': disque})


class FusionFenetres(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory(prefix='phantom-fusion-')
        self.addCleanup(self.dossier.cleanup)
        self.learned = a.Learned(Path(self.dossier.name))
        self.ram = memoire(0x30000, 3)
        self.base = 0x8C100000

    def tranche(self, debut, fin):
        return self.ram[debut:fin]

    def test_meme_memoire_un_seul_bloc(self):
        fenetre(self.learned, self.base, self.tranche(0, 0x20000), {self.base + 0x400})
        fenetre(self.learned, self.base + 0x8000, self.tranche(0x8000, 0x28000), {self.base + 0x10000})
        fenetre(self.learned, self.base + 0x1000, self.tranche(0x1000, 0x2000), {self.base + 0x1400})
        self.assertEqual(self.learned.compact_windows(), 2)
        self.assertEqual(len(self.learned.blocks), 1)
        b = self.learned.blocks[0]
        self.assertEqual((b['base'], b['data']), (self.base, self.tranche(0, 0x28000)))
        self.assertEqual(b['targets'], {self.base + 0x400, self.base + 0x10000, self.base + 0x1400})
        self.assertFalse(b['disc'])

    def test_memoire_reecrite_reste_separee(self):
        fenetre(self.learned, self.base, self.tranche(0, 0x20000), {self.base + 0x400})
        autre = bytearray(self.tranche(0x8000, 0x28000))
        for o in range(0x8000, 0x8040): autre[o] ^= 0xFF   # le code de la cible 0x10000 a changé
        fenetre(self.learned, self.base + 0x8000, bytes(autre), {self.base + 0x10000})
        self.assertEqual(self.learned.compact_windows(), 0)
        self.assertEqual(len(self.learned.blocks), 2)

    def test_pile_changee_fusionnee(self):
        # Quelques octets de pile changés loin des cibles : même mémoire.
        fenetre(self.learned, self.base, self.tranche(0, 0x20000), {self.base + 0x400})
        autre = bytearray(self.tranche(0x8000, 0x28000))
        for o in range(0x9010, 0x9030): autre[o] ^= 0x5A
        fenetre(self.learned, self.base + 0x8000, bytes(autre), {self.base + 0x10000})
        self.assertEqual(self.learned.compact_windows(), 1)
        self.assertEqual(self.learned.blocks[0]['data'], self.tranche(0, 0x28000))

    def test_difference_dans_le_code_d_une_cible(self):
        fenetre(self.learned, self.base, self.tranche(0, 0x20000), {self.base + 0x400})
        autre = bytearray(self.tranche(0x8000, 0x28000)); autre[0x8010] ^= 0xFF   # 0x10 après la cible 0x10000
        fenetre(self.learned, self.base + 0x8000, bytes(autre), {self.base + 0x10000})
        self.assertEqual(self.learned.compact_windows(), 0)

    def test_trop_de_differences(self):
        fenetre(self.learned, self.base, self.tranche(0, 0x20000), {self.base + 0x400})
        autre = bytearray(self.tranche(0x8000, 0x28000))
        for o in range(0x9000, 0x9000 + 0x18000 // 100): autre[o] ^= 0x5A   # 1 %
        fenetre(self.learned, self.base + 0x8000, bytes(autre), {self.base + 0x10000})
        self.assertEqual(self.learned.compact_windows(), 0)

    def test_disque_et_fenetre_jamais_fusionnes(self):
        fenetre(self.learned, self.base, self.tranche(0, 0x20000), {self.base + 0x400}, disque=True)
        fenetre(self.learned, self.base + 0x8000, self.tranche(0x8000, 0x28000), {self.base + 0x10000})
        self.assertEqual(self.learned.compact_windows(), 0)

    def test_fenetres_de_programme_recharge_fusionnees(self):
        # Rainbow Six : fenêtres « programme » (confiance disque) décalées.
        fenetre(self.learned, self.base, self.tranche(0, 0x20000), {self.base + 0x400}, disque=True)
        fenetre(self.learned, self.base + 0x8000, self.tranche(0x8000, 0x28000), {self.base + 0x10000}, disque=True)
        self.assertEqual(self.learned.compact_windows(), 1)
        self.assertEqual(len(self.learned.blocks), 1)
        self.assertTrue(self.learned.blocks[0]['disc'])

    def test_programmes_differents_a_la_meme_adresse(self):
        # Boss de House of the Dead 2 : même adresse, autres octets.
        fenetre(self.learned, self.base, self.tranche(0, 0x10000), {self.base + 0x400}, disque=True)
        fenetre(self.learned, self.base, memoire(0x10000, 9), {self.base + 0x400}, disque=True)
        self.assertEqual(self.learned.compact_windows(), 0)

    def test_fenetres_qui_se_touchent_seulement(self):
        fenetre(self.learned, self.base, self.tranche(0, 0x10000), {self.base + 0x400})
        fenetre(self.learned, self.base + 0x10000, self.tranche(0x10000, 0x20000), {self.base + 0x10400})
        self.assertEqual(self.learned.compact_windows(), 0)

    def test_fusion_enregistree_et_relue(self):
        fenetre(self.learned, self.base, self.tranche(0, 0x20000), {self.base + 0x400})
        fenetre(self.learned, self.base + 0x8000, self.tranche(0x8000, 0x28000), {self.base + 0x10000})
        self.learned.compact_windows(); self.learned.save()
        relu = a.Learned(Path(self.dossier.name))
        self.assertEqual(len(relu.blocks), 1)
        profil = json.loads((Path(self.dossier.name) / 'profil.json').read_text(encoding='utf-8'))
        self.assertEqual(profil['blocs'][0]['taille'], 0x28000)

    def test_une_nouvelle_fenetre_rejoint_le_bloc(self):
        fenetre(self.learned, self.base, self.tranche(0, 0x20000), {self.base + 0x400})
        essai = Path(self.dossier.name) / 'essai'; essai.mkdir()
        (essai / 'bloc-000.bin').write_bytes(self.tranche(0x8000, 0x28000))
        (essai / 'appels.txt').write_text(
            f'bloc 0x{self.base + 0x18000:08X} 0x8C010000 0x{self.base + 0x8000:08X} 0x00020000 bloc-000.bin fenetre\n',
            encoding='ascii')
        self.assertEqual(self.learned.merge_run(essai, 0x8C020000), 1)
        self.assertEqual(len(self.learned.blocks), 1)
        self.assertIn(self.base + 0x18000, self.learned.blocks[0]['targets'])


if __name__ == '__main__':
    unittest.main()
