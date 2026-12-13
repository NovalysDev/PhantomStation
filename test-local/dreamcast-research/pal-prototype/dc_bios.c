/**
 * Dreamcast BIOS syscall emulation. See dc_bios.h.
 *
 * Deliberately minimal: each syscall returns what a healthy machine with
 * default settings would, and anything unrecognised is logged and failed
 * rather than silently returning success. A game that gets a plausible answer
 * carries on; one that gets silence stalls, which is the failure we are here
 * to remove.
 */

#include "hal/dc_bios.h"
#include "hal/dc_hardware.h"
#include "hal/dc_ralentis.h"
#include "hal/dc_disques.h"
#include "hal/dc_vmu.h"
#include "platform/platform.h"
#include "hal/aica_pcm.h"
#include "pal_cdda.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

void sh4_call_indirect(SH4CPU *cpu);

void phantom_learn_note_gd(uint32_t dest, uint32_t bytes);   /* learn.c */

/* Research-only: serve GD-ROM sectors directly from the user's CHD. */
int pal_chd_sector(uint32_t lba, unsigned char out[2048]);
unsigned pal_chd_track_count(void);
int pal_chd_track_info(unsigned number, uint32_t *first, uint32_t *end, unsigned *control);

/* 128KB, the size of a Dreamcast's flash. Erased flash reads as 0xFF; starting
 * from zeros makes a game think there is a corrupt block rather than a blank
 * one. Writes land here so a game can read back what it just wrote - a settings
 * partition gets formatted and re-read during boot, and dropping the write
 * turns that into an endless reformat loop. */
#define FLASH_SIZE 0x20000
static uint8_t g_flash_store[FLASH_SIZE];
static int g_flash_ready = 0;

/* Les partitions de la mémoire flash d'une console du commerce (le BIOS les
 * annonce ainsi) : 0 = réglages d'usine, 1 = réservée, 2 = réglages de
 * l'utilisateur (langue, son), 3 = réglages des jeux, 4 = libre. */
static const struct { uint32_t offset, size; } FLASH_PARTS[] = {
    { 0x1A000, 0x02000 },   /* 0 : usine */
    { 0x18000, 0x02000 },   /* 1 : réservée */
    { 0x1C000, 0x04000 },   /* 2 : réglages de l'utilisateur */
    { 0x10000, 0x08000 },   /* 3 : réglages des jeux */
    { 0x00000, 0x10000 },   /* 4 : libre */
};
#define FLASH_PART_COUNT ((int)(sizeof FLASH_PARTS / sizeof FLASH_PARTS[0]))

/* Région de la console : celle du disque (« JUE », octets 0x30 à 0x32 de son
 * en-tête), puisqu'une console n'accepte que les disques de sa région. Un
 * disque qui contient l'Europe garde la console européenne. Unreal Tournament
 * américain, sur une console européenne réglée en français, demandait
 * ENTRY_FRT.DAT, absent de ce disque, et se bloquait au début du match. */
static char disc_region(void) {
    static char region;
    unsigned char s[2048];
    uint32_t lba = 45000;                                 /* zone haute densité d'un GD-ROM */
    if (region) return region;
    for (unsigned n = 0; n <= pal_chd_track_count(); ++n) {
        uint32_t fin; unsigned controle;
        if (n) {
            if (pal_chd_track_info(n, &lba, &fin, &controle)) continue;
            lba -= 150u;                                  /* la table des pistes compte 150 secteurs de plus */
        }
        if (pal_chd_sector(lba, s) || memcmp(s, "SEGA SEGAKATANA", 15)) continue;
        return region = s[0x32] == 'E' ? 'E' : s[0x31] == 'U' ? 'U' : s[0x30] == 'J' ? 'J' : 'E';
    }
    return 'E';
}
/* Les cinq caractères d'usine : version, version, région, langue, télévision
 * (0 = NTSC, 1 = PAL). */
const char *dc_bios_factory_settings(void) {
    char r = disc_region();
    return r == 'U' ? "00110" : r == 'J' ? "00000" : "00211";
}

/* Langue de la console, comme celle choisie dans le menu de la Dreamcast :
 * 0 japonais, 1 anglais, 2 allemand, 3 français, 4 espagnol, 5 italien.
 * PHANTOM_DC_LANGUE=fr/en/de/es/it/ja l'impose ; sinon la langue de
 * PhantomStation (language.txt), et le français à défaut. Un disque vendu
 * seulement hors d'Europe reçoit la langue de son pays : ses autres langues
 * peuvent être incomplètes. */
int dc_bios_console_language(void) {
    static const char *codes[] = { "ja", "en", "de", "fr", "es", "it" };
    char texte[8] = { 0 };
    const char *e = getenv("PHANTOM_DC_LANGUE");
    if (e) snprintf(texte, sizeof texte, "%s", e);
    else if (disc_region() == 'U') return 1;
    else if (disc_region() == 'J') return 0;
    else {
        const char *local = getenv("LOCALAPPDATA");
        char chemin[1024];
        if (local) {
            snprintf(chemin, sizeof chemin, "%s\\PhantomStation\\language.txt", local);
            FILE *f = fopen(chemin, "rb");
            if (f) { size_t n = fread(texte, 1, sizeof texte - 1, f); texte[n] = 0; fclose(f); }
        }
    }
    for (int i = 0; i < 6; ++i)
        if (texte[0] == codes[i][0] && texte[1] == codes[i][1]) return i;
    return 3;
}

/* Somme de contrôle d'un bloc de 64 octets de la flash (sur les 62 premiers). */
static uint16_t flash_crc(const uint8_t *b) {
    unsigned n = 0xFFFF;
    for (int i = 0; i < 62; ++i) {
        n ^= (unsigned)b[i] << 8;
        for (int c = 0; c < 8; ++c) n = (n & 0x8000) ? (n << 1) ^ 0x1021 : n << 1;
    }
    return (uint16_t)(~n & 0xFFFF);
}

/* Une flash vierge n'a aucun réglage : un jeu européen prend alors l'anglais.
 * Une vraie console a, dans la partition 2, le bloc « réglages système »
 * (numéro 5) que le menu de la Dreamcast écrit : c'est là que Grandia II et
 * House of the Dead 2 lisent la langue. La partition commence par l'en-tête
 * « KATANA_FLASH____ » et finit par une carte des blocs occupés (bit à 0). */
static void flash_format_settings(void) {
    memcpy(g_flash_store + 0x1A000, dc_bios_factory_settings(), 5);   /* usine */
    uint8_t *part = g_flash_store + 0x1C000;
    memcpy(part, "KATANA_FLASH____", 16);
    part[16] = 2; part[17] = 0;
    uint8_t *blk = part + 64;                             /* bloc 1 */
    blk[0] = 0x05; blk[1] = 0x00;                         /* réglages système */
    memset(blk + 2, 0, 4);                                /* date du réglage */
    blk[6] = 0xFF;
    blk[7] = (uint8_t)dc_bios_console_language();
    blk[8] = 0;                                           /* stéréo */
    blk[9] = 0;                                           /* démarrage automatique */
    uint16_t crc = flash_crc(blk);
    blk[62] = (uint8_t)crc; blk[63] = (uint8_t)(crc >> 8);
    /* Carte des blocs : un bit par bloc qui suit l'en-tête (le bit 0x80 est le
     * bloc 1). Avec deux bits à 0, les jeux lisaient aussi le bloc 2, vide, et
     * le prenaient pour le réglage le plus récent : anglais. */
    part[0x4000 - 64] = 0x7F;                             /* seul le bloc 1 est occupé */
}

static void flash_init(void) {
    if (g_flash_ready)
        return;
    memset(g_flash_store, 0xFF, sizeof g_flash_store);
    flash_format_settings();
    g_flash_ready = 1;
}

void sh4_bios_set_flashrom(const void *data, uint32_t size) {
    flash_init();
    if (data && size)
        memcpy(g_flash_store, data, size < FLASH_SIZE ? size : FLASH_SIZE);
}

void sh4_bios_install_vectors(SH4CPU *cpu) {
    /* Each vector holds its own address, so a call through the table lands
     * somewhere sh4_bios_syscall() can identify. */
    for (uint32_t v = BIOS_VEC_FIRST; v <= BIOS_VEC_LAST; v += 4)
        sh4_write32(cpu, v, v);
    sh4_write32(cpu, BIOS_VEC_GDROM2, BIOS_ENTRY_GDROM2);
    sh4_write32(cpu, BIOS_VEC_MISC, BIOS_VEC_MISC);
    printf("[BIOS] syscall vectors installed (0x%08X-0x%08X, 0x%08X -> 0x%08X, 0x%08X)\n",
           BIOS_VEC_FIRST, BIOS_VEC_LAST, BIOS_VEC_GDROM2, BIOS_ENTRY_GDROM2, BIOS_VEC_MISC);
}

static int syscall_flashrom(SH4CPU *cpu) {
    uint32_t sel = cpu->r[7];
    { static int on = -1; static int n;
      if (on < 0) on = getenv("PHANTOM_DC_FLASH_TRACE") != NULL;
      /* Relevé : ce que le jeu demande à la mémoire flash (langue, réglages). */
      if (on && n++ < 200)
          printf("[FLASH] appel %u : %08X %08X %08X\n", sel, cpu->r[4], cpu->r[5], cpu->r[6]); }
    switch (sel) {
    case 0: {   /* info(part, &offset, &size) -> 0 ok, -1 bad part */
        int part = (int)cpu->r[4];
        if (part < 0 || part >= FLASH_PART_COUNT)
            return -1;
        sh4_write32(cpu, cpu->r[5], FLASH_PARTS[part].offset);
        sh4_write32(cpu, cpu->r[5] + 4, FLASH_PARTS[part].size);
        return 0;
    }
    case 1: {   /* read(offset, dest, count) -> bytes read, or -1 */
        flash_init();
        uint32_t off = cpu->r[4], dest = cpu->r[5], count = cpu->r[6];
        for (uint32_t i = 0; i < count; i++) {
            uint8_t b = (off + i < FLASH_SIZE) ? g_flash_store[off + i] : 0xFF;
            sh4_write8(cpu, dest + i, b);
        }
        return (int)count;
    }
    case 2: {   /* write(offset, src, count) -> bytes written */
        flash_init();
        uint32_t off = cpu->r[4], src = cpu->r[5], count = cpu->r[6];
        for (uint32_t i = 0; i < count; i++) {
            if (off + i < FLASH_SIZE)
                g_flash_store[off + i] = sh4_read8(cpu, src + i);
        }
        return (int)count;
    }
    case 3: {   /* delete(offset): erase the partition containing it */
        flash_init();
        uint32_t off = cpu->r[4];
        for (int i = 0; i < FLASH_PART_COUNT; i++) {
            if (off >= FLASH_PARTS[i].offset &&
                off < FLASH_PARTS[i].offset + FLASH_PARTS[i].size) {
                memset(g_flash_store + FLASH_PARTS[i].offset, 0xFF,
                       FLASH_PARTS[i].size);
                break;
            }
        }
        return 0;
    }
    default:
        printf("[BIOS] flashrom: unknown selector %u\n", sel);
        return -1;
    }
}

static int syscall_sysinfo(SH4CPU *cpu) {
    switch (cpu->r[7]) {
    case 0:     /* init - copies the unit ID out of flash */
        return 0;
    case 2:     /* id() -> pointer to the 8-byte unit ID */
        return (int)0x8C000068u;
    case 3:     /* ID block used by kbCfgGetId */
        return (int)0x8C000068u;
    default:
        printf("[BIOS] sysinfo: unknown selector %u\n", cpu->r[7]);
        return -1;
    }
}

static int syscall_romfont(SH4CPU *cpu) {
    switch (cpu->r[7]) {
    case 0:     /* address of the ROM font. We have none; say so. */
        return 0;
    case 1:     /* lock */
        return 0;
    case 2:     /* unlock */
        return 0;
    default:
        return 0;
    }
}

/* ---- GD-ROM (GDC) ------------------------------------------------------
 *
 * Games reach the drive through vector 0x8C0000BC, with r7 selecting a call:
 *
 *   0 ReqCmd(cmd, param)     queue a command, returns a request id
 *   1 GetCmdStat(id, stat)   0 idle, 1 processing, 2 complete, -1 error
 *   2 ExecServer()           let the drive make progress
 *   3 InitSystem()           reset the driver
 *   4 GetDrvStat(stat)       stat[0] = drive state, stat[1] = disc type
 *   5 G1DmaEnd(func, param)  from the G1 DMA interrupt: acknowledge it
 *
 * We complete commands synchronously inside ReqCmd - there is no drive to wait
 * for - and report processing, one terminal result, then idle to GetCmdStat.
 * Sector reads are served
 * from the disc's data track, which is what the game actually wants: its files
 * live at absolute LBAs on the disc, not in the extracted directory.
 */

#define GDC_CMD_PIOREAD   16
#define GDC_CMD_DMAREAD   17
#define GDC_CMD_GETTOC    18
#define GDC_CMD_GETTOC2   19
#define GDC_CMD_PLAY      20
#define GDC_CMD_PLAY2     21
#define GDC_CMD_PAUSE     22
#define GDC_CMD_RELEASE   23
#define GDC_CMD_INIT      24
#define GDC_CMD_STOP      33
#define GDC_CMD_REQSTAT   36
#define GDC_CMD_SEEK      27
#define GDC_CMD_GETSCD    34
#define GDC_CMD_GETSES    35
#define GDC_CMD_GETVER    40

#define GDC_SECTOR_SIZE   2048
#define GDC_RAW_SECTOR    2352
#define GDC_DATA_OFFSET   16      /* MODE1: sync + header before user data */

/* Sectors served since we last charged for them. A drive reads about 900 a
 * second. */
static unsigned gdc_sectors_read = 0;
#define GDC_SECTORS_PER_SECOND 900

#define GDC_MAX_TRACKS 24

static struct {
    FILE *f;
    uint32_t start_lba;
    uint32_t sectors;
} g_tracks[GDC_MAX_TRACKS];
static int g_track_count = 0;
static uint32_t g_disc_start_lba = 0;   /* first data track, for the TOC */
static uint32_t g_derniere_fad = 0;     /* après la dernière lecture : position du sous-code */
static uint32_t g_gdc_next_id = 1;
static uint32_t g_gdc_last_id = 0;
static int g_gdc_disque = -1;          /* disque auquel appartient le flux */
/* Octets transférés par les dernières commandes, rendus par GetCmdStat dans
 * sa 3e case comme le BIOS : une bibliothèque de fichiers qui suit la
 * progression d'une lecture asynchrone par ce compteur attendait sans fin
 * quand il restait à zéro. */
#define GDC_SUIVIS 64
/* attente_irq : while busy, the drive will end this command with its
 * interrupt (see GetCmdStat). flux_fini : lecture en flux finie, rendue
 * « terminée » à chaque question tant qu'une requête plus récente ne reprend
 * pas sa case (voir GetCmdStat). */
static struct { uint32_t id, octets, erreur, rapporte, attente_irq, flux_fini; } g_gdc_transferts[GDC_SUIVIS];
/* BC/GD2 select a superfunction in r6: -1 manages this table, 0 is the
 * built-in GD-ROM service, and 1..7 may be supplied by the guest.
 * https://mc.pp.se/dc/syscalls.html (MISC_INIT / MISC_SETVECTOR). */
static uint32_t g_gdc_handlers[8];
static int g_gdc_builtin = 1;
/* Le BIOS n'a qu'une place pour une commande : elle reste prise jusqu'à ce que
 * GetCmdStat ait rendu son résultat, et ReqCmd rend 0 d'ici là. Acceptée, la
 * deuxième effaçait la première dans la bibliothèque de fichiers du jeu, qui ne
 * garde qu'un numéro : Shenmue II demandait la position du disque (34) pendant
 * la lecture de HUMANS.AFS, ne relevait plus jamais cette lecture, et restait
 * noir après « Hong Kong » en attendant son personnage (13/12/2026).
 * Les lectures en flux (38, 39) ont leur propre suivi (g_flux). */
static uint32_t g_gdc_active;
static clock_t g_gdc_active_vue;       /* clock() : temps réel sous Windows */
static int gdc_occupe(void) {
    if (!g_gdc_active) return 0;
    if (g_gdc_transferts[g_gdc_active % GDC_SUIVIS].id != g_gdc_active
            || g_gdc_transferts[g_gdc_active % GDC_SUIVIS].rapporte >= 2) { g_gdc_active = 0; return 0; }
    /* Un résultat que personne ne demande plus : la console resterait bloquée.
     * Dit dans le journal, et la place est rendue comme avant. */
    if (clock() - g_gdc_active_vue > 3 * CLOCKS_PER_SEC) {
        static int dit;
        if (dit++ < 8) printf("[BIOS] gdrom: resultat de la commande %u jamais demande, place rendue\n", g_gdc_active);
        g_gdc_active = 0;
        return 0;
    }
    return 1;
}
/* Used only by the isolated House of the Dead 2 overlay experiment. */
static int g_test_house_overlay = 0;
int dc_test_house_overlay(void) { return g_test_house_overlay; }

void sh4_bios_set_gdrom_track(const char *path, uint32_t start_lba) {
    if (g_track_count >= GDC_MAX_TRACKS) {
        printf("[BIOS] gdrom: too many tracks, ignoring %s\n", path);
        return;
    }
    FILE *f = fopen(path, "rb");
    if (!f) {
        printf("[BIOS] gdrom: cannot open %s\n", path);
        return;
    }
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);

    g_tracks[g_track_count].f = f;
    g_tracks[g_track_count].start_lba = start_lba;
    g_tracks[g_track_count].sectors = (uint32_t)(size / GDC_RAW_SECTOR);
    if (g_track_count == 0)
        g_disc_start_lba = start_lba;
    printf("[BIOS] gdrom: track %d = %s, LBA %u..%u\n",
           g_track_count, path, start_lba,
           start_lba + g_tracks[g_track_count].sectors - 1);
    g_track_count++;
}

/* Copy `count` 2048-byte sectors starting at absolute `lba` into guest memory. */
static void flux_ecrire(SH4CPU *cpu, uint32_t dest, const uint8_t *data, uint32_t n, int dma);
static int gdc_read_sectors_disque(SH4CPU *cpu, uint32_t lba, uint32_t count, uint32_t dest, int dma);
static int gdc_etat_lecteur(void);
/* La lecture du disque est chronométrée pour la surveillance des ralentissements. */
static int gdc_read_sectors(SH4CPU *cpu, uint32_t lba, uint32_t count, uint32_t dest, int dma) {
    dc_ralentis_debut(RAL_DISQUE);
    int r = gdc_read_sectors_disque(cpu, lba, count, dest, dma);
    dc_ralentis_fin(RAL_DISQUE);
    return r;
}

static int gdc_read_sectors_disque(SH4CPU *cpu, uint32_t lba, uint32_t count, uint32_t dest, int dma) {
    if (gdc_etat_lecteur() != 2) return -2;   /* plateau ouvert : aucun support */
    int disque = dc_disques_courant();
    /* Reject ranges whose byte counter or final FAD would wrap. This is
     * checked before touching the source, not after a partial bogus copy. */
    if (count > UINT32_MAX / GDC_SECTOR_SIZE ||
        (count && lba > UINT32_MAX - (count - 1u))) return -1;
    uint8_t sector[GDC_RAW_SECTOR];
    for (uint32_t i = 0; i < count; i++) {
        /* Une longue lecture peut laisser passer F4. Ne jamais réunir des
         * secteurs de deux disques dans une commande commencée sur le premier. */
        if (gdc_etat_lecteur() != 2) return -2;
        if (dc_disques_courant() != disque) return -6;
        memset(sector, 0, sizeof sector);
        gdc_sectors_read++;
        uint32_t want = lba + i;
        for (int t = 0; t < g_track_count; t++) {
            if (want < g_tracks[t].start_lba ||
                want >= g_tracks[t].start_lba + g_tracks[t].sectors)
                continue;
            long off = (long)(want - g_tracks[t].start_lba) * GDC_RAW_SECTOR;
            if (fseek(g_tracks[t].f, off, SEEK_SET) == 0)
                fread(sector, 1, GDC_RAW_SECTOR, g_tracks[t].f);
            break;
        }
        /* GD-ROM commands use FAD, while CHD track addresses use LBA. */
        if (want < 150 || pal_chd_sector(want - 150, sector + GDC_DATA_OFFSET) != 0) {
            fprintf(stderr, "[PAL-CHD] FAD %u unavailable\n", want);
            return -1;
        }
        const uint8_t *user = sector + GDC_DATA_OFFSET;
        uint32_t at = dest + i * GDC_SECTOR_SIZE;

        /* Classic PIO has the same virtual destinations as streaming PIO.
         * A P0 address that looks like RAM must still pass through the MMU.
         * The shared writer keeps the direct memcpy fast path for DMA/P1/P2. */
        const char *watched = getenv("DCRECOMP_TEST_GD_WATCH");
        if (watched) {
            uint32_t phys=at&0x1fffffffu, wa=(uint32_t)strtoul(watched,NULL,0)&0x1fffffffu;
            if (phys <= wa && wa < phys + GDC_SECTOR_SIZE)
                fprintf(stderr,"[TEST-GD-WATCH] fad=%u dest=%08X watch=%08X\n",want,at,wa);
        }
        flux_ecrire(cpu, at, user, GDC_SECTOR_SIZE, dma);
    }
    return 0;
}

/* Lectures en flux (2 décembre 2026) : commandes 38 DMAREAD_STREAM_EX et 39
 * PIOREAD_STREAM_EX, paramètres { FAD, nombre de secteurs, ... }.
 *
 * Le pilote GD-ROM de Windows CE (wsegacd.dll de Sega Rally 2) s'en sert dès
 * que le tampon de destination n'est pas d'un seul tenant. Il attend que
 * GetCmdStat rende 3 (STREAMING), puis prend les données morceau par morceau :
 *   - DMA : REQ_DMA (fonction 6, r4 = requête, r5 -> { destination physique,
 *     octets }) ; sa tâche attend la fin de DMA G1, demande CHECK_DMA (7 : rend
 *     0 au repos, écrit les octets restants) et lance le morceau suivant ;
 *   - PIO : SET_PIO_CALLBACK (11 : r4 = rappel, r5 = son paramètre), puis
 *     CHECK_PIO (13) et REQ_PIO (12) ; le rappel, appelé après chaque
 *     transfert, demande le suivant, et s'efface quand il ne reste rien.
 * La commande est terminée (GetCmdStat 2) quand tout est transféré. Jusque-là
 * le moteur les ignorait (« unhandled command 39 »), et le pilote restait sur
 * sa lecture. Un seul flux à la fois, comme sur le lecteur. */
#define GDC_CMD_DMAREAD_STREAM_EX 38
#define GDC_CMD_PIOREAD_STREAM_EX 39
static struct {
    uint32_t id;              /* requête du flux ; 0 : aucun */
    uint32_t fad;             /* prochain secteur à lire */
    uint32_t restant;         /* octets encore à transférer */
    uint32_t transfere;       /* octets déjà transférés (stat[2]) */
    uint32_t dans_secteur;    /* octets déjà pris dans le secteur en mémoire */
    int dma, fini;            /* fini : tout transféré, « terminé » rendu au moins une fois */
    uint32_t erreur;          /* erreur de lecture durable jusqu'à la commande suivante */
    uint32_t rappel, rappel_param;   /* SET_PIO_CALLBACK */
    uint8_t secteur[GDC_SECTOR_SIZE];
} g_flux;
static int g_flux_rappel_actif, g_flux_rappel_attendu, g_flux_rappel_du;

static int gd_trace(void) {
    static int on = -1;
    if (on < 0) on = getenv("PHANTOM_DC_GD_TRACE") != NULL;
    return on;
}

static void flux_annuler(void) {
    memset(&g_flux, 0, sizeof g_flux);
    g_flux_rappel_attendu = g_flux_rappel_du = 0;
    /* Un InitSystem appelé dans un rappel ne termine pas son cadre natif :
     * le verrou actif reste posé jusqu'au retour de flux_rappel. */
}

static uint32_t gdc_erreur_detail(uint32_t erreur) {
    return erreur == 2 ? 0x3au : erreur == 6 ? 0x28u : erreur == 3 ? 0x11u : 0x20u;
}

/* F4 laisse le plateau ouvert avant de remplacer le disque. Les anciennes
 * lectures ignoraient cet état et les flux ne faisaient même pas progresser
 * le changement : ils pouvaient continuer sur l'ancien disque, ou mélanger
 * l'ancien secteur en cache avec le nouveau disque. Garder les octets déjà
 * transférés, mais rendre l'erreur durable et annuler le rappel en attente.
 * Un flux déjà achevé garde son résultat (flux_fini) pour ses deux clients. */
static int gdc_etat_lecteur(void) {
    int etat = dc_disques_etat_lecteur();
    int disque = dc_disques_courant();
    int change = g_gdc_disque >= 0 && g_gdc_disque != disque;
    g_gdc_disque = disque;
    if (etat != 2 || change) {
        pal_cdda_stop();
        g_derniere_fad = 0;
        if (g_flux.id && g_flux.restant && !g_flux.erreur) {
            uint32_t id = g_flux.id;
            g_flux.erreur = etat != 2 ? 2u : 6u;
            g_flux.rappel = 0;
            g_flux_rappel_attendu = g_flux_rappel_du = 0;
            if (g_gdc_transferts[id % GDC_SUIVIS].id == id) {
                g_gdc_transferts[id % GDC_SUIVIS].octets = g_flux.transfere;
                g_gdc_transferts[id % GDC_SUIVIS].erreur = g_flux.erreur;
                g_gdc_transferts[id % GDC_SUIVIS].rapporte = 2;
                g_gdc_transferts[id % GDC_SUIVIS].flux_fini = 0;
            }
            dc_gdrom_signal_command_end(sh4_get_hardware(), 0);
        }
    }
    return etat;
}

static void flux_crediter_lecture(void) {
    if (gdc_sectors_read) {
        sh4_credit_elapsed_ms(gdc_sectors_read * 1000u / GDC_SECTORS_PER_SECOND);
        gdc_sectors_read = 0;
    }
}

static void flux_ouvrir(uint32_t fad, uint32_t secteurs, int dma) {
    uint32_t rappel = g_flux.rappel, param = g_flux.rappel_param;
    memset(&g_flux, 0, sizeof g_flux);
    g_flux.rappel = rappel; g_flux.rappel_param = param;
    g_flux.fad = fad;
    g_flux.restant = secteurs <= UINT32_MAX / GDC_SECTOR_SIZE ? secteurs * GDC_SECTOR_SIZE : 0;
    g_flux.dans_secteur = GDC_SECTOR_SIZE;   /* aucun secteur lu */
    g_flux.dma = dma;
    g_flux_rappel_du = 0;
}

/* Écrit dans la mémoire du jeu. Le DMA donne une adresse physique ; le PIO
 * copie par le processeur, à une adresse virtuelle s'il le faut (MMU). */
static void flux_ecrire(SH4CPU *cpu, uint32_t dest, const uint8_t *data, uint32_t n, int dma) {
    uint8_t *ram = sh4_get_ram_ptr();
    uint32_t phys = dest & 0x1FFFFFFFu;
    int direct = dma || (dest >= 0x80000000u && dest < 0xC0000000u) || !(cpu->mmucr & 1u);
    if (direct && ram && phys >= DC_RAM_BASE && phys + n <= DC_RAM_BASE + sh4_get_ram_size()) {
        memcpy(ram + (phys - DC_RAM_BASE), data, n);
        if (!dma && n) phantom_learn_note_gd(phys | 0x80000000u, n);
        return;
    }
    if (dma) dest = phys | 0xA0000000u;
    for (uint32_t i = 0; i < n; i++) {
        uint32_t address = dest + i;
        sh4_write8(cpu, address, data[i]);
        if (!dma) {
            /* Record only bytes successfully written, at their real physical
             * pages. A PIO user VA can cross noncontiguous Windows CE pages;
             * truncating that VA or assuming one linear range loses origin. */
            uint32_t written = address & 0x1fffffffu;
            int mapped = !(cpu->mmucr & 1u) || (address >= 0x80000000u && address < 0xc0000000u)
                || sh4_mmu_translate(cpu, address, SH4_MMU_WRITE, &written) == SH4_MMU_OK;
            int in_ram = mapped && ram && written >= DC_RAM_BASE
                && written - DC_RAM_BASE < sh4_get_ram_size();
            /* Commit origin before the next write, which may fault and unwind
             * this C frame. The recorder coalesces adjacent committed bytes. */
            if (in_ram) phantom_learn_note_gd(written | 0x80000000u, 1u);
        }
    }
}

/* Après un transfert PIO, le BIOS appelle le rappel du pilote, qui demande
 * le morceau suivant par REQ_PIO : en boucle ici plutôt qu'en récursion, un
 * flux de plusieurs centaines de morceaux ne creuse pas la pile.
 *
 * Jamais pendant le REQ_PIO lancé hors d'un rappel : le pilote n'avance son
 * tampon ({ destination, octets }) qu'après le retour de REQ_PIO. Appelé
 * aussitôt, le rappel redemandait le même morceau : Sega Rally 2 recevait la
 * 2e moitié du premier secteur de son exécutable par-dessus la 1re (en-têtes
 * PE), et le noyau abandonnait le processus du jeu (erreur 1117, ERROR_IO_DEVICE).
 * Le rappel attend alors le prochain appel GD-ROM du pilote (ses boucles
 * d'attente appellent ExecServer et GetCmdStat), comme le serveur du BIOS. */
static void flux_rappel(SH4CPU *cpu) {
    if (!g_flux.rappel) return;
    if (g_flux_rappel_actif) { g_flux_rappel_attendu = 1; return; }
    /* Les arguments de l'appel en cours (r4-r7) servent encore après. */
    uint32_t pc = cpu->pc, pr = cpu->pr, regs[8];
    memcpy(regs, cpu->r, sizeof regs);
    g_flux_rappel_actif = 1;
    do {
        g_flux_rappel_attendu = 0;
        if (!g_flux.rappel) break;
        cpu->pc = g_flux.rappel;
        cpu->r[4] = g_flux.rappel_param;
        sh4_call_indirect(cpu);
    } while (g_flux_rappel_attendu);
    g_flux_rappel_actif = 0;
    cpu->pc = pc; cpu->pr = pr;
    memcpy(cpu->r, regs, sizeof regs);
}

/* REQ_DMA / REQ_PIO : { destination, octets } depuis la position du flux. */
static int flux_transferer(SH4CPU *cpu, uint32_t id, uint32_t params, int dma) {
    (void)gdc_etat_lecteur();
    if (!g_flux.id || id != g_flux.id || !params || g_flux.erreur) return -1;
    uint32_t dest = sh4_read32(cpu, params), octets = sh4_read32(cpu, params + 4);
    /* REQ_DMA/REQ_PIO refusent un morceau plus grand que le flux restant ;
     * le tronquer annonçait un succès pour des octets jamais copiés. Un DMA
     * vide est également refusé, sans fabriquer une interruption de fin. */
    if (octets > g_flux.restant || (dma && !octets)) return -1;
    if (gd_trace())
        fprintf(stderr, "[GD-FLUX] %s fad=%u octets=%u -> %08X reste=%u\n", dma ? "dma" : "pio",
                g_flux.fad, octets, dest, g_flux.restant);
    uint32_t fait = 0;
    while (fait < octets) {
        (void)gdc_etat_lecteur();
        if (g_flux.erreur) {
            if (dma && fait) phantom_learn_note_gd(dest, fait);
            flux_crediter_lecture();
            return -1;
        }
        if (g_flux.dans_secteur == GDC_SECTOR_SIZE) {
            if (g_flux.fad < 150 || pal_chd_sector(g_flux.fad - 150, g_flux.secteur) != 0) {
                fprintf(stderr, "[PAL-CHD] FAD %u unavailable\n", g_flux.fad);
                /* Les octets déjà copiés restent commis ; le morceau n'est
                 * pas achevé et ne peut pas être rejoué depuis un nouveau
                 * secteur à l'ancienne destination. Le pilote doit voir
                 * l'erreur au lieu d'attendre STREAMING pour toujours. */
                g_flux.erreur = 3;
                g_flux_rappel_attendu = g_flux_rappel_du = 0;
                /* Les requêtes d'état peuvent avoir recyclé ce slot pendant
                 * le flux : ne jamais écraser le résultat d'une autre commande. */
                if (g_gdc_transferts[id % GDC_SUIVIS].id == id) {
                    g_gdc_transferts[id % GDC_SUIVIS].octets = g_flux.transfere;
                    g_gdc_transferts[id % GDC_SUIVIS].erreur = g_flux.erreur;
                    g_gdc_transferts[id % GDC_SUIVIS].rapporte = 2;
                }
                if (dma && fait) phantom_learn_note_gd(dest, fait);
                flux_crediter_lecture();
                /* Erreur de commande, pas une fausse fin de DMA. */
                dc_gdrom_signal_command_end(sh4_get_hardware(), 0);
                return -1;
            }
            g_flux.fad++; g_flux.dans_secteur = 0; gdc_sectors_read++;
        }
        uint32_t n = GDC_SECTOR_SIZE - g_flux.dans_secteur;
        if (n > octets - fait) n = octets - fait;
        flux_ecrire(cpu, dest + fait, g_flux.secteur + g_flux.dans_secteur, n, dma);
        g_flux.dans_secteur += n; fait += n;
        g_flux.restant -= n; g_flux.transfere += n;
    }
    if (dma) phantom_learn_note_gd(dest, octets);
    flux_crediter_lecture();
    if (dma) dc_gdrom_signal_dma_end(sh4_get_hardware());
    if (!g_flux.restant) dc_gdrom_signal_command_end(sh4_get_hardware(), 0);
    if (!dma) {
        if (g_flux_rappel_actif) g_flux_rappel_attendu = 1;   /* demandé par le rappel : suite en boucle */
        else g_flux_rappel_du = 1;                            /* au prochain appel du pilote */
    }
    return 0;
}

static int gdc_exec(SH4CPU *cpu, uint32_t cmd, uint32_t param, uint32_t *transferred) {
    static int logged = 0;
    *transferred = 0;
    /* Lire/jouer/déplacer la tête nécessite le disque. Les commandes de
     * contrôle (INIT, STOP...) restent disponibles plateau ouvert. */
    if (gdc_etat_lecteur() != 2 &&
        (cmd == GDC_CMD_PIOREAD || cmd == GDC_CMD_DMAREAD ||
         cmd == GDC_CMD_DMAREAD_STREAM_EX || cmd == GDC_CMD_PIOREAD_STREAM_EX ||
         cmd == GDC_CMD_PLAY || cmd == GDC_CMD_PLAY2 || cmd == GDC_CMD_RELEASE ||
         cmd == GDC_CMD_SEEK || cmd == GDC_CMD_GETSCD ||
         cmd == GDC_CMD_GETTOC || cmd == GDC_CMD_GETTOC2)) return -2;
    switch (cmd) {
    case GDC_CMD_PIOREAD:
    case GDC_CMD_DMAREAD: {
        pal_cdda_stop();
        /* param -> { lba, count, buffer, ... } */
        uint32_t lba   = sh4_read32(cpu, param);
        uint32_t count = sh4_read32(cpu, param + 4);
        uint32_t dest  = sh4_read32(cpu, param + 8);
        dc_rythme("lecture-disque");
        if (getenv("DCRECOMP_TEST_GD_TRACE"))
            fprintf(stderr, "[TEST-GD] command=%u fad=%u count=%u dest=%08X\n", cmd, lba, count, dest);
        { static unsigned long n = 0, sectors = 0;
          n++; sectors += count;
          if ((n % 200) == 0)
              printf("[BIOS] gdrom: %lu reads, %lu sectors (%lu KB)\n", n, sectors, sectors * 2); }
        if (logged < 8) {
            logged++;
            printf("[BIOS] gdrom read: lba %u x%u -> 0x%08X\n", lba, count, dest);
        }
        int dma = cmd == GDC_CMD_DMAREAD;
        int r = gdc_read_sectors(cpu, lba, count, dest, dma);
        if (!r) { *transferred = count * GDC_SECTOR_SIZE; if (dma) phantom_learn_note_gd(dest, *transferred); if (count) g_derniere_fad = lba + count - 1; }
        if (!r && getenv("DCRECOMP_TEST_HOUSE_OVERLAY2") && (dest & 0x1fffffffu) == 0x0c42e800u) {
            if (lba == 254523u) g_test_house_overlay = 1;
            if (lba == 254270u) g_test_house_overlay = 2;
            fprintf(stderr, "[TEST-OVERLAY] fad=%u active=%d\n", lba, g_test_house_overlay);
        }
        if (gdc_sectors_read) {
            sh4_credit_elapsed_ms(gdc_sectors_read * 1000u / GDC_SECTORS_PER_SECOND);
            gdc_sectors_read = 0;
        }
        return r;
    }
    case GDC_CMD_DMAREAD_STREAM_EX:
    case GDC_CMD_PIOREAD_STREAM_EX: {
        if (!param) return -1;
        pal_cdda_stop();
        uint32_t fad = sh4_read32(cpu, param) & 0x00FFFFFFu, secteurs = sh4_read32(cpu, param + 4);
        if (gd_trace() || logged < 8) {
            logged++;
            printf("[BIOS] gdrom stream %s: fad %u x%u (param3 %08X)\n", cmd == GDC_CMD_DMAREAD_STREAM_EX ? "dma" : "pio",
                   fad, secteurs, sh4_read32(cpu, param + 8));
        }
        if (fad < 150u || !secteurs || secteurs > UINT32_MAX / GDC_SECTOR_SIZE ||
            fad > 0x00ffffffu - (secteurs - 1u)) return -1;
        flux_ouvrir(fad, secteurs, cmd == GDC_CMD_DMAREAD_STREAM_EX);
        g_derniere_fad = fad + secteurs - 1;
        return 0;
    }
    case GDC_CMD_SEEK:
        /* BIOS command 27 seeks to params[0] (24-bit FAD). Commands are
         * synchronous in this runtime; retain the resulting drive position
         * for subcode queries rather than silently ignoring the request. */
        if (!param) return -1;
        { uint32_t fad = sh4_read32(cpu, param) & 0x00FFFFFFu;
          if (fad < 150u || pal_cdda_seek(fad)) return -1;
          g_derniere_fad = fad; }
        return 0;
    case GDC_CMD_PLAY:
    case GDC_CMD_PLAY2: {
        if (!param) return -1;
        uint32_t first = sh4_read32(cpu, param), end = sh4_read32(cpu, param+4);
        unsigned repeat = sh4_read32(cpu, param+8);
        if (cmd == GDC_CMD_PLAY) {
            unsigned last = end;
            if (!first || first > last || pal_chd_track_info(first, &first, NULL, NULL)
                    || pal_chd_track_info(last, NULL, &end, NULL)) return -1;
        } else { first &= 0x00FFFFFFu; end &= 0x00FFFFFFu; }
        int result = pal_cdda_play(first, end, repeat);
        if (!result) aica_pcm_set_external(pal_cdda_sample);
        return result;
    }
    case GDC_CMD_PAUSE: pal_cdda_pause(); return 0;
    case GDC_CMD_RELEASE: pal_cdda_resume(); return 0;
    case GDC_CMD_STOP:
        { uint32_t fad = 0; (void)pal_cdda_status(&fad, NULL); if (fad) g_derniere_fad = fad; }
        pal_cdda_stop(); return 0;
    case GDC_CMD_INIT:
        pal_cdda_stop();
        g_derniere_fad = 0;
        return 0;
    case GDC_CMD_GETVER:
        /* Version du lecteur, comme le BIOS d'origine : le texte est écrit à
         * l'adresse que donne le premier mot des paramètres. Laissée sans
         * réponse, Re-Volt demandait la version puis restait sur un écran noir. */
        if (param) {
            static const char version[] = "GDC Version 1.10 1999-03-31";
            uint32_t dest = sh4_read32(cpu, param);
            uint32_t phys = dest & 0x1FFFFFFFu;
            /* Seulement dans la mémoire principale : une adresse inattendue ne
             * doit jamais écraser autre chose. */
            if (phys >= 0x0C000000u && phys + 32u <= 0x0D000000u) {
                for (uint32_t i = 0; i < sizeof version - 1; i++) sh4_write8(cpu, dest + i, (uint8_t)version[i]);
                sh4_write8(cpu, dest + sizeof version - 1, 0x02);
            }
        }
        return 0;
    case GDC_CMD_GETSCD:
        /* Sous-code (état de la lecture audio du CD et position), comme le BIOS
         * d'origine : { format, taille, adresse }. État et position viennent
         * de la lecture CD audio, ou du dernier accès aux données. Utilisée par
         * Alone in the Dark (27/11/2026), juste avant son menu. */
        if (param) {
            uint32_t format = sh4_read32(cpu, param), size = sh4_read32(cpu, param + 4);
            uint32_t dest = sh4_read32(cpu, param + 8), phys = dest & 0x1FFFFFFFu;
            uint8_t scd[100] = {0};
            unsigned len = format == 0 ? 100u : format == 1 ? 14u : 24u;
            uint32_t audio_fad = 0;
            scd[1] = (uint8_t)pal_cdda_status(&audio_fad, NULL);
            scd[3] = (uint8_t)len;
            if (format == 1) {   /* canal Q : piste de données 1, position courante */
                uint32_t start = 45150u, finish;
                unsigned control = 4, track = 3, count = pal_chd_track_count();
                if (count < 3) track = 1;
                (void)pal_chd_track_info(track, &start, &finish, &control);
                uint32_t fad = audio_fad ? audio_fad : g_derniere_fad ? g_derniere_fad : start;
                for (unsigned number = 1; number <= count; number++) {
                    uint32_t first, end; unsigned flags;
                    if (!pal_chd_track_info(number, &first, &end, &flags) && fad >= first && fad < end) {
                        track = number; start = first; control = flags; break;
                    }
                }
                uint32_t rel = fad >= start ? fad - start : 0;
                scd[4] = (uint8_t)((control << 4) | 1u);
                scd[5] = (uint8_t)track; scd[6] = 1;
                scd[7] = (uint8_t)(rel >> 16); scd[8] = (uint8_t)(rel >> 8); scd[9] = (uint8_t)rel;
                scd[11] = (uint8_t)(fad >> 16); scd[12] = (uint8_t)(fad >> 8); scd[13] = (uint8_t)fad;
            }
            if (size < len) len = size;
            if (phys >= 0x0C000000u && phys + len <= 0x0D000000u) {
                for (unsigned i = 0; i < len; i++) sh4_write8(cpu, dest + i, scd[i]);
                *transferred = len;
            } else return -1;
        }
        return 0;
    case GDC_CMD_REQSTAT: {
        if (!param) return -1;
        uint32_t fad = 0; unsigned repeat = 0;
        unsigned audio = pal_cdda_status(&fad, &repeat), track = 3, control = 4;
        if (!fad) fad = g_derniere_fad ? g_derniere_fad : 45150u;
        for (unsigned number = 1; number <= pal_chd_track_count(); number++) {
            uint32_t first, end; unsigned flags;
            if (!pal_chd_track_info(number, &first, &end, &flags) && first <= fad && fad < end) {
                track = number; control = flags; break;
            }
        }
        unsigned drive = (unsigned)gdc_etat_lecteur();
        if (drive == 2) drive = audio == 0x11 ? 3u : audio == 0x14 ? 9u : 1u;
        uint32_t values[4] = {(repeat << 8) | drive, track,
            0x10000000u | (control << 24) | (fad & 0x00FFFFFFu), 1};
        for (unsigned i = 0; i < 4; i++) {
            uint32_t out = sh4_read32(cpu, param+i*4);
            if (out) sh4_write32(cpu, out, values[i]);
        }
        *transferred = 10;
        return 0;
    }
    case GDC_CMD_GETTOC:
    case GDC_CMD_GETTOC2:
        /* The BIOS returns 99 track words, first/last descriptors and
         * lead-out. Values are FAD, not LBA; the high-density area begins
         * at track 3, and audio tracks must retain their control flags. */
        if (!param) return -1;
        {
            uint32_t area = sh4_read32(cpu, param), out = sh4_read32(cpu, param + 4);
            unsigned count = pal_chd_track_count(), first = area ? 3u : 1u;
            unsigned last = area ? count : count < 2u ? count : 2u;
            if (area > 1 || !out || !count || count > 99 || first > last) return -1;
            for (unsigned i = 0; i < 102; i++) sh4_write32(cpu, out + i*4, UINT32_MAX);
            unsigned first_control = 0, last_control = 0;
            uint32_t leadout = 0;
            for (unsigned number = first; number <= last; number++) {
                uint32_t fad, end; unsigned control;
                if (pal_chd_track_info(number, &fad, &end, &control)) return -1;
                sh4_write32(cpu, out + (number-1)*4, (control << 28) | 0x01000000u | fad);
                if (number == first) first_control = control;
                last_control = control; leadout = end;
            }
            sh4_write32(cpu, out + 99*4, (first_control << 28) | 0x01000000u | (first << 16));
            sh4_write32(cpu, out + 100*4, (last_control << 28) | 0x01000000u | (last << 16));
            sh4_write32(cpu, out + 101*4, (last_control << 28) | 0x01000000u | leadout);
        }
        return 0;
    default: {
        /* Once per command: the read log above used to use up the shared
         * count, and later commands went unreported. */
        static uint64_t seen;
        if (cmd < 64 && !(seen & (1ull << cmd))) {
            seen |= 1ull << cmd;
            printf("[BIOS] gdrom: unhandled command %u (param 0x%08X)\n", cmd, param);
        }
        return 0;
    }
    }
}

static int syscall_gdrom_misc(SH4CPU *cpu) {
    switch (cpu->r[7]) {
    case 0: /* MISC_INIT: restore default vectors and superfunctions. */
        memset(g_gdc_handlers, 0, sizeof g_gdc_handlers);
        g_gdc_builtin = 1;
        sh4_bios_install_vectors(cpu);
        return 0;
    case 1: { /* MISC_SETVECTOR(superfunction, handler or NULL to clear). */
        uint32_t slot = cpu->r[4], handler = cpu->r[5];
        if (slot >= 8) return -1;
        if (handler && (g_gdc_handlers[slot] || (slot == 0 && g_gdc_builtin))) return -1;
        g_gdc_handlers[slot] = handler;
        if (slot == 0) g_gdc_builtin = 0;
        return 0;
    }
    default:
        printf("[BIOS] gdrom misc: unknown selector %u\n", cpu->r[7]);
        return -1;
    }
}

static int syscall_gdrom(SH4CPU *cpu) {
    uint32_t superfunction = cpu->r[6];
    /* Do not treat MISC_SETVECTOR as GetCmdStat: r5 is executable code in
     * this ABI, so the latter would overwrite the handler with 16 bytes. */
    if (superfunction == UINT32_MAX) return syscall_gdrom_misc(cpu);
    if (superfunction >= 8) return -1;
    uint32_t handler = g_gdc_handlers[superfunction];
    if (handler) {
        uint32_t pc = cpu->pc, pr = cpu->pr;
        cpu->pc = handler;
        sh4_call_indirect(cpu);
        int result = (int)cpu->r[0];
        cpu->pc = pc;
        cpu->pr = pr;
        return result;
    }
    if (superfunction != 0 || !g_gdc_builtin) return -1;
    /* Annuler avant de livrer un rappel PIO qui demanderait le morceau suivant. */
    (void)gdc_etat_lecteur();
    /* Les commandes de contrôle annulent/changent le rappel avant sa livraison.
     * L'exécuter d'abord pouvait continuer une lecture que le pilote abandonne
     * ou appeler une fonction qu'il vient de retirer. */
    if (cpu->r[7] != 3 && cpu->r[7] != 8 && cpu->r[7] != 11 &&
        g_flux_rappel_du && !g_flux_rappel_actif) { g_flux_rappel_du = 0; flux_rappel(cpu); }
    if (gd_trace() && cpu->r[7] > 2)
        fprintf(stderr, "[GD] fonction %u r4=%08X r5=%08X\n", cpu->r[7], cpu->r[4], cpu->r[5]);
    switch (cpu->r[7]) {
    case 0: {   /* ReqCmd(cmd, param) -> request id, 0 on refusal */
        static int reqlog = 0;
        if (reqlog < 8) {
            reqlog++;
            printf("[BIOS] gdrom ReqCmd cmd=%u param=0x%08X\n", cpu->r[4], cpu->r[5]);
        }
        if (gdc_occupe()) {
            if (gd_trace())
                fprintf(stderr, "[GD] ReqCmd cmd=%u refusee : commande %u en cours\n", cpu->r[4], g_gdc_active);
            return 0;
        }
        if (!g_gdc_next_id || g_gdc_next_id == UINT32_MAX) g_gdc_next_id = 1;
        uint32_t request_id = g_gdc_next_id++;
        g_gdc_last_id = request_id;
        uint32_t cmd = cpu->r[4];
        uint32_t octets = 0;
        if (gd_trace())
            fprintf(stderr, "[GD] ReqCmd id=%u cmd=%u param=%08X [%08X %08X %08X]\n", request_id, cmd, cpu->r[5],
                    cpu->r[5] ? sh4_read32(cpu, cpu->r[5]) : 0, cpu->r[5] ? sh4_read32(cpu, cpu->r[5] + 4) : 0,
                    cpu->r[5] ? sh4_read32(cpu, cpu->r[5] + 8) : 0);
        /* Un flux fini libère le lecteur à la commande suivante ; sa requête
         * reste « terminée » (flux_fini, voir GetCmdStat). */
        if (g_flux.fini || g_flux.erreur) { g_flux.id = 0; g_flux.fini = 0; g_flux.erreur = 0; }
        int lu = gdc_exec(cpu, cmd, cpu->r[5], &octets);
        if (lu == 0 && (cmd == GDC_CMD_DMAREAD_STREAM_EX || cmd == GDC_CMD_PIOREAD_STREAM_EX))
            g_flux.id = request_id;
        {
          g_gdc_transferts[request_id % GDC_SUIVIS].id = request_id;
          g_gdc_transferts[request_id % GDC_SUIVIS].octets = octets;
          g_gdc_transferts[request_id % GDC_SUIVIS].erreur = lu == 0 ? 0 : lu == -2 ? 2u : lu == -6 ? 6u :
              (cmd == GDC_CMD_PIOREAD || cmd == GDC_CMD_DMAREAD) ? 3u : 5u;
          g_gdc_transferts[request_id % GDC_SUIVIS].rapporte = 0;
          /* Une lecture DMA et une demande d'état réussies finissent par
           * l'interruption du lecteur (voir GetCmdStat). Les autres commandes
           * gardent 0 : la table des pistes, servie par le BIOS sans le
           * lecteur, doit s'achever sur le fil demandeur. */
          g_gdc_transferts[request_id % GDC_SUIVIS].attente_irq = lu == 0
              && (cmd == GDC_CMD_DMAREAD || cmd == GDC_CMD_REQSTAT);
          g_gdc_transferts[request_id % GDC_SUIVIS].flux_fini = 0; }
        g_gdc_active = cmd == GDC_CMD_DMAREAD_STREAM_EX || cmd == GDC_CMD_PIOREAD_STREAM_EX ? 0 : request_id;
        g_gdc_active_vue = clock();
        /* Tell the driver its command finished. It registered a completion
         * callback and is waiting on the drive's interrupt, so finishing
         * quietly leaves it waiting forever. */
        dc_gdrom_signal_command_end(sh4_get_hardware(), cmd == GDC_CMD_DMAREAD && lu == 0);
        return (int)request_id;
    }
    case 1: {   /* GetCmdStat(id, stat[4]).
                 * 0 NO_ACTIVE, 1 PROCESSING, 2 COMPLETED, 3 ABORTED. Callers
                 * spin while PROCESSING and treat anything but COMPLETED as a
                 * failure - returning 0 here made every command look like it
                 * had never been queued, so the game retried CMD_INIT forever. */
        /* Lecture en flux : STREAMING (3) tant qu'il reste des données, puis
         * COMPLETED à chaque question, même après la commande suivante, tant
         * que sa case n'est pas reprise par une requête plus récente
         * (flux_fini). stat[2] : octets déjà transférés. Le pilote de
         * Windows CE demande deux fois l'état d'un flux fini (sa tâche, puis
         * le demandeur) et prend « aucune commande » pour une erreur
         * d'entrée-sortie (0xC0000185, erreur 1117) : le noyau de Sega
         * Rally 2 abandonnait alors le processus du jeu.
         * Sa tâche peut aussi redemander après que le demandeur a lancé la
         * lecture suivante : réveillée par la fin du flux, elle attendait la
         * section critique du pilote avec l'ancien numéro (0x01DB19AC de
         * wsegacd.dll). « Aucune commande » terminait alors en erreur la
         * lecture suivante, déjà en cours, et le jeu revenait au menu du
         * BIOS (03/12/2026). Les autres commandes gardent leur résultat
         * livré une seule fois. */
        if (g_flux.id && cpu->r[4] == g_flux.id) {
            if (cpu->r[5]) {
                for (int i = 0; i < 4; i++) sh4_write32(cpu, cpu->r[5] + i * 4, 0);
                sh4_write32(cpu, cpu->r[5] + 8, g_flux.transfere);
                if (g_flux.erreur) {
                    sh4_write32(cpu, cpu->r[5], g_flux.erreur);
                    sh4_write32(cpu, cpu->r[5] + 4, gdc_erreur_detail(g_flux.erreur));
                }
            }
            if (g_flux.erreur) return -1;
            if (g_flux.restant) return 3;
            if (gd_trace() && !g_flux.fini)
                fprintf(stderr, "[GD-FLUX] requete %u terminee (%u octets)\n", g_flux.id, g_flux.transfere);
            g_flux.fini = 1;
            if (g_gdc_transferts[g_flux.id % GDC_SUIVIS].id == g_flux.id) {
                g_gdc_transferts[g_flux.id % GDC_SUIVIS].rapporte = 2;
                g_gdc_transferts[g_flux.id % GDC_SUIVIS].octets = g_flux.transfere;
                g_gdc_transferts[g_flux.id % GDC_SUIVIS].flux_fini = 1;
            }
            return 2;
        }
        if (cpu->r[5]) {
            for (int i = 0; i < 4; i++)
                sh4_write32(cpu, cpu->r[5] + i * 4, 0);
            /* stat[2] : octets transférés par cette commande, comme le BIOS. */
            uint32_t id = cpu->r[4];
            if (g_gdc_transferts[id % GDC_SUIVIS].id == id)
                sh4_write32(cpu, cpu->r[5] + 8, g_gdc_transferts[id % GDC_SUIVIS].octets);
        }
        uint32_t request = cpu->r[4];
        if (request == g_gdc_active) g_gdc_active_vue = clock();
        /* Flux fini, commande suivante lancée : toujours « terminé ». */
        if (request && g_gdc_transferts[request % GDC_SUIVIS].id == request
                && g_gdc_transferts[request % GDC_SUIVIS].flux_fini) return 2;
        if (!request || g_gdc_transferts[request % GDC_SUIVIS].id != request
                || g_gdc_transferts[request % GDC_SUIVIS].rapporte >= 2) return 0;
        uint32_t error = g_gdc_transferts[request % GDC_SUIVIS].erreur;
        if (error && cpu->r[5]) {
            sh4_write32(cpu, cpu->r[5], error);
            sh4_write32(cpu, cpu->r[5] + 4, gdc_erreur_detail(error));
        }
        /* Report PROCESSING once, then COMPLETED. A driver written against a
         * real drive watches for the busy->done transition; handing it
         * COMPLETED on the first ask means that edge never happens, and the
         * ones that latch state on it just reissue the command forever. */
        /* Busy is a transition of this request, not of the last request
         * any task happened to poll. Alternating A/B polls must not make
         * both requests appear busy again forever. */
        /* stat[3] is the BIOS's ATA wait state while busy: 0 internal, 1 the
         * drive's interrupt, 2/3 DRQ, 4 BSY. A DMA read ends with the drive's
         * interrupt, so the BIOS waits for it (1). The Windows CE GD-ROM driver
         * (wsegacd.dll) then returns PENDING and leaves the end of the command
         * to its interrupt thread, which runs in kernel mode and starts the
         * next queued request from there. With 0 it polled on the requesting
         * thread instead, and wdmlib started the next request on that thread:
         * Sega Rally 2's media-check thread, in user mode, ran the kernel
         * loader's page-in of MAINMODE.DLL and stopped on copying into its
         * kernel buffer (bad-address 8CEE6AB4 / 8CBB3EB0).
         * La demande d'état (36) attend aussi l'interruption du lecteur
         * (03/12/2026) : celle que le fil de contrôle de Sega Rally 2 envoie
         * toutes les quelques secondes répondait 0. Il attendait 5 ms, le jeu
         * demandait pendant ce temps une lecture mise en file, puis ce fil
         * achevait lui-même la demande d'état et wdmlib démarrait sur lui la
         * lecture du jeu : elle échouait avant même d'atteindre le lecteur,
         * ReadFile rendait l'erreur 1117 (0xC0000185, course_se.mpb ou
         * corolla.mpb) et le jeu revenait au menu du BIOS. Ses valeurs vont
         * dans des variables du pilote, prévues pour une fin différée. La
         * table des pistes (18/19) est au contraire écrite sur la pile du
         * demandeur : laissée à la tâche d'interruption, elle n'arrivait plus
         * et le jeu ne lisait plus le disque. Les lectures PIO, les autres
         * commandes, les commandes en erreur et les réponses finales
         * gardent 0. */
        if (!g_gdc_transferts[request % GDC_SUIVIS].rapporte) {
            g_gdc_transferts[request % GDC_SUIVIS].rapporte = 1;
            if (g_gdc_transferts[request % GDC_SUIVIS].attente_irq && cpu->r[5])
                sh4_write32(cpu, cpu->r[5] + 12, 1);
            return 1;   /* PROCESSING */
        }
        /* A terminal result is delivered once. Further queries for this
         * request are idle, including after an error. Retain its diagnostic
         * metadata without reviving the request or replaying its operation. */
        g_gdc_transferts[request % GDC_SUIVIS].rapporte = 2;
        return error ? -1 : 2;   /* ERROR or COMPLETED */
    }
    case 2:     /* ExecServer - nothing to advance, we finish synchronously */
        return 0;
    case 3:     /* InitSystem */
        g_gdc_active = 0;
        g_gdc_next_id = 1;
        g_gdc_last_id = 0;
        memset(g_gdc_transferts, 0, sizeof g_gdc_transferts);
        flux_annuler();
        pal_cdda_stop();
        return 0;
    case 5:     /* G1DmaEnd(callback, param), from the game's G1 DMA interrupt:
                 * the BIOS acknowledges the interrupt and runs the callback.
                 * Ignored, the bit stayed raised and the handler ran again on
                 * every poll. */
        dc_hw_write32(sh4_get_hardware(), 0x005F6900, 1u << 14);
        if (cpu->r[4]) { cpu->pc = cpu->r[4]; cpu->r[4] = cpu->r[5]; sh4_call_indirect(cpu); }
        return 0;
    case 6:     /* REQ_DMA_TRANS(requête, { destination, octets }) */
    case 12:    /* REQ_PIO_TRANS(requête, { destination, octets }) */
        return flux_transferer(cpu, cpu->r[4], cpu->r[5], cpu->r[7] == 6);
    case 7:     /* CHECK_DMA_TRANS(requête, &restant) : 0, rien en cours */
    case 13:    /* CHECK_PIO_TRANS(requête, &restant) */
        if (cpu->r[5]) sh4_write32(cpu, cpu->r[5], g_flux.id && cpu->r[4] == g_flux.id ? g_flux.restant : 0);
        return g_flux.id && cpu->r[4] == g_flux.id && g_flux.erreur ? -1 : 0;
    case 8:     /* ABORT_COMMAND(requête) */
        if (cpu->r[4] == g_gdc_active) g_gdc_active = 0;
        if (g_flux.id && cpu->r[4] == g_flux.id) {
            g_flux.id = 0; g_flux.restant = 0;
            g_flux_rappel_attendu = g_flux_rappel_du = 0;
        }
        return 0;
    case 11:    /* SET_PIO_CALLBACK(rappel, paramètre) ; 0 l'efface */
        g_flux.rappel = cpu->r[4]; g_flux.rappel_param = cpu->r[5];
        if (!g_flux.rappel) g_flux_rappel_attendu = g_flux_rappel_du = 0;
        return 0;
    case 4:     /* GetDrvStat(stat[2]): standby, and a GD-ROM in the drive */
        if (cpu->r[4]) {
            /* Drive status: 0 busy, 1 pause, 2 standby, 3 play, 4 seek,
             * 5 scan, 6 open, 7 no disc, 8 retry, 9 error.
             * Disc type: 0x00 CDDA, 0x10 CDROM, 0x20 XA, 0x30 CDI, 0x80 GDROM. */
            /* standby: disc in, idle ; 6 (open) a few moments while F4 changes the disc. */
            unsigned drive = (unsigned)gdc_etat_lecteur();
            unsigned audio = pal_cdda_status(NULL, NULL);
            if (drive == 2 && audio == 0x11) drive = 3;
            else if (drive == 2 && (audio == 0x12 || audio == 0x13)) drive = 1;
            else if (drive == 2 && audio == 0x14) drive = 9;
            sh4_write32(cpu, cpu->r[4], drive);
            sh4_write32(cpu, cpu->r[4] + 4, 0x80); /* GD-ROM */
        }
        return 0;
    default: {
        static unsigned seen;
        if (cpu->r[7] == 9) g_gdc_active = 0;   /* RESET */
        if (cpu->r[7] < 32 && !(seen & (1u << cpu->r[7]))) {
            seen |= 1u << cpu->r[7];
            printf("[BIOS] gdrom: unhandled function %u (r4=%08X r5=%08X)\n", cpu->r[7], cpu->r[4], cpu->r[5]);
        }
        return -1;
    }
    }
}

/* Vecteur « divers » (0x8C0000E0), r4 choisit l'appel.
 *   2 : vérification du disque. Le BIOS relit le début du disque (l'IP.BIN) en
 *       0x8C008100 ; le jeu y compare ensuite son numéro de produit. Le vecteur
 *       était vide : Alone in the Dark sautait à l'adresse 0, la comparaison
 *       échouait, et le jeu grisait « Nouvelle partie » (27/11/2026).
 *   1/3 : retour au menu BIOS/CD, sans retour dans le jeu.
 *   0 : initialisation. */
extern void dcrecomp_dump_calltrace(int count) __attribute__((weak));
static int syscall_misc(SH4CPU *cpu) {
    static unsigned logged;
    if (logged++ < 8) printf("[BIOS] misc r4=%u\n", cpu->r[4]);
    if (cpu->r[4] == 1 || cpu->r[4] == 3) {
        /* Exit to the BIOS/CD menu never returns to the game's callers.
         * There is no console menu in this standalone runtime: close the
         * game instead of continuing through its already dismantled state. */
        printf("[BIOS] exit requested: menu=%u\n", cpu->r[4]);
        /* Scalar guest state only: identify the exit caller without another
         * memory read, IRQ poll, suspended sampler or guest-state change. */
        printf("[BIOS-EXIT] pc=%08X pr=%08X sp=%08X sr=%08X "
               "r0=%08X r1=%08X r2=%08X r3=%08X r4=%08X r5=%08X r6=%08X r7=%08X\n",
               cpu->pc, cpu->pr, cpu->r[15], cpu->sr, cpu->r[0], cpu->r[1],
               cpu->r[2], cpu->r[3], cpu->r[4], cpu->r[5], cpu->r[6], cpu->r[7]);
        /* Atelier : PHANTOM_DC_EXIT_CALLTRACE=1 ajoute les derniers appels
         * indirects, pris dans le tableau du répartiteur (aucune lecture de
         * la mémoire du jeu), pour trouver le code qui demande la sortie. */
        if (getenv("PHANTOM_DC_EXIT_CALLTRACE") && dcrecomp_dump_calltrace) dcrecomp_dump_calltrace(256);
        dc_vmu_close();
        platform_shutdown();
        fflush(NULL);
        exit(0);
    }
    if (cpu->r[4] == 2) {
        /* Zone haute densité d'un GD-ROM : LBA 45000, soit FAD 45150. */
        uint32_t fad = g_track_count ? g_disc_start_lba : 45150u;
        if (gdc_read_sectors(cpu, fad, 7, 0x8C008100u, 0) != 0) return -1;
    }
    return 0;
}

bool sh4_bios_syscall(SH4CPU *cpu) {
    uint32_t pc = cpu->pc & 0x1FFFFFFF;
    uint32_t vec = pc | 0x8C000000u;
    if ((vec < BIOS_VEC_FIRST || vec > BIOS_VEC_LAST) && vec != BIOS_VEC_MISC &&
        vec != BIOS_VEC_GDROM2 && vec != BIOS_ENTRY_GDROM2)
        return false;

    int result;
    switch (vec) {
    case BIOS_VEC_SYSINFO:  result = syscall_sysinfo(cpu);  break;
    case BIOS_VEC_ROMFONT:  result = syscall_romfont(cpu);  break;
    case BIOS_VEC_FLASHROM: result = syscall_flashrom(cpu); break;
    case BIOS_VEC_GDROM:    result = syscall_gdrom(cpu);    break;
    /* BIOS vector C0 and the directly called 10F0 entry share BC's handler;
     * r6/r7 are already in the GD-ROM ABI, so no argument conversion occurs. */
    case BIOS_VEC_GDROM2:
    case BIOS_ENTRY_GDROM2: result = syscall_gdrom(cpu);    break;
    case BIOS_VEC_MISC:     result = syscall_misc(cpu);     break;
    default:                return false;
    }
    /* PHANTOM_DC_GD_TRACE : aussi ce que GetCmdStat rend au pilote. */
    if ((vec == BIOS_VEC_GDROM || vec == BIOS_VEC_GDROM2 || vec == BIOS_ENTRY_GDROM2) && gd_trace()
            && cpu->r[6] == 0 && cpu->r[7] == 1) {
        static uint32_t dernier_id; static int dernier = 99;
        if (cpu->r[4] != dernier_id || result != dernier)
            fprintf(stderr, "[GD] GetCmdStat id=%u -> %d pr=%08X stat=[%08X %08X %08X %08X]\n", cpu->r[4], result, cpu->pr,
                    cpu->r[5] ? sh4_read32(cpu, cpu->r[5]) : 0, cpu->r[5] ? sh4_read32(cpu, cpu->r[5] + 4) : 0,
                    cpu->r[5] ? sh4_read32(cpu, cpu->r[5] + 8) : 0, cpu->r[5] ? sh4_read32(cpu, cpu->r[5] + 12) : 0);
        dernier_id = cpu->r[4]; dernier = result;
    }

    cpu->r[0] = (uint32_t)result;
    /* The thunk reached us with `jmp`, so the return address is still in pr and
     * our C caller returns there naturally. */
    return true;
}
