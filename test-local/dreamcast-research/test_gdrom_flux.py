"""Lectures GD-ROM en flux (commandes 38 et 39) dans le vrai BIOS émulé.

Reprend le harnais de test_bios_gd2.py (secteurs inventés : octet i du
secteur lba = lba + i). Un pilote simulé fait ce que fait celui de Windows CE
(wsegacd.dll) : il attend STREAMING, puis prend les données morceau par
morceau par REQ_DMA / CHECK_DMA, ou par un rappel PIO qui demande CHECK_PIO
puis REQ_PIO. Aucun jeu."""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
LAB = Path(os.environ.get('PHANTOM_DC_LAB', HERE))
BIOS = LAB / 'pal-prototype/dc_bios.c'
bundled = LAB.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))

FIXTURE = r'''
#include <stdlib.h>
/* Pilote simulé ; RAPPEL est l'adresse de son rappel PIO. */
enum { RAPPEL = 0x8c007000u, CONTEXTE = 0x77u, PARAMS = 0x8c003000u, STAT = 0x8c003100u,
       SORTIE = 0x8c003200u, MORCEAU = 0x8c003300u, DEST = 0x8c040000u, TAILLE = 1000u };
static unsigned rappels, profondeur, profondeur_max, morceaux, requete, notes;
static uint32_t position;
void phantom_learn_note_gd(uint32_t dest, uint32_t bytes) { (void)dest; notes += bytes; }
static uint32_t appel(SH4CPU *c, uint32_t r4, uint32_t r5, uint32_t fonction) {
    c->r[4] = r4; c->r[5] = r5; call(c, BIOS_ENTRY_GDROM2, fonction); return c->r[0];
}
/* 0x01DB1878 de wsegacd.dll : CHECK_PIO, puis le morceau suivant ou fin. */
static void morceau_pio(SH4CPU *c) {
    if (appel(c, requete, SORTIE, 13) != 0) return;
    uint32_t reste = sh4_read32(c, SORTIE);
    if (!reste) { appel(c, 0, 0, 11); return; }
    uint32_t n = reste < TAILLE ? reste : TAILLE;
    sh4_write32(c, MORCEAU, DEST + position); sh4_write32(c, MORCEAU + 4, n);
    ++morceaux;
    if (appel(c, requete, MORCEAU, 12) != 0) { printf("REQ_PIO refuse\n"); exit(20); }
    position += n;   /* comme wsegacd.dll : le tampon n'avance qu'après REQ_PIO */
}
void sh4_call_indirect(SH4CPU *cpu) {
    if (cpu->pc != RAPPEL) { harness_call_indirect(cpu); return; }
    if (cpu->r[4] != CONTEXTE) exit(21);
    ++rappels; if (++profondeur > profondeur_max) profondeur_max = profondeur;
    uint32_t pr = cpu->pr;
    morceau_pio(cpu);
    cpu->pr = pr; --profondeur;
}
static int donnees(SH4CPU *c, uint32_t dest, uint32_t fad, uint32_t octets) {
    for (uint32_t i = 0; i < octets; i++) {
        uint32_t lba = fad - 150 + i / 2048;
        if (sh4_read8(c, dest + i) != (uint8_t)(lba + i % 2048)) { printf("octet %u faux\n", i); return 0; }
    }
    return 1;
}
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    unsigned mode = (unsigned)strtoul(argv[1], 0, 10);
    SH4CPU c = {0}; c.ram = ram; c.ram_size = sizeof ram; c.ram_mask = sizeof ram - 1; c.pr = 0x8c123456;
    sh4_bios_install_vectors(&c); call(&c, BIOS_ENTRY_GDROM2, 3);
    if (mode == 0) {                       /* PIO : 3 secteurs, morceaux de 1000 octets */
        sh4_write32(&c, PARAMS, 45166); sh4_write32(&c, PARAMS + 4, 3); sh4_write32(&c, PARAMS + 8, 0);
        requete = appel(&c, 39, PARAMS, 0);
        if ((int)appel(&c, requete, STAT, 1) != 3 || sh4_read32(&c, STAT + 8)) return 10;
        appel(&c, RAPPEL, CONTEXTE, 11);
        morceau_pio(&c);                    /* le pilote fait le premier */
        if (rappels) return 16;             /* jamais pendant ce REQ_PIO */
        call(&c, BIOS_ENTRY_GDROM2, 2);     /* ExecServer : les rappels arrivent */
        printf("pio morceaux=%u rappels=%u profondeur=%u\n", morceaux, rappels, profondeur_max);
        if (morceaux != 7 || rappels != 7 || profondeur_max != 1 || position != 3 * 2048) return 11;
        if (!donnees(&c, DEST, 45166, 3 * 2048)) return 12;
        if ((int)appel(&c, requete, STAT, 1) != 2 || sh4_read32(&c, STAT + 8) != 3 * 2048) return 13;
        /* Fini : « terminé » à chaque question (le pilote demande deux fois),
         * avec ses octets, même après la commande suivante ; plus rien après
         * InitSystem. */
        if ((int)appel(&c, requete, STAT, 1) != 2) return 14;
        if (stream_dma_ends || command_ends < 2 || read_count != 3 || notes != 3 * 2048) return 15;
        uint32_t suivante = appel(&c, 24, 0, 0);
        sh4_write32(&c, STAT + 8, 0);
        if ((int)appel(&c, requete, STAT, 1) != 2 || sh4_read32(&c, STAT + 8) != 3 * 2048) return 17;
        /* La commande suivante garde sa transition propre. */
        if ((int)appel(&c, suivante, STAT, 1) != 1 || (int)appel(&c, suivante, STAT, 1) != 2
                || appel(&c, suivante, STAT, 1) != 0) return 18;
        if ((int)appel(&c, requete, STAT, 1) != 2) return 19;
        call(&c, BIOS_ENTRY_GDROM2, 3);
        if (appel(&c, requete, STAT, 1) != 0) return 22;
    } else if (mode == 1) {                /* DMA : 2 secteurs, 3000 puis le reste */
        sh4_write32(&c, PARAMS, 45170); sh4_write32(&c, PARAMS + 4, 2); sh4_write32(&c, PARAMS + 8, 0);
        requete = appel(&c, 38, PARAMS, 0);
        if ((int)appel(&c, requete, STAT, 1) != 3) return 30;
        sh4_write32(&c, MORCEAU, 0x0c040000u); sh4_write32(&c, MORCEAU + 4, 3000);
        if (appel(&c, requete, MORCEAU, 6) != 0 || stream_dma_ends != 1) return 31;
        if (appel(&c, requete, SORTIE, 7) != 0 || sh4_read32(&c, SORTIE) != 4096 - 3000) return 32;
        if ((int)appel(&c, requete, STAT, 1) != 3 || sh4_read32(&c, STAT + 8) != 3000) return 33;
        sh4_write32(&c, MORCEAU, 0x0c040000u + 3000); sh4_write32(&c, MORCEAU + 4, 4096 - 3000);
        if (appel(&c, requete, MORCEAU, 6) != 0 || stream_dma_ends != 2) return 34;
        if (appel(&c, requete, SORTIE, 7) != 0 || sh4_read32(&c, SORTIE) != 0) return 35;
        if (!donnees(&c, DEST, 45170, 4096) || notes != 4096) return 36;
        if ((int)appel(&c, requete, STAT, 1) != 2 || (int)appel(&c, requete, STAT, 1) != 2) return 37;
        appel(&c, 24, 0, 0);
        if ((int)appel(&c, requete, STAT, 1) != 2 || sh4_read32(&c, STAT + 8) != 4096) return 38;
        call(&c, BIOS_ENTRY_GDROM2, 3);
        if (appel(&c, requete, STAT, 1) != 0) return 39;
        printf("dma fins=%u\n", stream_dma_ends);
    } else if (mode == 2) {                /* requêtes fausses, abandon */
        sh4_write32(&c, MORCEAU, DEST); sh4_write32(&c, MORCEAU + 4, 16);
        if ((int)appel(&c, 5, MORCEAU, 6) != -1) return 40;          /* aucun flux */
        sh4_write32(&c, PARAMS, 45166); sh4_write32(&c, PARAMS + 4, 1); sh4_write32(&c, PARAMS + 8, 0);
        requete = appel(&c, 38, PARAMS, 0);
        if ((int)appel(&c, requete + 1, MORCEAU, 6) != -1) return 41; /* autre requête */
        sh4_write32(&c, SORTIE, 0xffffffffu);
        if (appel(&c, requete + 1, SORTIE, 7) != 0 || sh4_read32(&c, SORTIE) != 0) return 42;
        if (appel(&c, requete, 0, 8) != 0) return 43;                 /* abandon */
        if ((int)appel(&c, requete, MORCEAU, 6) != -1 || read_count) return 44;
    } else if (mode == 3) {                /* FAD hors du disque : erreur, rien de lu */
        sh4_write32(&c, PARAMS, 100); sh4_write32(&c, PARAMS + 4, 1); sh4_write32(&c, PARAMS + 8, 0);
        requete = appel(&c, 39, PARAMS, 0);
        int a = (int)appel(&c, requete, STAT, 1), b = (int)appel(&c, requete, STAT, 1);
        printf("erreur %d %d\n", a, b);
        if (a != 1 || b != -1 || read_count) return 50;
    } else if (mode == 4) {                /* InitSystem annule le flux ET le rappel différé */
        sh4_write32(&c, PARAMS, 45166); sh4_write32(&c, PARAMS + 4, 2);
        requete = appel(&c, 39, PARAMS, 0);
        appel(&c, RAPPEL, CONTEXTE, 11);
        sh4_write32(&c, MORCEAU, DEST); sh4_write32(&c, MORCEAU + 4, 16);
        if (appel(&c, requete, MORCEAU, 12) != 0 || rappels) return 60;
        appel(&c, 0, 0, 3);
        if (rappels || read_count != 1) return 61;
        if (appel(&c, requete, STAT, 1) != 0) return 62;
        appel(&c, requete, SORTIE, 13);
        if (sh4_read32(&c, SORTIE) || (int)appel(&c, requete, MORCEAU, 12) != -1) return 63;
        /* Le prochain flux ne récupère pas l'ancien rappel. */
        requete = appel(&c, 39, PARAMS, 0);
        if (appel(&c, requete, MORCEAU, 12) != 0) return 64;
        appel(&c, 0, 0, 2);
        if (rappels || read_count != 2) return 65;
    } else if (mode == 5) {                /* Taille non représentable : jamais de faux COMPLETED */
        for (unsigned cmd = 38; cmd <= 39; ++cmd) {
            sh4_write32(&c, PARAMS, 45166); sh4_write32(&c, PARAMS + 4, 0x200000u);
            requete = appel(&c, cmd, PARAMS, 0);
            int a = (int)appel(&c, requete, STAT, 1), b = (int)appel(&c, requete, STAT, 1);
            if (a != 1 || b != -1 || sh4_read32(&c, STAT + 8) || read_count) return 70;
            if (appel(&c, requete, STAT, 1) != 0 || stream_dma_ends || notes) return 71;
        }
    } else if (mode == 6 || mode == 7) {    /* Erreur physique durable, en DMA comme en PIO */
        unsigned dma = mode == 6, transfer_fn = dma ? 6 : 12, check_fn = dma ? 7 : 13;
        sh4_write32(&c, PARAMS, 45166); sh4_write32(&c, PARAMS + 4, 1);
        requete = appel(&c, dma ? 38 : 39, PARAMS, 0); fail_sector = 1;
        sh4_write32(&c, MORCEAU, dma ? 0x0c040000u : DEST); sh4_write32(&c, MORCEAU + 4, 2048);
        unsigned ends_before = command_ends;
        if ((int)appel(&c, requete, MORCEAU, transfer_fn) != -1) return 80;
        for (unsigned n = 0; n < 3; ++n) {
            if ((int)appel(&c, requete, STAT, 1) != -1 || sh4_read32(&c, STAT) != 3 ||
                sh4_read32(&c, STAT + 4) != 0x11 || sh4_read32(&c, STAT + 8)) return 81;
        }
        if ((int)appel(&c, requete, SORTIE, check_fn) != -1 || sh4_read32(&c, SORTIE) != 2048) return 82;
        if (stream_dma_ends || notes || command_ends != ends_before + 1) return 83;
        if ((int)appel(&c, requete, MORCEAU, transfer_fn) != -1 || read_count != 1 ||
            command_ends != ends_before + 1) return 84;
        appel(&c, 24, 0, 0);
        if (appel(&c, requete, STAT, 1) != 0) return 85;
    } else if (mode == 8) {                /* Erreur après un secteur : compteur exact et pas de rejeu */
        memset(ram + 0x40000, 0xa5, 4096);
        sh4_write32(&c, PARAMS, 45166); sh4_write32(&c, PARAMS + 4, 2);
        requete = appel(&c, 38, PARAMS, 0); fail_sector = 2;
        sh4_write32(&c, MORCEAU, 0x0c040000u); sh4_write32(&c, MORCEAU + 4, 4096);
        if ((int)appel(&c, requete, MORCEAU, 6) != -1 || read_count != 2) return 90;
        if ((int)appel(&c, requete, STAT, 1) != -1 || sh4_read32(&c, STAT + 8) != 2048) return 91;
        if ((int)appel(&c, requete, SORTIE, 7) != -1 || sh4_read32(&c, SORTIE) != 2048) return 92;
        if (!donnees(&c, DEST, 45166, 2048) || notes != 2048 || stream_dma_ends || !credits) return 93;
        for (unsigned i = 2048; i < 4096; ++i) if (ram[0x40000 + i] != 0xa5) return 94;
        fail_sector = 0;
        if ((int)appel(&c, requete, MORCEAU, 6) != -1 || read_count != 2) return 95;
        /* Une nouvelle commande peut reprendre, sans décaler les données. */
        sh4_write32(&c, PARAMS, 45170); sh4_write32(&c, PARAMS + 4, 1);
        requete = appel(&c, 38, PARAMS, 0); sh4_write32(&c, MORCEAU + 4, 2048);
        if (appel(&c, requete, MORCEAU, 6) || !donnees(&c, DEST, 45170, 2048)) return 96;
        if (appel(&c, requete, STAT, 1) != 2 || appel(&c, requete, STAT, 1) != 2) return 97;
    } else if (mode == 9 || mode == 10) { /* Un vieux flux ne modifie pas un slot réutilisé. */
        sh4_write32(&c, PARAMS, 45166); sh4_write32(&c, PARAMS + 4, 1);
        requete = appel(&c, 38, PARAMS, 0);
        uint32_t newer = 0;
        /* Une place à la fois : chaque résultat est relevé avant la commande suivante. */
        for (unsigned i = 0; i < 64; ++i) {
            if (newer && ((int)appel(&c, newer, STAT, 1) != 1 || (int)appel(&c, newer, STAT, 1) != 2)) return 99;
            newer = appel(&c, 24, 0, 0);
        }
        if (newer != requete + 64) return 100;
        sh4_write32(&c, MORCEAU, 0x0c040000u); sh4_write32(&c, MORCEAU + 4, 2048);
        if (mode == 10) fail_sector = 1;
        int transfer = (int)appel(&c, requete, MORCEAU, 6);
        if (transfer != (mode == 10 ? -1 : 0)) return 101;
        if ((int)appel(&c, requete, STAT, 1) != (mode == 10 ? -1 : 2)) return 102;
        /* La nouvelle commande garde sa transition et son résultat propres. */
        if ((int)appel(&c, newer, STAT, 1) != 1 || sh4_read32(&c, STAT + 8)) return 103;
        if ((int)appel(&c, newer, STAT, 1) != 2 || sh4_read32(&c, STAT)) return 104;
        if (appel(&c, newer, STAT, 1) != 0) return 105;
    } else if (mode == 11 || mode == 12) { /* Annuler avant de livrer un ancien rappel différé. */
        sh4_write32(&c, PARAMS, 45166); sh4_write32(&c, PARAMS + 4, 2);
        requete = appel(&c, 39, PARAMS, 0); appel(&c, RAPPEL, CONTEXTE, 11);
        sh4_write32(&c, MORCEAU, DEST); sh4_write32(&c, MORCEAU + 4, 16);
        if (appel(&c, requete, MORCEAU, 12) || rappels) return 110;
        if (mode == 11) appel(&c, requete, 0, 8);
        else appel(&c, 0, 0, 11);
        if (rappels || read_count != 1) return 111;
        appel(&c, 0, 0, 2);
        if (rappels || read_count != 1) return 112;
        if (mode == 11) {
            if (appel(&c, requete, SORTIE, 13) || sh4_read32(&c, SORTIE)) return 113;
            if ((int)appel(&c, requete, MORCEAU, 12) != -1) return 114;
        } else {
            if (appel(&c, requete, SORTIE, 13) || sh4_read32(&c, SORTIE) != 4096 - 16) return 115;
        }
    } else if (mode == 13) {               /* Un flux fini ne déteint pas sur la requête qui reprend sa case. */
        sh4_write32(&c, PARAMS, 45170); sh4_write32(&c, PARAMS + 4, 1); sh4_write32(&c, PARAMS + 8, 0);
        requete = appel(&c, 38, PARAMS, 0);
        sh4_write32(&c, MORCEAU, 0x0c040000u); sh4_write32(&c, MORCEAU + 4, 2048);
        if (appel(&c, requete, MORCEAU, 6) != 0 || (int)appel(&c, requete, STAT, 1) != 2) return 120;
        uint32_t newer = 0;
        /* Une place à la fois : chaque résultat est relevé avant la commande suivante. */
        for (unsigned i = 0; i < 64; ++i) {
            if (newer && ((int)appel(&c, newer, STAT, 1) != 1 || (int)appel(&c, newer, STAT, 1) != 2)) return 99;
            newer = appel(&c, 24, 0, 0);
        }
        if (newer != requete + 64) return 121;
        if (appel(&c, requete, STAT, 1) != 0) return 122;
        if ((int)appel(&c, newer, STAT, 1) != 1 || (int)appel(&c, newer, STAT, 1) != 2
                || appel(&c, newer, STAT, 1) != 0) return 123;
    } else if (mode == 14) {               /* Sega Rally 2 : la tâche du pilote redemande après la lecture suivante. */
        sh4_write32(&c, PARAMS, 45166); sh4_write32(&c, PARAMS + 4, 1); sh4_write32(&c, PARAMS + 8, 0);
        requete = appel(&c, 39, PARAMS, 0);
        if ((int)appel(&c, requete, STAT, 1) != 3) return 130;
        sh4_write32(&c, MORCEAU, DEST); sh4_write32(&c, MORCEAU + 4, 2048);
        if (appel(&c, requete, MORCEAU, 12) != 0) return 131;
        if ((int)appel(&c, requete, STAT, 1) != 2) return 132;          /* le demandeur */
        sh4_write32(&c, PARAMS, 45170); sh4_write32(&c, PARAMS + 4, 1); sh4_write32(&c, PARAMS + 8, 0x8c050000u);
        uint32_t lecture = appel(&c, 17, PARAMS, 0);                     /* lecture DMA suivante */
        if (!lecture || lecture == requete || !donnees(&c, 0x8c050000u, 45170, 2048)) return 133;
        sh4_write32(&c, STAT + 8, 0);
        if ((int)appel(&c, requete, STAT, 1) != 2 || sh4_read32(&c, STAT + 8) != 2048) return 134;   /* sa tâche */
        if ((int)appel(&c, lecture, STAT, 1) != 1 || sh4_read32(&c, STAT + 12) != 1) return 135;
        if ((int)appel(&c, lecture, STAT, 1) != 2 || appel(&c, lecture, STAT, 1) != 0) return 136;
    } else return 3;
    printf("PASS lecture en flux\n");
    return 0;
}
'''


@unittest.skipUnless(sys.platform == 'win32' and CLANG, 'clang natif requis')
class GdromFlux(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='phantom-gdrom-flux-')
        cls.addClassCleanup(cls.temp.cleanup)
        folder = Path(cls.temp.name)
        module = ast.parse((LAB / 'test_bios_gd2.py').read_text(encoding='utf-8'))
        harness = next(ast.literal_eval(node.value) for node in module.body
                       if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'HARNESS'
                                                               for t in node.targets))
        prefix = harness[:harness.index('int main(void) {')]
        # Fail at a chosen read, including after committed bytes of one chunk.
        prefix = prefix.replace('if(fail_sector) return -1;',
                                'if(fail_sector && read_count >= (unsigned)fail_sector) return -1;')
        for old, new in (('void sh4_call_indirect(SH4CPU *cpu) {', 'static void harness_call_indirect(SH4CPU *cpu) {'),
                         ('void phantom_learn_note_gd(uint32_t dest,uint32_t bytes) {',
                          'static void harness_note_gd(uint32_t dest,uint32_t bytes) {')):
            if prefix.count(old) != 1:
                raise AssertionError('harnais de test_bios_gd2.py inattendu : ' + old)
            prefix = prefix.replace(old, new)
        source = folder / 'flux.c'
        source.write_text(prefix + '\n/* utilisées par le harnais seul */\n'
                          'static void (*const garde_appel)(SH4CPU *) = harness_call_indirect;\n'
                          'static void (*const garde_note)(uint32_t, uint32_t) = harness_note_gd;\n'
                          + FIXTURE, encoding='utf-8')
        cls.exe = folder / 'flux.exe'
        built = subprocess.run([str(CLANG), '-std=c11', '-O1', '-Wno-unused-variable', '-Wno-unused-function',
                                '-I' + str(LAB / 'dcrecomp/include'), '-I' + str(LAB / 'pal-prototype'),
                                str(source), str(BIOS), '-o', str(cls.exe)], capture_output=True, text=True, timeout=60)
        if built.returncode:
            raise AssertionError(built.stdout + built.stderr)

    def run_mode(self, mode):
        ran = subprocess.run([str(self.exe), str(mode)], capture_output=True, text=True, timeout=10)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn('PASS lecture en flux', ran.stdout)

    def test_pio_par_le_rappel_du_pilote_sans_recursion(self):
        self.run_mode(0)

    def test_dma_par_morceaux_et_fin_de_dma(self):
        self.run_mode(1)

    def test_requetes_fausses_et_abandon(self):
        self.run_mode(2)

    def test_fad_hors_du_disque(self):
        self.run_mode(3)

    def test_initialisation_annule_flux_et_rappel_differe(self):
        self.run_mode(4)

    def test_nombre_de_secteurs_trop_grand_est_refuse(self):
        self.run_mode(5)

    def test_erreur_dma_reste_visible_sans_fausse_fin_de_transfert(self):
        self.run_mode(6)

    def test_erreur_pio_reste_visible_sans_rappel(self):
        self.run_mode(7)

    def test_erreur_apres_transfert_partiel_conserve_les_octets_commis(self):
        self.run_mode(8)

    def test_flux_termine_ne_consomme_pas_une_requete_au_slot_recycle(self):
        self.run_mode(9)

    def test_flux_en_erreur_ne_corrompt_pas_une_requete_au_slot_recycle(self):
        self.run_mode(10)

    def test_abandon_annule_le_rappel_differe_avant_de_l_executer(self):
        self.run_mode(11)

    def test_retrait_du_rappel_ne_l_executer_pas_une_derniere_fois(self):
        self.run_mode(12)

    def test_flux_fini_ne_deteint_pas_sur_la_requete_qui_reprend_sa_case(self):
        self.run_mode(13)

    def test_tache_du_pilote_redemande_le_flux_apres_la_lecture_suivante(self):
        # Sega Rally 2 (03/12/2026) : le demandeur a eu « terminé » et lancé
        # la lecture suivante ; la tâche du pilote redemande l'ancien flux.
        self.run_mode(14)


if __name__ == '__main__':
    unittest.main(verbosity=2)
