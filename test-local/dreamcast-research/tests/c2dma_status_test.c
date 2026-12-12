/* Compiles the complete real CPU and HAL. Only host rendering/audio/input are stubbed. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../dcrecomp/src/recompiler/sh4_cpu.c"
#include "../dcrecomp/src/hal/dc_hardware.c"

static unsigned checks, failures, received, payload_errors;
static uint32_t expected_source;
static uint32_t first_packet[8];
static int expect_ta;
#define CHECK(x) do { checks++; if (!(x)) { failures++; if (failures < 30) fprintf(stderr,"FAIL %u line %d: %s\n",failures,__LINE__,#x); } } while(0)

uint64_t platform_get_ticks_ms(void) { return 0; }
uint64_t platform_get_ticks_us(void) { return 0; }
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
uint64_t arm7_instruction_count(const ARM7 *cpu) { (void)cpu;return 0; }
uint64_t arm7_fiq_count(const ARM7 *cpu) { (void)cpu;return 0; }
int arm7_run(ARM7 *cpu,int n) { (void)cpu;return n; }
void arm7_set_fiq(ARM7 *cpu,bool a) { (void)cpu;(void)a; }
void arm7_set_reset(ARM7 *cpu,bool a) { (void)cpu;(void)a; }
void arm7_init(ARM7 *cpu,uint8_t *ram,uint32_t n) { (void)cpu;(void)ram;(void)n; }
void arm7_dump_polled_regs(void) {}
void arm7_dump_polled_ram(void) {}
int aica_pcm_channel_active(unsigned n) { (void)n;return 0; }
uint32_t aica_pcm_position(unsigned n) { (void)n;return 0; }
uint32_t aica_pcm_status(unsigned n) { (void)n;return 0; }
uint32_t aica_pcm_status_ex(unsigned n,int clear) { (void)n;(void)clear;return 0; }
void aica_pcm_key_execute(uint32_t *p) { (void)p; }
void aica_pcm_reg_write(const uint32_t *p,uint32_t off) { (void)p;(void)off; }
void aica_pcm_set_master(unsigned n,unsigned mono) { (void)n;(void)mono; }
int pvr2_ta_has_drawn(void) { return 0; }
int pvr2_screenshot(const char *p) { (void)p;return 0; }
int dc_vmu_open_w(const wchar_t *p) { (void)p;return 0; }

int dc_vmu_autoopen_w(const wchar_t *p) { (void)p;return 0; }
void aica_pcm_reset(void) {}
void aica_pcm_mix(uint32_t *p,const uint8_t *ram,int16_t *out,size_t n) { (void)p;(void)ram;(void)out;(void)n; }
static void seed(SH4CPU *cpu,DCHardware *hw,uint32_t src,uint32_t dest,uint32_t len) {
    memset(hw,0,sizeof *hw);
    for(unsigned i=0;i<17;i++)cpu->dmac_regs[i]=0x12340000u+i;
    cpu->dmac_regs[8]=src;
    cpu->dmac_regs[10]=len/32;
    cpu->dmac_regs[11]=0x12c1;
    hw->hw_regs[hw_reg_idx(SB_C2DSTAT)]=dest;
    hw->hw_regs[hw_reg_idx(SB_C2DLEN)]=len;
    hw->sb_istnrm=1u<<3; /* unrelated IRQ must survive completion */
    received=payload_errors=0;
    memset(first_packet,0,sizeof first_packet);
    expected_source=src&cpu->ram_mask;
    expect_ta=dest>=0x10000000&&dest<0x10800000;
    yuv_reset(hw);
}
static void transfer(SH4CPU *cpu,DCHardware *hw,uint32_t src,uint32_t dest,uint32_t len,int start) {
    seed(cpu,hw,src,dest,len);
    uint32_t before[17];memcpy(before,cpu->dmac_regs,sizeof before);
    dc_hw_write32(hw,SB_C2DST,start);
    if (!start) {
        CHECK(memcmp(before,cpu->dmac_regs,sizeof before)==0);
        CHECK(hw->hw_regs[hw_reg_idx(SB_C2DLEN)]==len);
        CHECK(hw->hw_regs[hw_reg_idx(SB_C2DSTAT)]==dest);
        CHECK(hw->sb_istnrm==(1u<<3));
        CHECK(received==0);
        return;
    }
    CHECK(cpu->dmac_regs[8]==src+len);
    CHECK(cpu->dmac_regs[10]==0);
    CHECK(cpu->dmac_regs[11]==0x12c3);
    for (unsigned i=0;i<17;i++) if(i!=8&&i!=10&&i!=11) CHECK(cpu->dmac_regs[i]==before[i]);
    uint32_t expected_dest=dest>=0x10000000&&dest<0x11000000?dest:dest+len;
    CHECK(hw->hw_regs[hw_reg_idx(SB_C2DSTAT)]==expected_dest);
    CHECK(hw->hw_regs[hw_reg_idx(SB_C2DLEN)]==0);
    CHECK(hw->hw_regs[hw_reg_idx(SB_C2DST)]==0);
    CHECK((hw->sb_istnrm&((1u<<19)|(1u<<3)))==((1u<<19)|(1u<<3)));
    CHECK(received==(expect_ta?len/32:0));
    CHECK(payload_errors==0);
}
int main(void) {
    static SH4CPU cpu;static DCHardware hw;
    cpu.ram_size=16u*1024*1024;cpu.ram_mask=cpu.ram_size-1;
    cpu.ram=malloc(cpu.ram_size);cpu.vram=malloc(8u*1024*1024);
    CHECK(cpu.ram&&cpu.vram);if(!cpu.ram||!cpu.vram)return 2;
    for(uint32_t i=0;i<cpu.ram_size;i++)cpu.ram[i]=(uint8_t)(i^(i>>8)^(i>>16));
    g_cpu_ref=&cpu;
    /* Minimum, ordinary, maximum valid DMA lengths, and physical mirror/wrap. */
    transfer(&cpu,&hw,0x0c001000,0x10000000,32,1);
    transfer(&cpu,&hw,0x0c001000,0x107fffe0,64,1);
    transfer(&cpu,&hw,0x0cffffe0,0x10000000,96,1);
    transfer(&cpu,&hw,0x0effffe0,0x10000000,64,1);
    transfer(&cpu,&hw,0x0fffffe0,0x10000000,32,1);
    transfer(&cpu,&hw,0x0c000000,0x10000000,cpu.ram_size,1);
    /* YUV FIFO is also fixed-address. Direct texture memory increments. */
    transfer(&cpu,&hw,0x0c001000,0x10800000,384,1);
    memset(cpu.vram,0,96);
    transfer(&cpu,&hw,0x0c001000,0x11000000,96,1);
    CHECK(memcmp(cpu.vram,cpu.ram+0x1000,96)==0);
    transfer(&cpu,&hw,0x0cffffe0,0x11000000,64,1);
    CHECK(memcmp(cpu.vram,cpu.ram+cpu.ram_size-32,32)==0);
    CHECK(memcmp(cpu.vram+32,cpu.ram,32)==0);
    transfer(&cpu,&hw,0x0c001000,0x10000000,64,0);
    /* Current compatibility for zero length: no payload, synchronous completion. */
    transfer(&cpu,&hw,0x0c001000,0x10000000,0,1);
    /* WinCE store-queue mapping: a physical Area 3 mirror must reach the
     * very same bytes later consumed through SAR2's canonical RAM address. */
    const uint32_t geometry[8]={0x82800000,0x11223344,0x55667788,0x99aabbcc,
                               0x3f800000,0x40000000,0x40400000,0xe0000000};
    cpu.mmucr=1;cpu.sr=0;cpu.pteh=0;
    cpu.qacr[0]=cpu.qacr[1]=0x10; /* ignored while AT is set */
    memset(cpu.utlb_addr,0,sizeof cpu.utlb_addr);
    memset(cpu.utlb_data1,0,sizeof cpu.utlb_data1);
    cpu.utlb_addr[0]=0xe0f00100; /* valid, ASID 0 */
    cpu.utlb_data1[0]=0x0ef001f4; /* 1 MiB, user RW, D/V set */
    memcpy(cpu.sq[0],geometry,sizeof geometry);
    memset(cpu.ram+0xf13000,0,sizeof geometry);
    CHECK(sh4_sq_destination(&cpu,0xe0f13000)==0x0ef13000);
    sh4_sq_prefetch(&cpu,0xe0f13000);
    CHECK(memcmp(cpu.ram+0xf13000,geometry,sizeof geometry)==0);
    transfer(&cpu,&hw,0x0cf13000,0x10000000,32,1);
    CHECK(memcmp(first_packet,geometry,sizeof geometry)==0);
    CHECK(first_packet[0]!=0);
    /* Unbound CPU helper must remain safe. */
    g_cpu_ref=NULL;sh4_dmac_complete_ch2(32);
    free(cpu.vram);free(cpu.ram);g_cpu_ref=NULL;
    printf("C2DMA checks=%u failures=%u\n",checks,failures);
    return failures?1:0;
}
