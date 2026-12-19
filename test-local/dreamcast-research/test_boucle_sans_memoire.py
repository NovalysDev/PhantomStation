"""Boucles d'attente sans accès à la mémoire : leur tour compte comme un accès.

Dans le moteur, le temps n'avance qu'avec les accès à la mémoire : tous les
256 accès, il regarde l'horloge et livre les interruptions. Une boucle de
temporisation comme « dt r4 / bf » n'en fait aucun : aucune interruption
n'arrivait pendant l'attente, et toutes tombaient dans le code d'après.
House of the Dead 2 attend ainsi le lecteur de disque. Son interruption
d'image entrait alors dans sa bibliothèque de fichiers au milieu d'une
demande, et une lecture du disque se perdait au démarrage, environ 3 fois
sur 100 (16/12/2026).

Le traducteur ajoute sh4_tour_sans_memoire au saut arrière d'une boucle
courte qui ne lit ni n'écrit la mémoire et n'appelle rien, quand les
interruptions suivent le registre d'état (--irq-on-sr). Code synthétique,
jamais un jeu.
"""
from pathlib import Path
from unittest.mock import patch
import importlib.util, os, shutil, struct, subprocess, tempfile, unittest

HERE = Path(__file__).resolve().parent
LAB = Path(os.environ.get('PHANTOM_DC_LAB', HERE))
SOURCE = Path(os.environ.get('PHANTOM_DC_RECOMPILER_SOURCE', LAB / 'dcrecomp/tools/static_recompile.py'))
bundled = LAB.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))
spec = importlib.util.spec_from_file_location('boucle_sans_memoire_sous_test', SOURCE)
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)
B = 0x8C300000
TOUR = 'sh4_tour_sans_memoire(cpu); '


def traduire(*mots, irq=True):
    """Une fonction faite des mots donnés, traduite en C."""
    c = sr.SH4Recompiler(struct.pack(f'<{len(mots)}H', *mots), B)
    fin = B + 2 * len(mots)
    c.functions = {B: {'end': fin}}
    with patch.object(sr, 'IRQ_ON_SR', irq):
        return c.recompile_function(B, c.functions[B], fin)


class Traducteur(unittest.TestCase):
    def test_temporisation_dt_bf(self):
        """mov #100,r4 / dt r4 / bf -1 : le tour compte."""
        code = traduire(0xE464, 0x4410, 0x8BFD, 0x000B, 0x0009)
        self.assertIn(f'if (!(cpu->sr & SR_T)) {{ {TOUR}goto L_8C300002; }} /* bf */', code)
        self.assertEqual(code.count('sh4_tour_sans_memoire'), 1)

    def test_bt_vers_l_arriere(self):
        """dt r4 / movt r0 / cmp/eq #0,r0 / bt -2."""
        code = traduire(0xE464, 0x4410, 0x0029, 0x8800, 0x89FB, 0x000B, 0x0009)
        self.assertIn(f'if (cpu->sr & SR_T) {{ {TOUR}goto L_8C300002; }} /* bt */', code)

    def test_bf_s_avec_case_de_retard(self):
        """dt r4 / bf/s -1 / add #1,r5 : le tour compte, la case de retard aussi est regardée."""
        code = traduire(0xE464, 0x4410, 0x8FFD, 0x7501, 0x000B, 0x0009)
        self.assertIn(f'if (!t) {{ {TOUR}goto L_8C300002; }} }}', code)

    def test_bt_s_avec_case_de_retard(self):
        """dt r4 / movt r0 / cmp/eq #0,r0 / bt/s -2 / nop."""
        code = traduire(0xE464, 0x4410, 0x0029, 0x8800, 0x8DFB, 0x0009, 0x000B, 0x0009)
        self.assertIn(f'if (t) {{ {TOUR}goto L_8C300002; }} }}', code)

    def test_bra_vers_l_arriere(self):
        """dt r4 / bt +2 (sortie) / bra -2 / nop / rts / nop."""
        code = traduire(0xE464, 0x4410, 0x8901, 0xAFFC, 0x0009, 0x000B, 0x0009)
        self.assertIn(f'{TOUR}goto L_8C300002;', code)
        # Le saut vers l'avant (sortie de la boucle) ne compte pas.
        self.assertNotIn(f'{TOUR}goto L_8C30000A', code)

    def test_case_de_retard_qui_lit_la_memoire(self):
        """dt r4 / bf/s -1 / mov.l @r5,r1 : la mémoire est lue, rien n'est ajouté."""
        code = traduire(0xE464, 0x4410, 0x8FFD, 0x6152, 0x000B, 0x0009)
        self.assertNotIn('sh4_tour_sans_memoire', code)

    def test_boucle_qui_lit_la_memoire(self):
        """mov.b @r5,r0 / dt r4 / bf -2 : la lecture compte déjà, rien n'est ajouté."""
        code = traduire(0xE464, 0x6050, 0x4410, 0x8BFC, 0x000B, 0x0009)
        self.assertNotIn('sh4_tour_sans_memoire', code)

    def test_boucle_qui_ecrit_la_memoire(self):
        """mov.l r0,@r5 / dt r4 / bf -2."""
        code = traduire(0xE464, 0x2502, 0x4410, 0x8BFC, 0x000B, 0x0009)
        self.assertNotIn('sh4_tour_sans_memoire', code)

    def test_boucle_qui_appelle(self):
        """jsr @r3 / nop / dt r4 / bf -3 : l'appel fait ses propres accès."""
        code = traduire(0xE464, 0x430B, 0x0009, 0x4410, 0x8BFB, 0x000B, 0x0009)
        self.assertNotIn('sh4_tour_sans_memoire', code)

    def test_sans_irq_on_sr(self):
        """Sans --irq-on-sr, le texte ne change pas."""
        code = traduire(0xE464, 0x4410, 0x8BFD, 0x000B, 0x0009, irq=False)
        self.assertNotIn('sh4_tour_sans_memoire', code)
        self.assertIn('if (!(cpu->sr & SR_T)) goto L_8C300002; /* bf */', code)

    def test_saut_vers_l_avant(self):
        """dt r4 / bf +1 / nop / rts / nop : vers l'avant, jamais de tour."""
        code = traduire(0xE464, 0x4410, 0x8B00, 0x0009, 0x000B, 0x0009)
        self.assertNotIn('sh4_tour_sans_memoire', code)

    def test_boucle_qui_appelle_par_bsr(self):
        """bsr / nop / dt r4 / bf -3 : bsr n'a pas d'opérande en mémoire, il compte aussi comme un appel."""
        code = traduire(0xE464, 0xB003, 0x0009, 0x4410, 0x8BFB, 0x000B, 0x0009, 0x000B, 0x0009)
        self.assertNotIn('sh4_tour_sans_memoire', code)

    def test_boucle_trop_longue(self):
        """bra vers 284 octets plus haut : plus une boucle d'attente, rien n'est ajouté."""
        mots = [0xE464] + [0x0009] * 140 + [0x4410, 0x8901, 0xAF70, 0x0009, 0x000B, 0x0009]
        code = traduire(*mots)
        self.assertIn('goto L_8C300002;', code)
        self.assertNotIn('sh4_tour_sans_memoire', code)


@unittest.skipUnless(CLANG, 'clang introuvable')
class Moteur(unittest.TestCase):
    def test_un_tour_sur_256_regarde_les_interruptions(self):
        """1000 tours sans mémoire : trois regards (256, 512, 768), comme 1000 lectures."""
        source = r'''
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
uint32_t sh4_read_seq = 0, g_write_seq = 0;
int sh4_fast_writes = 0;
static int regards;
void sh4_poll_irq(SH4CPU *cpu) { (void)cpu; regards++; }
int main(void) {
    SH4CPU cpu = {0};
    for (int i = 0; i < 1000; i++) sh4_tour_sans_memoire(&cpu);
    printf("%d %u\n", regards, sh4_read_seq);
    return !(regards == 3 && sh4_read_seq == 1000);
}
'''
        with tempfile.TemporaryDirectory() as d:
            c = Path(d) / 'tour.c'
            c.write_text(source, encoding='utf-8')
            exe = Path(d) / 'tour.exe'
            faite = subprocess.run([CLANG, '-O2', '-I', str(LAB / 'dcrecomp/include'), str(c), '-o', str(exe)],
                                   capture_output=True, text=True, encoding='utf-8', errors='replace')
            self.assertEqual(faite.returncode, 0, faite.stderr[-3000:])
            fini = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
            self.assertEqual(fini.returncode, 0, fini.stdout + fini.stderr)


if __name__ == '__main__':
    unittest.main()
