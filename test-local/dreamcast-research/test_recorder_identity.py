"""Real recorder and generated BOOT/learned tables distinguish late changes."""
from pathlib import Path
import hashlib,json,os,struct,subprocess,tempfile,unittest
import apprentissage as learning
from test_mmu import load_tool
import emission_identity as identity

LAB=Path(__file__).resolve().parent
CLANG=LAB.parents[1]/'toolchain/bin/clang.exe'
BODY=struct.pack('<19H',0xe101,*([9]*15),0xe007,0xb,9)

def registry(base,prefix):
    compiler=load_tool('static_recompile').SH4Recompiler(BODY,base)
    compiler.guarded_native_calls=True
    compiler.functions={base:{'end':base+len(BODY)}}
    compiler.recompile_function(base,compiler.functions[base])
    metadata=dict(format=identity.FORMAT,source_base=base,source_size=len(BODY),
        source_sha256=hashlib.sha256(BODY).hexdigest(),owners=list(compiler.emission_identities.values()))
    return identity.registry_from_metadata(metadata,BODY,prefix)

PROBE=r'''
#include "recompiler/sh4_cpu.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
void phantom_unresolved(SH4CPU*);
void phantom_replaced_boot(SH4CPU*);
void phantom_learn_note_gd(uint32_t,uint32_t);
void phantom_learn_set_boot(uint32_t);
Sh4MmuResult sh4_mmu_translate(SH4CPU*c,uint32_t a,Sh4MmuAccess k,uint32_t*p){(void)c;(void)a;(void)k;(void)p;abort();}
MARKERS
int main(void){
 SH4CPU c={0};c.ram_size=16u<<20;c.ram=calloc(1,c.ram_size);assert(c.ram);
 const unsigned char code[]={CODE};uint32_t off=LIVE-0x8c000000u;
 memcpy(c.ram+off,code,sizeof code);phantom_learn_set_boot(BOOTSIZE);
 phantom_learn_note_gd(LIVE,0x1000);c.pc=LIVE;c.pr=0x8c123456;
 RECORD(&c);
 for(unsigned i=0;i<60;i++){c.ram[off+0xf00]++;RECORD(&c);}
 c.ram[off+32]=9;RECORD(&c);
 for(unsigned i=0;i<60;i++){c.ram[off+0xf00]++;RECORD(&c);}
 c.ram[off+32]=11;RECORD(&c);
 c.ram[off+32]=7;RECORD(&c);free(c.ram);return 0;
}
'''

@unittest.skipUnless(CLANG.is_file(),'native clang required')
class RecorderIdentity(unittest.TestCase):
    def run_case(self,mode):
        base=0x8c010100 if mode=='bootstrap' else 0x8c010000
        live=0x8c004000 if mode=='bootstrap' else base
        empty=dict(format=identity.REGISTRY,guards={},entries=[])
        learned=registry(base,'learned') if mode in ('learned','both') else empty
        original=registry(base,'original') if mode in ('original','both','bootstrap') else empty
        with tempfile.TemporaryDirectory(prefix='recorder-full-identity-') as name:
            work=Path(name)
            (work/'learned.c').write_text(identity.table_source(learned['entries'],learned)[0],encoding='utf-8')
            (work/'original.c').write_text(identity.original_table_source(original)[0],encoding='utf-8')
            markers='\n'.join('void '+row['name']+'(SH4CPU*c){(void)c;abort();}'
                for proof in (learned,original) for row in proof['entries'])
            code=PROBE.replace('MARKERS',markers).replace('CODE',','.join(map(str,BODY)))
            code=code.replace('LIVE',f'0x{live:08x}u')
            code=code.replace('BOOTSIZE','0' if mode=='learned' else '0x1000')
            code=code.replace('RECORD','phantom_unresolved' if mode=='learned' else 'phantom_replaced_boot')
            (work/'probe.c').write_text(code,encoding='utf-8');exe=work/'probe.exe'
            build=subprocess.run([str(CLANG),'-std=c11','-O1','-I'+str(LAB/'dcrecomp/include'),
                str(work/'probe.c'),str(work/'learned.c'),str(work/'original.c'),
                str(LAB/'pal-prototype/learn.c'),'-o',str(exe)],capture_output=True,text=True,timeout=60)
            self.assertEqual(build.returncode,0,build.stdout+build.stderr)
            out=work/'recorded';env=dict(os.environ,PHANTOM_DC_LEARN_DIR=str(out))
            run=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=10)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            lines=(out/'appels.txt').read_text(encoding='ascii').splitlines()
            self.assertEqual(len(lines),3,lines)
            self.assertTrue(all(line.endswith(' disque' if mode=='learned' else ' programme') for line in lines))
            known=learning.Learned(work/'profile')
            self.assertEqual(known.merge_run(out,0x8c011000),3)
            self.assertEqual(len(known.blocks),3)

    def test_learned_code_versions_after_32_ignore_mutable_stack(self):self.run_case('learned')
    def test_original_code_versions_after_32_ignore_mutable_stack(self):self.run_case('original')
    def test_combined_original_and_learned_identity_keys(self):self.run_case('both')
    def test_bootstrap_copy_uses_original_code_identity(self):self.run_case('bootstrap')

if __name__=='__main__':unittest.main(verbosity=2)
