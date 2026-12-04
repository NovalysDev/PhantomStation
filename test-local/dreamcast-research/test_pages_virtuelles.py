"""Code d'un processus sous la MMU : capture coupée aux pages contiguës.

Windows CE pose une DLL relocalisée en pages copiées par processus, ailleurs en
mémoire physique (Sega Rally 2 : ses pages 0x01C46000 et 0x01C47000 en
0x0CD3F000 et 0x0CD3E000). Une capture linéaire de la mémoire physique
traduisait à leur place d'autres pages, et la garde refusait ce code à chaque
appel. L'enregistreur (pal-prototype/learn.c) ne garde que les pages où
virtuel et physique avancent ensemble, et note l'adresse virtuelle du début ;
apprentissage.py range ces blocs à part et leur laisse seuls cette mémoire.

Mémoire et code SH-4 entièrement synthétiques : aucun jeu ni BIOS."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

import apprentissage as learn

LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'
# sts.l pr,@-r15 ; nop x6 ; rts ; nop : une entrée plausible, en ligne comme du disque.
FONCTION = bytes.fromhex('224f') + bytes.fromhex('0900') * 6 + bytes.fromhex('0b000900')

HARNAIS = r'''
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if(!(x)){fprintf(stderr,"ligne %d : %s\n",__LINE__,#x);exit(1);} } while(0)
'''

PRINCIPAL = r'''
void phantom_unresolved(SH4CPU *);
void phantom_learn_set_boot(uint32_t);
int phantom_learned_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
int phantom_original_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
static SH4CPU *jeu;
static int lectures;
/* Table des pages du système : 0x01C42000 y est, absente du TLB. */
static int table_des_pages(SH4CPU *c, uint32_t va, uint32_t *p) {
    CHECK(c != jeu);                     /* une copie, jamais l'état du jeu */
    lectures++;
    if ((va & ~0xFFFu) == 0x01C42000u) { *p = 0x0CD42000u | (va & 0xFFFu); return 1; }
    return 0;
}
static void page(SH4CPU *c, unsigned i, uint32_t va, uint32_t pa) {
    /* 4 Ko (SZ0), PR=3 (lecture en mode utilisateur), V, D. */
    c->mmucr = 1u | (i << 10); c->pteh = va; c->ptel = pa | 0x174u; sh4_ldtlb(c);
}
int main(void) {
    static uint8_t ram[16u << 20];
    SH4CPU c; memset(&c, 0, sizeof c); jeu = &c;
    c.ram = ram; c.ram_size = sizeof ram; c.sr = SR_MD; c.pr = 0x01C44EF6u;
    phantom_learn_set_boot(0x10000);
    const uint32_t va[] = {0x01C43000u, 0x01C44000u, 0x01C45000u, 0x01C46000u, 0x01C47000u};
    const uint32_t pa[] = {0x0CD43000u, 0x0CD44000u, 0x0CD45000u, 0x0CD3F000u, 0x0CD3E000u};
    for (unsigned i = 0; i < 5; i++) page(&c, i, va[i], pa[i]);
    c.mmucr = 1u; c.sr = 0;              /* processus en mode utilisateur */
    for (uint32_t o = 0x0CD3E000u; o < 0x0CD48000u; o += 0x40u)
        memcpy(ram + (o - 0x0C000000u), "\x22\x4f\x09\x00\x09\x00\x09\x00\x09\x00\x09\x00\x09\x00\x0b\x00\x09\x00", 18);
    uint32_t tlb[64 * 3]; memcpy(tlb, c.utlb_addr, sizeof c.utlb_addr);
    memcpy(tlb + 64, c.utlb_data1, sizeof c.utlb_data1); memcpy(tlb + 128, c.utlb_data2, sizeof c.utlb_data2);
    uint32_t pteh = c.pteh, ptel = c.ptel, tea = c.tea;

    /* 1. Avec la table des pages : 0x01C42000..0x01C45FFF. */
    sh4_mmu_walk_hook = table_des_pages;
    c.pc = 0x01C44500u; phantom_unresolved(&c);
    CHECK(lectures > 0);
    /* 2. Sans elle, la page absente du TLB arrête la capture : 0x01C43000.. */
    sh4_mmu_walk_hook = 0;
    c.pc = 0x01C45040u; c.pr = 0x01C45174u; phantom_unresolved(&c);
    /* 3. Une page posée ailleurs n'est pas suivie : 0x01C46000 seule. */
    sh4_mmu_walk_hook = table_des_pages;
    c.pc = 0x01C46100u; c.pr = 0x01C450BEu; phantom_unresolved(&c);
    /* 4. Sans la MMU, la fenêtre reste linéaire et sans 8e champ. */
    c.mmucr = 0; c.sr = SR_MD;
    c.pc = 0x8CD44580u; c.pr = 0x8C012990u; phantom_unresolved(&c);

    /* L'état MMU du jeu n'a pas changé (le compteur URC mis à part, que la
     * recherche de la cible avançait déjà). */
    CHECK(!memcmp(tlb, c.utlb_addr, sizeof c.utlb_addr));
    CHECK(!memcmp(tlb + 64, c.utlb_data1, sizeof c.utlb_data1));
    CHECK(!memcmp(tlb + 128, c.utlb_data2, sizeof c.utlb_data2));
    CHECK(c.pteh == pteh && c.ptel == ptel && c.tea == tea);
    puts("PASS"); return 0;
}
'''


def bloc(base, data, cibles, disque=False, virtuel=None):
    b = {'base': base, 'data': data, 'file': learn._nom_bloc(base, data, virtuel),
         'targets': set(cibles), 'disc': disque}
    if virtuel is not None: b['virtuel'] = virtuel
    return b


def memoire(taille, graine=0):
    data = bytearray((i * 7 + graine) & 0xFF for i in range(taille))
    for o in range(0, taille - len(FONCTION), 0x40):
        data[o:o + len(FONCTION)] = FONCTION
    return bytes(data)


def releve(dossier, lignes):
    """Un relevé d'essai : lignes (cible, début, octets, origine, virtuel ou None)."""
    dossier.mkdir(parents=True, exist_ok=True)
    texte = []
    for i, (cible, debut, data, origine, virtuel) in enumerate(lignes):
        (dossier / f'bloc-{i:03d}.bin').write_bytes(data)
        texte.append(f'bloc 0x{cible:08X} 0x01C44EF6 0x{debut:08X} 0x{len(data):08X} bloc-{i:03d}.bin {origine}'
                     + (f' 0x{virtuel:08X}' if virtuel is not None else ''))
    (dossier / 'appels.txt').write_text('\n'.join(texte) + '\n', encoding='ascii')


class Enregistreur(unittest.TestCase):
    @unittest.skipUnless(CLANG.is_file(), 'compilateur natif requis')
    def test_la_capture_suit_les_pages_contigues_vues_par_l_adresse_virtuelle(self):
        coeur = (LAB / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')
        debut = coeur.index('/* MMU primitives:')
        fin = coeur.index('/* End MMU primitives. */', debut) + len('/* End MMU primitives. */')
        with tempfile.TemporaryDirectory(prefix='phantom-pages-virtuelles-') as temporaire:
            dossier = Path(temporaire)
            (dossier / 'pages.c').write_text(HARNAIS + coeur[debut:fin] + PRINCIPAL, encoding='utf-8')
            env = dict(os.environ, TEMP=str(dossier), TMP=str(dossier),
                       PHANTOM_DC_LEARN_DIR=str(dossier / 'releve'))
            construit = subprocess.run([str(CLANG), '-std=c11', '-Wall', '-I', str(LAB / 'dcrecomp/include'),
                                        str(dossier / 'pages.c'), str(LAB / 'pal-prototype/learn.c'),
                                        '-o', str(dossier / 'pages.exe')],
                                       capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(construit.returncode, 0, construit.stdout + construit.stderr)
            lance = subprocess.run([str(dossier / 'pages.exe')], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(lance.returncode, 0, lance.stdout + lance.stderr)
            self.assertIn('PASS', lance.stdout)
            lignes = [l.split() for l in (dossier / 'releve/appels.txt').read_text(encoding='ascii').splitlines()]
            vus = [(int(l[1], 16), int(l[3], 16), int(l[4], 16), l[6], l[7] if len(l) > 7 else None) for l in lignes]
            self.assertEqual(vus, [
                (0x8CD44500, 0x8CD42000, 0x4000, 'fenetre', '0x01C42000'),
                (0x8CD45040, 0x8CD43000, 0x3000, 'fenetre', '0x01C43000'),
                (0x8CD3F100, 0x8CD3F000, 0x1000, 'fenetre', '0x01C46000'),
                (0x8CD44580, 0x8CD24580, 0x60000, 'fenetre', None),
            ])
            for l in lignes:
                taille = int(l[4], 16)
                self.assertEqual((dossier / 'releve' / l[5]).stat().st_size, taille)
            self.assertTrue(learn._valid_learning_records(dossier / 'releve', b''))
            appris = learn.Learned(dossier / 'profil')
            self.assertEqual(appris.merge_run(dossier / 'releve', 0x8C020000), 4)
            virtuels = sorted((b['base'], len(b['data']), b['virtuel'])
                              for b in appris.blocks if b.get('virtuel') is not None)
            # 0x01C42000 et 0x01C43000 : même disposition, même mémoire -> un bloc.
            self.assertEqual(virtuels, [(0x8CD3F000, 0x1000, 0x01C46000), (0x8CD42000, 0x4000, 0x01C42000)])


class Rangement(unittest.TestCase):
    def setUp(self):
        self.temporaire = tempfile.TemporaryDirectory(prefix='phantom-rangement-pages-')
        self.racine = Path(self.temporaire.name)

    def tearDown(self):
        self.temporaire.cleanup()

    def test_la_region_virtuelle_est_retiree_du_programme_vu_en_ligne(self):
        """Une seule traduction par adresse : le programme du disque est coupé
        autour des pages du processus, et garde ses entrées de part et d'autre."""
        appris = learn.Learned(self.racine / 'profil')
        programme = memoire(0x10000)
        appris.blocks.append(bloc(0x8CD40000, programme, {0x8CD40040, 0x8CD444C0, 0x8CD4C000}, disque=True))
        pages = programme[0x2000:0x6000]
        releve(self.racine / 'essai', [(0x8CD44500, 0x8CD42000, pages, 'fenetre', 0x01C42000)])
        self.assertEqual(appris.merge_run(self.racine / 'essai', 0x8C020000), 1)
        par_base = {b['base']: b for b in appris.blocks}
        self.assertEqual(sorted(par_base), [0x8CD40000, 0x8CD42000, 0x8CD46000])
        virtuel = par_base[0x8CD42000]
        self.assertEqual((virtuel['virtuel'], len(virtuel['data'])), (0x01C42000, 0x4000))
        # Mêmes octets que le programme du disque : même confiance, et ses
        # entrées dans la région passent au bloc virtuel.
        self.assertTrue(virtuel['disc'])
        self.assertEqual(virtuel['targets'], {0x8CD44500, 0x8CD444C0})
        self.assertEqual((len(par_base[0x8CD40000]['data']), par_base[0x8CD40000]['targets']), (0x2000, {0x8CD40040}))
        self.assertEqual((len(par_base[0x8CD46000]['data']), par_base[0x8CD46000]['targets']), (0xA000, {0x8CD4C000}))
        for b in appris.blocks:
            if b is not virtuel:
                fin = b['base'] + len(b['data'])
                self.assertTrue(fin <= 0x8CD42000 or b['base'] >= 0x8CD46000)
        # Ce que le jeu fait à nouveau dans ces pages va au bloc virtuel.
        releve(self.racine / 'essai2', [(0x8CD44580, 0x8CD42000, pages, 'fenetre', 0x01C42000),
                                        (0x8CD44580, 0x8CD42000, pages, 'fenetre', 0x03C42000)])
        self.assertEqual(appris.merge_run(self.racine / 'essai2', 0x8C020000), 1)
        self.assertEqual(len([b for b in appris.blocks if b.get('virtuel') is not None]), 1)
        self.assertIn(0x8CD44580, virtuel['targets'])

    def test_autre_disposition_bloc_a_part_et_jamais_fusionne(self):
        appris = learn.Learned(self.racine / 'profil')
        pages = memoire(0x3000)
        releve(self.racine / 'essai', [(0x8CD42040, 0x8CD42000, pages, 'fenetre', 0x01C42000),
                                       (0x8CD43040, 0x8CD43000, pages[0x1000:], 'fenetre', 0x00523000)])
        self.assertEqual(appris.merge_run(self.racine / 'essai', 0x8C020000), 2)
        self.assertEqual(sorted((b['base'], b['virtuel']) for b in appris.blocks),
                         [(0x8CD42000, 0x01C42000), (0x8CD43000, 0x00523000)])
        # Même disposition, pages voisines aux mêmes octets : un seul bloc.
        releve(self.racine / 'essai2', [(0x8CD44040, 0x8CD43000, memoire(0x3000)[0x1000:] + memoire(0x1000, 5),
                                         'fenetre', 0x01C43000)])
        appris.merge_run(self.racine / 'essai2', 0x8C020000)
        meme = [b for b in appris.blocks if learn._classe(b) == learn._classe({'base': 0x8CD42000, 'virtuel': 0x01C42000})]
        self.assertEqual([(b['base'], len(b['data'])) for b in meme], [(0x8CD42000, 0x4000)])
        self.assertEqual(meme[0]['targets'], {0x8CD42040, 0x8CD44040})

    def test_enregistre_puis_relu_avec_son_adresse_virtuelle(self):
        appris = learn.Learned(self.racine / 'profil')
        pages = memoire(0x2000)
        releve(self.racine / 'essai', [(0x8CD42040, 0x8CD42000, pages, 'disque', 0x01C42000)])
        appris.merge_run(self.racine / 'essai', 0x8C020000)
        appris.save()
        profil = json.loads((self.racine / 'profil/profil.json').read_text(encoding='utf-8'))
        self.assertEqual(profil['blocs'][0]['virtuel'], '0x01C42000')
        self.assertNotEqual(profil['blocs'][0]['fichier'], learn._nom_bloc(0x8CD42000, pages))
        relu = learn.Learned(self.racine / 'profil')
        self.assertEqual([(b['base'], b['virtuel'], b['targets']) for b in relu.blocks],
                         [(0x8CD42000, 0x01C42000, {0x8CD42040})])
        self.assertTrue(learn._retry_cache_paths_valid(self.racine / 'profil'))
        profil['blocs'][0]['virtuel'] = 'pas une adresse'
        (self.racine / 'profil/profil.json').write_text(json.dumps(profil), encoding='utf-8')
        self.assertFalse(learn._retry_cache_paths_valid(self.racine / 'profil'))

    def test_un_jeu_compile_rapporte_ses_blocs_virtuels(self):
        source = learn.Learned(self.racine / 'source')
        pages = memoire(0x2000)
        releve(self.racine / 'essai', [(0x8CD42040, 0x8CD42000, pages, 'disque', 0x01C42000)])
        source.merge_run(self.racine / 'essai', 0x8C020000)
        source.save()
        paquet = self.racine / 'jeu.zip'
        with zipfile.ZipFile(paquet, 'w') as z:
            z.writestr('apprentissage/disque.txt', 'abc')
            z.write(self.racine / 'source/profil.json', 'apprentissage/profil.json')
            for b in source.blocks:
                z.write(self.racine / 'source' / b['file'], 'apprentissage/' + b['file'])
        cible = learn.Learned(self.racine / 'cible')
        self.assertEqual(learn.fusionner_paquet(cible, paquet, 'abc'), 1)
        self.assertEqual([(b['base'], b['virtuel']) for b in cible.blocks], [(0x8CD42000, 0x01C42000)])

    def test_le_releve_d_un_essai_verifie_l_adresse_virtuelle(self):
        pages = memoire(0x1000)
        for virtuel, valide in ((0x01C42000, True), (0x8CD42000, False), (0x01C42010, False)):
            with self.subTest(virtuel=hex(virtuel)):
                dossier = self.racine / f'essai-{virtuel:08x}'
                releve(dossier, [(0x8CD42040, 0x8CD42000, pages, 'fenetre', virtuel)])
                self.assertEqual(learn._valid_learning_records(dossier, b''), valide)
        dossier = self.racine / 'essai-texte'
        releve(dossier, [(0x8CD42040, 0x8CD42000, pages, 'fenetre', None)])
        texte = (dossier / 'appels.txt').read_text(encoding='ascii').strip() + ' virtuel\n'
        (dossier / 'appels.txt').write_text(texte, encoding='ascii')
        self.assertFalse(learn._valid_learning_records(dossier, b''))


if __name__ == '__main__':
    unittest.main()
