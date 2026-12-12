"""Compile actual runtime functions with emitted, synthetic FP instructions."""
from pathlib import Path
import importlib.util
import json
import os
import struct
import subprocess

LAB = Path(os.environ['PHANTOM_DC_LAB'])
OUT = Path(os.environ['PHANTOM_DC_FPU_BUILD'])
CLANG = os.environ['PHANTOM_DC_CLANG']
CORE = (LAB / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')


def function(signature):
    start = CORE.index(signature)
    end = CORE.index('{', start) + 1
    depth = 1
    while depth:
        depth += (CORE[end] == '{') - (CORE[end] == '}')
        end += 1
    return CORE[start:end]


spec = importlib.util.spec_from_file_location('fpu_disabled_emitter', LAB / 'dcrecomp/tools/static_recompile.py')
compiler = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compiler)
compiler.IRQ_ON_SR = True
compiler.RELOCATABLE = True
unit = compiler.SH4Recompiler(b'\x09\x00', 0x8c010000)


def instruction(opcode, pc=0x8c010000):
    return unit.recompile_instruction(opcode, pc)[0]


def translated(base, words):
    c = compiler.SH4Recompiler(struct.pack('<' + 'H' * len(words), *words), base)
    return c.recompile_function(base, {'end': base + 2 * len(words)})


PRE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "recompiler/sh4_cpu.h"
void sh4_call_indirect(SH4CPU *cpu);
static int g_accurate_p4=1,g_instruction_exceptions=1,g_guest_return_kind;
enum {GUEST_RETURN_NONE,GUEST_RETURN_RTS,GUEST_RETURN_RTE};
static struct {uint32_t tcor[3],tcnt[3];} g_tmu;
static int g_irq_depth,g_exception_redirected;
static uint32_t g_irq_by_vector,g_intevt;
uint32_t sh4_rte_count,sh4_rte_pc,sh4_rte_sp,sh4_reloc;
void (*sh4_on_exception)(SH4CPU *cpu);
static uint64_t p4_now_ns(void){return 0;}
enum {BASE=0x8c010000u,VBR=0x8c001000u,TARGET=0x8c020000u,STACK=0x8c030000u};
static uint8_t memory[256];
static int mode,events,reads,writes,branches,checks;
static uint32_t fault,event,original_pr,original_sp,expected_target;
static void check(int ok,int line){checks++;if(!ok){fprintf(stderr,"FAIL mode=%d line=%d\n",mode,line);exit(99);}}
#define CHECK(x) check(!!(x),__LINE__)
static uint8_t *place(uint32_t a){CHECK(a>=TARGET&&a<=TARGET+sizeof(memory)-4);return memory+a-TARGET;}
uint32_t sh4_read32(SH4CPU *cpu,uint32_t a){
    CHECK(!(cpu->sr&SR_FD));reads++;uint32_t v;memcpy(&v,place(a),4);return v;
}
void sh4_write32(SH4CPU *cpu,uint32_t a,uint32_t v){
    CHECK(!(cpu->sr&SR_FD));writes++;memcpy(place(a),&v,4);
}
uint32_t sh4_read32_noirq(SH4CPU *cpu,uint32_t a,bool *poll_due){(void)poll_due;return sh4_read32(cpu,a);}
void sh4_poll_irq(SH4CPU *cpu){(void)cpu;fprintf(stderr,"unexpected poll\n");exit(96);}
void sh4_dump_native_stack(const char *tag){(void)tag;}
'''

BODY = r'''
static void guest_handler(SH4CPU *cpu){
    ++events;puts("HANDLER");
    CHECK((events==1 || ((mode==27||mode==28)&&events==2) || (mode==44&&events<=16))
          && reads==0 && writes==0 && branches==0);
    CHECK(cpu->pc==VBR+0x100 && cpu->spc==fault && cpu->expevt==event);
    CHECK(cpu->ssr&SR_FD);
    CHECK((cpu->sr&(SR_MD|SR_RB|SR_BL))==(SR_MD|SR_RB|SR_BL));
    CHECK(cpu->sgr==original_sp && cpu->r[15]==original_sp);
    CHECK(cpu->r[7]==0xff000000u);
    CHECK(cpu->pr==original_pr);
    if(mode==42)return; /* handler forgot RTE */
    if(mode==43)cpu->spc+=2;
    if(mode!=44)cpu->ssr&=~SR_FD;
    cpu->fpscr=0x00040000u;cpu->fpul=0x12345678u;
    for(int i=0;i<16;i++){cpu->fr[i]=10.0f+i;cpu->xf[i]=30.0f+i;}
    cpu->r[0]=0xdead0000u;cpu->r[1]=0xdead0001u; /* handler bank only */
    $RTE
    sh4_rte_completed(cpu);
    if((mode==27||mode==28)&&events==1){
        /* A valid RTE completed, then the native scheduler relay let another
           task take/release the FPU before this instruction was decoded again. */
        cpu->sr|=SR_FD;cpu->fpscr=FPSCR_SZ;cpu->fr[4]=99.0f;
    }
}
void sh4_call_indirect(SH4CPU *cpu){
    if(cpu->pc==VBR+0x100){guest_handler(cpu);return;}
    CHECK(cpu->pc==expected_target);CHECK(!(cpu->sr&SR_FD));++branches;
    sh4_rts_completed(cpu);
}
void sh4_jump_indirect(SH4CPU *cpu){sh4_call_indirect(cpu);}

$FUNCTIONS

static void init(SH4CPU *cpu){
    memset(cpu,0,sizeof(*cpu));
    cpu->pc=BASE;cpu->pr=0x8c040000u;cpu->r[15]=STACK;cpu->vbr=VBR;
    cpu->sr=SR_FD;cpu->fpscr=FPSCR_SZ;cpu->fpul=0xaabbccddu;
    for(int i=0;i<8;i++){cpu->r[i]=0x1000u+i;cpu->r_bank[i]=0x2000u+i;}
    cpu->r_bank[7]=0xff000000u;cpu->r[8]=TARGET+32;
    original_pr=cpu->pr;original_sp=cpu->r[15];
    cpu->fr[1]=1;cpu->fr[2]=2;cpu->fr[4]=4;cpu->fr[5]=5;
    float values[]={1.25f,2.5f,3.75f,5.0f};memcpy(memory+32,values,sizeof(values));
    fault=BASE;event=0x800u;expected_target=TARGET;
    g_guest_return_kind=GUEST_RETURN_RTS;g_exception_redirected=1;
}
static void finished(SH4CPU *cpu,int want_events){
    CHECK(events==want_events&&cpu->r[15]==STACK&&cpu->pr==original_pr);
    CHECK(!(cpu->sr&SR_FD));CHECK(!(cpu->sr&SR_RB));
    CHECK(cpu->r[0]==0x1000u&&cpu->r[1]==0x1001u);
    CHECK(cpu->r_bank[7]==0xff000000u);
    CHECK(g_exception_redirected==1);
}
int main(int argc,char **argv){
    mode=argc>1?atoi(argv[1]):1;
    SH4CPU state,*cpu=&state;init(cpu);
    switch(mode){
    case 0:
        cpu->sr=0;cpu->fpscr=0;{ $FADD }
        CHECK(cpu->fr[2]==3.0f&&events==0);finished(cpu,0);break;
    case 1:
        { $LOADINC }
        CHECK(cpu->r[8]==TARGET+36&&cpu->fr[4]==1.25f&&reads==1);finished(cpu,1);break;
    case 2:
        { $STOREDEC }
        CHECK(cpu->r[8]==TARGET+28&&writes==1);{float v;memcpy(&v,memory+28,4);CHECK(v==14.0f);}
        finished(cpu,1);break;
    case 3:
        { $FADD }
        CHECK(cpu->fr[2]==23.0f&&reads==0&&writes==0);finished(cpu,1);break;
    case 4:
        cpu->r[4]=0;{ $LDSFPSCR }
        CHECK(cpu->fpscr==0);finished(cpu,1);break;
    case 5:
        { $STSFPSCR }
        CHECK(cpu->r[4]==0x40000u);finished(cpu,1);break;
    case 6:
        cpu->r[4]=TARGET+32;{uint32_t v=0x40001u;memcpy(memory+32,&v,4);}
        { $LDSLFPSCR }
        CHECK(cpu->r[4]==TARGET+36&&cpu->fpscr==0x40001u&&reads==1);finished(cpu,1);break;
    case 7:
        cpu->r[4]=TARGET+32;{ $STSLFPSCR }
        CHECK(cpu->r[4]==TARGET+28&&writes==1);{uint32_t v;memcpy(&v,memory+28,4);CHECK(v==0x40000u);}
        finished(cpu,1);break;
    case 8:
        cpu->r[4]=0x87654321u;{ $LDSFPUL }
        CHECK(cpu->fpul==0x87654321u);finished(cpu,1);break;
    case 9:
        { $STSFPUL }
        CHECK(cpu->r[4]==0x12345678u);finished(cpu,1);break;
    case 10:
        cpu->r[4]=TARGET+32;{uint32_t v=0x87654321u;memcpy(memory+32,&v,4);}
        { $LDSLFPUL }
        CHECK(cpu->r[4]==TARGET+36&&cpu->fpul==0x87654321u&&reads==1);finished(cpu,1);break;
    case 11:
        cpu->r[4]=TARGET+32;{ $STSLFPUL }
        CHECK(cpu->r[4]==TARGET+28&&writes==1);{uint32_t v;memcpy(&v,memory+28,4);CHECK(v==0x12345678u);}
        finished(cpu,1);break;
    case 20:
        fault=0x8c011000u;event=0x820u;cpu->r[0]=TARGET;original_pr=0x8c011004u;
        func_8C011000(cpu);CHECK(branches==1&&cpu->fr[4]==1.25f&&reads==1);
        CHECK(cpu->pr==original_pr&&cpu->r[15]==STACK);break;
    case 21:
        fault=0x8c011100u;event=0x820u;cpu->r[8]=TARGET+32;expected_target=TARGET+32;
        func_8C011100(cpu);CHECK(branches==1&&cpu->r[8]==TARGET+36&&reads==1);
        finished(cpu,1);break;
    case 22:case 23:
        fault=0x8c011200u;event=0x820u;
        if(mode==22)cpu->sr|=SR_T;
        func_8C011200(cpu);CHECK(cpu->r[9]==(mode==22?7u:3u));finished(cpu,1);break;
    case 24:
        fault=0x8c011300u;event=0x820u;func_8C011300(cpu);
        CHECK(cpu->fr[2]==23.0f);finished(cpu,1);break;
    case 25:
        fault=0x8c011402u;event=0x800u;func_8C011402(cpu);
        CHECK(cpu->fr[2]==23.0f);finished(cpu,1);break;
    case 26:
        fault=0x8c021500u;sh4_reloc=0x10000u;cpu->pc=0x8c0abcdeu;
        { $RELOCATED }
        CHECK(cpu->pc==0x8c0abcdeu&&sh4_reloc==0x10000u);
        CHECK(g_guest_return_kind==GUEST_RETURN_RTS&&cpu->fr[2]==23.0f);finished(cpu,1);break;
    case 27:
        { $LOADINC }
        CHECK(cpu->r[8]==TARGET+36&&cpu->fr[4]==1.25f&&reads==1);finished(cpu,2);break;
    case 28:
        fault=0x8c011100u;event=0x820u;cpu->r[8]=TARGET+32;expected_target=TARGET+32;
        func_8C011100(cpu);CHECK(branches==1&&cpu->r[8]==TARGET+36&&reads==1);
        finished(cpu,2);break;
    case 40:cpu->sr|=SR_BL;{ $FADD }CHECK(0);break;
    case 41:cpu->vbr|=2;{ $FADD }CHECK(0);break;
    case 42:case 43:case 44:{ $FADD }CHECK(0);break;
    default:CHECK(0);
    }
    printf("{\"mode\":%d,\"checks\":%d,\"events\":%d,\"reads\":%d,\"writes\":%d}\n",mode,checks,events,reads,writes);
    return 0;
}
'''

functions = [translated(0x8c011000, [0x400b, 0xf488, 0x000b, 0x0009]),
             translated(0x8c011100, [0x482b, 0xf489]),
             translated(0x8c011200, [0x8d03, 0xf215, 0xe903, 0x000b, 0x0009, 0xe907, 0x000b, 0x0009]),
             translated(0x8c011300, [0x000b, 0xf210]),
             translated(0x8c011402, [0xf210, 0x000b, 0x0009])]
replace = {'RTE': instruction(0x002b, VBR := 0x8c001100), 'FUNCTIONS': '\n'.join(functions),
           'FADD': instruction(0xf210), 'LOADINC': instruction(0xf489), 'STOREDEC': instruction(0xf84b),
           'LDSFPSCR': instruction(0x446a), 'STSFPSCR': instruction(0x046a),
           'LDSLFPSCR': instruction(0x4466), 'STSLFPSCR': instruction(0x4462),
           'LDSFPUL': instruction(0x445a), 'STSFPUL': instruction(0x045a),
           'LDSLFPUL': instruction(0x4456), 'STSLFPUL': instruction(0x4452),
           'RELOCATED': instruction(0xf210, 0x8c011500)}
# Long names first: $LDSFPSCR must not be changed by a shorter placeholder.
body = BODY
for key in sorted(replace, key=len, reverse=True):
    body = body.replace('$' + key, replace[key])
assert '$' not in body
parts = [PRE,
         function('static void swap_banks('), function('void sh4_take_exception('),
         function('void sh4_sr_restored('), function('void sh4_rts_completed('),
         function('void sh4_rte_completed('), function('void sh4_fpu_disabled('),
         function('float sh4_read_float('), function('void sh4_write_float('),
         function('static float *fmov_pair('), function('void sh4_fmov_load('),
         function('void sh4_fmov_store('), function('void sh4_fmov_load_inc('),
         function('void sh4_fmov_store_dec('),
         function('static unsigned fmov_load_staged('), function('static unsigned fmov_store_staged('),
         function('void sh4_fmov_load_at('), function('void sh4_fmov_load_inc_at('),
         function('void sh4_fmov_store_at('), function('void sh4_fmov_store_dec_at('),
         function('void sh4_fpu_load_sys_at('), function('void sh4_fpu_store_sys_at('), body]
source = OUT / 'probe.c'
source.write_text('\n'.join(parts), encoding='utf-8')
rows = []
modes = {0: 'fd_clear', 1: 'normal', 2: 'normal', 3: 'normal',
         **{n: 'controls' for n in range(4, 12)},
         **{n: 'slots' for n in range(20, 25)}, 25: 'slot_entry', 26: 'normal',
         27:'post_return_retry',28:'post_return_retry',
         **{n: 'refusals' for n in range(40, 45)}}
for optimization in ('O0', 'O2'):
    exe = OUT / ('probe-' + optimization + '.exe')
    build = subprocess.run([CLANG, '-std=c11', '-' + optimization, '-Werror=implicit-function-declaration',
                            '-I' + str(LAB / 'dcrecomp/include'), str(source), '-o', str(exe)],
                           capture_output=True, text=True, timeout=40)
    (OUT / ('build-' + optimization + '.log')).write_text(build.stdout + build.stderr, encoding='utf-8')
    if build.returncode:
        raise RuntimeError(build.stderr)
    for mode, group in modes.items():
        run = subprocess.run([str(exe), str(mode)], capture_output=True, text=True, timeout=5)
        expected = 1 if group == 'refusals' else 0
        passed = run.returncode == expected
        if group == 'refusals':
            passed &= ('FPU' in run.stderr and 'FAIL' not in run.stderr)
            passed &= (('HANDLER' in run.stdout) == (mode >= 42))
        row = dict(optimization=optimization, mode=mode, group=group, returncode=run.returncode,
                   expected=expected, stdout=run.stdout, stderr=run.stderr, passed=bool(passed))
        rows.append(row)
        print(json.dumps({k: row[k] for k in ('optimization', 'mode', 'returncode', 'passed')}), flush=True)
report = dict(passed=all(r['passed'] for r in rows), game_started=False, rows=rows,
              real_cpu_functions=True, real_instruction_emitter=True,
              limits=['Synthetic guest handler; actual Windows CE game and lazy FPU thread ownership still require validation.'])
(OUT / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
if not report['passed']:
    raise SystemExit(1)
