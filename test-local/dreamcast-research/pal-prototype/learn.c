/* Learning support for discs without a hand-written profile.
 *
 * A recompiled game only knows the code that was on the disc's boot program.
 * Anything it loads or unpacks into RAM later has no native translation, and
 * a call to it used to be skipped silently - the usual reason a game sits on
 * the launcher's background forever. With PHANTOM_DC_LEARN_DIR set, the first
 * call to each such address is written down together with a copy of the RAM
 * around it, so the compiler can translate exactly what the game ran and build
 * again. The launcher sets it during normal play too, so what a session meets
 * is picked up by the next compilation of the disc.
 * Learned code is only called back when RAM still holds the same bytes:
 * several programs can be loaded at one address over a game's life. */
#include "recompiler/sh4_cpu.h"
#include <direct.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define LEARN_MAX_TARGETS 2048
#define LEARN_MAX_DUMPS   48
#define LEARN_SIGNATURE_BYTES 32u
#define GD_RING           256
#define WINDOW_BEFORE     0x20000u
#define WINDOW_AFTER      0x40000u
/* The disc's startup may copy executable code below 0x8C008000 (F355 and
 * Shenmue). Keep the BIOS/vector page excluded; direct BIOS entry points
 * such as GD2 at 8C0010F0 are intercepted before the learning dispatcher.
 * Python checks each discovered entry and the runtime matches its live bytes
 * before dispatch. */
#define LEARN_RAM_MIN     0x0c001000u

static uint32_t g_boot_start = 0x0c010000u, g_boot_end = 0x0c010000u;
static uint32_t g_gd_dest[GD_RING], g_gd_bytes[GD_RING];
static unsigned g_gd_n;
/* Full emitted ranges supply recorder keys when a known translation was
 * rejected. Hashes suppress duplicate dumps only, NEVER select executable code.
 * Unknown targets retain the bounded legacy prefix until their first rebuild. */
int phantom_learned_rejection_identity(SH4CPU *, uint32_t, uint64_t *);
int phantom_original_rejection_identity(SH4CPU *, uint32_t, uint64_t *);

typedef struct {
    uint64_t identity;
    uint8_t identity_kinds;
    uint32_t address;
    uint8_t length;
    uint8_t bytes[LEARN_SIGNATURE_BYTES];
} LearnedSeen;
static LearnedSeen g_seen[LEARN_MAX_TARGETS];
static unsigned g_seen_n, g_dumps;
/* Les copies déjà prises dans cette partie (dump_with). */
typedef struct { uint32_t start, size, delta; const char *origin; int virtual_code; } LearnedDump;
static LearnedDump g_dump[LEARN_MAX_DUMPS];
#define LEARN_SAME_CODE   2048u

void phantom_learn_set_boot(uint32_t size) { g_boot_end = g_boot_start + size; }

void phantom_learn_note_gd(uint32_t dest, uint32_t bytes) {
    dest &= 0x1fffffffu;
    if (!bytes || bytes > UINT32_MAX - dest) return;
    /* PIO/DMA can deliver one executable in hundreds of small chunks. Keep
     * adjacent committed spans together so the 256-slot history does not lose
     * its first code page before the loader finally calls it. Never bridge a
     * gap or merge merely similar bytes. */
    if (g_gd_n) {
        unsigned last = (g_gd_n - 1) % GD_RING;
        uint32_t old = g_gd_dest[last], size = g_gd_bytes[last];
        if ((uint64_t)size + bytes <= 0x400000u) {
            if ((uint64_t)old + size == dest) { g_gd_bytes[last] += bytes; return; }
            if ((uint64_t)dest + bytes == old) {
                g_gd_dest[last] = dest; g_gd_bytes[last] += bytes; return;
            }
        }
    }
    g_gd_dest[g_gd_n % GD_RING] = dest;
    g_gd_bytes[g_gd_n % GD_RING] = bytes;
    g_gd_n++;
}

static const char *learn_dir(void) {
    static const char *dir; static int checked;
    if (!checked) { checked = 1; dir = getenv("PHANTOM_DC_LEARN_DIR"); if (dir && !*dir) dir = NULL; }
    return dir;
}

/* The program a load put there, when the disc read that covers the address is
 * still in the recent history; otherwise a window of RAM around it, for code
 * the game unpacked or copied after reading. */
static int block_for(uint32_t phys, uint32_t *start, uint32_t *size) {
    for (unsigned i = 0; i < GD_RING && i < g_gd_n; i++) {
        unsigned k = (g_gd_n - 1 - i) % GD_RING;
        uint32_t d = g_gd_dest[k], n = g_gd_bytes[k];
        if (n && d <= phys && phys < d + n && n <= 0x400000u) {
            /* Overlays are often read in several pieces; extend over the
             * neighbouring reads that continue this one. */
            uint32_t lo = d, hi = d + n;
            for (int grown = 1; grown; ) {
                grown = 0;
                for (unsigned j = 0; j < GD_RING && j < g_gd_n; j++) {
                    uint32_t d2 = g_gd_dest[j], e2 = d2 + g_gd_bytes[j];
                    if (d2 < lo && e2 >= lo && lo - d2 <= 0x400000u) { lo = d2; grown = 1; }
                    if (e2 > hi && d2 <= hi && e2 - hi <= 0x400000u) { hi = e2; grown = 1; }
                }
            }
            *start = lo; *size = hi - lo; return 1;
        }
    }
    uint32_t lo = phys > WINDOW_BEFORE ? phys - WINDOW_BEFORE : 0, hi = phys + WINDOW_AFTER;
    if (phys >= g_boot_end && lo < g_boot_end) lo = g_boot_end;
    /* Code the game copied under the boot program (its exception vectors
     * live there) stops where the boot program starts. */
    if (phys < g_boot_start && hi > g_boot_start) hi = g_boot_start;
    *start = lo; *size = hi - lo;
    return 0;
}

/* Lecture de la table des pages du système du jeu pour une page absente du
 * TLB (generic_main.c : Windows CE), comme les gardes. Référence faible :
 * nulle quand learn.c est lié sans le moteur complet (tests). */
#if defined(__GNUC__) || defined(__clang__)
extern int (*sh4_mmu_walk_hook)(SH4CPU *, uint32_t, uint32_t *) __attribute__((weak));
#define LEARN_WALK_HOOK (&sh4_mmu_walk_hook ? sh4_mmu_walk_hook : 0)
#else
#define LEARN_WALK_HOOK 0
#endif
#define LEARN_PAGE 0x400u   /* la plus petite page du SH-4 */

static int code_page(SH4CPU *copy, uint32_t address, uint32_t *physical) {
    if (sh4_mmu_translate(copy, address, SH4_MMU_INSTRUCTION, physical) == SH4_MMU_OK) return 1;
    int (*walk)(SH4CPU *, uint32_t, uint32_t *) = LEARN_WALK_HOOK;
    return walk && walk(copy, address, physical);
}

/* Code atteint par une adresse virtuelle : ne garder de [*start, *start +
 * *size) que les pages où l'adresse virtuelle et la mémoire physique avancent
 * ensemble autour de la cible. Windows CE pose une DLL relocalisée en pages
 * copiées par processus, ailleurs en mémoire physique : la DLL de Sega Rally 2
 * (0x01C44000...) a ses pages 0x01C46000 et 0x01C47000 en 0x0CD3F000 et
 * 0x0CD3E000. Une capture linéaire traduisait à leur place le contenu d'autres
 * pages ; la garde, qui lit les octets par l'adresse virtuelle, refusait avec
 * raison ce code à chaque appel, et le jeu restait sans lui. La suite d'une
 * fonction coupée passe par le répartiteur (--continue-past-end), qui apprend
 * la page suivante là où elle est vraiment. */
static void virtual_run(SH4CPU *cpu, uint32_t delta, uint32_t phys, uint32_t *start, uint32_t *size) {
    SH4CPU copy = *cpu;   /* la recherche dans le TLB avance son compteur : jamais celui du jeu */
    uint32_t first = *start, last = *start + *size;
    uint32_t lo = phys & ~(LEARN_PAGE - 1u), hi = lo + LEARN_PAGE;
    while (lo > first) {
        uint32_t page = lo - LEARN_PAGE, mapped;
        if (!code_page(&copy, page + delta, &mapped) || (mapped & 0x1ffffc00u) != page) break;
        lo = page;
    }
    while (hi < last) {
        uint32_t mapped;
        if (!code_page(&copy, hi + delta, &mapped) || (mapped & 0x1ffffc00u) != hi) break;
        hi += LEARN_PAGE;
    }
    if (lo < first) lo = first;
    if (hi > last) hi = last;
    *start = lo; *size = hi - lo;
}

static int diagnostic_ram_span(const SH4CPU *cpu, uint32_t address, size_t width,
                               const uint8_t **result) {
    uint32_t phys = address & 0x1fffffffu;
    if (!cpu->ram || phys < 0x0c000000u) return 0;
    size_t offset = (size_t)(phys - 0x0c000000u);
    if (offset >= cpu->ram_size || width > (size_t)cpu->ram_size - offset) return 0;
    if (result) *result = cpu->ram + offset;
    return 1;
}

/* Error callbacks often receive a formatted SDK message in r5. Read only
 * guest RAM, stop at its end or 512 bytes, and escape control/binary bytes. */
static void diagnostic_r5(const SH4CPU *cpu) {
    uint32_t address = cpu->r[5];
    const uint8_t *text;
    fprintf(stderr, " R5@%08X=", address);
    if (!diagnostic_ram_span(cpu, address, 1, &text)) {
        fputs("<outside RAM>", stderr);
        return;
    }
    size_t left = cpu->ram_size - ((address & 0x1fffffffu) - 0x0c000000u);
    size_t limit = left < 512u ? left : 512u, used = 0;
    fputc('"', stderr);
    while (used < limit && text[used]) {
        unsigned ch = text[used++];
        if (ch >= 32 && ch <= 126 && ch != '\\' && ch != '"') fputc((int)ch, stderr);
        else fprintf(stderr, "\\x%02X", ch);
    }
    fputc('"', stderr);
    if (used == limit) fputs("<truncated>", stderr);
}

static void diagnostic_callback_table(const SH4CPU *cpu) {
    /* A callback dispatcher can clear r5 before the call. The original table
     * and byte index may still be in r10/r9; never follow either unchecked. */
    uint64_t slot = (uint64_t)cpu->r[10] + cpu->r[9];
    const uint8_t *bytes;
    if (slot <= UINT32_MAX && diagnostic_ram_span(cpu, (uint32_t)slot, 4, &bytes)) {
        uint32_t value;
        memcpy(&value, bytes, sizeof value);
        fprintf(stderr, " callback[%08X]=%08X", (uint32_t)slot, value);
    } else fputs(" callback=<outside RAM or overflow>", stderr);
    if (diagnostic_ram_span(cpu, cpu->r[10], 1, &bytes)) {
        size_t left = cpu->ram_size - ((cpu->r[10] & 0x1fffffffu) - 0x0c000000u);
        size_t count = left < 64u ? left : 64u;
        fprintf(stderr, " table_bytes[%zu]=", count);
        for (size_t i = 0; i < count; i++) fprintf(stderr, "%02X", bytes[i]);
    }
}

/* Une copie déjà prise contient-elle cette fonction, telle qu'elle est en
 * mémoire ? Un niveau exécuté par l'interpréteur (interprete.c) rencontre des
 * centaines de fonctions inconnues du même programme : une copie par fonction
 * épuisait les 48 de la partie, et les suivantes n'étaient pas apprises.
 * Au bord d'une fenêtre la fonction peut être coupée : nouvelle copie.
 * first et last : les pages que le programme voit aujourd'hui à la suite
 * autour d'elle ; une copie qui en montre d'autres n'est plus la sienne. */
static int dump_with(SH4CPU *cpu, const char *dir, uint32_t phys, uint32_t delta, int virtual_code, const char *origin,
                     uint32_t first, uint32_t last) {
    for (unsigned i = g_dumps; i--; ) {
        const LearnedDump *d = &g_dump[i];
        if (strcmp(d->origin, origin) || d->virtual_code != virtual_code || (virtual_code && d->delta != delta)
            || phys < d->start || phys - d->start >= d->size
            || d->start < first || d->start + d->size > last) continue;
        uint32_t place = phys - d->start, length = d->size - place;
        if (length < LEARN_SAME_CODE && !strcmp(origin, "fenetre")) continue;
        if (length > LEARN_SAME_CODE) length = LEARN_SAME_CODE;
        char path[1024];
        static unsigned char old[LEARN_SAME_CODE];
        snprintf(path, sizeof path, "%s/bloc-%03u.bin", dir, i);
        FILE *dump = fopen(path, "rb");
        if (!dump) continue;
        int same = !fseek(dump, (long)place, SEEK_SET) && fread(old, 1, length, dump) == length
                   && !memcmp(old, cpu->ram + (phys - 0x0c000000u), length);
        fclose(dump);
        if (same) return (int)i;
    }
    return -1;
}

static void phantom_unresolved_kind(SH4CPU *cpu, int replaced_boot) {
    if (getenv("PHANTOM_DC_NULL_DIAG") &&
        (!cpu->pc || (cpu->pc & 1u) || !diagnostic_ram_span(cpu, cpu->pc, 2, NULL))) {
        static int n;
        if (n++ < 12) {
            if (!cpu->pc) fprintf(stderr, "[NULL] pr=%08X", cpu->pr);
            else fprintf(stderr, "[INVALIDCALL] target=%08X pr=%08X", cpu->pc, cpu->pr);
            for (int i = 0; i < 16; i++) fprintf(stderr, " r%d=%08X", i, cpu->r[i]);
            diagnostic_r5(cpu);
            diagnostic_callback_table(cpu);
            fprintf(stderr, "\n");
        }
    }
    const char *dir = learn_dir();
    if (!dir) return;
    uint32_t target = cpu->pc, phys = target & 0x1fffffffu;
    int virtual_code = 0;
    /* Code atteint par la MMU (Windows CE : page du noyau en 0x5800, programmes
     * des processus) : c'est la mémoire physique qui contient les instructions,
     * et le répartiteur y cherche la traduction (phys | 0x80000000). L'adresse
     * virtuelle tronquée désignait la mémoire basse, que rien n'apprenait. */
    if ((cpu->mmucr & 1u) && (target < 0x80000000u || target >= 0xC0000000u)) {
        uint32_t mapped;
        if (sh4_mmu_translate(cpu, target, SH4_MMU_INSTRUCTION, &mapped) != SH4_MMU_OK) return;
        phys = mapped & 0x1fffffffu;
        virtual_code = 1;
    }
    if (phys < LEARN_RAM_MIN || phys >= 0x0c000000u + cpu->ram_size || (phys & 1)) return;
    if (!cpu->ram) return;
    uint32_t offset = phys - 0x0c000000u;
    uint32_t length = cpu->ram_size - offset;
    if (length > LEARN_SIGNATURE_BYTES) length = LEARN_SIGNATURE_BYTES;
    uint64_t learned_identity = 0, original_identity = 0;
    unsigned kinds = 0;
    if (phantom_learned_rejection_identity(cpu, phys | 0x80000000u, &learned_identity)) kinds |= 1u;
    if (phantom_original_rejection_identity(cpu, phys | 0x80000000u, &original_identity)) kinds |= 2u;
    uint64_t identity = 14695981039346656037ull ^ kinds;
    if (kinds & 1u) identity = (identity ^ learned_identity) * 1099511628211ull;
    if (kinds & 2u) identity = (identity ^ original_identity) * 1099511628211ull;
    /* A known code change after byte32 must be captured. Mutable stack/data
     * outside emitted ranges must not consume the 48-dump session budget. */
    for (unsigned i = 0; i < g_seen_n; i++)
        if (g_seen[i].address == phys && g_seen[i].identity_kinds == kinds &&
            (kinds ? g_seen[i].identity == identity :
             g_seen[i].length == length && !memcmp(g_seen[i].bytes, cpu->ram + offset, length))) return;
    if (g_seen_n >= LEARN_MAX_TARGETS) return;
    int principal = !replaced_boot && phys >= g_boot_start && phys < g_boot_end;
    uint32_t start = 0, size = 0, delta = target - phys;
    const char *origin = NULL;
    int known = -1;
    if (!principal) {
        int from_disc = block_for(phys, &start, &size);
        uint32_t v = cpu->vbr & 0x1fffffffu;
        int vector = v && (phys == v + 0x100u || phys == v + 0x400u || phys == v + 0x600u);
        uint32_t ram_end = 0x0c000000u + cpu->ram_size;
        if (start < LEARN_RAM_MIN) { size -= LEARN_RAM_MIN - start; start = LEARN_RAM_MIN; }
        if (start + size > ram_end) size = ram_end - start;
        /* Sous la MMU : les seules pages contiguës vues par l'adresse
         * virtuelle, et cette adresse notée après l'origine (8e champ). */
        uint32_t first = 0, last = UINT32_MAX;
        if (virtual_code) {
            uint32_t before = start, after = start + size;
            virtual_run(cpu, delta, phys, &start, &size);
            if (start != before) first = start;
            if (start + size != after) last = start + size;
        }
        origin = replaced_boot ? "programme" : from_disc ? "disque" : vector ? "vecteur" : "fenetre";
        known = dump_with(cpu, dir, phys, delta, virtual_code, origin, first, last);
        if (known < 0 && g_dumps >= LEARN_MAX_DUMPS) return;
    }

    char path[1024];
    /* Created on first use, so a session that met no unknown code leaves
     * nothing behind. */
    snprintf(path, sizeof path, "%s", dir);
    for (char *p = path + 3; *p; p++)
        if (*p == '\\' || *p == '/') { char c = *p; *p = 0; _mkdir(path); *p = c; }
    _mkdir(path);
    snprintf(path, sizeof path, "%s/appels.txt", dir);
    FILE *list = fopen(path, "a");
    if (!list) return;
    int saved = 0, dumped = 0;
    if (principal) {
        saved = fprintf(list, "principal 0x%08X 0x%08X\n", phys | 0x80000000u, cpu->pr) > 0;
    } else {
        unsigned number = known >= 0 ? (unsigned)known : g_dumps;
        int ready = known >= 0;
        if (ready) { start = g_dump[known].start; size = g_dump[known].size; }
        else {
            snprintf(path, sizeof path, "%s/bloc-%03u.bin", dir, number);
            FILE *dump = fopen(path, "wb");
            if (dump) {
                size_t written = fwrite(cpu->ram + (start - 0x0c000000u), 1, size, dump);
                int closed = fclose(dump);
                if (written == size && !closed) ready = dumped = 1;
                else remove(path); /* no incomplete snapshot may be imported */
            }
        }
        if (ready)
            saved = (virtual_code
                     ? fprintf(list, "bloc 0x%08X 0x%08X 0x%08X 0x%08X bloc-%03u.bin %s 0x%08X\n",
                               phys | 0x80000000u, cpu->pr, start | 0x80000000u, size, number, origin,
                               start + delta)
                     : fprintf(list, "bloc 0x%08X 0x%08X 0x%08X 0x%08X bloc-%03u.bin %s\n",
                               phys | 0x80000000u, cpu->pr, start | 0x80000000u, size, number, origin)) > 0;
    }
    if (fclose(list)) saved = 0;
    /* A failed open, short write or flush is retryable. Only successful
     * captures consume the dump budget and suppress future observations. */
    if (saved) {
        if (dumped) {
            g_dump[g_dumps] = (LearnedDump){ start, size, delta, origin, virtual_code };
            g_dumps++;
        }
        g_seen[g_seen_n].identity = identity;
        g_seen[g_seen_n].identity_kinds = (uint8_t)kinds;
        g_seen[g_seen_n].address = phys;
        g_seen[g_seen_n].length = (uint8_t)length;
        memcpy(g_seen[g_seen_n].bytes, cpu->ram + offset, length);
        g_seen_n++;
    }
}

void phantom_unresolved(SH4CPU *cpu) { phantom_unresolved_kind(cpu, 0); }

/* Its original native entry no longer describes these executable bytes.
 * Keep this program as a RAM block even inside the original boot's range. */
void phantom_replaced_boot(SH4CPU *cpu) { phantom_unresolved_kind(cpu, 1); }
