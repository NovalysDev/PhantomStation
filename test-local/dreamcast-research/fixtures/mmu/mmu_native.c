#include "recompiler/sh4_cpu.h"
#include "recompiler/sh4_checkpoint.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mmu-block.c"

static unsigned checks;
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"FAIL %u line %d: %s\n",checks,__LINE__,#x); return 1; } checks++; } while(0)

static void init(SH4CPU *c) {
    memset(c,0,sizeof(*c));c->sr=SR_MD;c->mmucr=1;c->pteh=7;
}
static void map(SH4CPU *c,unsigned index,uint32_t va,uint32_t pa,unsigned size,unsigned pr,int dirty,int shared,unsigned asid) {
    c->pteh=(va&0xfffffc00u)|asid;
    c->ptel=pa|0x100u|((size&2u)<<6)|((size&1u)<<4)|(pr<<5)|(dirty?4u:0u)|(shared?2u:0u);
    c->mmucr=(c->mmucr&~0xfc00u)|(index<<10);
    sh4_ldtlb(c);
}

int main(int argc,char **argv) {
    SH4CPU c;init(&c);uint32_t pa=0xdeadbeefu,v=0xffffffffu;
    if(argc>1){
        int mode=atoi(argv[1]);
        if(mode==1){sh4_code_address(&c,0x5800,&pa);return 99;}
        if(mode==2){c.sr=0;sh4_ldtlb(&c);return 99;}
        if(mode==3){c.sr=0;mmu_register(&c,0xff000000u,0,&v);return 99;}
        return 98;
    }
    const uint32_t regs[]={0xff000000u,0xff000004u,0xff000008u,0xff00000cu,0xff000034u,0xff000024u};
    const uint32_t masks[]={0xfffffcffu,0x1ffffdffu,0xffffffffu,0xffffffffu,0xfu,0xfffu};
    c.mmucr=0;
    for(unsigned i=0;i<6;i++){
        v=0xffffffffu;CHECK(mmu_register(&c,regs[i],1,&v));
        v=0;CHECK(mmu_register(&c,regs[i],0,&v));CHECK(v==masks[i]);
        v=0;CHECK(mmu_register(&c,regs[i]-0xe0000000u,0,&v));CHECK(v==masks[i]);
        v=0;CHECK(mmu_register(&c,regs[i]-0x60000000u,0,&v));CHECK(v==masks[i]);
        v=0;CHECK(mmu_register(&c,regs[i]-0x40000000u,0,&v));CHECK(v==masks[i]);
    }
    const uint32_t bad_aliases[]={0x3f000000u,0x5f000000u,0x7f000000u,0xdf000000u,0xff000001u};
    for(unsigned i=0;i<5;i++){uint32_t old=c.pteh;CHECK(!mmu_register(&c,bad_aliases[i],1,&v));CHECK(c.pteh==old);}
    c.mmucr=1;CHECK(!mmu_register(&c,0x1f000000u,1,&v));
    init(&c);map(&c,0,0x400000u,0x0c000000u,1,3,1,0,7);
    v=0xffffffffu;CHECK(mmu_register(&c,0xff000010u,1,&v));CHECK(c.mmucr==0xfcfcff01u);
    CHECK(!(c.utlb_addr[0]&0x100u));CHECK(!(c.utlb_data1[0]&0x100u));
    init(&c);map(&c,0,0x400000u,0x0c000000u,1,3,0,0,7);
    mmu_utlb_addr_write(&c,0xf6000000u,0x00400307u);CHECK(c.utlb_data1[0]&4u);
    mmu_utlb_data_write(&c,0,c.utlb_data1[0]&~0x104u);CHECK(!(c.utlb_addr[0]&0x300u));
    mmu_utlb_data_write(&c,0,0x0c000174u);CHECK((c.utlb_addr[0]&0x300u)==0x300u);
    mmu_utlb_addr_write(&c,0xf6000080u,0x00400000u);CHECK(!(c.utlb_addr[0]&0x300u));CHECK(!(c.utlb_data1[0]&0x104u));
    mmu_utlb_addr_write(&c,0xf6000080u,0x00800300u);CHECK(!(c.utlb_addr[0]&0x300u));

    init(&c);map(&c,63,0x400000u,0x0c000000u,1,3,1,0,7);
    CHECK(c.utlb_addr[63]==0x00400307u);CHECK(c.utlb_data1[63]==0x0c000174u);CHECK(((c.mmucr>>10)&63u)==63u);
    CHECK(sh4_mmu_translate(&c,0x400fffu,SH4_MMU_READ,&pa)==SH4_MMU_OK);CHECK(pa==0x0c000fffu);
    CHECK(((c.mmucr>>10)&63u)==0u);
    c.mmucr=1|(3u<<18)|(2u<<10);CHECK(sh4_mmu_translate(&c,0x400000u,SH4_MMU_READ,&pa)==SH4_MMU_OK);CHECK(((c.mmucr>>10)&63u)==0u);

    const uint32_t lengths[]={1024u,4096u,65536u,1048576u};
    for(unsigned sz=0;sz<4;sz++){
        init(&c);map(&c,0,0x10000000u,0x0c0ffC00u,sz,3,1,0,7);
        uint32_t mask=~(lengths[sz]-1u);
        for(unsigned k=0;k<3;k++){
            uint32_t offset=k==0?0:k==1?lengths[sz]/2:lengths[sz]-1;
            CHECK(sh4_mmu_translate(&c,0x10000000u+offset,SH4_MMU_READ,&pa)==SH4_MMU_OK);
            CHECK(pa==((0x0c0ffc00u&mask)|offset));
        }
        pa=0xdeadbeefu;CHECK(sh4_mmu_translate(&c,0x10000000u+lengths[sz],SH4_MMU_READ,&pa)==SH4_MMU_MISS);CHECK(pa==0xdeadbeefu);
    }
    init(&c);map(&c,0,0x5800u,0x0c010000u,0,3,1,0,7);c.pteh=8;
    CHECK(sh4_mmu_translate(&c,0x5b90u,SH4_MMU_INSTRUCTION,&pa)==SH4_MMU_MISS);
    c.mmucr|=0x100u;CHECK(sh4_mmu_translate(&c,0x5b90u,SH4_MMU_INSTRUCTION,&pa)==SH4_MMU_OK);CHECK(pa==0x0c010390u);
    c.sr=0;CHECK(sh4_mmu_translate(&c,0x5b90u,SH4_MMU_INSTRUCTION,&pa)==SH4_MMU_MISS);
    c.utlb_data1[0]|=2u;CHECK(sh4_mmu_translate(&c,0x5b90u,SH4_MMU_INSTRUCTION,&pa)==SH4_MMU_OK);

    for(unsigned user=0;user<2;user++)for(unsigned pr=0;pr<4;pr++)for(unsigned access=0;access<3;access++){
        init(&c);map(&c,0,0x400000u,0x0c000000u,1,pr,1,0,7);if(user)c.sr=0;
        Sh4MmuResult expect=(user&&!(pr&2u))||(access==SH4_MMU_WRITE&&!(pr&1u))?SH4_MMU_PROTECTION:SH4_MMU_OK;
        pa=0xdeadbeefu;CHECK(sh4_mmu_translate(&c,0x400345u,(Sh4MmuAccess)access,&pa)==expect);
        CHECK(pa==(expect==SH4_MMU_OK?0x0c000345u:0xdeadbeefu));
    }
    init(&c);map(&c,0,0x400000u,0x0c000000u,1,3,0,0,7);
    CHECK(sh4_mmu_translate(&c,0x400345u,SH4_MMU_WRITE,&pa)==SH4_MMU_FIRST_WRITE);
    CHECK(sh4_mmu_translate(&c,0x400345u,SH4_MMU_READ,&pa)==SH4_MMU_OK);
    CHECK(sh4_mmu_translate(&c,0x400345u,SH4_MMU_INSTRUCTION,&pa)==SH4_MMU_OK);
    c.utlb_addr[0]&=~0x100u;CHECK(sh4_mmu_translate(&c,0x400345u,SH4_MMU_READ,&pa)==SH4_MMU_MISS);

    init(&c);map(&c,0,0x400000u,0x0c000000u,1,3,1,0,7);map(&c,1,0x400000u,0x0c100000u,1,3,1,0,7);
    pa=0xdeadbeefu;CHECK(sh4_mmu_translate(&c,0x400345u,SH4_MMU_READ,&pa)==SH4_MMU_MULTIPLE_HIT);CHECK(pa==0xdeadbeefu);
    init(&c);CHECK(sh4_mmu_translate(&c,0x8c012345u,SH4_MMU_READ,&pa)==SH4_MMU_OK);CHECK(pa==0x0c012345u);
    CHECK(sh4_mmu_translate(&c,0xac012345u,SH4_MMU_READ,&pa)==SH4_MMU_OK);CHECK(pa==0x0c012345u);
    CHECK(sh4_mmu_translate(&c,0xff000000u,SH4_MMU_INSTRUCTION,&pa)==SH4_MMU_BAD_ADDRESS);
    c.sr=0;CHECK(sh4_mmu_translate(&c,0x8c012345u,SH4_MMU_READ,&pa)==SH4_MMU_BAD_ADDRESS);
    CHECK(sh4_mmu_translate(&c,0xac012345u,SH4_MMU_WRITE,&pa)==SH4_MMU_BAD_ADDRESS);
    c.mmucr=0;CHECK(sh4_mmu_translate(&c,0x12345u,SH4_MMU_READ,&pa)==SH4_MMU_OK);CHECK(pa==0x12345u);
    CHECK(sh4_mmu_translate(&c,0x8c012345u,SH4_MMU_READ,&pa)==SH4_MMU_OK);CHECK(pa==0x0c012345u);
    init(&c);map(&c,0,0xc0001000u,0x0c123000u,1,3,1,0,7);
    CHECK(sh4_mmu_translate(&c,0xc0001345u,SH4_MMU_READ,&pa)==SH4_MMU_OK);CHECK(pa==0x0c123345u);

    /* Real checkpoint source serializes every new register and restores them. */
    init(&c);c.ram_size=DC_RAM_SIZE_16MB;c.ram_mask=c.ram_size-1;
    c.ram=calloc(1,c.ram_size);c.vram=calloc(1,DC_VRAM_SIZE);c.aica_ram=calloc(1,DC_AICA_SIZE);
    c.pteh=0x12340007;c.ptel=0x0c010174;c.ttb=0x8c012000;c.tea=0x5800;c.ptea=0xb;c.expevt=0x40;
    size_t size=sh4_checkpoint_size(&c);void *wire=malloc(size);CHECK(wire!=NULL);CHECK(sh4_checkpoint_capture(&c,wire,size));
    c.pteh=c.ptel=c.ttb=c.tea=c.ptea=c.expevt=0;
    CHECK(sh4_checkpoint_restore(&c,wire,size));CHECK(c.pteh==0x12340007);CHECK(c.ptel==0x0c010174);CHECK(c.ttb==0x8c012000);CHECK(c.tea==0x5800);CHECK(c.ptea==0xb);CHECK(c.expevt==0x40);
    free(wire);free(c.ram);free(c.vram);free(c.aica_ram);
    printf("PASS %u native MMU/checkpoint checks\n",checks);return 0;
}
