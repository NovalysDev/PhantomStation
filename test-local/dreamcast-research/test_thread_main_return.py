"""Run the real fiber entry against guest returns, without building a game.

thread_main is extracted unchanged from pal-prototype/threads.c. The memory
and dispatcher are synthetic; Dino's translated scheduler epilogue below is
copied verbatim from game_code_8C1A9554.c, after continuation 0x8C1A931A.
The second dispatch records the caller destination, then ends with PR zero.
"""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
COMPILER = HERE.parents[1] / 'toolchain/bin/clang.exe'


def extract_function(source, signature):
    start = source.index(signature)
    brace = source.index('{', start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


PREAMBLE = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <setjmp.h>
#define WINAPI
typedef struct {uint32_t r[16],pc,pr,fpscr;} SH4CPU;
typedef struct {unsigned char ctx[256];int owner,irq_depth;uintptr_t mark;uint64_t scope;int native_expired;} ResumePoint;
typedef struct {uint32_t start_pc,start_pr; int alive;ResumePoint *restart;} GuestThread;
static GuestThread g_threads[1];
static uint32_t sh4_rte_count, sh4_rte_pc; static int g_instruction_exceptions, g_guest_return_kind;
enum { GUEST_RETURN_NONE, GUEST_RETURN_RTS, GUEST_RETURN_RTE };
/* These return-path cases start without an expired context. The real restart
 * path is covered by the Windows-fiber probe; fail if it is entered here. */
static int sh4_irq_depth(void){fputs("unexpected context restart\n",stderr);exit(23);}
static int phantom_ctx_save(void *ctx){(void)ctx;fputs("unexpected context save\n",stderr);exit(24);}
typedef struct {uint32_t address,value;} Cell;
static Cell memory[32]; static int cell_count;
static uint32_t calls[8]; static int call_count,ended,dino_return;
static uint32_t expected_return;
static SH4CPU *g_cpu;
static jmp_buf finish;
static void sh4_call_indirect(SH4CPU *cpu);
static uint32_t sh4_read32(SH4CPU *cpu,uint32_t address) {
    (void)cpu;
    for(int i=0;i<cell_count;i++) if(memory[i].address==address) return memory[i].value;
    fprintf(stderr,"unexpected guest read %08X\n",address); exit(20);
}
static void sh4_write32(SH4CPU *cpu,uint32_t address,uint32_t value) {
    (void)cpu;
    for(int i=0;i<cell_count;i++) if(memory[i].address==address){memory[i].value=value;return;}
    if(cell_count==32) exit(21);
    memory[cell_count++]=(Cell){address,value};
}
static void Sleep(unsigned ms){(void)ms;ended=1;longjmp(finish,1);}
/* Verbatim translated epilogue of Dino's scheduler (guest RTS at 8C1A93B2).
 * This PR is restored from guest memory, unlike the fiber's initial PR. */
static void dino_scheduler_epilogue(SH4CPU *cpu) {
    cpu->r[0] = (int32_t)(int16_t)0x0204u; /* 516 @0x8C1A93B8 */
    cpu->r[1] = 0x8C47E504u; /* @0x8C1A93C4 */
    cpu->r[2] = sh4_read32(cpu, cpu->r[0] + cpu->r[13]);
    cpu->r[2] += 1;
    sh4_write32(cpu, cpu->r[0] + cpu->r[13], cpu->r[2]);
    cpu->r[3] = sh4_read32(cpu, cpu->r[1]);
    sh4_write32(cpu, cpu->r[9], cpu->r[3]);
    cpu->r[2] = sh4_read32(cpu, cpu->r[15]);
    cpu->fpscr = cpu->r[2];
    cpu->r[15] += 4;
    cpu->pr = sh4_read32(cpu, cpu->r[15]); cpu->r[15] += 4;
    cpu->r[9] = sh4_read32(cpu, cpu->r[15]); cpu->r[15] += 4;
    cpu->r[10] = sh4_read32(cpu, cpu->r[15]); cpu->r[15] += 4;
    cpu->r[11] = sh4_read32(cpu, cpu->r[15]); cpu->r[15] += 4;
    cpu->r[12] = sh4_read32(cpu, cpu->r[15]); cpu->r[15] += 4;
    cpu->r[13] = sh4_read32(cpu, cpu->r[15]); cpu->r[15] += 4;
    cpu->r[14] = sh4_read32(cpu, cpu->r[15]); cpu->r[15] += 4; /* delay slot */
    return; /* rts */
}
'''

MAIN = r'''
static void sh4_call_indirect(SH4CPU *cpu) {
    if(call_count==8) exit(22);
    calls[call_count++]=cpu->pc;
    if(call_count==1) {
        if(dino_return==1) dino_scheduler_epilogue(cpu);
        else if(dino_return>=2) {
            /* Windows CE : RTE vers le programme, PR resté dans le noyau. */
            g_instruction_exceptions=dino_return!=3; g_guest_return_kind=GUEST_RETURN_RTE;
            cpu->pc=sh4_rte_pc=expected_return; sh4_rte_count+=dino_return!=4;
            cpu->pr=0x8C012286u;
            if(dino_return==5) g_guest_return_kind=GUEST_RETURN_RTS;
            if(dino_return==6) cpu->pc=0x8C013000u;
        }
        else cpu->pr=expected_return;
    } else cpu->pr=0;
}
int main(int argc,char **argv) {
    if(argc!=5) return 2;
    static SH4CPU cpu; static GuestThread t; g_cpu=&cpu;
    t.start_pc=(uint32_t)strtoul(argv[1],NULL,0);
    t.start_pr=(uint32_t)strtoul(argv[2],NULL,0);
    expected_return=(uint32_t)strtoul(argv[3],NULL,0);
    dino_return=atoi(argv[4]);t.alive=1;cpu.pr=t.start_pr;
    cpu.r[15]=0x8C407F74;cpu.r[13]=0x8C420000;cpu.r[9]=0x8C47E500;
    sh4_write32(&cpu,cpu.r[13]+0x204,4);
    sh4_write32(&cpu,0x8C47E504,0x8C001234);
    sh4_write32(&cpu,cpu.r[15],0x00040001); /* saved FPSCR */
    sh4_write32(&cpu,cpu.r[15]+4,expected_return); /* guest RTS destination */
    for(int i=0;i<6;i++) sh4_write32(&cpu,cpu.r[15]+8+4*i,0x99000000u+i);
    if(!setjmp(finish)) thread_main(&t);
    printf("{\"calls\":[");
    for(int i=0;i<call_count;i++) printf("%s%u",i?",":"",calls[i]);
    printf("],\"pr\":%u,\"sp\":%u,\"fpscr\":%u,\"alive\":%d,\"ended\":%d}\n",
           cpu.pr,cpu.r[15],cpu.fpscr,t.alive,ended);
    return 0;
}
'''


@unittest.skipUnless(COMPILER.is_file(), 'Local C compiler unavailable')
class ThreadReturnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='phantom-thread-return-test-')
        cls.addClassCleanup(cls.work.cleanup)
        source = (HERE / 'pal-prototype/threads.c').read_text(encoding='utf-8')
        entry = extract_function(source, 'static void WINAPI thread_main(void *param) {')
        path = Path(cls.work.name) / 'thread_return.c'
        core = (HERE / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')
        ended = extract_function(core, 'int sh4_ended_by_rte(const SH4CPU *cpu, uint32_t avant) {')
        path.write_text(PREAMBLE + ended + '\n' + entry + MAIN, encoding='utf-8')
        cls.executable = path.with_suffix('.exe')
        result = subprocess.run([str(COMPILER), '-std=c11', '-O0', str(path), '-o', str(cls.executable)],
                                capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    def run_return(self, entry, initial_pr, restored_pr, dino=0):
        result = subprocess.run([str(self.executable), hex(entry), hex(initial_pr), hex(restored_pr), str(int(dino))],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)
        self.assertEqual(value['ended'], 1)
        self.assertEqual(value['alive'], 0)
        self.assertEqual(value['pr'], 0)
        return value

    def test_dino_epilogue_follows_restored_guest_caller(self):
        value = self.run_return(0x8C1A931A, 0x8C1A931A, 0x8C199136, dino=True)
        self.assertEqual(value['calls'], [0x8C1A931A, 0x8C199136])
        self.assertEqual(value['sp'], 0x8C407F74 + 32)
        self.assertEqual(value['fpscr'], 0x00040001)

    def test_dino_epilogue_zero_pr_stops_without_reentering_start(self):
        value = self.run_return(0x8C1A931A, 0x8C1A931A, 0, dino=True)
        self.assertEqual(value['calls'], [0x8C1A931A])

    def test_rte_fiber_follows_changed_live_pr(self):
        value = self.run_return(0x8C15F908, 0x8C188480, 0x8C1705D0)
        self.assertEqual(value['calls'], [0x8C15F908, 0x8C1705D0])

    def test_rte_fiber_initial_zero_pr_does_not_hide_live_return(self):
        value = self.run_return(0x8C15F908, 0, 0x8C1705D0)
        self.assertEqual(value['calls'], [0x8C15F908, 0x8C1705D0])

    def test_ordinary_function_unchanged_exit_and_zero_end_are_preserved(self):
        value = self.run_return(0x8C17C634, 0x8C17C6A4, 0x8C17C6A4)
        self.assertEqual(value['calls'], [0x8C17C634, 0x8C17C6A4])
        value = self.run_return(0x8C15F908, 0, 0)
        self.assertEqual(value['calls'], [0x8C15F908])

    def test_windows_ce_system_call_resumes_the_program_at_its_rte(self):
        """Nightmare Creatures II : PR (8C012286, noyau) n'est pas la suite du programme."""
        value = self.run_return(0x8C016C10, 0x8C012276, 0x01E187A0, dino=2)
        self.assertEqual(value['calls'], [0x8C016C10, 0x01E187A0])
        # Autre jeu, RTE d'avant, fin par RTS, ou code appelé après le RTE : PR, comme avant.
        for cas in (3, 4, 5, 6):
            with self.subTest(cas=cas):
                self.assertEqual(self.run_return(0x8C016C10, 0x8C012276, 0x01E187A0, dino=cas)['calls'], [0x8C016C10, 0x8C012286])


if __name__ == '__main__':
    unittest.main(verbosity=2)
