/* PRIVATE paired tests for generated GuardMemory translation scratch.
 * Linked with the real before/after generated tables and extracted raw MMU.
 * This file never executes guest functions or launches/attaches to a game.
 * Default: correctness cases. --bench [iterations] [--rounds N]: also measure
 * public selectors (defaults: 50000 selections, five alternating rounds).
 */
#include <windows.h>
#include <stdint.h>
#include <stddef.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "recompiler/sh4_cpu.h"

#define PROBES(prefix) \
extern void *prefix##_probe_new(SH4CPU*,uint32_t,uint32_t); \
extern void prefix##_probe_init(void*,SH4CPU*,uint32_t,uint32_t); \
extern int prefix##_probe_read(void*,SH4CPU*,uint32_t,uint32_t,uint32_t,uint32_t*,uint32_t*); \
extern void prefix##_probe_shadow(void*,SH4CPU*); \
extern int prefix##_probe_guard(void*,SH4CPU*); \
extern void prefix##_probe_free(void*); \
extern int prefix##_select(SH4CPU*); \
extern uint64_t prefix##_compared(void)
PROBES(before);
PROBES(after);
extern uint64_t raw_translate_calls;
extern const unsigned char code_data[];
extern const size_t code_size;
extern const uint32_t translated_base;
int (*sh4_mmu_walk_hook)(SH4CPU*,uint32_t,uint32_t*);

enum { RAM_SIZE=16u<<20, RAM_BASE=0x0c000000u, VBASE=0x01400000u };
static unsigned char *ram;
static unsigned completed_cases;
static int diagnostic_cache_disabled;
extern size_t after_memory_size(void);
static const uint32_t masks[4]={0xfffffc00u,0xfffff000u,0xffff0000u,0xfff00000u};

static void failure(const char *function,unsigned line,const char *expression) {
    fprintf(stderr,"FAIL function=%s line=%u expression=%s\n",function,line,expression);
    exit(1);
}
#define CHECK(x) do { if(!(x))failure(__func__,__LINE__,#x); } while(0)
static void pass(const char *name) { completed_cases++;printf("CASE name=%s status=PASS\n",name); }

static void cpu_init(SH4CPU *c) {
    memset(c,0,sizeof *c);
    c->ram=ram;c->ram_size=RAM_SIZE;c->ram_mask=RAM_SIZE-1;
    c->pc=VBASE+0x180u;c->pteh=3;
    c->mmucr=1u|(63u<<10)|(17u<<18);
}
static void mapping(SH4CPU *c,unsigned index,uint32_t va,uint32_t pa,
                    unsigned size,unsigned asid,unsigned pr,int shared) {
    CHECK(index<64&&size<4);
    c->utlb_addr[index]=(va&masks[size])|0x100u|(asid&255u);
    c->utlb_data1[index]=(pa&masks[size]&0x1ffffc00u)|((size&2u)<<6)|((size&1u)<<4)
                         |((pr&3u)<<5)|4u|(shared?2u:0u);
}

enum WalkMode { WALK_NONE,WALK_FIXED,WALK_VARIABLE,WALK_FAIL_FIRST,
                WALK_MOVE_UTLB,WALK_CHANGE_ASID,WALK_CHANGE_SR,WALK_AT_OFF,WALK_CLEAR_SV };
typedef struct {
    enum WalkMode mode;
    uint32_t target_page,physical;
    unsigned calls;
    uint32_t observed_mmucr[8],observed_sr[8],observed_address[8];
} WalkState;
static WalkState *active_walk;
static int test_walk(SH4CPU *c,uint32_t address,uint32_t *physical) {
    WalkState *w=active_walk;CHECK(w);
    unsigned call=w->calls++;
    if(call<8) {
        w->observed_mmucr[call]=c->mmucr;
        w->observed_sr[call]=c->sr;
        w->observed_address[call]=address;
    }
    if((address&~1023u)!=w->target_page)return 0;
    if(w->mode==WALK_NONE)return 0;
    if(w->mode==WALK_FAIL_FIRST&&call==0)return 0;
    if(w->mode==WALK_MOVE_UTLB) {
        c->utlb_data1[0]=(c->utlb_data1[0]&0x3ffu)|0x0c060000u;
    } else if(w->mode==WALK_CHANGE_ASID) c->pteh=(c->pteh&~255u)|4u;
    else if(w->mode==WALK_CHANGE_SR)c->sr&=~(uint32_t)SR_MD;
    else if(w->mode==WALK_AT_OFF)c->mmucr&=~1u;
    else if(w->mode==WALK_CLEAR_SV)c->mmucr&=~0x100u;
    uint32_t page=w->physical;
    if(w->mode==WALK_VARIABLE)page+=(call&1u)*0x10000u;
    *physical=page|(address&1023u);
    return 1;
}

typedef struct {
    void *before,*after;
    SH4CPU *cpu,real_snapshot;
    uint32_t translated,live;
    int shadow_valid;
    uint64_t raw_before,raw_after;
    WalkState walk_before,walk_after;
} Pair;

static void pair_check_shadow(Pair *p) {
    CHECK(!memcmp(p->cpu,&p->real_snapshot,sizeof p->real_snapshot));
    if(p->shadow_valid) {
        SH4CPU a,b;
        before_probe_shadow(p->before,&a);after_probe_shadow(p->after,&b);
        CHECK(!memcmp(&a,&b,sizeof a));
    }
    CHECK(!memcmp(&p->walk_before,&p->walk_after,sizeof p->walk_before));
}
static Pair pair_new(SH4CPU *c,uint32_t translated,uint32_t live) {
    Pair p;memset(&p,0,sizeof p);
    p.cpu=c;p.real_snapshot=*c;p.translated=translated;p.live=live;
    p.shadow_valid=!!(c->mmucr&1u);
    p.before=before_probe_new(c,translated,live);
    p.after=after_probe_new(c,translated,live);
    CHECK(p.before&&p.after);pair_check_shadow(&p);
    return p;
}
static void pair_reinit(Pair *p) {
    p->real_snapshot=*p->cpu;p->shadow_valid=!!(p->cpu->mmucr&1u);
    before_probe_init(p->before,p->cpu,p->translated,p->live);
    after_probe_init(p->after,p->cpu,p->translated,p->live);
    memset(&p->walk_before,0,sizeof p->walk_before);
    memset(&p->walk_after,0,sizeof p->walk_after);
    pair_check_shadow(p);
}
static void pair_free(Pair *p) {
    before_probe_free(p->before);after_probe_free(p->after);
    p->before=p->after=NULL;
}
static void pair_walker(Pair *p,enum WalkMode mode,uint32_t target,uint32_t physical) {
    memset(&p->walk_before,0,sizeof p->walk_before);
    p->walk_before.mode=mode;p->walk_before.target_page=target&~1023u;
    p->walk_before.physical=physical;
    p->walk_after=p->walk_before;
    sh4_mmu_walk_hook=mode==WALK_NONE?NULL:test_walk;
}
static int pair_read(Pair *p,uint32_t sample_ram,uint32_t cursor,uint32_t total,
                     uint32_t *length,uint32_t *offset) {
    uint32_t al=0xdeadbeefu,bl=al,ao=al,bo=al;
    uint64_t start=raw_translate_calls;
    active_walk=&p->walk_before;
    int a=before_probe_read(p->before,p->cpu,sample_ram,cursor,total,&al,&ao);
    p->raw_before+=raw_translate_calls-start;
    CHECK(!memcmp(p->cpu,&p->real_snapshot,sizeof p->real_snapshot));
    start=raw_translate_calls;active_walk=&p->walk_after;
    int b=after_probe_read(p->after,p->cpu,sample_ram,cursor,total,&bl,&bo);
    p->raw_after+=raw_translate_calls-start;
    CHECK(!!a==!!b);
    if(a) { CHECK(al==bl&&ao==bo);if(length)*length=al;if(offset)*offset=ao; }
    pair_check_shadow(p);
    return !!a;
}
static void expect_read(Pair *p,uint32_t va,uint32_t requested,int expected,
                        uint32_t expected_offset,uint32_t expected_length) {
    uint32_t sample=p->translated-0x8c000000u+(va-p->cpu->pc),length=0,offset=0;
    int ok=pair_read(p,sample,0,requested,&length,&offset);
    CHECK(ok==expected);
    if(ok)CHECK(offset==expected_offset&&length==expected_length);
}
static int pair_guard(Pair *p) {
    uint64_t bc=before_compared(),ac=after_compared(),start=raw_translate_calls;
    active_walk=&p->walk_before;int a=before_probe_guard(p->before,p->cpu);
    p->raw_before+=raw_translate_calls-start;
    CHECK(!memcmp(p->cpu,&p->real_snapshot,sizeof p->real_snapshot));
    start=raw_translate_calls;active_walk=&p->walk_after;
    int b=after_probe_guard(p->after,p->cpu);p->raw_after+=raw_translate_calls-start;
    CHECK(!!a==!!b);CHECK(before_compared()-bc==after_compared()-ac);
    pair_check_shadow(p);return !!a;
}
static int select_pair(SH4CPU *c) {
    SH4CPU snapshot=*c;
    uint64_t bc=before_compared(),ac=after_compared();
    int a=before_select(c);CHECK(!memcmp(c,&snapshot,sizeof snapshot));
    int b=after_select(c);CHECK(!memcmp(c,&snapshot,sizeof snapshot));
    CHECK(!!a==!!b);CHECK(before_compared()-bc==after_compared()-ac);
    return !!a;
}

static void test_page_sizes_and_urc(void) {
    sh4_mmu_walk_hook=NULL;
    for(unsigned size=0;size<4;size++) {
        SH4CPU c;cpu_init(&c);c.pc=VBASE;
        mapping(&c,0,VBASE,0x0c200000u,size,3,3,0);
        Pair p=pair_new(&c,translated_base,translated_base);
        expect_read(&p,VBASE+0x2a5u,100,1,0x2002a5u,100);
        expect_read(&p,VBASE+0x31fu,400,1,0x20031fu,225);
        CHECK(p.raw_before==2&&p.raw_after==(diagnostic_cache_disabled?2:1));
        expect_read(&p,VBASE+1023u,2,1,0x2003ffu,1);
        if(size)expect_read(&p,VBASE+1024u,2,1,0x200400u,2);
        else expect_read(&p,VBASE+1024u,2,0,0,0);
        pair_free(&p);
    }
    /* A hit whose next URC equals URB must take the same skip-to-zero. */
    SH4CPU c;cpu_init(&c);c.pc=VBASE;c.mmucr=1u|(15u<<10)|(17u<<18);
    mapping(&c,0,VBASE,0x0c020000u,0,3,3,0);
    Pair p=pair_new(&c,translated_base,translated_base);
    for(unsigned i=0;i<70;i++)expect_read(&p,VBASE+i,1,1,0x20000u+i,1);
    CHECK(p.raw_before==70&&p.raw_after==(diagnostic_cache_disabled?70:1));pair_free(&p);
    pass("four_page_sizes_offsets_and_exact_shadow_urc");
}

static void test_bypasses_and_aliases(void) {
    SH4CPU c;cpu_init(&c);c.sr=SR_MD;
    mapping(&c,0,0x01400000u,0x0c020000u,0,3,3,0);
    mapping(&c,1,0xc1400000u,0x0c030000u,0,3,3,0);
    Pair p=pair_new(&c,translated_base,translated_base);
    expect_read(&p,0x01400180u,8,1,0x20180u,8);
    expect_read(&p,0xc1400180u,8,1,0x30180u,8);
    expect_read(&p,0x01400190u,8,1,0x20190u,8);
    CHECK(p.raw_after==3); /* distinct full tags collide in the same slot */
    expect_read(&p,0xc1400190u,8,1,0x30190u,8);
    expect_read(&p,0xc1400198u,8,1,0x30198u,8);
    CHECK(p.raw_before==5&&p.raw_after==(diagnostic_cache_disabled?5:4));
    pair_free(&p);
    p=pair_new(&c,translated_base,translated_base);
    expect_read(&p,0x8c020005u,8,1,0x20005u,8);
    expect_read(&p,0x8c020015u,8,1,0x20015u,8);
    expect_read(&p,0xac020005u,8,1,0x20005u,8);
    expect_read(&p,0xac020015u,8,1,0x20015u,8);
    CHECK(p.raw_before==4&&p.raw_after==(diagnostic_cache_disabled?4:2));pair_free(&p);
    c.sr=0;p=pair_new(&c,translated_base,translated_base);
    expect_read(&p,0x8c020000u,4,0,0,0);expect_read(&p,0x8c020000u,4,0,0,0);
    expect_read(&p,0xe0000000u,4,0,0,0);
    CHECK(p.raw_before==3&&p.raw_after==(diagnostic_cache_disabled?3:3));pair_free(&p);
    cpu_init(&c);c.mmucr=0;
    p=pair_new(&c,translated_base,translated_base);
    expect_read(&p,c.pc+5,8,1,(translated_base&0x1fffffffu)-RAM_BASE+5u,8);
    expect_read(&p,c.pc+15,8,1,(translated_base&0x1fffffffu)-RAM_BASE+15u,8);
    CHECK(!p.raw_before&&!p.raw_after);pair_free(&p);
    pass("p0_p3_full_tags_p1_p2_and_at_off");
}

static void test_slots_collisions_and_wrap(void) {
    SH4CPU c;cpu_init(&c);c.pc=0;
    mapping(&c,0,0,0x0c020000u,0,3,3,0);
    mapping(&c,1,31u*1024u,0x0c030000u,0,3,3,0);
    mapping(&c,2,32u*1024u,0x0c040000u,0,3,3,0);
    Pair p=pair_new(&c,translated_base,translated_base);
    expect_read(&p,1,1,1,0x20001u,1);expect_read(&p,5,1,1,0x20005u,1);
    expect_read(&p,31u*1024u+1023u,8,1,0x303ffu,1);
    expect_read(&p,32u*1024u+7u,1,1,0x40007u,1);
    expect_read(&p,9,1,1,0x20009u,1);
    expect_read(&p,31u*1024u+8u,1,1,0x30008u,1);
    CHECK(p.raw_before==6&&p.raw_after==(diagnostic_cache_disabled?6:4));
    /* Arithmetic in the sample/cursor expression intentionally wraps uint32. */
    uint32_t cursor=0xfffffff0u,va=17,length=0,offset=0;
    uint32_t sample=translated_base-0x8c000000u+(va-c.pc)-cursor;
    CHECK(pair_read(&p,sample,cursor,0xffffffffu,&length,&offset));
    CHECK(length==15&&offset==0x20011u);
    expect_read(&p,0xfffffff0u,16,0,0,0);
    expect_read(&p,0,1,1,0x20000u,1);pair_free(&p);
    cpu_init(&c);c.pc=0x01000000u;
    for(unsigned i=0;i<33;i++)mapping(&c,i,c.pc+i*1024u,0x0c020000u+i*2048u,0,3,3,0);
    p=pair_new(&c,translated_base,translated_base);
    for(unsigned i=0;i<32;i++)expect_read(&p,c.pc+i*1024u+3,1,1,0x20000u+i*2048u+3,1);
    for(unsigned i=32;i-->0;)expect_read(&p,c.pc+i*1024u+7,1,1,0x20000u+i*2048u+7,1);
    CHECK(p.raw_before==64&&p.raw_after==(diagnostic_cache_disabled?64:32));
    expect_read(&p,c.pc+32u*1024u,1,1,0x30000u,1);
    expect_read(&p,c.pc,1,1,0x20000u,1);
    expect_read(&p,c.pc+31u*1024u,1,1,0x2f800u,1);
    CHECK(p.raw_before==67&&p.raw_after==(diagnostic_cache_disabled?67:34));pair_free(&p);
    pass("page_zero_slot31_all32_slots_collisions_and_uint32_wrap");
}

static void expect_twice_rejected(SH4CPU *c) {
    Pair p=pair_new(c,translated_base,translated_base);
    expect_read(&p,VBASE,8,0,0,0);expect_read(&p,VBASE+4,8,0,0,0);
    CHECK(p.raw_before==2&&p.raw_after==(diagnostic_cache_disabled?2:2));pair_free(&p);
}
static void test_failures_and_ram_bounds(void) {
    SH4CPU c;cpu_init(&c);expect_twice_rejected(&c); /* miss */
    mapping(&c,0,VBASE,0x0c020000u,0,4,3,0);expect_twice_rejected(&c); /* ASID */
    mapping(&c,0,VBASE,0x0c020000u,0,3,1,0);expect_twice_rejected(&c); /* PR */
    mapping(&c,0,VBASE,0x0c020000u,0,3,3,0);
    mapping(&c,1,VBASE,0x0c030000u,0,3,3,0);expect_twice_rejected(&c); /* multi-hit */
    c.utlb_addr[0]=c.utlb_addr[1]=0;expect_twice_rejected(&c); /* V clear */
    mapping(&c,0,VBASE,0x0b000000u,0,3,3,0);
    Pair p=pair_new(&c,translated_base,translated_base);
    expect_read(&p,VBASE,4,0,0,0);expect_read(&p,VBASE+4,4,0,0,0);
    CHECK(p.raw_before==2&&p.raw_after==(diagnostic_cache_disabled?2:1)); /* cached raw OK still checks RAM */
    pair_free(&p);
    mapping(&c,0,VBASE,0x0c020000u,0,3,3,0);c.ram_size=0x203f8u;
    p=pair_new(&c,translated_base,translated_base);
    expect_read(&p,VBASE+0x3f0u,8,1,0x203f0u,8);
    expect_read(&p,VBASE+0x3f0u,9,0,0,0);
    expect_read(&p,VBASE+0x3f8u,1,0,0,0);pair_free(&p);
    pass("raw_failures_not_cached_and_ram_bounds_checked_on_hits");
}

static void test_walker_results_and_failures(void) {
    SH4CPU c;cpu_init(&c);c.pc=VBASE;
    Pair p=pair_new(&c,translated_base,translated_base);
    pair_walker(&p,WALK_VARIABLE,VBASE,0x0c040000u);
    expect_read(&p,VBASE+3,8,1,0x40003u,8);
    expect_read(&p,VBASE+5,8,1,0x50005u,8);
    expect_read(&p,VBASE+7,8,1,0x40007u,8);
    CHECK(p.walk_before.calls==3&&p.raw_before==3&&p.raw_after==3);
    pair_free(&p);
    p=pair_new(&c,translated_base,translated_base);
    pair_walker(&p,WALK_FAIL_FIRST,VBASE,0x0c040000u);
    expect_read(&p,VBASE+1,8,0,0,0);
    expect_read(&p,VBASE+1,8,1,0x40001u,8);
    CHECK(p.walk_before.calls==2&&p.raw_before==2&&p.raw_after==2);
    pair_free(&p);sh4_mmu_walk_hook=NULL;
    pass("walker_result_changes_and_fail_then_success_are_never_cached");
}

static void test_walker_flushes_all_old_raw_pages(void) {
    const enum WalkMode modes[]={WALK_MOVE_UTLB,WALK_CHANGE_ASID,WALK_CHANGE_SR,WALK_AT_OFF,WALK_CLEAR_SV};
    const uint32_t a=VBASE,b=VBASE+1024u;
    for(size_t n=0;n<sizeof modes/sizeof modes[0];n++) {
        SH4CPU c;cpu_init(&c);c.pc=a;
        mapping(&c,0,a,0x0c020000u,0,3,3,0);
        if(modes[n]==WALK_CHANGE_ASID)mapping(&c,1,a,0x0c060000u,0,4,3,0);
        if(modes[n]==WALK_CHANGE_SR) {
            c.sr=SR_MD;mapping(&c,0,a,0x0c020000u,0,3,1,0);
        }
        if(modes[n]==WALK_CLEAR_SV) {
            c.sr=SR_MD;c.mmucr|=0x100u;mapping(&c,0,a,0x0c020000u,0,4,3,0);
        }
        Pair p=pair_new(&c,translated_base,translated_base);
        pair_walker(&p,modes[n],b,0x0c050000u);
        expect_read(&p,a+5,8,1,0x20005u,8);
        expect_read(&p,a+7,8,1,0x20007u,8); /* warm hit, URC seen by walker must match */
        expect_read(&p,b+9,8,1,0x50009u,8);
        if(modes[n]==WALK_MOVE_UTLB||modes[n]==WALK_CHANGE_ASID)
            expect_read(&p,a+11,8,1,0x6000bu,8);
        else expect_read(&p,a+11,8,0,0,0);
        CHECK(p.raw_before==4&&p.raw_after==(diagnostic_cache_disabled?4:3));
        if(modes[n]==WALK_AT_OFF) {
            /* AT was on at init. The walker switched the shadow off; raw
             * aliases cached afterwards must not advance URC on a hit. */
            expect_read(&p,0x0c020000u,8,1,0x20000u,8);
            expect_read(&p,0x0c020005u,8,1,0x20005u,8);
            CHECK(p.raw_before==6&&p.raw_after==(diagnostic_cache_disabled?6:4));
        }
        pair_free(&p);
    }
    sh4_mmu_walk_hook=NULL;
    pass("walker_flush_utlb_asid_sr_at_sv_and_exact_urc_observation");
}

static void test_reinit_same_probe_new_context(void) {
    SH4CPU c;cpu_init(&c);c.pc=VBASE;
    mapping(&c,0,VBASE,0x0c020000u,0,3,3,0);
    mapping(&c,1,VBASE,0x0c060000u,0,4,3,0);
    Pair p=pair_new(&c,translated_base,translated_base);
    expect_read(&p,VBASE+1,8,1,0x20001u,8);
    expect_read(&p,VBASE+3,8,1,0x20003u,8);
    c.pteh=4;pair_reinit(&p);
    expect_read(&p,VBASE+5,8,1,0x60005u,8);
    c.utlb_data1[1]=(c.utlb_data1[1]&0x3ffu)|0x0c070000u;pair_reinit(&p);
    expect_read(&p,VBASE+7,8,1,0x70007u,8);
    c.utlb_addr[1]=0;pair_reinit(&p);
    expect_read(&p,VBASE+9,8,0,0,0);
    pair_free(&p);pass("probe_init_invalidates_previous_asid_utlb_and_failures");
}

static uint32_t program_offset(const SH4CPU *c,size_t index) {
    uint32_t address=c->pc+(uint32_t)index,page=(address-VBASE)>>10;
    CHECK(page<4);return 0x20000u+page*0x10000u+(address&1023u);
}
static void program_cpu(SH4CPU *c) {
    cpu_init(c);CHECK(code_size==1028&&translated_base==0x8c010000u);
    for(unsigned i=0;i<4;i++)mapping(c,i,VBASE+i*1024u,0x0c020000u+i*0x10000u,0,3,3,0);
    for(size_t i=0;i<code_size;i++)c->ram[program_offset(c,i)]=code_data[i];
}
static void test_complete_guard_bytes_and_new_invocations(void) {
    SH4CPU c;program_cpu(&c);sh4_mmu_walk_hook=NULL;
    Pair p=pair_new(&c,translated_base,translated_base);
    CHECK(pair_guard(&p));CHECK(pair_guard(&p));CHECK(select_pair(&c));CHECK(select_pair(&c));
    uint64_t before_calls=p.raw_before,after_calls=p.raw_after;
    CHECK((diagnostic_cache_disabled?before_calls==after_calls:before_calls>after_calls)&&after_calls>0);
    for(size_t i=0;i<code_size;i++) {
        uint32_t offset=program_offset(&c,i);c.ram[offset]^=1u;
        CHECK(!pair_guard(&p)); /* same live cache, every byte still compared */
        CHECK(!select_pair(&c)); /* public selector must start a fresh snapshot */
        c.ram[offset]^=1u;
    }
    CHECK(pair_guard(&p));CHECK(select_pair(&c));pair_free(&p);
    printf("METRIC phase=correctness code_bytes_mutated=%zu warm_raw_before=%" PRIu64 " warm_raw_after=%" PRIu64 "\n",
           code_size,before_calls,after_calls);
    pass("warm_complete_proofs_and_public_selectors_recheck_every_code_byte");
}

static void test_complete_guard_context_reset(void) {
    SH4CPU c;program_cpu(&c);SH4CPU original=c;
    Pair p=pair_new(&c,translated_base,translated_base);CHECK(pair_guard(&p));
    c.pteh=4;pair_reinit(&p);CHECK(!pair_guard(&p));CHECK(!select_pair(&c));
    c=original;mapping(&c,0,VBASE,0x0c080000u,0,3,3,0);pair_reinit(&p);
    CHECK(!pair_guard(&p));CHECK(!select_pair(&c));
    c=original;c.utlb_addr[1]=0;pair_reinit(&p);CHECK(!pair_guard(&p));CHECK(!select_pair(&c));
    c=original;c.mmucr=0;pair_reinit(&p);CHECK(!pair_guard(&p));CHECK(!select_pair(&c));
    c=original;c.sr=SR_MD;
    for(unsigned i=0;i<4;i++)c.utlb_data1[i]&=~0x40u; /* PR 1: supervisor only */
    pair_reinit(&p);CHECK(pair_guard(&p));CHECK(select_pair(&c));
    c.sr=0;pair_reinit(&p);CHECK(!pair_guard(&p));CHECK(!select_pair(&c));
    c=original;pair_reinit(&p);CHECK(pair_guard(&p));CHECK(select_pair(&c));
    pair_free(&p);pass("complete_guard_reinit_and_fresh_selectors_follow_asid_utlb_sr_at_changes");
}

typedef struct { double milliseconds;uint64_t raw,compared; } Measurement;
static Measurement benchmark_phase(SH4CPU *c,int after,unsigned iterations) {
    Measurement m;SH4CPU snapshot=*c;
    uint64_t raw_start=raw_translate_calls,compared_start=after?after_compared():before_compared();
    LARGE_INTEGER start,end,frequency;QueryPerformanceFrequency(&frequency);QueryPerformanceCounter(&start);
    unsigned selected=0;
    for(unsigned i=0;i<iterations;i++)selected+=(unsigned)!!(after?after_select(c):before_select(c));
    QueryPerformanceCounter(&end);CHECK(selected==iterations);CHECK(!memcmp(c,&snapshot,sizeof snapshot));
    m.milliseconds=1000.0*(double)(end.QuadPart-start.QuadPart)/(double)frequency.QuadPart;
    m.raw=raw_translate_calls-raw_start;
    m.compared=(after?after_compared():before_compared())-compared_start;
    return m;
}
static int compare_double(const void *a,const void *b) {
    double x=*(const double*)a,y=*(const double*)b;return (x>y)-(x<y);
}
static void benchmark(unsigned iterations,unsigned rounds) {
    CHECK(iterations&&rounds&&rounds<=9);
    SH4CPU c;program_cpu(&c);sh4_mmu_walk_hook=NULL;
    double before_times[9],after_times[9];
    (void)benchmark_phase(&c,0,100);(void)benchmark_phase(&c,1,100);
    for(unsigned round=0;round<rounds;round++) {
        Measurement results[2];
        for(unsigned order=0;order<2;order++) {
            unsigned which=(round&1u)?1u-order:order;
            results[which]=benchmark_phase(&c,(int)which,iterations);
            printf("METRIC phase=bench round=%u order=%u version=%s iterations=%u ms=%.6f raw_calls=%" PRIu64 " compared_bytes=%" PRIu64 "\n",
                round,order,which?"after":"before",iterations,results[which].milliseconds,results[which].raw,results[which].compared);
        }
        CHECK(results[0].compared==results[1].compared);
        CHECK(results[0].compared>0&&results[0].raw>0&&results[1].raw>0);
        CHECK(results[1].raw<results[0].raw);
        before_times[round]=results[0].milliseconds;after_times[round]=results[1].milliseconds;
    }
    qsort(before_times,rounds,sizeof(double),compare_double);qsort(after_times,rounds,sizeof(double),compare_double);
    double before=before_times[rounds/2],after=after_times[rounds/2];
    if(!(rounds&1u)) { before=(before+before_times[rounds/2-1])*0.5;after=(after+after_times[rounds/2-1])*0.5; }
    printf("METRIC phase=bench_summary rounds=%u iterations=%u before_median_ms=%.6f after_median_ms=%.6f speedup=%.6f compared_bytes_equal=1 real_cpu_unchanged=1\n",
           rounds,iterations,before,after,before/after);
}

int main(int argc,char **argv) {
    diagnostic_cache_disabled=getenv("PHANTOM_GUARD_LOCAL_PAGES_DISABLE")!=NULL;
    int run_benchmark=0;unsigned iterations=50000,rounds=5;
    for(int i=1;i<argc;i++) {
        if(!strcmp(argv[i],"--bench")) {
            run_benchmark=1;
            if(i+1<argc&&argv[i+1][0]>='0'&&argv[i+1][0]<='9')iterations=(unsigned)strtoul(argv[++i],NULL,10);
        } else if(!strcmp(argv[i],"--rounds")&&i+1<argc)rounds=(unsigned)strtoul(argv[++i],NULL,10);
        else { fprintf(stderr,"usage: %s [--bench [iterations]] [--rounds 1..9]\n",argv[0]);return 2; }
    }
    CHECK(iterations&&rounds&&rounds<=9);
    ram=(unsigned char*)calloc(1,RAM_SIZE);CHECK(ram);
    test_page_sizes_and_urc();test_bypasses_and_aliases();test_slots_collisions_and_wrap();
    test_failures_and_ram_bounds();test_walker_results_and_failures();
    test_walker_flushes_all_old_raw_pages();test_reinit_same_probe_new_context();
    test_complete_guard_bytes_and_new_invocations();test_complete_guard_context_reset();
    printf("DIAGNOSTIC disabled=%d guard_memory_bytes=%zu\n",diagnostic_cache_disabled,after_memory_size());
    printf("RESULT status=PASS cases=%u cpu_snapshot_bytes=%zu code_bytes=%zu\n",completed_cases,sizeof(SH4CPU),code_size);
    if(run_benchmark)benchmark(iterations,rounds);
    sh4_mmu_walk_hook=NULL;active_walk=NULL;free(ram);return 0;
}
