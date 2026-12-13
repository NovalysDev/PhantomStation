"""Retour par saut d'un appel système imbriqué (Windows CE), vrai code du moteur.

Le gestionnaire général (synthétique) appelle un service directement, comme
le noyau de Windows CE (jsr @r0 en 0x8C012292 chez Sega Rally 2) ; le service
fait un appel système dont le retour saute :
  - mode 0 : chez l'appelant de l'appel EXTÉRIEUR. Le reste du gestionnaire et
    du service ne doit jamais s'exécuter : remontée d'un coup (api_ctx_jump),
    état rétabli (exceptions ouvertes, sh4_reloc), threads.c prévenu ;
  - mode 1 : chez son propre appelant ; chaque niveau finit normalement.
sh4_handle_instruction_exception, sh4_take_exception et la zone d'état sont
extraits de sh4_cpu.c. Aucun jeu."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

LAB = Path(os.environ.get('PHANTOM_DC_LAB', Path(__file__).resolve().parent))
bundled = LAB.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))
CORE = (LAB / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')


def function(signature: str) -> str:
    start = CORE.index(signature)
    end = CORE.index('{', start) + 1
    depth = 1
    while depth:
        depth += (CORE[end] == '{') - (CORE[end] == '}')
        end += 1
    return CORE[start:end]


PRE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "recompiler/sh4_cpu.h"
void sh4_call_indirect(SH4CPU *cpu);
static struct {uint32_t tcor[3],tcnt[3];} g_tmu;
static int g_irq_depth,g_exception_redirected;
static uint32_t g_irq_by_vector,g_intevt;
uint32_t sh4_rte_count,sh4_rte_pc,sh4_rte_sp,sh4_reloc;
void (*sh4_on_exception)(SH4CPU *cpu);
static uint64_t p4_now_ns(void){return 0;}
'''

BODY = r'''
enum { VBR=0x8c001000u, API1=0xfffffd1fu, API2=0xfffffe01u, RET1=0x8c002000u,
       SERVICE=0x8c003000u, SERVICE_RET=0x8c003010u, SP=0x8c0ffe00u };
static int mode, services, after_service, after_nested, unwinds;
static void note_unwind(uintptr_t frame) { (void)frame; ++unwinds; }
void sh4_call_indirect(SH4CPU *cpu) {
    if (sh4_handle_instruction_exception(cpu)) return;
    if (cpu->pc == VBR + 0x100u) {               /* gestionnaire général synthétique */
        uint32_t tea = cpu->tea;
        cpu->sr &= ~SR_BL;                        /* contexte rangé : exceptions permises */
        if (tea == API1) {
            cpu->pc = SERVICE; sh4_call_indirect(cpu);     /* service appelé directement */
            ++after_service;
            cpu->r[15] = SP; cpu->pc = RET1; sh4_call_indirect(cpu);   /* retour par saut */
            return;
        }
        if (tea == API2) {
            cpu->r[15] = SP;
            cpu->pc = mode == 0 ? RET1 : SERVICE_RET;
            sh4_call_indirect(cpu);
            return;
        }
        exit(3);
    }
    if (cpu->pc == SERVICE) {
        ++services;
        cpu->pr = SERVICE_RET; cpu->pc = API2; sh4_call_indirect(cpu);   /* appel imbriqué */
        ++after_nested;
        return;
    }
    exit(4);   /* une suite d'appelant ne doit jamais tourner ici */
}
int main(int argc, char **argv) {
    mode = argc > 1 ? atoi(argv[1]) : 0;
    SH4CPU cpu = {0};
    cpu.vbr = VBR; cpu.sr = SR_MD; cpu.r[15] = SP; cpu.pc = API1; cpu.pr = RET1;
    sh4_set_instruction_exceptions(1);
    sh4_native_unwind_hook = note_unwind;
    sh4_reloc = 0x55;
    sh4_call_indirect(&cpu);
    int ouverts = 0;
    for (int i = 0; i < API_FRAMES; i++) ouverts += g_api[i].order != 0;
    printf("mode=%d pc=%08X services=%d apres_service=%d apres_imbrique=%d remontees=%d ouverts=%d reloc=%X vecteurs=%X\n",
           mode, cpu.pc, services, after_service, after_nested, unwinds, ouverts, sh4_reloc, g_irq_by_vector);
    if (cpu.pc != RET1 || services != 1 || ouverts || sh4_reloc != 0x55 || g_irq_by_vector || g_api_pending) return 10;
    if (mode == 0 && (after_service || after_nested || unwinds != 1)) return 11;
    if (mode == 1 && (after_service != 1 || after_nested != 1 || unwinds)) return 12;
    puts("PASS retour imbrique");
    return 0;
}
'''


@unittest.skipUnless(sys.platform == 'win32' and CLANG, 'clang natif requis (ABI Win64)')
class RetourImbrique(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='api-retour-imbrique-')
        cls.addClassCleanup(cls.temp.cleanup)
        folder = Path(cls.temp.name)
        state = CORE[CORE.index('static int g_accurate_p4 = 0;'):CORE.index('static uint16_t g_ipr')]
        source = folder / 'retour.c'
        source.write_text('\n'.join([PRE, state, function('void sh4_set_accurate_p4('),
                                     function('static void swap_banks('), function('void sh4_take_exception('),
                                     function('void sh4_sr_restored('),
                                     'static int instruction_exception(SH4CPU *cpu, uint32_t event, int step_only);',
                                     function('int sh4_handle_instruction_exception('),
                                     function('static int instruction_exception(SH4CPU *cpu, uint32_t event, int step_only) {'), BODY]), encoding='utf-8')
        cls.exes = []
        for level in ('O0', 'O2'):
            exe = folder / f'retour-{level}.exe'
            built = subprocess.run([CLANG, '-std=gnu11', '-' + level, '-I' + str(LAB / 'dcrecomp/include'),
                                    str(source), '-o', str(exe)], capture_output=True, text=True, timeout=60)
            if built.returncode:
                raise RuntimeError(built.stderr)
            cls.exes.append(exe)

    def run_mode(self, mode):
        for exe in self.exes:
            with self.subTest(exe=exe.name):
                ran = subprocess.run([str(exe), str(mode)], capture_output=True, text=True, timeout=10)
                self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
                self.assertIn('PASS retour imbrique', ran.stdout)

    def test_saut_chez_l_appelant_exterieur_abandonne_le_reste(self):
        self.run_mode(0)

    def test_saut_chez_son_propre_appelant(self):
        self.run_mode(1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
