/* Frozen READ32 helper before the IRQ/UTLB ordering fix (2026-12-12).
 * Kept only as a regression mutation; the tested runtime comes from the live CPU.
 * Original sh4_cpu.c SHA256: 9adff7b6e1cc78405d78cf9624b98cf5616a9dcbadf7533d4676d2650d0f38a3.
 */
static uint32_t sh4_read32_impl(SH4CPU *cpu, uint32_t addr, bool *poll_due) {
    if (sh4_mmu_user_refused(cpu, addr)) sh4_mmu_abort(cpu, addr, SH4_MMU_READ, SH4_MMU_BAD_ADDRESS);
    uint32_t mmu_value;
    if (mmu_register(cpu, addr, 0, &mmu_value)) return mmu_value;
    /* P4 control registers */
    if (addr >= 0xFF000000) return p4_read32(cpu, addr);

    /* UTLB arrays */
    if (addr >= 0xF6000000 && addr < 0xF7000000) {
        return cpu->utlb_addr[(addr >> 8) & 63];
    }
    if (addr >= 0xF7000000 && addr < 0xF7800000) {
        return cpu->utlb_data1[(addr >> 8) & 63];
    }
    if (addr >= 0xF7800000 && addr < 0xF8000000) {
        return cpu->utlb_data2[(addr >> 8) & 63];
    }

    uint32_t phys = translate_addr_cpu(cpu, addr, SH4_MMU_READ);
    uint32_t p4 = zone7_p4(cpu, addr, phys);
    if (p4) {
        uint32_t v = p4_read32(cpu, p4);
        zone7_trace(cpu, addr, p4, v, 32, 0);
        return v;
    }

    g_read_seq++;
    /* Check often. sh4_poll_irq consults the clock only when it has to, so
     * the cost of a check with nothing pending is a load and a branch - and
     * the thing we are usually waiting for is not the clock but the game
     * leaving a critical section, which it does and undoes constantly.
     *
     * Every width of read drives this, not just this one. The whole machine's
     * sense of time hangs off it - interrupt delivery, the 60Hz clock, the
     * sound processor's instruction budget - so a loop that happens to poll
     * its flag with a byte read used to stop all three dead. That is what made
     * an interrupt take most of a second to arrive during ChuChu Rocket's
     * sound init, and it is the same starvation Crazy Taxi's init sits in. */
    if ((g_read_seq & 0xFF) == 0) {
        if (poll_due) *poll_due = true;
        else sh4_poll_irq(cpu);
    }
    if ((g_read_seq & 0x3FFFFF) == 0) {
        printf("[HEARTBEAT] t=%llums arm7=%lluk read32 #%uM addr=0x%08X pc=0x%08X pr=0x%08X sr=0x%08X irq=%llu reent=%llu masked=%llu\n",
               (unsigned long long)platform_get_ticks_ms(),
               (unsigned long long)(dc_aica_arm_instructions() / 1000),
               g_read_seq >> 20, addr, cpu->pc, cpu->pr, cpu->sr,
               (unsigned long long)g_irq_delivered,
               (unsigned long long)g_irq_reentrant,
               (unsigned long long)g_irq_masked);
        /* Set DCRECOMP_STACK_TRACE=1 to get the recompiled call chain with
         * each heartbeat. Symbol resolution is slow enough to distort timing,
         * so it stays off unless asked for. */
        static int trace = -1;
        if (trace < 0) trace = getenv("DCRECOMP_STACK_TRACE") ? 1 : 0;
        if (trace) sh4_dump_native_stack("heartbeat");
    }

    uint8_t *ram = sh4_ram_pointer(cpu, phys, 4);
    if (ram) {
        uint32_t value;
        memcpy(&value, ram, sizeof value);
        static int watch_read = -1;
        if (watch_read < 0) watch_read = getenv("DCRECOMP_TEST_WATCH_READ") != NULL;
        if (watch_read && phys == 0x0cffa344u) {
            static uint32_t old = 0xffffffffu;
            if (value != old) {
                fprintf(stderr,"[TEST-WATCH-READ] value=%08X pc=%08X pr=%08X sp=%08X\n",value,cpu->pc,cpu->pr,cpu->r[15]);
                old=value;
            }
        }
        return value;
    }
    if (phys >= DC_VRAM_BASE && phys < DC_VRAM_BASE + DC_VRAM_SIZE) {
        return *(uint32_t *)(cpu->vram + (phys - DC_VRAM_BASE));
    }
    if (phys >= 0x05000000 && phys < 0x05800000) {
        return *(uint32_t *)(cpu->vram + dc_vram32(phys - 0x05000000));
    }
    if (phys >= DC_AICA_BASE && phys < DC_AICA_BASE + DC_AICA_SIZE) {
        uint32_t off = phys - DC_AICA_BASE;
        dc_aica_bus_reads++;
        uint32_t v = *(uint32_t *)(cpu->aica_ram + off);
        /* Only answer while nothing has written the word - if the game puts
         * its own value there, that is the real state and it wins - and only
         * once the driver would have been up to write it. */
        /* Answer once the driver would have got round to this one. The
         * delays are what make it work: a driver clears the requests already
         * queued for it as it starts and only then reports itself ready, so
         * the game's wait for "ready" is time its own handler gets to notice
         * those requests finishing. Announce everything at once and the game
         * walks out of that wait with the work still outstanding. */
        for (int i = 0; i < g_aica_published_n; i++)
            if (g_aica_published[i].offset == off &&
                aica_driver_up_for(g_aica_published[i].after_ms))
                return g_aica_published[i].value;
        /* A word in sound RAM read over and over is the CPU waiting on the
         * sound driver, which runs on a processor we do not have. Naming the
         * address and the value it is stuck on is the first thing anyone
         * needs. Set DCRECOMP_AICAPOLL to see them. */
        { static int dl = -1; if (dl < 0) dl = getenv("DCRECOMP_AICAREADS") ? 1 : 0;
          if (dl && g_in_irq) { static uint32_t seen[64]; static int ns = 0; int k;
            for (k = 0; k < ns; k++) if (seen[k] == off) break;
            if (k == ns && ns < 64) { seen[ns++] = off;
                printf("[AICARD] handler reads +0x%X = 0x%08X\n", off, v); } } }
        static int aicalog = -1;
        if (aicalog < 0) aicalog = getenv("DCRECOMP_AICAPOLL") ? 1 : 0;
        if (aicalog) {
            static uint32_t last = 0; static unsigned n = 0; static int said = 0;
            if (phys == last) {
                if (++n == 20000 && said < 12) {
                    said++;
                    printf("[AICA] 0x%08X read %u times, stuck on 0x%08X\n", phys, n, v);
                }
            } else { last = phys; n = 1; }
        }
        return v;
    }
    if (phys >= 0x00700000 && phys < 0x00710000) {
        dc_aica_access_width = 32;
        uint32_t v = dc_aica_reg_read(phys - 0x00700000);
        dc_aica_bus_reads++;
        { static int dl = -1; if (dl < 0) dl = getenv("DCRECOMP_AICAREADS") ? 1 : 0;
          if (dl) { static uint32_t seen[64]; static int ns = 0; int k;
            for (k = 0; k < ns; k++) if (seen[k] == phys) break;
            if (k == ns && ns < 64) { seen[ns++] = phys;
                printf("[AICAREG] read 0x%08X = 0x%08X%s\n", phys, v,
                       g_in_irq ? "  (in handler)" : ""); } } }
        return v;
    }
    if (is_hw_register(phys) && g_hardware) {
        return dc_hw_read32(g_hardware, phys);
    }
    return 0;
}
