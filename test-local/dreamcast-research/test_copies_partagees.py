"""Cent fonctions inconnues d'un même niveau tiennent dans une seule copie de la mémoire.

Depuis l'interpréteur (interprete.c), un niveau jamais vu s'exécute et appelle
des centaines de fonctions inconnues. L'enregistreur prenait une copie de la
mémoire pour chacune et s'arrêtait à 48 : le reste n'était pas appris.
Vrai learn.c, vraie importation ; aucun jeu n'est lancé."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import apprentissage
from test_learning_low_ram import HEADER, CLANG, LAB

LEARN = Path(os.environ.get('PHANTOM_TEST_LEARN') or LAB / 'pal-prototype/learn.c')
PROBE = r'''#include <stdlib.h>
#include <string.h>
#include "recompiler/sh4_cpu.h"
Sh4MmuResult sh4_mmu_translate(SH4CPU *c,uint32_t a,Sh4MmuAccess k,uint32_t *p) { (void)k; *p = (a & 0xFFFFFu) | c->r[14]; return SH4_MMU_OK; }
void phantom_unresolved(SH4CPU *cpu);
void phantom_replaced_boot(SH4CPU *cpu);
int phantom_learned_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
int phantom_original_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
void phantom_learn_set_boot(uint32_t size);
void phantom_learn_note_gd(uint32_t dest, uint32_t bytes);
static SH4CPU cpu;
static uint16_t *mot(uint32_t a) { return (uint16_t *)(cpu.ram + ((a & 0x1FFFFFFFu) - 0x0C000000u)); }
/* Un programme de n fonctions de 16 octets, et au début un bsr vers chacune. */
static void programme(uint32_t base, int n, unsigned valeur) {
    uint32_t f = base + 4u * (unsigned)n + 16u;
    for (int i = 0; i < n; i++) {
        uint32_t a = base + 4u * (unsigned)i, c = f + 16u * (unsigned)i;
        *mot(a) = (uint16_t)(0xB000u | ((c - a - 4u) / 2u & 0xFFFu)); *mot(a + 2) = 9;
        *mot(c) = 0x4F22; *mot(c + 2) = (uint16_t)(0xE000u | valeur); *mot(c + 4) = 0x4F26; *mot(c + 6) = 0x000B; *mot(c + 8) = 9;
    }
}
static void appelle(uint32_t a) { cpu.pc = a; cpu.pr = 0x8C010020; phantom_unresolved(&cpu); }
#define F(base, n, i) ((base) + 4u * (n) + 16u + 16u * (unsigned)(i))
int main(void) {
    cpu.ram_size = 16u << 20; cpu.ram = calloc(1, cpu.ram_size); if (!cpu.ram) return 2;
    phantom_learn_set_boot(0x10000);
'''


@unittest.skipUnless(CLANG.is_file(), 'Windows C compiler unavailable')
class CopiesPartagees(unittest.TestCase):
    def lance(self, corps):
        dossier = tempfile.TemporaryDirectory(prefix='phantom-copies-')
        self.addCleanup(dossier.cleanup)
        racine = Path(dossier.name)
        (racine / 'recompiler').mkdir()
        (racine / 'recompiler/sh4_cpu.h').write_text(HEADER, encoding='utf-8')
        (racine / 'probe.c').write_text(PROBE + corps + '\n    return 0;\n}\n', encoding='utf-8')
        env = dict(os.environ, PHANTOM_DC_LEARN_DIR=str(racine / 'notes'), TEMP=str(racine), TMP=str(racine))
        subprocess.run([str(CLANG), '-std=gnu11', '-I', str(racine), str(LEARN), str(racine / 'probe.c'),
                        '-o', str(racine / 'probe.exe')], check=True, capture_output=True, env=env)
        subprocess.run([str(racine / 'probe.exe')], check=True, capture_output=True, env=env)
        lignes = [l.split() for l in (racine / 'notes/appels.txt').read_text(encoding='ascii').splitlines()]
        copies = sorted(p.name for p in (racine / 'notes').glob('bloc-*.bin'))
        self.assertEqual(sorted({l[5] for l in lignes}), copies)
        appris = apprentissage.Learned(racine / 'profil')
        nouveaux = appris.merge_run(racine / 'notes', 0x8C020000)
        return lignes, copies, appris, nouveaux

    def test_tout_un_niveau_dans_une_copie_et_tout_est_appris(self):
        lignes, copies, appris, nouveaux = self.lance('''
    programme(0x8C500000u, 300, 5); phantom_learn_note_gd(0x0C500000u, 0x4000u);
    for (int i = 0; i < 300; i++) appelle(F(0x8C500000u, 300, i));''')
        self.assertEqual((len(lignes), copies, nouveaux), (300, ['bloc-000.bin'], 300))
        self.assertEqual(len(appris.blocks), 1)
        self.assertEqual(len(appris.blocks[0]['targets']), 300)

    def test_meme_chose_pour_un_programme_deplie_en_memoire(self):
        # Pas de lecture du disque à cet endroit : une fenêtre autour de l'appel.
        lignes, copies, appris, nouveaux = self.lance('''
    programme(0x8C500000u, 300, 5);
    for (int i = 0; i < 300; i++) appelle(F(0x8C500000u, 300, i));''')
        self.assertEqual((len(lignes), copies, nouveaux), (300, ['bloc-000.bin'], 300))
        self.assertTrue(all(l[6] == 'fenetre' for l in lignes))

    def test_le_niveau_suivant_a_la_meme_adresse_a_sa_copie(self):
        lignes, copies, appris, nouveaux = self.lance('''
    for (int niveau = 0; niveau < 3; niveau++) {
        programme(0x8C500000u, 20, 5u + (unsigned)niveau);
        for (int i = 0; i < 20; i++) appelle(F(0x8C500000u, 20, i));
    }''')
        self.assertEqual((len(lignes), len(copies), nouveaux), (60, 3, 60))
        self.assertEqual(sorted(len(b['targets']) for b in appris.blocks), [20, 20, 20])

    def test_apres_48_copies_les_fonctions_des_copies_sont_encore_notees(self):
        lignes, copies, appris, nouveaux = self.lance('''
    for (int k = 0; k < 60; k++) { programme(0x8C100000u + 0x80000u * (unsigned)(k % 12) , 4, (unsigned)k); appelle(F(0x8C100000u + 0x80000u * (unsigned)(k % 12), 4, 0)); }
    programme(0x8C100000u, 4, 36u); appelle(F(0x8C100000u, 4, 1));''')
        self.assertEqual(len(copies), 48)
        self.assertEqual(len(lignes), 49)
        self.assertEqual(lignes[-1][5], 'bloc-036.bin')

    def test_au_bord_d_une_fenetre_la_fonction_a_sa_propre_copie(self):
        # La fenêtre s'arrête 0x40000 plus loin : la fonction pourrait y être coupée.
        lignes, copies, _, _ = self.lance('''
    programme(0x8C500000u, 4, 5); programme(0x8C53FF00u, 4, 6);
    appelle(F(0x8C500000u, 4, 0)); appelle(F(0x8C53FF00u, 4, 0));''')
        self.assertEqual(len(copies), 2)

    def test_une_fin_de_programme_du_disque_est_complete(self):
        lignes, copies, _, nouveaux = self.lance('''
    programme(0x8C500000u, 4, 5); phantom_learn_note_gd(0x0C500000u, 4u * 4u + 16u + 4u * 16u);
    appelle(F(0x8C500000u, 4, 0)); appelle(F(0x8C500000u, 4, 3));''')
        self.assertEqual((len(copies), nouveaux), (1, 2))

    def test_un_programme_remplace_ne_se_range_pas_avec_un_autre(self):
        lignes, copies, _, _ = self.lance('''
    programme(0x8C010000u, 8, 5);
    cpu.pr = 0x8C010020u; cpu.pc = F(0x8C010000u, 8, 0); phantom_replaced_boot(&cpu);
    cpu.pc = F(0x8C010000u, 8, 1); phantom_replaced_boot(&cpu);
    programme(0x8C030000u, 8, 5); appelle(F(0x8C030000u, 8, 0));''')
        self.assertEqual([l[6] for l in lignes], ['programme', 'programme', 'fenetre'])
        self.assertEqual(len(copies), 2)

    def test_sous_la_mmu_une_autre_adresse_virtuelle_a_sa_copie(self):
        # Même mémoire physique vue par deux processus : deux dispositions.
        lignes, copies, _, _ = self.lance('''
    programme(0x8C500000u, 8, 5); cpu.mmucr = 1; cpu.r[14] = 0x0C500000u;
    appelle(F(0x00400000u, 8, 0)); appelle(F(0x00400000u, 8, 1)); appelle(F(0x00600000u, 8, 2));''')
        self.assertEqual([l[5] for l in lignes], ['bloc-000.bin', 'bloc-000.bin', 'bloc-001.bin'])


if __name__ == '__main__':
    unittest.main()
