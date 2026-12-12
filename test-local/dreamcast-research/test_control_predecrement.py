"""STS.L/STC.L must commit Rn only after a successful store.

Reference: flyinghead/flycast core/hw/sh4/interpr/sh4_opcodes.cpp, STS.L/STC.L.
The generated instruction runs with the actual CPU header and a trapping store.
"""
from pathlib import Path
import importlib.util,os,subprocess,tempfile,unittest
LAB=Path(__file__).resolve().parent
CLANG=LAB.parents[1]/'toolchain/bin/clang.exe'

@unittest.skipUnless(CLANG.is_file(),'native clang required')
class ControlPredecrement(unittest.TestCase):
    def test_every_control_store_register_and_fault_before_commit(self):
        spec=importlib.util.spec_from_file_location('control_store_compiler',LAB/'dcrecomp/tools/static_recompile.py')
        compiler=importlib.util.module_from_spec(spec);spec.loader.exec_module(compiler)
        translator=compiler.SH4Recompiler(b'')
        forms=[(0x4002,'mach'),(0x4012,'macl'),(0x4022,'pr'),(0x4052,'fpul'),(0x4062,'fpscr'),
               (0x4003,'sr'),(0x4013,'gbr'),(0x4023,'vbr'),(0x4033,'ssr'),(0x4043,'spc'),
               (0x4032,'sgr'),(0x40f2,'dbr')]+[(0x4083|(bank<<4),f'r_bank[{bank}]') for bank in range(8)]
        code=['''#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#include "recompiler/sh4_cpu.h"
void sh4_fpu_disabled(SH4CPU *cpu, uint32_t pc, int slot) { abort(); }
static SH4CPU state,before;static jmp_buf escape;
static unsigned trap,attempts,writes;static uint32_t address,value;
void sh4_write32(SH4CPU*c,uint32_t a,uint32_t v){
 if(c!=&state || memcmp(&state,&before,sizeof state)){fprintf(stderr,"register committed before store/fault\\n");exit(10);}
 ++attempts;if(trap)longjmp(escape,1);++writes;address=a;value=v;
}
''']
        # Exercise the actual FP system-register store helper, including its
        # commit-after-store behavior. FD is clear in this memory-fault fixture.
        source=(LAB/'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')
        start=source.index('void sh4_fpu_store_sys_at(')
        end=source.index('{',start)+1;depth=1
        while depth:
            depth+=(source[end]=='{')-(source[end]=='}');end+=1
        code.append(source[start:end]+'\n')
        rows=[]
        for opcode,field in forms:
            for n in range(16):
                name=f'control_{opcode:04x}_{n}'
                emitted=translator.recompile_instruction(opcode|(n<<8),0x8c010000)[0]
                code.append(f'void {name}(SH4CPU*cpu){{{emitted}}}\n')
                rows.append((name,n,field))
        code.append('typedef struct{void(*fn)(SH4CPU*);unsigned n;size_t field;} Op;\nstatic const Op ops[]={\n')
        code.extend(f'{{{name},{n},offsetof(SH4CPU,{field})}},\n' for name,n,field in rows)
        code.append('''};
int main(void){unsigned checks=0;
for(unsigned i=0;i<sizeof(ops)/sizeof(*ops);i++)for(unsigned low=0;low<2;low++)for(unsigned fault=0;fault<2;fault++){
 const Op *o=&ops[i];memset(&state,0,sizeof state);
 for(unsigned r=0;r<16;r++)state.r[r]=low?0:0x10000000u+r*0x01010101u;
 state.mach=0x12345678;state.macl=0x87654321;state.pr=0x8c010100;state.fpul=0x42424242;state.fpscr=0x40001;
 state.sr=0x40000001;state.gbr=0x8c030000;state.vbr=0x8c010000;state.ssr=0x20;state.spc=0x8c020000;state.sgr=0x8cfffffc;state.dbr=0x8c050000;
 for(unsigned b=0;b<8;b++)state.r_bank[b]=0xaabb0000u+b;
 before=state;attempts=writes=0;trap=fault;uint32_t expected_value;
 memcpy(&expected_value,(unsigned char*)&before+o->field,4);
 if(setjmp(escape)==0){o->fn(&state);if(fault)return 1;}else if(!fault)return 2;
 SH4CPU expected=before;if(!fault)expected.r[o->n]-=4u;
 if(memcmp(&state,&expected,sizeof state) || attempts!=1 || writes!=!fault)return 3;
 if(!fault && (address!=before.r[o->n]-4u || value!=expected_value))return 4;
 checks++;
}printf("PASS %u control stores including faults\\n",checks);return 0;}
''')
        with tempfile.TemporaryDirectory(prefix='control-predecrement-') as temporary:
            folder=Path(temporary);source=folder/'stores.c';source.write_text(''.join(code),encoding='utf-8')
            for optimization in ('-O0','-O2'):
                with self.subTest(optimization=optimization):
                    exe=folder/('stores'+optimization+'.exe')
                    built=subprocess.run([str(CLANG),'-std=c11',optimization,'-include','stddef.h',
                        '-I'+str(LAB/'dcrecomp/include'),str(source),'-o',str(exe)],capture_output=True,text=True,timeout=60)
                    self.assertEqual(built.returncode,0,built.stdout+built.stderr)
                    ran=subprocess.run([str(exe)],capture_output=True,text=True,timeout=15)
                    self.assertEqual(ran.returncode,0,ran.stdout+ran.stderr)
                    self.assertIn('PASS 1280 control stores including faults',ran.stdout)

if __name__=='__main__':unittest.main(verbosity=2)
