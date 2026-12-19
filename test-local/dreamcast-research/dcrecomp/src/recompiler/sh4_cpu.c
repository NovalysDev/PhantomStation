/**
 * SH-4 CPU State Implementation
 *
 * Manages CPU state and memory access for statically recompiled
 * Dreamcast/Naomi games. Memory accesses are routed through this layer
 * to handle the memory map, including mirrored regions and hardware registers.
 */

#include "recompiler/sh4_cpu.h"
#include "recompiler/sh4_dma.h"
#define SH4_GUARD_MEMO_IMPLEMENTATION
#include "recompiler/sh4_guard_memo.h"
#include "hal/dc_hardware.h"
#include "hal/pvr2.h"
#include "platform/platform.h"
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

/* Native backtrace of the recompiled call chain.
 *
 * Recompiled functions are ordinary C functions, so the C stack IS the SH-4
 * call chain. cpu->pr and cpu->pc only move on indirect branches, which makes
 * them useless for locating a stall reached through direct calls - this is not.
 * Needs debug info; without a PDB the frames print as bare addresses. */
#ifdef _WIN32
#include <windows.h>
#include <dbghelp.h>
static SH4CPU *g_cpu_ref;

static LONG WINAPI sh4_crash_filter(EXCEPTION_POINTERS *info) {
    printf("[CRASH] exception 0x%08lX at 0x%p\n",
           (unsigned long)info->ExceptionRecord->ExceptionCode,
           info->ExceptionRecord->ExceptionAddress);
    if (info->ExceptionRecord->NumberParameters >= 2)
        printf("[CRASH] accessing 0x%p\n",
               (void *)info->ExceptionRecord->ExceptionInformation[1]);
    if (g_cpu_ref)
        printf("[CRASH] sh4 pc=0x%08X pr=0x%08X sp=0x%08X sr=0x%08X\n",
               g_cpu_ref->pc, g_cpu_ref->pr, g_cpu_ref->r[15], g_cpu_ref->sr);
    fflush(stdout);
    { /* Walk from the faulting context. */
      CONTEXT ctx = *info->ContextRecord;
      STACKFRAME64 f; memset(&f, 0, sizeof f);
      HANDLE proc = GetCurrentProcess(), thr = GetCurrentThread();
      char nbuf[sizeof(SYMBOL_INFO) + 256];
      SYMBOL_INFO *sym = (SYMBOL_INFO *)nbuf;
      SymSetOptions(SYMOPT_DEFERRED_LOADS | SYMOPT_UNDNAME);
      SymInitialize(proc, NULL, TRUE);
      sym->SizeOfStruct = sizeof(SYMBOL_INFO);
      sym->MaxNameLen = 255;
      f.AddrPC.Offset = ctx.Rip;    f.AddrPC.Mode = AddrModeFlat;
      f.AddrFrame.Offset = ctx.Rbp; f.AddrFrame.Mode = AddrModeFlat;
      f.AddrStack.Offset = ctx.Rsp; f.AddrStack.Mode = AddrModeFlat;
      printf("[CRASH] rip=0x%llX rsp=0x%llX rbp=0x%llX\n",
             (unsigned long long)ctx.Rip, (unsigned long long)ctx.Rsp,
             (unsigned long long)ctx.Rbp);
      printf("[CRASH] stack:");
      for (int i = 0; i < 32; i++) {
          if (!StackWalk64(IMAGE_FILE_MACHINE_AMD64, proc, thr, &f, &ctx,
                           NULL, SymFunctionTableAccess64, SymGetModuleBase64,
                           NULL))
              break;
          if (!f.AddrPC.Offset) break;
          DWORD64 disp = 0;
          if (SymFromAddr(proc, f.AddrPC.Offset, &disp, sym))
              printf(" %s", sym->Name);
          else
              printf(" 0x%llX", (unsigned long long)f.AddrPC.Offset);
      }
      printf("\n"); }
    sh4_dump_native_stack("crash");
    { void dcrecomp_dump_calltrace(int);
      dcrecomp_dump_calltrace(24); }
    fflush(stdout);
    return EXCEPTION_EXECUTE_HANDLER;
}

void sh4_install_crash_handler(void) {
    SetUnhandledExceptionFilter(sh4_crash_filter);
}

void sh4_dump_native_stack(const char *tag) {
    void *frames[40];
    USHORT n = CaptureStackBackTrace(0, 40, frames, NULL);
    HANDLE proc = GetCurrentProcess();
    static int inited = 0;
    if (!inited) {
        SymSetOptions(SYMOPT_DEFERRED_LOADS | SYMOPT_UNDNAME);
        SymInitialize(proc, NULL, TRUE);
        inited = 1;
    }
    char buf[sizeof(SYMBOL_INFO) + 256];
    SYMBOL_INFO *sym = (SYMBOL_INFO *)buf;
    sym->SizeOfStruct = sizeof(SYMBOL_INFO);
    sym->MaxNameLen = 255;
    printf("[STACK %s]", tag);
    for (USHORT i = 0; i < n; i++) {
        DWORD64 disp = 0;
        if (SymFromAddr(proc, (DWORD64)(uintptr_t)frames[i], &disp, sym))
            printf(" %s", sym->Name);
        else
            printf(" 0x%p", frames[i]);
    }
    printf("\n");
}
#else
void sh4_dump_native_stack(const char *tag) { (void)tag; }
#endif

/* Write watchpoint. Set DCRECOMP_WATCH to an address (hex, 0x-prefixed) and
 * every 32-bit write to it prints the value and the recompiled call chain.
 * Answers "which code sets this flag", which grep cannot when the address is
 * register-relative in the generated C. */
static SH4CPU *g_cpu_ref;
static uint64_t g_irq_delivered;
static uint64_t g_irq_masked;
static unsigned g_irq_repeats;
/* Set while every RAM write may skip the out-of-line path: no watchpoint
 * and no legacy guard wants to see it (see SH4_FAST_RAM in sh4_cpu.h). */
int sh4_fast_writes;
static int g_legacy_guards;
static void refresh_fast_writes(void) {
    sh4_fast_writes = !g_legacy_guards && !getenv("DCRECOMP_WATCH") && !getenv("DCRECOMP_WATCH2") &&
                      !getenv("DCRECOMP_WATCHRANGE") && !getenv("PHANTOM_DC_WATCH_ZONE");
}
static uint32_t g_watch_addr = 0;
static uint32_t g_watch_addr2 = 0;
static int g_watch_init = 0;

static void watch_check(uint32_t addr, uint32_t val) {
    /* Atelier : PHANTOM_DC_WATCH_ZONE=debut:longueur:valeur note, avec la
     * pile des fonctions traduites, chaque écriture de cette valeur (16 bits
     * bas ou hauts ; les 32 si elle en a plus de 16) dans la zone. Au plus 12. */
    { static int zl = -2; static uint32_t zlo, zlen, zval; static int zn;
      if (zl == -2) { const char *e = getenv("PHANTOM_DC_WATCH_ZONE"); zl = 0;
          if (e) { char *f; zlo = (uint32_t)strtoul(e, &f, 0) & 0x1FFFFFFF;
                   if (*f == ':') zlen = (uint32_t)strtoul(f + 1, &f, 0);
                   if (*f == ':') zval = (uint32_t)strtoul(f + 1, &f, 0);
                   zl = 1; } }
      if (zl == 1 && zn < 12) { uint32_t a = addr & 0x1FFFFFFF;
          if (a >= zlo && a < zlo + zlen && (zval > 0xFFFF ? val == zval : (val & 0xFFFF) == (zval & 0xFFFF) || (val >> 16) == (zval & 0xFFFF))) {
              zn++;
              { const SH4CPU *c = g_cpu_ref;
                printf("[ZONE] 0x%08X = 0x%08X pc=%08X pr=%08X sr=%08X macl=%08X mach=%08X", addr, val,
                       c ? c->pc : 0, c ? c->pr : 0, c ? c->sr : 0, c ? c->macl : 0, c ? c->mach : 0);
                if (c) for (int k = 0; k < 15; ++k) printf(" r%d=%08X", k, c->r[k]);
                printf("\n"); }
              sh4_dump_native_stack("zone");
          } } }
    { static int rl = -2; static uint32_t lo, hi;
      if (rl == -2) { const char *e = getenv("DCRECOMP_WATCHRANGE");
          if (e) { lo = (uint32_t)strtoul(e, NULL, 0); hi = lo + 0x20; rl = 1; }
          else rl = 0; }
      if (rl == 1) { uint32_t a = addr & 0x1FFFFFFF;
          if (val && a >= (lo & 0x1FFFFFFF) && a < (hi & 0x1FFFFFFF)) {
              static int n = 0;
              if (++n < 24) {
                  printf("[RANGE] 0x%08X = 0x%08X\n", addr, val);
                  sh4_dump_native_stack("range");
              } } } }
    if (!g_watch_init) {
        const char *e = getenv("DCRECOMP_WATCH");
        g_watch_addr = e ? (uint32_t)strtoul(e, NULL, 0) : 0;
        const char *e2 = getenv("DCRECOMP_WATCH2");
        g_watch_addr2 = e2 ? (uint32_t)strtoul(e2, NULL, 0) : 0;
        g_watch_init = 1;
    }
    uint32_t wa=addr & 0x1fffffffu;
    int hit = (g_watch_addr && wa <= (g_watch_addr & 0x1fffffffu) + 3 && (uint64_t)wa + 3 >= (g_watch_addr & 0x1fffffffu))
           || (g_watch_addr2 && wa <= (g_watch_addr2 & 0x1fffffffu) + 3 && (uint64_t)wa + 3 >= (g_watch_addr2 & 0x1fffffffu));
    /* DCRECOMP_WATCH_APRES_MS : ne rien noter avant ce délai. Les remises à
     * zéro de la mémoire au démarrage épuisaient les 60 lignes avant
     * l'écriture cherchée (objet de Tony Hawk 2 effacé après sa construction). */
    { static long apres = -2; if (apres == -2) { const char *e = getenv("DCRECOMP_WATCH_APRES_MS"); apres = e ? atol(e) : 0; }
      if (hit && apres > 0 && platform_get_ticks_ms() < (uint64_t)apres) hit = 0; }
    if (hit) {
        static unsigned long n = 0;
        n++;
        if (n <= 60 || (n % 5000) == 0) {
            printf("[WATCH] t=%llu irq=%llu masked=%llu sr=%08X write 0x%08X = 0x%08X pc=%08X pr=%08X\n", (unsigned long long)platform_get_ticks_ms(), (unsigned long long)g_irq_delivered, (unsigned long long)g_irq_masked, g_cpu_ref ? g_cpu_ref->sr : 0, addr, val, g_cpu_ref ? g_cpu_ref->pc : 0, g_cpu_ref ? g_cpu_ref->pr : 0);
            sh4_dump_native_stack("watch");
        }
    }
}

/* External hardware reference (set during init) */
static DCHardware *g_hardware = NULL;
static SH4CPU *g_cpu_ref = NULL;

/* TMU time base: set when TCNTn is written */
static uint64_t tmu_write_time_ms[3] = {0, 0, 0};

/* ========== Interrupt delivery ==========
 *
 * See sh4_cpu.h. The handler is called from sh4_read32, i.e. between the
 * memory accesses of recompiled code rather than between SH-4 instructions.
 * That is close enough to hardware, with one catch: recompiled code keeps all
 * live state in cpu->r[] instead of C locals, so a handler that runs mid
 * sequence would clobber whatever function it interrupted. Real hardware
 * avoids this by banking r0-r7 on interrupt entry. We save and restore the
 * whole architectural register file, which covers the banked half plus r8-r15
 * and the FP state.
 *
 * Deliberately NOT saved: dmac_regs, tmu_regs, sq/qacr, cycles and running.
 * Those are hardware side effects the handler is supposed to leave behind.
 */
typedef struct {
    uint32_t r[16];
    uint32_t pc, pr, sr, gbr, mach, macl, fpul, fpscr;
    float fr[16], xf[16];
} SH4IrqFrame;

static void (*g_irq_handler)(SH4CPU *cpu) = NULL;

/* ---- On-chip timer and interrupt controller (opt-in) ----
 *
 * The lightweight model only counts TCNT down on 32-bit reads, never raises
 * the underflow interrupt, and drops 8/16-bit accesses to the P4 area - TSTR
 * is a byte and TCR a word, so a game could neither start a timer nor see one
 * expire. Katana's one-shot timer waits on exactly that (Grandia II). Off by
 * default: Crazy Taxi was brought up against the lightweight behaviour. */
static int g_accurate_p4 = 0;
static int g_instruction_exceptions;
static int g_guest_return_kind;
enum { GUEST_RETURN_NONE, GUEST_RETURN_RTS, GUEST_RETURN_RTE };
void sh4_rts_completed(SH4CPU *cpu) {
    (void)cpu;
    if (g_instruction_exceptions) g_guest_return_kind = GUEST_RETURN_RTS;
}
void sh4_rte_completed(SH4CPU *cpu) {
    (void)cpu;
    if (g_instruction_exceptions) g_guest_return_kind = GUEST_RETURN_RTE;
}
int sh4_ended_by_rte(const SH4CPU *cpu, uint32_t avant) {
    return g_instruction_exceptions && g_guest_return_kind == GUEST_RETURN_RTE && sh4_rte_count != avant && cpu->pc == sh4_rte_pc;
}
/* Consumed at the very next dispatcher entry, before any guest code runs. */
static int g_exception_continuation_step;
/* Appels système en cours (sh4_handle_instruction_exception) : où l'appelant
 * reprend, sur quelle pile. Un appelant en mode noyau (les jeux Dreamcast
 * sous Windows CE le sont tous) n'est pas repris par RTE : le noyau appelle le
 * service dans son gestionnaire puis saute à l'adresse de retour (jmp @r0 en
 * 0x8C0122B0 chez Sega Rally 2). Ce saut arrive au répartiteur ; l'appelant,
 * lui, attend dans son code traduit, juste après son jsr. Le répartiteur
 * marque alors l'appel comme terminé (g_api_pending) sans rien exécuter, et
 * chaque niveau imbriqué rend la main jusqu'à lui. Aucun code du jeu ne tourne
 * entre la marque et sa prise en compte : une seule marque à la fois. */
#define API_FRAMES 64
static struct {
    uint32_t pc, sp; unsigned order;
    uintptr_t native;                        /* cadre natif de l'appel, sur sa fibre */
    uint32_t vectors, reloc; int irq_depth, mmu_depth, redirect;   /* état à rétablir */
    _Alignas(16) unsigned char ctx[256];     /* pour y remonter d'un coup */
} g_api[API_FRAMES];
static unsigned g_api_order, g_api_pending;
/* Places occupées de g_api, et leur adresse de retour côte à côte : le
 * répartiteur les relit à chaque appel, et parcourait les 64 places (300
 * octets chacune) même vides. */
static uint64_t g_api_live;
static uint32_t g_api_pc[API_FRAMES];
#define API_LIVE(i) for (uint64_t rest_##i = g_api_live; rest_##i; rest_##i &= rest_##i - 1u) \
    for (int i = __builtin_ctzll(rest_##i), once_##i = 1; once_##i; once_##i = 0)
static inline void api_free(int i) { g_api[i].order = 0; g_api_live &= ~(1ull << i); }
static int g_mmu_fault_depth;   /* défauts MMU en cours (mmu_exception) */
/* threads.c : les points de reprise sauvés plus bas que ce cadre natif ne
 * sont plus valables (remontée d'un coup vers un appel système). */
void (*sh4_native_unwind_hook)(uintptr_t frame);
/* Retour par saut vers un appel système qui n'est pas le plus récent de sa
 * fibre : le noyau de Windows CE appelle un service (jsr @r0 en 0x8C012292),
 * ce service fait lui-même un appel système (0xFFFFFE01), et le retour de ce
 * dernier saute directement chez l'appelant du premier. Sur le SH-4, la suite
 * du gestionnaire après le jsr ne s'exécute jamais. La marque, elle, rendait
 * la main à ce code traduit, qui continuait : un second ServerCallReturn
 * trouvait la tâche sans cadre d'appel, levait une violation d'accès, et le
 * noyau tuait la tâche (Sega Rally 2). On remonte donc d'un coup jusqu'à
 * l'appel visé, comme threads.c le fait pour ses reprises : sauvegarde et
 * saut sans déroulement SEH (ABI Win64). */
#if defined(_WIN32) && defined(__x86_64__)
#define API_NATIVE_JUMP 1
#include <windows.h>
__attribute__((naked, returns_twice)) static int api_ctx_save(void *ctx) {
    __asm__ volatile(
        "movq %rbx, 0(%rcx)\n movq %rbp, 8(%rcx)\n movq %rdi, 16(%rcx)\n movq %rsi, 24(%rcx)\n"
        "movq %r12, 32(%rcx)\n movq %r13, 40(%rcx)\n movq %r14, 48(%rcx)\n movq %r15, 56(%rcx)\n"
        "leaq 8(%rsp), %rdx\n movq %rdx, 64(%rcx)\n movq (%rsp), %rdx\n movq %rdx, 72(%rcx)\n"
        "movdqu %xmm6, 80(%rcx)\n movdqu %xmm7, 96(%rcx)\n movdqu %xmm8, 112(%rcx)\n movdqu %xmm9, 128(%rcx)\n"
        "movdqu %xmm10, 144(%rcx)\n movdqu %xmm11, 160(%rcx)\n movdqu %xmm12, 176(%rcx)\n movdqu %xmm13, 192(%rcx)\n"
        "movdqu %xmm14, 208(%rcx)\n movdqu %xmm15, 224(%rcx)\n"
        "xorl %eax, %eax\n ret\n");
}
__attribute__((naked, noreturn)) static void api_ctx_jump(void *ctx) {
    __asm__ volatile(
        "movq 0(%rcx), %rbx\n movq 8(%rcx), %rbp\n movq 16(%rcx), %rdi\n movq 24(%rcx), %rsi\n"
        "movq 32(%rcx), %r12\n movq 40(%rcx), %r13\n movq 48(%rcx), %r14\n movq 56(%rcx), %r15\n"
        "movdqu 80(%rcx), %xmm6\n movdqu 96(%rcx), %xmm7\n movdqu 112(%rcx), %xmm8\n movdqu 128(%rcx), %xmm9\n"
        "movdqu 144(%rcx), %xmm10\n movdqu 160(%rcx), %xmm11\n movdqu 176(%rcx), %xmm12\n movdqu 192(%rcx), %xmm13\n"
        "movdqu 208(%rcx), %xmm14\n movdqu 224(%rcx), %xmm15\n"
        "movq 64(%rcx), %rsp\n movl $1, %eax\n jmpq *72(%rcx)\n");
}
/* Le cadre natif est sur la pile de la fibre courante, au-dessus d'ici. */
__attribute__((noinline)) static int api_frame_here(uintptr_t native) {
    NT_TIB *tib = (NT_TIB *)NtCurrentTeb();
    return native > (uintptr_t)__builtin_frame_address(0) && native < (uintptr_t)tib->StackBase;
}
#endif
/* Pendant que la marque remonte vers son appel, aucun code du jeu ne tourne :
 * threads.c ne doit pas y voir de changement de tâche. La pile est déjà celle
 * de l'appelant, différente de celle des répartiteurs traversés, et Sega Rally
 * 2 changeait de fibre là, laissant la marque en suspens : chaque retour
 * suivant s'exécutait en double, jusqu'à un memset sur un pointeur nul. */
int sh4_api_return_pending(void) { return g_api_pending != 0; }
/* threads.c : règles des tâches propres à Windows CE (exceptions d'instruction). */
int sh4_wince_threads(void) { return g_instruction_exceptions; }
/* Un appel système revenu par saut : l'appel marqué reprend son appelant ; un
 * appel plus récent, imbriqué dedans, rend seulement la main. */
static int api_unwound(SH4CPU *cpu, unsigned order, uint32_t return_pc) {
    if (!g_api_pending || g_api_pending > order) return 0;
    if (g_api_pending == order) {
        g_api_pending = 0;
        cpu->pc = return_pc;
        g_guest_return_kind = GUEST_RETURN_RTE;
    }
    return 1;
}
/* Appels inconnus du répartiteur (sa branche « unresolved call »). Un service
 * système encore inconnu, atteint par la reprise d'un appel système, est passé
 * comme tout appel inconnu au lieu d'arrêter le jeu : un essai d'apprentissage
 * de Windows CE ne découvrait qu'un service à la fois (Sega Rally 2). */
uint32_t sh4_unresolved_count;
void sh4_set_instruction_exceptions(int enabled) {
    g_instruction_exceptions = enabled != 0;
    g_exception_continuation_step = 0;
    if (enabled) sh4_set_accurate_p4(1);
}

static uint16_t g_ipr[3];
static uint32_t g_intevt;
static struct {
    uint8_t tocr, tstr;
    uint32_t tcor[3], tcnt[3];
    uint16_t tcr[3];
    uint64_t last_ns[3], frac[3];
    unsigned refused[3];
} g_tmu;

static int g_irq_level;
int sh4_irq_level(void) { return g_irq_level; }
void sh4_set_intevt(uint32_t code) { g_intevt = code; }

void sh4_set_accurate_p4(int on) {
    g_accurate_p4 = on;
    for (int ch = 0; ch < 3; ch++) { g_tmu.tcor[ch] = g_tmu.tcnt[ch] = 0xFFFFFFFFu; }
}

static uint64_t p4_now_ns(void) {
#ifdef _WIN32
    static LARGE_INTEGER freq;
    LARGE_INTEGER now;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&now);
    return (uint64_t)((double)now.QuadPart * 1e9 / (double)freq.QuadPart);
#else
    return platform_get_ticks_ms() * 1000000ull;
#endif
}

/* Peripheral clock 50 MHz; TPSC selects /4 .. /1024. */
static void tmu_update(int ch) {
    static const unsigned div[8] = {4, 16, 64, 256, 1024, 1024, 1024, 1024};
    uint64_t now = p4_now_ns();
    if (!(g_tmu.tstr & (1u << ch))) { g_tmu.last_ns[ch] = now; return; }
    uint64_t num = (now - g_tmu.last_ns[ch]) * 50u + g_tmu.frac[ch];
    uint64_t den = (uint64_t)div[g_tmu.tcr[ch] & 7] * 1000u;
    g_tmu.last_ns[ch] = now;
    uint64_t ticks = num / den;
    g_tmu.frac[ch] = num % den;
    if (ticks <= g_tmu.tcnt[ch]) { g_tmu.tcnt[ch] -= (uint32_t)ticks; return; }
    ticks -= (uint64_t)g_tmu.tcnt[ch] + 1;
    ticks %= (uint64_t)g_tmu.tcor[ch] + 1;
    g_tmu.tcnt[ch] = g_tmu.tcor[ch] - (uint32_t)ticks;
    g_tmu.tcr[ch] |= 0x100;   /* UNF */
}

/* Returns 1 when the access was a register handled here. */
static int p4_access(uint32_t addr, int write, uint32_t *val) {
    { static int trace = -1, n;
      if (trace < 0) trace = getenv("PHANTOM_DC_P4_TRACE") != NULL;
      if (trace && write && addr != 0xFFD8000C && addr != 0xFFD80018 && addr != 0xFFD80024 && n++ < 300)
          printf("[P4] write %08X = %08X\n", addr, *val); }
    if (addr == 0xFF000028) { if (!write) *val = g_intevt; return 1; }
    /* SCIF, the serial port, with nothing plugged in: what is sent goes out
     * at once (SCFSR2 TEND|TDFE, both FIFOs empty) and nothing ever arrives.
     * Reading 0 everywhere left Crazy Taxi's disc loader waiting forever to
     * send its first byte. PHANTOM_DC_SCIF_TRACE prints what a game sends. */
    if (addr >= 0xFFE80000 && addr <= 0xFFE80027) {
        static uint32_t scif[10];
        unsigned reg = (addr - 0xFFE80000) / 4;
        if (write) {
            scif[reg] = *val;
            if (reg == 3) {   /* SCFTDR2 */
                static int trace = -1; static char line[128]; static unsigned len, lines;
                if (trace < 0) trace = getenv("PHANTOM_DC_SCIF_TRACE") != NULL;
                char c = (char)*val;
                if (trace && lines < 200) {
                    if (c != '\n' && c != '\r' && len < sizeof line - 1) line[len++] = c >= 32 ? c : '.';
                    if ((c == '\n' || len == sizeof line - 1) && len) { line[len] = 0; printf("[SCIF] %s\n", line); len = 0; lines++; }
                }
            }
        } else {
            *val = reg == 4 ? 0x0060u                 /* SCFSR2: transmit done, nothing received */
                 : reg == 5 || reg == 7 ? 0u          /* SCFRDR2, SCFDR2: FIFOs empty */
                 : scif[reg];
        }
        return 1;
    }
    if (addr >= 0xFFD00004 && addr <= 0xFFD0000C && !(addr & 3)) {
        uint16_t *r = &g_ipr[(addr - 0xFFD00004) / 4];
        if (write) *r = (uint16_t)*val; else *val = *r;
        return 1;
    }
    if (addr < 0xFFD80000 || addr > 0xFFD8002B) return 0;
    uint32_t off = addr - 0xFFD80000;
    if (off == 0) { if (write) g_tmu.tocr = (uint8_t)*val; else *val = g_tmu.tocr; return 1; }
    if (off == 4) {
        for (int ch = 0; ch < 3; ch++) tmu_update(ch);
        if (write) g_tmu.tstr = (uint8_t)*val; else *val = g_tmu.tstr;
        return 1;
    }
    int ch = (int)(off - 8) / 12, reg = (int)(off - 8) % 12;
    tmu_update(ch);
    if (reg == 0) { if (write) g_tmu.tcor[ch] = *val; else *val = g_tmu.tcor[ch]; }
    else if (reg == 4) { if (write) { g_tmu.tcnt[ch] = *val; g_tmu.frac[ch] = 0; } else *val = g_tmu.tcnt[ch]; }
    else if (reg == 8) {
        if (write) {
            /* UNF can only be cleared by software, never set. */
            g_tmu.tcr[ch] = (uint16_t)((*val & ~0x100u) | (g_tmu.tcr[ch] & *val & 0x100u));
            g_tmu.refused[ch] = 0;
        } else *val = g_tmu.tcr[ch];
    }
    return 1;
}

static void swap_banks(SH4CPU *cpu) {
    uint32_t tmp[8];
    memcpy(tmp, cpu->r, sizeof tmp);
    memcpy(cpu->r, cpu->r_bank, sizeof tmp);
    memcpy(cpu->r_bank, tmp, sizeof tmp);
}

void sh4_call_indirect(SH4CPU *cpu);
static uint64_t g_last_vblank_ms = 0;
static bool g_in_irq = false;
/* Nested delivery, for games whose handler lowers SR.IMASK and then waits on
 * a higher-priority interrupt. Off by default: Crazy Taxi was brought up
 * without it, and turned on for Grandia II it crashed during the logos. The
 * handler is entered with IMASK at the accepted level, which is what the
 * game's own vector stub would have set. */
static int g_irq_nesting = 0, g_irq_depth = 0;
#define IRQ_MAX_DEPTH 4
/* Bit d: the interrupt open at depth d went in through the game's own vector
 * (sh4_take_exception). There SR.BL and SR.IMASK, which the handler manages
 * itself, already say what may nest, exactly as on the SH-4: House of the
 * Dead 2's level-4 dispatcher lowers IMASK to 4 so VBlank (level 6) can
 * interrupt it, and waits for it. Refused, it waited for good. */
static uint32_t g_irq_by_vector = 0;
void sh4_set_irq_nesting(int on) { g_irq_nesting = on; }
/* Per game thread: a thread switched away inside a handler must not leave
 * the next one unable to take interrupts (see pal-prototype/threads.c). */
int sh4_irq_depth(void) { return g_irq_depth; }
void sh4_set_irq_depth(int depth) { g_irq_depth = depth; g_in_irq = depth > 0; }
/* Les exceptions ouvertes, elles aussi par tâche, sous Windows CE (exceptions
 * d'instruction actives) : son noyau démarre sa première tâche par un RTE au
 * milieu d'une exception. La fibre de départ reste dans sh4_take_exception,
 * et la nouvelle tâche, qui n'a aucune exception en cours, voyait son bit et
 * se voyait refuser ses appels système (Sega Rally 2, adresse 0xFFFFF9F9).
 * Les autres jeux gardent le masque commun avec lequel ils ont été mis au
 * point (Grandia II, House of the Dead 2). */
uint32_t sh4_irq_vectors(void) { return g_irq_by_vector; }
void sh4_set_irq_vectors(uint32_t mask) { if (g_instruction_exceptions) g_irq_by_vector = mask; }

/* Set when an exception's RTE went somewhere other than the code it
 * interrupted. */
static int g_exception_redirected;
uint32_t sh4_sp_loads;
uint32_t sh4_reloc;

/* SPC/SSR/SGR saved, MD/BL raised and the vector run until its RTE ends the
 * call. RB and the bank swap only with the accurate P4 model, the one place
 * the translated RTE swaps back. The interrupted PC is only the last call
 * target - translated code does not keep one - which is enough to see whether
 * the RTE went back to it. A preemptive kernel patches the saved PC to its
 * own switch routine instead (Grandia II's does), and that has to run before
 * the interrupted code may continue: see exception_continue. */
void (*sh4_on_exception)(SH4CPU *cpu);

void sh4_take_exception(SH4CPU *cpu, uint32_t vector) {
    uint32_t sr = cpu->sr, from = cpu->pc;
    cpu->spc = from; cpu->ssr = sr; cpu->sgr = cpu->r[15];
    if (sh4_on_exception) sh4_on_exception(cpu);
    if (g_accurate_p4 && !(sr & SR_RB)) swap_banks(cpu);
    cpu->sr = sr | SR_MD | SR_BL | (g_accurate_p4 ? SR_RB : 0);
    cpu->pc = vector;
    /* The depth is the one on entry: a thread switch inside the handler
     * changes g_irq_depth (pal-prototype/threads.c) before this returns. */
    int depth = g_irq_depth;
    uint32_t by_vector = g_irq_by_vector & (1u << depth);
    g_irq_by_vector |= 1u << depth;
    static int stats = -1;
    if (stats < 0) stats = getenv("PHANTOM_DC_EXC_STATS") != NULL;
    uint64_t t0 = stats ? p4_now_ns() : 0;
    uint32_t intevt = g_intevt;
    /* Atelier (PHANTOM_DC_EXC_TRACE=n) : les n premières entrées et sorties
     * d'exception, avec la profondeur et les exceptions ouvertes. */
    static int exc_trace = -1, exc_n;
    if (exc_trace < 0) { const char *e = getenv("PHANTOM_DC_EXC_TRACE"); exc_trace = e ? (atoi(e) > 1 ? atoi(e) : 300) : 0; }
    int traced = exc_n < exc_trace ? ++exc_n : 0;
    if (traced) fprintf(stderr, "[EXC] entree %08X depuis %08X pr=%08X sp=%08X expevt=%03X profondeur=%d ouvertes=%X\n",
                        vector, from, cpu->pr, cpu->sgr, cpu->expevt, depth, g_irq_by_vector);
    sh4_call_indirect(cpu);
    if (traced) fprintf(stderr, "[EXC] sortie %08X -> pc=%08X sp=%08X (entree %d)\n", vector, cpu->pc, cpu->r[15], traced);
    g_irq_by_vector = (g_irq_by_vector & ~(1u << depth)) | by_vector;
    if (stats) {
        static uint64_t since, spent[64]; static unsigned count[64];
        uint64_t t1 = p4_now_ns(); unsigned k = (intevt >> 5) & 63;
        spent[k] += t1 - t0; count[k]++;
        if (!since) since = t1;
        if (t1 - since >= 2000000000ull) {
            fprintf(stderr, "[EXC-STATS]");
            for (unsigned i = 0; i < 64; i++) if (count[i])
                fprintf(stderr, " %03X:%u x %.1fms", i << 5, count[i], spent[i] / 1e6), count[i] = 0, spent[i] = 0;
            fprintf(stderr, " /2s\n"); since = t1;
        }
    }
    /* Whatever the handler left in bank 1 stays there, as on hardware. When
     * its RTE already switched back, the swap did that. */
    if (g_accurate_p4 && !(sr & SR_RB) && (cpu->sr & SR_RB)) memcpy(cpu->r_bank, cpu->r, sizeof cpu->r_bank);
    if (cpu->pc == cpu->spc && cpu->pc != from) g_exception_redirected = 1;
}

/* Runs once the interrupt bookkeeping is undone, on this host stack and with
 * the state the RTE left. A thread switch inside parks this fiber here
 * (pal-prototype/threads.c); the call returns when the thread is switched
 * back to, and the interrupted code continues as if the exception had just
 * ended. */
static void exception_continue(SH4CPU *cpu) {
    if (!g_exception_redirected) return;
    g_exception_redirected = 0;
    { static int n; if (getenv("PHANTOM_DC_THREAD_TRACE") && n++ < 50)
          fprintf(stderr, "[THREAD] exception returns to %08X sp=%08X\n", cpu->pc, cpu->r[15]); }
    sh4_call_indirect(cpu);
}

/* SH7750 5.6.2(11-12): FD is also checked for LDS/STS FPUL/FPSCR. Windows
 * CE uses these exceptions to save the previous FPU owner and restore the
 * current thread's FPSCR and registers. Executing with FD set bypasses that
 * restoration and can, for example, turn a scalar FMOV into an 8-byte load.
 *
 * The native instruction has not started yet. A delay-slot branch may already
 * have latched its destination in cpu->pc: retain it while the guest handler
 * returns to the preceding branch. We then execute the slot once, using the
 * FPU state that the handler restored. A redirected/non-returning handler is
 * explicitly refused, as for a non-restartable MMU access. */
void sh4_fpu_disabled(SH4CPU *cpu, uint32_t instruction_pc, int delay_slot) {
    if (!(cpu->sr & SR_FD)) return;
    uint32_t restart = instruction_pc - (delay_slot ? 2u : 0u);
    if (!g_accurate_p4 || !cpu->vbr || (cpu->vbr & 3u) || (cpu->sr & SR_BL)) {
        fprintf(stderr, "[FATAL] FPU disabled exception unavailable: instruction=%08X sr=%08X vbr=%08X\n",
                instruction_pc, cpu->sr, cpu->vbr);
        exit(1);
    }
    uint32_t previous_pc = cpu->pc;
    int previous_redirect = g_exception_redirected, previous_kind = g_guest_return_kind;
    static int trace = -1; static unsigned lines, retry_lines;
    if (trace < 0) trace = getenv("PHANTOM_DC_FPU_TRACE") != NULL;
    /* A scheduler may save/release the FPU again before the native relay
     * returns from the guest's RTE. Hardware then decodes this same instruction
     * with FD set and raises another exception. Retry that decode, without
     * clearing FD or changing the guest's FP state on the host. */
    for (unsigned attempt = 1; attempt <= 16; ++attempt) {
        uint32_t previous_rte = sh4_rte_count;
        cpu->pc = restart;
        cpu->expevt = delay_slot ? 0x820u : 0x800u;
        if (trace && lines++ < 128)
            fprintf(stderr, "[FPU-DISABLED] instruction=%08X restart=%08X event=%03X sr=%08X fpscr=%08X\n",
                    instruction_pc, restart, cpu->expevt, cpu->sr, cpu->fpscr);
        g_guest_return_kind = GUEST_RETURN_NONE;
        sh4_take_exception(cpu, cpu->vbr + 0x100u);
        if (sh4_rte_count == previous_rte || cpu->pc != restart ||
                (g_instruction_exceptions && g_guest_return_kind != GUEST_RETURN_RTE) ||
                ((cpu->sr & SR_FD) && (cpu->sr & SR_BL))) {
            fprintf(stderr, "[FATAL] FPU disabled handler did not restore instruction: instruction=%08X restart=%08X pc=%08X sr=%08X fpscr=%08X rte=%u->%u kind=%d spc=%08X ssr=%08X\n",
                    instruction_pc, restart, cpu->pc, cpu->sr, cpu->fpscr,
                    previous_rte, sh4_rte_count, g_guest_return_kind, cpu->spc, cpu->ssr);
            exit(1);
        }
        if (!(cpu->sr & SR_FD)) {
            cpu->pc = previous_pc;
            g_exception_redirected = previous_redirect;
            g_guest_return_kind = previous_kind;
            return;
        }
        if (trace && retry_lines++ < 128)
            fprintf(stderr, "[FPU-RETRY] instruction=%08X attempt=%u rte=%u sr=%08X fpscr=%08X\n",
                    instruction_pc, attempt, sh4_rte_count, cpu->sr, cpu->fpscr);
    }
    fprintf(stderr, "[FATAL] FPU disabled state persisted after 16 exact returns: instruction=%08X pc=%08X sr=%08X fpscr=%08X rte=%u kind=%d spc=%08X ssr=%08X\n",
            instruction_pc, cpu->pc, cpu->sr, cpu->fpscr, sh4_rte_count,
            g_guest_return_kind, cpu->spc, cpu->ssr);
    exit(1);
}

/* Défaut de traduction pris par le gestionnaire du jeu, puis accès refait.
 *
 * Le SH-4 range l'adresse dans TEA et PTEH.VPN, le code dans EXPEVT, et
 * saute en VBR+0x400 (défaut de TLB) ou VBR+0x100 (protection, première
 * écriture, adresse interdite). Le gestionnaire de Windows CE (Sega Rally 2,
 * noyau SH-4 du 13/08/1998, VBR 0x8C012110) lit TEA, parcourt sa table des
 * sections, écrit PTEL et PTEA, fait LDTLB puis RTE vers l'instruction
 * fautive, qui recommence. Ici l'instruction est un morceau de C déjà engagé :
 * on refait seulement la traduction de l'adresse, ce qui revient au même
 * tant que le gestionnaire est revenu là où le défaut l'a appelé.
 *
 * Le gestionnaire travaille dans le banc 1 (r7 = 0xFF000000 chez Windows CE) :
 * il faut le modèle P4 exact, qui change de banc à l'exception et au RTE.
 * SR.BL levé, c'est une remise à zéro sur le SH-4 : refusé comme avant. Un
 * gestionnaire qui repart ailleurs (exception du programme, fin de tâche)
 * n'est pas encore suivi : refusé aussi, avec le détail. */
static uint32_t mmu_event(Sh4MmuAccess access, Sh4MmuResult result);
static int mmu_exception(SH4CPU *cpu, uint32_t addr, Sh4MmuAccess access, Sh4MmuResult result) {
    if (result == SH4_MMU_MULTIPLE_HIT || !g_accurate_p4 || !cpu->vbr || (cpu->vbr & 3u)
            || (cpu->sr & SR_BL) || g_mmu_fault_depth >= 16) return 0;
    uint32_t vector = cpu->vbr + (result == SH4_MMU_MISS ? 0x400u : 0x100u);
    cpu->tea = addr;
    cpu->pteh = (cpu->pteh & 255u) | (addr & 0xFFFFFC00u);
    cpu->expevt = mmu_event(access, result);
    /* PHANTOM_DC_MMU_TRACE=n : les n premiers défauts (200 si 1). */
    { static int n, limite = -1;
      if (limite < 0) { const char *e = getenv("PHANTOM_DC_MMU_TRACE"); limite = e ? (atoi(e) > 1 ? atoi(e) : 200) : 0; }
      if (n++ < limite)
          fprintf(stderr, "[MMU] exception %03X adresse %08X -> %08X pc=%08X pr=%08X\n",
                  cpu->expevt, addr, vector, cpu->pc, cpu->pr); }
    uint32_t from = cpu->pc, rte = sh4_rte_count, avant[16], pr = cpu->pr, fpscr = cpu->fpscr, sr = cpu->sr;
    memcpy(avant, cpu->r, sizeof avant);
    int redirected = g_exception_redirected, kind = g_guest_return_kind;
    g_guest_return_kind = GUEST_RETURN_NONE;
    g_mmu_fault_depth++;
    sh4_take_exception(cpu, vector);
    g_mmu_fault_depth--;
    g_exception_redirected = redirected;
    g_guest_return_kind = kind;
    if (sh4_rte_count != rte && cpu->pc == from) return 1;
    fprintf(stderr, "[MMU] le gestionnaire %08X du défaut %03X (adresse %08X) n'est pas revenu à l'accès : "
            "pc=%08X au lieu de %08X\n", vector, mmu_event(access, result), addr, cpu->pc, from);
    /* Les registres au moment du défaut : le gestionnaire les a déjà changés. */
    fprintf(stderr, "[MMU]   au défaut : pr=%08X fpscr=%08X sr=%08X", pr, fpscr, sr);
    for (int i = 0; i < 16; i++) fprintf(stderr, " r%d=%08X", i, avant[i]);
    fprintf(stderr, "\n");
    return 0;
}

/* A timer underflow is taken the way the SH-4 takes it: INTEVT set and the
 * game's own vector at VBR + 0x600 run. If the vector has not been
 * translated yet the call is reported as unresolved, which is what lets
 * learning find it; until then the channel is left alone after a few
 * refusals. */
/* Windows CE : les opérations indivisibles (InterlockedIncrement, la prise et
 * la remise d'un bloc dans une réserve du noyau...) sont de courtes suites
 * d'instructions rangées entre 0x5B80 et 0x5C00, une par tranche de 8 octets.
 * Le gestionnaire d'interruption du noyau ramène SPC au début de la tranche
 * quand il interrompt l'une d'elles (0x8C01274A chez Nightmare Creatures II :
 * SPC < 0x5C00, >= 0x5B80, pair, puis SPC &= ~7) : elle est recommencée.
 * Ici, le code natif reprend où il en était, au milieu de la suite. Si le
 * noyau a changé de tâche pendant l'interruption, une autre tâche a pu
 * prendre le même bloc : Nightmare Creatures II donnait ainsi à deux appels
 * système le même bloc d'appel du noyau, et l'un revenait à l'adresse de
 * retour de l'autre, puis à 0 (16/12/2026, environ 2 démarrages sur 100).
 * L'interruption attend donc la fin de la suite (cpu->pc reste sur l'entrée
 * de la fonction appelée jusqu'à son RTS) : elle arrive quelques instructions
 * plus tard, ce qui revient au même pour le jeu que le recommencement. */
static int zone_indivisible(const SH4CPU *cpu) {
    return g_instruction_exceptions && cpu->pc - 0x5B80u < 0x80u;
}
static int tmu_deliver(SH4CPU *cpu) {
    int best = -1; unsigned prio = 0;
    for (int ch = 0; ch < 3; ch++) {
        tmu_update(ch);
        if ((g_tmu.tcr[ch] & 0x120) != 0x120 || g_tmu.refused[ch] > 8) continue;
        unsigned p = (g_ipr[0] >> (12 - 4 * ch)) & 0xF;
        if (p > prio) { prio = p; best = ch; }
    }
    if (best < 0 || !cpu->vbr || (cpu->sr & SR_BL) || ((cpu->sr & SR_IMASK) >> 4) >= prio) return 0;

    int guest_fpu = g_instruction_exceptions;
    SH4IrqFrame f;
    memcpy(f.r, cpu->r, sizeof f.r);
    f.pc = cpu->pc; f.pr = cpu->pr; f.sr = cpu->sr; f.gbr = cpu->gbr;
    f.mach = cpu->mach; f.macl = cpu->macl; f.fpul = cpu->fpul; f.fpscr = cpu->fpscr;
    memcpy(f.fr, cpu->fr, sizeof f.fr); memcpy(f.xf, cpu->xf, sizeof f.xf);

    g_intevt = 0x400u + 0x20u * (unsigned)best;
    { static int n; if (getenv("PHANTOM_DC_P4_TRACE") && n++ < 50)
          printf("[P4] timer %d interrupt -> vector %08X sr=%08X\n", best, cpu->vbr + 0x600u, cpu->sr); }
    uint32_t sp_loads = sh4_sp_loads;
    g_in_irq = true; g_irq_depth++; g_irq_delivered++;
    g_irq_by_vector &= ~(1u << g_irq_depth);
    sh4_take_exception(cpu, cpu->vbr + 0x600u);
    g_irq_depth--; g_in_irq = g_irq_depth > 0;
    if ((g_tmu.tcr[best] & 0x120) == 0x120) g_tmu.refused[best]++;
    exception_continue(cpu);

    /* A lazy-FPU kernel can have run another owner while this task was
     * parked. Its RTE deliberately returns with FD=1 and that owner's FPU
     * state still live. Restoring a host snapshot here would disagree with
     * the kernel's ownership record and suppress the next lazy restore. */
    uint32_t guest_fd = cpu->sr & SR_FD;
    sh4_sp_loads = sp_loads;
    memcpy(cpu->r, f.r, sizeof f.r);
    cpu->pc = f.pc; cpu->pr = f.pr; cpu->sr = f.sr; cpu->gbr = f.gbr;
    cpu->mach = f.mach; cpu->macl = f.macl;
    if (guest_fpu) cpu->sr = (cpu->sr & ~SR_FD) | guest_fd;
    else {
        cpu->fpul = f.fpul; cpu->fpscr = f.fpscr;
        memcpy(cpu->fr, f.fr, sizeof f.fr); memcpy(cpu->xf, f.xf, sizeof f.xf);
    }
    return 1;
}
static int irq_blocked(void) {
    return g_in_irq && !((g_irq_nesting || (g_irq_by_vector >> g_irq_depth & 1u)) && g_irq_depth < IRQ_MAX_DEPTH);
}
static uint64_t g_irq_delivered = 0;
static uint64_t g_irq_reentrant = 0;   /* skipped because a handler was running */
static uint64_t g_irq_masked = 0;      /* skipped because SR.BL or SR.IMASK blocked it */
static unsigned g_irq_repeats = 0;     /* deliveries since the pending set last emptied */


void sh4_set_irq_handler(void (*handler)(SH4CPU *cpu)) {
    g_irq_handler = handler;
    printf("[IRQ] handler %s\n", handler ? "registered" : "cleared");
}

/* Which IRL level Holly is routing VBlank-IN to, per SB_IML6/4/2NRM.
 * Zero means the game has not routed it anywhere, so nothing should fire. */
static int vblank_irl_level(void) {
    const uint32_t VBL_IN = 1u << 3;
    uint32_t pend = dc_hw_get_istnrm(g_hardware);
    if (!pend)
        return 0;

    /* Whatever the game has routed, at the level it routed it to. VBlank is
     * not special - a DMA completion or an end-of-list the game is waiting on
     * has to reach it too, and waiting for the next VBlank to deliver one is
     * how a transfer that finished instantly still takes a frame. */
    if (pend & dc_hw_read32(g_hardware, SB_IML6NRM)) return 13;
    if (pend & dc_hw_read32(g_hardware, SB_IML4NRM)) return 11;
    if (pend & dc_hw_read32(g_hardware, SB_IML2NRM)) return 9;

    /* External sources - GD-ROM, AICA, modem - have their own status and mask
     * registers and are just as able to be what a game is waiting on. */
    { uint32_t ext = dc_hw_get_istext(g_hardware);
      if (ext) {
          if (ext & dc_hw_read32(g_hardware, SB_IML6EXT)) return 13;
          if (ext & dc_hw_read32(g_hardware, SB_IML4EXT)) return 11;
          if (ext & dc_hw_read32(g_hardware, SB_IML2EXT)) return 9;
      } }
    if (!(pend & VBL_IN))
        return 0;
    /* Holly's three interrupt levels are wired to SH-4 IRL 13, 11 and 9 - not
     * to 6, 4 and 2, which are just what the registers are named after. Getting
     * this wrong matters: a game that masks to IMASK=8 around video setup still
     * expects VBlank, because IRL 13 is above the mask. Treating it as level 6
     * blocked it, and the vblank wait in the middle of the mode change never
     * finished. */
    if (dc_hw_read32(g_hardware, SB_IML6NRM) & VBL_IN) return 13;
    if (dc_hw_read32(g_hardware, SB_IML4NRM) & VBL_IN) return 11;
    if (dc_hw_read32(g_hardware, SB_IML2NRM) & VBL_IN) return 9;

    /* Nothing routed. On hardware the BIOS programs these before handing
     * control to the game, and we bypass the BIOS - Crazy Taxi happens to set
     * them itself, Mushiking never touches them. Treating unrouted as "never
     * deliver" would mean such a game gets no interrupts at all, so assume the
     * mid IRL. The SR.BL and SR.IMASK checks below still do the real work of
     * keeping us out of critical sections. */
    return 11;
}

/* Frames the game is owed for time a device spent that we did not, and the
 * remainder that has not yet added up to one. */
/* The pending set as of the last delivery decision - see the back-off below. */
static uint32_t g_last_pend = 0;

static unsigned g_owed_vblanks = 0;
static uint32_t g_owed_ms = 0;

void sh4_credit_elapsed_ms(uint32_t ms) {
    /* Atelier : PHANTOM_DC_TOPS_DUS=0 ne rattrape jamais le temps des lectures. */
    static int rattrape = -1;
    if (rattrape < 0) { const char *e = getenv("PHANTOM_DC_TOPS_DUS"); rattrape = !e || atoi(e) != 0; }
    if (!rattrape) return;
    g_owed_ms += ms;
    g_owed_vblanks += g_owed_ms / 16;
    g_owed_ms %= 16;
    /* A second's worth is more than any single wait needs, and capping keeps a
     * bad length from parking us in the poll loop. */
    if (g_owed_vblanks > 60)
        g_owed_vblanks = 60;
}

uint64_t dc_aica_arm_instructions(void);   /* hal/dc_hardware.c */

void sh4_poll_irq(SH4CPU *cpu) {
    if (!g_hardware) return;
    /* ponytail: no nested interrupts. Hardware allows a handler that lowers
     * SR.IMASK to be interrupted again; we just drop the second one, which
     * costs a frame at worst. If a handler ever needs to wait on a later
     * interrupt, this guard is what deadlocks and this is where to fix it. */
    /* DCRECOMP_STACKMS=N: the recompiled call chain every N ms.
     *
     * Above the re-entrancy guard on purpose. The other samplers are driven
     * by interrupts and by read volume, and this one used to sit below the
     * guard - so all three went blind in the one case worth sampling, a run
     * stuck inside its own interrupt handler. */
    { static unsigned stick = 0; static int ms = -1; static uint64_t next;
      if (ms < 0) { const char *e = getenv("DCRECOMP_STACKMS");
                    ms = e ? atoi(e) : 0; }
      if (ms > 0 && (++stick & 0x0F) == 0) {
          uint64_t now = platform_get_ticks_ms();
          if (now >= next) {
              next = now + (uint64_t)ms;
              printf("[SAMPLE t=%llums arm7=%lluk irq=%llu reent=%llu%s] ",
                     (unsigned long long)now,
                     (unsigned long long)(dc_aica_arm_instructions() / 1000),
                     (unsigned long long)g_irq_delivered,
                     (unsigned long long)g_irq_reentrant,
                     g_in_irq ? " IN-HANDLER" : "");
              sh4_dump_native_stack("sample");
          } } }
    /* The sound processor is a separate chip and keeps running while the SH-4
     * is inside an interrupt handler, so step it above the re-entrancy guard.
     * Below it, the driver stopped dead for the whole of every handler and lost
     * most of its execution: ChuChu Rocket's spends enough time in there to
     * hold the driver to a fraction of its clock, and the driver counts Timer A
     * interrupts to sequence its own initialisation.
     *
     * These read the clock, which is the expensive part of a poll, so moving
     * them behind the tick gate below is tempting. It is wrong: it makes the
     * sound processor's response thirty-two times less prompt, and what the
     * sound path races is latency, not throughput. */
    /* DCRECOMP_TEST_POLL_WATCH=addr[,addr...]: report when a RAM word changes,
     * whatever wrote it. The store watch only sees the CPU; this also catches
     * DMA and host-side copies, at the cost of only knowing the poll it
     * happened by. DCRECOMP_TEST_POLL_WATCH_FROM_MS starts it late. */
    { static int pw = -1; static uint32_t pw_addr[8], pw_last[8]; static uint64_t pw_from;
      if (pw < 0) { const char *e = getenv("DCRECOMP_TEST_POLL_WATCH"), *f = getenv("DCRECOMP_TEST_POLL_WATCH_FROM_MS");
                    pw = 0; pw_from = f ? strtoull(f, NULL, 0) : 0;
                    while (e && *e && pw < 8) { char *end; pw_addr[pw++] = (uint32_t)strtoul(e, &end, 0) & 0x00fffffcu;
                                                e = *end == ',' ? end + 1 : NULL; } }
      if (pw && cpu->ram && (!pw_from || platform_get_ticks_ms() >= pw_from))
          for (int i = 0; i < pw; i++) {
              uint32_t v; memcpy(&v, cpu->ram + pw_addr[i], 4);
              if (v != pw_last[i]) {
                  printf("[POLL-WATCH] t=%llums %08X: %08X -> %08X pc=%08X pr=%08X\n",
                         (unsigned long long)platform_get_ticks_ms(), pw_addr[i] | 0x8c000000u,
                         pw_last[i], v, cpu->pc, cpu->pr);
                  pw_last[i] = v;
              } } }
    /* The same for video memory: PHANTOM_DC_VRAM_WATCH=offset,... (offsets in
     * the 64-bit texture area, as a TCW addresses it). */
    { static int vw = -1; static uint32_t vw_off[8], vw_last[8];
      if (vw < 0) { const char *e = getenv("PHANTOM_DC_VRAM_WATCH"); vw = 0;
                    while (e && *e && vw < 8) { char *end; vw_off[vw++] = (uint32_t)strtoul(e, &end, 0) & 0x007ffffcu;
                                                e = *end == ',' ? end + 1 : NULL; } }
      if (vw && cpu->vram)
          for (int i = 0; i < vw; i++) {
              uint32_t v; memcpy(&v, cpu->vram + vw_off[i], 4);
              if (v != vw_last[i]) {
                  printf("[VRAM-WATCH] t=%llums +%06X: %08X -> %08X pc=%08X pr=%08X\n",
                         (unsigned long long)platform_get_ticks_ms(), vw_off[i], vw_last[i], v, cpu->pc, cpu->pr);
                  vw_last[i] = v;
              } } }
    dc_g2_retire_finished(g_hardware);
    dc_aica_update(g_hardware);   /* steps the sound processor */

    if (irq_blocked()) { g_irq_reentrant++; return; }

    /* Raising is on the clock; delivering is not. With nothing pending the
     * only question is whether 16ms have passed, and asking costs a clock read
     * - so ask at the old rate. With something pending the question is whether
     * the game has unmasked, which needs no clock and wants asking every time:
     * a game masks and unmasks around every list it shares with its handler,
     * so it is unmasked for only a small part of the time and a coarse check
     * lands inside a critical section almost every time. */
    /* Raising VBlank is on the clock, and the clock is the expensive part, so
     * ask at the old rate. It has to be asked unconditionally: we raise bits a
     * game may never route or clear - a DMA completion it does not use, say -
     * and gating the clock on "nothing pending" would let one of those stop
     * VBlank for good. */

    { static unsigned tick = 0;
      if ((++tick & 0x1F) == 0) {
          /* DCRECOMP_VBLANK_POLLS=N raises VBlank every N polls instead of
           * every 16ms.
           *
           * The wall clock is the default and gives the right frame rate, but
           * it makes the machine non-repeatable: the SH-4 is compiled and
           * unpaced, so how much game work falls between two VBlanks depends
           * on host load, and a game whose behaviour turns on a race between
           * an interrupt and its own progress takes a different path every
           * run. ChuChu Rocket's tone bank load is such a race, and nothing
           * tunes while the input keeps moving. Counting polls makes runs
           * repeatable, at the cost of tying frame pace to host speed - for
           * bisecting a race, not for playing. One poll is 256 accesses. */
          static int vpolls = -1;
          if (vpolls < 0) { const char *e = getenv("DCRECOMP_VBLANK_POLLS");
                            vpolls = e ? atoi(e) : 0; }
          if (vpolls > 0) {
              static unsigned since;
              if (++since >= (unsigned)vpolls) { since = 0; dc_pvr_wait_vblank(g_hardware); }
          } else {
          uint64_t now = platform_get_ticks_ms();
          if (g_last_vblank_ms == 0) g_last_vblank_ms = now;
          if (now - g_last_vblank_ms >= 16) {  /* ~60Hz */
              g_last_vblank_ms = now;
              dc_pvr_wait_vblank(g_hardware);  /* raises SB_ISTNRM VBlank-IN */
          } else if (g_owed_vblanks && !g_in_irq && now - g_last_vblank_ms >= 4) {
              /* Les tops dus (temps d'une lecture du disque que nous faisons
               * d'un coup) sont espacés d'au moins 4 ms et jamais envoyés
               * pendant une interruption : envoyés en rafale (5 en 3 ms), l'un
               * tombait dans le traitement du précédent et la logique de dessin
               * de House of the Dead 2 se figeait, une partie sur quatre. */
              if (dc_jeu_dessine()) {
                  /* Un jeu qui dessine n'attend pas le disque : il le lit au
                   * fil de l'eau (film, musique, décor), aucun temps n'est dû.
                   * Rattraper ces lectures le faisait tourner jusqu'à quatre
                   * fois trop vite par à-coups ; à l'ouverture d'un film de
                   * Chicken Run, la bibliothèque graphique prenait deux images
                   * de retard et le jeu se figeait quand on passait le film
                   * (12/12/2026). */
                  g_owed_vblanks = 0;
              } else {
                  g_owed_vblanks--;
                  g_last_vblank_ms = now;
                  dc_pvr_wait_vblank(g_hardware);
              }
          }
          /* VBlank-out et H-Blank-in tombent à leur ligne dans l'image
           * (dc_hardware.c, interruptions de balayage). */
          dc_spg_poll(g_hardware);
          }
      } }
    if (zone_indivisible(cpu)) return;
    if (g_accurate_p4 && tmu_deliver(cpu)) return;
    if (!g_irq_handler) return;

    /* Respect the CPU's own masking. Delivering into a critical section the
     * game had closed leaves it re-entered halfway through its own bookkeeping,
     * which is exactly as broken as it sounds. SR.BL blocks everything; SR.IMASK
     * blocks any level at or below it. The interrupt stays pending and gets
     * delivered on a later poll. */
    /* Delivering is free - no clock - so it happens on every check. What we
     * are usually waiting for is not time passing but the game leaving a
     * critical section, and it enters and leaves those constantly. */
    int level = vblank_irl_level();
    if (level == 0) { g_irq_masked++; g_irq_repeats = 0; return; }
    if (cpu->sr & SR_BL) { g_irq_masked++; return; }
    if ((int)((cpu->sr & SR_IMASK) >> 4) >= level) {
        g_irq_masked++;
        /* Asked once: this runs on every masked poll, a few hundred thousand
         * times a second, and getenv walks the whole environment. */
        static int ignore = -1;
        if (ignore < 0) ignore = getenv("DCRECOMP_IGNORE_IMASK") != NULL;
        if (!ignore) return;
    }

    /* A bit nothing ever clears would otherwise be delivered on every check
     * forever, so deliveries that leave something still pending back off to
     * one in sixty-four.
     *
     * The back-off has to be keyed on *which* bits are pending, not just on
     * whether any are. Resetting only when the pending set empties means a
     * single stuck bit - a DMA completion the game does not route, say - holds
     * the counter up for good, and then everything else is throttled with it,
     * including whatever the game is actually waiting for. That cost ChuChu
     * Rocket its tone bank: the sound library reuses one descriptor for the
     * driver and the sample bank, and the release that frees it comes from an
     * interrupt. Throttled, that interrupt arrived 451ms late, the bank load
     * found the descriptor still busy, and sound init failed.
     *
     * So: any change in the pending set is new work and gets delivered at
     * once. Only an unchanging set backs off. */
    { uint32_t pend_now = dc_hw_get_istnrm(g_hardware) ^ dc_hw_get_istext(g_hardware);
      if (pend_now != g_last_pend) { g_last_pend = pend_now; g_irq_repeats = 0; } }
    if (g_irq_repeats > 8 && (g_irq_repeats & 0x3F))
        { g_irq_repeats++; return; }
    g_irq_repeats++;

    int guest_fpu = g_instruction_exceptions;
    SH4IrqFrame f;
    memcpy(f.r, cpu->r, sizeof f.r);
    f.pc = cpu->pc; f.pr = cpu->pr; f.sr = cpu->sr; f.gbr = cpu->gbr;
    f.mach = cpu->mach; f.macl = cpu->macl;
    f.fpul = cpu->fpul; f.fpscr = cpu->fpscr;
    memcpy(f.fr, cpu->fr, sizeof f.fr);
    memcpy(f.xf, cpu->xf, sizeof f.xf);

    /* Where is the game actually spending its time? Set DCRECOMP_STACKEVERY=N
     * and every Nth interrupt prints the recompiled call chain it interrupted.
     * A game that has stopped making progress shows the same chain every time. */
    { static int every = -1, n = 0;
      if (every < 0) { const char *e = getenv("DCRECOMP_STACKEVERY");
                       every = e ? atoi(e) : 0; }
      if (every > 0 && (++n % every) == 0) sh4_dump_native_stack("irq"); }

    uint32_t sp_loads = sh4_sp_loads;
    g_irq_level = level;
    g_in_irq = true; g_irq_depth++;
    g_irq_by_vector &= ~(1u << g_irq_depth);
    if (g_irq_nesting)
        cpu->sr = (cpu->sr & ~(SR_IMASK | SR_BL)) | ((uint32_t)level << 4) | SR_MD;
    g_irq_delivered++;
    g_irq_handler(cpu);
    g_irq_depth--; g_in_irq = g_irq_depth > 0;
    exception_continue(cpu);

    /* Match TMU delivery: in WinCE the guest owns lazy FPU state and FD. */
    uint32_t guest_fd = cpu->sr & SR_FD;
    sh4_sp_loads = sp_loads;
    memcpy(cpu->r, f.r, sizeof f.r);
    cpu->pc = f.pc; cpu->pr = f.pr; cpu->sr = f.sr; cpu->gbr = f.gbr;
    cpu->mach = f.mach; cpu->macl = f.macl;
    if (guest_fpu) cpu->sr = (cpu->sr & ~SR_FD) | guest_fd;
    else {
        cpu->fpul = f.fpul; cpu->fpscr = f.fpscr;
        memcpy(cpu->fr, f.fr, sizeof f.fr);
        memcpy(cpu->xf, f.xf, sizeof f.xf);
    }
}

/* LDC Rm,SR in code translated with --irq-on-sr. Lowering SR.IMASK or
 * clearing SR.BL with something pending is where the SH-4 takes it. Polling
 * only on memory accesses misses it when the unmasked stretch has none -
 * Grandia II retries a full DMA queue with interrupts masked inside the call
 * and unmasked only in the caller's few register-only instructions, so the
 * completion interrupt that frees the queue was never delivered. */
/* RTE: the bank switch, but nothing delivered yet. When the RTE ends a
 * thread switch the registers are already the next thread's while this host
 * stack is still the old one's, until the dispatcher sees the new stack and
 * changes fibers. An interrupt taken in between ran on the wrong fiber;
 * Grandia II's task scheduler then saved its context there and later replayed
 * a finished switch. What is pending is taken at the next memory access. */
uint32_t sh4_rte_count, sh4_rte_pc, sh4_rte_sp;

void sh4_sr_restored(SH4CPU *cpu, uint32_t old_sr) {
    /* Le dernier RTE vraiment exécuté : où il est allé, sur quelle pile. */
    sh4_rte_count++; sh4_rte_pc = cpu->pc; sh4_rte_sp = cpu->r[15];
    if (g_instruction_exceptions) g_guest_return_kind = GUEST_RETURN_RTE;
    if (g_accurate_p4 && ((old_sr ^ cpu->sr) & SR_RB)) swap_banks(cpu);
}

void sh4_sr_written(SH4CPU *cpu, uint32_t old_sr) {
    /* SR.RB selects which bank r0-r7 name; the translated code always uses
     * cpu->r, so a change of bank is a swap with the other one. */
    if (g_accurate_p4 && ((old_sr ^ cpu->sr) & SR_RB)) swap_banks(cpu);
    if (irq_blocked() || !g_hardware) return;
    int unmasked = (cpu->sr & SR_IMASK) < (old_sr & SR_IMASK) ||
                   ((old_sr & SR_BL) && !(cpu->sr & SR_BL));
    if (unmasked && (dc_hw_get_istnrm(g_hardware) | dc_hw_get_istext(g_hardware)))
        sh4_poll_irq(cpu);
}

DCHardware *sh4_get_hardware(void) {
    return g_hardware;
}

void sh4_set_hardware(DCHardware *hw) {
    g_hardware = hw;
}

void sh4_set_cpu_ref(SH4CPU *cpu) {
    g_cpu_ref = cpu;
}

uint8_t *sh4_get_ram_ptr(void) {
    return g_cpu_ref ? g_cpu_ref->ram : NULL;
}

uint8_t *sh4_get_vram_ptr(void) {
    return g_cpu_ref ? g_cpu_ref->vram : NULL;
}

uint32_t sh4_get_vram_capacity(void) {
    static int reserve = -1;
    if (reserve < 0) reserve = getenv("PHANTOM_DC_TEXTURE_RESERVE") != NULL;
    return reserve ? 2u * DC_VRAM_SIZE : DC_VRAM_SIZE;
}

uint8_t *sh4_get_aica_ram_ptr(void) {
    return g_cpu_ref ? g_cpu_ref->aica_ram : NULL;
}

/* Words the sound driver would have published. Overriding the read rather than
 * writing sound RAM keeps the value out of reach of the DMA that uploads the
 * driver, which lands on top of it. */
#define AICA_PUBLISHED_MAX 8
static struct { uint32_t offset, value, after_ms; } g_aica_published[AICA_PUBLISHED_MAX];
static int g_aica_published_n = 0;

/* When the sound processor was let go, and how long the driver takes to have
 * something to say. A hundred milliseconds is six frames: long enough for the
 * game to go round its wait loop with interrupts open, which is what it is
 * really there for, and short enough that nobody notices. */
static uint64_t g_aica_arm_released_ms = 0;

#define STUBBED_MAX 16
static struct { uint32_t addr, value; } g_stubbed[STUBBED_MAX];
static int g_stubbed_n = 0;

void sh4_stub_function(uint32_t addr, uint32_t value) {
    if (g_stubbed_n >= STUBBED_MAX)
        return;
    g_stubbed[g_stubbed_n].addr = addr & 0x1FFFFFFF;
    g_stubbed[g_stubbed_n].value = value;
    g_stubbed_n++;
    printf("[STUB] func_%08X answered with %u instead of run\n", addr, value);
}

bool sh4_stubbed_function(uint32_t addr, uint32_t *value) {
    addr &= 0x1FFFFFFF;
    for (int i = 0; i < g_stubbed_n; i++)
        if (g_stubbed[i].addr == addr) {
            *value = g_stubbed[i].value;
            return true;
        }
    return false;
}

/* The pair a register number names: even is this bank, odd is the other. */
static float *fmov_pair(SH4CPU *cpu, int n) {
    return (n & 1) ? &cpu->xf[n & 0xE] : &cpu->fr[n & 0xE];
}

void sh4_fmov_reg(SH4CPU *cpu, int n, int m) {
    if (cpu->fpscr & FPSCR_SZ) {
        float *d = fmov_pair(cpu, n), *s = fmov_pair(cpu, m);
        d[0] = s[0];
        d[1] = s[1];
    } else {
        cpu->fr[n] = cpu->fr[m];
    }
}

void sh4_fmov_load(SH4CPU *cpu, int n, uint32_t addr) {
    if (cpu->fpscr & FPSCR_SZ) {
        float *d = fmov_pair(cpu, n);
        d[0] = sh4_read_float(cpu, addr);
        d[1] = sh4_read_float(cpu, addr + 4);
    } else {
        cpu->fr[n] = sh4_read_float(cpu, addr);
    }
}

void sh4_fmov_store(SH4CPU *cpu, int m, uint32_t addr) {
    if (cpu->fpscr & FPSCR_SZ) {
        float *s = fmov_pair(cpu, m);
        sh4_write_float(cpu, addr, s[0]);
        sh4_write_float(cpu, addr + 4, s[1]);
    } else {
        sh4_write_float(cpu, addr, cpu->fr[m]);
    }
}

void sh4_fmov_load_inc(SH4CPU *cpu, int n, int m) {
    uint32_t addr = cpu->r[m];
    /* Bounded, opt-in observation of the guest's transfer mode. In particular,
     * a scalar caller entered with SZ=1 advances its address register twice as
     * far. Do not repair that state here: the original guest mode is evidence. */
    { static int initialized, sz = -1; static uint32_t from, to; static unsigned lines;
      if (!initialized) {
          const char *a = getenv("DCRECOMP_TRACE_FMOV_FROM");
          const char *b = getenv("DCRECOMP_TRACE_FMOV_TO");
          const char *c = getenv("DCRECOMP_TRACE_FMOV_SZ");
          from = a ? (uint32_t)strtoul(a, NULL, 0) : 0;
          to = b ? (uint32_t)strtoul(b, NULL, 0) : from;
          if (c) sz = atoi(c) != 0;
          initialized = 1;
      }
      if (from && cpu->pc >= from && cpu->pc <= to && lines < 128 &&
          (sz < 0 || sz == ((cpu->fpscr & FPSCR_SZ) != 0))) {
          lines++;
          fprintf(stderr, "[FMOV-INC] pc=%08X pr=%08X fpscr=%08X fr=%d base=r%d address=%08X step=%u\n",
                  cpu->pc, cpu->pr, cpu->fpscr, n, m, addr, (cpu->fpscr & FPSCR_SZ) ? 8u : 4u);
      }
    }
    sh4_fmov_load(cpu, n, addr);
    cpu->r[m] += (cpu->fpscr & FPSCR_SZ) ? 8 : 4;
}

void sh4_fmov_store_dec(SH4CPU *cpu, int m, int n) {
    cpu->r[n] -= (cpu->fpscr & FPSCR_SZ) ? 8 : 4;
    sh4_fmov_store(cpu, m, cpu->r[n]);
}

/* A host memory read may run a synchronous MMU handler, which can suspend
 * this frame, run another guest task and leave its FPU state live. Stage
 * memory values in this frame, then let the kernel restore this task before
 * touching FR. The poll flag also belongs to this frame, so other fibers
 * remain interruptible while it is suspended. */
static unsigned fmov_load_staged(SH4CPU *cpu, int n, uint32_t addr,
                                 uint32_t pc, int slot, bool *poll_due) {
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    unsigned size = (cpu->fpscr & FPSCR_SZ) ? 8u : 4u;
    uint32_t words[2];
    words[0] = sh4_read32_noirq(cpu, addr, poll_due);
    if (size == 8u) words[1] = sh4_read32_noirq(cpu, addr + 4u, poll_due);
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    float *dest = size == 8u ? fmov_pair(cpu, n) : &cpu->fr[n];
    memcpy(dest, words, size);
    return size;
}

static unsigned fmov_store_staged(SH4CPU *cpu, int m, uint32_t addr,
                                  uint32_t pc, int slot) {
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    unsigned size = (cpu->fpscr & FPSCR_SZ) ? 8u : 4u;
    uint32_t words[2];
    const float *source = size == 8u ? fmov_pair(cpu, m) : &cpu->fr[m];
    memcpy(words, source, size);
    sh4_write32(cpu, addr, words[0]);
    if (size == 8u) sh4_write32(cpu, addr + 4u, words[1]);
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    return size;
}

void sh4_fmov_load_at(SH4CPU *cpu, int n, uint32_t addr, uint32_t pc, int slot) {
    bool poll_due = false;
    fmov_load_staged(cpu, n, addr, pc, slot, &poll_due);
    if (poll_due) sh4_poll_irq(cpu);
}

void sh4_fmov_load_inc_at(SH4CPU *cpu, int n, int m, uint32_t pc, int slot) {
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    uint32_t addr = cpu->r[m];
    bool poll_due = false;
    unsigned size = fmov_load_staged(cpu, n, addr, pc, slot, &poll_due);
    cpu->r[m] = addr + size;
    if (poll_due) sh4_poll_irq(cpu);
}

void sh4_fmov_store_at(SH4CPU *cpu, int m, uint32_t addr, uint32_t pc, int slot) {
    fmov_store_staged(cpu, m, addr, pc, slot);
}

void sh4_fmov_store_dec_at(SH4CPU *cpu, int m, int n, uint32_t pc, int slot) {
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    uint32_t addr = cpu->r[n] - ((cpu->fpscr & FPSCR_SZ) ? 8u : 4u);
    fmov_store_staged(cpu, m, addr, pc, slot);
    cpu->r[n] = addr;
}

void sh4_fpu_load_sys_at(SH4CPU *cpu, int n, int fpscr, uint32_t pc, int slot) {
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    uint32_t addr = cpu->r[n];
    bool poll_due = false;
    uint32_t value = sh4_read32_noirq(cpu, addr, &poll_due);
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    if (fpscr) sh4_set_fpscr(cpu, value); else cpu->fpul = value;
    cpu->r[n] = addr + 4u;
    if (poll_due) sh4_poll_irq(cpu);
}

void sh4_fpu_store_sys_at(SH4CPU *cpu, int n, int fpscr, uint32_t pc, int slot) {
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    uint32_t addr = cpu->r[n] - 4u;
    uint32_t value = fpscr ? cpu->fpscr : cpu->fpul;
    sh4_write32(cpu, addr, value);
    if (cpu->sr & SR_FD) sh4_fpu_disabled(cpu, pc, slot);
    cpu->r[n] = addr;
}

/* DIV1 Rm,Rn, straight out of the SH-4 manual. Q and M live in SR; each step
 * shifts the dividend left through T, then adds or subtracts the divisor
 * depending on the previous Q and on M, and recomputes Q from whether that
 * carried. T ends up as (Q == M), which is what the next step shifts in. */
void sh4_div1(SH4CPU *cpu, int n, int m) {
    uint32_t divisor = cpu->r[m];
    unsigned old_q = (cpu->sr & SR_Q) ? 1u : 0u;
    unsigned mbit  = (cpu->sr & SR_M) ? 1u : 0u;
    unsigned q     = (cpu->r[n] & 0x80000000u) ? 1u : 0u;
    unsigned carry;
    uint32_t before;

    cpu->r[n] = (cpu->r[n] << 1) | ((cpu->sr & SR_T) ? 1u : 0u);

    before = cpu->r[n];
    if (old_q == mbit) {
        cpu->r[n] -= divisor;
        carry = (cpu->r[n] > before) ? 1u : 0u;
    } else {
        cpu->r[n] += divisor;
        carry = (cpu->r[n] < before) ? 1u : 0u;
    }

    /* The manual writes the new Q as four cases on (old_q, M, Q). Written out,
     * the dependence on old_q cancels and what is left is Q ^ carry ^ M. */
    q = q ^ carry ^ mbit;

    if (q) cpu->sr |= SR_Q; else cpu->sr &= ~SR_Q;
    if (q == mbit) cpu->sr |= SR_T; else cpu->sr &= ~SR_T;
}

void sh4_frchg(SH4CPU *cpu) {
    sh4_set_fpscr(cpu, cpu->fpscr ^ FPSCR_FR);
}

void sh4_aica_arm_released(void) {
    g_aica_arm_released_ms = platform_get_ticks_ms();
    if (!g_aica_arm_released_ms)
        g_aica_arm_released_ms = 1;
}

static int aica_driver_up_for(uint32_t ms) {
    return g_aica_arm_released_ms &&
           platform_get_ticks_ms() - g_aica_arm_released_ms >= ms;
}

void sh4_aica_publish(uint32_t offset, uint32_t value, uint32_t after_ms) {
    if (g_aica_published_n >= AICA_PUBLISHED_MAX)
        return;
    g_aica_published[g_aica_published_n].offset = offset;
    g_aica_published[g_aica_published_n].value = value;
    g_aica_published[g_aica_published_n].after_ms = after_ms;
    g_aica_published_n++;
    printf("[AICA] sound RAM +0x%X reads as 0x%08X, %ums after the processor "
           "starts (driver stub)\n", offset, value, after_ms);
}

uint32_t sh4_get_ram_size(void) {
    return g_cpu_ref ? g_cpu_ref->ram_size : 0;
}

uint32_t sh4_get_ram_mask(void) {
    return g_cpu_ref ? g_cpu_ref->ram_mask : 0;
}

uint32_t sh4_get_dmac_reg(int idx) {
    if (!g_cpu_ref || idx < 0 || idx >= 17) return 0;
    return g_cpu_ref->dmac_regs[idx];
}

void sh4_dmac_complete_ch2(uint32_t bytes) {
    if (!g_cpu_ref) return;
    g_cpu_ref->dmac_regs[8] += bytes;
    g_cpu_ref->dmac_regs[10] = 0;
    g_cpu_ref->dmac_regs[11] |= 2u;
}

static uint8_t *memo_allocate_ram(SH4CPU *cpu, uint32_t size);
static void memo_free_ram(SH4CPU *cpu);
void sh4_mmu_cache_bind(SH4CPU *cpu);

void sh4_init_ex(SH4CPU *cpu, uint32_t ram_size) {
    sh4_install_crash_handler();
    memset(cpu, 0, sizeof(SH4CPU));
    refresh_fast_writes();

    /* Set RAM size and mask */
    cpu->ram_size = ram_size;
    cpu->ram_mask = ram_size - 1;

    /* Allocate memory regions */
    cpu->ram = memo_allocate_ram(cpu, ram_size);
    /* PHANTOM_DC_TLB_DISABLE=1 : traduction complète à chaque accès. */
    sh4_mmu_cache_bind(getenv("PHANTOM_DC_TLB_DISABLE") || getenv("DCRECOMP_TEST_WATCH_READ") ? NULL : cpu);
    cpu->vram = (uint8_t *)calloc(1, sh4_get_vram_capacity());
    cpu->aica_ram = (uint8_t *)calloc(1, DC_AICA_SIZE);

    if (!cpu->ram || !cpu->vram || !cpu->aica_ram) {
        fprintf(stderr, "FATAL: Failed to allocate memory (RAM=%uMB)\n",
                ram_size / (1024 * 1024));
        exit(1);
    }

    printf("[SH4] Allocated %uMB RAM, %uMB VRAM, %uMB AICA\n",
           ram_size / (1024 * 1024),
           sh4_get_vram_capacity() / (1024 * 1024),
           DC_AICA_SIZE / (1024 * 1024));

    sh4_reset(cpu);
}

void sh4_init(SH4CPU *cpu) {
    sh4_init_ex(cpu, DC_RAM_SIZE);
}

void sh4_reset(SH4CPU *cpu) {
    /* Reset registers to power-on defaults */
    memset(cpu->r, 0, sizeof(cpu->r));
    memset(cpu->r_bank, 0, sizeof(cpu->r_bank));

    cpu->sr = 0x700000F0;   /* MD=1, RB=1, BL=1, IMASK=0xF */
    cpu->gbr = 0;
    cpu->vbr = 0;
    cpu->mach = 0;
    cpu->macl = 0;
    cpu->pr = 0;
    cpu->pc = GAME_LOAD_ADDR;

    /* FPU defaults */
    cpu->fpscr = 0x00040001; /* DN=1, RM=nearest */

    /* QACR defaults: route SQ0/SQ1 to TA FIFO area (0x10000000) */
    cpu->qacr[0] = 0x10;
    cpu->qacr[1] = 0x10;
    cpu->fpul = 0;
    memset(cpu->fr, 0, sizeof(cpu->fr));
    memset(cpu->xf, 0, sizeof(cpu->xf));

    /* Stack pointer */
    cpu->r[15] = 0x8C00F400;

    cpu->running = true;
    cpu->cycles = 0;
    cpu->delay_slot = 0;

    /* MMU starts disabled */
    cpu->mmucr = 0;
    cpu->pteh = cpu->ptel = cpu->ttb = cpu->tea = cpu->ptea = cpu->expevt = 0;
    sh4_mmu_exception_hook = mmu_exception;

    printf("[MMU] Initialized (heuristic P0/P3 -> RAM mapping active)\n");
}

void sh4_destroy(SH4CPU *cpu) {
    sh4_mmu_cache_bind(NULL);
    memo_free_ram(cpu);
    free(cpu->vram);
    free(cpu->aica_ram);
    cpu->ram = NULL;
    cpu->vram = NULL;
    cpu->aica_ram = NULL;
}

/* ========== Memory Access ========== */

/* MMU primitives: device-independent; no speculative exception retry. */
#if defined(__SSE2__)
#include <emmintrin.h>
#endif
static int mmu_register(SH4CPU *cpu, uint32_t address, int write, uint32_t *value) {
    uint32_t addr;
    if (address >= 0xFF000000u && address <= 0xFF00003Fu) addr = address;
    else if ((address >= 0x1F000000u && address <= 0x1F00003Fu && !(cpu->mmucr & 1u)) ||
             (address >= 0x9F000000u && address <= 0x9F00003Fu) ||
             (address >= 0xBF000000u && address <= 0xBF00003Fu))
        addr = (address & 0x1FFFFFFFu) | 0xE0000000u;
    else return 0;
    uint32_t *reg = NULL, mask = UINT32_MAX;
    switch (addr) {
    case 0xFF000000u: reg = &cpu->pteh; mask = 0xFFFFFCFFu; break;
    case 0xFF000004u: reg = &cpu->ptel; mask = 0x1FFFFDFFu; break;
    case 0xFF000008u: reg = &cpu->ttb; break;
    case 0xFF00000Cu: reg = &cpu->tea; break;
    case 0xFF000034u: reg = &cpu->ptea; mask = 0xFu; break;
    case 0xFF000024u: reg = &cpu->expevt; mask = 0xFFFu; break;
    case 0xFF000010u: reg = &cpu->mmucr; mask = 0xFCFCFF05u; break;
    default: return 0;
    }
    if ((cpu->mmucr & 1u) && !(cpu->sr & SR_MD))
        sh4_mmu_abort(cpu, address, write ? SH4_MMU_WRITE : SH4_MMU_READ, SH4_MMU_BAD_ADDRESS);
    if (write) {
        uint32_t next = *value & mask;
        if (addr == 0xFF000010u && (next & 4u)) {
            for (unsigned i=0;i<64;i++) { cpu->utlb_addr[i] &= ~0x100u; cpu->utlb_data1[i] &= ~0x100u; }
            next &= ~4u;
        }
        *reg = next;
    } else *value = *reg;
    return 1;
}

static void mmu_cache_changed(SH4CPU *cpu, unsigned index);
void sh4_ldtlb(SH4CPU *cpu) {
    if (!(cpu->sr & SR_MD)) {
        cpu->expevt = 0x180u;
        fprintf(stderr, "[MMU] LDTLB in user mode pc=%08X; exception/retry unavailable\n", cpu->pc);
        exit(1);
    }
    unsigned index = (cpu->mmucr >> 10) & 63u;
    /* Atelier : PHANTOM_DC_LDTLB_TRACE=1, chaque page chargée (virtuelle -> physique). */
    { static int t = -1; if (t < 0) t = getenv("PHANTOM_DC_LDTLB_TRACE") != NULL;
      if (t) fprintf(stderr, "[LDTLB] %08X -> %08X\n", cpu->pteh & 0xFFFFFC00u, cpu->ptel & 0x1FFFFC00u); }
    cpu->utlb_addr[index] = (cpu->pteh & 0xFFFFFCFFu) | (cpu->ptel & 0x100u) | ((cpu->ptel & 4u) << 7);
    cpu->utlb_data1[index] = cpu->ptel & 0x1FFFFDFFu;
    cpu->utlb_data2[index] = cpu->ptea & 0xFu;
    mmu_cache_changed(cpu, index);
}

static int mmu_matches(SH4CPU *cpu, unsigned i, uint32_t addr, uint32_t *page_mask) {
    uint32_t address = cpu->utlb_addr[i], data = cpu->utlb_data1[i];
    if (!(address & 0x100u)) return 0;
    unsigned sz = ((data >> 6) & 2u) | ((data >> 4) & 1u);
    static const uint32_t masks[4] = {0xFFFFFC00u, 0xFFFFF000u, 0xFFFF0000u, 0xFFF00000u};
    uint32_t mask = masks[sz];
    if ((addr & mask) != (address & mask)) return 0;
    int need_asid = !(data & 2u) && (!(cpu->sr & SR_MD) || !(cpu->mmucr & 0x100u));
    if (need_asid && (address & 255u) != (cpu->pteh & 255u)) return 0;
    *page_mask = mask;
    return 1;
}

/* Traductions réussies de l'UTLB, par page de 4 Ko. Sous Windows CE, chaque
 * accès du jeu passait par une recherche dans les 64 entrées (un cinquième du
 * temps de Sega Rally 2, 12/12/2026). Ce n'est qu'un raccourci vers le même
 * résultat : la case n'est remplie qu'après une recherche complète réussie,
 * par la seule entrée qui puisse répondre dans cette page et ce contexte
 * (ASID, mode, SV). Elle ne sert que si cette entrée est restée la même, et
 * toute nouvelle entrée efface les cases des pages qu'elle couvre : une
 * correspondance double est donc toujours vue. URC avance comme avant.
 * Seul le processeur du jeu s'en sert, jamais ses copies. */
typedef struct { uint32_t tag, address, data, physical; uint8_t *host; uint32_t index, writable; } MmuCacheSlot;
#define MMU_CACHE_SLOTS 256u
static MmuCacheSlot g_mmu_cache[MMU_CACHE_SLOTS];
static SH4CPU *g_mmu_cache_cpu;

/* À appeler après un changement de l'UTLB fait sans passer par les fonctions
 * de ce bloc (reprise d'un état). */
void sh4_mmu_cache_flush(void) { for (unsigned i = 0; i < MMU_CACHE_SLOTS; i++) g_mmu_cache[i].tag = 0; }
/* cpu nul : pas de raccourci. */
void sh4_mmu_cache_bind(SH4CPU *cpu) { g_mmu_cache_cpu = cpu; sh4_mmu_cache_flush(); }

static inline void mmu_advance_urc(SH4CPU *cpu) {
    unsigned urc = (((cpu->mmucr >> 10) & 63u) + 1u) & 63u;
    if (urc == ((cpu->mmucr >> 18) & 63u)) urc = 0;
    cpu->mmucr = (cpu->mmucr & ~0xFC00u) | (urc << 10);
}

static inline uint32_t mmu_cache_tag(const SH4CPU *cpu, uint32_t addr) {
    return (addr >> 12) | ((cpu->pteh & 255u) << 20) | (((cpu->sr >> 30) & 1u) << 28)
         | (((cpu->mmucr >> 8) & 1u) << 29) | 0x80000000u;
}

static inline MmuCacheSlot *mmu_cache_find(SH4CPU *cpu, uint32_t addr) {
    MmuCacheSlot *slot = &g_mmu_cache[(addr >> 12) & (MMU_CACHE_SLOTS - 1u)];
    if (cpu != g_mmu_cache_cpu || slot->tag != mmu_cache_tag(cpu, addr) ||
        cpu->utlb_addr[slot->index] != slot->address || cpu->utlb_data1[slot->index] != slot->data) return NULL;
    return slot;
}

/* Après une recherche complète réussie de addr. Rien n'est gardé si l'entrée
 * est une page de 1 Ko, ou si une autre peut répondre dans ces 4 Ko. */
static void mmu_cache_fill(SH4CPU *cpu, uint32_t addr) {
    static const uint32_t masks[4] = {0xFFFFF000u, 0xFFFFF000u, 0xFFFF0000u, 0xFFF00000u};
    if (cpu != g_mmu_cache_cpu) return;
    int index = -1;
    for (unsigned i = 0; i < 64; i++) {
        uint32_t address = cpu->utlb_addr[i], data = cpu->utlb_data1[i];
        unsigned sz = ((data >> 6) & 2u) | ((data >> 4) & 1u);
        if (!(address & 0x100u) || ((address ^ addr) & masks[sz])) continue;
        if (!(data & 2u) && (!(cpu->sr & SR_MD) || !(cpu->mmucr & 0x100u)) && ((address ^ cpu->pteh) & 255u)) continue;
        if (index >= 0 || !sz) return;
        index = (int)i;
    }
    if (index < 0) return;
    uint32_t data = cpu->utlb_data1[index];
    unsigned sz = ((data >> 6) & 2u) | ((data >> 4) & 1u);
    uint32_t physical = ((data & 0x1FFFFC00u & masks[sz]) | (addr & ~masks[sz])) & ~4095u;
    MmuCacheSlot *slot = &g_mmu_cache[(addr >> 12) & (MMU_CACHE_SLOTS - 1u)];
    slot->tag = mmu_cache_tag(cpu, addr);
    slot->address = cpu->utlb_addr[index]; slot->data = data;
    slot->physical = physical; slot->index = (uint32_t)index;
    slot->writable = (data & 0x20u) && (data & 4u);
    /* Même image de la RAM que sh4_ram_pointer, pour toute la page. */
    uint32_t offset = physical & cpu->ram_mask;
    slot->host = cpu->ram && physical - DC_RAM_BASE < 0x04000000u && cpu->ram_size >= 4096u &&
                 offset <= cpu->ram_size - 4096u ? cpu->ram + offset : NULL;
}

/* L'entrée `index` vient de changer. */
static void mmu_cache_changed(SH4CPU *cpu, unsigned index) {
    uint32_t address = cpu->utlb_addr[index];
    if (cpu != g_mmu_cache_cpu || !(address & 0x100u)) return;
    if (cpu->utlb_data1[index] & 0x80u) sh4_mmu_cache_flush(); /* 64 Ko, 1 Mo */
    else g_mmu_cache[(address >> 12) & (MMU_CACHE_SLOTS - 1u)].tag = 0;
}

static void mmu_utlb_addr_write(SH4CPU *cpu, uint32_t address, uint32_t value) {
    unsigned index = (address >> 8) & 63u;
    if (address & 0x80u) {
        int matched = -1;uint32_t unused;
        for(unsigned i=0;i<64;i++) if(mmu_matches(cpu,i,value,&unused)) {
            if(matched>=0) sh4_mmu_abort(cpu,value,SH4_MMU_WRITE,SH4_MMU_MULTIPLE_HIT);
            matched=(int)i;
        }
        if(matched<0) return;
        index=(unsigned)matched;
        cpu->utlb_addr[index] = (cpu->utlb_addr[index] & ~0x300u) | (value & 0x300u);
    } else cpu->utlb_addr[index] = value;
    cpu->utlb_data1[index] = (cpu->utlb_data1[index] & ~0x104u) | (value & 0x100u) | ((value >> 7) & 4u);
    mmu_cache_changed(cpu, index);
}

static void mmu_utlb_data_write(SH4CPU *cpu, unsigned index, uint32_t value) {
    cpu->utlb_data1[index] = value & 0x1FFFFDFFu;
    cpu->utlb_addr[index] = (cpu->utlb_addr[index] & ~0x300u) | (value & 0x100u) | ((value & 4u) << 7);
    mmu_cache_changed(cpu, index);
}

static __attribute__((noinline)) Sh4MmuResult mmu_lookup_scalar(SH4CPU *cpu, uint32_t addr, Sh4MmuAccess access, uint32_t *physical) {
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

#if defined(__SSE2__)
/* Keep the crowded-page refinement out of the common sparse lookup's
 * register allocation. Constant group indices avoid a second scan with
 * variable shifts. This rejects only impossible small-page candidates;
 * every surviving entry still takes the complete mmu_matches check. */
static __attribute__((noinline)) uint64_t mmu_refine_candidates(SH4CPU *cpu, uint32_t addr, uint64_t candidates) {
    const __m128i small_mask = _mm_set1_epi32((int)0xFFFFF000u);
    const __m128i small_wanted = _mm_set1_epi32((int)(addr & 0xFFFFF000u));
    const __m128i big_bit = _mm_set1_epi32(0x80u), zero = _mm_setzero_si128();
    #pragma clang loop unroll(full)
    for (unsigned first = 0; first < 64; first += 4) {
        unsigned bits = (unsigned)((candidates >> first) & 15u);
        if (!bits) continue;
        __m128i address = _mm_loadu_si128((const __m128i *)(cpu->utlb_addr + first));
        __m128i data = _mm_loadu_si128((const __m128i *)(cpu->utlb_data1 + first));
        __m128i small = _mm_cmpeq_epi32(_mm_and_si128(data, big_bit), zero);
        __m128i same = _mm_cmpeq_epi32(_mm_and_si128(address, small_mask), small_wanted);
        unsigned reject = (unsigned)_mm_movemask_ps(_mm_castsi128_ps(_mm_andnot_si128(same, small)));
        candidates &= ~((uint64_t)reject << first);
    }
    return candidates;
}
#endif

static Sh4MmuResult mmu_lookup(SH4CPU *cpu, uint32_t addr, Sh4MmuAccess access, uint32_t *physical) {
#if defined(__SSE2__)
    /* Every supported page size includes VPN[31:20]. A valid entry with
     * different high VPN bits cannot match. This is only a necessary
     * condition: candidates still take the unchanged full test below.
     * Read the current arrays on every call; never cache a translation or
     * a previous successful match. Direct UTLB writes therefore need no
     * extra invalidation machinery. */
    const __m128i coarse_mask = _mm_set1_epi32((int)0xFFF00100u);
    const __m128i wanted = _mm_set1_epi32((int)((addr & 0xFFF00000u) | 0x100u));
    __m128i entries_b0 = _mm_loadu_si128((const __m128i *)(cpu->utlb_addr + 0));
    unsigned bits_b0 = (unsigned)_mm_movemask_ps(_mm_castsi128_ps(
        _mm_cmpeq_epi32(_mm_and_si128(entries_b0, coarse_mask), wanted)));
    __m128i entries_b60 = _mm_loadu_si128((const __m128i *)(cpu->utlb_addr + 60));
    unsigned bits_b60 = (unsigned)_mm_movemask_ps(_mm_castsi128_ps(
        _mm_cmpeq_epi32(_mm_and_si128(entries_b60, coarse_mask), wanted)));
    unsigned urc = (((cpu->mmucr >> 10) & 63u) + 1u) & 63u;
    if (urc == ((cpu->mmucr >> 18) & 63u)) urc = 0;
    cpu->mmucr = (cpu->mmucr & ~0xFC00u) | (urc << 10);
    int index = -1;
    uint32_t page_mask = 0;
    uint64_t candidates = ((uint64_t)bits_b0 << 0) | ((uint64_t)bits_b60 << 60);
    for (unsigned first = 4; first < 60; first += 4) {
        __m128i entries = _mm_loadu_si128((const __m128i *)(cpu->utlb_addr + first));
        __m128i same = _mm_cmpeq_epi32(_mm_and_si128(entries, coarse_mask), wanted);
        unsigned bits = (unsigned)_mm_movemask_ps(_mm_castsi128_ps(same));
        candidates |= (uint64_t)bits << first;
    }
    /* A crowded 1 MiB region can contain dozens of unrelated small pages.
     * Refine those groups using VPN[31:12] only for 1/4 KiB entries. Large
     * pages keep the coarse filter; full scalar checks below still decide
     * size, ASID, sharing, permissions and multiple hits. No state is cached. */
    if (candidates & (candidates - 1u))
        candidates = mmu_refine_candidates(cpu, addr, candidates);
    while (candidates) {
        unsigned i = (unsigned)__builtin_ctzll(candidates);
        candidates &= candidates - 1u;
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
#else
    return mmu_lookup_scalar(cpu, addr, access, physical);
#endif
}

Sh4MmuResult sh4_mmu_translate(SH4CPU *cpu, uint32_t addr, Sh4MmuAccess access, uint32_t *physical) {
    /* Keep the legacy non-MMU alias path unchanged; the new protection
     * checks apply when the guest explicitly enables translation. */
    if (!(cpu->mmucr & 1u)) { *physical=addr & 0x1FFFFFFFu; return SH4_MMU_OK; }
    if (!(cpu->sr & SR_MD) && addr >= 0x80000000u) return SH4_MMU_BAD_ADDRESS;
    if (addr >= 0xE0000000u) return SH4_MMU_BAD_ADDRESS;
    if (addr >= 0x80000000u && addr < 0xC0000000u) {
        *physical = addr & 0x1FFFFFFFu;
        return SH4_MMU_OK;
    }
    return mmu_lookup(cpu, addr, access, physical);
}

static uint32_t mmu_event(Sh4MmuAccess access, Sh4MmuResult result) {
    return result == SH4_MMU_MISS ? (access == SH4_MMU_WRITE ? 0x60u : 0x40u) :
           result == SH4_MMU_PROTECTION ? (access == SH4_MMU_WRITE ? 0xC0u : 0xA0u) :
           result == SH4_MMU_FIRST_WRITE ? 0x80u :
           result == SH4_MMU_MULTIPLE_HIT ? 0x140u :
           access == SH4_MMU_WRITE ? 0x100u : 0xE0u;
}

/* Défaut de traduction pris par le gestionnaire du jeu (mmu_exception, hors
 * de ce bloc : il lui faut la prise d'exception). Nul, un défaut arrête le
 * moteur, comme avant. */
int (*sh4_mmu_exception_hook)(SH4CPU *cpu, uint32_t addr, Sh4MmuAccess access, Sh4MmuResult result);
/* Appelé avant l'arrêt sur un défaut (generic_main.c : derniers appels). */
void (*sh4_mmu_fatal_hook)(SH4CPU *cpu);
/* Lecture sans effet de la table des pages du système du jeu, pour une page
 * absente du TLB (generic_main.c : Windows CE). Seules les gardes des tables
 * générées l'appellent, par une référence faible (emission_identity.py) :
 * jamais la traduction d'un accès, dont le défaut reste pris par le jeu.
 * Nul : pas de lecture, la page inconnue fait refuser la garde. */
int (*sh4_mmu_walk_hook)(SH4CPU *cpu, uint32_t addr, uint32_t *physical);

/* Traduction avec les défauts pris par le jeu ; quatre essais, puis arrêt. */
static uint32_t mmu_resolve(SH4CPU *cpu, uint32_t addr, Sh4MmuAccess access) {
    int cached = (cpu->mmucr & 1u) && addr < 0x80000000u;
    if (cached) {
        MmuCacheSlot *slot = mmu_cache_find(cpu, addr);
        if (slot && (access != SH4_MMU_WRITE || slot->writable)) {
            mmu_advance_urc(cpu);
            return slot->physical | (addr & 4095u);
        }
    }
    for (int tries = 0;; tries++) {
        uint32_t physical;
        Sh4MmuResult result = sh4_mmu_translate(cpu, addr, access, &physical);
        if (result == SH4_MMU_OK) {
            if (cached) mmu_cache_fill(cpu, addr);
            return physical;
        }
        if (tries >= 4 || !sh4_mmu_exception_hook || !sh4_mmu_exception_hook(cpu, addr, access, result))
            sh4_mmu_abort(cpu, addr, access, result);
    }
}

/* Zone des files d'écriture (store queues) du SH-4 : 0xE0000000-0xE3FFFFFF. */
static int sq_area(uint32_t addr) { return addr - 0xE0000000u < 0x04000000u; }

/* Accès refusé (erreur d'adresse) en mode utilisateur, MMU en service : tout
 * ce qui est au-dessus de 0x7FFFFFFF, sauf les files d'écriture tant que
 * MMUCR.SQMD (bit 9) vaut 0 (SH7750, MMUCR et files d'écriture). Sega Rally 2
 * remplit ses files d'écriture depuis son processus Windows CE, en mode
 * utilisateur : le moteur refusait l'accès et s'arrêtait (« bad-address
 * address=E3000200 », 03/12/2026). MMU coupée : rien ne change. */
int sh4_mmu_user_refused(const SH4CPU *cpu, uint32_t addr) {
    if (!(cpu->mmucr & 1u) || (cpu->sr & SR_MD) || addr < 0x80000000u) return 0;
    return !sq_area(addr) || (cpu->mmucr & 0x200u) != 0;
}

/* Zone 7 (physique 0x1F000000-0x1FFFFFFF) atteinte par une traduction de
 * l'UTLB : ce sont les registres de contrôle du P4 (0xFF000000-0xFFFFFFFF),
 * que le SH-4 rend accessibles ainsi par le TLB. Windows CE les projette de
 * cette façon dans un processus : la bibliothèque graphique de Sega Rally 2
 * (module 0x01B31000, mode utilisateur) projette 0x1FA00000, le contrôleur
 * DMA, et programme SAR2 par cette page. Le moteur ignorait ces accès : SAR2
 * restait à 0 et l'envoi CH2-DMA vers la carte graphique partait de
 * l'adresse 0, sans image (03/12/2026). Rend l'adresse du P4, ou 0. MMU
 * coupée, P1 et P2 (sans traduction) : 0, rien ne change. */
static inline uint32_t zone7_p4(const SH4CPU *cpu, uint32_t addr, uint32_t phys) {
    if (phys - 0x1F000000u >= 0x01000000u || !(cpu->mmucr & 1u)) return 0;
    if (addr >= 0x80000000u && addr < 0xC0000000u) return 0;
    return phys | 0xE0000000u;
}

/* Destination de l'envoi d'une file d'écriture (PREF sur sa zone). MMU
 * coupée : bits 28:26 dans QACR0/1, comme avant. MMU en service (AT=1) :
 * l'adresse de la file est traduite par l'UTLB comme une écriture dans une
 * page ordinaire (VPN, taille, ASID, droits, bit D) et QACR ne sert pas ; les
 * bits sous la page viennent de l'adresse d'origine, les bits 4:0 sont nuls
 * (SH7750, files d'écriture, « MMU on »). Un défaut est pris par le
 * gestionnaire du jeu, puis la traduction est refaite, comme un accès. */
uint32_t sh4_sq_destination(SH4CPU *cpu, uint32_t addr) {
    if (!(cpu->mmucr & 1u))
        return (((cpu->qacr[(addr >> 5) & 1u] >> 2) & 7u) << 26) | (addr & 0x03FFFFE0u);
    if (!sh4_mmu_user_refused(cpu, addr)) {
        MmuCacheSlot *slot = mmu_cache_find(cpu, addr);
        if (slot && slot->writable) {
            mmu_advance_urc(cpu);
            return (slot->physical | (addr & 4095u)) & 0x1FFFFFE0u;
        }
    }
    for (int tries = 0;; tries++) {
        uint32_t physical = 0;
        Sh4MmuResult result = sh4_mmu_user_refused(cpu, addr) ? SH4_MMU_BAD_ADDRESS
                              : mmu_lookup(cpu, addr, SH4_MMU_WRITE, &physical);
        if (result == SH4_MMU_OK) { mmu_cache_fill(cpu, addr); return physical & 0x1FFFFFE0u; }
        if (tries >= 4 || !sh4_mmu_exception_hook || !sh4_mmu_exception_hook(cpu, addr, SH4_MMU_WRITE, result))
            sh4_mmu_abort(cpu, addr, SH4_MMU_WRITE, result);
    }
}

int sh4_code_address(SH4CPU *cpu, uint32_t addr, uint32_t *physical) {
    *physical = mmu_resolve(cpu, addr, SH4_MMU_INSTRUCTION);
    return 1;
}

void sh4_mmu_abort(SH4CPU *cpu, uint32_t addr, Sh4MmuAccess access, Sh4MmuResult result) {
    cpu->tea = addr;
    cpu->pteh = (cpu->pteh & 255u) | (addr & 0xFFFFFC00u);
    uint32_t event = mmu_event(access, result);
    cpu->expevt = event;
    static const char *names[] = {"ok", "miss", "multiple-hit", "protection", "first-write", "bad-address"};
    fprintf(stderr, "[MMU] %s address=%08X access=%d event=%03X pc=%08X pr=%08X sr=%08X vbr=%08X; exception/retry unavailable\n",
            result <= SH4_MMU_BAD_ADDRESS ? names[result] : "unknown", addr, (int)access, event, cpu->pc, cpu->pr,
            cpu->sr, cpu->vbr);
    if (sh4_mmu_fatal_hook) sh4_mmu_fatal_hook(cpu);
    exit(1);
}
/* Accès ordinaire à la RAM sous MMU par le raccourci de traduction, ou nul :
 * le chemin complet reprend alors tout depuis le début. Sous 0x80000000, ni
 * registre du P4, ni file d'écriture, ni refus du mode utilisateur. Un accès
 * aligné reste dans sa page. */
static inline __attribute__((always_inline)) uint8_t *mmu_cache_ram(SH4CPU *cpu, uint32_t addr, unsigned size, int write) {
    if (!(cpu->mmucr & 1u) || addr >= 0x80000000u || (addr & (size - 1u))) return NULL;
    MmuCacheSlot *slot = mmu_cache_find(cpu, addr);
    if (!slot || !slot->host || (write && !slot->writable)) return NULL;
    mmu_advance_urc(cpu);
    return slot->host + (addr & 4095u);
}
/* La lecture qui tombe sur une échéance prend le chemin complet, qui sonde. */
#define MMU_CACHE_READ(type)                                                   \
    if ((g_read_seq + 1u) & 0xFFu) {                                           \
        uint8_t *direct = mmu_cache_ram(cpu, addr, sizeof(type), 0);           \
        if (direct) { g_read_seq++; type v; memcpy(&v, direct, sizeof v); return v; } \
    }
#define MMU_CACHE_WRITE(type)                                                  \
    if (sh4_fast_writes > 0) {                                                 \
        uint8_t *direct = mmu_cache_ram(cpu, addr, sizeof(type), 1);           \
        if (direct) { type v = (type)val; memcpy(direct, &v, sizeof v); return; } \
    }

/* End MMU primitives. */

/* ========== Gardes prouvées, gardées en mémoire ========== */

/* Voir recompiler/sh4_guard_memo.h. Windows seulement : il faut savoir qu'une
 * page a été écrite, d'où que vienne l'écriture. */
#define PROOF_PAGES 12u
#define MEMO_SLOTS 16384u
#define RAM_PAGES (DC_RAM_SIZE_16MB >> 12)   /* les gardes ne lisent que 16 Mo */
typedef struct { uint32_t virt, version; uint16_t page; uint8_t parts, direct; } ProofPage;
typedef struct {
    void (*fn)(SH4CPU *cpu);
    uint32_t pc, lookup, context, relocation, count;
    ProofPage page[PROOF_PAGES];
} MemoSlot;
static struct { int active, usable; uint32_t count; ProofPage page[PROOF_PAGES]; } g_proof;
static MemoSlot *g_memo;
static SH4CPU *g_memo_cpu;
static uint8_t *g_memo_ram;
static uint32_t g_memo_ram_size;
static volatile uint32_t g_page_version[RAM_PAGES];
static volatile uint8_t g_page_locked[RAM_PAGES];
static uint64_t g_page_window[RAM_PAGES], g_page_hot_until[RAM_PAGES];
static uint8_t g_page_faults[RAM_PAGES];
static int g_memo_check;
static struct { uint64_t hit, absent, written, moved, store, full, hot, fault, differ; } g_memo_stats;

#ifdef _WIN32
/* Première écriture dans une page prouvée : sa version change AVANT que la
 * page soit rendue, puis l'écriture est refaite. Une page écrite sans arrêt
 * (code et données mêlés) n'est plus protégée pendant quelques secondes : ses
 * fonctions gardent la preuve complète à chaque appel. */
static LONG CALLBACK memo_write_fault(EXCEPTION_POINTERS *info) {
    EXCEPTION_RECORD *record = info->ExceptionRecord;
    if (record->ExceptionCode != EXCEPTION_ACCESS_VIOLATION || record->NumberParameters < 2 ||
        record->ExceptionInformation[0] != 1 || !g_memo_ram) return EXCEPTION_CONTINUE_SEARCH;
    uintptr_t offset = (uintptr_t)record->ExceptionInformation[1] - (uintptr_t)g_memo_ram;
    if (offset >= g_memo_ram_size || (offset >> 12) >= RAM_PAGES) return EXCEPTION_CONTINUE_SEARCH;
    uint32_t page = (uint32_t)(offset >> 12);
    g_memo_stats.fault++;
    uint64_t now = GetTickCount64();
    if (now - g_page_window[page] >= 1000u) { g_page_window[page] = now; g_page_faults[page] = 0; }
    if (++g_page_faults[page] >= 8u) { g_page_hot_until[page] = now + 4000u; g_page_faults[page] = 0; }
    g_page_version[page]++;
    g_page_locked[page] = 0;
    DWORD old;
    return VirtualProtect(g_memo_ram + ((size_t)page << 12), 4096, PAGE_READWRITE, &old)
        ? EXCEPTION_CONTINUE_EXECUTION : EXCEPTION_CONTINUE_SEARCH;
}

static void memo_report(void) {
    fprintf(stderr, "[MEMO] reprises=%llu absentes=%llu ecrites=%llu deplacees=%llu gardees=%llu "
            "trop-de-pages=%llu pages-vivantes=%llu ecritures-vues=%llu ecarts=%llu\n",
            (unsigned long long)g_memo_stats.hit, (unsigned long long)g_memo_stats.absent,
            (unsigned long long)g_memo_stats.written, (unsigned long long)g_memo_stats.moved,
            (unsigned long long)g_memo_stats.store, (unsigned long long)g_memo_stats.full,
            (unsigned long long)g_memo_stats.hot, (unsigned long long)g_memo_stats.fault,
            (unsigned long long)g_memo_stats.differ);
}
#endif

/* La RAM du jeu, par pages entières pour pouvoir les protéger une à une. */
static uint8_t *memo_allocate_ram(SH4CPU *cpu, uint32_t size) {
#ifdef _WIN32
    uint8_t *ram = (uint8_t *)VirtualAlloc(NULL, size, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
    g_memo_cpu = NULL; g_memo_ram = NULL; g_proof.active = 0;
    if (!ram || getenv("PHANTOM_GUARD_MEMO_DISABLE")) return ram;
    static int installed;
    if (!installed && !AddVectoredExceptionHandler(1, memo_write_fault)) return ram;
    if (!installed && getenv("PHANTOM_GUARD_MEMO_STATS")) atexit(memo_report);
    installed = 1;
    if (!g_memo) g_memo = (MemoSlot *)malloc(MEMO_SLOTS * sizeof *g_memo);
    if (!g_memo) return ram;
    memset(g_memo, 0, MEMO_SLOTS * sizeof *g_memo);
    memset((void *)g_page_locked, 0, sizeof g_page_locked);
    g_memo_check = getenv("PHANTOM_GUARD_MEMO_CHECK") != NULL;
    g_memo_ram_size = size; g_memo_ram = ram; g_memo_cpu = cpu;
    return ram;
#else
    (void)cpu;
    return (uint8_t *)calloc(1, size);
#endif
}

static void memo_free_ram(SH4CPU *cpu) {
#ifdef _WIN32
    if (cpu->ram && cpu->ram == g_memo_ram) { g_memo_ram = NULL; g_memo_cpu = NULL; }
    if (cpu->ram) VirtualFree(cpu->ram, 0, MEM_RELEASE);
#else
    free(cpu->ram);
#endif
}

void sh4_proof_start(void) { g_proof.count = 0; g_proof.usable = 1; }

/* Un morceau va être lu par la preuve en cours : ses pages sont protégées et
 * leur version notée avant. */
void sh4_proof_bytes(int virtual_map, uint32_t virt, uint32_t offset, uint32_t length) {
#ifdef _WIN32
    if (!g_proof.active || !g_proof.usable || !length) return;
    /* Une page de 1 Ko décalée dans ses 4 Ko : pas gardée. */
    if (virtual_map && ((virt ^ offset) & 4095u)) { g_proof.usable = 0; return; }
    for (uint32_t end = offset + length; offset < end;) {
        uint32_t page = offset >> 12, next = (offset | 1023u) + 1u, i;
        uint32_t virt_page = virtual_map ? virt & ~4095u : 0;
        uint8_t part = (uint8_t)(1u << ((offset >> 10) & 3u));
        for (i = 0; i < g_proof.count; i++)
            if (g_proof.page[i].page == page && g_proof.page[i].virt == virt_page) { g_proof.page[i].parts |= part; break; }
        if (i == g_proof.count) {
            if (i == PROOF_PAGES) { g_proof.usable = 0; g_memo_stats.full++; return; }
            if (!g_page_locked[page]) {
                if (g_page_hot_until[page] && GetTickCount64() < g_page_hot_until[page]) {
                    g_proof.usable = 0; g_memo_stats.hot++; return;
                }
                DWORD old;
                g_page_locked[page] = 1;
                if (!VirtualProtect(g_memo_ram + ((size_t)page << 12), 4096, PAGE_READONLY, &old)) {
                    g_page_locked[page] = 0; g_proof.usable = 0; return;
                }
            }
            g_proof.page[i].virt = virt_page; g_proof.page[i].page = (uint16_t)page;
            g_proof.page[i].version = g_page_version[page]; g_proof.page[i].parts = part;
            g_proof.page[i].direct = !virtual_map || (virt >= 0x80000000u && virt < 0xC0000000u);
            g_proof.count++;
        }
        virt += next - offset; offset = next;
    }
#else
    (void)virtual_map; (void)virt; (void)offset; (void)length;
#endif
}

/* La page virtuelle se traduit-elle encore vers la même page de la RAM ?
 * Mêmes réponses que guard_current (emission_identity.py) : l'UTLB, puis la
 * table des pages du système du jeu. Sans effet : URC est remis. */
static int memo_page_in_place(SH4CPU *cpu, const ProofPage *page) {
    uint32_t wanted = DC_RAM_BASE + ((uint32_t)page->page << 12);
    if (page->virt < 0x80000000u) {
        MmuCacheSlot *slot = mmu_cache_find(cpu, page->virt);
        if (slot) return slot->physical == wanted;
    }
    for (uint32_t part = 0; part < 4u; part++) {
        if (!(page->parts & (1u << part))) continue;
        uint32_t virt = page->virt + (part << 10), physical = 0, mmucr = cpu->mmucr;
        Sh4MmuResult result = sh4_mmu_translate(cpu, virt, SH4_MMU_INSTRUCTION, &physical);
        cpu->mmucr = mmucr;
        if (result == SH4_MMU_OK) { if (virt < 0x80000000u) mmu_cache_fill(cpu, virt); }
        else if (!sh4_mmu_walk_hook || !sh4_mmu_walk_hook(cpu, virt, &physical)) return 0;
        if (physical != wanted + (part << 10)) return 0;
    }
    return 1;
}

static inline uint32_t memo_context(const SH4CPU *cpu) { return (cpu->mmucr & 1u) | (cpu->sr & SR_MD); }
static inline MemoSlot *memo_slot(uint32_t pc, uint32_t lookup) {
    uint32_t h = (pc >> 1) ^ (lookup >> 12) * 0x9E3779B1u;
    return &g_memo[(h ^ (h >> 15)) & (MEMO_SLOTS - 1u)];
}

static void (*memo_current(SH4CPU *cpu, uint32_t lookup, uint32_t *relocation))(SH4CPU *cpu) {
    MemoSlot *slot = memo_slot(cpu->pc, lookup);
    if (!slot->fn || slot->pc != cpu->pc || slot->lookup != lookup || slot->context != memo_context(cpu)) {
        g_memo_stats.absent++; return NULL;
    }
    for (uint32_t i = 0; i < slot->count; i++) {
        const ProofPage *page = &slot->page[i];
        if (g_page_version[page->page] != page->version) { slot->fn = NULL; g_memo_stats.written++; return NULL; }
        if (!page->direct && !memo_page_in_place(cpu, page)) { g_memo_stats.moved++; return NULL; }
    }
    *relocation = slot->relocation;
    g_memo_stats.hit++;
    return slot->fn;
}

static void (*g_memo_expected)(SH4CPU *cpu);
static uint32_t g_memo_expected_relocation;
void (*sh4_memo_find(SH4CPU *cpu, uint32_t lookup, uint32_t *relocation))(SH4CPU *cpu) {
    if (cpu != g_memo_cpu || !cpu) return NULL;
    void (*fn)(SH4CPU *cpu) = memo_current(cpu, lookup, relocation);
    if (!g_memo_check) return fn;
    g_memo_expected = fn; g_memo_expected_relocation = *relocation;
    return NULL;
}

void sh4_memo_begin(SH4CPU *cpu) {
    g_proof.active = cpu && cpu == g_memo_cpu;
    g_proof.count = 0; g_proof.usable = 1;
}

void sh4_memo_store(SH4CPU *cpu, uint32_t lookup, uint32_t relocation, void (*fn)(SH4CPU *cpu)) {
    if (!g_proof.active) return;
    g_proof.active = 0;
    if (g_memo_check && g_memo_expected) {
        if (g_memo_expected != fn || g_memo_expected_relocation != relocation) {
            if (g_memo_stats.differ++ < 50)
                fprintf(stderr, "[MEMO] ECART pc=%08X cle=%08X garde=%p/%08X preuve=%p/%08X\n", cpu->pc, lookup,
                        (void *)(uintptr_t)g_memo_expected, g_memo_expected_relocation, (void *)(uintptr_t)fn, relocation);
        }
        g_memo_expected = NULL;
    }
    if (!fn || !g_proof.usable) return;
    MemoSlot *slot = memo_slot(cpu->pc, lookup);
    slot->fn = fn; slot->pc = cpu->pc; slot->lookup = lookup; slot->context = memo_context(cpu);
    slot->relocation = relocation; slot->count = g_proof.count;
    memcpy(slot->page, g_proof.page, g_proof.count * sizeof *slot->page);
    g_memo_stats.store++;
}

/* Instruction-address errors occur after a branch has selected its target.
 * CE deliberately uses odd targets for kernel calls. Unlike a fault in the
 * middle of a translated load/store, this boundary has no half-committed
 * native expression to restart. The guest exception handler owns the result.
 * SH7750 hardware manual, section 5.6.2(7): EXPEVT E0, VBR+100.
 */
static int instruction_exception(SH4CPU *cpu, uint32_t event, int step_only);
int sh4_handle_instruction_exception(SH4CPU *cpu) {
    int step_only = g_exception_continuation_step;
    g_exception_continuation_step = 0;
    if (!g_instruction_exceptions) return 0;
    if (!(cpu->pc & 1u)) {
        { static int trace = -1; if (trace < 0) trace = getenv("PHANTOM_DC_API_TRACE") != NULL;
          if (trace) for (int i = 0; i < API_FRAMES; i++)
              if (g_api[i].order && g_api[i].pc == cpu->pc)
                  fprintf(stderr, "[API] saut vers le retour %08X de l'appel %u : pile %08X (appel %08X) en attente=%u\n",
                          cpu->pc, g_api[i].order, cpu->r[15], g_api[i].sp, g_api_pending); }
        if (!g_api_pending)
            API_LIVE(i)
                if (g_api_pc[i] == cpu->pc && g_api[i].order && g_api[i].sp == cpu->r[15]) {
#ifdef API_NATIVE_JUMP
                    /* L'appel attend sur une autre fibre : sa suite tourne ici. */
                    if (!api_frame_here(g_api[i].native)) return 0;
                    int plus_bas = 0;
                    for (int j = 0; j < API_FRAMES; j++)
                        if (j != i && g_api[j].order && g_api[j].native < g_api[i].native
                                && api_frame_here(g_api[j].native)) { api_free(j); plus_bas = 1; }
                    if (plus_bas) {
                        if (sh4_native_unwind_hook) sh4_native_unwind_hook(g_api[i].native);
                        api_ctx_jump(g_api[i].ctx);
                    }
#endif
                    g_api_pending = g_api[i].order;
                    return 1;
                }
        return 0;
    }
    return instruction_exception(cpu, 0xe0u, step_only);
}

/* Le jeu appelle un endroit qui ne contient aucune instruction : des zéros,
 * ou l'un des codes que le SH-4 ne connaît pas (SH7750 5.6.2(9) : EXPEVT 180,
 * VBR+100, TEA et PTEH inchangés). Windows CE ferme alors le programme fautif
 * et le jeu continue. L'appel restait sans effet : le « Windows CE Shell »
 * resté dans Nightmare Creatures II appelait sans fin un programme de la
 * console de mise au point (0xAC008000), interruptions coupées, et le jeu ne
 * démarrait jamais (13/12/2026). */
int sh4_illegal_instruction(SH4CPU *cpu) {
    if (!g_instruction_exceptions || !cpu->vbr || (cpu->vbr & 3u) || (cpu->sr & SR_BL) || g_irq_depth) return 0;
    return instruction_exception(cpu, 0x180u, 0);
}

static int instruction_exception(SH4CPU *cpu, uint32_t event, int step_only) {
    uint32_t fault_pc=cpu->pc, return_pc=cpu->pr, return_sp=cpu->r[15];
    /* Une exception imbriquée dans un gestionnaire qui n'a pas encore fait
     * son RTE : refusée tant que SR.BL est levé (une remise à zéro sur le
     * SH-4) et dans une interruption. SR.BL à 0, le gestionnaire a rangé SPC,
     * SSR et les registres : c'est ce que fait le chemin général de Windows
     * CE (0x8C0122F8 chez Sega Rally 2), qui appelle ensuite les services en
     * C dans l'exception même. Le premier appel du noyau (0xFFFFFD1F, création
     * du premier processus) y fait ses propres appels (0xFFFFF9F9) et ses
     * défauts de page (mmu_exception). Chaque niveau garde son retour et sa
     * pile ici, et le relevé des tâches ne voit que le plus récent (SGR). */
    if ((cpu->sr & SR_BL) || g_irq_depth) {
        fprintf(stderr,"[FATAL] instruction-address exception nested before RTE: pc=%08X sr=%08X pr=%08X irq_depth=%d by_vector=%X\n",
                fault_pc,cpu->sr,cpu->pr,g_irq_depth,g_irq_by_vector);
        exit(1);
    }
    if (cpu->vbr & 3u) {
        fprintf(stderr,"[FATAL] invalid instruction exception vector base %08X\n",cpu->vbr);
        exit(1);
    }
    if (event==0xe0u) {
        cpu->tea=fault_pc;
        cpu->pteh=(cpu->pteh&255u)|(fault_pc&0xfffffc00u);
    }
    cpu->expevt=event;
    int slot=-1;
    for (int i=0;i<API_FRAMES;i++) if (!g_api[i].order) { slot=i; break; }
    if (slot<0) { fprintf(stderr,"[FATAL] more than %d nested system calls at %08X\n",API_FRAMES,fault_pc); exit(1); }
    unsigned order=++g_api_order;
    g_api[slot].pc=return_pc; g_api[slot].sp=return_sp; g_api[slot].order=order; g_api_live|=1ull<<slot; g_api_pc[slot]=return_pc;
    #define API_DONE(value) do { api_free(slot); return (value); } while (0)
    uint32_t previous_rte=sh4_rte_count;
    int previous_redirect=g_exception_redirected;
    g_api[slot].vectors=g_irq_by_vector; g_api[slot].irq_depth=g_irq_depth; g_api[slot].mmu_depth=g_mmu_fault_depth;
    g_api[slot].reloc=sh4_reloc; g_api[slot].redirect=previous_redirect;
    g_api[slot].native=(uintptr_t)__builtin_frame_address(0);
#ifdef API_NATIVE_JUMP
    if (api_ctx_save(g_api[slot].ctx)) {
        /* Remonté ici d'un coup (voir api_ctx_jump) : ce que les cadres sautés
         * auraient rétabli en revenant. L'appelant reprend après son jsr. */
        int s=slot;
        g_irq_by_vector=g_api[s].vectors; g_irq_depth=g_api[s].irq_depth; g_mmu_fault_depth=g_api[s].mmu_depth;
        sh4_reloc=g_api[s].reloc; g_exception_redirected=g_api[s].redirect;
        g_exception_continuation_step=0; g_api_pending=0;
        cpu->pc=g_api[s].pc; g_guest_return_kind=GUEST_RETURN_RTE;
        api_free(s);
        return 1;
    }
#endif
    g_guest_return_kind=GUEST_RETURN_NONE;
    sh4_take_exception(cpu,cpu->vbr+0x100u);
    g_exception_redirected=previous_redirect;
    if (api_unwound(cpu,order,return_pc)) API_DONE(1);
    if (sh4_rte_count==previous_rte || cpu->pc!=sh4_rte_pc || g_guest_return_kind!=GUEST_RETURN_RTE) {
        fprintf(stderr,"[FATAL] instruction exception handler did not complete RTE: fault=%08X pc=%08X vbr=%08X\n",fault_pc,cpu->pc,cpu->vbr);
        exit(1);
    }
    /* The outer continuation loop owns dispatching this returned destination.
     * A normal translated JSR starts its own loop and returns to its own PR. */
    if (step_only) API_DONE(1);
    uint32_t next=cpu->pc;
    for (;;) {
        if (next==return_pc && cpu->r[15]==return_sp) {
            cpu->pc=return_pc;
            API_DONE(1);
        }
        if (!next || next==fault_pc) {
            fprintf(stderr,"[FATAL] instruction exception returned to its fault: %08X\n",next);
            exit(1);
        }
        uint32_t old_pr=cpu->pr,old_sp=cpu->r[15],unresolved=sh4_unresolved_count;
        cpu->pc=next;
        g_guest_return_kind=GUEST_RETURN_NONE;
        g_exception_continuation_step=1;
        sh4_call_indirect(cpu);
        if (api_unwound(cpu,order,return_pc)) API_DONE(1);
        if (g_exception_continuation_step) {
            fprintf(stderr,"[FATAL] instruction continuation dispatcher missing entry hook\n");exit(1);
        }
        /* Cible inconnue, signalée par le répartiteur : comme tout appel
         * inconnu, elle ne fait rien et rend la main à PR (sh4_unresolved_count). */
        if (g_guest_return_kind==GUEST_RETURN_NONE && sh4_unresolved_count!=unresolved && cpu->pc==next)
            g_guest_return_kind=GUEST_RETURN_RTS;
        if (g_guest_return_kind==GUEST_RETURN_NONE) {
            fprintf(stderr,"[FATAL] instruction continuation returned without RTS/RTE at %08X\n",next);exit(1);
        }
        uint32_t destination=g_guest_return_kind==GUEST_RETURN_RTE ? cpu->pc : cpu->pr;
        if (destination==next && cpu->pr==old_pr && cpu->r[15]==old_sp) {
            fprintf(stderr,"[FATAL] instruction exception continuation made no progress: %08X\n",next);exit(1);
        }
        next=destination;
    }
    #undef API_DONE
}


/* Area 3 decodes 64 MiB, even with 16 MiB fitted: 0D/0E/0F are RAM
 * images (Dreamcast System Architecture, table 2-1). WinCE intentionally
 * fills its 0CFxxxxx DMA buffers through SQ -> 0EFxxxxx. Restricting the
 * physical aperture to ram_size silently discarded those bursts. The
 * allocation mask chooses the image; check the complete access as well. */
static int sh4_ram_area(uint32_t phys) {
    return phys - DC_RAM_BASE < 0x04000000u;
}

static uint8_t *sh4_ram_pointer(SH4CPU *cpu, uint32_t phys, unsigned size) {
    if (!cpu || !cpu->ram || !size || size > cpu->ram_size || !sh4_ram_area(phys)) return NULL;
    uint32_t offset = phys & cpu->ram_mask;
    if (offset > cpu->ram_size - size) return NULL;
    return cpu->ram + offset;
}

static uint32_t translate_addr_cpu(SH4CPU *cpu, uint32_t addr, Sh4MmuAccess access) {
    /* P2 area (0xA0000000-0xBFFFFFFF): kernel, uncached */
    if (addr >= 0xA0000000 && addr < 0xC0000000) {
        return addr & ADDR_MASK_P1;
    }

    /* P1 area (0x80000000-0x9FFFFFFF): kernel, cached */
    if (addr >= 0x80000000 && addr < 0xA0000000) {
        uint32_t phys = addr & ADDR_MASK_P1;
        if (cpu && (cpu->mmucr & 1u)) return phys;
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

    /* P0/U0 and P3 must use the programmed mapping while AT is set.
     * Returning to a direct-map heuristic on a miss reads unrelated memory. */
    if (cpu && (cpu->mmucr & 1u)) return mmu_resolve(cpu, addr, access);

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


static bool is_hw_register(uint32_t phys_addr) {
    if (phys_addr >= 0x005F6800 && phys_addr < 0x005FA000)
        return true;
    if (phys_addr >= 0x10000000 && phys_addr < 0x10800000)
        return true;
    if (phys_addr >= 0x10800000 && phys_addr < 0x11000000)
        return true;
    return false;
}

/* Memory traffic is what advances time here: every 256th access polls for
 * interrupts, ticks the 60Hz clock and runs the sound processor. */
uint32_t sh4_read_seq = 0;   /* also counted by the inline path */
#define g_read_seq sh4_read_seq

/* Un accès de 8 ou 16 bits aux registres de la puce son : la trace dit si un
 * jeu s'en sert, ce qui était invisible quand ces accès tombaient dans le vide. */
static void aica_narrow_trace(SH4CPU *cpu, uint32_t off, int bits, int ecrit) {
    static int on = -1, n;
    if (on < 0) on = getenv("DCRECOMP_AICA_WIDTH") != NULL;
    if (on && n++ < 16)
        printf("[AICA] %s %d bits at +%04X pc=%08X\n",
               ecrit ? "write" : "read", bits, off & 0x7FFFu, cpu->pc);
}

/* PHANTOM_DC_ZONE7_TRACE : les premiers accès aux registres du P4 par la
 * zone 7 (voir zone7_p4). */
static void zone7_trace(const SH4CPU *cpu, uint32_t addr, uint32_t p4, uint32_t val, int bits, int write) {
    static int on = -1, n;
    if (on < 0) on = getenv("PHANTOM_DC_ZONE7_TRACE") != NULL;
    if (on && n < 64) {
        n++;
        printf("[ZONE7] %s%d %08X -> %08X = %08X pc=%08X pr=%08X\n", write ? "write" : "read",
               bits, addr, p4, val, cpu->pc, cpu->pr);
    }
}

/* Registres de contrôle du P4 en lecture de 32 bits : accès direct, ou par la
 * zone 7 sous MMU (zone7_p4). Ancien bloc P4 de sh4_read32, inchangé. */
static uint32_t p4_read32(SH4CPU *cpu, uint32_t addr) {
    if (g_accurate_p4) { uint32_t v; if (p4_access(addr, 0, &v)) return v; }
    switch (addr) {
    case 0xFF000038: return cpu->qacr[0];
    case 0xFF00003C: return cpu->qacr[1];
    }
    if (addr >= 0xFFA00000 && addr <= 0xFFA00040) {
        uint32_t idx = (addr - 0xFFA00000) / 4;
        if (idx < 17) return cpu->dmac_regs[idx];
    }
    if (addr >= 0xFFD80000 && addr <= 0xFFD8002F) {
        /* TMU registers:
         * 0xFFD80000: TOCR, 0xFFD80004: TSTR
         * 0xFFD80008: TCOR0, 0xFFD8000C: TCNT0, 0xFFD80010: TCR0
         * 0xFFD80014: TCOR1, 0xFFD80018: TCNT1, 0xFFD8001C: TCR1
         * 0xFFD80020: TCOR2, 0xFFD80024: TCNT2, 0xFFD80028: TCR2 */
        uint32_t idx = (addr - 0xFFD80000) / 4;
        if (idx < 12) {
            /* For TCNT0/1/2 (indices 3, 6, 9): simulate countdown.
             * Naomi Pclk = 50MHz. With prescaler /4 (TCR default),
             * timer ticks at 12.5MHz = 12500 ticks/ms. */
            if (idx == 3 || idx == 6 || idx == 9) {
                int ch = (idx == 3) ? 0 : (idx == 6) ? 1 : 2;
                uint64_t now = platform_get_ticks_ms();
                uint64_t base = tmu_write_time_ms[ch];
                if (base == 0) base = now; /* first read before any write */
                uint64_t elapsed_ms = now - base;
                /* Decrement by elapsed ticks (12500 per ms for ~50MHz/4) */
                uint64_t ticks64 = elapsed_ms * 12500;
                uint32_t val = cpu->tmu_regs[idx];
                if (ticks64 >= (uint64_t)val) {
                    /* Timer underflowed - reload and reset time base */
                    uint32_t reload = cpu->tmu_regs[idx - 1]; /* TCORn */
                    if (reload == 0) reload = 0xFFFFFFFF;
                    cpu->tmu_regs[idx] = reload;
                    tmu_write_time_ms[ch] = now;
                }
                /* Return the stored value minus elapsed (computed on the fly) */
                uint32_t result = cpu->tmu_regs[idx];
                if (ticks64 < (uint64_t)result) {
                    result -= (uint32_t)ticks64;
                }
                return result;
            }
            return cpu->tmu_regs[idx];
        }
    }
    return 0;
}

/* Registres de contrôle du P4 en écriture de 32 bits (0xFF000000 et plus),
 * accès direct ou par la zone 7. Ancien bloc P4 de sh4_write32, inchangé ;
 * le gestionnaire précis (g_accurate_p4) est consulté avant par l'appelant. */
static void p4_write32(SH4CPU *cpu, uint32_t addr, uint32_t val) {
    switch (addr) {
    case 0xFF000038: cpu->qacr[0] = val; return;
    case 0xFF00003C: cpu->qacr[1] = val; return;
    }
    if (addr >= 0xFFA00000 && addr <= 0xFFA00040) {
        uint32_t idx = (addr - 0xFFA00000) / 4;
        if (idx < 17) cpu->dmac_regs[idx] = val;
        return;
    }
    if (addr >= 0xFFD80000 && addr <= 0xFFD8002F) {
        uint32_t idx = (addr - 0xFFD80000) / 4;
        if (idx < 12) {
            cpu->tmu_regs[idx] = val;
            /* Reset time base when TCNTn is written */
            if (idx == 3 || idx == 6 || idx == 9) {
                int ch = (idx == 3) ? 0 : (idx == 6) ? 1 : 2;
                tmu_write_time_ms[ch] = platform_get_ticks_ms();
            }
        }
        return;
    }
    return;
}

uint8_t sh4_read8(SH4CPU *cpu, uint32_t addr) {
    MMU_CACHE_READ(uint8_t)
    if (sh4_mmu_user_refused(cpu, addr)) sh4_mmu_abort(cpu, addr, SH4_MMU_READ, SH4_MMU_BAD_ADDRESS);
    if ((++g_read_seq & 0xFF) == 0) sh4_poll_irq(cpu);
    if (g_accurate_p4 && addr >= 0xFF000000) { uint32_t v; if (p4_access(addr, 0, &v)) return (uint8_t)v; }
    uint32_t phys = translate_addr_cpu(cpu, addr, SH4_MMU_READ);
    uint32_t p4 = zone7_p4(cpu, addr, phys);
    if (p4) {
        uint32_t v = 0;
        if (g_accurate_p4) p4_access(p4, 0, &v);
        zone7_trace(cpu, addr, p4, v, 8, 0);
        return (uint8_t)v;
    }

    uint8_t *ram = sh4_ram_pointer(cpu, phys, 1);
    if (ram) {
        return *ram;
    }
    if (phys >= DC_VRAM_BASE && phys < DC_VRAM_BASE + DC_VRAM_SIZE) {
        return cpu->vram[phys - DC_VRAM_BASE];
    }
    if (phys >= 0x05000000 && phys < 0x05800000) {
        return cpu->vram[dc_vram32(phys - 0x05000000)];
    }
    if (phys >= DC_AICA_BASE && phys < DC_AICA_BASE + DC_AICA_SIZE) {
        dc_aica_bus_reads++;
        return cpu->aica_ram[phys - DC_AICA_BASE];
    }
    if (phys >= 0x00700000 && phys < 0x00710000) {
        /* Les registres de la puce son font 16 bits : un pilote qui les lit
         * avec mov.b / mov.w doit voir la même chose que par mov.l. */
        uint32_t off = phys - 0x00700000;
        dc_aica_access_width = 8;
        aica_narrow_trace(cpu, off, 8, 0);
        return dc_aica_reg_read8(off);
    }
    if (is_hw_register(phys) && g_hardware) {
        uint32_t aligned = phys & ~3;
        uint32_t val = dc_hw_read32(g_hardware, aligned);
        int shift = (phys & 3) * 8;
        return (val >> shift) & 0xFF;
    }
    return 0;
}

uint16_t sh4_read16(SH4CPU *cpu, uint32_t addr) {
    MMU_CACHE_READ(uint16_t)
    if (sh4_mmu_user_refused(cpu, addr)) sh4_mmu_abort(cpu, addr, SH4_MMU_READ, SH4_MMU_BAD_ADDRESS);
    if ((++g_read_seq & 0xFF) == 0) sh4_poll_irq(cpu);
    if (g_accurate_p4 && addr >= 0xFF000000) { uint32_t v; if (p4_access(addr, 0, &v)) return (uint16_t)v; }
    uint32_t phys = translate_addr_cpu(cpu, addr, SH4_MMU_READ);
    uint32_t p4 = zone7_p4(cpu, addr, phys);
    if (p4) {
        uint32_t v = 0;
        if (g_accurate_p4) p4_access(p4, 0, &v);
        zone7_trace(cpu, addr, p4, v, 16, 0);
        return (uint16_t)v;
    }

    uint8_t *ram = sh4_ram_pointer(cpu, phys, 2);
    if (ram) {
        uint16_t value;
        memcpy(&value, ram, sizeof value);
        return value;
    }
    if (phys >= DC_VRAM_BASE && phys < DC_VRAM_BASE + DC_VRAM_SIZE) {
        return *(uint16_t *)(cpu->vram + (phys - DC_VRAM_BASE));
    }
    if (phys >= 0x05000000 && phys < 0x05800000) {
        return *(uint16_t *)(cpu->vram + dc_vram32(phys - 0x05000000));
    }
    if (phys >= DC_AICA_BASE && phys < DC_AICA_BASE + DC_AICA_SIZE) {
        dc_aica_bus_reads++;
        return *(uint16_t *)(cpu->aica_ram + (phys - DC_AICA_BASE));
    }
    if (phys >= 0x00700000 && phys < 0x00710000) {
        uint32_t off = phys - 0x00700000;
        dc_aica_access_width = 16;
        aica_narrow_trace(cpu, off, 16, 0);
        return (uint16_t)(dc_aica_reg_read(off & ~3u) >> ((off & 2) * 8));
    }
    if (is_hw_register(phys) && g_hardware) {
        uint32_t aligned = phys & ~3;
        uint32_t val = dc_hw_read32(g_hardware, aligned);
        int shift = (phys & 2) * 8;
        return (val >> shift) & 0xFFFF;
    }
    return 0;
}


static uint32_t sh4_read32_impl(SH4CPU *cpu, uint32_t addr, bool *poll_due) {
    MMU_CACHE_READ(uint32_t)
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

    /* A delivered interrupt may remap the UTLB before this instruction.
     * Translate after the poll, as the byte/word paths do. A noirq caller
     * only records its deferred poll above and still commits before delivery. */
    uint32_t phys = translate_addr_cpu(cpu, addr, SH4_MMU_READ);
    uint32_t p4 = zone7_p4(cpu, addr, phys);
    if (p4) {
        uint32_t v = p4_read32(cpu, p4);
        zone7_trace(cpu, addr, p4, v, 32, 0);
        return v;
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

uint32_t sh4_read32(SH4CPU *cpu, uint32_t addr) {
    return sh4_read32_impl(cpu, addr, NULL);
}

uint32_t sh4_read32_noirq(SH4CPU *cpu, uint32_t addr, bool *poll_due) {
    return sh4_read32_impl(cpu, addr, poll_due);
}

float sh4_read_float(SH4CPU *cpu, uint32_t addr) {
    union { uint32_t u; float f; } conv;
    conv.u = sh4_read32(cpu, addr);
    return conv.f;
}

void sh4_set_legacy_write_guards(int on) { g_legacy_guards = on; refresh_fast_writes(); }

/* The store queues take any access size. Only 32-bit writes reached them, and
 * the rest went to area 0: the movie decoder Grandia II runs writes its
 * rebuilt blocks a byte at a time, and half its pictures came out as the
 * leftovers of the previous ones. */
static int sq_write(SH4CPU *cpu, uint32_t addr, const void *val, unsigned size) {
    if (addr < 0xE0000000u || addr > 0xE3FFFFFFu) return 0;
    memcpy((uint8_t *)cpu->sq[(addr >> 5) & 1] + (addr & 31u & ~(size - 1)), val, size);
    return 1;
}

void sh4_write8(SH4CPU *cpu, uint32_t addr, uint8_t val) {
    MMU_CACHE_WRITE(uint8_t)
    if (sh4_mmu_user_refused(cpu, addr)) sh4_mmu_abort(cpu, addr, SH4_MMU_WRITE, SH4_MMU_BAD_ADDRESS);
    if (g_accurate_p4 && addr >= 0xFF000000) { uint32_t v = val; if (p4_access(addr, 1, &v)) return; }
    if (sq_write(cpu, addr, &val, 1)) return;
    uint32_t phys = translate_addr_cpu(cpu, addr, SH4_MMU_WRITE);
    uint32_t p4 = zone7_p4(cpu, addr, phys);
    if (p4) {
        uint32_t v = val;
        zone7_trace(cpu, addr, p4, val, 8, 1);
        if (g_accurate_p4) p4_access(p4, 1, &v);
        return;
    }
    watch_check(phys, (uint32_t)val);

    uint8_t *ram = sh4_ram_pointer(cpu, phys, 1);
    if (ram) {
        /* Protect allocator vtable data from byte writes */
        uint32_t canonical = DC_RAM_BASE + (phys & cpu->ram_mask);
        if (g_legacy_guards && canonical >= 0x0C1733A4 && canonical <= 0x0C1733B3) return;
        *ram = val;
        return;
    }
    if (phys >= DC_VRAM_BASE && phys < DC_VRAM_BASE + DC_VRAM_SIZE) {
        cpu->vram[phys - DC_VRAM_BASE] = val;
        return;
    }
    if (phys >= 0x05000000 && phys < 0x05800000) {
        cpu->vram[dc_vram32(phys - 0x05000000)] = val;
        return;
    }
    if (phys >= DC_AICA_BASE && phys < DC_AICA_BASE + DC_AICA_SIZE) {
        if (dc_aica_surveille_actif) { char qui[64]; snprintf(qui, sizeof qui, "SH4 pc=%08X pr=%08X r3=%08X", cpu->pc, cpu->pr, cpu->r[3]); dc_aica_surveille(qui, phys - DC_AICA_BASE, 1, val); }
        cpu->aica_ram[phys - DC_AICA_BASE] = val;
        return;
    }
    if (phys >= 0x00700000 && phys < 0x00710000) {
        uint32_t off = phys - 0x00700000, aligned = off & ~3u;
        int shift = (off & 3) * 8;
        aica_narrow_trace(cpu, off, 8, 1);
        uint32_t cur = dc_aica_reg_peek(aligned);
        cur = (cur & ~(0xFFu << shift)) | ((uint32_t)val << shift);
        dc_aica_reg_write(aligned, cur);
        return;
    }
    if (is_hw_register(phys) && g_hardware) {
        uint32_t aligned = phys & ~3;
        uint32_t cur = dc_hw_read32(g_hardware, aligned);
        int shift = (phys & 3) * 8;
        cur &= ~(0xFF << shift);
        cur |= (uint32_t)val << shift;
        dc_hw_write32(g_hardware, aligned, cur);
    }
}

void sh4_write16(SH4CPU *cpu, uint32_t addr, uint16_t val) {
    MMU_CACHE_WRITE(uint16_t)
    if (sh4_mmu_user_refused(cpu, addr)) sh4_mmu_abort(cpu, addr, SH4_MMU_WRITE, SH4_MMU_BAD_ADDRESS);
    if (g_accurate_p4 && addr >= 0xFF000000) { uint32_t v = val; if (p4_access(addr, 1, &v)) return; }
    if (sq_write(cpu, addr, &val, 2)) return;
    uint32_t phys = translate_addr_cpu(cpu, addr, SH4_MMU_WRITE);
    uint32_t p4 = zone7_p4(cpu, addr, phys);
    if (p4) {
        uint32_t v = val;
        zone7_trace(cpu, addr, p4, val, 16, 1);
        if (g_accurate_p4) p4_access(p4, 1, &v);
        return;
    }
    watch_check(phys, (uint32_t)val);

    uint8_t *ram = sh4_ram_pointer(cpu, phys, 2);
    if (ram) {
        memcpy(ram, &val, sizeof val);
        return;
    }
    if (phys >= DC_VRAM_BASE && phys < DC_VRAM_BASE + DC_VRAM_SIZE) {
        *(uint16_t *)(cpu->vram + (phys - DC_VRAM_BASE)) = val;
        return;
    }
    if (phys >= 0x05000000 && phys < 0x05800000) {
        *(uint16_t *)(cpu->vram + dc_vram32(phys - 0x05000000)) = val;
        return;
    }
    if (phys >= DC_AICA_BASE && phys < DC_AICA_BASE + DC_AICA_SIZE) {
        if (dc_aica_surveille_actif) { char qui[64]; snprintf(qui, sizeof qui, "SH4 pc=%08X pr=%08X r3=%08X", cpu->pc, cpu->pr, cpu->r[3]); dc_aica_surveille(qui, phys - DC_AICA_BASE, 2, val); }
        *(uint16_t *)(cpu->aica_ram + (phys - DC_AICA_BASE)) = val;
        return;
    }
    if (phys >= 0x00700000 && phys < 0x00710000) {
        /* Une écriture de 16 bits ne remplace que sa moitié du registre ;
         * la lire d'abord avec les effets de bord effacerait le bit LP de
         * 0x2810 au passage. */
        uint32_t off = phys - 0x00700000, aligned = off & ~3u;
        int shift = (off & 2) * 8;
        aica_narrow_trace(cpu, off, 16, 1);
        uint32_t cur = dc_aica_reg_peek(aligned);
        cur = (cur & ~(0xFFFFu << shift)) | ((uint32_t)val << shift);
        dc_aica_reg_write(aligned, cur);
        return;
    }
    if (is_hw_register(phys) && g_hardware) {
        uint32_t aligned = phys & ~3;
        uint32_t cur = dc_hw_read32(g_hardware, aligned);
        int shift = (phys & 2) * 8;
        cur &= ~(0xFFFF << shift);
        cur |= (uint32_t)val << shift;
        dc_hw_write32(g_hardware, aligned, cur);
    }
}

uint32_t g_write_seq = 0;

void sh4_write32(SH4CPU *cpu, uint32_t addr, uint32_t val) {
    if (sh4_mmu_user_refused(cpu, addr)) sh4_mmu_abort(cpu, addr, SH4_MMU_WRITE, SH4_MMU_BAD_ADDRESS);
    g_write_seq++;
    MMU_CACHE_WRITE(uint32_t)
    uint32_t mmu_value = val;
    if (mmu_register(cpu, addr, 1, &mmu_value)) return;
    if (g_accurate_p4 && addr >= 0xFF000000) { uint32_t v = val; if (p4_access(addr, 1, &v)) return; }

    /* Handle ALL P4 area (0xE0000000+) BEFORE address translation */
    if (addr >= 0xE0000000) {
        /* Store Queue writes (0xE0000000-0xE3FFFFFF) */
        if (addr <= 0xE3FFFFFF) {
            int sq_idx = (addr >> 5) & 1;
            int word_idx = (addr >> 2) & 7;
            cpu->sq[sq_idx][word_idx] = val;
            { static int on = -1, good, bad;
              if (on < 0) on = getenv("PHANTOM_DC_SQ_TCW_TRACE") != NULL;
              if (on && word_idx == 3 && cpu->sq[sq_idx][0] == 0x808C000Eu) {
                  if (val == 0x1E000000u && good++ < 3) sh4_dump_native_stack("sample");
                  if (val == 0x04000000u && bad++ < 3) sh4_dump_native_stack("sample");
              } }
            return;
        }

        /* UTLB Address Array writes */
        if (addr >= 0xF6000000 && addr < 0xF7000000) {
            int entry = (addr >> 8) & 63;
            mmu_utlb_addr_write(cpu, addr, val);
            static int utlb_log = 0;
            if (utlb_log < 20) {
                utlb_log++;
                printf("[UTLB] addr[%d] = 0x%08X (VPN=0x%08X V=%d) adresse %08X pc=%08X pr=%08X\n",
                       entry, val, val & 0xFFFFFC00, (val >> 8) & 1, addr, cpu->pc, cpu->pr);
            }
            return;
        }
        /* UTLB Data Array 1 writes */
        if (addr >= 0xF7000000 && addr < 0xF7800000) {
            int entry = (addr >> 8) & 63;
            mmu_utlb_data_write(cpu, (unsigned)entry, val);
            static int utlb_d1_log = 0;
            if (utlb_d1_log < 20) {
                utlb_d1_log++;
                int sz = ((val >> 6) & 2) | ((val >> 4) & 1);
                static const char *sz_names[] = {"1KB", "4KB", "64KB", "1MB"};
                printf("[UTLB] data1[%d] = 0x%08X (PPN=0x%08X sz=%s) adresse %08X pc=%08X pr=%08X\n",
                       entry, val, val & 0x1FFFFC00, sz_names[sz], addr, cpu->pc, cpu->pr);
            }
            return;
        }
        /* UTLB Data Array 2 writes */
        if (addr >= 0xF7800000 && addr < 0xF8000000) {
            cpu->utlb_data2[(addr >> 8) & 63] = val & 0xFu;
            return;
        }

        /* P4 control registers (0xFF000000+) */
        if (addr >= 0xFF000000) { p4_write32(cpu, addr, val); return; }
        return;
    }

    /* Normal address translation */
    uint32_t phys = translate_addr_cpu(cpu, addr, SH4_MMU_WRITE);
    uint32_t p4 = zone7_p4(cpu, addr, phys);
    if (p4) {
        uint32_t v = val;
        zone7_trace(cpu, addr, p4, val, 32, 1);
        if (!g_accurate_p4 || !p4_access(p4, 1, &v)) p4_write32(cpu, p4, val);
        return;
    }
    watch_check(phys, val);

    uint8_t *ram = sh4_ram_pointer(cpu, phys, 4);
    if (ram) {
        /* Protect allocator vtable data (4 function pointers at 0x0C1733A4-0x0C1733B0)
         * These get corrupted by memset/memfill operations during init.
         * The ROM values are the correct function pointers. */
        uint32_t canonical = DC_RAM_BASE + (phys & cpu->ram_mask);
        if (g_legacy_guards && canonical >= 0x0C1733A4 && canonical <= 0x0C1733B0) {
            return; /* Block all writes to vtable data region */
        }
        /* Protect allocator vtable pointer */
        if (g_legacy_guards && canonical == 0x0C2FB7A4) {
            uint32_t cur;
            memcpy(&cur, ram, sizeof cur);
            if (cur == 0x8C1733A4 && val != 0x8C1733A4 && val != 0 && val != 0xFFFFFFFF) {
                return;
            }
        }
        memcpy(ram, &val, sizeof val);
        return;
    }
    if (phys >= DC_VRAM_BASE && phys < DC_VRAM_BASE + DC_VRAM_SIZE) {
        { static int w = -1; static uint32_t lo, hi; static int n;
          if (w < 0) { const char *e = getenv("PHANTOM_DC_VRAM_WRITES"); w = e != NULL; if (e) { lo = (uint32_t)strtoul(e, (char **)&e, 0); hi = *e == ',' ? (uint32_t)strtoul(e + 1, NULL, 0) : lo + 4; } }
          if (w && phys - DC_VRAM_BASE >= lo && phys - DC_VRAM_BASE < hi && n++ < 30)
              printf("[VRAM-WRITE] zone 64 bits +%06X = %08X pc=%08X pr=%08X\n", phys - DC_VRAM_BASE, val, cpu->pc, cpu->pr); }
        *(uint32_t *)(cpu->vram + (phys - DC_VRAM_BASE)) = val;
        return;
    }
    if (phys >= 0x05000000 && phys < 0x05800000) {
        { static int w = -1; static uint32_t lo, hi; static int n;
          if (w < 0) { const char *e = getenv("PHANTOM_DC_VRAM_WRITES"); w = e != NULL; if (e) { lo = (uint32_t)strtoul(e, (char **)&e, 0); hi = *e == ',' ? (uint32_t)strtoul(e + 1, NULL, 0) : lo + 4; } }
          if (w && phys - 0x05000000 >= lo && phys - 0x05000000 < hi && n++ < 30)
              printf("[VRAM-WRITE] zone 32 bits +%06X = %08X pc=%08X pr=%08X\n", phys - 0x05000000, val, cpu->pc, cpu->pr); }
        *(uint32_t *)(cpu->vram + dc_vram32(phys - 0x05000000)) = val;
        return;
    }
    if (phys >= DC_AICA_BASE && phys < DC_AICA_BASE + DC_AICA_SIZE) {
        if (dc_aica_surveille_actif) { char qui[64]; snprintf(qui, sizeof qui, "SH4 pc=%08X pr=%08X r3=%08X", cpu->pc, cpu->pr, cpu->r[3]); dc_aica_surveille(qui, phys - DC_AICA_BASE, 4, val); }
        *(uint32_t *)(cpu->aica_ram + (phys - DC_AICA_BASE)) = val;
        return;
    }
    if (phys >= 0x00700000 && phys < 0x00710000) {
        dc_aica_reg_write(phys - 0x00700000, val);
        return;
    }
    if (is_hw_register(phys) && g_hardware) {
        /* Log the first write to each distinct register. "Which hardware has
         * the game actually programmed" is otherwise invisible - and a game
         * that shows nothing has usually not programmed the part you assume. */
        static int hwlog = -1;
        if (hwlog < 0) hwlog = getenv("DCRECOMP_HWREG") ? 1 : 0;
        if (hwlog) { static uint32_t seen[512]; static int nseen = 0; int i;
          for (i = 0; i < nseen; i++) if (seen[i] == phys) break;
          if (i == nseen && nseen < 512) {
              seen[nseen++] = phys;
              printf("[HWREG] first write 0x%08X = 0x%08X\n", phys, val);
          } }
        dc_hw_write32(g_hardware, phys, val);
    }
}

void sh4_write_float(SH4CPU *cpu, uint32_t addr, float val) {
    union { float f; uint32_t u; } conv;
    conv.f = val;
    sh4_write32(cpu, addr, conv.u);
}

/* ========== Store Queue Prefetch ========== */

static int sq_log_count = 0;

/* Chemin direct des textures de l'adaptateur (0x11000000-0x11FFFFFF, et
 * 0x13000000-0x13FFFFFF qui le reflète) : la mémoire vidéo, 8 Mo répétés,
 * par le bus 64 bits, ou par le bus 32 bits (bancs entrelacés, dc_vram32)
 * quand SB_LMMODE0 (0x005F6884), ou SB_LMMODE1 (0x005F6888) pour le reflet,
 * vaut 1. Le DMA y allait déjà ; un envoi PREF finissait réécrit comme une
 * adresse ordinaire, et MMU en service c'était un arrêt (« miss
 * address=11000200 », Sega Rally 2, 03/12/2026). */
static int sq_texture_path(SH4CPU *cpu, uint32_t dest, const uint32_t *data) {
    if ((dest & 0x1D000000u) != 0x11000000u || !cpu->vram) return 0;
    uint32_t off = dest & (DC_VRAM_SIZE - 1u) & ~31u;
    int bus32 = g_hardware && (dc_hw_read32(g_hardware, (dest & 0x02000000u) ? 0x005F6888u : 0x005F6884u) & 1u);
    if (!bus32) memcpy(cpu->vram + off, data, 32);
    else for (unsigned i = 0; i < 8; i++) memcpy(cpu->vram + dc_vram32(off + 4u * i), &data[i], 4);
    return 1;
}

void sh4_sq_prefetch(SH4CPU *cpu, uint32_t addr) {
    if (addr < 0xE0000000 || addr > 0xE3FFFFFF) return;

    /* A store queue burst goes wherever QACR says, and QACR is a register the
     * game sets. Zero sends the whole burst to the bottom of area 0, which is
     * nothing - and since the store queue is how a game feeds the tile
     * accelerator, a game whose QACR is wrong renders nothing and looks like a
     * dozen other faults. Say so once. */
    /* Sous MMU, la destination vient du TLB, pas de QACR (sh4_sq_destination). */
    uint32_t dest = sh4_sq_destination(cpu, addr);
    { static unsigned long n = 0, lost = 0; static int said = 0;
      uint32_t d = dest;
      n++;
      if (d < 0x00100000) lost++;
      if (!said && n >= 2000 && lost * 2 > n) {
          said = 1;
          printf("[SQ] %lu of %lu store queue bursts are going nowhere: QACR "
                 "is 0x%X/0x%X, so the destination computes to 0x%08X. "
                 "Geometry written to the store queue is being discarded.\n",
                 lost, n, cpu->qacr[0], cpu->qacr[1], d);
      } }

    if (sq_log_count < 5) {
        sq_log_count++;
        printf("[SQ] prefetch addr=0x%08X qacr0=0x%X qacr1=0x%X\n",
               addr, cpu->qacr[0], cpu->qacr[1]);
    }

    int sq_idx = (addr >> 5) & 1;

    if (dest >= 0x10000000 && dest < 0x10800000) {
        pvr2_ta_write(cpu->sq[sq_idx]);
    } else if (dest >= DC_VRAM_BASE && dest < DC_VRAM_BASE + DC_VRAM_SIZE) {
        uint32_t offset = dest - DC_VRAM_BASE;
        if (offset + 32 <= DC_VRAM_SIZE) {
            memcpy(cpu->vram + offset, cpu->sq[sq_idx], 32);
        }
    } else if (sq_texture_path(cpu, dest, cpu->sq[sq_idx])) {
        /* écrit dans la mémoire vidéo */
    } else {
        /* L'envoi est un transfert du bus vers une adresse physique : ni la
         * traduction ni le mode du processeur ne s'y appliquent (le TLB a
         * déjà vérifié les droits). MMU en service, l'adresse physique est
         * donc écrite par P2, en mode privilégié le temps de l'envoi :
         * sh4_write32 ne prend aucune interruption. MMU coupée : comme avant. */
        uint32_t target = dest, sr = cpu->sr;
        if (cpu->mmucr & 1u) { target = dest | 0xA0000000u; cpu->sr |= SR_MD; }
        for (int i = 0; i < 8; i++) {
            sh4_write32(cpu, target + i * 4, cpu->sq[sq_idx][i]);
        }
        cpu->sr = sr;
    }
}
