
#include "hal/dc_hardware.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#endif
static uint8_t fixture_vram[8 * 1024 * 1024];
static uint8_t fixture_ram[16 * 1024 * 1024];
static uint64_t fixture_time = 1000000;
uint8_t *sh4_get_vram_ptr(void) { return fixture_vram; }
uint32_t sh4_get_vram_capacity(void) { return sizeof(fixture_vram); }
uint8_t *sh4_get_ram_ptr(void) { return fixture_ram; }
uint32_t sh4_get_ram_size(void) { return sizeof(fixture_ram); }
uint64_t platform_get_ticks_us(void) { return fixture_time; }

/* @ACTUAL_HARDWARE_SOURCE@ */

static unsigned checks;
#define CHECK(x) do { checks++; if (!(x)) { fprintf(stderr,"FAIL:%d:%s\n",__LINE__,#x); exit(10); } } while(0)
static void block(uint8_t *data, int is422, unsigned id) {
    unsigned chroma = is422 ? 128 : 64;
    memset(data, 0x30 + id, chroma);
    memset(data + chroma, 0x80 + id, chroma);
    for (unsigned i = 0; i < 256; i++) data[2 * chroma + i] = (uint8_t)(i + id * 3);
}
static void check_block(uint32_t dest, uint32_t pitch, unsigned id) {
    for (unsigned y = 0; y < 16; y++) for (unsigned x = 0; x < 16; x += 2) {
        unsigned q = (y >= 8) * 2 + (x >= 8);
        unsigned k = q * 64 + (y & 7) * 8 + (x & 7);
        unsigned off = (dest + y * pitch + x * 2) & (sizeof(fixture_vram) - 1);
        CHECK(fixture_vram[off] == (uint8_t)(0x30 + id));
        CHECK(fixture_vram[off + 1] == (uint8_t)(k + id * 3));
        CHECK(fixture_vram[off + 2] == (uint8_t)(0x80 + id));
        CHECK(fixture_vram[off + 3] == (uint8_t)(k + 1 + id * 3));
    }
}
static void fifo(DCHardware *hw, const uint8_t *data, unsigned count, uint32_t alias) {
    CHECK(count % 4 == 0);
    for (unsigned i = 0; i < count; i += 4) {
        uint32_t word; memcpy(&word, data + i, 4);
        fixture_write32(hw, alias, word);
    }
}
static void configure(DCHardware *hw, uint32_t dest, uint32_t ctrl) {
    fixture_write32(hw, TA_YUV_TEX_BASE, dest);
    fixture_write32(hw, TA_YUV_TEX_CTRL, ctrl);
}
int main(int argc, char **argv) {
#ifdef _WIN32
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
#endif
    uint8_t data[512]; block(data, 0, 0);
    DCHardware *hw = dc_hw_init(); CHECK(hw);
    if (argc > 1 && !strcmp(argv[1], "cold")) {
        printf("cold dimensions=%ux%u\n",g_yuv.w,g_yuv.h); fflush(stdout);
        fifo(hw, data, 384, 0x10800000);
        CHECK(g_yuv_pictures == 1); CHECK(hw->sb_istnrm & (1u << 6));
        CHECK(g_yuv.w == 1 && g_yuv.h == 1); CHECK(g_yuv.fill == 0 && g_yuv.done == 0);
        check_block(0,32,0);
        printf("PASS cold checks=%u\n",checks); free(hw); return 0;
    }
    int configured = argc > 1 && !strcmp(argv[1], "configured");
    if (configured) configure(hw, 0, 0);
    CHECK(g_yuv.w == 1 && g_yuv.h == 1);
    CHECK(g_yuv_pictures == 0 && !g_yuv_last_picture_us && !dc_video_movie_active());
    /* Reset-register zero is one valid 16x16 texture, also without writes. */
    fifo(hw,data,384,0xB0800000); check_block(0,32,0);
    CHECK(g_yuv_pictures == 1 && (hw->sb_istnrm & (1u << 6)));
    CHECK(hw->hw_regs[hw_reg_idx(TA_YUV_TEX_CNT)] == 0);
    /* Multi-block picture: counter and IRQ only complete at all 2x3 blocks. */
    configure(hw,0x1000,1u | (2u << 8)); hw->sb_istnrm = 0;
    for (unsigned n = 0; n < 6; n++) {
        block(data,0,n); fifo(hw,data,384,0x10800000);
        check_block(0x1000 + (n/2)*16*64 + (n%2)*32,64,n);
        CHECK(!!(hw->sb_istnrm & (1u << 6)) == (n == 5));
        CHECK(hw->hw_regs[hw_reg_idx(TA_YUV_TEX_CNT)] == (n == 5 ? 0 : n+1));
    }
    CHECK(g_yuv_pictures == 2 && dc_video_movie_active());
    /* Base/control writes discard partial input; aligned destination is used. */
    block(data,0,10); fifo(hw,data,100,0x10800000); CHECK(g_yuv.fill == 100);
    fixture_write32(hw,TA_YUV_TEX_BASE,0x5009); CHECK(!g_yuv.fill && g_yuv.dest == 0x5008);
    fixture_write32(hw,TA_YUV_TEX_CTRL,0); CHECK(g_yuv.w == 1 && g_yuv.h == 1);
    block(data,0,11); yuv_feed(hw,data,3); yuv_feed(hw,data+3,37); yuv_feed(hw,data+40,344);
    check_block(0x5008,32,11); CHECK(!g_yuv.fill);
    /* Change form while a partial block exists, then convert actual YUV422. */
    fifo(hw,data,100,0x10800000); CHECK(g_yuv.fill == 100);
    configure(hw,0x6000,1u << 24); CHECK(!g_yuv.fill);
    block(data,1,12); fifo(hw,data,508,0x10800000); CHECK(g_yuv.fill == 508);
    fifo(hw,data+508,4,0x10800000); check_block(0x6000,32,12); CHECK(!g_yuv.fill);
    /* Separate-texture mode and maximal legal dimension decode. */
    configure(hw,0x7000,(1u<<16) | 2u | (1u<<8));
    for (unsigned n=0;n<6;n++) { block(data,0,n); fifo(hw,data,384,0x10800000); check_block(0x7000+n*512,32,n); }
    configure(hw,0,63u | (63u<<8)); CHECK(g_yuv.w == 64 && g_yuv.h == 64);
    hw->sb_istnrm=0;
    for (unsigned n=0;n<4096;n++) {
        block(data,0,n&15); fifo(hw,data,384,0x10800000);
        if(n==0 || n==63 || n==4032 || n==4095)
            check_block((n/64)*16*2048+(n%64)*32,2048,n&15);
        CHECK(!!(hw->sb_istnrm & (1u << 6)) == (n == 4095));
    }
    CHECK(g_yuv.done == 0 && !g_yuv.fill);
    /* Base bits are masked, and conversion wraps at the actual VRAM size. */
    configure(hw,0xFFFFFFF9u,0); CHECK(g_yuv.dest == 0x00FFFFF8u);
    block(data,0,4); fifo(hw,data,384,0x10800000); check_block(0x00FFFFF8u,32,4);
    if(configured) {
        printf("PASS configured conversion checks=%u\n",checks); free(hw); return 0;
    }
    /* A newly initialized hardware instance must not inherit old movie/data. */
    fifo(hw,data,100,0x10800000); CHECK(g_yuv.fill == 100 && g_yuv_pictures > 1);
    DCHardware *fresh = dc_hw_init(); CHECK(fresh); free(hw); hw=fresh;
    CHECK(g_yuv.w == 1 && g_yuv.h == 1 && !g_yuv.dest && !g_yuv.fill && !g_yuv.done);
    CHECK(!g_yuv_pictures && !g_yuv_last_picture_us && !dc_video_movie_active());
    CHECK(!hw->hw_regs[hw_reg_idx(TA_YUV_TEX_CNT)] && !hw->sb_istnrm);
    block(data,0,2); fifo(hw,data,384,0x10800000); check_block(0,32,2);
    CHECK(g_yuv_pictures == 1 && (hw->sb_istnrm & (1u << 6)));
    fixture_time += YUV_MOVIE_GAP_US + 1;
    CHECK(!dc_video_movie_active());
    printf("PASS reset/conversion checks=%u\n",checks); free(hw); return 0;
}
