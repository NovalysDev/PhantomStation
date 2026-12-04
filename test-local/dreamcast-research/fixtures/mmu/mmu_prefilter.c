/* Synthetic MMU differential corpus; no game data. */
static __attribute__((noinline)) Sh4MmuResult reference_lookup(SH4CPU *cpu, uint32_t addr, Sh4MmuAccess access, uint32_t *physical) {
    unsigned urc = (((cpu->mmucr >> 10) & 63u) + 1u) & 63u;
    if (urc == ((cpu->mmucr >> 18) & 63u)) urc = 0;
    cpu->mmucr = (cpu->mmucr & ~0xFC00u) | (urc << 10);
    int index = -1;
    uint32_t page_mask = 0;
    for (unsigned i = 0; i < 64; i++) {
        uint32_t mask;
        if (!mmu_matches(cpu,i,addr,&mask)) continue;
        if (index >= 0) return SH4_MMU_MULTIPLE_HIT;
        index = (int)i;
        page_mask = mask;
    }
    if (index < 0) return SH4_MMU_MISS;
    uint32_t data = cpu->utlb_data1[index];
    unsigned pr = (data >> 5) & 3u;
    if ((!(cpu->sr & SR_MD) && !(pr & 2u)) || (access == SH4_MMU_WRITE && !(pr & 1u)))
        return SH4_MMU_PROTECTION;
    if (access == SH4_MMU_WRITE && !(data & 4u)) return SH4_MMU_FIRST_WRITE;
    *physical = (data & 0x1FFFFC00u & page_mask) | (addr & ~page_mask);
    return SH4_MMU_OK;
}
static uint32_t random_state = 0x1a54b637u;
static uint64_t checks, result_counts[8];
static volatile uint64_t timing_sink;
static uint32_t rnd(void) {
    uint32_t x=random_state; x^=x<<13; x^=x>>17; x^=x<<5; return random_state=x;
}
static const uint32_t page_masks[4]={0xfffffc00u,0xfffff000u,0xffff0000u,0xfff00000u};
static void mapping(SH4CPU *c,unsigned i,uint32_t va,unsigned size,unsigned asid,unsigned pr,unsigned dirty,unsigned shared) {
    c->utlb_addr[i]=(va & page_masks[size]) | (asid & 255u) | 0x100u | (dirty?0x200u:0);
    c->utlb_data1[i]=(rnd() & 0x1ffffc00u) | 0x100u | ((size & 2u)<<6) | ((size & 1u)<<4)
                       | (pr<<5) | (dirty?4u:0) | (shared?2u:0);
}
static void compare(const SH4CPU *seed,uint32_t address,Sh4MmuAccess access) {
    SH4CPU a=*seed,b=*seed;
    uint32_t pa=0xa55ac33cu,pb=pa;
    Sh4MmuResult ra=reference_lookup(&a,address,access,&pa);
    Sh4MmuResult rb=candidate_lookup(&b,address,access,&pb);
    checks++;
    if(ra<8)result_counts[ra]++;
    if(ra!=rb || pa!=pb || memcmp(&a,&b,sizeof a)) {
        fprintf(stderr,"MISMATCH check=%llu addr=%08X access=%u result=%u/%u physical=%08X/%08X mmucr=%08X/%08X\n",
                (unsigned long long)checks,address,(unsigned)access,(unsigned)ra,(unsigned)rb,pa,pb,a.mmucr,b.mmucr);
        exit(1);
    }
}
static void blank(SH4CPU *c) {
    memset(c,0,sizeof *c);
    c->mmucr=(rnd() & 0xfffffcfeu)|1u;
    c->pteh=rnd();c->sr=(rnd() & SR_MD);
}
static void differential(void) {
    SH4CPU c;
    const uint32_t addresses[]={0,0x3ff,0x400,0xfff,0x1000,0xffff,0x10000,
        0xfffff,0x100000,0x1a4f07c,0x7fffffff,0x80000000,0xbfffffff,0xc0000000,0xe0000000,0xffffffff};
    for(unsigned ai=0;ai<sizeof addresses/sizeof *addresses;ai++)
    for(unsigned size=0;size<4;size++)for(unsigned pr=0;pr<4;pr++)
    for(unsigned md=0;md<2;md++)for(unsigned sv=0;sv<2;sv++)
    for(unsigned shared=0;shared<2;shared++)for(unsigned same_asid=0;same_asid<2;same_asid++)
    for(unsigned dirty=0;dirty<2;dirty++)for(unsigned access=0;access<3;access++) {
        blank(&c);c.sr=md?SR_MD:0;c.mmucr=(c.mmucr & ~0x100u)|(sv?0x100u:0);
        c.pteh=(c.pteh & ~255u)|37u;
        mapping(&c,31,addresses[ai],size,same_asid?37u:38u,pr,dirty,shared);
        compare(&c,addresses[ai],(Sh4MmuAccess)access);
        compare(&c,addresses[ai] ^ (~page_masks[size]+1u),(Sh4MmuAccess)access);
    }
    /* Deliberate overlaps of different sizes must still report multiple hit
     * before checking permissions or dirty state, in either index order. */
    for(unsigned s1=0;s1<4;s1++)for(unsigned s2=0;s2<4;s2++)
    for(unsigned i=0;i<64;i++)for(unsigned j=0;j<64;j++)if(i!=j) {
        blank(&c);uint32_t addr=0x1ab8a55u;
        mapping(&c,i,addr,s1,c.pteh&255u,0,0,1);
        mapping(&c,j,addr,s2,c.pteh&255u,3,1,1);
        compare(&c,addr,(Sh4MmuAccess)(rnd()%3));
    }
    /* All coarse tags match: exercise the unchanged dense fallback with
     * 64 distinct ASIDs, all page sizes, both privilege modes and accesses. */
    for(unsigned asid=0;asid<64;asid++)for(unsigned size=0;size<4;size++)
    for(unsigned md=0;md<2;md++)for(unsigned access=0;access<3;access++) {
        blank(&c);c.sr=md?SR_MD:0;c.mmucr&=~0x100u;c.pteh=asid;
        for(unsigned i=0;i<64;i++)
            mapping(&c,i,0x01b01000u,size,i,i&3u,(i>>2)&1u,0);
        compare(&c,0x01b01234u,(Sh4MmuAccess)access);
    }
    /* Random tables include invalid tags, all sizes, ASIDs, SV and URC/URB. */
    for(unsigned n=0;n<200000;n++) {
        blank(&c);
        for(unsigned i=0;i<64;i++) { c.utlb_addr[i]=rnd();c.utlb_data1[i]=rnd(); }
        uint32_t addr=rnd();
        if(n%4==0)mapping(&c,rnd()&63u,addr,rnd()&3u,c.pteh&255u,rnd()&3u,rnd()&1u,rnd()&1u);
        compare(&c,addr,(Sh4MmuAccess)(rnd()%3));
    }
    /* Mutate the UTLB arrays directly between lookups. No setter, generation
     * counter or hidden invalidation may be necessary for correctness. */
    for(unsigned n=0;n<5000;n++) {
        blank(&c);uint32_t addr=rnd();
        mapping(&c,rnd()&63u,addr,rnd()&3u,c.pteh&255u,3,1,0);
        for(unsigned step=0;step<24;step++) {
            unsigned i=rnd()&63u;
            switch(step%8) {
            case 0:c.utlb_addr[i]^=rnd();break;
            case 1:c.utlb_data1[i]^=rnd();break;
            case 2:c.pteh^=rnd()&255u;break;
            case 3:c.sr^=SR_MD;break;
            case 4:c.mmucr^=(rnd()&0x00fcfd00u);break;
            case 5:addr^=rnd();break;
            case 6:mapping(&c,i,addr,rnd()&3u,c.pteh&255u,rnd()&3u,rnd()&1u,rnd()&1u);break;
            case 7:c.utlb_addr[i]^=0x100u;break;
            }
            compare(&c,addr,(Sh4MmuAccess)(rnd()%3));
            uint32_t p;reference_lookup(&c,addr,SH4_MMU_READ,&p);
        }
    }
    for(unsigned r=0;r<=4;r++)if(!result_counts[r]) { fprintf(stderr,"Missing result coverage %u\n",r);exit(2); }
    printf("{\"kind\":\"differential\",\"checks\":%llu,\"result_counts\":[",
           (unsigned long long)checks);
    for(unsigned r=0;r<8;r++)printf("%s%llu",r?",":"",(unsigned long long)result_counts[r]);
    puts("],\"passed\":true}");
}
typedef Sh4MmuResult (*Lookup)(SH4CPU *,uint32_t,Sh4MmuAccess,uint32_t *);
typedef struct Query {uint32_t address,asid;Sh4MmuAccess access;} Query;
static Query queries[4096];
static void workload(SH4CPU *c,unsigned mode) {
    memset(c,0,sizeof *c);c->mmucr=1;c->pteh=3;c->sr=0;
    for(unsigned i=0;i<64;i++) {
        uint32_t va;
        unsigned size=mode==6?3u:1u;
        if(mode==0 || mode==6)va=0x01000000u+i*0x00100000u;
        else if(mode==1 || mode==5)va=0x01a00000u+(i/8u)*0x00100000u+(i%8u)*0x1000u;
        else if(mode==2)va=0x01a00000u+(i/16u)*0x00100000u+(i%16u)*0x1000u;
        else if(mode==7)va=0x01b01000u;
        else va=0x01b00000u+i*0x1000u;
        mapping(c,i,va,size,mode==7?i:3u,3,1,0);
        if(mode==4 && i>=4)c->utlb_addr[i]&=~0x100u;
    }
    for(unsigned j=0;j<4096;j++) {
        unsigned i=rnd()&(mode==4?3u:63u),size=mode==6?3u:1u;
        uint32_t va=c->utlb_addr[i]&page_masks[size];
        queries[j].address=mode==5?0x10000000u+(rnd()&0x0fffffffu):va+(rnd()&~page_masks[size]);
        queries[j].asid=mode==7?i:3u;
        queries[j].access=(Sh4MmuAccess)(j%3);
    }
}
static __attribute__((noinline)) uint64_t run_loop(Lookup fn,SH4CPU *cpu,unsigned n) {
    uint64_t sum=0;uint32_t physical=0x5a5a55aau;
    for(unsigned j=0;j<n;j++) {
        const Query *q=&queries[j&4095u];cpu->pteh=(cpu->pteh&~255u)|q->asid;
        unsigned r=(unsigned)fn(cpu,q->address,q->access,&physical);
        sum+=(uint64_t)(physical ^ r ^ cpu->mmucr);
    }
    timing_sink^=sum;return sum;
}
static double time_lookup(Lookup fn,const SH4CPU *seed,unsigned n,uint64_t *sum) {
    SH4CPU cpu=*seed;LARGE_INTEGER a,b,f;
    QueryPerformanceFrequency(&f);QueryPerformanceCounter(&a);
    *sum=run_loop(fn,&cpu,n);QueryPerformanceCounter(&b);
    return (double)(b.QuadPart-a.QuadPart)*1e9/(double)f.QuadPart/n;
}
static void benchmarks(void) {
    static const char *names[]={"64_regions_4k","8_regions_4k","4_regions_4k","dense_one_region",
        "4_valid_entries","misses","64_regions_1m","64_asids_same_vpn"};
    SH4CPU c;const unsigned n=1000000;
    for(unsigned mode=0;mode<8;mode++) {
        workload(&c,mode);uint64_t sum1,sum2;
        time_lookup(reference_lookup,&c,20000,&sum1);time_lookup(candidate_lookup,&c,20000,&sum2);
        for(unsigned round=0;round<5;round++) {
            double old_ns,new_ns;
            if(round&1) { new_ns=time_lookup(candidate_lookup,&c,n,&sum2);old_ns=time_lookup(reference_lookup,&c,n,&sum1); }
            else { old_ns=time_lookup(reference_lookup,&c,n,&sum1);new_ns=time_lookup(candidate_lookup,&c,n,&sum2); }
            if(sum1!=sum2){fprintf(stderr,"Benchmark checksum mismatch mode=%u\n",mode);exit(3);}
            printf("{\"kind\":\"timing\",\"workload\":\"%s\",\"round\":%u,\"lookups\":%u,\"reference_ns\":%.3f,\"candidate_ns\":%.3f,\"speedup\":%.4f}\n",
                   names[mode],round,n,old_ns,new_ns,old_ns/new_ns);
        }
    }
}
int main(int argc,char **argv) {
    differential();
    if(argc>1 && !strcmp(argv[1],"bench"))benchmarks();
    return 0;
}
