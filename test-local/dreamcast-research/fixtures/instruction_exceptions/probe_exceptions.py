"""Synthetic guest kernel calls, real CPU exception/RTE code. No game runs."""
from pathlib import Path
import importlib.util,json,os,subprocess
WORK=Path(__file__).resolve().parent
LAB=Path(os.environ['PHANTOM_DC_LAB'])
LIVE=LAB.parents[1]
OUT=Path(os.environ['PHANTOM_DC_INSTRUCTION_BUILD'])
ROOT=LAB
core=(ROOT/'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')
def function(signature):
    start=core.index(signature);end=core.index('{',start)+1;depth=1
    while depth:
        depth+=(core[end]=='{')-(core[end]=='}');end+=1
    return core[start:end]
spec=importlib.util.spec_from_file_location('private_instruction_compiler',ROOT/'dcrecomp/tools/static_recompile.py')
compiler=importlib.util.module_from_spec(spec);spec.loader.exec_module(compiler)
compiler.IRQ_ON_SR=True
rte=compiler.SH4Recompiler(b'\x09\x00').recompile_instruction(0x002b,0x8c001100)[0]+'\n    sh4_rte_completed(cpu);'
state=core[core.index('static int g_accurate_p4 = 0;'):core.index('static uint16_t g_ipr')]
pre=r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "recompiler/sh4_cpu.h"
void sh4_call_indirect(SH4CPU *cpu);
static struct {uint32_t tcor[3],tcnt[3];} g_tmu;
static int g_irq_depth,g_exception_redirected;
static uint32_t g_irq_by_vector,g_intevt;
uint32_t sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
uint32_t sh4_reloc;
void (*sh4_on_exception)(SH4CPU *cpu);
static uint64_t p4_now_ns(void){return 0;}
'''
body=r'''
enum { VECTOR=0x8c001100u,SERVICE1=0x8c001200u,SERVICE2=0x8c001300u,
       RETURN_PC=0x8c001400u,NEST_RETURN=0x8c001500u,
       VIDE=0xac004000u,API1=0xfffffd1fu,API2=0xfffffd21u,API_RETURN=0xfffffd01u };
static struct {uint32_t ret,sp,sr;} frames[8];
static int depth,mode,events,services;
static void check(int truth,int line){if(!truth){fprintf(stderr,"check failed %d mode %d\n",line,mode);exit(2);}}
#define CHECK(x) check(!!(x),__LINE__)
static void guest_vector(SH4CPU *cpu){
    if(mode>=20){
        /* Instruction impossible : TEA et PTEH gardent leur valeur. */
        CHECK(cpu->pc==VECTOR && cpu->expevt==0x180 && cpu->spc==VIDE && cpu->sgr==cpu->r[15]);
        CHECK(cpu->tea==0x0dead000u && cpu->pteh==0x12340037u);
        CHECK((cpu->sr&(SR_MD|SR_BL|SR_RB))==(SR_MD|SR_BL|SR_RB));++events;
        if(mode==20)cpu->r_bank[0]=13;             /* le noyau reprend après l'appel */
        cpu->spc=mode==20?cpu->pr:mode==21?SERVICE1:VIDE;
        goto rte;
    }
    CHECK(cpu->pc==VECTOR && cpu->expevt==0xe0);
    CHECK(cpu->spc==cpu->tea && (cpu->sr&(SR_MD|SR_BL|SR_RB))==(SR_MD|SR_BL|SR_RB));
    CHECK(cpu->pteh==(cpu->tea&0xfffffc00u|0x37u));
    CHECK(cpu->sgr==cpu->r[15]);++events;
    if(mode==5)return;
    if(mode==6){cpu->spc=cpu->tea;}
    else if(cpu->tea==API1 || cpu->tea==API2){
        CHECK(depth<8);
        frames[depth].ret=cpu->pr;frames[depth].sp=cpu->r[15];frames[depth].sr=cpu->ssr;++depth;
        cpu->spc=cpu->tea==API1?SERVICE1:SERVICE2;
        cpu->pr=API_RETURN;
        cpu->ssr=(cpu->ssr|SR_MD)&~SR_BL;
    }else if(cpu->tea==API_RETURN){
        CHECK(depth>0);--depth;
        cpu->spc=frames[depth].ret;cpu->pr=frames[depth].ret;
        cpu->r[15]=frames[depth].sp;cpu->ssr=frames[depth].sr;
    }else CHECK(0);
rte:;
    $RTE
}
void sh4_call_indirect(SH4CPU *cpu){
    if(sh4_handle_instruction_exception(cpu))return;
    if(cpu->pc==VECTOR){guest_vector(cpu);return;}
    if(cpu->pc==VIDE){CHECK(sh4_illegal_instruction(cpu));return;}
    if(cpu->pc==SERVICE1){
        ++services;
        if(mode==8)return;
        if(mode==2){
            uint32_t keep=cpu->pr;
            cpu->pr=NEST_RETURN;cpu->pc=API2;
            sh4_call_indirect(cpu);
            CHECK(cpu->r[0]==42 && cpu->r[15]==0x8c0ffe00u);
            cpu->pr=keep;cpu->r[0]+=1;
        }else cpu->r[0]=cpu->r[4]+cpu->r[5];
        sh4_rts_completed(cpu);return;
    }
    if(cpu->pc==SERVICE2){++services;cpu->r[0]=cpu->r[4]*cpu->r[5];sh4_rts_completed(cpu);return;}
    CHECK(0);
}
int main(int argc,char **argv){
    mode=argc>1?atoi(argv[1]):1;
    SH4CPU cpu={0};
    cpu.pc=API1;cpu.pr=RETURN_PC;cpu.r[15]=0x8c0ffe00u;cpu.vbr=VECTOR-0x100;
    cpu.pteh=0x12340037u;cpu.r[4]=6;cpu.r[5]=7;
    for(int i=0;i<8;++i)cpu.r_bank[i]=0x77770000u+i;
    if(mode==3)cpu.sr=SR_MD|SR_RB;
    if(mode==0){
        SH4CPU before=cpu;
        CHECK(!sh4_handle_instruction_exception(&cpu));CHECK(!memcmp(&cpu,&before,sizeof(cpu)));
        puts("{\"disabled_identical\":true}");return 0;
    }
    sh4_set_instruction_exceptions(1);
    if(mode==7)cpu.sr|=SR_BL;
    if(mode==9){cpu.pc=RETURN_PC;SH4CPU before=cpu;CHECK(!sh4_handle_instruction_exception(&cpu));CHECK(!memcmp(&cpu,&before,sizeof(cpu)));puts("{\"even_unchanged\":true}");return 0;}
    if(mode>=20){cpu.pc=VIDE;cpu.tea=0x0dead000u;}
    if(mode>=23){
        /* Pas de noyau prêt à la prendre : refusée, rien ne change. */
        if(mode==23)cpu.sr|=SR_BL;
        if(mode==24)cpu.vbr=0;
        if(mode==25)g_irq_depth=1;
        if(mode==26)sh4_set_instruction_exceptions(0);
        SH4CPU before=cpu;
        CHECK(!sh4_illegal_instruction(&cpu));CHECK(!memcmp(&cpu,&before,sizeof(cpu)));
        puts("{\"refused_identical\":true}");return 0;
    }
    uint32_t original_sr=cpu.sr;
    sh4_call_indirect(&cpu);
    if(mode>=20){
        CHECK(cpu.pc==RETURN_PC && cpu.pr==RETURN_PC && cpu.r[15]==0x8c0ffe00u && cpu.sr==original_sr && cpu.r[0]==13u);
        CHECK(events==1 && services==(mode==21) && !g_irq_by_vector);
        puts("{\"illegal\":true}");return 0;
    }
    CHECK(cpu.pc==RETURN_PC && cpu.pr==RETURN_PC && cpu.r[15]==0x8c0ffe00u);
    CHECK(cpu.sr==original_sr && cpu.r[4]==6 && cpu.r[5]==7);
    CHECK(cpu.r[0]==(mode==2?43u:13u));CHECK(depth==0 && !g_irq_by_vector && !g_irq_depth);
    CHECK(services==(mode==2?2:1) && events==(mode==2?4:2));
    printf("{\"mode\":%d,\"r0\":%u,\"events\":%d,\"services\":%d,\"sr\":%u}\n",mode,cpu.r[0],events,services,cpu.sr);
    return 0;
}
'''.replace('$RTE',rte)
source=OUT/'native.c'
source.write_text(pre+state+'\n'+function('void sh4_set_accurate_p4(')+'\n'+function('static void swap_banks(')+'\n'+
    function('void sh4_take_exception(')+'\n'+function('void sh4_sr_restored(')+'\n'+
    'static int instruction_exception(SH4CPU *cpu, uint32_t event, int step_only);\n'+
    function('int sh4_handle_instruction_exception(')+'\n'+function('int sh4_illegal_instruction(')+'\n'+
    function('static int instruction_exception(SH4CPU *cpu, uint32_t event, int step_only) {')+'\n'+body,encoding='utf-8')
rows=[]
for level in ('O0','O1','O2'):
    exe=OUT/('native-'+level+'.exe')
    built=subprocess.run([os.environ['PHANTOM_DC_CLANG'],'-std=c11','-'+level,
        '-I'+str(ROOT/'dcrecomp/include'),'-I'+str(LAB/'dcrecomp/include'),str(source),'-o',str(exe)],
        capture_output=True,text=True,timeout=30)
    if built.returncode:raise RuntimeError(built.stderr)
    for mode in (0,1,2,3,5,6,7,8,9,20,21,22,23,24,25,26):
        ran=subprocess.run([str(exe),str(mode)],capture_output=True,text=True,timeout=5)
        expected=1 if mode in (5,6,7,8,22) else 0
        row={'optimization':level,'mode':mode,'returncode':ran.returncode,'expected':expected,
            'stdout':ran.stdout,'stderr':ran.stderr,'passed':ran.returncode==expected}
        rows.append(row);print(json.dumps(row),flush=True)
(OUT/'native-results.json').write_text(json.dumps({'passed':all(row['passed'] for row in rows),
    'game_started':False,'live_source_modified':False,'rows':rows,
    'limits':['Synthetic kernel services, not actual CE kernel execution.',
              'Must verify generated dispatch hook, source RTS markers, and real fiber/thread integration before applying.']},indent=2)+'\n',encoding='utf-8')
if not all(row['passed'] for row in rows):raise SystemExit(1)
