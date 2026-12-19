/**
 * SH-4 CPU State Structure
 *
 * Represents the complete state of the Hitachi SH-4 CPU as used in the
 * Sega Dreamcast and Naomi arcade hardware. All recompiled code operates
 * on this structure.
 *
 * Memory map (Dreamcast / Naomi):
 *   0x00000000 - 0x001FFFFF : Boot ROM (2MB)
 *   0x00200000 - 0x0021FFFF : Flash ROM (128KB)
 *   0x00800000 - 0x009FFFFF : AICA Sound (2MB)
 *   0x04000000 - 0x047FFFFF : VRAM (8MB, 64-bit access)
 *   0x05000000 - 0x057FFFFF : VRAM (8MB, 32-bit access)
 *   0x0C000000 - 0x0CFFFFFF : System RAM (16MB DC / 32MB Naomi)
 *   0x10000000 - 0x107FFFFF : Tile Accelerator
 *   0x10800000 - 0x10FFFFFF : Hardware Registers
 *   0x8C000000 - 0x8CFFFFFF : System RAM (cached, P1 area)
 *   0xAC000000 - 0xACFFFFFF : System RAM (uncached, P2 area)
 */

#ifndef SH4_CPU_H
#define SH4_CPU_H

#include <stdint.h>
#include <stdbool.h>

/* SH-4 Status Register bits */
#define SR_T    (1 << 0)   /* True/False bit */
#define SR_S    (1 << 1)   /* Saturating operation */
#define SR_IMASK 0x000000F0 /* Interrupt mask */
#define SR_Q    (1 << 8)   /* Quotient bit */
#define SR_M    (1 << 9)   /* M bit for division */
#define SR_FD   (1 << 15)  /* FPU disable */
#define SR_BL   (1 << 28)  /* Block exceptions */
#define SR_RB   (1 << 29)  /* Register bank */
#define SR_MD   (1 << 30)  /* Processor mode */

/* FPSCR bits */
#define FPSCR_RM    0x00000003  /* Rounding mode */
#define FPSCR_DN    (1 << 18)   /* Denormalization mode */
#define FPSCR_PR    (1 << 19)   /* Precision mode (0=single, 1=double) */
#define FPSCR_SZ    (1 << 20)   /* Transfer size mode */
#define FPSCR_FR    (1 << 21)   /* Floating-point register bank */

/* Memory region bases (shared by DC and Naomi) */
#define DC_RAM_BASE     0x0C000000
#define DC_VRAM_BASE    0x04000000
#define DC_VRAM_SIZE    0x00800000  /* 8 MB */
#define DC_AICA_BASE    0x00800000
#define DC_AICA_SIZE    0x00200000  /* 2 MB */

/* RAM size configuration - set at init time */
#define DC_RAM_SIZE_16MB  0x01000000  /* 16 MB (Dreamcast) */
#define DC_RAM_SIZE_32MB  0x02000000  /* 32 MB (Naomi) */

/* Default RAM size (can be overridden before sh4_init) */
#ifndef DC_RAM_SIZE
#define DC_RAM_SIZE     DC_RAM_SIZE_16MB
#endif

#define DC_RAM_MASK_16MB  0x00FFFFFF
#define DC_RAM_MASK_32MB  0x01FFFFFF

/* P1/P2 mirror masks */
#define ADDR_MASK_P1    0x1FFFFFFF  /* Strip P1/P2/P3/P4 area bits */

/* 1ST_READ.BIN default load address */
#define GAME_LOAD_ADDR  0x8C010000

typedef union {
    float f[2];
    double d;
    uint32_t u[2];
} FPRegPair;

typedef struct SH4CPU {
    /* General purpose registers (R0-R15) */
    uint32_t r[16];

    /* Banked registers (R0_BANK-R7_BANK) */
    uint32_t r_bank[8];

    /* Control registers */
    uint32_t sr;        /* Status Register */
    uint32_t gbr;       /* Global Base Register */
    uint32_t vbr;       /* Vector Base Register */
    uint32_t ssr;       /* Saved Status Register */
    uint32_t spc;       /* Saved Program Counter */
    uint32_t sgr;       /* Saved GBR */
    uint32_t dbr;       /* Debug Base Register */

    /* System registers */
    uint32_t mach;      /* Multiply-Accumulate High */
    uint32_t macl;      /* Multiply-Accumulate Low */
    uint32_t pr;        /* Procedure Register (return address) */
    uint32_t pc;        /* Program Counter */

    /* Floating point registers (FPR0-FPR15 in two banks) */
    float fr[16];       /* FPR bank 0 (or current bank) */
    float xf[16];       /* FPR bank 1 (or other bank) */
    uint32_t fpscr;     /* Floating-point Status/Control Register */
    uint32_t fpul;      /* Floating-point Communication Register */

    /* Memory */
    uint8_t *ram;       /* Main RAM (16 or 32 MB) */
    uint8_t *vram;      /* Video RAM (8 MB) */
    uint8_t *aica_ram;  /* AICA Sound RAM (2 MB) */
    uint32_t ram_size;  /* Actual RAM size in bytes */
    uint32_t ram_mask;  /* RAM address mask */

    /* Store Queues (two 32-byte queues for DMA to VRAM/TA) */
    uint32_t sq[2][8];  /* SQ0 and SQ1, 8 words each */
    uint32_t qacr[2];   /* Queue Address Control Registers */

    /* P4 on-chip registers (DMAC, TMU, etc.) */
    /* DMAC: 0xFFA00000-0xFFA00044 */
    uint32_t dmac_regs[17]; /* SAR0..CHCR3 (16 regs) + DMAOR */
    /* TMU: 0xFFD80000-0xFFD8002C */
    uint32_t tmu_regs[12];  /* TOCR, TSTR, TCOR0, TCNT0, TCR0, ... */

    /* MMU state */
    uint32_t mmucr;         /* MMU Control Register (0xFF000010) */
    uint32_t pteh, ptel, ttb, tea, ptea, expevt; /* SH-4 MMU/exception registers */

    /* UTLB entries (64 entries) */
    uint32_t utlb_addr[64];
    uint32_t utlb_data1[64];
    uint32_t utlb_data2[64];

    /* Execution state */
    bool running;
    uint64_t cycles;
    uint32_t delay_slot; /* Non-zero if next instruction is in a delay slot */
} SH4CPU;

/* Initialize CPU state with specified RAM size */
void sh4_init_ex(SH4CPU *cpu, uint32_t ram_size);

/* Initialize CPU state (default 16MB RAM for DC compatibility) */
void sh4_init(SH4CPU *cpu);

/* Reset CPU */
void sh4_reset(SH4CPU *cpu);

/* Destroy CPU (free memory) */
void sh4_destroy(SH4CPU *cpu);

/* Set external hardware reference for register routing */
struct DCHardware;
void sh4_set_hardware(struct DCHardware *hw);
struct DCHardware *sh4_get_hardware(void);
void sh4_set_cpu_ref(SH4CPU *cpu);

/* Get raw memory pointers (for DMA) */
uint8_t *sh4_get_ram_ptr(void);
uint8_t *sh4_get_vram_ptr(void);
uint32_t sh4_get_vram_capacity(void);
uint8_t *sh4_get_aica_ram_ptr(void);

/* Answer reads of one word of sound RAM with `value`, as the sound
 * driver would have. The driver runs on the AICA's ARM7, which we do not
 * execute, so a game that waits for it to report itself ready waits
 * forever. `offset` is relative to the start of sound RAM.
 *
 * A stub, and only worth having until there is an ARM7 to run: the game
 * gets past its sound init and no sound comes out. Which word and which
 * value belong to the driver, so the game declares them, not the hardware
 * model. DCRECOMP_AICAPOLL names any word a game is stuck reading. */
void sh4_aica_publish(uint32_t offset, uint32_t value, uint32_t after_ms);

/* Answer a call to `addr` with `r0 = value` instead of running it.
 *
 * For subsystems that cannot work because the hardware under them is not
 * modelled - the sound driver on the AICA's ARM7 being the one that matters
 * today. A game declares these in its own bring-up file so they survive
 * regeneration and are visible to anyone reading it.
 *
 * Reaches only calls that go through the dispatcher: jsr or jmp through a
 * register. A bsr is a direct call in the generated C, so choose an address
 * the game arrives at indirectly. */
void sh4_stub_function(uint32_t addr, uint32_t value);

/* True if `addr` is stubbed; fills in the value. Used by the dispatcher. */
bool sh4_stubbed_function(uint32_t addr, uint32_t *value);

/* The sound processor has been released from reset. Published words start
 * answering shortly afterwards - the delay is the point, see the note by the
 * implementation. */
void sh4_aica_arm_released(void);

/* FMOV, honouring FPSCR.SZ and the XD encoding.
 *
 * With SZ clear these move one float. With SZ set they move a pair, and an odd
 * register number names that pair in the *other* bank - which is how a game
 * loads XMTRX. SZ is a runtime bit, so the decision lives here rather than at
 * every call site. */
void sh4_fmov_reg(SH4CPU *cpu, int n, int m);
void sh4_fmov_load(SH4CPU *cpu, int n, uint32_t addr);
void sh4_fmov_store(SH4CPU *cpu, int m, uint32_t addr);
void sh4_fmov_load_inc(SH4CPU *cpu, int n, int m);
void sh4_fmov_store_dec(SH4CPU *cpu, int m, int n);

/* Precise memory-FPU entry points used by new translations. Hardware IRQs
 * due during a read run after FR and the address register have committed.
 * Synchronous MMU faults remain enabled; any lazy-FPU restore is rechecked
 * after those handlers return. All pending state is local to the host frame. */
void sh4_fmov_load_at(SH4CPU *cpu, int n, uint32_t addr, uint32_t pc, int slot);
void sh4_fmov_load_inc_at(SH4CPU *cpu, int n, int m, uint32_t pc, int slot);
void sh4_fmov_store_at(SH4CPU *cpu, int m, uint32_t addr, uint32_t pc, int slot);
void sh4_fmov_store_dec_at(SH4CPU *cpu, int m, int n, uint32_t pc, int slot);
void sh4_fpu_load_sys_at(SH4CPU *cpu, int n, int fpscr, uint32_t pc, int slot);
void sh4_fpu_store_sys_at(SH4CPU *cpu, int n, int fpscr, uint32_t pc, int slot);

/* FR is a bank selector for every FPSCR write, including LDS(.L), rather
 * than only FRCHG. Keep fr[] as the currently named bank, with bit-exact swaps. */
static inline void sh4_set_fpscr(SH4CPU *cpu, uint32_t value) {
    value &= 0x003FFFFFu;
    if ((cpu->fpscr ^ value) & FPSCR_FR) {
        uint32_t bank[16];
        __builtin_memcpy(bank, cpu->fr, sizeof bank);
        __builtin_memcpy(cpu->fr, cpu->xf, sizeof bank);
        __builtin_memcpy(cpu->xf, bank, sizeof bank);
    }
    cpu->fpscr = value;
}

/* Swap the two float banks. FRCHG changes which one the FR names mean; doing
 * it as a real swap keeps "current bank" always fr[] and leaves xf[] as
 * XMTRX, which is what FTRV wants. */
void sh4_frchg(SH4CPU *cpu);

/* One step of restoring division: DIV1 Rm,Rn. The SH-4 has no divide
 * instruction - DIV0S or DIV0U sets up, then thirty-two of these. */
void sh4_div1(SH4CPU *cpu, int n, int m);

/* Account for time a device took that we did not. A GD-ROM needs about a
 * second for a megabyte and a half; the game gets sixty frames in that time,
 * and its per-frame housekeeping runs in them. Whole frames of the credit are
 * delivered as VBlanks from the next poll onward, one per poll, so they
 * interleave with the game's code the way they would have. */
void sh4_credit_elapsed_ms(uint32_t ms);

uint32_t sh4_get_ram_size(void);
uint32_t sh4_get_ram_mask(void);

/* Get DMAC register value (for CH2-DMA etc.) */
uint32_t sh4_get_dmac_reg(int idx);

/* Memory access functions */
uint8_t  sh4_read8(SH4CPU *cpu, uint32_t addr);
uint16_t sh4_read16(SH4CPU *cpu, uint32_t addr);
uint32_t sh4_read32(SH4CPU *cpu, uint32_t addr);
/* Like read32, with synchronous exceptions intact. If a hardware poll falls
 * due, set *poll_due instead of taking it in the middle of an FPU transfer.
 * The caller initializes this stack-local flag and polls after committing. */
uint32_t sh4_read32_noirq(SH4CPU *cpu, uint32_t addr, bool *poll_due);
float    sh4_read_float(SH4CPU *cpu, uint32_t addr);
void     sh4_write8(SH4CPU *cpu, uint32_t addr, uint8_t val);
void     sh4_write16(SH4CPU *cpu, uint32_t addr, uint16_t val);
void     sh4_write32(SH4CPU *cpu, uint32_t addr, uint32_t val);
void     sh4_write_float(SH4CPU *cpu, uint32_t addr, float val);

/* Inline main RAM access for translated code (SH4_FAST_RAM). Main RAM through
 * P1/P2 is what nearly every access is, and the out-of-line path tests P4,
 * the TLB arrays and every other region first. Reads keep the same count:
 * the one that lands on a poll boundary takes the full path, which polls.
 * Writes only go inline while no watchpoint or legacy guard has to see
 * them. Grandia II's movie decoder kept up with half its pictures without
 * it. */
extern uint32_t sh4_read_seq, g_write_seq;
extern int sh4_fast_writes;
#ifdef SH4_FAST_RAM
static inline __attribute__((always_inline)) uint8_t *sh4_fast_ram(SH4CPU *cpu, uint32_t addr) {
    uint32_t phys = addr & 0x1FFFFFFFu;
    return (!(cpu->mmucr & 1u) || (cpu->sr & SR_MD)) && (addr >> 30) == 2 && phys - 0x0C000000u < cpu->ram_size ? cpu->ram + (phys & cpu->ram_mask) : (uint8_t *)0;
}
#define SH4_FAST_READ(type, slow)                                              \
    static inline __attribute__((always_inline)) type slow##_inline(SH4CPU *cpu, uint32_t addr) { \
        uint8_t *p = sh4_fast_ram(cpu, addr);                                  \
        if (p && ((sh4_read_seq + 1) & 0xFF)) { sh4_read_seq++; type v; __builtin_memcpy(&v, p, sizeof v); return v; } \
        return slow(cpu, addr);                                                \
    }
#define SH4_FAST_WRITE(type, slow)                                             \
    static inline __attribute__((always_inline)) void slow##_inline(SH4CPU *cpu, uint32_t addr, type val) { \
        uint8_t *p = sh4_fast_writes > 0 ? sh4_fast_ram(cpu, addr) : (uint8_t *)0; \
        if (p) { __builtin_memcpy(p, &val, sizeof val); return; }              \
        slow(cpu, addr, val);                                                  \
    }
SH4_FAST_READ(uint8_t, sh4_read8)
SH4_FAST_READ(uint16_t, sh4_read16)
SH4_FAST_READ(uint32_t, sh4_read32)
SH4_FAST_WRITE(uint8_t, sh4_write8)
SH4_FAST_WRITE(uint16_t, sh4_write16)
SH4_FAST_WRITE(uint32_t, sh4_write32)
#define sh4_read8(c, a) sh4_read8_inline(c, a)
#define sh4_read16(c, a) sh4_read16_inline(c, a)
#define sh4_read32(c, a) sh4_read32_inline(c, a)
#define sh4_write8(c, a, v) sh4_write8_inline(c, a, v)
#define sh4_write16(c, a, v) sh4_write16_inline(c, a, v)
#define sh4_write32(c, a, v) sh4_write32_inline(c, a, v)
#endif

/* MMU register/TLB primitives. Until precise exception/retry is available,
 * a failed translation stops with an explicit diagnostic, never an invented
 * zero read or an alias into unrelated memory. */
typedef enum { SH4_MMU_OK, SH4_MMU_MISS, SH4_MMU_MULTIPLE_HIT, SH4_MMU_PROTECTION,
               SH4_MMU_FIRST_WRITE, SH4_MMU_BAD_ADDRESS } Sh4MmuResult;
typedef enum { SH4_MMU_READ, SH4_MMU_WRITE, SH4_MMU_INSTRUCTION } Sh4MmuAccess;
void sh4_ldtlb(SH4CPU *cpu);
Sh4MmuResult sh4_mmu_translate(SH4CPU *cpu, uint32_t address, Sh4MmuAccess access, uint32_t *physical);
__attribute__((noreturn)) void sh4_mmu_abort(SH4CPU *cpu, uint32_t address, Sh4MmuAccess access, Sh4MmuResult result);
/* Défaut pris par le gestionnaire du jeu puis accès refait (1), ou arrêt (0).
 * Branché par sh4_init ; nul, un défaut de traduction arrête le moteur. */
extern int (*sh4_mmu_exception_hook)(SH4CPU *cpu, uint32_t address, Sh4MmuAccess access, Sh4MmuResult result);
/* Appelé juste avant l'arrêt sur un défaut de traduction (relevé). */
extern void (*sh4_mmu_fatal_hook)(SH4CPU *cpu);
/* Remontée d'un coup vers un appel système : les cadres natifs plus bas que
 * `frame` n'existent plus (threads.c y périme ses points de reprise). */
extern void (*sh4_native_unwind_hook)(uintptr_t frame);
/* Appels inconnus vus par le répartiteur généré (sh4_cpu.c). */
extern uint32_t sh4_unresolved_count;
int sh4_code_address(SH4CPU *cpu, uint32_t address, uint32_t *physical);
/* Mode utilisateur sous MMU : erreur d'adresse au-dessus de 0x7FFFFFFF, sauf
 * les files d'écriture (0xE0000000-0xE3FFFFFF) tant que MMUCR.SQMD vaut 0. */
int sh4_mmu_user_refused(const SH4CPU *cpu, uint32_t address);
/* Destination d'un envoi PREF de file d'écriture : QACR, ou l'UTLB sous MMU. */
uint32_t sh4_sq_destination(SH4CPU *cpu, uint32_t address);
void sh4_set_instruction_exceptions(int enabled);
int sh4_handle_instruction_exception(SH4CPU *cpu);
/* Instruction impossible au départ d'un appel : le noyau du jeu la reçoit
 * (Windows CE). Rend 0, sans rien faire, quand il ne peut pas la prendre. */
int sh4_illegal_instruction(SH4CPU *cpu);
/* SR.FD: run the guest's lazy-FPU handler before an FPU instruction has any
 * effects. instruction_pc is the live, relocated address of that instruction. */
void sh4_fpu_disabled(SH4CPU *cpu, uint32_t instruction_pc, int delay_slot);
void sh4_rts_completed(SH4CPU *cpu);
void sh4_rte_completed(SH4CPU *cpu);
/* Le code du jeu vient-il de finir par un RTE (Windows CE) ? Il reprend alors
 * en cpu->pc, pas à son PR. avant : sh4_rte_count lu avant ce code. */
int sh4_ended_by_rte(const SH4CPU *cpu, uint32_t avant);

/* ========== Interrupt delivery ==========
 *
 * Statically recompiled code has no exception path. A game's IRQ vector at
 * VBR+0x600 is typically a trampoline copied into low RAM at boot, so the
 * recompiler never sees it and the handler behind it is never reached.
 *
 * Instead the game registers its dispatcher here, and dcrecomp calls it from
 * a safe point between memory accesses at ~60Hz. Without this, any game that
 * waits on a counter incremented by its VBlank ISR deadlocks during init.
 *
 * Pass NULL to disable dispatch; VBlank is still raised in SB_ISTNRM either
 * way, so code that polls the register instead of using interrupts still works.
 */
void sh4_set_irq_handler(void (*handler)(SH4CPU *cpu));

/* Raise VBlank on a ~60Hz wall-clock boundary and, if one is registered,
 * run the game's IRQ handler. Called automatically from sh4_read32; exposed
 * so a host main loop can also pump it explicitly. */
void sh4_poll_irq(SH4CPU *cpu);
/* Tour d'une boucle qui ne touche pas la mémoire (temporisation « dt / bf »).
 * Ici le temps n'avance qu'avec les accès à la mémoire : une telle boucle ne
 * voyait jamais d'interruption, et toutes tombaient dans le code d'après au
 * lieu de tomber pendant l'attente, comme sur la console. House of the Dead 2
 * perdait ainsi une lecture du disque au démarrage, environ 3 fois sur 100 :
 * l'interruption d'image entrait dans sa bibliothèque de fichiers au milieu
 * d'une demande (16/12/2026). Chaque tour compte comme un accès. */
static inline void sh4_tour_sans_memoire(SH4CPU *cpu) {
    if ((++sh4_read_seq & 0xFFu) == 0) sh4_poll_irq(cpu);
}
void sh4_sr_written(SH4CPU *cpu, uint32_t old_sr);
void sh4_sr_restored(SH4CPU *cpu, uint32_t old_sr);   /* RTE: bank switch only */
/* Nombre de RTE exécutés, et la destination et la pile du dernier. */
extern uint32_t sh4_rte_count, sh4_rte_pc, sh4_rte_sp;
void sh4_set_irq_nesting(int on);
void sh4_set_accurate_p4(int on);
int sh4_irq_level(void);
void sh4_set_intevt(uint32_t code);
/* Crazy Taxi's write guards around its allocator table (0x0C1733A4..B3 and
 * 0x0C2FB7A4). Off unless its bootstrap asks: other games have their own
 * data there. */
void sh4_set_legacy_write_guards(int on);
/* Enter the game's own exception vector the way the SH-4 does. */
void sh4_take_exception(SH4CPU *cpu, uint32_t vector);
/* Appelé à l'entrée de chaque exception, SGR déjà posé (les tâches du jeu y
 * notent laquelle l'a prise : pal-prototype/threads.c). */
extern void (*sh4_on_exception)(SH4CPU *cpu);
/* Stack pointer loads (not adjustments) in code translated with --sp-loads.
 * Interrupts leave it as they found it. */
extern uint32_t sh4_sp_loads;
/* Ce saut finit un changement de tâche : le code traduit rend la main au lieu
 * de sauter (sh4_jump_to_task ; définie avec la table de répartition). */
int sh4_jump_switches(SH4CPU *cpu);
/* VRAM through its 32-bit area (0x05000000, where framebuffers and the
 * region array live): the two 4MB banks alternate every 32-bit word in the
 * 64-bit view that the texture area and cpu->vram use, bit 22 picking the
 * bank. Stored linearly, Kamui's region array (written at 32-bit +0x568000
 * by Grandia II) landed on top of a texture in the 64-bit view. */
static inline uint32_t dc_vram32(uint32_t off) {
    return ((off & 0x003FFFFCu) << 1) | ((off >> 20) & 4u) | (off & 3u);
}
/* Code translated with --relocatable adds this to what it computes from its
 * own address (MOVA, literals read at run time). Zero, except while the
 * dispatcher runs a translation on behalf of a copy of it elsewhere in RAM:
 * Crazy Taxi's boot stub copies itself, runs from the copy and erases the
 * original, so its PC-relative data is only intact in the copy. */
extern uint32_t sh4_reloc;
/* Native resume points at calls to setjmp-like routines, in code translated
 * with --setjmp-sites; the host provides them (pal-prototype/threads.c). */
int phantom_ctx_save(void *ctx) __attribute__((returns_twice));
void *phantom_setjmp_slot(SH4CPU *cpu);
uint64_t phantom_resume_scope_begin(void);
void phantom_resume_scope_end(uint64_t scope);
void *phantom_setjmp_slot_scoped(SH4CPU *cpu, uint64_t scope);

/* Print a native backtrace. Recompiled functions are real C functions, so
 * this is the SH-4 call chain - unlike cpu->pr, which only moves on
 * indirect branches. Needs debug info to resolve names. */
void sh4_dump_native_stack(const char *tag);

/* Print the native call chain on a crash instead of dying silently. */
void sh4_install_crash_handler(void);

/* SR T-bit helpers */
static inline bool sh4_get_t(SH4CPU *cpu) { return (cpu->sr & SR_T) != 0; }
static inline void sh4_set_t(SH4CPU *cpu, bool v) {
    if (v) cpu->sr |= SR_T; else cpu->sr &= ~SR_T;
}

/* Store Queue prefetch (flush SQ to external memory) */
void sh4_sq_prefetch(SH4CPU *cpu, uint32_t addr);

/* FPSCR helpers */
static inline bool sh4_get_sz(SH4CPU *cpu) { return (cpu->fpscr & FPSCR_SZ) != 0; }
static inline bool sh4_get_pr(SH4CPU *cpu) { return (cpu->fpscr & FPSCR_PR) != 0; }
static inline bool sh4_get_fr(SH4CPU *cpu) { return (cpu->fpscr & FPSCR_FR) != 0; }

/* Double précision (FPSCR.PR = 1).
 *
 * Les instructions flottantes ont le même codage dans les deux modes : c'est
 * FPSCR.PR, au moment où elles s'exécutent, qui dit si FADD additionne deux
 * FRn ou deux DRn. Un jeu le change lui-même (lds ..., fpscr), si bien que le
 * traducteur ne peut pas le savoir d'avance : le code traduit regarde le bit.
 * Traduit toujours en simple, le __udivsi3_i4 de GCC (division entière faite
 * en double) rendait 0 à Re-Volt : son horloge plafonnait chaque image à 0 et
 * l'intro restait sur un écran noir.
 *
 * DRn est la paire FR(n), moitié haute, et FR(n+1), moitié basse. */
#define SH4_PR(cpu) __builtin_expect(((cpu)->fpscr & FPSCR_PR) != 0, 0)

static inline double sh4_dr(const SH4CPU *cpu, int n) {
    uint32_t hi, lo;
    uint64_t bits;
    double d;
    __builtin_memcpy(&hi, &cpu->fr[n & 14], 4);
    __builtin_memcpy(&lo, &cpu->fr[(n & 14) | 1], 4);
    bits = ((uint64_t)hi << 32) | lo;
    __builtin_memcpy(&d, &bits, 8);
    return d;
}

static inline void sh4_set_dr(SH4CPU *cpu, int n, double d) {
    uint64_t bits;
    uint32_t hi, lo;
    __builtin_memcpy(&bits, &d, 8);
    hi = (uint32_t)(bits >> 32);
    lo = (uint32_t)bits;
    __builtin_memcpy(&cpu->fr[n & 14], &hi, 4);
    __builtin_memcpy(&cpu->fr[(n & 14) | 1], &lo, 4);
}

/* FTRC DRm, FPUL : hors limites, le SH-4 sature au lieu de déborder. */
static inline uint32_t sh4_ftrc_d(double d) {
    if (d != d || d <= -2147483649.0) return 0x80000000u;
    if (d >= 2147483648.0) return 0x7FFFFFFFu;
    return (uint32_t)(int32_t)d;
}

/* FTRC FRm, FPUL : de même en simple précision. Une conversion C ordinaire
 * rend 0x80000000 sur PC pour toute valeur trop grande, même positive. Le
 * décodeur de voix de Grandia II (0x8C10D660) calcule en 16.16 et garde les
 * 16 bits du haut : une crête à peine au-dessus de +32767 devenait -32768,
 * un claquement à chaque son fort (le cri de Ryudo). */
static inline uint32_t sh4_ftrc_s(float f) {
    if (f != f || f <= -2147483648.0f) return 0x80000000u;
    if (f >= 2147483648.0f) return 0x7FFFFFFFu;
    return (uint32_t)(int32_t)f;
}

/* FSRRA FRn : 1 / racine. De 0 elle rend l'infini, comme 1 / 0, et avec
 * FPSCR.DN un nombre dénormalisé vaut 0. Des jeux calculent la racine par
 * 1 / FSRRA(x) : il faut l'infini pour retrouver racine(0) = 0. Rendre 0 ici
 * donnait une vitesse infinie à tout véhicule arrêté de Vigilante 8 (0x8C0A4740),
 * puis une caméra hors de tout, et un écran noir dès le début de la partie. */
static inline float sh4_fsrra(const SH4CPU *cpu, float x) {
    uint32_t bits;
    __builtin_memcpy(&bits, &x, 4);
    if ((cpu->fpscr & FPSCR_DN) && !(bits & 0x7F800000u)) {
        bits &= 0x80000000u;
        __builtin_memcpy(&x, &bits, 4);
    }
    return 1.0f / __builtin_sqrtf(x);
}

#endif /* SH4_CPU_H */
