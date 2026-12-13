"""Two synthetic lazy-FPU owners through the actual TMU interrupt wrapper.

The guest handler performs the architectural RTE/context operations explicitly.
It uses the actual FPU-disabled exception helper for the second task. This is
not a Windows CE game test, but detects host snapshot restoration contradicting
the guest kernel's persistent FPU owner and saved SR.FD.
"""
from pathlib import Path
import importlib.util
import json
import os
import subprocess

LAB = Path(os.environ['PHANTOM_DC_LAB'])
OUT = Path(os.environ['PHANTOM_DC_FPU_BUILD'])
CORE = (LAB / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')


def function(signature):
    start = CORE.index(signature)
    end = CORE.index('{', start) + 1
    depth = 1
    while depth:
        depth += (CORE[end] == '{') - (CORE[end] == '}')
        end += 1
    return CORE[start:end]


spec = importlib.util.spec_from_file_location('fpu_irq_emitter', LAB / 'dcrecomp/tools/static_recompile.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.IRQ_ON_SR = True
rte = m.SH4Recompiler(b'\x09\x00').recompile_instruction(0x002b, 0x8c001100)[0] + '\nsh4_rte_completed(cpu);'
frame_end = CORE.index('} SH4IrqFrame;') + len('} SH4IrqFrame;')
frame_start = CORE.rfind('typedef struct {', 0, frame_end)
PRE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "recompiler/sh4_cpu.h"
void sh4_call_indirect(SH4CPU *cpu);
static int g_accurate_p4=1,g_instruction_exceptions=1,g_guest_return_kind;
enum {GUEST_RETURN_NONE,GUEST_RETURN_RTS,GUEST_RETURN_RTE};
static struct {uint32_t tcor[3],tcnt[3],tcr[3];unsigned refused[3];} g_tmu;
static uint16_t g_ipr[3];
static int g_irq_depth,g_in_irq,g_exception_redirected;
static uint32_t g_irq_by_vector,g_intevt;
uint32_t sh4_reloc,sh4_sp_loads;
static uint64_t g_irq_delivered,g_irq_reentrant,g_irq_masked,g_last_vblank_ms;
static unsigned g_irq_repeats,g_owed_vblanks;
static uint32_t g_last_pend;
static int g_irq_level,g_irq_nesting;
static struct DCHardware *g_hardware=(void*)1;
static void (*g_irq_handler)(SH4CPU*);
static int irq_blocked(void){return 0;}
static int vblank_irl_level(void){return 13;}
uint64_t platform_get_ticks_ms(void){return 1;}
uint64_t dc_aica_arm_instructions(void){return 0;}
static void dc_g2_retire_finished(void *hw){(void)hw;}
static void dc_aica_update(void *hw){(void)hw;}
static void dc_pvr_wait_vblank(void *hw){(void)hw;}
static void dc_spg_poll(void *hw){(void)hw;}
static int dc_jeu_dessine(void){return 0;}
static uint32_t dc_hw_get_istnrm(void *hw){(void)hw;return 1;}
static uint32_t dc_hw_get_istext(void *hw){(void)hw;return 0;}
void sh4_dump_native_stack(const char *tag){(void)tag;}
uint32_t sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
void (*sh4_on_exception)(SH4CPU *cpu);
static uint64_t p4_now_ns(void){return 0;}
static void tmu_update(int ch){(void)ch;}
enum{VBR=0x8c001000u,APC=0x8c020000u,BPC=0x8c030000u,ASP=0x8c100000u,BSP=0x8c110000u};
static struct {uint32_t fpscr,fpul;float fr[16],xf[16];} saved[2];
static int owner,active,events,checks,legacy;
static void check(int ok,int line){checks++;if(!ok){fprintf(stderr,"FAIL line=%d owner=%d active=%d\n",line,owner,active);exit(99);}}
#define CHECK(x) check(!!(x),__LINE__)
static void fp_save(SH4CPU *c,int n){saved[n].fpscr=c->fpscr;saved[n].fpul=c->fpul;memcpy(saved[n].fr,c->fr,sizeof c->fr);memcpy(saved[n].xf,c->xf,sizeof c->xf);}
static void fp_load(SH4CPU *c,int n){c->fpscr=saved[n].fpscr;c->fpul=saved[n].fpul;memcpy(c->fr,saved[n].fr,sizeof c->fr);memcpy(c->xf,saved[n].xf,sizeof c->xf);}
'''
BODY = r'''
static void guest_rte(SH4CPU *cpu){$RTE}
void sh4_call_indirect(SH4CPU *cpu){
    if(cpu->pc==VBR+0x100u){
        CHECK(cpu->expevt==0x800u&&cpu->spc==(active?BPC:APC));
        CHECK((cpu->sr&(SR_BL|SR_RB))==(SR_BL|SR_RB));++events;
        fp_save(cpu,owner);fp_load(cpu,active);owner=active;
        cpu->ssr&=~SR_FD;guest_rte(cpu);return;
    }
    CHECK(cpu->pc==VBR+0x600u);CHECK(owner==0&&active==0);
    /* A guest scheduler parks task A and returns to B, whose first FP use
       triggers the real disabled-FPU handler and transfers ownership. */
    active=1;cpu->r[15]=BSP;cpu->spc=BPC;cpu->ssr=SR_FD;guest_rte(cpu);
    sh4_fpu_disabled(cpu,BPC,0);
    CHECK(owner==1&&cpu->fpscr==FPSCR_SZ&&cpu->fr[0]==20.0f);
    cpu->fr[0]=25.0f;cpu->xf[0]=45.0f;cpu->fpul=0xbcu;
    /* Returning to A leaves B's FPU state live and marks A's saved SR.FD.
       This is exactly the state a lazy FPU kernel owns after its RTE. */
    uint32_t old_sr=cpu->sr;cpu->sr=SR_MD|SR_RB|SR_BL;
    if(!(old_sr&SR_RB))swap_banks(cpu);
    active=0;cpu->r[15]=ASP;cpu->spc=APC;cpu->ssr=SR_FD;guest_rte(cpu);
    CHECK(cpu->sr==SR_FD&&cpu->fpscr==FPSCR_SZ&&cpu->fr[0]==25.0f&&owner==1);
}
static void holly_entry(SH4CPU *cpu){sh4_take_exception(cpu,cpu->vbr+0x600u);}
int main(int argc,char **argv){
    legacy=argc>1?atoi(argv[1]):0;g_instruction_exceptions=!legacy;
    int holly=argc>2?atoi(argv[2]):0;
    SH4CPU c={0};SH4CPU *cpu=&c;
    cpu->pc=APC;cpu->pr=APC+0x100;cpu->r[15]=ASP;cpu->vbr=VBR;
    cpu->r_bank[7]=0xff000000u;cpu->fr[0]=10.0f;cpu->xf[0]=30.0f;cpu->fpul=0xaau;
    saved[1].fpscr=FPSCR_SZ;saved[1].fpul=0xbbu;saved[1].fr[0]=20.0f;saved[1].xf[0]=40.0f;
    g_tmu.tcr[0]=holly?0:0x120;g_ipr[0]=0xf000;
    if(holly){g_irq_handler=holly_entry;sh4_poll_irq(cpu);CHECK(g_irq_delivered==1);}
    else CHECK(tmu_deliver(cpu)==1);
    printf("{\"legacy\":%d,\"holly\":%d,\"owner\":%d,\"sr\":%u,\"fpscr\":%u,\"fr0\":%.1f,\"xf0\":%.1f,\"events\":%d}\n",legacy,holly,owner,cpu->sr,cpu->fpscr,cpu->fr[0],cpu->xf[0],events);
    CHECK(cpu->pc==APC&&cpu->r[15]==ASP&&owner==1);
    if(legacy){CHECK(cpu->sr==0&&cpu->fpscr==0&&cpu->fr[0]==10.0f&&cpu->xf[0]==30.0f&&cpu->fpul==0xaau);return 0;}
    CHECK(cpu->sr==SR_FD&&cpu->fpscr==FPSCR_SZ&&cpu->fr[0]==25.0f&&cpu->xf[0]==45.0f&&cpu->fpul==0xbcu);
    /* A's next use must save B's result and restore A, rather than clobber B. */
    sh4_fpu_disabled(cpu,APC,0);
    CHECK(events==2&&owner==0&&saved[1].fr[0]==25.0f&&saved[1].xf[0]==45.0f&&saved[1].fpul==0xbcu);
    CHECK(cpu->sr==0&&cpu->fpscr==0&&cpu->fr[0]==10.0f&&cpu->xf[0]==30.0f&&cpu->fpul==0xaau);
    return 0;
}
'''.replace('$RTE', rte)
parts = [PRE, CORE[frame_start:frame_end],
         function('static void swap_banks('), function('void sh4_take_exception('),
         function('void sh4_sr_restored('), function('void sh4_rte_completed('),
         function('void sh4_fpu_disabled('), function('static void exception_continue('),
         function('static int tmu_deliver('), function('void sh4_poll_irq('), BODY]
source = OUT / 'irq-probe.c'
source.write_text('\n'.join(parts), encoding='utf-8')
rows = []
for opt in ('O0', 'O2'):
    exe = OUT / ('irq-probe-' + opt + '.exe')
    build = subprocess.run([os.environ['PHANTOM_DC_CLANG'], '-std=c11', '-' + opt,
                            '-I' + str(LAB / 'dcrecomp/include'), str(source), '-o', str(exe)],
                           capture_output=True, text=True, timeout=30)
    if build.returncode:
        raise RuntimeError(build.stderr)
    for holly in (0, 1):
        for legacy in (0, 1):
            run = subprocess.run([str(exe), str(legacy), str(holly)], capture_output=True, text=True, timeout=5)
            row = dict(optimization=opt, legacy=bool(legacy), holly=bool(holly), returncode=run.returncode,
                       stdout=run.stdout, stderr=run.stderr, passed=run.returncode == 0)
            rows.append(row)
            print(json.dumps(row), flush=True)
report = dict(passed=all(r['passed'] for r in rows), game_started=False,
              real_tmu_wrapper=True, real_holly_wrapper=True, real_fpu_disabled_helper=True, rows=rows,
              limits=['Synthetic task contexts, no native fibers or actual Windows CE game.'])
(OUT / 'irq-results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
if not report['passed']:
    raise SystemExit(1)
