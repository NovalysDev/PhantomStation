"""Run the production fiber entry through multiple guest caller returns.

F355's real translated epilogue is compiled verbatim with synthetic memory
and call lookup; no game, engine build, or local source variant is used.
"""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
LAB = HERE
COMPILER = LAB.parents[1] / 'toolchain/bin/clang.exe'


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
#include <string.h>
#include <setjmp.h>
#define WINAPI
typedef struct {uint32_t r[16],pc,pr;} SH4CPU;
typedef struct {unsigned char ctx[256];int owner,irq_depth;uintptr_t mark;uint64_t scope;int native_expired;} ResumePoint;
typedef struct {uint32_t start_pc,start_pr;int alive;ResumePoint *restart;} GuestThread;
static GuestThread g_threads[1];
static uint32_t sh4_rte_count;
static int sh4_ended_by_rte(const SH4CPU *cpu,uint32_t avant){(void)cpu;(void)avant;return 0;}
/* These return-path cases start without an expired context. The real restart
 * path is covered by the Windows-fiber probe; fail if it is entered here. */
static int sh4_irq_depth(void){fputs("unexpected context restart\n",stderr);exit(23);}
static int phantom_ctx_save(void *ctx){(void)ctx;fputs("unexpected context save\n",stderr);exit(24);}
typedef struct {uint32_t address,value;} Cell;
static SH4CPU *g_cpu;
static jmp_buf finish;
static Cell memory[16];static int cell_count,call_count,ended;
static uint32_t calls[16],sh4_sp_loads;
static const char *scenario;
static int levels;
static void sh4_call_indirect(SH4CPU *cpu);
static uint32_t sh4_read32(SH4CPU *cpu,uint32_t address) {
    (void)cpu;
    for(int i=0;i<cell_count;i++)if(memory[i].address==address)return memory[i].value;
    fprintf(stderr,"unexpected guest read %08X\n",address);exit(20);
}
static void store(uint32_t address,uint32_t value){memory[cell_count++]=(Cell){address,value};}
static void Sleep(unsigned milliseconds){(void)milliseconds;ended=1;longjmp(finish,1);}
/* Verbatim F355 translated continuation epilogue, including stack-load count. */
static void f355_epilogue(SH4CPU *cpu) {
    cpu->r[15] = cpu->r[14]; sh4_sp_loads++;
    cpu->pr = sh4_read32(cpu, cpu->r[15]); cpu->r[15] += 4;
    cpu->r[14] = sh4_read32(cpu, cpu->r[15]); cpu->r[15] += 4; /* delay slot */
    return; /* rts */
}
'''

MAIN = r'''
static void sh4_call_indirect(SH4CPU *cpu) {
    if(call_count==16)exit(21);
    calls[call_count++]=cpu->pc;
    if(!strcmp(scenario,"missing") || (!strcmp(scenario,"missing-caller") && call_count==2))return;
    if(!strcmp(scenario,"leaf")){if(call_count==2)cpu->pr=0;return;}
    if(!strcmp(scenario,"same-pc-new-stack")){
        cpu->r[15]+=8;if(call_count==3)cpu->pr=0;return;
    }
    if(call_count==1){cpu->pr=levels?0x8C0E8B2E:0;return;}
    f355_epilogue(cpu);
}
int main(int argc,char **argv) {
    if(argc!=3)return 2;
    static SH4CPU cpu;static GuestThread t;g_cpu=&cpu;
    scenario=argv[1];levels=atoi(argv[2]);t.start_pc=0x8C0F44B0;t.start_pr=t.start_pc;
    t.alive=1;cpu.pc=t.start_pc;cpu.pr=t.start_pr;cpu.r[15]=0x8C0070C8;cpu.r[14]=0x8C0070E0;
    if(!strcmp(scenario,"leaf"))cpu.pr=0x8C0E8B2E;
    store(0x8C0070E0,levels>=2?0x8C0E832A:0);store(0x8C0070E4,0x8C0070F0);
    store(0x8C0070F0,levels>=3?0x8C000ABC:0);store(0x8C0070F4,0x8C007100);
    store(0x8C007100,0);store(0x8C007104,0);
    if(!setjmp(finish))thread_main(&t);
    printf("{\"calls\":[");for(int i=0;i<call_count;i++)printf("%s%u",i?",":"",calls[i]);
    printf("],\"pr\":%u,\"sp\":%u,\"alive\":%d,\"ended\":%d}\n",cpu.pr,cpu.r[15],t.alive,ended);
    return 0;
}
'''


class ReturnChainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='phantom-return-chain-test-')
        cls.addClassCleanup(cls.work.cleanup)
        real = extract_function((LAB / 'pal-prototype/threads.c').read_text(encoding='utf-8'),
                                'static void WINAPI thread_main(void *param) {')
        path = Path(cls.work.name) / 'thread_main_chain.c'
        path.write_text(PREAMBLE + real + MAIN, encoding='utf-8')
        cls.executable = path.with_suffix('.exe')
        result = subprocess.run([str(COMPILER), '-std=c11', '-O0', str(path), '-o', str(cls.executable)],
                                capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    def probe(self, case='chain', levels=2):
        return subprocess.run([str(self.executable), case, str(levels)],
                              capture_output=True, text=True, timeout=5)

    def value(self, case='chain', levels=2):
        result = self.probe(case, levels)
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)
        self.assertEqual(value['ended'], 1)
        self.assertEqual(value['alive'], 0)
        self.assertEqual(value['pr'], 0)
        return value

    def test_follows_two_caller_returns_to_zero(self):
        value = self.value()
        self.assertEqual(value['calls'], [0x8C0F44B0, 0x8C0E8B2E, 0x8C0E832A])
        self.assertEqual(value['sp'], 0x8C0070F8)

    def test_follows_three_caller_returns_to_zero(self):
        value = self.value(levels=3)
        self.assertEqual(value['calls'], [0x8C0F44B0, 0x8C0E8B2E, 0x8C0E832A, 0x8C000ABC])
        self.assertEqual(value['sp'], 0x8C007108)

    def test_zero_return_stops_immediately(self):
        value = self.value(levels=0)
        self.assertEqual(value['calls'], [0x8C0F44B0])

    def test_unchanged_pc_pr_sp_stops_with_explicit_diagnostic(self):
        result = self.probe('missing')
        self.assertEqual(result.returncode, 1)
        self.assertIn('[FATAL]', result.stderr)
        self.assertIn('unchanged pc/pr/sp 8C0F44B0/8C0F44B0/8C0070C8', result.stderr)
        self.assertNotIn('has nowhere left to run', result.stderr)

    def test_missing_caller_does_not_silently_finish_a_live_thread(self):
        result = self.probe('missing-caller')
        self.assertEqual(result.returncode, 1)
        self.assertIn('cannot continue at 8C0E8B2E', result.stderr)
        self.assertNotIn('has nowhere left to run', result.stderr)

    def test_unchanged_leaf_with_different_return_is_not_no_progress(self):
        value = self.value('leaf')
        self.assertEqual(value['calls'], [0x8C0F44B0, 0x8C0E8B2E])

    def test_same_return_address_with_changing_stack_can_progress(self):
        value = self.value('same-pc-new-stack')
        self.assertEqual(value['calls'], [0x8C0F44B0] * 3)
        self.assertEqual(value['sp'], 0x8C0070C8 + 24)


if __name__ == '__main__':
    unittest.main(verbosity=2)
