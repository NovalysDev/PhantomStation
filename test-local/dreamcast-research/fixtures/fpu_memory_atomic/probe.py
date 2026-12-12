"""Actual FPU/MMU/IRQ functions with synthetic memory and real Windows fibers."""
from pathlib import Path
import importlib.util
import json
import os
import struct
import subprocess

LAB = Path(os.environ['PHANTOM_DC_LAB'])
OUT = Path(os.environ['PHANTOM_DC_FPU_BUILD'])
CORE = (LAB/'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')


def function(signature):
    start = CORE.index(signature)
    end = CORE.index('{', start)+1
    depth = 1
    while depth:
        depth += (CORE[end] == '{')-(CORE[end] == '}')
        end += 1
    return CORE[start:end]


spec = importlib.util.spec_from_file_location('fpu_atomic_emitter', LAB/'dcrecomp/tools/static_recompile.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.RELOCATABLE = True
c = m.SH4Recompiler(b'\x09\x00')


def instruction(opcode, slot=False):
    return c.recompile_instruction(opcode, 0x8c020000, delay_slot=slot)[0]


source = (OUT/'irq-probe.c').read_text(encoding='utf-8')
source = source[:source.index('int main(int argc,char **argv){')]
source = '#include <windows.h>\nstatic unsigned expected_a_event=0x800;static unsigned expected_a_pc=0x8c020000;\n'+source
source = source.replace('void sh4_call_indirect(SH4CPU *cpu){', 'void base_dispatch(SH4CPU *cpu){')
source = source.replace('cpu->expevt==0x800u&&cpu->spc==(active?BPC:APC)',
                        'cpu->expevt==(active?0x800u:expected_a_event)&&cpu->spc==(active?BPC:expected_a_pc)')
source = source.replace('void sh4_poll_irq(SH4CPU *cpu) {', 'void real_sh4_poll_irq(SH4CPU *cpu) {')
PRE = r'''
static int g_mmu_fault_depth;
static int read_count,write_count,mmu_at_read,mmu_at_write,mmu_entries,poll_calls,fiber_runs;
static unsigned sequence=255;
static uint32_t expected_irq_r8;
static uint32_t data[2],stored[2];
static void *main_fiber,*worker_fiber;
void sh4_poll_irq(SH4CPU *cpu){++poll_calls;real_sh4_poll_irq(cpu);}
'''
source += PRE
source += function('static uint32_t mmu_event(Sh4MmuAccess access, Sh4MmuResult result) {')+'\n'
source += function('static int mmu_exception(')+'\n'
MEMORY = r'''
static VOID CALLBACK worker(LPVOID argument){
    SH4CPU *cpu=argument;
    for(;;){++fiber_runs;sh4_poll_irq(cpu);g_irq_handler=NULL;SwitchToFiber(main_fiber);}
}
void sh4_call_indirect(SH4CPU *cpu){
    if(cpu->pc==VBR+0x600u&&expected_irq_r8)CHECK(cpu->r[8]==expected_irq_r8);
    if(cpu->pc!=VBR+0x400u){base_dispatch(cpu);return;}
    ++mmu_entries;
    CHECK(cpu->expevt==0x40u||cpu->expevt==0x60u);
    uint32_t resume=cpu->spc,sr=cpu->ssr;
    /* A page handler can wait while another fiber executes and receives an
       IRQ. Returning leaves the other task's lazy FPU state live with FD=1. */
    uint32_t old=cpu->sr;cpu->sr=0;if(old&SR_RB)swap_banks(cpu);
    cpu->pc=APC;
    SwitchToFiber(worker_fiber);
    CHECK(owner==1&&(cpu->sr&SR_FD));
    old=cpu->sr;cpu->sr=SR_MD|SR_RB|SR_BL;if(!(old&SR_RB))swap_banks(cpu);
    cpu->spc=resume;cpu->ssr=sr|SR_FD;guest_rte(cpu);
}
static uint32_t read_core(SH4CPU *cpu,uint32_t address,bool *poll_due){
    ++read_count;
    if(read_count==mmu_at_read)CHECK(mmu_exception(cpu,address,SH4_MMU_READ,SH4_MMU_MISS));
    if((++sequence&255u)==0){if(poll_due)*poll_due=true;else sh4_poll_irq(cpu);}
    CHECK(address>=0x8c200000u&&address<0x8c200008u);
    return data[(address-0x8c200000u)/4u];
}
uint32_t sh4_read32(SH4CPU *cpu,uint32_t address){return read_core(cpu,address,NULL);}
uint32_t sh4_read32_noirq(SH4CPU *cpu,uint32_t address,bool *poll_due){return read_core(cpu,address,poll_due);}
void sh4_write32(SH4CPU *cpu,uint32_t address,uint32_t value){
    ++write_count;
    if(write_count==mmu_at_write)CHECK(mmu_exception(cpu,address,SH4_MMU_WRITE,SH4_MMU_MISS));
    CHECK(address>=0x8c200000u&&address<0x8c200008u);
    stored[(address-0x8c200000u)/4u]=value;
}
'''
source += MEMORY+'\n'
for signature in ['static float *fmov_pair(', 'void sh4_fmov_reg(', 'void sh4_frchg(',
                  'static unsigned fmov_load_staged(', 'static unsigned fmov_store_staged(',
                  'void sh4_fmov_load_at(', 'void sh4_fmov_load_inc_at(',
                  'void sh4_fmov_store_at(', 'void sh4_fmov_store_dec_at(',
                  'void sh4_fpu_load_sys_at(', 'void sh4_fpu_store_sys_at(']:
    source += function(signature)+'\n'
BODY = r'''
static uint32_t bits(float v){uint32_t b;memcpy(&b,&v,4);return b;}
int main(int argc,char **argv){
    int mode=argc>1?atoi(argv[1]):0;SH4CPU c={0};SH4CPU *cpu=&c;
    main_fiber=ConvertThreadToFiber(NULL);CHECK(main_fiber!=NULL);
    worker_fiber=CreateFiber(0,worker,cpu);CHECK(worker_fiber!=NULL);
    cpu->pc=APC;cpu->pr=APC+0x100u;cpu->r[15]=ASP;cpu->vbr=VBR;
    cpu->r_bank[7]=0xff000000u;cpu->r[8]=0x8c200000u;cpu->fpul=0xaau;
    for(int i=0;i<16;i++){cpu->fr[i]=10.0f+i;cpu->xf[i]=30.0f+i;saved[1].fr[i]=20.0f+i;saved[1].xf[i]=40.0f+i;}
    saved[1].fpscr=FPSCR_SZ;saved[1].fpul=0xbbu;g_instruction_exceptions=1;
    data[0]=0x3fa00000u;data[1]=0x40200000u;g_irq_handler=holly_entry;g_tmu.tcr[0]=0;
    switch(mode){
    case 0:
        expected_irq_r8=0x8c200004u;
        {$LOADINC}
        CHECK(cpu->r[8]==0x8c200004u&&owner==1&&cpu->fr[4]==24.0f&&saved[0].fr[4]==1.25f);
        CHECK(events==1&&poll_calls==1);break;
    case 1:
        mmu_at_read=1;{$LOADINC}
        CHECK(cpu->r[8]==0x8c200004u&&owner==0&&cpu->fr[4]==1.25f&&saved[1].fr[4]==24.0f);
        CHECK(events==2&&mmu_entries==1&&fiber_runs==1&&poll_calls==2);break;
    case 2:
        expected_irq_r8=0x8c200008u;cpu->fpscr=FPSCR_SZ;{$LOADINC}
        CHECK(cpu->r[8]==0x8c200008u&&owner==1&&saved[0].fr[4]==1.25f&&saved[0].fr[5]==2.5f);
        CHECK(cpu->fr[4]==24.0f&&events==1&&poll_calls==1);break;
    case 3:
        cpu->fpscr=FPSCR_SZ;mmu_at_read=2;{$LOADXD}
        CHECK(cpu->r[8]==0x8c200008u&&owner==0&&cpu->xf[4]==1.25f&&cpu->xf[5]==2.5f&&cpu->fr[4]==14.0f);
        CHECK(saved[1].fr[4]==24.0f&&events==2&&fiber_runs==1&&poll_calls==2);break;
    case 4:
        cpu->r[8]+=4;mmu_at_write=1;{$STOREDEC}
        CHECK(cpu->r[8]==0x8c200000u&&stored[0]==bits(14.0f)&&owner==0&&events==2&&fiber_runs==1);break;
    case 5:
        cpu->fpscr=FPSCR_SZ;cpu->r[8]+=8;mmu_at_write=2;{$STOREDEC}
        CHECK(cpu->r[8]==0x8c200000u&&stored[0]==bits(14.0f)&&stored[1]==bits(15.0f)&&owner==0&&events==2);break;
    case 6:
        mmu_at_read=1;data[0]=0x12345678u;{$LOADFPUL}
        CHECK(cpu->fpul==0x12345678u&&cpu->r[8]==0x8c200004u&&owner==0&&events==2);break;
    case 7:
        mmu_at_read=1;data[0]=FPSCR_FR|FPSCR_DN;{$LOADFPSCR}
        CHECK(cpu->fpscr==(FPSCR_FR|FPSCR_DN)&&cpu->fr[0]==30.0f&&cpu->xf[0]==10.0f&&cpu->r[8]==0x8c200004u&&owner==0&&events==2);break;
    case 8:
        cpu->r[8]+=4;mmu_at_write=1;{$STOREFPUL}
        CHECK(stored[0]==0xaau&&cpu->r[8]==0x8c200000u&&owner==0&&events==2);break;
    case 9:
        cpu->fpscr=FPSCR_DN;cpu->r[8]+=4;mmu_at_write=1;{$STOREFPSCR}
        CHECK(stored[0]==FPSCR_DN&&cpu->r[8]==0x8c200000u&&owner==0&&events==2);break;
    case 11:
        expected_a_event=0x820u;expected_a_pc=APC-2;mmu_at_read=1;{$SLOTLOAD}
        CHECK(cpu->r[8]==0x8c200004u&&owner==0&&cpu->fr[4]==1.25f&&events==2);break;
    case 12:
        g_irq_handler=NULL;cpu->fpscr=FPSCR_SZ;data[0]=0x7fa12345u;data[1]=0xffc54321u;{$LOADINC}
        CHECK(bits(cpu->fr[4])==0x7fa12345u&&bits(cpu->fr[5])==0xffc54321u&&cpu->r[8]==0x8c200008u);break;
    case 20:
        g_irq_handler=NULL;cpu->r[4]=FPSCR_FR;{$LDS}
        CHECK(cpu->fr[0]==30.0f&&cpu->xf[0]==10.0f);break;
    case 21:
        g_irq_handler=NULL;data[0]=FPSCR_FR;{$LOADFPSCR}
        CHECK(cpu->fr[0]==30.0f&&cpu->xf[0]==10.0f&&cpu->r[8]==0x8c200004u);break;
    case 22:
        g_irq_handler=NULL;sh4_frchg(cpu);cpu->r[4]=0;{$LDS}
        CHECK(cpu->fr[0]==10.0f&&cpu->xf[0]==30.0f);break;
    case 23:
        g_irq_handler=NULL;sh4_frchg(cpu);cpu->r[4]=FPSCR_FR;{$LDS}
        CHECK(cpu->fr[0]==30.0f&&cpu->xf[0]==10.0f);break;
    default:CHECK(0);
    }
    CHECK(cpu->r[15]==ASP&&cpu->pr==APC+0x100u);
    DeleteFiber(worker_fiber);CHECK(ConvertFiberToThread());
    printf("{\"mode\":%d,\"checks\":%d,\"events\":%d,\"polls\":%d,\"mmu\":%d,\"fiber_runs\":%d}\n",mode,checks,events,poll_calls,mmu_entries,fiber_runs);
    return 0;
}
'''
replacements = dict(LOADINC=instruction(0xf489), LOADXD=instruction(0xf589),
                    STOREDEC=instruction(0xf84b), LOADFPUL=instruction(0x4856),
                    LOADFPSCR=instruction(0x4866), STOREFPUL=instruction(0x4852),
                    STOREFPSCR=instruction(0x4862), SLOTLOAD=instruction(0xf489,True),
                    LDS=instruction(0x446a))
for name in sorted(replacements,key=len,reverse=True):
    BODY = BODY.replace('$'+name,replacements[name])
assert '$' not in BODY
source += BODY
target = OUT/'memory.c'
target.write_text(source,encoding='utf-8')
rows = []
modes = {0:'deferred_irq',1:'mmu_fibers',2:'deferred_irq',3:'mmu_fibers',4:'mmu_fibers',5:'mmu_fibers',
         6:'system_memory',7:'system_memory',8:'system_memory',9:'system_memory',11:'mmu_fibers',12:'deferred_irq',
         20:'fpscr_banks',21:'fpscr_banks',22:'fpscr_banks',23:'fpscr_banks'}
for opt in ('O0','O2'):
    exe = OUT/('memory-'+opt+'.exe')
    build = subprocess.run([os.environ['PHANTOM_DC_CLANG'],'-std=c11','-'+opt,
                            '-I'+str(LAB/'dcrecomp/include'),str(target),'-o',str(exe)],capture_output=True,text=True,timeout=60)
    if build.returncode:raise RuntimeError(build.stderr)
    for mode,group in modes.items():
        run = subprocess.run([str(exe),str(mode)],capture_output=True,text=True,timeout=10)
        row = dict(optimization=opt,mode=mode,group=group,returncode=run.returncode,
                   stdout=run.stdout,stderr=run.stderr,passed=run.returncode==0)
        rows.append(row)
        print(json.dumps({k:row[k] for k in ('optimization','mode','returncode','passed')}),flush=True)
report = dict(passed=all(r['passed'] for r in rows),rows=rows,game_started=False,
              real_cpu_helpers=True,real_mmu_exception_delivery=True,real_holly_wrapper=True,real_windows_fibers=True,
              limits=['Synthetic RAM and kernel handlers; peripheral read32 poll decision is modelled in the memory stub.'])
(OUT/'memory-results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
if not report['passed']:raise SystemExit(1)
