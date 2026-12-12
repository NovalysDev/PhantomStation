/* Compiles the complete real CPU and HAL. Only host rendering/audio/input are stubbed. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../dcrecomp/src/recompiler/sh4_cpu.c"
#include "hal/aica_clock.h"
#include "../dcrecomp/src/hal/dc_hardware.c"

static unsigned checks, failures, received, payload_errors;
static uint32_t expected_source;
static uint32_t first_packet[8];
static int expect_ta;
#define CHECK(x) do { checks++; if (!(x)) { failures++; if (failures < 30) fprintf(stderr,"FAIL %u line %d: %s\n",failures,__LINE__,#x); } } while(0)

static uint64_t fake_us;
uint64_t platform_get_ticks_ms(void) { return fake_us/1000; }
uint64_t platform_get_ticks_us(void) { return fake_us; }
void platform_sleep_ms(uint32_t n) { (void)n; }
void platform_audio_pump(void) {}
void platform_swap_buffers(void) {}
bool platform_poll_events(DCHardware *hw) { (void)hw;return true; }
void platform_set_title(const char *s) { (void)s; }
void pvr2_ta_write(const uint32_t *p) {
    if (!expect_ta) { payload_errors++;return; }
    if (!received) memcpy(first_packet,p,sizeof first_packet);
    for (unsigned i=0;i<32;i++)
        if (((const uint8_t *)p)[i] != g_cpu_ref->ram[(expected_source + received*32u + i)&g_cpu_ref->ram_mask]) payload_errors++;
    received++;
}
void pvr2_ta_reset(void) {}
void pvr2_ta_list_continue(void) {}
void pvr2_ta_test_save_list(void) {}
int pvr2_ta_test_select_saved(int n) { return n; }
void pvr2_ta_get_stats(int *p,int *v,int *n) { if(p)*p=received;if(v)*v=0;if(n)*n=0; }
void pvr2_ta_get_diagnostics(PVR2TADiagnostics *d) { memset(d,0,sizeof *d); }
void pvr2_render_frame(void) {}
int pvr2_present_framebuffer(uint32_t a,uint32_t b,int c,int d) { (void)a;(void)b;(void)c;(void)d;return 0; }
void dc_ralentis_debut(int n) {(void)n;}
void dc_ralentis_fin(int n) {(void)n;}
void dc_ralentis_image(void) {}
void dc_ralentis_surveiller(const SH4CPU *c) {(void)c;}
int dc_vmu_active(void) { return 0; }
int dc_vmu_read(unsigned b,uint8_t out[512]) {(void)b;(void)out;return 0;}
int dc_vmu_write(unsigned b,unsigned p,const uint8_t*d,size_t n) {(void)b;(void)p;(void)d;(void)n;return 0;}
void dc_vmu_close(void) {}
uint16_t dc_cinematic_buttons(void) { return 0; }
void dc_cinematic_update(DCHardware *hw) {(void)hw;}
void dc_cinematic_offer_skip(void) {}
const char *dc_cinematic_message(void) { return NULL; }


uint32_t sh4_unresolved_count;
void sh4_call_indirect(SH4CPU *cpu) { (void)cpu;abort(); }
void dcrecomp_dump_calltrace(int n) { (void)n; }
int pvr2_ta_has_drawn(void) { return 0; }
int pvr2_screenshot(const char *p) { (void)p;return 0; }
int dc_vmu_open_w(const wchar_t *p) { (void)p;return 0; }

int dc_vmu_autoopen_w(const wchar_t *p) { (void)p;return 0; }

extern unsigned consume_audio(unsigned frames);
/* Hand-written ARMv3 program: wait 16 iterations twice, read the selected
 * voice, then mark failure if it has not moved. No game/driver bytes. */
static const uint32_t program[]={
    0xe3a07010, /* mov r7,#16 */
    0xe1a00000,0xe92d0080,0xe8bd0080,0xe1a00000,0xe2577001,0x5afffff9,
    0xe3a07010,
    0xe1a00000,0xe92d0080,0xe8bd0080,0xe1a00000,0xe2577001,0x5afffff9,
    0xe5946008, /* ldr r6,[r4,#8] : AICA position */
    0xe5886000, /* str r6,[r8] */
    0xe1560005, /* cmp r6,r5 */
    0x1a000001, /* bne alive */
    0xe3a06000,0xe5896000,
    0xeafffffe  /* alive: b alive */
};
static void arm_context(void) {
    arm7_init(&g_arm7,g_cpu_ref->aica_ram,2u<<20);arm7_set_reset(&g_arm7,false);
    g_arm7.r[4]=0x80280c;g_arm7.r[5]=100;
    g_arm7.r[8]=0x100;g_arm7.r[9]=0x104;
    g_arm7.r[13]=0x1ff000;g_arm7.r[15]=0x1000;
}
int main(int argc,char **argv) {
    assert(argc==2);static SH4CPU cpu;static DCHardware hw;
    cpu.ram_size=16u<<20;cpu.ram_mask=cpu.ram_size-1;
    cpu.ram=calloc(cpu.ram_size,1);cpu.aica_ram=calloc(2u<<20,1);assert(cpu.ram&&cpu.aica_ram);
    memcpy(cpu.aica_ram+0x1000,program,sizeof program);cpu.aica_ram[0x104]=255;
    g_cpu_ref=&cpu;dc_aica_init(&hw);
    int16_t out[200];aica_pcm_mix(g_aica_regs,cpu.aica_ram,out,0);
    uint32_t *v=g_aica_regs+48*32;v[0]=0xc200;v[3]=0xbff;v[4]=31;v[5]=31;
    aica_pcm_key_execute(g_aica_regs);aica_pcm_mix(g_aica_regs,cpu.aica_ram,out,100);
    g_aica_regs[0x280c/4]=48<<8;
    arm_context();
    if(!strcmp(argv[1],"stopped")||!strcmp(argv[1],"long-gap"))g_arm7.running=false;
    if(!strcmp(argv[1],"fiq")) {
        /* Repeated exception-entry steps consume budget, too. */
        uint32_t return_fiq=0xe25ef004;memcpy(cpu.aica_ram+0x1c,&return_fiq,4);
        g_arm7.cpsr&=~ARM7_F;g_aica_regs[AICA_SCIEB/4]=0x20;
        g_aica_regs[AICA_SCIPD/4]=0x20;aica_refresh_fiq();
    }
    fake_us=1000;dc_aica_update(&hw);
    if(!strcmp(argv[1],"fractional-hz")) {
        g_arm7.r[15]=0x1050;
        for(unsigned ms=1;ms<=1000;ms++) {fake_us=1000+(uint64_t)ms*1000;dc_aica_update(&hw);}
        assert(g_audio_clock.produced==44100);
        printf("AICA runtime fractional-hz: samples=%llu\n",(unsigned long long)g_audio_clock.produced);
        return 0;
    }
    fake_us=!strcmp(argv[1],"long-gap") ? 12ull*60*60*1000000+1000 : 2000;
    dc_aica_update(&hw);
    unsigned expected=!strcmp(argv[1],"long-gap") ? 4410 : 44;
    assert(g_audio_clock.produced==expected && g_audio_clock.count==expected);
    if(!strcmp(argv[1],"running")) {
        uint32_t position_read;memcpy(&position_read,cpu.aica_ram+0x100,4);
        assert(position_read>100 && cpu.aica_ram[0x104]==255);
    }
    if(!strcmp(argv[1],"fiq"))assert(g_arm7.instructions<2800 && arm7_fiq_count(&g_arm7)>0);
    if(!strcmp(argv[1],"transition")) {
        arm7_set_reset(&g_arm7,true);
        fake_us=3000;dc_aica_update(&hw);fake_us=4000;dc_aica_update(&hw);
        arm_context();g_arm7.r[15]=0x1050;
        fake_us=5000;dc_aica_update(&hw);
        expected=176;assert(g_audio_clock.produced==expected);
    }
    uint32_t pos=aica_pcm_position(48);
    unsigned before=g_audio_clock.count,consumed=0,n;
    while((n=consume_audio(735))!=0)consumed+=n;
    assert(consumed==before && g_audio_clock.count==0 && g_audio_clock.produced==expected);
    assert(aica_pcm_position(48)==pos); /* second translation unit only drains */
    printf("AICA runtime %s: budget=%llu samples=%u FIFO read=%u position=%u\n",
           argv[1],(unsigned long long)g_arm7.instructions,expected,consumed,pos);
    return 0;
}
