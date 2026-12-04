/* Les 64 voix de la puce son AICA de la Dreamcast (sans le processeur
 * d'effets DSP ni le filtre). Comportement des voies vérifié face à Flycast
 * (GPL-2.0) : https://github.com/flyinghead/flycast/blob/master/core/hw/aica/sgc_if.cpp
 *
 * Chaque voie joue un échantillon (PCM 16 ou 8 bits, ADPCM Yamaha, ou bruit)
 * et le façonne comme la vraie puce :
 *  - enveloppe de volume (attaque, déclin 1, déclin 2, relâchement) : une note
 *    qu'on lâche s'éteint selon sa vitesse de relâchement au lieu d'être coupée ;
 *  - LFO : vibrato (hauteur) et trémolo (volume) ;
 *  - volume total (TL), niveau direct (DISDL) et placement gauche-droite
 *    (DIPAN) par pas de décibels, volume général (MVOL) ;
 *  - une voie qui finit (échantillon sans boucle arrivé au bout, enveloppe
 *    éteinte) remet à zéro son bit « touche enfoncée » (KYONB), comme la puce.
 *    Sans ça, chaque nouvelle note de n'importe quelle voie relançait tous les
 *    bruitages déjà finis : le son « bugé » de Grandia II.
 *  - l'état relu par le pilote son (registre 0x2810 : fin de boucle, étape et
 *    niveau de l'enveloppe ; 0x2814 : position). */
#include <stdio.h>
#include "hal/aica_pcm.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define CHANNELS 64
#define RAM_MASK 0x1fffffu
#define EG_BITS 16
#define KYONB 0x4000u

enum { ATTAQUE, DECLIN1, DECLIN2, RELACHE };

typedef struct {
    int active;
    uint32_t ca, frac;            /* position : échantillon et fraction sur 10 bits */
    int s0, s1;                   /* échantillon courant et suivant (interpolation) */
    int quant, loop_quant, loop_s0, in_loop;   /* décodeur ADPCM */
    int looped;                   /* fin de boucle atteinte (bit LP de 0x2810) */
    unsigned joues;               /* echantillons joues depuis le key-on */
    int32_t eg;                   /* atténuation de l'enveloppe : 10 bits << 16 */
    int etat;
    uint32_t lfo_compte; uint8_t lfo_pas;
    uint32_t bruit;
    uint32_t lea;                 /* dernière fin de boucle vue (pour 0x2814) */
} Voie;

static Voie voies[CHANNELS];
static unsigned g_mvol = 15, g_mono;
static void (*g_external_source)(int16_t stereo[2]);
void aica_pcm_set_external(void (*read_frame)(int16_t stereo[2])) { g_external_source = read_frame; }

/* A short aggregate per 10 s helps distinguish input decoder clipping,
 * an overloaded mix and audio dropouts without recording voices. */
static struct {
    uint64_t frames, voice_samples, voice_rail, adpcm_samples, adpcm_rail;
    uint64_t dsp_only, limiter_frames, over_frames, output_near;
    uint32_t mix_peak, output_peak;
} g_diag;
static uint64_t g_diag_total_frames;

void aica_pcm_diagnostic_flush(void) {
    if (!g_diag.frames && !g_diag.adpcm_samples) return;
    printf("[AUDIO-DIAG] pos_ms=%llu frames=%llu mix_peak=%u limite=%llu "
           "hors_plage=%llu sortie_peak=%u sortie_proche_max=%llu "
           "voix=%llu voix_proche_max=%llu adpcm=%llu adpcm_sature=%llu dsp_seul=%llu\n",
           (unsigned long long)(g_diag_total_frames * 1000u / 44100u),
           (unsigned long long)g_diag.frames, g_diag.mix_peak,
           (unsigned long long)g_diag.limiter_frames, (unsigned long long)g_diag.over_frames,
           g_diag.output_peak, (unsigned long long)g_diag.output_near,
           (unsigned long long)g_diag.voice_samples, (unsigned long long)g_diag.voice_rail,
           (unsigned long long)g_diag.adpcm_samples, (unsigned long long)g_diag.adpcm_rail,
           (unsigned long long)g_diag.dsp_only);
    memset(&g_diag, 0, sizeof g_diag);
}

/* Atténuation en 1/16 de doublement (0,375 dB) -> gain x.15 ; >= 256 muet. */
static int32_t tl_lut[1024];
static int32_t volume_lut[16];
static uint32_t att_sps[64], dsr_sps[64];
static int plfo_tab[8][256];
static int tables_pretes;

/* DISDL, IMXL et le côté atténué de DIPAN : 3 dB par pas, 0 = muet. */
static const uint32_t send_level[16] = {
    255, 14 << 3, 13 << 3, 12 << 3, 11 << 3, 10 << 3, 9 << 3, 8 << 3,
    7 << 3, 6 << 3, 5 << 3, 4 << 3, 3 << 3, 2 << 3, 1 << 3, 0
};
/* Durée (ms) d'une attaque complète, et d'un déclin complet, pour chaque vitesse. */
static const double attack_ms[64] = {
    -1,-1,8100.0,6900.0,6000.0,4800.0,4000.0,3400.0,3000.0,2400.0,2000.0,1700.0,1500.0,
    1200.0,1000.0,860.0,760.0,600.0,500.0,430.0,380.0,300.0,250.0,220.0,190.0,150.0,130.0,110.0,95.0,
    76.0,63.0,55.0,47.0,38.0,31.0,27.0,24.0,19.0,15.0,13.0,12.0,9.4,7.9,6.8,6.0,4.7,3.8,3.4,3.0,2.4,
    2.0,1.8,1.6,1.3,1.1,0.93,0.85,0.65,0.53,0.44,0.40,0.35,0.0,0.0
};
static const double dsr_ms[64] = {
    -1,-1,118200.0,101300.0,88600.0,70900.0,59100.0,50700.0,44300.0,35500.0,29600.0,25300.0,22200.0,17700.0,
    14800.0,12700.0,11100.0,8900.0,7400.0,6300.0,5500.0,4400.0,3700.0,3200.0,2800.0,2200.0,1800.0,1600.0,1400.0,1100.0,
    920.0,790.0,690.0,550.0,460.0,390.0,340.0,270.0,230.0,200.0,170.0,140.0,110.0,98.0,85.0,68.0,57.0,49.0,43.0,34.0,
    28.0,25.0,22.0,18.0,14.0,12.0,11.0,8.5,7.1,6.1,5.4,4.3,3.6,3.1
};
/* Profondeur du vibrato, en centièmes de demi-ton, pour PLFOS 0..7. */
static const float plfos_cents[8] = { 0.f, 3.61f, 7.22f, 14.44f, 28.88f, 57.75f, 115.5f, 231.f };

static void tables(void) {
    if (tables_pretes) return;
    for (int i = 0; i < 1024; ++i) tl_lut[i] = i < 256 ? (int32_t)(32768.0 / pow(2.0, i / 16.0)) : 0;
    volume_lut[0] = 0;
    for (int i = 1; i < 16; ++i) volume_lut[i] = (int32_t)(32768.0 / pow(2.0, (15 - i) / 2.0));
    for (int i = 0; i < 64; ++i) {
        double t = attack_ms[i];
        att_sps[i] = t < 0 ? 0 : t == 0 ? 1u << 16
                   : (uint32_t)lround((1.0 / (1.0 - 1.0 / pow(0x280, 1.0 / (44.1 * t)))) * (1 << 16));
        double tous = 1024.0 * (1 << EG_BITS) - 1;
        t = dsr_ms[i];
        dsr_sps[i] = t < 0 ? 0 : t == 0 ? (uint32_t)tous : (uint32_t)lround(tous / (44.1 * t));
    }
    for (int s = 0; s < 8; ++s)
        for (int i = -128; i < 128; ++i)
            plfo_tab[s][i + 128] = (int)(1024.f * powf(2.f, plfos_cents[s] * i / 128.f / 1200.f));
    tables_pretes = 1;
}

static void dsp_reset(void);

void aica_pcm_reset(void) {
    tables();
    dsp_reset();
    memset(voies, 0, sizeof voies);
    memset(&g_diag, 0, sizeof g_diag);
    g_diag_total_frames = 0;
    for (int ch = 0; ch < CHANNELS; ++ch) { voies[ch].etat = RELACHE; voies[ch].eg = 0x3FF << EG_BITS; }
    g_mvol = 15; g_mono = 0;
}

void aica_pcm_set_master(unsigned mvol, unsigned mono) { g_mvol = mvol & 15; g_mono = mono != 0; }

int aica_pcm_channel_active(unsigned ch) { return ch < CHANNELS && voies[ch].active; }

uint32_t aica_pcm_position(unsigned ch) {
    if (ch >= CHANNELS) return 0;
    uint32_t ca = voies[ch].ca, lea = voies[ch].lea;
    /* Comme la vraie puce, la position lue ne colle jamais tout à fait à la fin. */
    if (lea > 3 && ca > lea - 3) ca = lea - 3;
    return ca & 0xffffu;
}

uint32_t aica_pcm_status_ex(unsigned ch, int clear) {
    if (ch >= CHANNELS) return 0x1FFF | (RELACHE << 13);
    Voie *c = &voies[ch];
    int32_t aeg = c->eg >> EG_BITS;
    uint32_t v = (c->looped ? 0x8000u : 0) | ((uint32_t)c->etat << 13) | (aeg > 0x3BF ? 0x1FFFu : (uint32_t)aeg);
    if (clear) c->looped = 0;   /* LP s'efface sur le mot ou l'octet haut, pas l'octet bas */
    return v;
}

uint32_t aica_pcm_status(unsigned ch) {
    return aica_pcm_status_ex(ch, 1);
}

static int adpcm(unsigned nib, int prev, int *quant) {
    static const int qs[8] = { 0x0e6, 0x0e6, 0x0e6, 0x0e6, 0x133, 0x199, 0x200, 0x266 };
    int d = (*quant * (int)(2 * (nib & 7u) + 1)) >> 3;
    if (d > 0x7FFF) d = 0x7FFF;
    int v = prev + ((nib & 8u) ? -d : d);
    ++g_diag.adpcm_samples;
    if (v < -32768 || v > 32767) ++g_diag.adpcm_rail;
    int q = (*quant * qs[nib & 7u]) >> 8;
    *quant = q < 127 ? 127 : q > 24576 ? 24576 : q;
    return v < -32768 ? -32768 : v > 32767 ? 32767 : v;
}

typedef struct { unsigned fmt, lpctl, lpslnk; uint32_t sa, lsa, lea; } Flux;

static void flux(const uint32_t *v, Flux *f) {
    f->fmt = (v[0] & 0x400u) ? 4 : (v[0] >> 7) & 3u;     /* SSCTL = bruit */
    f->lpctl = (v[0] >> 9) & 1u;
    f->lpslnk = (v[5] >> 14) & 1u;
    f->sa = ((v[0] & 0x7fu) << 16) | (v[1] & 0xffffu);
    if (f->fmt == 0) f->sa &= ~1u;
    f->lsa = v[2] & 0xffffu;
    f->lea = v[3] & 0xffffu;
    if (f->fmt == 3) f->lea = (f->lea + 3u) & ~3u;        /* ADPCM long : fin alignée sur 4 */
}

static int nibble(const uint8_t *ram, uint32_t sa, uint32_t i) {
    return (ram[(sa + (i >> 1)) & RAM_MASK] >> ((i & 1u) * 4u)) & 15;
}

static int pcm(const uint8_t *ram, Voie *c, const Flux *f, uint32_t i) {
    if (f->fmt == 0) {
        uint32_t at = (f->sa + i * 2u) & RAM_MASK;
        return (int16_t)(ram[at] | ((uint16_t)ram[(at + 1) & RAM_MASK] << 8));
    }
    if (f->fmt == 1) return (int8_t)ram[(f->sa + i) & RAM_MASK] * 256;
    c->bruit = c->bruit * 0x41c64e6du + 0x3039u;
    return (int16_t)(c->bruit >> 16);
}

/* Atelier : PHANTOM_DC_ADPCM_TRACE=dossier. À la première saturation du
 * décodeur ADPCM d'une voix depuis son départ, note la voix et son état, et
 * copie l'échantillon tel qu'il est en mémoire son (adpcm-<sa>-<n>.bin), pour
 * le redécoder à part : saturé dès un décodage propre, c'est la donnée du jeu ;
 * propre, c'est notre lecture (boucle, flux rechargé, état du décodeur). */
static unsigned char g_rail_note[CHANNELS];
static int64_t g_trace_mix;              /* PHANTOM_DC_MIX_TRACE (seuil), 0 = éteint */
static int64_t g_part[CHANNELS][3];      /* part de chaque voix : directe G, D, envoi DSP */
static const uint32_t *g_regs_vus;      /* registres de la puce, pour la copie (aica-regs-<n>.bin) */
static void trace_rail(const uint8_t *ram, const Voie *c, const Flux *f) {
    static const char *dossier = (const char *)-1;
    static unsigned copies;
    if (dossier == (const char *)-1) dossier = getenv("PHANTOM_DC_ADPCM_TRACE");
    if (!dossier || !*dossier) return;
    int ch = (int)(c - voies);
    if (ch < 0 || ch >= CHANNELS || g_rail_note[ch]) return;
    g_rail_note[ch] = 1;
    printf("[ADPCM-RAIL] ch=%d fmt=%u lp=%u sa=%06X lsa=%04X lea=%04X ca=%04X joues=%u boucle=%d fin=%d "
           "quant=%d s0=%d loop_quant=%d loop_s0=%d\n",
           ch, f->fmt, f->lpctl, f->sa, f->lsa, f->lea, c->ca, c->joues, c->in_loop, c->looped,
           c->quant, c->s0, c->loop_quant, c->loop_s0);
    if (g_regs_vus) {
        const uint32_t *v = g_regs_vus + ch * 32;
        printf("[ADPCM-RAIL]   regs ch=%d isel_imxl=%04X disdl_pan=%04X tl_lpoff_q=%04X flv=%04X,%04X,%04X,%04X,%04X far_fd1r=%04X fd2r_frr=%04X\n",
               ch, v[8] & 0xffffu, v[9] & 0xffffu, v[10] & 0xffffu, v[11] & 0xffffu, v[12] & 0xffffu,
               v[13] & 0xffffu, v[14] & 0xffffu, v[15] & 0xffffu, v[16] & 0xffffu, v[17] & 0xffffu);
    }
    if (copies >= 200) return;
    if (g_regs_vus && (copies == 0 || copies == 100)) {
        char nom[1024];
        snprintf(nom, sizeof nom, "%s/aica-regs-%u.bin", dossier, copies);
        FILE *r = fopen(nom, "wb");
        if (r) { fwrite(g_regs_vus, 4, 0x8000 / 4, r); fclose(r); }
    }
    uint32_t fin = f->lea > f->lsa ? f->lea : f->lsa;
    if (c->ca > fin) fin = c->ca;
    uint32_t octets = fin / 2 + 2;
    if (octets > 0x40000) octets = 0x40000;
    char chemin[1024];
    snprintf(chemin, sizeof chemin, "%s/adpcm-%06X-%u.bin", dossier, f->sa, copies++);
    FILE *out = fopen(chemin, "wb");
    if (!out) return;
    for (uint32_t i = 0; i < octets; ++i) fputc(ram[(f->sa + i) & RAM_MASK], out);
    fclose(out);
}

/* Décode l'échantillon à la position ca (et, si dernier, le suivant). */
static void decode(const uint8_t *ram, Voie *c, const Flux *f, int dernier) {
    uint64_t rails_avant = g_diag.adpcm_rail;
    uint32_t suivant = c->ca + 1;
    /* Hors boucle, la puce joue jusqu'a LEA et s'arrete. Revenir a LSA pour
     * l'echantillon suivant faisait sauter la fin des effets courts au debut
     * du son : un claquement net a chaque coffre ouvert. On tient la
     * derniere valeur, seule la boucle demandee ramene a LSA. */
    /* Comme la puce : on ne revient a LSA que si LEA est bien apres LSA.
     * Quand LSA > LEA, l'echantillon continue au-dela de LEA. */
    if (suivant >= f->lea && f->lea > f->lsa)
        suivant = f->lpctl ? f->lsa : c->ca;
    if (f->fmt < 2 || f->fmt == 4) {
        if (!dernier) return;
        c->s0 = pcm(ram, c, f, c->ca);
        c->s1 = pcm(ram, c, f, suivant);
        return;
    }
    int q = c->quant;
    if (c->ca == f->lsa) {
        if (!c->in_loop) { c->in_loop = 1; c->loop_quant = q; c->loop_s0 = c->s0; }
        else if (f->fmt == 2) { q = c->loop_quant; c->s0 = c->loop_s0; }
    }
    c->s0 = adpcm((unsigned)nibble(ram, f->sa, c->ca), c->s0, &q);
    c->quant = q;
    if (dernier) {
        int prev = c->s0;
        if (f->fmt == 2 && suivant == f->lsa && c->in_loop) { q = c->loop_quant; prev = c->loop_s0; }
        c->s1 = !f->lpctl && suivant == c->ca ? c->s0 : adpcm((unsigned)nibble(ram, f->sa, suivant), prev, &q);
    } else c->s1 = 0;
    if (g_diag.adpcm_rail != rails_avant) trace_rail(ram, c, f);
}

static void eteindre(Voie *c, uint32_t *v) {
    c->active = 0; c->etat = RELACHE; c->eg = 0x3FF << EG_BITS; c->ca = 0;
    v[0] &= ~KYONB;
}

static uint32_t lfo_periode(const uint32_t *v) {
    int n = (v[7] >> 10) & 31, s = n >> 2, m = (~n) & 3, g = 128 >> s;
    return (uint32_t)(((g - 1) << 2) + g * (m + 1));
}

static void lfo_reset(Voie *c, const uint32_t *v) { c->lfo_pas = 0; c->lfo_compte = lfo_periode(v); }

static unsigned onde(unsigned forme, uint8_t pas) {
    switch (forme & 3u) {
    case 0: return pas;
    case 1: return (pas & 0x80) ? 255u : 0u;
    case 2: return (((unsigned)pas & 0x7fu) ^ ((pas & 0x80) ? 0x7fu : 0u)) << 1;
    default: return (pas * 0x41c64e6du + 0x3039u) & 0xffu;
    }
}

static unsigned vitesse_effective(unsigned vitesse, const uint32_t *v) {
    unsigned r = vitesse * 2, krs = (v[5] >> 10) & 15u;
    if (krs < 15) {
        int oct = (int)(((v[6] >> 11) & 15u) ^ 8u) - 8;
        r += (v[6] >> 9) & 1u;
        int k = ((int)krs + oct) * 2;
        if (k > 0) r += (unsigned)k;
    }
    return r > 0x3f ? 0x3f : r;
}

static void key_on(Voie *c, const uint32_t *v, const uint8_t *ram) {
    memset(c, 0, sizeof *c);
    g_rail_note[c - voies] = 0;
    c->active = 1; c->etat = ATTAQUE; c->eg = 0x280 << EG_BITS;
    c->quant = 127;
    lfo_reset(c, v);
    if (ram) { Flux f; flux(v, &f); c->lea = v[3] & 0xffffu; decode(ram, c, &f, 1); }
}

static const uint8_t *g_ram;   /* dernière mémoire son vue, pour décoder au démarrage */

static unsigned g_courts, g_kyons, g_fins;

/* Same-build mixer section only. This omits sound registers, sound RAM, ARM7,
 * queued host audio, and all other devices. It cannot resume a game alone. */
typedef struct {
    uint32_t magic, version, voice_size, mvol, mono, checksum;
    Voie channels[CHANNELS];
} PcmCheckpoint;

static uint32_t pcm_checkpoint_hash(const uint8_t *data, size_t size) {
    uint32_t hash = 2166136261u;
    while (size--) { hash ^= *data++; hash *= 16777619u; }
    return hash;
}

size_t aica_pcm_checkpoint_size(void) { return sizeof(PcmCheckpoint); }

int aica_pcm_checkpoint_capture(void *buffer, size_t size) {
    if (!buffer || size != sizeof(PcmCheckpoint)) return 0;
    PcmCheckpoint image;
    memset(&image, 0, sizeof image);
    image.magic=0x504d4341u; image.version=1; image.voice_size=sizeof(Voie);
    image.mvol=g_mvol; image.mono=g_mono;
    for (int i=0; i<CHANNELS; ++i) {
        const Voie *s=&voies[i]; Voie *d=&image.channels[i];
        d->active=s->active; d->ca=s->ca; d->frac=s->frac;
        d->s0=s->s0; d->s1=s->s1; d->quant=s->quant;
        d->loop_quant=s->loop_quant; d->loop_s0=s->loop_s0; d->in_loop=s->in_loop;
        d->looped=s->looped; d->joues=s->joues; d->eg=s->eg; d->etat=s->etat;
        d->lfo_compte=s->lfo_compte; d->lfo_pas=s->lfo_pas;
        d->bruit=s->bruit; d->lea=s->lea;
    }
    image.checksum=pcm_checkpoint_hash((const uint8_t *)&image, sizeof image);
    memcpy(buffer, &image, sizeof image);
    return 1;
}

int aica_pcm_checkpoint_restore(const void *buffer, size_t size, const uint8_t *sound_ram) {
    if (!buffer || !sound_ram || size != sizeof(PcmCheckpoint)) return 0;
    PcmCheckpoint image;
    memcpy(&image, buffer, sizeof image);
    uint32_t expected=image.checksum;
    image.checksum=0;
    if (image.magic != 0x504d4341u || image.version != 1 || image.voice_size != sizeof(Voie) ||
        image.mvol > 15 || image.mono > 1 ||
        expected != pcm_checkpoint_hash((const uint8_t *)&image, sizeof image)) return 0;
    for (int i=0; i<CHANNELS; ++i) {
        const Voie *c=&image.channels[i];
        if ((c->active != 0 && c->active != 1) || c->etat < ATTAQUE || c->etat > RELACHE ||
            (c->in_loop != 0 && c->in_loop != 1) || (c->looped != 0 && c->looped != 1)) return 0;
    }
    tables();
    memcpy(voies, image.channels, sizeof voies);
    g_mvol=image.mvol; g_mono=image.mono; g_ram=sound_ram;
    return 1;
}

void aica_pcm_key_execute(uint32_t *r) {
    tables();
    for (int ch = 0; ch < CHANNELS; ++ch) {
        Voie *c = &voies[ch];
        int on = (r[ch * 32] & KYONB) != 0;
        if (on && (!c->active || c->etat == RELACHE)) {
            if (g_kyons < 200) {
                Flux f; flux(r + ch * 32, &f);
                printf("[KYON] ch=%d sa=%06X lsa=%04X lea=%04X fmt=%u lp=%u oct=%u disdl=%u imxl=%u tl=%u",
                       ch, f.sa, f.lsa, f.lea, f.fmt, f.lpctl,
                       (r[ch*32+6] >> 11) & 15u, (r[ch*32+9] >> 8) & 15u,
                       (r[ch*32+8] >> 4) & 15u, (r[ch*32+10] >> 8) & 255u);
                putchar(10);
                g_kyons++;
            }
            key_on(c, r + ch * 32, g_ram);
        }
        else if (!on && c->active && c->etat != RELACHE) c->etat = RELACHE;
    }
}

void aica_pcm_reg_write(const uint32_t *r, uint32_t off) {
    /* LFORE écrit à 1 : le LFO de la voie repart de zéro. */
    if (off < 0x2000 && (off & 0x7f) == 0x1c && (r[off / 4] & 0x8000u)) {
        unsigned ch = off >> 7;
        lfo_reset(&voies[ch], r + ch * 32);
    }
}

static void enveloppe(Voie *c, uint32_t *v) {
    switch (c->etat) {
    case ATTAQUE: {
        uint32_t rate = att_sps[vitesse_effective(v[4] & 31u, v)];
        if (rate) {
            c->eg -= (int32_t)((((uint64_t)(uint32_t)c->eg) << 16) / rate) + 1;
            if (c->eg <= 0) { c->eg = 0; if (!((v[5] >> 14) & 1u)) c->etat = DECLIN1; }
        }
        break; }
    case DECLIN1:
        c->eg += (int32_t)dsr_sps[vitesse_effective((v[4] >> 6) & 31u, v)];
        if ((uint32_t)(c->eg >> EG_BITS) >= (((v[5] >> 5) & 31u) << 5)) c->etat = DECLIN2;
        break;
    case DECLIN2:
        c->eg += (int32_t)dsr_sps[vitesse_effective((v[4] >> 11) & 31u, v)];
        if ((c->eg >> EG_BITS) >= 0x3FF) { c->eg = 0x3FF << EG_BITS; c->etat = RELACHE; v[0] &= ~KYONB; }
        break;
    default:
        c->eg += (int32_t)dsr_sps[vitesse_effective(v[5] & 31u, v)];
        if ((c->eg >> EG_BITS) >= 0x3FF) eteindre(c, v);
        break;
    }
}

/* Le mixage additionne des voix qui peuvent chacune approcher la pleine
 * echelle : les pics de voix par-dessus la musique depassaient 32767 et la
 * coupure seche s'entendait comme une saturation. On garde une petite marge
 * avant le plafond, puis un coude doux arrondit les pics au lieu de les
 * tronquer. */
#define MIX_MARGE  20000   /* ~-4,3 dB : marge pour les cris et les effets superposés */
#define MIX_SEUIL  24576   /* -2,5 dBFS : debut du coude */

static int16_t limite(int64_t v) {
    v = (v * (int64_t)MIX_MARGE) >> 15;
    if (v > MIX_SEUIL) {
        int64_t marge = 32767 - MIX_SEUIL, d = v - MIX_SEUIL;
        v = MIX_SEUIL + (d * marge) / (d + marge);
    } else if (v < -MIX_SEUIL) {
        int64_t marge = 32768 - MIX_SEUIL, d = -MIX_SEUIL - v;
        v = -MIX_SEUIL - (d * marge) / (d + marge);
    }
    return (int16_t)v;
}

/* ---- Processeur d'effets (DSP) de la puce son ----------------------------
 *
 * Un jeu y charge un programme de 128 pas (MPRO, en 0x3400) avec ses
 * coefficients (COEF, 0x3000) et ses adresses de retard (MADRS, 0x3200), qui
 * vivent dans un anneau en mémoire son (RBP/RBL, 0x2804). Les voix y envoient
 * leur son sur 16 bus (ISEL, au niveau IMXL) ; le programme en fait de l'écho,
 * de la réverbération, ou le laisse passer, et ses 16 sorties (EFREG) vont aux
 * haut-parleurs chacune à son niveau (EFSDL) et à sa place gauche-droite
 * (EFPAN, 0x2000).
 *
 * Sans lui, un son qui ne passait que par le DSP était rendu au centre, sec,
 * au niveau d'envoi : Grandia II envoie tous ses bruitages et ses cris ainsi,
 * sur des bus que son programme place à gauche, à droite ou en phase inversée,
 * avec réverbération. Tout empilé au centre et sec, les sons forts sortaient
 * durs (« ça sature quand Ryudo crie »).
 *
 * Calcul pas à pas sur l'interpréteur de Flycast (GPL-2.0),
 * core/hw/aica/dsp_interp.cpp et dsp.cpp ; envoi des voix et sorties d'après
 * sgc_if.cpp. PHANTOM_DC_DSP=0 revient au rendu au centre. Un jeu qui ne
 * charge pas de programme garde ce rendu-là. */
#define DSP_COEF  (0x3000 / 4)
#define DSP_MADRS (0x3200 / 4)
#define DSP_MPRO  (0x3400 / 4)
#define DSP_SORTIES (0x2000 / 4)
#define DSP_ANNEAU (0x2804 / 4)

static struct {
    int32_t temp[128], mems[32], mixs[16];
    int16_t efreg[16], exts[2];
    uint32_t mdec_ct;
} g_dsp = { .mdec_ct = 1 };

static void dsp_reset(void) { memset(&g_dsp, 0, sizeof g_dsp); g_dsp.mdec_ct = 1; }

static int dsp_voulu(void) {
    static int voulu = -1;
    if (voulu < 0) { const char *e = getenv("PHANTOM_DC_DSP"); voulu = !(e && *e == '0'); }
    return voulu;
}

static int dsp_programme_charge(const uint32_t *r) {
    for (int i = 0; i < 128 * 4; ++i)
        if (r[DSP_MPRO + i] & 0xffffu) return 1;
    return 0;
}

/* Format 16 bits de l'anneau : signe, exposant sur 4 bits, mantisse sur 11. */
static uint16_t dsp_pack(int32_t val) {
    int signe = (val >> 23) & 1;
    uint32_t t = (uint32_t)(val ^ (val << 1)) & 0xFFFFFFu;
    int exposant = 0;
    for (int k = 0; k < 12; ++k) {
        if (t & 0x800000u) break;
        t <<= 1;
        exposant++;
    }
    val = (int32_t)((uint32_t)val << (exposant < 12 ? exposant : 11));
    val = (val >> 11) & 0x7FF;
    val |= signe << 15;
    val |= exposant << 11;
    return (uint16_t)val;
}

static int32_t dsp_unpack(uint16_t val) {
    int signe = (val >> 15) & 1, exposant = (val >> 11) & 0xF;
    int32_t u = (int32_t)(val & 0x7FF) << 11;
    u |= signe << 22;
    if (exposant > 11) exposant = 11;
    else u ^= 1 << 22;
    u |= signe << 23;
    u = (int32_t)((uint32_t)u << 8) >> 8;
    return u >> exposant;
}

/* Un pas d'échantillon : les 128 instructions, puis l'anneau avance. */
static void dsp_pas(const uint32_t *r, uint8_t *ram) {
    uint32_t anneau = r[DSP_ANNEAU];
    uint32_t rbl = (8192u << ((anneau >> 13) & 3u)) - 1u;
    uint32_t rbp = ((anneau & 0xFFFu) * 2048u) & RAM_MASK;
    int32_t acc = 0, shifted = 0, x = 0, y = 0, b = 0, inputs = 0;
    int32_t memval[4] = { 0, 0, 0, 0 }, frc = 0, yreg = 0;
    uint32_t adrs = 0;
    for (int step = 0; step < 128; ++step) {
        const uint32_t *ip = r + DSP_MPRO + step * 4;
        uint32_t i0 = ip[0] & 0xFFFFu, i1 = ip[1] & 0xFFFFu, i2 = ip[2] & 0xFFFFu, i3 = ip[3] & 0xFFFFu;
        if (!(i0 | i1 | i2 | i3)) {
            /* Instruction vide : X = B = TEMP, Y = FRC, rien n'est écrit. */
            x = g_dsp.temp[g_dsp.mdec_ct & 0x7F];
            acc = (int32_t)(((int64_t)x * frc) >> 12) + x;
            continue;
        }
        uint32_t tra = (i0 >> 9) & 0x7F, ira = (i1 >> 7) & 0x3F, ysel = (i1 >> 13) & 3u;
        uint32_t shift = (i2 >> 4) & 3u;

        if (ira <= 0x1F) inputs = g_dsp.mems[ira];
        else if (ira <= 0x2F) inputs = g_dsp.mixs[ira - 0x20] * 16;   /* MIXS : 20 bits */
        else if (ira <= 0x31) inputs = (int32_t)g_dsp.exts[ira-0x30] * 256;
        else inputs = 0;

        if (i1 & 0x40) g_dsp.mems[(i1 >> 1) & 0x1F] = memval[step & 3];   /* IWT */

        if (i2 & 2) b = 0;                                            /* ZERO */
        else {
            b = (i2 & 1) ? acc : g_dsp.temp[(tra + g_dsp.mdec_ct) & 0x7F];   /* BSEL */
            if (i2 & 4) b = -b;                                       /* NEGB */
        }
        x = (i1 & 0x8000) ? inputs : g_dsp.temp[(tra + g_dsp.mdec_ct) & 0x7F];   /* XSEL */
        if (ysel == 0) y = frc;
        else if (ysel == 1) y = ((int32_t)(int16_t)(r[DSP_COEF + step] & 0xFFFFu)) >> 3;
        else if (ysel == 2) y = yreg >> 11;
        else y = (yreg >> 4) & 0x0FFF;
        if (i2 & 8) yreg = inputs;                                    /* YRL */

        /* La sortie de l'additionneur a un pas de retard : SHIFTED vient de
         * l'ACC du pas précédent. */
        shifted = (shift == 0 || shift == 3) ? acc : (int32_t)((uint32_t)acc << 1);
        if (shift < 2) shifted = shifted < -0x800000 ? -0x800000 : shifted > 0x7FFFFF ? 0x7FFFFF : shifted;

        acc = (int32_t)(((int64_t)x * y) >> 12) + b;

        if (i0 & 0x100) g_dsp.temp[(((i0 >> 1) & 0x7F) + g_dsp.mdec_ct) & 0x7F] = shifted;   /* TWT */
        if (i2 & 0x40) frc = shift == 3 ? (shifted & 0x0FFF) : (shifted >> 11);            /* FRCL */

        /* Mémoire (anneau en mémoire son) : seulement aux pas impairs. */
        if ((step & 1) && (i2 & 0x6000)) {
            uint32_t addr = r[DSP_MADRS + ((i3 >> 9) & 0x3F)] & 0xFFFFu;
            if (i3 & 0x100) addr += adrs & 0x0FFF;                    /* ADREB */
            if (i3 & 0x80) addr++;                                    /* NXADR */
            if (!(i2 & 0x8000)) { addr += g_dsp.mdec_ct; addr &= rbl; }   /* TABLE = 0 */
            else addr &= 0xFFFF;
            addr = (rbp + (addr << 1)) & RAM_MASK & ~1u;
            if (i2 & 0x2000)                                          /* MRD */
                memval[(step + 2) & 3] = dsp_unpack((uint16_t)(ram[addr] | (ram[addr + 1] << 8)));
            if (i2 & 0x4000) {                                        /* MWT */
                uint16_t p = dsp_pack(shifted);
                ram[addr] = (uint8_t)p; ram[addr + 1] = (uint8_t)(p >> 8);
            }
        }
        if (i2 & 0x80) adrs = shift == 3 ? (uint32_t)(shifted >> 12) : (uint32_t)(inputs >> 16);   /* ADRL */
        if (i2 & 0x1000) g_dsp.efreg[(i2 >> 8) & 0x0F] = (int16_t)(shifted >> 8);                 /* EWT */
    }
    if (--g_dsp.mdec_ct == 0) g_dsp.mdec_ct = rbl + 1;
}

void aica_pcm_mix(uint32_t *r, const uint8_t *ram, int16_t *out, size_t frames) {
    if (!r || !ram || !out) return;
    tables();
    g_ram = ram;
    g_regs_vus = r;
    { static int lu; if (!lu) { lu = 1; const char *e = getenv("PHANTOM_DC_MIX_TRACE"); g_trace_mix = e ? atoll(e) : 0; } }
    /* La mémoire son est celle de la puce : le DSP y écrit son anneau. */
    uint8_t *ram_dsp = (uint8_t *)ram;
    int dsp = dsp_voulu() && dsp_programme_charge(r);
    /* Atelier : PHANTOM_DC_DSP_REGS=dossier copie les registres de la puce
     * toutes les 10 s (regs-<n>.bin), DSP actif ou non. */
    { static const char *d = (const char *)-1; static uint64_t vus; static unsigned copie;
      if (d == (const char *)-1) d = getenv("PHANTOM_DC_DSP_REGS");
      if (d && *d && (vus += frames) >= 441000u) {
          char nom[1024]; snprintf(nom, sizeof nom, "%s/regs-%03u.bin", d, copie++);
          FILE *fr = fopen(nom, "wb"); if (fr) { fwrite(r, 4, 0x8000 / 4, fr); fclose(fr); }
          vus = 0;
      } }
    for (size_t i = 0; i < frames; ++i) {
        int64_t left = 0, right = 0;
        int16_t external[2] = {0, 0};
        if (g_external_source) g_external_source(external);
        g_dsp.exts[0] = external[0]; g_dsp.exts[1] = external[1];
        /* CD audio has two direct volume/pan registers, after the 16 DSP
         * outputs. It also feeds the DSP EXTS inputs, before master volume. */
        for (unsigned channel = 0; channel < 2; channel++) {
            uint32_t route = r[DSP_SORTIES + 16 + channel];
            unsigned level = (route >> 8) & 15u, pan = route & 31u;
            int64_t full = ((int64_t)external[channel] * volume_lut[level]) >> 15;
            int64_t side = (full * volume_lut[15u-(pan & 15u)]) >> 15;
            if (pan & 0x10) { left += full; right += side; }
            else { left += side; right += full; }
        }
        if (dsp) memset(g_dsp.mixs, 0, sizeof g_dsp.mixs);
        if (g_trace_mix) memset(g_part, 0, sizeof g_part);
        for (int ch = 0; ch < CHANNELS; ++ch) {
            Voie *c = &voies[ch]; if (!c->active) continue;
            uint32_t *v = r + ch * 32;
            Flux f; flux(v, &f);
            c->lea = v[3] & 0xffffu;

            /* Compatibilité Grandia II : l'alarme est un bourdon de 262 Hz
             * forme de plusieurs voix PCM16 qui rejouent la meme onde carree :
             * six fois 0x3FAC (LEA 0x54, octave 15) et une septieme, 0x4070
             * (LEA 0xA9, octave 0), qui donne la meme note a vitesse normale.
             * Sur la puce, ce bruit est noye dans le mixage DSP ; notre
             * mixage direct le rend comme un bourdonnement sature. On coupe
             * seule la famille tenue (0x3FAC) : le bip de selection (0x4070) reste audible. */
            int mute_alarm_voice;
            { static int mute_alarm = -1;
              if (mute_alarm < 0) {
                  const char *e = getenv("PHANTOM_DC_MUTE_ALARM");
                  mute_alarm = e ? atoi(e) : 1;   /* bourdon 0x3FAC coupe par defaut */
              }
              unsigned oct_alarme = (v[6] >> 11) & 15u;
              mute_alarm_voice = mute_alarm && f.lsa == 0 &&
                  f.sa == 0x3FAC && f.lea == 0x54 && oct_alarme == 15;
            }

            /* LFO : valeurs du trémolo (alfo) et du vibrato (plfo) à ce pas. */
            unsigned alfos = v[7] & 7u, plfos = (v[7] >> 5) & 7u;
            unsigned alfo = alfos ? onde((v[7] >> 3) & 3u, c->lfo_pas) >> (8 - alfos) : 0;
            int plfo = plfos ? plfo_tab[plfos][onde((v[7] >> 8) & 3u, c->lfo_pas) & 0xffu] : 1024;

            /* Sortie : échantillon interpolé, puis toutes les atténuations
             * additionnées (enveloppe, trémolo, volume, niveau, côté). */
            int sample = c->s0 + (int)(((int64_t)(c->s1 - c->s0) * (int64_t)c->frac) >> 10);
            ++g_diag.voice_samples;
            if (sample >= 32000 || sample <= -32000) ++g_diag.voice_rail;
            unsigned voff = (v[10] >> 6) & 1u;
            unsigned ofsatt = voff ? 0 : alfo + (unsigned)((c->eg >> EG_BITS) >> 2);
            if (ofsatt > 255) ofsatt = 255;
            unsigned tl = voff ? 0 : (v[10] >> 8) & 255u;
            unsigned disdl = (v[9] >> 8) & 15u, dipan = v[9] & 31u;
            unsigned max_att = 255 - ofsatt;
            unsigned imxl = (v[8] >> 4) & 15u;
            if (mute_alarm_voice) {
                /* Silence the output only: envelopes, playback position and
                 * key-off must keep running so the driver can reuse the voice. */
            } else {
                if (disdl) {
                    unsigned full = tl + send_level[disdl], pan = full + send_level[(~dipan) & 15u];
                    unsigned dl = (dipan & 0x10) ? full : pan, dr = (dipan & 0x10) ? pan : full;
                    if (dl > max_att) dl = max_att;
                    if (dr > max_att) dr = max_att;
                    left += ((int64_t)sample * tl_lut[ofsatt + dl]) >> 15;
                    right += ((int64_t)sample * tl_lut[ofsatt + dr]) >> 15;
                    if (g_trace_mix) { g_part[ch][0] = ((int64_t)sample * tl_lut[ofsatt + dl]) >> 15;
                                       g_part[ch][1] = ((int64_t)sample * tl_lut[ofsatt + dr]) >> 15; }
                }
                if (imxl) {
                    unsigned ds = tl + send_level[imxl];
                    if (!disdl) ++g_diag.dsp_only;
                    if (ds > max_att) ds = max_att;
                    if (dsp) {
                        /* Envoi au bus ISEL du DSP, sur 20 bits. */
                        g_dsp.mixs[v[8] & 15u] += (int32_t)(((int64_t)sample * 16 * tl_lut[ofsatt + ds]) >> 15);
                        if (g_trace_mix) g_part[ch][2] = ((int64_t)sample * tl_lut[ofsatt + ds]) >> 15;
                    } else if (!disdl) {
                        /* Sans programme DSP : le son qui n'allait qu'au DSP
                         * est rendu au centre, à son niveau d'envoi, plutôt
                         * que perdu. */
                        int64_t s = ((int64_t)sample * tl_lut[ofsatt + ds]) >> 15;
                        left += s; right += s;
                    }
                }
            }

            enveloppe(c, v);
            if (!c->active) {
                if (c->joues < 64 && g_courts < 120) {
                    g_courts++;
                    printf("[KYON-COURT] ch=%d joues=%u sa=%06X lsa=%04X lea=%04X fmt=%u lp=%u oct=%u disdl=%u imxl=%u",
                           ch, c->joues, f.sa, f.lsa, f.lea, f.fmt, f.lpctl,
                           (v[6] >> 11) & 15u, (v[9] >> 8) & 15u, (v[8] >> 4) & 15u);
                    putchar(10);
                }
                continue;
            }

            /* Avance dans l'échantillon, au pas de la note (et du vibrato). */
            uint32_t rate = 1024u | (v[6] & 1023u), oct = (v[6] >> 11) & 15u;
            rate = (oct & 8) ? rate >> (16 - oct) : rate << oct;
            uint32_t pas = c->frac + (uint32_t)(((uint64_t)rate * (uint32_t)plfo) >> 10);
            uint32_t n = pas >> 10; c->frac = pas & 1023u;
            while (n--) {
                uint32_t ca = c->ca + 1;
                if (f.lpslnk && c->etat == ATTAQUE && ca >= f.lsa) c->etat = DECLIN1;
                if (ca >= f.lea) {
                    if (f.lsa > f.lea) {
                        /* LSA > LEA : la puce ne s'arrete pas a LEA, elle
                         * poursuit jusqu'a LSA puis libere la voie, meme si
                         * LPCTL est arme (Flycast, sgc_if.cpp). Couper a LEA
                         * rendait muets les bruitages courts dont le pilote
                         * son laisse LEA a zero. */
                        if (ca >= f.lsa) {
                            c->looped = 1;
                            if (g_fins < 40) {
                                g_fins++;
                                printf("[KYON-FIN] ch=%d sam=%u lsa=%04X lea=%04X lp=%u",
                                       ch, ca, f.lsa, f.lea, f.lpctl);
                                putchar(10);
                            }
                            eteindre(c, v);
                            break;
                        }
                    } else if (f.lpctl) {
                        c->looped = 1;
                        ca = f.lsa;
                    } else {
                        /* Fin de l'echantillon : la puce arrete et libere la
                         * voie (sans quoi le pilote son attend une fin qui
                         * n'arrive jamais et le jeu se fige). */
                        c->looped = 1;
                        eteindre(c, v);
                        break;
                    }
                }
                c->ca = ca;
                c->joues++;
                decode(ram, c, &f, n == 0);
            }
            if (!c->active) continue;

            /* LFO : un pas tous les « période » échantillons. */
            if (--c->lfo_compte == 0) { c->lfo_pas++; c->lfo_compte = lfo_periode(v); }
        }
        if (dsp) {
            dsp_pas(r, ram_dsp);
            /* Les 16 sorties du DSP, chacune à son niveau (EFSDL) et à sa
             * place (EFPAN : bit 4 = côté plein, bits 0-3 = atténuation de
             * l'autre côté, 3 dB par pas). */
            /* Atelier : PHANTOM_DC_DSP_TRACE=1 note toutes les 10 s le pic de
             * chaque sortie et de chaque bus d'entrée. */
            { static int trace = -1; static int32_t pic_e[16], pic_m[16]; static unsigned n;
              if (trace < 0) trace = getenv("PHANTOM_DC_DSP_TRACE") != NULL;
              if (trace) {
                  for (int e = 0; e < 16; ++e) {
                      int32_t a = g_dsp.efreg[e] < 0 ? -g_dsp.efreg[e] : g_dsp.efreg[e];
                      int32_t m = g_dsp.mixs[e] < 0 ? -g_dsp.mixs[e] : g_dsp.mixs[e];
                      if (a > pic_e[e]) pic_e[e] = a;
                      if (m > pic_m[e]) pic_m[e] = m;
                  }
                  if (++n >= 441000u) {
                      printf("[DSP] sorties :");
                      for (int e = 0; e < 16; ++e) printf(" %d", pic_e[e]);
                      printf(" | bus (20 bits) :");
                      for (int e = 0; e < 16; ++e) printf(" %d", pic_m[e]);
                      printf("\n[DSP] voix envoyees :");
                      for (int vc = 0; vc < CHANNELS; ++vc) {
                          if (!voies[vc].active) continue;
                          const uint32_t *vr = r + vc * 32;
                          if (!((vr[8] >> 4) & 15u)) continue;
                          printf(" ch%d(bus%u imxl%u disdl%u pan%02X tl%u fmt%u)", vc, vr[8] & 15u, (vr[8] >> 4) & 15u,
                                 (vr[9] >> 8) & 15u, vr[9] & 31u, (vr[10] >> 8) & 255u, (vr[0] >> 7) & 3u);
                      }
                      printf("\n");
                      memset(pic_e, 0, sizeof pic_e); memset(pic_m, 0, sizeof pic_m); n = 0;
                  }
              } }
            for (int e = 0; e < 16; ++e) {
                uint32_t sortie = r[DSP_SORTIES + e];
                unsigned efsdl = (sortie >> 8) & 15u, efpan = sortie & 31u;
                if (!efsdl || !g_dsp.efreg[e]) continue;
                int64_t plein = ((int64_t)g_dsp.efreg[e] * volume_lut[efsdl]) >> 15;
                int64_t cote = (plein * volume_lut[15u - (efpan & 15u)]) >> 15;
                if (efpan & 0x10) { left += plein; right += cote; }
                else { left += cote; right += plein; }
            }
        }
        /* Atelier : PHANTOM_DC_MIX_TRACE=seuil. Quand le mélange dépasse le
         * seuil, détaille ce qui le compose : voix (sortie directe G/D, envoi
         * DSP) et sorties du DSP. Au plus 60 relevés, 4 par seconde. */
        if (g_trace_mix) {
            static unsigned releves; static uint64_t prochain;
            int64_t la = left < 0 ? -left : left, ra = right < 0 ? -right : right;
            if ((la > g_trace_mix || ra > g_trace_mix) && releves < 60 && g_diag_total_frames >= prochain) {
                releves++; prochain = g_diag_total_frames + 11025;
                printf("[MIX] %.2f s G=%lld D=%lld :", g_diag_total_frames / 44100.0, (long long)left, (long long)right);
                for (int vc = 0; vc < CHANNELS; ++vc) {
                    if (!g_part[vc][0] && !g_part[vc][1] && !g_part[vc][2]) continue;
                    const uint32_t *vr = r + vc * 32;
                    uint32_t sa = ((vr[0] & 0x7fu) << 16) | (vr[1] & 0xffffu);
                    printf(" ch%d(sa=%06X bus%u imxl%u disdl%u pan%02X tl%u : G%lld D%lld dsp%lld)", vc, sa, vr[8] & 15u,
                           (vr[8] >> 4) & 15u, (vr[9] >> 8) & 15u, vr[9] & 31u, (vr[10] >> 8) & 255u,
                           (long long)g_part[vc][0], (long long)g_part[vc][1], (long long)g_part[vc][2]);
                }
                if (dsp) {
                    printf(" | DSP :");
                    for (int e = 0; e < 16; ++e) {
                        uint32_t so = r[DSP_SORTIES + e];
                        if (((so >> 8) & 15u) && g_dsp.efreg[e]) printf(" E%d=%d(sdl%u pan%02X)", e, g_dsp.efreg[e], (so >> 8) & 15u, so & 31u);
                    }
                }
                printf("\n");
            }
        }
        if (g_mono) left = right = (left + right) / 2;
        left = (left * volume_lut[g_mvol]) >> 15;
        right = (right * volume_lut[g_mvol]) >> 15;
        int16_t lout = limite(left), rout = limite(right);
        out[i * 2] = lout;
        out[i * 2 + 1] = rout;
        int64_t la = left < 0 ? -left : left, ra = right < 0 ? -right : right;
        int64_t peak = ((la > ra ? la : ra) * (int64_t)MIX_MARGE) >> 15;
        unsigned lp = lout < 0 ? (unsigned)-(int)lout : (unsigned)lout;
        unsigned rp = rout < 0 ? (unsigned)-(int)rout : (unsigned)rout;
        unsigned op = lp > rp ? lp : rp;
        if (peak > g_diag.mix_peak) g_diag.mix_peak = (uint32_t)peak;
        if (op > g_diag.output_peak) g_diag.output_peak = op;
        if (peak > MIX_SEUIL) ++g_diag.limiter_frames;
        if (peak > 32767) ++g_diag.over_frames;
        if (op >= 32000) ++g_diag.output_near;
        ++g_diag.frames;
        ++g_diag_total_frames;
    }
    if (g_diag.frames >= 441000u) aica_pcm_diagnostic_flush();
}
