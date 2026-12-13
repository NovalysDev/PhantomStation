"""Un jeu qui dessine ne voit pas les tops d'écran s'accélérer après une lecture.

Le moteur lit le disque d'un coup et rattrape ensuite le temps de la console
par des tops d'image espacés de 4 ms. C'est juste quand le jeu attend la
lecture. Un jeu qui dessine lit au fil de l'eau (film, musique, décor) : rien
n'est dû. Chicken Run se figeait quand on passait son premier film
(12/12/2026).

Ce test compile les vraies fonctions de sh4_cpu.c et dc_hardware.c avec une
fausse horloge.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

LAB = Path(__file__).resolve().parent
CPU = (LAB / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')
HW = (LAB / 'dcrecomp/src/hal/dc_hardware.c').read_text(encoding='utf-8')


def fonction(texte, tete):
    debut = texte.index(tete)
    return texte[debut:texte.index('\n}\n', debut) + 3]


def porte():
    debut = CPU.index('          uint64_t now = platform_get_ticks_ms();\n          if (g_last_vblank_ms == 0)')
    return CPU[debut:CPU.index('          /* VBlank-out et H-Blank-in tombent', debut)]


HARNAIS = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
static unsigned g_owed_vblanks; static uint32_t g_owed_ms;
static uint64_t g_last_vblank_ms, horloge; static int g_in_irq, tops; static void *g_hardware;
static uint64_t platform_get_ticks_ms(void) { return horloge; }
static uint64_t g_dernier_dessin_ms;
$DESSINE
static void dc_pvr_wait_vblank(void *hw) { (void)hw; tops++; }
$CREDIT
static void porte(void) {
$PORTE
}
static int dessine;   /* un dessin toutes les 33 ms */
static int avance(int ms) { int avant = tops; while (ms--) { horloge++; if (dessine && horloge % 33 == 0) g_dernier_dessin_ms = horloge; porte(); } return tops - avant; }
static int refus;
#define CHECK(x) do { if (!(x)) { printf("ECHEC ligne %d : %s\n", __LINE__, #x); refus++; } } while (0)
int main(void) {
    horloge = 1000; porte();
    CHECK(avance(160) == 10);                   /* rythme normal : 16 ms */
    sh4_credit_elapsed_ms(160);                 /* chargement : dix tops dus */
    CHECK(g_owed_vblanks == 10);
    CHECK(avance(40) == 10);                    /* rattrapés à 4 ms */
    CHECK(avance(160) == 10);                   /* puis rythme normal */
    dessine = 1; avance(48);
    sh4_credit_elapsed_ms(160);
    CHECK(avance(160) == 10);                   /* il dessine : jamais plus vite */
    sh4_credit_elapsed_ms(48);
    CHECK(avance(15) == 0);
    dessine = 0;
    CHECK(avance(1) == 1);
    CHECK(avance(160) == 10);                   /* rien ne reste dû ensuite */
    CHECK(!dc_jeu_dessine());
    sh4_credit_elapsed_ms(160); g_in_irq = 1;
    CHECK(avance(15) == 0);                     /* jamais pendant une interruption */
    g_in_irq = 0;
    CHECK(avance(40) == 10);
    printf(refus ? "" : "PASS\n");
    return refus != 0;
}
'''


class TopsDus(unittest.TestCase):
    def test_chaque_dessin_est_note(self):
        debut = HW.index('    case PVR_STARTRENDER:\n        pvr_trace_state')
        self.assertIn('g_dernier_dessin_ms = platform_get_ticks_ms();', HW[debut:HW.index('break;', debut)])

    def test_aucun_top_avance_quand_le_jeu_dessine(self):
        configured = os.environ.get('PHANTOM_DC_NATIVE_CLANG') or os.environ.get('PHANTOM_DC_CLANG')
        bundled = LAB.parents[1] / 'toolchain/bin/clang.exe'
        clang = configured or (str(bundled) if bundled.is_file() else shutil.which('clang'))
        if not clang:
            raise unittest.SkipTest('compilateur natif requis')
        with tempfile.TemporaryDirectory(prefix='phantom-tops-') as travail:
            source, programme = Path(travail, 'tops.c'), Path(travail, 'tops.exe')
            source.write_text(HARNAIS.replace('$CREDIT', fonction(CPU, 'void sh4_credit_elapsed_ms(uint32_t ms) {'))
                              .replace('$DESSINE', fonction(HW, 'int dc_jeu_dessine(void) {'))
                              .replace('$PORTE', porte()), encoding='utf-8')
            env = dict(os.environ, PATH=str(Path(clang).parent) + os.pathsep + os.environ.get('PATH', ''))
            env.pop('PHANTOM_DC_TOPS_DUS', None)
            construit = subprocess.run([clang, '-std=c11', '-O1', str(source), '-o', str(programme)],
                                       capture_output=True, text=True, env=env)
            self.assertEqual(construit.returncode, 0, construit.stderr)
            lance = subprocess.run([str(programme)], capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual((lance.returncode, lance.stdout.strip()), (0, 'PASS'))


if __name__ == '__main__':
    unittest.main()
