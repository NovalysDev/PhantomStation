"""Execute emitted MOV.B/W/L @-Rn: aliasing and failed-write atomicity.

Reference: flyinghead/flycast core/hw/sh4/interpr/sh4_opcodes.cpp,
handlers i0010_nnnn_mmmm_0100 /0101 /0110: write before committing Rn.
"""
from pathlib import Path
import importlib.util
import os
import subprocess
import tempfile
import unittest

LAB=Path(__file__).resolve().parent
SOURCE=Path(os.environ.get('PHANTOM_TEST_COMPILER',LAB/'dcrecomp/tools/static_recompile.py'))
CLANG=LAB.parents[1]/'toolchain/bin/clang.exe'

class Predecrement(unittest.TestCase):
    @unittest.skipUnless(CLANG.is_file(), 'Windows C compiler unavailable')
    def test_emitted_stores_execute_before_register_commit(self):
        spec=importlib.util.spec_from_file_location('predecrement_compiler',SOURCE)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        compiler=module.SH4Recompiler(b'')
        code=['''#include <stdint.h>
#include <stdio.h>
#include <setjmp.h>
#include <stdlib.h>
typedef struct {uint32_t r[16];} SH4CPU;
static SH4CPU state;static uint32_t expected[16];static jmp_buf escape;
static unsigned trap,attempts,writes,width;static uint32_t seen_address,seen_value;
static void store(uint32_t a,uint32_t v,unsigned w){attempts++;for(unsigned r=0;r<16;r++)if(state.r[r]!=expected[r]){fprintf(stderr,"register changed before write commit\\n");exit(6);}if(trap)longjmp(escape,1);writes++;seen_address=a;seen_value=v;width=w;}
void sh4_write8(SH4CPU*c,uint32_t a,uint8_t v){store(a,v,1);}
void sh4_write16(SH4CPU*c,uint32_t a,uint16_t v){store(a,v,2);}
void sh4_write32(SH4CPU*c,uint32_t a,uint32_t v){store(a,v,4);}
''']
        cases=[]
        for byte_width,low in [(1,4),(2,5),(4,6)]:
            for n in range(16):
                for m in range(16):
                    name=f'op_{byte_width}_{n}_{m}'
                    op=0x2000|(n<<8)|(m<<4)|low
                    emitted,*_=compiler.recompile_instruction(op,0x8c010000)
                    code.append(f'void {name}(SH4CPU*cpu){{{emitted}}}\n')
                    cases.append((name,byte_width,n,m))
        code.append('typedef struct{void(*op)(SH4CPU*);unsigned width,n,m;} Case;\nstatic const Case cases[]={\n')
        code.extend(f'{{{name},{w},{n},{m}}},\n' for name,w,n,m in cases)
        code.append('''};
int main(){unsigned count=0;
for(unsigned i=0;i<sizeof(cases)/sizeof(*cases);i++){const Case*t=&cases[i];
for(unsigned failure=0;failure<2;failure++){
for(unsigned r=0;r<16;r++)state.r[r]=expected[r]=0x10203040u+r*0x01010101u;
trap=failure;attempts=writes=0;
if(setjmp(escape)==0){t->op(&state);if(failure)return 1;}
else if(!failure)return 2;
if(attempts!=1||writes!=(failure?0u:1u))return 3;
for(unsigned r=0;r<16;r++){uint32_t want=expected[r]-(!failure&&r==t->n?t->width:0u);
if(state.r[r]!=want){fprintf(stderr,"base changed on failed write or wrong decrement case=%u r=%u failure=%u\\n",i,r,failure);return 4;}}
if(!failure){uint32_t mask=t->width==1?255u:t->width==2?65535u:0xffffffffu;
if(seen_address!=expected[t->n]-t->width||seen_value!=(expected[t->m]&mask)||width!=t->width){fprintf(stderr,"wrong address/value case=%u n=%u m=%u width=%u\\n",i,t->n,t->m,t->width);return 5;}}
count++;}}
printf("PASS %u emitted store cases incl aliasing and fault-before-commit\\n",count);return 0;}
''')
        env=os.environ.copy();env['PATH']=str(CLANG.parent)+os.pathsep+env.get('PATH','')
        with tempfile.TemporaryDirectory(prefix='predecrement-') as temp:
            path=Path(temp);src=path/'test.c';src.write_text(''.join(code),encoding='utf-8')
            for optimization in ('-O0','-O2'):
                with self.subTest(optimization=optimization):
                    exe=path/('test'+optimization+'.exe')
                    build=subprocess.run([str(CLANG),'-std=c11',optimization,str(src),'-o',str(exe)],capture_output=True,text=True,env=env,timeout=60)
                    self.assertEqual(build.returncode,0,build.stderr)
                    run=subprocess.run([str(exe)],capture_output=True,text=True,env=env,timeout=15)
                    self.assertEqual(run.returncode,0,run.stderr)
                    self.assertIn('PASS 1536 emitted store cases',run.stdout)

if __name__=='__main__':unittest.main()
