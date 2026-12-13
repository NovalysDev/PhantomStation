"""Run the real resume-point selector with synthetic live guest contexts.

No game or generated game code is compiled. The two small C functions are
extracted unchanged from threads.c and linked with minimal scheduler state.
"""
import os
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


@unittest.skipUnless(COMPILER.is_file(), 'Local C compiler unavailable')
class ResumePointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='phantom-setjmp-test-')
        cls.addClassCleanup(cls.work.cleanup)
        source = (HERE / 'pal-prototype/threads.c').read_text(encoding='utf-8')
        slot = extract_function(source, '__attribute__((noinline)) void *phantom_setjmp_slot')
        point = extract_function(source, 'static ResumePoint *resume_point(uint32_t sp, uint32_t pc) {')
        preamble = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MAX_RESUME 128
#define MAX_THREADS 64
typedef struct { uint32_t r[16],pr; } SH4CPU;
typedef struct { int alive; } GuestThread;
typedef struct { _Alignas(16) unsigned char ctx[256]; uint32_t buf,sp,ret;
                 int owner,irq_depth; uintptr_t mark; uint64_t scope; int native_expired; uint64_t saved; struct Sh4CallFrame *frames; } ResumePoint;
static struct Sh4CallFrame *sh4_call_frames;
static GuestThread g_threads[MAX_THREADS];
static GuestThread *g_current;
static ResumePoint g_resume[MAX_RESUME];
static uint32_t g_watch_ret=1;
static int g_count=2, fake_irq_depth;
static int sh4_irq_depth(void){return fake_irq_depth;}
static uint64_t GetTickCount64(void){return 1;}
'''
        main = r'''
int main(int argc, char **argv) {
 SH4CPU cpu={0}; g_threads[0].alive=g_threads[1].alive=1;
 cpu.r[4]=0x8C2D6918; cpu.r[15]=0x8C00F390; cpu.pr=0x8C051FB4;
 g_current=&g_threads[0]; fake_irq_depth=2;
 void *first=phantom_setjmp_slot(&cpu);
 if (!strcmp(argv[1],"full")) {
   for(int i=0;i<MAX_RESUME;i++) {
     g_resume[i].mark=UINTPTR_MAX; g_resume[i].owner=0;
     g_resume[i].buf=0x1000u+i*4; g_resume[i].sp=0x8000u+i*4; g_resume[i].ret=0x4000u+i*4;
   }
   g_current=&g_threads[1]; phantom_setjmp_slot(&cpu);
   fprintf(stderr,"ERROR: overwrote a live resume point\n"); return 7;
 }
 if (!strcmp(argv[1],"same")) {
   fake_irq_depth=7; void *second=phantom_setjmp_slot(&cpu);
   if(first!=second || g_resume[0].irq_depth!=7) return 8;
 } else if (!strcmp(argv[1],"newest")) {
   /* 102 Dalmatians: one scheduler stack and return site, a buffer per task,
    * saved from two fibers. The restore must find the latest save. */
   cpu.r[4]=0x8C2D6A00; void *mid=phantom_setjmp_slot(&cpu);
   g_current=&g_threads[1]; cpu.r[4]=0x8C2D6B00; void *last=phantom_setjmp_slot(&cpu);
   ResumePoint *found=resume_point(0x8C00F390,0x8C051FB4);
   if(first==last || mid==last || !found || found->ctx!=last || found->owner!=1) return 11;
 } else {
   int dead=!strcmp(argv[1],"dead");
   if(dead) g_threads[0].alive=0;
   if(strcmp(argv[1],"same-owner")) g_current=&g_threads[1];
   cpu.r[15]=0x8C2CDD9C;
   void *second=phantom_setjmp_slot(&cpu);
   if(dead) { if(first!=second) return 9; }
   else if(first==second || !resume_point(0x8C00F390,0x8C051FB4)
             || !resume_point(0x8C2CDD9C,0x8C051FB4)) return 10;
 }
 puts("OK"); return 0;
}
'''
        path = Path(cls.work.name) / 'resume.c'
        path.write_text(preamble + slot + '\n' + point + main, encoding='utf-8')
        cls.executable = Path(cls.work.name) / 'resume.exe'
        built = subprocess.run([str(COMPILER), '-std=c11', '-O0', '-fno-omit-frame-pointer',
                                str(path), '-o', str(cls.executable)], capture_output=True, text=True, timeout=60)
        if built.returncode:
            raise RuntimeError(built.stdout + built.stderr)

    def run_case(self, case):
        env = {key: value for key, value in os.environ.items() if not key.startswith('PHANTOM_')}
        return subprocess.run([str(self.executable), case], env=env,
                              capture_output=True, text=True, timeout=5)

    def test_shared_scratch_keeps_other_live_fiber_resume(self):
        result = self.run_case('other-owner')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('OK', result.stdout)

    def test_shared_scratch_keeps_other_live_stack_on_same_fiber(self):
        result = self.run_case('same-owner')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_same_buffer_stack_return_and_owner_update_existing_slot(self):
        result = self.run_case('same')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_restore_finds_latest_save_of_same_stack_and_return(self):
        result = self.run_case('newest')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_dead_fiber_context_can_be_reused(self):
        result = self.run_case('dead')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_full_live_table_stops_explicitly_instead_of_overwriting(self):
        result = self.run_case('full')
        self.assertEqual(result.returncode, 1)
        self.assertIn('[FATAL] no free guest resume point (128 live contexts)', result.stderr)


if __name__ == '__main__':
    unittest.main()
