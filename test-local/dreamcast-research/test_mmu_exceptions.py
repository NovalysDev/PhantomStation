"""Défauts de traduction (MMU) pris par le gestionnaire du jeu, puis accès refait.

Vrai code du processeur extrait de sh4_cpu.c (traduction, LDTLB, prise
d'exception, RTE et changement de banc) et RTE émis par le traducteur ; le
gestionnaire du jeu est synthétique, sur le modèle de celui de Windows CE
(banc 1, r7 = 0xFF000000, LDTLB puis RTE). Aucun jeu ni BIOS n'est lancé.
"""
from pathlib import Path
import importlib.util
import json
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


def rte_code() -> str:
    spec = importlib.util.spec_from_file_location('mmu_test_compiler', LAB / 'dcrecomp/tools/static_recompile.py')
    compiler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(compiler)
    compiler.IRQ_ON_SR = True
    return compiler.SH4Recompiler(b'\x09\x00').recompile_instruction(0x002b, 0x8c001100)[0]


PRE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(__SSE2__)
#include <emmintrin.h>
#endif
#include "recompiler/sh4_cpu.h"
void sh4_call_indirect(SH4CPU *cpu);
static struct {uint32_t tcor[3],tcnt[3];} g_tmu;
static int g_irq_depth,g_exception_redirected;
static uint32_t g_irq_by_vector,g_intevt;
uint32_t sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
void (*sh4_on_exception)(SH4CPU *cpu);
static uint64_t p4_now_ns(void){return 0;}
'''

BODY = r'''
enum { VBR=0x8c001000u, CALLER=0x8c002000u, ELSEWHERE=0x8c003000u, ASID=0x05u,
       VIRTUAL=0x00010abcu, PAGE=0x0c200000u };
enum { WRITE_MISS=1, INSTRUCTION_MISS, READ_MISS, CLEAN_PAGE, NO_LOAD, RETURNS_ELSEWHERE,
       BLOCKED, COARSE_P4, MMU_OFF };
static int mode, misses, generals;
static uint32_t expected;
static void check(int truth,int line){if(!truth){fprintf(stderr,"check failed line %d mode %d\n",line,mode);exit(2);}}
#define CHECK(x) check(!!(x),__LINE__)
static void load_page(SH4CPU *cpu, int dirty) {
    /* 4 Ko, lecture-écriture partout, partagé, valide ; D selon l'essai. */
    cpu->ptel = PAGE | 0x100u | 0x10u | 0x60u | 0x08u | 0x02u | (dirty ? 0x04u : 0u);
    cpu->ptea = 0;
    sh4_ldtlb(cpu);
}
void sh4_call_indirect(SH4CPU *cpu) {
    if (cpu->pc == VBR + 0x400u) {
        ++misses; printf("handler miss\n");
        CHECK(cpu->expevt == expected && cpu->tea == VIRTUAL);
        CHECK(cpu->pteh == ((VIRTUAL & 0xfffffc00u) | ASID));
        CHECK(cpu->spc == CALLER && cpu->sgr == cpu->r[15]);
        CHECK((cpu->sr & (SR_MD | SR_BL | SR_RB)) == (SR_MD | SR_BL | SR_RB));
        CHECK(cpu->r[7] == 0xff000000u);           /* banc 1 du gestionnaire */
        cpu->r[0] = 0xdeadbeefu; cpu->r[1] = 0xdeadbeefu;
        if (mode != NO_LOAD) load_page(cpu, mode != CLEAN_PAGE);
        if (mode == RETURNS_ELSEWHERE) cpu->spc = ELSEWHERE;
        $RTE
        return;
    }
    if (cpu->pc == VBR + 0x100u) {
        ++generals; printf("handler general\n");
        CHECK(mode == CLEAN_PAGE && cpu->expevt == 0x80u && cpu->tea == VIRTUAL);
        /* Comme une écriture associative dans la table : l'entrée existante
         * reçoit son bit D (une seconde entrée ferait un double succès). */
        for (int i = 0; i < 64; ++i)
            if ((cpu->utlb_addr[i] & 0x100u) && !((cpu->utlb_addr[i] ^ VIRTUAL) & 0xfffff000u)) {
                cpu->utlb_data1[i] |= 4u; cpu->utlb_addr[i] |= 0x200u;
            }
        $RTE
        return;
    }
    CHECK(0);
}
int main(int argc, char **argv) {
    mode = argc > 1 ? atoi(argv[1]) : WRITE_MISS;
    SH4CPU cpu = {0};
    cpu.vbr = VBR; cpu.mmucr = mode == MMU_OFF ? 0u : 1u; cpu.sr = SR_MD; cpu.pc = CALLER;
    cpu.pteh = ASID; cpu.r[15] = 0x8c0ffe00u;
    for (int i = 0; i < 8; ++i) { cpu.r[i] = 0x1000u + i; cpu.r_bank[i] = 0x2000u + i; }
    cpu.r_bank[7] = 0xff000000u;
    if (mode != COARSE_P4) sh4_set_accurate_p4(1);
    sh4_mmu_exception_hook = mmu_exception;   /* comme sh4_init */
    if (mode == BLOCKED) cpu.sr |= SR_BL;
    uint32_t sr = cpu.sr, physical = 0;
    Sh4MmuAccess access = mode == INSTRUCTION_MISS ? SH4_MMU_INSTRUCTION : mode == READ_MISS ? SH4_MMU_READ : SH4_MMU_WRITE;
    expected = access == SH4_MMU_WRITE ? 0x60u : 0x40u;
    if (access == SH4_MMU_INSTRUCTION) sh4_code_address(&cpu, VIRTUAL, &physical);
    else physical = mmu_resolve(&cpu, VIRTUAL, access);
    if (mode == MMU_OFF) {
        CHECK(physical == (VIRTUAL & 0x1fffffffu) && !misses && !generals);
    } else {
        CHECK(physical == (PAGE | (VIRTUAL & 0xfffu)));
        CHECK(misses == 1 && generals == (mode == CLEAN_PAGE));
        /* La page est chargée : un second accès ne refait pas d'exception. */
        CHECK(mmu_resolve(&cpu, VIRTUAL + 4, SH4_MMU_WRITE) == (PAGE | ((VIRTUAL + 4) & 0xfffu)));
        CHECK(misses == 1 && generals == (mode == CLEAN_PAGE));
    }
    CHECK(cpu.pc == CALLER && cpu.sr == sr && cpu.r[15] == 0x8c0ffe00u);
    for (int i = 0; i < 7; ++i) CHECK(cpu.r[i] == 0x1000u + i);
    CHECK(cpu.r[7] == 0x1007u && cpu.r_bank[7] == 0xff000000u);
    printf("{\"mode\":%d,\"physical\":%u,\"misses\":%d,\"generals\":%d}\n", mode, physical, misses, generals);
    return 0;
}
'''

# mode -> (code de sortie, gestionnaire appelé)
EXPECTED = {1: (0, True), 2: (0, True), 3: (0, True), 4: (0, True), 5: (1, True), 6: (1, True),
            7: (1, False), 8: (1, False), 9: (0, False)}


@unittest.skipUnless(sys.platform == 'win32' and CLANG, 'clang natif requis')
class MmuExceptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='mmu-exceptions-')
        cls.addClassCleanup(cls.temp.cleanup)
        folder = Path(cls.temp.name)
        state = CORE[CORE.index('static int g_accurate_p4 = 0;'):CORE.index('static uint16_t g_ipr')]
        parts = [PRE, state, function('void sh4_set_accurate_p4('), function('static void swap_banks('),
                 function('void sh4_take_exception('), function('void sh4_sr_restored('),
                 # Le raccourci de traduction : sh4_ldtlb et mmu_resolve s'en servent.
                 CORE[CORE.index('typedef struct { uint32_t tag, address'):CORE.index('static void mmu_utlb_addr_write(')],
                 function('void sh4_ldtlb('), function('static int mmu_matches('),
                 function('static __attribute__((noinline)) Sh4MmuResult mmu_lookup_scalar('),
                 '#if defined(__SSE2__)\n' + function('static __attribute__((noinline)) uint64_t mmu_refine_candidates(') + '\n#endif',
                 function('static Sh4MmuResult mmu_lookup('), function('Sh4MmuResult sh4_mmu_translate('),
                 function('static uint32_t mmu_event(Sh4MmuAccess access, Sh4MmuResult result) {'),
                 'int (*sh4_mmu_exception_hook)(SH4CPU *, uint32_t, Sh4MmuAccess, Sh4MmuResult);',
                 'void (*sh4_mmu_fatal_hook)(SH4CPU *);',
                 function('static int mmu_exception('), function('static uint32_t mmu_resolve('),
                 function('int sh4_code_address('), function('void sh4_mmu_abort('),
                 BODY.replace('$RTE', rte_code())]
        source = folder / 'mmu.c'
        source.write_text('\n'.join(parts), encoding='utf-8')
        cls.exe = folder / 'mmu.exe'
        built = subprocess.run([CLANG, '-std=gnu11', '-O1', '-I' + str(LAB / 'dcrecomp/include'),
                                str(source), '-o', str(cls.exe)], capture_output=True, text=True, timeout=60)
        if built.returncode:
            raise RuntimeError(built.stderr)

    def run_mode(self, mode):
        ran = subprocess.run([str(self.exe), str(mode)], capture_output=True, text=True, timeout=10)
        code, handler = EXPECTED[mode]
        self.assertEqual(ran.returncode, code, ran.stdout + ran.stderr)
        self.assertEqual('handler' in ran.stdout, handler, ran.stdout + ran.stderr)
        return ran

    def test_defaut_en_ecriture_charge_la_page_et_refait_l_acces(self):
        report = json.loads(self.run_mode(1).stdout.splitlines()[-1])
        self.assertEqual(report['misses'], 1)

    def test_defaut_d_instruction_au_repartiteur(self):
        self.run_mode(2)

    def test_defaut_en_lecture(self):
        self.run_mode(3)

    def test_premiere_ecriture_passe_par_le_gestionnaire_general(self):
        report = json.loads(self.run_mode(4).stdout.splitlines()[-1])
        self.assertEqual((report['misses'], report['generals']), (1, 1))

    def test_gestionnaire_qui_ne_charge_rien_s_arrete_apres_quelques_essais(self):
        ran = self.run_mode(5)
        self.assertEqual(ran.stdout.count('handler miss'), 4)
        self.assertIn('exception/retry unavailable', ran.stderr)

    def test_gestionnaire_qui_repart_ailleurs_est_refuse(self):
        ran = self.run_mode(6)
        self.assertIn("n'est pas revenu", ran.stderr)

    def test_bl_leve_est_refuse_sans_appeler_le_jeu(self):
        self.run_mode(7)

    def test_sans_modele_p4_exact_rien_ne_change(self):
        self.run_mode(8)

    def test_mmu_arretee_adresse_directe(self):
        self.run_mode(9)


if __name__ == '__main__':
    unittest.main(verbosity=2)
