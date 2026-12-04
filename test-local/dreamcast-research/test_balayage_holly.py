"""Interruptions de balayage de Holly : VBlank-out (bit 4 d'ISTNRM) et
H-Blank-in (bit 5) à la ligne que le jeu programme (SPG_VBLANK_INT,
SPG_HBLANK_INT, SPG_LOAD).

Le moteur ne levait que VBlank-in (bit 3). La bascule d'image de Sega Rally 2
(bibliothèque graphique Windows CE, objet 0x01B4B7C8) passe de l'état 3 à 4
sur un H-Blank, puis de 4 à 1 sur un VBlank-in : sans H-Blank, le jeu restait
figé après sa première image (03/12/2026).

Vraies fonctions extraites de dc_hardware.c (structure du matériel, bloc des
interruptions de balayage, dc_pvr_wait_vblank) ; horloge et affichage
simulés ; aucun jeu."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

LAB = Path(os.environ.get('PHANTOM_DC_LAB', Path(__file__).resolve().parent))
ENGINE = LAB / 'dcrecomp'
HW = (ENGINE / 'src/hal/dc_hardware.c').read_text(encoding='utf-8-sig').replace('\r\n', '\n')
CPU = (ENGINE / 'src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig').replace('\r\n', '\n')
HEADER = (ENGINE / 'include/hal/dc_hardware.h').read_text(encoding='utf-8-sig').replace('\r\n', '\n')
DEBUT = '/* Interruptions de balayage de Holly (SPG).'
FIN = '/* Fin des interruptions de balayage. */'


def fonction(texte, signature):
    debut = texte.index(signature)
    fin = texte.index('{', debut) + 1
    profondeur = 1
    while profondeur:
        profondeur += (texte[fin] == '{') - (texte[fin] == '}')
        fin += 1
    return texte[debut:fin]


def structure():
    debut = HW.index('struct DCHardware {')
    return HW[debut:HW.index('\n};\n', debut) + 4]


HARNAIS = r'''
#include "hal/dc_hardware.h"
#include "hal/pvr2.h"
#include "platform/platform.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* Horloge et affichage simulés. */
static uint64_t fixture_time = 1000000;
uint64_t platform_get_ticks_us(void) { return fixture_time; }
int pvr2_ta_has_drawn(void) { return 1; }
int pvr2_present_framebuffer(uint32_t a, uint32_t c, int w, int h) { (void)a; (void)c; (void)w; (void)h; return 0; }
void platform_swap_buffers(void) {}
bool platform_poll_events(DCHardware *hw) { (void)hw; return true; }
void dc_rythme(const char *quoi) { (void)quoi; }
/* Maple is tested separately; this fixture isolates Holly scan timing. */
static void maple_vblank(DCHardware *hw) { (void)hw; }
$STRUCT
$IDX
$BLOC
$VBLANK

static unsigned checks;
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"FAIL %u line %d: %s\n",checks,__LINE__,#x); exit(1); } checks++; } while(0)
#define VBL_IN  (1u << 3)
#define VBL_OUT (1u << 4)
#define HBL     (1u << 5)

static DCHardware *fresh(uint32_t load, uint32_t vint, uint32_t hint) {
    static DCHardware hw;
    memset(&hw, 0, sizeof hw);
    memset(g_spg_due_us, 0, sizeof g_spg_due_us);
    hw.hw_regs[hw_reg_idx(0x005F80D8)] = load;
    hw.hw_regs[hw_reg_idx(0x005F80CC)] = vint;
    hw.hw_regs[hw_reg_idx(0x005F80C8)] = hint;
    return &hw;
}
static void at(DCHardware *hw, uint64_t t) { fixture_time = t; dc_spg_poll(hw); }

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "repetable")) {
        /* DCRECOMP_VBLANK_POLLS : pas d'horloge, tout tombe au top. */
        DCHardware *hw = fresh(0x020C0359u, 0x00150000u, 0x000001DFu);
        dc_pvr_wait_vblank(hw);
        CHECK(hw->sb_istnrm == (VBL_IN | VBL_OUT | HBL));
        CHECK(!g_spg_due_us[0] && !g_spg_due_us[1]);
        printf("PASS %u repeatable checks\n", checks);
        return 0;
    }
    /* Sega Rally 2 : 525 lignes, VBlank-in ligne 0, VBlank-out ligne 21,
     * H-Blank mode 0 ligne 479. Une image dure 16 000 us : VBlank-out à
     * 21 x 16000 / 525 = 640 us, H-Blank à 479 x 16000 / 525 = 14598 us. */
    DCHardware *hw = fresh(0x020C0359u, 0x00150000u, 0x000001DFu);
    fixture_time = 1000000;
    dc_pvr_wait_vblank(hw);
    CHECK(hw->sb_istnrm == VBL_IN);
    at(hw, 1000639); CHECK(hw->sb_istnrm == VBL_IN);
    at(hw, 1000640); CHECK(hw->sb_istnrm == (VBL_IN | VBL_OUT));
    hw->sb_istnrm = 0;                                   /* le jeu efface */
    at(hw, 1014597); CHECK(hw->sb_istnrm == 0);
    at(hw, 1014598); CHECK(hw->sb_istnrm == HBL);
    hw->sb_istnrm = 0;
    at(hw, 1015999); CHECK(hw->sb_istnrm == 0);        /* une fois par image */
    /* La bascule de Sega Rally 2 : état 3, H-Blank → 4, VBlank-in → 1. */
    { int etat = 3;
      fixture_time = 1016000; dc_pvr_wait_vblank(hw);
      for (uint64_t t = 1016000; t <= 1032000 && etat != 1; t += 50) {
          at(hw, t);
          if ((hw->sb_istnrm & HBL) && etat == 3) etat = 4;
          if (t == 1032000) dc_pvr_wait_vblank(hw);
          if ((hw->sb_istnrm & VBL_IN) && etat == 4) etat = 1;
          hw->sb_istnrm = 0;
      }
      CHECK(etat == 1); }
    /* Top avancé (rattrapage de lecture du disque, 4 ms) : le H-Blank encore
     * dû tombe avec le nouveau VBlank-in, et la nouvelle image est posée. */
    hw = fresh(0x020C0359u, 0x00150000u, 0x000001DFu);
    fixture_time = 2000000; dc_pvr_wait_vblank(hw);
    at(hw, 2000640); hw->sb_istnrm = 0;
    fixture_time = 2004000; dc_pvr_wait_vblank(hw);
    CHECK(hw->sb_istnrm == (VBL_IN | HBL));
    CHECK(g_spg_due_us[0] == 2004640 && g_spg_due_us[1] == 2018598);
    /* VBlank-in à une autre ligne : délais comptés depuis elle, en tournant
     * (valeurs de départ du matériel : in 260, out 21, H-Blank ligne 0). */
    hw = fresh(0x020C0359u, 0x00150104u, 0x031D0000u);
    fixture_time = 3000000; dc_pvr_wait_vblank(hw);
    CHECK(hw->sb_istnrm == VBL_IN);
    CHECK(g_spg_due_us[0] == 3000000 + 286u * 16000u / 525u);
    CHECK(g_spg_due_us[1] == 3000000 + 265u * 16000u / 525u);
    /* Modes 1 et 2 : une fois par image, la ligne après le VBlank-in. */
    hw = fresh(0x020C0359u, 0x00150000u, 0x000011DFu);
    fixture_time = 4000000; dc_pvr_wait_vblank(hw);
    CHECK(g_spg_due_us[1] == 4000000 + 16000u / 525u);
    hw = fresh(0x020C0359u, 0x00150000u, 0x00002000u);
    fixture_time = 4100000; dc_pvr_wait_vblank(hw);
    CHECK(g_spg_due_us[1] == 4100000 + 16000u / 525u);
    /* Mode 3 (invalide) et ligne hors de l'image : jamais. */
    hw = fresh(0x020C0359u, 0x00150000u, 0x000031DFu);
    fixture_time = 5000000; dc_pvr_wait_vblank(hw);
    at(hw, 5015999); CHECK(!(hw->sb_istnrm & HBL)); CHECK(g_spg_due_us[1] == 0);
    hw = fresh(0x020C0359u, 0x02580000u, 0x00000258u);
    fixture_time = 5100000; dc_pvr_wait_vblank(hw);
    at(hw, 5115999); CHECK(hw->sb_istnrm == VBL_IN);
    /* Registres jamais écrits (pas de BIOS) : tout tombe avec le VBlank-in,
     * rien ne reste dû. SPG_LOAD seul absent : 525 lignes. */
    hw = fresh(0, 0, 0);
    fixture_time = 6000000; dc_pvr_wait_vblank(hw);
    CHECK(hw->sb_istnrm == (VBL_IN | VBL_OUT | HBL));
    CHECK(!g_spg_due_us[0] && !g_spg_due_us[1]);
    hw = fresh(0, 0x00150000u, 0x000001DFu);
    fixture_time = 6100000; dc_pvr_wait_vblank(hw);
    CHECK(g_spg_due_us[0] == 6100640 && g_spg_due_us[1] == 6114598);
    /* Rien d'attendu : dc_spg_poll ne touche à rien. */
    hw->sb_istnrm = 0; memset(g_spg_due_us, 0, sizeof g_spg_due_us);
    at(hw, 9000000); CHECK(hw->sb_istnrm == 0);
    dc_spg_poll(NULL);
    printf("PASS %u scan interrupt checks\n", checks);
    return 0;
}
'''


class Source(unittest.TestCase):
    def test_le_top_d_image_pose_les_interruptions_de_balayage(self):
        corps = fonction(HW, 'void dc_pvr_wait_vblank(DCHardware *hw) {')
        self.assertEqual(corps.count('spg_image_start(hw);'), 1)
        self.assertLess(corps.index('spg_image_start(hw);'), corps.index('hw->sb_istnrm |= (1 << 3);'))

    def test_la_porte_du_top_les_fait_tomber_a_l_heure(self):
        self.assertEqual(CPU.count('dc_spg_poll(g_hardware);'), 1)
        debut = CPU.index('if (vpolls > 0) {')
        porte = CPU[debut:CPU.index('} }', CPU.index('g_owed_vblanks--;', debut))]
        self.assertLess(porte.index('} else {'), porte.index('g_owed_vblanks--;'))
        self.assertLess(porte.index('g_owed_vblanks--;'), porte.index('dc_spg_poll(g_hardware);'))
        self.assertIn('void dc_spg_poll(DCHardware *hw);', HEADER)


class Natif(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get('PHANTOM_DC_NATIVE_CLANG') or os.environ.get('PHANTOM_DC_CLANG')
        bundled = LAB.parents[1] / 'toolchain/bin/clang.exe'
        cls.clang = configured or (str(bundled) if bundled.is_file() else shutil.which('clang'))
        if not cls.clang:
            raise unittest.SkipTest('compilateur natif requis')
        cls.travail = tempfile.TemporaryDirectory(prefix='phantom-balayage-')
        cls.addClassCleanup(cls.travail.cleanup)
        cls.dossier = Path(cls.travail.name).resolve()
        debut = HW.index(DEBUT)
        bloc = HW[debut:HW.index(FIN, debut) + len(FIN)]
        source = (HARNAIS.replace('$STRUCT', structure())
                  .replace('$IDX', fonction(HW, 'static inline uint32_t hw_reg_idx(uint32_t addr) {'))
                  .replace('$BLOC', bloc)
                  .replace('$VBLANK', fonction(HW, 'void dc_pvr_wait_vblank(DCHardware *hw) {')))
        (cls.dossier / 'balayage.c').write_text(source, encoding='utf-8')
        cls.env = dict(os.environ, PATH=str(Path(cls.clang).parent) + os.pathsep + os.environ.get('PATH', ''))
        cls.env.pop('DCRECOMP_VBLANK_POLLS', None)
        cls.exes = []
        for niveau in ('-O0', '-O1', '-O2'):
            exe = cls.dossier / ('balayage' + niveau + '.exe')
            r = subprocess.run([cls.clang, '-std=c11', niveau, '-Wall', '-Werror=implicit-function-declaration',
                                '-I', str(ENGINE / 'include'), str(cls.dossier / 'balayage.c'), '-o', str(exe)],
                               capture_output=True, text=True, env=cls.env, timeout=60)
            if r.returncode:
                raise AssertionError(niveau + ' : ' + r.stdout + r.stderr)
            cls.exes.append((niveau, exe))

    def test_lignes_programmees_par_le_jeu(self):
        for niveau, exe in self.exes:
            with self.subTest(niveau=niveau):
                r = subprocess.run([str(exe)], capture_output=True, text=True, env=self.env, timeout=30)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertRegex(r.stdout, r'PASS \d+ scan interrupt checks')

    def test_rythme_repetable_tout_au_top(self):
        env = dict(self.env, DCRECOMP_VBLANK_POLLS='4')
        for niveau, exe in self.exes:
            with self.subTest(niveau=niveau):
                r = subprocess.run([str(exe), 'repetable'], capture_output=True, text=True, env=env, timeout=30)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertRegex(r.stdout, r'PASS \d+ repeatable checks')


if __name__ == '__main__':
    unittest.main(verbosity=2)
