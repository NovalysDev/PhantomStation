"""Patched dispatcher must check the compiled BOOT key, independent of PC VA.

Actual generated dispatcher, boot matcher and MMU primitives; synthetic code.
"""
from pathlib import Path
import os,struct,subprocess,tempfile,unittest
import apprentissage as learning
from replaced_boot import write_boot_signatures
from test_mmu import load_tool

LAB=Path(__file__).resolve().parent
CLANG=LAB.parents[1]/'toolchain/bin/clang.exe'

PROBE=r'''
#include "recompiler/sh4_cpu.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include "mmu-block.c"
uint32_t sh4_reloc,sh4_sp_loads,sh4_unresolved_count,sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
void sh4_rts_completed(SH4CPU*c){(void)c;}
static unsigned calls,replaced,unresolved;
static uint32_t observed_reloc;
bool sh4_bios_syscall(SH4CPU*c){(void)c;return false;}
bool sh4_stubbed_function(uint32_t a,uint32_t*v){(void)a;(void)v;return false;}
int sh4_handle_instruction_exception(SH4CPU*c){(void)c;return 0;}
void phantom_stack_switched(SH4CPU*c,uint32_t a,uint32_t b,int d){(void)c;(void)a;(void)b;(void)d;abort();}
void phantom_replaced_boot(SH4CPU*c){(void)c;replaced++;}
void phantom_unresolved(SH4CPU*c){(void)c;unresolved++;}
void (*phantom_learned_function(SH4CPU*c,uint32_t a))(SH4CPU*){(void)c;(void)a;return 0;}
void (*phantom_learned_virtual(SH4CPU*c,uint32_t*k))(SH4CPU*){(void)c;(void)k;return 0;}
void func_8C010000(SH4CPU*c){(void)c;calls++;observed_reloc=sh4_reloc;}
void func_8C010100(SH4CPU*c){(void)c;calls++;observed_reloc=sh4_reloc;}
void sh4_call_indirect(SH4CPU*);
int main(void){
 SH4CPU c={0};c.sr=SR_MD;c.ram_size=16u<<20;c.ram=calloc(1,c.ram_size);assert(c.ram);
 const unsigned char body[]={7,0xe0,0x0b,0,9,0};
 memcpy(c.ram+0x10000,body,sizeof body);memcpy(c.ram+0x10100,body,sizeof body);
 c.mmucr=1;c.pteh=0x00100007;c.ptel=0x0c010174;sh4_ldtlb(&c);
 sh4_reloc=0x55;c.pc=0x00100000;sh4_call_indirect(&c);
 assert(calls==1 && observed_reloc==0x740f0000u && sh4_reloc==0x55);
 c.ram[0x10000]=9;c.pc=0x00100000;sh4_call_indirect(&c);
 assert(calls==1 && replaced==1 && unresolved==1 && sh4_reloc==0x55);
 /* Relocated bootstrap fallback has a different compiled key and live PA. */
 c.mmucr=0;memcpy(c.ram+0x4000,body,sizeof body);
 c.pc=0xac004000u;sh4_call_indirect(&c);
 assert(calls==2 && observed_reloc==(uint32_t)-0xc100 && sh4_reloc==0x55);
 c.ram[0x4000]=9;c.pc=0xac004000u;sh4_call_indirect(&c);
 assert(calls==2 && replaced==2 && unresolved==2 && sh4_reloc==0x55);
 memcpy(c.ram+0x10000,body,sizeof body);c.pc=0x8c010000u;sh4_call_indirect(&c);
 c.pc=0xac010000u;sh4_call_indirect(&c);assert(calls==4 && !observed_reloc);
 free(c.ram);return 0;
}
'''

@unittest.skipUnless(CLANG.is_file(),'native clang required')
class BootIdentityDispatch(unittest.TestCase):
    def test_virtual_pc_and_bootstrap_copy_keep_correct_compiled_identity_key(self):
        with tempfile.TemporaryDirectory(prefix='boot-identity-dispatch-') as name:
            stage=Path(name);src=stage/'src/game';inc=stage/'include/game'
            src.mkdir(parents=True);inc.mkdir(parents=True)
            boot=bytearray(b'\x11'*0x106)
            for offset in (0,0x100):boot[offset:offset+6]=struct.pack('<3H',0xe007,0xb,9)
            compiler=load_tool('static_recompile').SH4Recompiler(bytes(boot))
            compiler.guarded_native_calls=True
            compiler.functions={0x8c010000:{'end':0x8c010006},0x8c010100:{'end':0x8c010106}}
            compiler.recompile_all(str(src))
            compiler.generate_header(str(inc/'game_functions.h'))
            compiler.generate_dispatch_table(str(src/'dispatch_table.c'))
            learning.patch_dispatch(stage)
            write_boot_signatures(stage,bytes(boot))
            core=(LAB/'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')
            first=core.index('/* MMU primitives:');last=core.index('/* End MMU primitives. */',first)
            (stage/'mmu-block.c').write_text(core[first:last],encoding='utf-8')
            (stage/'probe.c').write_text(PROBE,encoding='utf-8')
            for level in ('O0','O2'):
                with self.subTest(optimization=level):
                    exe=stage/(level+'.exe')
                    build=subprocess.run([str(CLANG),'-std=c11','-'+level,
                        '-I'+str(stage),'-I'+str(stage/'include'),'-I'+str(LAB/'dcrecomp/include'),
                        str(stage/'probe.c'),str(src/'dispatch_table.c'),str(src/'boot_signatures.c'),
                        '-o',str(exe)],capture_output=True,text=True,timeout=60)
                    self.assertEqual(build.returncode,0,build.stdout+build.stderr)
                    run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=10)
                    self.assertEqual(run.returncode,0,run.stdout+run.stderr)

if __name__=='__main__':unittest.main(verbosity=2)
