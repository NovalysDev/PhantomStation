
#define SH4_FAST_RAM 1
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#undef sh4_read8
#undef sh4_read16
#undef sh4_read32
#undef sh4_write8
#undef sh4_write16
#undef sh4_write32
uint32_t sh4_read_seq,g_write_seq;int sh4_fast_writes=1;static unsigned slow;
uint8_t sh4_read8(SH4CPU*c,uint32_t a){slow++;return 0x5a;}
uint16_t sh4_read16(SH4CPU*c,uint32_t a){slow++;return 0x5a5a;}
uint32_t sh4_read32(SH4CPU*c,uint32_t a){slow++;return 0x5a5a5a5a;}
void sh4_write8(SH4CPU*c,uint32_t a,uint8_t v){slow++;}
void sh4_write16(SH4CPU*c,uint32_t a,uint16_t v){slow++;}
void sh4_write32(SH4CPU*c,uint32_t a,uint32_t v){slow++;}
int main(){SH4CPU c={0};c.ram_size=DC_RAM_SIZE_16MB;c.ram_mask=c.ram_size-1;c.ram=calloc(1,c.ram_size);c.sr=SR_MD;c.mmucr=1;
const uint32_t addresses[]={0x0c000000,0xc0000000,0xff000000,0x1f000000,0x3f000000,0xf6000000};
for(unsigned i=0;i<6;i++){unsigned previous=slow;sh4_read8_inline(&c,addresses[i]);sh4_read16_inline(&c,addresses[i]);sh4_read32_inline(&c,addresses[i]);
sh4_write8_inline(&c,addresses[i],1);sh4_write16_inline(&c,addresses[i],1);sh4_write32_inline(&c,addresses[i],1);if(slow!=previous+6)return 1;}
unsigned previous=slow;sh4_write32_inline(&c,0x8c000000,0x12345678);if(sh4_read32_inline(&c,0x8c000000)!=0x12345678||slow!=previous)return 2;
c.sr=0;sh4_read32_inline(&c,0x8c000000);sh4_write32_inline(&c,0x8c000000,1);if(slow!=previous+2)return 3;
c.mmucr=0;previous=slow;sh4_write32_inline(&c,0x8c000000,0x23456789);if(sh4_read32_inline(&c,0x8c000000)!=0x23456789||slow!=previous)return 4;
free(c.ram);puts("PASS actual header inline routing: P0/P3/P4 slow, AT/user P1 slow, direct P1 fast, MMU-off preserved");return 0;}
