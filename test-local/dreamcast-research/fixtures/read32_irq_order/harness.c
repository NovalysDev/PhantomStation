
#include "recompiler/sh4_cpu.h"
#include "hal/dc_hardware.h"
#include "hal/pvr2.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static SH4CPU *g_cpu_ref;
static DCHardware *g_hardware=(void*)1;
static int g_accurate_p4=1,g_instruction_exceptions=1,g_guest_return_kind;
enum {GUEST_RETURN_NONE,GUEST_RETURN_RTS,GUEST_RETURN_RTE};
static int g_legacy_guards,g_in_irq,g_irq_depth,g_irq_nesting,g_exception_redirected;
static int g_mmu_fault_depth;
static uint32_t g_irq_by_vector,g_intevt;
#define IRQ_MAX_DEPTH 4
static uint64_t g_irq_delivered,g_irq_reentrant,g_irq_masked,g_last_vblank_ms;
static unsigned g_irq_repeats,g_owed_vblanks;
static uint32_t g_last_pend;
static int g_irq_level;
static void (*g_irq_handler)(SH4CPU*);
static struct {uint8_t tocr,tstr;uint32_t tcor[3],tcnt[3];uint16_t tcr[3];uint64_t last_ns[3],frac[3];unsigned refused[3];} g_tmu;
static uint16_t g_ipr[3];
uint32_t sh4_read_seq,g_write_seq,sh4_reloc,sh4_sp_loads;
#define g_read_seq sh4_read_seq
int sh4_fast_writes=1;
uint32_t sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
void (*sh4_on_exception)(SH4CPU *cpu);
static unsigned g_aica_published_n;
static struct {uint32_t offset,value,after_ms;} g_aica_published[1];
uint32_t dc_aica_bus_reads;
int dc_aica_access_width,dc_aica_surveille_actif;
static uint32_t pending;
static unsigned device_updates;
static uint64_t fake_now_ns,tmu_write_time_ms[3];
static int aica_driver_up_for(uint32_t a){(void)a;return 0;}
static void aica_narrow_trace(SH4CPU*c,uint32_t a,int b,int w){(void)c;(void)a;(void)b;(void)w;}
static void zone7_trace(const SH4CPU*c,uint32_t a,uint32_t p,uint32_t v,int b,int w){(void)c;(void)a;(void)p;(void)v;(void)b;(void)w;}
static void watch_check(uint32_t a,uint32_t v){(void)a;(void)v;}
static uint64_t p4_now_ns(void){return fake_now_ns;}
void sh4_dump_native_stack(const char*t){(void)t;}
uint64_t platform_get_ticks_ms(void){return 1;}
uint64_t dc_aica_arm_instructions(void){return 0;}
uint32_t dc_aica_reg_read(uint32_t a){(void)a;return 0;}
uint8_t dc_aica_reg_read8(uint32_t a){(void)a;return 0;}
void dc_aica_reg_write(uint32_t a,uint32_t v){(void)a;(void)v;}
void dc_aica_surveille(const char*q,uint32_t a,uint32_t l,uint32_t v){(void)q;(void)a;(void)l;(void)v;}
uint32_t dc_hw_read32(DCHardware*h,uint32_t a){(void)h;return a==SB_IML6NRM?8u:0;}
void dc_hw_write32(DCHardware*h,uint32_t a,uint32_t v){(void)h;(void)a;(void)v;}
uint32_t dc_hw_get_istnrm(DCHardware*h){(void)h;return pending;}
uint32_t dc_hw_get_istext(DCHardware*h){(void)h;return 0;}
void dc_g2_retire_finished(DCHardware*h){(void)h;}
void dc_aica_update(DCHardware*h){(void)h;++device_updates;}
void dc_pvr_wait_vblank(DCHardware*h){(void)h;}
void dc_spg_poll(DCHardware*h){(void)h;}
int dc_jeu_dessine(void){return 0;}
void sh4_call_indirect(SH4CPU *cpu);
void test_instruction(SH4CPU *cpu,int mode);

$CPU_BODY

enum {VBR=0x8c012110u,APC=0x8c019614u,ASP=0x8c1457e0u,
      VA=0x0c1bfbd4u,PA_A=0x0c200000u,PA_B=0x0c300000u,SENTINEL=0x13572468u};
static unsigned checks,failures,events,mmu_events;
static uint32_t seen_r1,seen_r8,seen_r9,seen_fr4,seen_fr5,seen_fpul,seen_fpscr,seen_urc;
static uint32_t value_a=0x11112222u,value_b=0x33334444u;
static void *main_fiber,*remap_fiber;
static unsigned fiber_remaps;
static uint32_t bits(float v){uint32_t b;memcpy(&b,&v,4);return b;}
static void check(int ok,int line){++checks;if(!ok){++failures;fprintf(stderr,"FAIL line=%d\n",line);}}
#define CHECK(x) check(!!(x),__LINE__)
static void guest_rte(SH4CPU *cpu){$RTE}
static void map(SH4CPU *cpu,uint32_t physical){
    /* Real P4-array writes, including validity/dirty synchronization. */
    sh4_write32(cpu,0xf7000000u,physical|0x176u);
    sh4_write32(cpu,0xf6000000u,(VA&0xfffff000u)|0x300u);
}
static VOID CALLBACK remap_worker(LPVOID argument){
    SH4CPU *cpu=argument;
    for(;;){map(cpu,PA_B);++fiber_remaps;SwitchToFiber(main_fiber);}
}
void sh4_call_indirect(SH4CPU *cpu){
    CHECK((cpu->sr&(SR_MD|SR_BL|SR_RB))==(SR_MD|SR_BL|SR_RB));
    CHECK(cpu->spc==APC&&cpu->sgr==ASP);
    if(cpu->pc==VBR+0x400u){
        ++mmu_events;CHECK(cpu->expevt==0x40u&&cpu->tea==VA);
        map(cpu,PA_A);guest_rte(cpu);return;
    }
    CHECK(cpu->pc==VBR+0x600u);++events;
    CHECK(g_irq_depth==1&&g_in_irq);
    seen_r1=cpu->ssr&SR_RB?cpu->r[1]:cpu->r_bank[1];
    seen_r8=cpu->r[8];seen_r9=cpu->r[9];seen_fr4=bits(cpu->fr[4]);seen_fr5=bits(cpu->fr[5]);
    seen_fpul=cpu->fpul;seen_fpscr=cpu->fpscr;seen_urc=(cpu->mmucr>>10)&63u;
    /* This is the only persistent guest side effect of the IRQ, besides
       acknowledging it. The IRQ wrapper intentionally does not restore UTLB. */
    if(remap_fiber)SwitchToFiber(remap_fiber);else map(cpu,PA_B);
    pending=0;g_tmu.tcr[0]=0;
    guest_rte(cpu);
}
static void holly_entry(SH4CPU *cpu){sh4_take_exception(cpu,cpu->vbr+0x600u);}
static uint32_t memword(SH4CPU*cpu,uint32_t pa){uint32_t x;memcpy(&x,cpu->ram+((pa+(VA&0xfffu))&cpu->ram_mask),4);return x;}
static void writeword(SH4CPU*cpu,uint32_t pa,uint32_t x){memcpy(cpu->ram+((pa+(VA&0xfffu))&cpu->ram_mask),&x,4);}
int main(int argc,char**argv){
    int mode=argc>1?atoi(argv[1]):2,holly=argc>2?atoi(argv[2]):0;
    SH4CPU c={0};SH4CPU*cpu=&c;
    if(mode==21||mode==22){
        main_fiber=ConvertThreadToFiber(NULL);CHECK(main_fiber!=NULL);
        remap_fiber=CreateFiber(0,remap_worker,cpu);CHECK(remap_fiber!=NULL);
    }
    c.ram_size=0x1000000u;c.ram_mask=c.ram_size-1;c.ram=calloc(1,c.ram_size);CHECK(c.ram!=NULL);
    c.sr=SR_MD;c.mmucr=1;c.vbr=VBR;c.pc=APC;c.pr=0x8c01ae06u;c.r[15]=ASP;c.r[8]=VA;
    c.r[1]=SENTINEL;c.r[9]=SENTINEL;c.fr[4]=99.0f;c.fr[5]=98.0f;c.fpul=SENTINEL;
    if(mode==13){value_a=0;value_b=0x0c444440u;}
    if((mode>=7&&mode<=9)||mode==22){value_a=0x3fa00000u;value_b=0x41200000u;}
    if(mode==20){value_a=FPSCR_FR|FPSCR_DN;value_b=0;}
    writeword(cpu,PA_A,value_a);writeword(cpu,PA_B,value_b);
    uint32_t second_a=0x40200000u,second_b=0x41a00000u;
    memcpy(c.ram+((PA_A+(VA&0xfffu)+4u)&c.ram_mask),&second_a,4);
    memcpy(c.ram+((PA_B+(VA&0xfffu)+4u)&c.ram_mask),&second_b,4);
    map(cpu,PA_A);sh4_mmu_exception_hook=mmu_exception;g_cpu_ref=cpu;
    g_irq_handler=holly?holly_entry:NULL;pending=holly?8u:0;g_tmu.tcr[0]=holly?0:0x120u;g_ipr[0]=0xf000u;
    sh4_read_seq=255;bool due=false;uint32_t noirq_value=0;
    if(mode>=25&&mode<=28){
        value_a=mode==28?0x3fa00000u:0x12345678u;
        memcpy(c.ram+(VA&c.ram_mask),&value_a,4);
        if(mode==25||mode==28)c.mmucr=0;
        if(mode==26)c.r[8]=VA|0x80000000u;
        if(mode==27)c.r[8]=VA|0xa0000000u;
    }
    switch(mode){
    case 0: /* The legal IRQ-before-instruction ordering, explicit oracle. */
        sh4_poll_irq(cpu);sh4_read_seq=0;test_instruction(cpu,2);
        CHECK(seen_r1==SENTINEL&&c.r[1]==value_b&&events==1);break;
    case 1: /* The legal instruction-before-IRQ ordering, explicit oracle. */
        sh4_read_seq=0;test_instruction(cpu,2);sh4_poll_irq(cpu);
        CHECK(seen_r1==value_a&&c.r[1]==value_a&&events==1);break;
    case 2:case 13:case 21:
        test_instruction(cpu,2);
        CHECK(seen_r1==SENTINEL&&c.r[1]==value_b&&events==1);break;
    case 3:
        test_instruction(cpu,3);CHECK(seen_r9==SENTINEL&&c.r[9]==(value_b&255u)&&events==1);break;
    case 4:
        test_instruction(cpu,4);CHECK(seen_r9==SENTINEL&&c.r[9]==(value_b&65535u)&&events==1);break;
    case 5:
        test_instruction(cpu,5);CHECK(seen_r9==SENTINEL&&c.r[9]==value_b&&seen_r8==VA&&c.r[8]==VA+4u&&events==1);break;
    case 6:
        noirq_value=sh4_read32_noirq(cpu,VA,&due);
        CHECK(noirq_value==value_a&&due&&events==0);c.r[1]=noirq_value;
        if(due)sh4_poll_irq(cpu);
        CHECK(events==1&&seen_r1==value_a&&c.r[1]==value_a);break;
    case 7:case 8:case 9:case 22:
        if(mode==8||mode==9)c.fpscr=FPSCR_SZ;
        if(mode==9)sh4_read_seq=254;
        test_instruction(cpu,7);
        CHECK(events==1&&seen_fr4==value_a&&bits(c.fr[4])==value_a);
        CHECK(seen_r8==VA+((mode==7||mode==22)?4u:8u)&&c.r[8]==seen_r8);
        if(mode==8||mode==9)CHECK(seen_fr5==second_a&&bits(c.fr[5])==second_a);break;
    case 10:
        pending=0;g_tmu.tcr[0]=0;test_instruction(cpu,2);CHECK(events==0&&c.r[1]==value_a);break;
    case 11:
        sh4_read_seq=254;test_instruction(cpu,2);CHECK(events==0&&c.r[1]==value_a&&sh4_read_seq==255);break;
    case 12:
        pending=0;g_tmu.tcr[0]=0;c.utlb_addr[0]=0;
        noirq_value=sh4_read32_noirq(cpu,VA,&due);
        CHECK(mmu_events==1&&events==0&&due&&noirq_value==value_a);break;
    case 14:
        pending=0;g_tmu.tcr[0]=0;map(cpu,0x1fd80000u);
        g_tmu.tstr=1;g_tmu.tcor[0]=g_tmu.tcnt[0]=1000u;fake_now_ns=800;
        CHECK(sh4_read32(cpu,0xffd8000cu)==990u&&sh4_read_seq==255&&device_updates==0);
        noirq_value=sh4_read32(cpu,(VA&0xfffff000u)+0xcu);
        CHECK(noirq_value==990u&&g_tmu.tcnt[0]==990u&&events==0);break;
    case 15:
        noirq_value=sh4_read32(cpu,0xff000010u);
        CHECK(noirq_value==c.mmucr&&sh4_read_seq==255&&events==0);break;
    case 16:
        noirq_value=sh4_read32(cpu,0xf7000000u);
        CHECK(noirq_value==c.utlb_data1[0]&&sh4_read_seq==255&&events==0);break;
    case 18:
        c.sr|=SR_IMASK;test_instruction(cpu,2);CHECK(events==0&&c.r[1]==value_a);break;
    case 19:
        test_instruction(cpu,19);CHECK(events==1&&seen_fpul==value_a&&c.fpul==value_a&&seen_r8==VA+4u);break;
    case 20:
        test_instruction(cpu,20);CHECK(events==1&&seen_fpscr==value_a&&c.fpscr==value_a&&seen_r8==VA+4u);break;
    case 23:case 24:
        g_tmu.tcr[0]=0;g_tmu.tstr=1;g_tmu.tcor[0]=g_tmu.tcnt[0]=1000u;fake_now_ns=800;
        noirq_value=mode==23?sh4_read32(cpu,0xffd8000cu):sh4_read32_noirq(cpu,0xffd8000cu,&due);
        CHECK(noirq_value==990u&&events==0&&sh4_read_seq==255&&device_updates==0&&!due);break;
    case 25:case 26:case 27:
        test_instruction(cpu,2);CHECK(events==1&&c.r[1]==value_a&&seen_r1==SENTINEL);break;
    case 28:
        test_instruction(cpu,7);CHECK(events==1&&bits(c.fr[4])==value_a&&seen_fr4==value_a&&seen_r8==VA+4u);break;
    default:CHECK(0);
    }
    CHECK(c.pc==APC&&c.pr==0x8c01ae06u&&c.r[15]==ASP&&!(c.sr&(SR_BL|SR_RB)));
    CHECK(g_irq_depth==0&&!g_in_irq);
    if(remap_fiber)CHECK(fiber_remaps==1);
    if(events)CHECK(sh4_rte_count==events+mmu_events&&(c.utlb_data1[0]&0x1ffff000u)==PA_B);
    printf("{\"mode\":%d,\"holly\":%d,\"checks\":%u,\"failures\":%u,\"events\":%u,\"mmu_events\":%u,\"rte\":%u,\"value_a\":%u,\"value_b\":%u,\"r1\":%u,\"r8\":%u,\"r9\":%u,\"seen_r1\":%u,\"seen_r8\":%u,\"seen_r9\":%u,\"seen_urc\":%u,\"fr4\":%u,\"seen_fr4\":%u,\"read_seq\":%u,\"device_updates\":%u,\"noirq_due\":%u,\"noirq_value\":%u,\"ram_a_after\":%u,\"ram_b_after\":%u,\"fiber_remaps\":%u}\n",
       mode,holly,checks,failures,events,mmu_events,sh4_rte_count,value_a,value_b,c.r[1],c.r[8],c.r[9],seen_r1,seen_r8,seen_r9,seen_urc,bits(c.fr[4]),seen_fr4,sh4_read_seq,device_updates,(unsigned)due,noirq_value,memword(cpu,PA_A),memword(cpu,PA_B),fiber_remaps);
    if(remap_fiber){DeleteFiber(remap_fiber);CHECK(ConvertFiberToThread());}
    free(c.ram);return failures?99:0;
}
