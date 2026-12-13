#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "mmu-block.c"
#include "fixture_data.h"

uint32_t sh4_reloc;
uint32_t sh4_unresolved_count;
uint32_t sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
void sh4_rts_completed(SH4CPU *cpu) { (void)cpu; }
uint32_t sh4_sp_loads;
static unsigned checks,selected,unresolved,mapped_aliases;
#define CHECK(expr) do { ++checks; if(!(expr)) {fprintf(stderr,"check %u failed at line %u: %s\n",checks,__LINE__,#expr);return 1;} } while(0)
typedef void (*GuestFunction)(SH4CPU *);
GuestFunction phantom_learned_function(SH4CPU *,uint32_t);
void sh4_call_indirect(SH4CPU *);
void candidate_a(SH4CPU *c){(void)c;selected=1;}
void candidate_b(SH4CPU *c){(void)c;selected=2;}
void candidate_leaf(SH4CPU *c){(void)c;selected=3;}
void candidate_sparse(SH4CPU *c){(void)c;selected=4;}
void candidate_runtime(SH4CPU *c){(void)c;selected=5;}
void candidate_legacy(SH4CPU *c){(void)c;selected=6;}
void func_8C020000(SH4CPU *c){(void)c;abort();}
bool sh4_bios_syscall(SH4CPU *c){(void)c;return false;}
bool sh4_stubbed_function(uint32_t a,uint32_t *r){(void)a;(void)r;return false;}
int sh4_handle_instruction_exception(SH4CPU *c){(void)c;return 0;}
int phantom_original_matches(SH4CPU *c,uint32_t translated,uint32_t live){(void)c;(void)translated;(void)live;return 1;}
void phantom_unresolved(SH4CPU *c){(void)c;++unresolved;}
void phantom_replaced_boot(SH4CPU *c){(void)c;abort();}
void phantom_stack_switched(SH4CPU *c,uint32_t sp,uint32_t ret,int loaded){(void)c;(void)sp;(void)ret;(void)loaded;abort();}

int main(void) {
    SH4CPU cpu={0};cpu.sr=SR_MD;cpu.ram_size=16u<<20;cpu.ram=calloc(1,cpu.ram_size);
    CHECK(cpu.ram);unsigned char *ram=cpu.ram;const uint32_t base=0x8C004000u,off=0x4000;
    memcpy(ram+off,data_a,sizeof(data_a));
    CHECK(phantom_learned_function(&cpu,base)==candidate_a);
    for(unsigned context=0;context<48;++context) {
        for(unsigned j=16;j<64;++j)ram[off+j]=(unsigned char)(context*13+j);
        CHECK(phantom_learned_function(&cpu,base)==candidate_a);
    }
    for(unsigned j=0;j<16;++j) {
        ram[off+j]^=255;
        CHECK(!phantom_learned_function(&cpu,base));
        ram[off+j]^=255;
    }
    memcpy(ram+off,data_b,sizeof(data_b));
    CHECK(phantom_learned_function(&cpu,base)==candidate_b);
    ram[off+12]^=0x80;
    CHECK(!phantom_learned_function(&cpu,base));
    memcpy(ram+off,data_a,sizeof(data_a));
    memcpy(ram+off+0x100,leaf,sizeof(leaf));
    for(unsigned j=6;j<sizeof(leaf);++j)ram[off+0x100+j]^=0xff;
    CHECK(phantom_learned_function(&cpu,base+0x100)==candidate_leaf);
    for(unsigned j=0;j<6;++j) {
        ram[off+0x100+j]^=0xff;CHECK(!phantom_learned_function(&cpu,base+0x100));ram[off+0x100+j]^=0xff;
    }
    memcpy(ram+off+0x200,sparse,sizeof(sparse));
    for(unsigned j=6;j<64;++j)ram[off+0x200+j]^=0xff;
    CHECK(phantom_learned_function(&cpu,base+0x200)==candidate_sparse);
    for(unsigned j=64;j<68;++j) {
        ram[off+0x200+j]^=0xff;CHECK(!phantom_learned_function(&cpu,base+0x200));ram[off+0x200+j]^=0xff;
    }
    memcpy(ram+off+0x300,runtime,sizeof(runtime));
    for(unsigned n=0;n<100;++n) {
        uint32_t pointer=0x8C006000+n*4;
        memcpy(ram+off+0x30c,&pointer,4);
        CHECK(phantom_learned_function(&cpu,base+0x300)==candidate_runtime);
    }
    memcpy(ram+off+0x500,legacy,sizeof(legacy));
    CHECK(phantom_learned_function(&cpu,base+0x500)==candidate_legacy);
    for(unsigned j=0;j<sizeof(legacy);++j) {
        ram[off+0x500+j]^=0xff;CHECK(!phantom_learned_function(&cpu,base+0x500));ram[off+0x500+j]^=0xff;
    }
    CHECK(!phantom_learned_function(NULL,base));cpu.ram=NULL;
    CHECK(!phantom_learned_function(&cpu,base));cpu.ram=ram;
    CHECK(!phantom_learned_function(&cpu,0x8BFFFFFF));
    CHECK(!phantom_learned_function(&cpu,0x8D000000));
    CHECK(!phantom_learned_function(&cpu,base+1));
    cpu.ram_size=off;CHECK(!phantom_learned_function(&cpu,base));
    cpu.ram_size=off+15;CHECK(!phantom_learned_function(&cpu,base));
    cpu.ram_size=off+16;CHECK(phantom_learned_function(&cpu,base)==candidate_a);
    cpu.ram_size=off+0x200+67;CHECK(!phantom_learned_function(&cpu,base+0x200));
    cpu.ram_size=off+0x200+68;CHECK(phantom_learned_function(&cpu,base+0x200)==candidate_sparse);
    cpu.ram_size=16u<<20;

    /* Calls traverse the actual generated dispatcher and actual MMU block.
       The matcher receives the canonical address for physical/P1/P2 aliases
       and for an explicitly installed P0 mapping. No translation is faked. */
    const uint32_t aliases[]={base,base|0x20000000u,base&0x1fffffffu};
    for(unsigned i=0;i<3;++i) {
        cpu.pc=aliases[i];selected=0;sh4_reloc=0x55;sh4_call_indirect(&cpu);
        CHECK(selected==1 && !unresolved && sh4_reloc==0x55);++mapped_aliases;
    }
    cpu.mmucr=1;cpu.pc=base|0x20000000u;selected=0;sh4_call_indirect(&cpu);
    CHECK(selected==1 && !unresolved);++mapped_aliases;
    cpu.pteh=0x00100007;cpu.ptel=0x0c004174;sh4_ldtlb(&cpu);
    cpu.pc=0x00100000;selected=0;sh4_reloc=0x55;sh4_call_indirect(&cpu);
    CHECK(selected==1 && !unresolved && cpu.pc==0x00100000 && sh4_reloc==0x55);++mapped_aliases;
    free(ram);printf("{\"checks\":%u,\"mapped_aliases\":%u}\n",checks,mapped_aliases);return 0;
}
