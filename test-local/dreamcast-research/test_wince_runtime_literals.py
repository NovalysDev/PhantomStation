"""Loaded WinCE modules read relocated PC-relative pools at their live VA.

Synthetic words only. The generated C and its full identity guard are run
at two virtual bases, with changed pool data and a changed real instruction.
"""
from pathlib import Path
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import apprentissage as learning
import build_pal_prototype as builder
import test_complete_guards as complete

LAB=Path(__file__).resolve().parent
ROOT=LAB.parents[1]
BASE=complete.BASE
CLANG=ROOT/'toolchain/bin/clang.exe'


def module():
    data=bytearray(b'\x11'*32)
    # MOV.L pool,R0; save R0; MOV.W pool,R1; MOVA pool,R0; save MOVA;
    # restore pointer in R0; RTS/NOP. MOVA is deliberately at PC mod4==2.
    struct.pack_into('<8H',data,0,0xD005,0x6303,0x910A,0xC704,0x6203,0x6033,0x000B,0x0009)
    struct.pack_into('<IH',data,24,0x00103000,0xFFEE)
    return bytes(data)


NATIVE=r'''
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
uint32_t sh4_reloc,sh4_sp_loads;
static uint32_t live;
static unsigned reads32,reads16;
Sh4MmuResult sh4_mmu_translate(SH4CPU*c,uint32_t a,Sh4MmuAccess access,uint32_t*p){
    (void)c;(void)access;
    if(a<live || a-live>=32u)return SH4_MMU_MISS;
    *p=0x0C010000u+a-live;return SH4_MMU_OK;
}
uint32_t sh4_read32(SH4CPU*c,uint32_t a){
    uint32_t p,v;if(a!=live+24u || sh4_mmu_translate(c,a,SH4_MMU_READ,&p)!=SH4_MMU_OK)abort();
    memcpy(&v,c->ram+(p&0xffffffu),4);reads32++;return v;
}
uint16_t sh4_read16(SH4CPU*c,uint32_t a){
    uint32_t p;uint16_t v;if(a!=live+28u || sh4_mmu_translate(c,a,SH4_MMU_READ,&p)!=SH4_MMU_OK)abort();
    memcpy(&v,c->ram+(p&0xffffffu),2);reads16++;return v;
}
void sh4_rts_completed(SH4CPU*c){(void)c;}
void sh4_call_indirect(SH4CPU*c){(void)c;abort();}
void sh4_jump_indirect(SH4CPU*c){(void)c;abort();}
void (*phantom_checked_native_tail(SH4CPU*c))(SH4CPU*){(void)c;abort();}
$TABLE
$CODE
int main(void){
    SH4CPU c={0};c.ram_size=0x20000u;c.ram=calloc(1,c.ram_size);if(!c.ram)return 2;
    const unsigned char code[]={$BYTES};
    const uint32_t locations[]={0x00101000u,0x01B91000u};
    for(unsigned n=0;n<2;n++){
        memcpy(c.ram+0x10000,code,sizeof code);live=locations[n];c.pc=live;c.mmucr=1;
        uint32_t pointer=live+0x2000u;uint16_t signed_word=n?0xfff7u:0xffeeu;
        memcpy(c.ram+0x10018,&pointer,4);memcpy(c.ram+0x1001c,&signed_word,2);
        void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8C010000u);
        if(!fn){fprintf(stderr,"relocated pool incorrectly rejected\n");return 3;}
        sh4_reloc=live-0x8C010000u;reads32=reads16=0;fn(&c);
        if(c.r[0]!=pointer||c.r[1]!=(uint32_t)(int32_t)(int16_t)signed_word||c.r[2]!=live+24u||reads32!=1||reads16!=1)return 4;
        c.r[15]=0x12345678u;c.ram[0x10002]^=1;
        if(phantom_learned_function(&c,0x8C010000u)!=NULL||c.r[15]!=0x12345678u){fprintf(stderr,"modified instruction accepted\n");return 5;}
    }
    free(c.ram);puts("PASS runtime PC literals: two VAs, MOV.L/MOV.W/MOVA, changed-code rejection");return 0;
}
'''


class RuntimePcLiterals(unittest.TestCase):
    def setUp(self):
        parent=ROOT/'work/wince-runtime-literals-tests';parent.mkdir(parents=True,exist_ok=True)
        self.temporary=tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temporary.cleanup)
        self.folder=Path(self.temporary.name)
        self.env=dict(os.environ,TEMP=str(self.folder),TMP=str(self.folder),PYTHONDONTWRITEBYTECODE='1')
        self.env['PATH']=str(CLANG.parent)+os.pathsep+self.env.get('PATH','')

    def emitted(self,dynamic):
        with patch.object(complete.sr,'RUNTIME_PC_LITERALS',dynamic):
            return complete.program(module(),'dynamic' if dynamic else 'folded',
                functions={BASE:{'end':BASE+16}},runtime=True,guarded=True,relocatable=True)

    def test_only_real_runtime_reads_leave_pool_bytes_out_of_identity(self):
        for dynamic in (False,True):
            with self.subTest(dynamic=dynamic):
                variant=self.emitted(dynamic)
                spans=[(a,len(bytes.fromhex(value))) for g in variant['registry']['guards'].values() for a,value in g['samples']]
                for off in (24,28):
                    covered=any(a<=BASE+off<a+size for a,size in spans)
                    self.assertEqual(covered,not dynamic)
                for off in range(0,16,2):
                    self.assertTrue(any(a<=BASE+off<a+size for a,size in spans))
                text='\n'.join(variant['sources'])
                self.assertEqual('sh4_read32(cpu,' in text,dynamic)
                self.assertEqual('sh4_read16(cpu,' in text,dynamic)

    def test_dynamic_pc_pool_does_not_infer_a_constant_setjmp_callee(self):
        data=bytearray(b'\x11'*32)
        struct.pack_into('<4H',data,0,0xD101,0x410B,0x0009,0x0009)
        struct.pack_into('<I',data,8,BASE+0x10)
        for dynamic in (False,True):
            with self.subTest(dynamic=dynamic), patch.object(complete.sr,'RUNTIME_PC_LITERALS',dynamic), \
                 patch.object(complete.sr,'SETJMP_SITES',True):
                compiler=complete.sr.SH4Recompiler(bytes(data),BASE)
                compiler._setjmp_like=lambda target:True
                statement=compiler.call_statement(2,0x410B,None,'sh4_call_indirect(cpu);')
                self.assertEqual('phantom_ctx_save' in statement,not dynamic)

    @unittest.skipUnless(CLANG.is_file(),'native compiler required')
    def test_generated_c_and_full_guard_handle_live_fixups_at_two_vas(self):
        variant=self.emitted(True)
        table,_=complete.identity.table_source(variant['entries'],variant['registry'])
        text=NATIVE.replace('$TABLE',table).replace('$CODE','\n'.join(variant['sources']))
        text=text.replace('$BYTES',','.join(str(b) for b in module()))
        source=self.folder/'runtime.c';source.write_text(text,encoding='utf-8')
        for optimization in ('-O0','-O2'):
            with self.subTest(optimization=optimization):
                exe=self.folder/(optimization+'.exe')
                built=subprocess.run([str(CLANG),'-std=c11',optimization,'-I',str(LAB/'dcrecomp/include'),
                                      str(source),'-o',str(exe)],cwd=ROOT,env=self.env,capture_output=True,text=True,timeout=60)
                self.assertEqual(built.returncode,0,built.stdout+built.stderr)
                run=subprocess.run([str(exe)],cwd=ROOT,env=self.env,capture_output=True,text=True,timeout=15)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                self.assertIn('PASS runtime PC literals',run.stdout)

    def test_virtual_translation_passes_explicit_mode_and_invalidates_cache_mode(self):
        data=module();block=dict(base=BASE,data=data,targets={BASE},disc=False,
                                 file='bloc-0123456789ab.bin',virtuel=0x00101000)
        stage=self.folder/'stage';stage.mkdir();calls=[]
        def recompile(binary,source,include,base,entries,*,runtime_pc_literals=False):
            calls.append(runtime_pc_literals)
            command=[sys.executable,'-B',str(LAB/'dcrecomp/tools/static_recompile.py'),str(binary),str(source),str(include),
                     '--base',hex(base),'--entries',str(entries),*builder.LEARNING_OPTIONS,
                     *(['--runtime-pc-literals'] if runtime_pc_literals else [])]
            result=subprocess.run(command,cwd=ROOT,env=self.env,capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        rows=learning.translate_block(block,self.folder,recompile,stage,'synthetic-runtime-pc')
        self.assertTrue(all(row.get('virtual_block') for row in rows))
        self.assertEqual(learning.translate_block(block,self.folder,recompile,stage,'synthetic-runtime-pc'),rows)
        self.assertEqual(calls,[True])
        no_virtual=dict(block);no_virtual.pop('virtuel')
        rows=learning.translate_block(no_virtual,self.folder,recompile,stage,'synthetic-runtime-pc')
        self.assertFalse(any(row.get('virtual_block') for row in rows))
        self.assertEqual(calls,[True,False])

    def test_gate_policy_change_regenerates_cached_continuation_metadata(self):
        data=complete.words(0x2f86,0x2f96,0x2fa6,0x4f22,0xe009,0x4f26,0x6af6,0x69f6,0x68f6,0x000b,0x0009)
        block=dict(base=BASE,data=data,targets={BASE,BASE+6},disc=False,
                   file='bloc-0123456789ab.bin',virtuel=0x00101000)
        stage=self.folder/'stage';stage.mkdir();calls=[]
        def recompile(binary,source,include,base,entries,*,runtime_pc_literals=False):
            calls.append(runtime_pc_literals)
            command=[sys.executable,'-B',str(LAB/'dcrecomp/tools/static_recompile.py'),str(binary),str(source),str(include),
                     '--base',hex(base),'--entries',str(entries),*builder.LEARNING_OPTIONS,
                     *(['--runtime-pc-literals'] if runtime_pc_literals else [])]
            result=subprocess.run(command,cwd=ROOT,env=self.env,capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        learning.translate_block(block,self.folder,recompile,stage,'synthetic-gate-policy')
        learning.translate_block(block,self.folder,recompile,stage,'synthetic-gate-policy')
        self.assertEqual(calls,[True])
        out=self.folder/'blocs/0123456789ab'
        marker=out/'cibles.txt';metadata_path=out/'src/game'/learning.FILENAME
        old_policy='checked-tail-and-dispatch-call-v1'
        marker.write_text(marker.read_text(encoding='ascii').replace(learning.GATE_POLICY,old_policy),encoding='ascii')
        stale=json.loads(metadata_path.read_text(encoding='utf-8'))
        for owner in stale['owners']:
            owner['gate_policy']=old_policy
            owner.pop('continuations',None)
            for block_row in owner['blocks']:block_row.pop('continuations',None)
            for instruction in owner['instructions']:del instruction[5:]
        metadata_path.write_text(json.dumps(stale),encoding='utf-8')
        learning.translate_block(block,self.folder,recompile,stage,'synthetic-gate-policy')
        self.assertEqual(calls,[True,True])
        fresh=json.loads(metadata_path.read_text(encoding='utf-8'))
        parent=next(owner for owner in fresh['owners'] if owner['owner']==BASE)
        self.assertEqual(parent['gate_policy'],learning.GATE_POLICY)
        self.assertIn(BASE+6,parent['continuations'])
        registry=json.loads((stage/'src/game/guards-0123456789ab.json').read_text(encoding='utf-8'))
        guard=registry['guards'][f'L0123456789ab:{BASE:08X}']
        self.assertIn(f'L0123456789ab:{BASE+6:08X}',guard['dependencies'])


if __name__=='__main__':unittest.main(verbosity=2)
