"""Tâches Windows CE garées au haut de la pile du noyau (pal-prototype/threads.c).

Sega Rally 2 (03/12/2026) : une interruption prise dans KCall (0x8C0127B6)
entre le passage sur la pile du noyau (0x8C1457E0) et la marque d'imbrication
fait sauver la tâche par le noyau avec ce haut de pile. Plusieurs tâches
peuvent y attendre ensemble, et une autre peut y avoir pris une interruption
déjà terminée.

Le vrai threads.c est compilé avec de vraies fibres Windows et un noyau simulé
(exceptions, RTE, retours du répartiteur), aux adresses relevées sur le jeu.
Aucun jeu n'est lancé."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
THREADS = HERE / 'pal-prototype/threads.c'
bundled = HERE.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))

FIXTURE = r'''
#include <string.h>
uint32_t sh4_rte_count, sh4_rte_pc, sh4_rte_sp;
int sh4_ended_by_rte(const SH4CPU *cpu, uint32_t avant) { (void)cpu; (void)avant; return 0; }
void (*sh4_on_exception)(SH4CPU *cpu);
void (*sh4_native_unwind_hook)(uintptr_t frame);
static int depth_value, wince = 1;
static uint32_t vectors_value;
int sh4_irq_depth(void) { return depth_value; }
void sh4_set_irq_depth(int value) { depth_value = value; }
uint32_t sh4_irq_vectors(void) { return vectors_value; }
void sh4_set_irq_vectors(uint32_t mask) { vectors_value = mask; }
int sh4_api_return_pending(void) { return 0; }
int sh4_wince_threads(void) { return wince; }
void dcrecomp_dump_calltrace(int count) { (void)count; }

enum {
    KSTACK = 0x8C1457E0u,                        /* haut de la pile du noyau */
    A_PC = 0x8C0165C4u, A_PR = 0x8C019A0Cu,      /* tâche A, prise dans KCall */
    B_STACK = 0x0809FDECu, B_START = 0x8C01B6C6u,
    B_PC = 0x8C016B48u, B_PR = 0x8C016BC0u,      /* tâche B, prise dans KCall à son tour */
    C_STACK = 0x0C43FE08u, C_START = 0x8C01AE06u,
    REUSED = 0x0205FE70u, REUSED_PC = 0x8C0220ACu, REUSED_PR = 0x8C022182u,
    X = 0x8C00F000u
};
static SH4CPU cpu;
static const char *scenario;

static void report(const char *result) {
    printf("{\"result\":\"%s\",\"fiber\":%d,\"fibers\":%d,\"alive\":[", result,
           g_current ? (int)(g_current - g_threads) : -1, g_count);
    for (int i = 0; i < g_count; i++) printf("%s%d", i ? "," : "", g_threads[i].alive);
    printf("]}\n");
    fflush(stdout);
    exit(0);
}
/* Ce que fait sh4_take_exception avant d'entrer dans le vecteur. */
static void exception(uint32_t pc) { cpu.spc = pc; cpu.sgr = cpu.r[15]; sh4_on_exception(&cpu); }
/* Un RTE exécuté (sh4_sr_restored) : le noyau a chargé SPC, la pile et PR. */
static void rte(uint32_t pc, uint32_t sp, uint32_t pr) {
    cpu.pc = cpu.spc = pc; cpu.r[15] = sp; cpu.pr = pr;
    sh4_rte_count++; sh4_rte_pc = pc; sh4_rte_sp = sp;
}
/* Le répartiteur : l'appel parti de la pile sp0 (retour ret) revient sur une autre. */
static void returned(uint32_t sp0, uint32_t ret) { phantom_stack_switched(&cpu, sp0, ret, 0); }

static void task_b(void) {
    if (!strcmp(scenario, "second-rte")) {
        /* B, dans son KCall, prend une interruption sur la pile du noyau et en revient. */
        cpu.r[15] = KSTACK; exception(0x8C015FE0u); rte(0x8C015FE0u, KSTACK, B_START);
        /* Fin du KCall de B avec changement de tâche : le noyau reprend A. */
        rte(A_PC, KSTACK, A_PR); returned(B_STACK, B_START);
        report("B continued");
    }
    if (!strcmp(scenario, "deux-taches")) {
        /* B entre dans KCall et une interruption la prend au même haut de pile ; C démarre. */
        cpu.r[15] = KSTACK; cpu.pr = B_PR; exception(B_PC); rte(C_START, C_STACK, 0);
        returned(KSTACK, B_PR);
        if (cpu.pc != B_PC || cpu.pr != B_PR || cpu.r[15] != KSTACK) report("B wrong context");
        /* Fin du KCall de B avec changement de tâche : le noyau reprend A. */
        rte(A_PC, KSTACK, A_PR); returned(B_STACK, B_START);
        report("B continued");
    }
    /* Pile réutilisée : B, sur la place de A, s'arrête au même appel ; C démarre. */
    cpu.r[15] = REUSED; cpu.pr = REUSED_PR; exception(REUSED_PC); rte(C_START, C_STACK, 0);
    returned(REUSED, REUSED_PR);
    report("B resumed");
}

static void task_c(void) {
    /* C prend une exception à elle et en revient, puis le noyau reprend B. */
    cpu.r[15] = C_STACK; exception(C_START); rte(C_START, C_STACK, 0);
    if (!strcmp(scenario, "deux-taches")) rte(B_PC, KSTACK, B_PR);
    else if (!strcmp(scenario, "aucune")) rte(REUSED_PC + 0x100u, REUSED, 0x8C0FFFF0u);
    else rte(REUSED_PC, REUSED, REUSED_PR);
    returned(C_STACK, 0x8C01AE06u);
    report("C continued");
}

/* Une fibre neuve : thread_main appelle le répartiteur à son point de départ. */
void sh4_call_indirect(SH4CPU *c) {
    (void)c;
    if (g_current == &g_threads[1] && cpu.pc == B_START) task_b();
    if (g_current == &g_threads[2] && cpu.pc == C_START) task_c();
    report("new fiber");
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    scenario = argv[1];
    if (!fibers_ready(&cpu)) return 3;
    phantom_threads_enable();
    if (!strcmp(scenario, "meme-tache")) {
        /* Grandia II : le gestionnaire creuse la pile et revient par son RTE
         * 0x20C octets plus haut, sur la pile prise à l'exception. */
        wince = 0;
        cpu.r[15] = X; cpu.pr = 0x8C0B0000u; exception(0x8C0A0000u);
        rte(0x8C0A0000u, X, 0x8C0B0000u); returned(X - 0x20Cu, 0x8C0A1000u);
        report("same task");
    }
    if (!strcmp(scenario, "second-rte") || !strcmp(scenario, "deux-taches")) {
        /* A entre dans KCall : la pile est déjà celle du noyau quand une
         * interruption la prend ; le noyau sauve A et démarre B. */
        cpu.r[15] = KSTACK; cpu.pr = A_PR; exception(A_PC);
        rte(B_START, B_STACK, 0x01E08B8Cu); returned(KSTACK, A_PR);
    } else {
        /* A s'arrête à un appel sur sa pile ; B démarre ailleurs. */
        cpu.r[15] = REUSED; cpu.pr = REUSED_PR; exception(REUSED_PC);
        rte(B_START, B_STACK, 0); returned(REUSED, REUSED_PR);
    }
    if (cpu.pc != A_PC && cpu.pc != REUSED_PC) report("A wrong context");
    report("A resumed");
}
'''


@unittest.skipUnless(sys.platform == 'win32' and CLANG, 'needs Windows fibers and clang')
class PileDuNoyau(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='phantom-pile-noyau-')
        cls.addClassCleanup(cls.temporary.cleanup)
        folder = Path(cls.temporary.name)
        source = folder / 'pile_noyau.c'
        source.write_text(THREADS.read_text(encoding='utf-8') + '\n' + FIXTURE, encoding='utf-8')
        cls.executables = []
        for level in ('O0', 'O2'):
            exe = folder / ('pile-noyau-' + level + '.exe')
            built = subprocess.run([CLANG, '-std=gnu11', '-' + level, '-I' + str(HERE / 'dcrecomp/include'),
                                    str(source), '-o', str(exe)], capture_output=True, text=True, timeout=60)
            if built.returncode:
                raise AssertionError(built.stdout + built.stderr)
            cls.executables.append((level, exe))

    def run_scenario(self, scenario):
        results = []
        for level, exe in self.executables:
            done = subprocess.run([str(exe), scenario], capture_output=True, text=True, timeout=20)
            self.assertEqual(done.returncode, 0, level + ': ' + done.stdout + done.stderr)
            results.append((level, json.loads(done.stdout)))
        return results

    def test_second_rte_on_the_same_stack_resumes_the_other_task(self):
        # La tâche B a pris puis terminé une interruption au haut de la pile du
        # noyau ; le RTE suivant y reprend A, garée là : c'est A qui repart.
        for level, value in self.run_scenario('second-rte'):
            with self.subTest(optimization=level):
                self.assertEqual(value['result'], 'A resumed')
                self.assertEqual(value['fiber'], 0)
                self.assertEqual(value['fibers'], 2)

    def test_two_tasks_parked_on_the_kernel_stack_both_resume(self):
        # A puis B prises dans KCall au même haut de pile : le noyau reprend B
        # (son PR), puis A ; aucune n'est abandonnée, aucune fibre neuve.
        for level, value in self.run_scenario('deux-taches'):
            with self.subTest(optimization=level):
                self.assertEqual(value['result'], 'A resumed')
                self.assertEqual(value['fiber'], 0)
                self.assertEqual(value['fibers'], 3)
                self.assertEqual(value['alive'], [1, 1, 1])

    def test_reused_stack_still_resumes_the_most_recent(self):
        # Pile réutilisée par Windows CE, deux fibres arrêtées au même appel :
        # la plus récente reprend, l'ancienne est abandonnée (comme avant).
        for scenario in ('meme-retour', 'aucune'):
            for level, value in self.run_scenario(scenario):
                with self.subTest(scenario=scenario, optimization=level):
                    self.assertEqual(value['result'], 'B resumed')
                    self.assertEqual(value['fiber'], 1)
                    self.assertEqual(value['alive'], [0, 1, 1])

    def test_return_from_the_open_exception_stays_on_its_task(self):
        # Grandia II : le RTE qui termine l'exception, plus haut sur sa pile.
        for level, value in self.run_scenario('meme-tache'):
            with self.subTest(optimization=level):
                self.assertEqual(value['result'], 'same task')
                self.assertEqual(value['fiber'], 0)
                self.assertEqual(value['fibers'], 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
