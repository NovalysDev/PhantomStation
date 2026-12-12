typedef struct {
#if COMPLETE_GUARDS
    SH4CPU shadow;
#endif
    uint32_t translated,live;int virtual_map;
} GuardMemory;
static void guard_memory_init(GuardMemory *memory,SH4CPU *cpu,uint32_t translated,uint32_t live) {
    memory->translated=translated;memory->live=live;memory->virtual_map=0;
    /* The MMU lookup updates URC. A shadow preserves the real guest state and
     * raw translation returns failures instead of invoking exception hooks. */
#if COMPLETE_GUARDS
    memory->virtual_map=!!(cpu->mmucr&1u);
    if(memory->virtual_map)memory->shadow=*cpu;
#endif
}
static const unsigned char *guard_current(SH4CPU *cpu,GuardMemory *memory,
        const GuardSample *sample,uint32_t cursor,uint32_t *length) {
    uint32_t physical;
    *length=sample->length-cursor;
#if COMPLETE_GUARDS
    if(memory->virtual_map) {
        uint32_t virtual_address=cpu->pc+(sample->ram+0x8c000000u-memory->translated)+cursor;
        if(sh4_mmu_translate(&memory->shadow,virtual_address,SH4_MMU_INSTRUCTION,&physical)!=SH4_MMU_OK) {
            int (*walk)(SH4CPU*,uint32_t,uint32_t*)=GUARD_WALK_HOOK;
            if(!walk||!walk(&memory->shadow,virtual_address,&physical))return NULL;
        }
        uint32_t page_left=1024u-(virtual_address&1023u);
        if(*length>page_left)*length=page_left;
    } else
#endif
    physical=(sample->ram+0x8c000000u+memory->live-memory->translated+cursor)&0x1fffffffu;
    if(physical<0x0c000000u||physical>=0x0d000000u)return NULL;
    uint32_t offset=physical-0x0c000000u;
    if(offset>cpu->ram_size||*length>cpu->ram_size-offset)return NULL;
    return cpu->ram+offset;
}
