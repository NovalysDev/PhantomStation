
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include "mmu-block.c"
uint32_t sh4_reloc,sh4_unresolved_count;static unsigned calls;static uint32_t seen;
bool sh4_bios_syscall(SH4CPU*c){return false;}
bool sh4_stubbed_function(uint32_t a,uint32_t*v){return false;}
/* This fixture tests address mapping with instruction exceptions disabled. */
int sh4_handle_instruction_exception(SH4CPU*c){(void)c;return 0;}
void func_8C010000(SH4CPU*c){calls++;seen=sh4_reloc;}
void func_8C010390(SH4CPU*c){calls++;seen=sh4_reloc;}
void sh4_call_indirect(SH4CPU*);
int main(int argc,char**argv){SH4CPU c={0};c.sr=SR_MD;sh4_reloc=0x55;
c.pc=0x8c010000;sh4_call_indirect(&c);if(calls!=1||seen||sh4_reloc!=0x55)return 1;
c.mmucr=1;c.pc=0xac010000;sh4_call_indirect(&c);if(calls!=2||seen||sh4_reloc!=0x55)return 2;
c.pteh=0x00100007;c.ptel=0x0c010174;sh4_ldtlb(&c);c.pc=0x00100000;sh4_call_indirect(&c);
if(calls!=3||seen!=0x740f0000u||c.pc!=0x00100000u||sh4_reloc!=0x55)return 3;
c.mmucr=(1u<<10)|1;c.pteh=0x00005807;c.ptel=0x0c010164;sh4_ldtlb(&c);c.pc=0x5b90;sh4_call_indirect(&c);
if(calls!=4||seen!=0x73ff5800u||c.pc!=0x5b90u||sh4_reloc!=0x55)return 4;
c.sr=0;c.pteh=7;c.pc=0x00100000;sh4_call_indirect(&c);if(calls!=5||seen!=0x740f0000u)return 5;
puts("PASS generated dispatcher: direct P1/P2 and translated P0/low KData; relocation restored");return 0;}
