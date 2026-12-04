#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include "mmu-block.c"
/* Frozen pre-MMU address mapping, exercised only with AT disabled. */
static uint32_t old_translate(SH4CPU *cpu, uint32_t addr) {
    /* P2 area (0xA0000000-0xBFFFFFFF): kernel, uncached */
    if (addr >= 0xA0000000 && addr < 0xC0000000) {
        return addr & ADDR_MASK_P1;
    }

    /* P1 area (0x80000000-0x9FFFFFFF): kernel, cached */
    if (addr >= 0x80000000 && addr < 0xA0000000) {
        uint32_t phys = addr & ADDR_MASK_P1;
        if (phys < 0x01000000) return phys;
        if (phys >= DC_VRAM_BASE && phys < DC_VRAM_BASE + DC_VRAM_SIZE) return phys;
        if (phys >= 0x05000000 && phys < 0x05800000) return phys;
        if (phys >= DC_RAM_BASE && phys < DC_RAM_BASE + cpu->ram_size) return phys;
        if (phys >= 0x005F6800 && phys < 0x005FA000) return phys;
        return DC_RAM_BASE + (addr & cpu->ram_mask);
    }

    /* P4 area (0xE0000000-0xFFFFFFFF): on-chip resources */
    if (addr >= 0xE0000000) {
        return 0xFFFFFFFF;
    }

    /* P0/U0 and P3: use TLB if MMU enabled */
    if (cpu && (cpu->mmucr & 1)) {
        for (int i = 0; i < 64; i++) {
            uint32_t entry_addr = cpu->utlb_addr[i];
            if (!(entry_addr & 0x100)) continue;

            uint32_t entry_data = cpu->utlb_data1[i];
            int sz = ((entry_data >> 6) & 2) | ((entry_data >> 4) & 1);
            uint32_t page_mask;
            switch (sz) {
            case 0: page_mask = 0xFFFFFC00; break;
            case 1: page_mask = 0xFFFFF000; break;
            case 2: page_mask = 0xFFFF0000; break;
            case 3: page_mask = 0xFFF00000; break;
            default: page_mask = 0xFFF00000; break;
            }

            uint32_t vpn = entry_addr & page_mask;
            if ((addr & page_mask) == vpn) {
                uint32_t ppn = entry_data & 0x1FFFFC00;
                uint32_t offset = addr & ~page_mask;
                return ppn | offset;
            }
        }
    }

    /* Direct map with heuristics */
    uint32_t raw_phys = addr & ADDR_MASK_P1;
    if (raw_phys < 0x01000000) return raw_phys;
    if (raw_phys >= DC_VRAM_BASE && raw_phys < DC_VRAM_BASE + DC_VRAM_SIZE)
        return raw_phys;
    if (raw_phys >= 0x05000000 && raw_phys < 0x05800000)
        return raw_phys;
    if (raw_phys >= DC_RAM_BASE && raw_phys < DC_RAM_BASE + (cpu ? cpu->ram_size : DC_RAM_SIZE))
        return raw_phys;

    return DC_RAM_BASE + (addr & (cpu ? cpu->ram_mask : DC_RAM_MASK_16MB));
}

#include "mmu-translation.c"
int main(){SH4CPU c={0};c.ram_size=DC_RAM_SIZE_16MB;c.ram_mask=c.ram_size-1;unsigned n=0;
for(unsigned mode=0;mode<2;mode++){c.sr=mode?SR_MD:0;
for(uint64_t addr=0;addr<0x100000000ull;addr+=0x10001ull){
uint32_t old=old_translate(&c,(uint32_t)addr);
for(unsigned access=0;access<3;access++){if(old!=translate_addr_cpu(&c,(uint32_t)addr,(Sh4MmuAccess)access))return 1;n++;}}}
printf("PASS %u MMU-off physical translations identical\n",n);
c.mmucr=1;c.sr=SR_MD;unsigned direct=0;
const uint32_t direct_addresses[]={0x80000000u,0x80400000u,0x84000000u,0x85000000u,0x85ffffffu,0x8c123456u,0x90000000u,0x90800000u,0x9e123456u,0x9f000000u,0x9fffffffu,0xa0000000u,0xa4000000u,0xac123456u,0xb0000000u,0xbfffffffu};
for(unsigned i=0;i<sizeof(direct_addresses)/sizeof(*direct_addresses);i++){
for(unsigned access=0;access<3;access++){
uint32_t pa=0xdeadbeefu;Sh4MmuResult result=sh4_mmu_translate(&c,direct_addresses[i],(Sh4MmuAccess)access,&pa);
uint32_t actual=translate_addr_cpu(&c,direct_addresses[i],(Sh4MmuAccess)access);
if(result!=SH4_MMU_OK||actual!=pa||actual!=(direct_addresses[i]&0x1fffffffu))return 2;direct++;}}
printf("PASS %u actual AT-on P1/P2 translations equal strict MMU API (TA/unmapped/VRAM/mirrors)\n",direct);return 0;}
