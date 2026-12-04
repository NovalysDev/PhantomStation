"""Table des pages Windows CE lue pour les gardes (pal-prototype/generic_main.c).

Mémoire entièrement synthétique : gestionnaire de défaut de TLB du noyau au
VBR+0x400, table des sections (TTB), bloc, clé d'accès du thread courant.
Aucun jeu ni BIOS. La lecture et sa table sont extraites telles quelles."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

from test_mmu import extract_function

LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'
SOURCE = LAB / 'pal-prototype/generic_main.c'

HEAD = r'''
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if(!(x)){fprintf(stderr,"ligne %d : %s\n",__LINE__,#x);return 1;} } while(0)
'''

BODY = r'''
static void put16(SH4CPU *c, uint32_t a, uint16_t v) { memcpy(c->ram + ((a & 0x1fffffffu) - 0x0c000000u), &v, 2); }
static void put32(SH4CPU *c, uint32_t a, uint32_t v) { memcpy(c->ram + ((a & 0x1fffffffu) - 0x0c000000u), &v, 4); }
int main(void) {
    SH4CPU c = {0}; c.ram_size = 16u << 20; c.ram = calloc(1, c.ram_size); CHECK(c.ram);
    /* Noyau SH-4 de Sega Rally 2 : VBR 0x8C012110, KData.aSections 0x8C1458A0. */
    c.vbr = 0x8c012110u; c.ttb = 0x8c1458a0u;
    for (unsigned i = 0; i < sizeof g_wince_defaut_tlb / sizeof *g_wince_defaut_tlb; i++)
        put16(&c, c.vbr + 0x400u + 2u * i, g_wince_defaut_tlb[i]);
    put16(&c, c.vbr + 0x470u, 0x01ffu);
    const uint32_t section = 0x8c200000u, bloc = 0x8c201000u, thread = 0x8c202000u;
    const uint32_t va = 0x01e13b12u;
    put32(&c, c.ttb, section);                               /* entrée 0 : processus courant */
    put32(&c, section + ((va >> 16) & 0x1ffu) * 4u, bloc);
    put32(&c, bloc, 2u);                                     /* verrou du bloc */
    put32(&c, bloc + 12u + ((va >> 12) & 15u) * 4u, 0x0c044358u + 1u);  /* 4 Ko, V, présente */
    put32(&c, thread + 20u, 3u);                             /* clé d'accès du thread */
    c.r_bank[4] = thread;                                    /* mode utilisateur : banc 1 rangé */
    uint32_t p = 0; SH4CPU avant = c;

    /* Ce que ferait le gestionnaire : PTEL = entrée - 1, page de 4 Ko. */
    CHECK(wince_page(&c, va, &p) && p == 0x0c044b12u);
    CHECK(memcmp(c.utlb_addr, avant.utlb_addr, sizeof c.utlb_addr) == 0);
    CHECK(c.mmucr == avant.mmucr && c.pteh == avant.pteh && c.ptel == avant.ptel && c.tea == avant.tea);
    /* Banc 1 actif (noyau, SR.RB) : le thread est dans r4. */
    c.sr = SR_MD | SR_RB; c.r[4] = thread; c.r_bank[4] = 0;
    CHECK(wince_page(&c, va, &p) && p == 0x0c044b12u);
    c.sr = 0; c.r[4] = 0; c.r_bank[4] = thread;
    /* Autre emplacement de processus : entrée TTB de son rang. */
    put32(&c, c.ttb + 2u * 4u, section);
    CHECK(wince_page(&c, va | 0x04000000u, &p) && p == 0x0c044b12u);
    /* Page de 64 Ko (SZ1) : le décalage garde 16 bits. */
    put32(&c, bloc + 12u + ((va >> 12) & 15u) * 4u, (0x0c040000u | 0x100u | 0x80u) + 1u);
    CHECK(wince_page(&c, va, &p) && p == 0x0c043b12u);
    put32(&c, bloc + 12u + ((va >> 12) & 15u) * 4u, 0x0c044358u + 1u);

    /* Refus : le moteur ne sait rien de plus que sans lecture. */
    CHECK(!wince_page(&c, 0x8c043b12u, &p));                 /* noyau : autre chemin */
    put32(&c, thread + 20u, 4u); CHECK(!wince_page(&c, va, &p)); put32(&c, thread + 20u, 3u);
    put32(&c, bloc + 12u + ((va >> 12) & 15u) * 4u, 0x0c044358u);         /* non présente */
    CHECK(!wince_page(&c, va, &p));
    put32(&c, bloc + 12u + ((va >> 12) & 15u) * 4u, 0x0c044258u + 1u);    /* V nul */
    CHECK(!wince_page(&c, va, &p));
    put32(&c, bloc + 12u + ((va >> 12) & 15u) * 4u, 0x0c044358u + 1u);
    put32(&c, section + ((va >> 16) & 0x1ffu) * 4u, 1u);      /* bloc réservé */
    CHECK(!wince_page(&c, va, &p));
    put32(&c, section + ((va >> 16) & 0x1ffu) * 4u, bloc);
    put32(&c, c.ttb, 0x81000000u);                           /* section hors de la mémoire */
    CHECK(!wince_page(&c, va, &p));
    put32(&c, c.ttb, section);
    c.r_bank[4] = 0x00012000u;                               /* thread hors du noyau */
    CHECK(!wince_page(&c, va, &p));
    c.r_bank[4] = thread;
    put16(&c, c.vbr + 0x400u + 0x46u, 0x0009u);              /* autre gestionnaire */
    CHECK(!wince_page(&c, va, &p));
    put16(&c, c.vbr + 0x400u + 0x46u, 0x0038u);
    put16(&c, c.vbr + 0x470u, 0x00ffu);                      /* autre masque de bloc */
    CHECK(!wince_page(&c, va, &p));
    put16(&c, c.vbr + 0x470u, 0x01ffu);
    CHECK(wince_page(&c, va, &p) && p == 0x0c044b12u);
    free(c.ram); puts("PASS"); return 0;
}
'''


@unittest.skipUnless(CLANG.is_file(), 'compilateur natif requis')
class WincePages(unittest.TestCase):
    def test_page_walk_matches_the_kernel_tlb_miss_handler(self):
        source = SOURCE.read_text(encoding='utf-8-sig')
        start = source.index('static const uint16_t g_wince_defaut_tlb[] = {')
        table = source[start:source.index('};', start) + 2]
        code = HEAD + table + '\n' + extract_function(source, 'static int wince_lire(') + '\n' + \
            extract_function(source, 'static int wince_page(') + '\n' + BODY
        with tempfile.TemporaryDirectory(prefix='phantom-wince-pages-') as temporary:
            folder = Path(temporary)
            (folder / 'pages.c').write_text(code, encoding='utf-8')
            env = dict(os.environ, TEMP=str(folder), TMP=str(folder))
            built = subprocess.run([str(CLANG), '-std=c11', '-Wall', '-Wextra', '-Werror',
                                    '-I', str(LAB / 'dcrecomp/include'), str(folder / 'pages.c'),
                                    '-o', str(folder / 'pages.exe')],
                                   capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            run = subprocess.run([str(folder / 'pages.exe')], capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('PASS', run.stdout)


if __name__ == '__main__':
    unittest.main()
