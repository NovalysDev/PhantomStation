/* Le code que personne n'a traduit, exécuté instruction par instruction.
 *
 * Un jeu traduit ne connaît que le code vu pendant la compilation. Le niveau
 * suivant de Sonic Adventure 2 (un fichier compressé par niveau, tous déposés
 * en 0x8C500000), un boss, un menu jamais ouvert : l'appel n'avait pas de
 * traduction, il était sauté, et le jeu se figeait ou s'arrêtait. Traduire
 * d'avance les 55 niveaux de ce jeu ajoutait 600 Mo au programme (13/12/2026).
 *
 * Le répartiteur (apprentissage.py, patch_dispatch) donne désormais cet appel
 * à sh4_interprete. Même découpage que le code traduit : un appel du jeu est
 * un appel natif par le répartiteur, un RTS rend la main. Dès que le jeu
 * rappelle une fonction traduite, elle tourne à pleine vitesse. Le code
 * rencontré est enregistré comme avant (learn.c) : la compilation suivante le
 * traduit. Chaque instruction fait exactement ce qu'écrit static_recompile.py
 * (test_interprete.py les compare toutes, une par une).
 *
 * PHANTOM_DC_INTERPRETE=0 rend l'ancien comportement (appel sauté) ;
 * PHANTOM_DC_INTERPRETE_STATS=1 affiche les compteurs à la fin. */
#include "recompiler/sh4_cpu.h"
#include "recompiler/sh4_guard_memo.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void sh4_call_indirect(SH4CPU *cpu);
void (*phantom_checked_native_tail(SH4CPU *cpu))(SH4CPU *cpu);
void phantom_unresolved(SH4CPU *cpu);
void phantom_replaced_boot(SH4CPU *cpu);
int sh4_wince_threads(void);
void sh4_interprete(SH4CPU *cpu);

typedef void (*Suite)(SH4CPU *cpu);

/* Une forme par instruction ; les sauts d'abord. */
enum {
    INCONNUE, RTS, RTE, TRAPA, BRA, BSR, BT, BF, BTS, BFS, JMP, JSR, BRAF, BSRF, DERNIER_SAUT = BSRF,
    NOP, LDTLB, CLRT, SETT, CLRMAC, CLRS, SETS, DIV0U,
    MOV_RR, MOV_I, MOVL_PC, MOVW_PC, MOVA, MOVT,
    MOVB_ST, MOVW_ST, MOVL_ST, MOVB_DEC, MOVW_DEC, MOVL_DEC, MOVL_DISP_ST, MOVB_DISP_ST, MOVW_DISP_ST,
    MOVB_LD, MOVW_LD, MOVL_LD, MOVB_INC, MOVW_INC, MOVL_INC, MOVL_DISP_LD, MOVB_DISP_LD, MOVW_DISP_LD,
    MOVB_R0LD, MOVW_R0LD, MOVL_R0LD, MOVB_R0ST, MOVW_R0ST, MOVL_R0ST,
    MOVB_GST, MOVW_GST, MOVL_GST, MOVB_GLD, MOVW_GLD, MOVL_GLD, MOVCA,
    ADD_RR, ADD_I, SUB_RR, ADDC, SUBC, ADDV, SUBV, NEG, NEGC, NOT,
    CMPEQ, CMPEQ_I, CMPGT, CMPGE, CMPHI, CMPHS, CMPPL, CMPPZ, CMPSTR, DT,
    TST_RR, TST_I, AND_RR, AND_I, OR_RR, OR_I, XOR_RR, XOR_I, TSTB_G, ANDB_G, ORB_G, XORB_G, TASB,
    SHLL, SHLR, SHLL2, SHLR2, SHLL8, SHLR8, SHLL16, SHLR16, SHAL, SHAR, SHAD, SHLD, ROTL, ROTR, ROTCL, ROTCR,
    EXTSB, EXTSW, EXTUB, EXTUW, SWAPB, SWAPW, XTRCT,
    MULUW, MULSW, MULL, DMULU, DMULS, MACW, MACL, DIV0S, DIV1,
    STS_MACH, STS_MACL, STS_PR, LDS_MACH, LDS_MACL, LDS_PR,
    STSL_MACH, STSL_MACL, STSL_PR, LDSL_MACH, LDSL_MACL, LDSL_PR,
    /* SR, GBR, VBR, SSR, SPC dans cet ordre : forme_de les compte. */
    STC_SR, STC_GBR, STC_VBR, STC_SSR, STC_SPC, STC_SGR, STC_DBR, STC_BANK,
    LDC_SR, LDC_GBR, LDC_VBR, LDC_SSR, LDC_SPC, LDC_DBR, LDC_BANK,
    STCL_SR, STCL_GBR, STCL_VBR, STCL_SSR, STCL_SPC, STCL_SGR, STCL_DBR, STCL_BANK,
    LDCL_SR, LDCL_GBR, LDCL_VBR, LDCL_SSR, LDCL_SPC, LDCL_DBR, LDCL_BANK, PREF,
    PREMIERE_FPU,
    STS_FPUL = PREMIERE_FPU, STS_FPSCR, LDS_FPUL, LDS_FPSCR, STSL_FPUL, STSL_FPSCR, LDSL_FPUL, LDSL_FPSCR,
    FMOV, FMOV_LD, FMOV_ST, FMOV_INC, FMOV_DEC, FMOV_R0LD, FMOV_R0ST,
    FADD, FSUB, FMUL, FDIV, FCMPEQ, FCMPGT, FLOAT, FTRC, FNEG, FABS, FSQRT, FCNVSD, FCNVDS, FLDS, FSTS,
    FLDI0, FLDI1, FSRRA, FSCA, FTRV, FIPR, FMAC, FSCHG, FRCHG,
    FORMES
};
_Static_assert(FORMES <= 256, "une forme tient dans un octet");

static uint8_t g_forme[65536];
static int g_pret;

static int forme_de(unsigned op) {
    unsigned m = (op >> 4) & 15;
    switch (op) {
    case 0x0038: return LDTLB;
    case 0x0009: return NOP;
    case 0x001B: return NOP;      /* sleep : rien à attendre ici */
    case 0x000B: return RTS;
    case 0x002B: return RTE;
    case 0x0008: return CLRT;
    case 0x0018: return SETT;
    case 0x0028: return CLRMAC;
    case 0x0048: return CLRS;
    case 0x0058: return SETS;
    case 0x0019: return DIV0U;
    case 0xFBFD: return FRCHG;
    case 0xF3FD: return FSCHG;
    }
    switch (op >> 12) {
    case 0x1: return MOVL_DISP_ST;
    case 0x5: return MOVL_DISP_LD;
    case 0x7: return ADD_I;
    case 0x9: return MOVW_PC;
    case 0xA: return BRA;
    case 0xB: return BSR;
    case 0xD: return MOVL_PC;
    case 0xE: return MOV_I;
    case 0x8: case 0xC:
        switch (op >> 8) {
        case 0x80: return MOVB_DISP_ST;
        case 0x81: return MOVW_DISP_ST;
        case 0x84: return MOVB_DISP_LD;
        case 0x85: return MOVW_DISP_LD;
        case 0x88: return CMPEQ_I;
        case 0x89: return BT;
        case 0x8B: return BF;
        case 0x8D: return BTS;
        case 0x8F: return BFS;
        case 0xC0: return MOVB_GST;
        case 0xC1: return MOVW_GST;
        case 0xC2: return MOVL_GST;
        case 0xC3: return TRAPA;
        case 0xC4: return MOVB_GLD;
        case 0xC5: return MOVW_GLD;
        case 0xC6: return MOVL_GLD;
        case 0xC7: return MOVA;
        case 0xC8: return TST_I;
        case 0xC9: return AND_I;
        case 0xCA: return XOR_I;
        case 0xCB: return OR_I;
        case 0xCC: return TSTB_G;
        case 0xCD: return ANDB_G;
        case 0xCE: return XORB_G;
        case 0xCF: return ORB_G;
        }
        return INCONNUE;
    }
    switch (op & 0xF0FF) {
    case 0x0029: return MOVT;
    case 0x0003: return BSRF;
    case 0x0023: return BRAF;
    case 0x0083: return PREF;
    case 0x0093: case 0x00A3: case 0x00B3: return NOP;      /* ocbi, ocbp, ocbwb */
    case 0x00C3: return MOVCA;
    case 0x000A: return STS_MACH;
    case 0x001A: return STS_MACL;
    case 0x002A: return STS_PR;
    case 0x005A: return STS_FPUL;
    case 0x006A: return STS_FPSCR;
    case 0x003A: return STC_SGR;
    case 0x00FA: return STC_DBR;
    case 0x4000: return SHLL;
    case 0x4001: return SHLR;
    case 0x4008: return SHLL2;
    case 0x4009: return SHLR2;
    case 0x4018: return SHLL8;
    case 0x4019: return SHLR8;
    case 0x4028: return SHLL16;
    case 0x4029: return SHLR16;
    case 0x4020: return SHAL;
    case 0x4021: return SHAR;
    case 0x4004: return ROTL;
    case 0x4005: return ROTR;
    case 0x4024: return ROTCL;
    case 0x4025: return ROTCR;
    case 0x4010: return DT;
    case 0x4011: return CMPPZ;
    case 0x4015: return CMPPL;
    case 0x401B: return TASB;
    case 0x400B: return JSR;
    case 0x402B: return JMP;
    case 0x400A: return LDS_MACH;
    case 0x401A: return LDS_MACL;
    case 0x402A: return LDS_PR;
    case 0x405A: return LDS_FPUL;
    case 0x406A: return LDS_FPSCR;
    case 0x40FA: return LDC_DBR;
    case 0x4002: return STSL_MACH;
    case 0x4012: return STSL_MACL;
    case 0x4022: return STSL_PR;
    case 0x4052: return STSL_FPUL;
    case 0x4062: return STSL_FPSCR;
    case 0x4032: return STCL_SGR;
    case 0x40F2: return STCL_DBR;
    case 0x4006: return LDSL_MACH;
    case 0x4016: return LDSL_MACL;
    case 0x4026: return LDSL_PR;
    case 0x4056: return LDSL_FPUL;
    case 0x4066: return LDSL_FPSCR;
    case 0x40F6: return LDCL_DBR;
    case 0xF00D: return FSTS;
    case 0xF01D: return FLDS;
    case 0xF02D: return FLOAT;
    case 0xF03D: return FTRC;
    case 0xF04D: return FNEG;
    case 0xF05D: return FABS;
    case 0xF06D: return FSQRT;
    case 0xF07D: return FSRRA;
    case 0xF08D: return FLDI0;
    case 0xF09D: return FLDI1;
    case 0xF0ED: return FIPR;
    }
    if ((op & 0xF1FF) == 0xF0AD) return FCNVSD;
    if ((op & 0xF1FF) == 0xF0BD) return FCNVDS;
    if ((op & 0xF1FF) == 0xF0FD) return FSCA;
    if ((op & 0xF3FF) == 0xF1FD) return FTRV;
    if ((op & 0xF08F) == 0x0082) return STC_BANK;
    if ((op & 0xF08F) == 0x408E) return LDC_BANK;
    if ((op & 0xF08F) == 0x4083) return STCL_BANK;
    if ((op & 0xF08F) == 0x4087) return LDCL_BANK;
    switch (op & 0xF00F) {
    case 0x0002: return m < 5 ? STC_SR + (int)m : INCONNUE;
    case 0x400E: return m < 5 ? LDC_SR + (int)m : INCONNUE;
    case 0x4003: return m < 5 ? STCL_SR + (int)m : INCONNUE;
    case 0x4007: return m < 5 ? LDCL_SR + (int)m : INCONNUE;
    case 0x0004: return MOVB_R0ST;
    case 0x0005: return MOVW_R0ST;
    case 0x0006: return MOVL_R0ST;
    case 0x0007: return MULL;
    case 0x000C: return MOVB_R0LD;
    case 0x000D: return MOVW_R0LD;
    case 0x000E: return MOVL_R0LD;
    case 0x000F: return MACL;
    case 0x2000: return MOVB_ST;
    case 0x2001: return MOVW_ST;
    case 0x2002: return MOVL_ST;
    case 0x2004: return MOVB_DEC;
    case 0x2005: return MOVW_DEC;
    case 0x2006: return MOVL_DEC;
    case 0x2007: return DIV0S;
    case 0x2008: return TST_RR;
    case 0x2009: return AND_RR;
    case 0x200A: return XOR_RR;
    case 0x200B: return OR_RR;
    case 0x200C: return CMPSTR;
    case 0x200D: return XTRCT;
    case 0x200E: return MULUW;
    case 0x200F: return MULSW;
    case 0x3000: return CMPEQ;
    case 0x3002: return CMPHS;
    case 0x3003: return CMPGE;
    case 0x3004: return DIV1;
    case 0x3005: return DMULU;
    case 0x3006: return CMPHI;
    case 0x3007: return CMPGT;
    case 0x3008: return SUB_RR;
    case 0x300A: return SUBC;
    case 0x300B: return SUBV;
    case 0x300C: return ADD_RR;
    case 0x300D: return DMULS;
    case 0x300E: return ADDC;
    case 0x300F: return ADDV;
    case 0x400C: return SHAD;
    case 0x400D: return SHLD;
    case 0x400F: return MACW;
    case 0x6000: return MOVB_LD;
    case 0x6001: return MOVW_LD;
    case 0x6002: return MOVL_LD;
    case 0x6003: return MOV_RR;
    case 0x6004: return MOVB_INC;
    case 0x6005: return MOVW_INC;
    case 0x6006: return MOVL_INC;
    case 0x6007: return NOT;
    case 0x6008: return SWAPB;
    case 0x6009: return SWAPW;
    case 0x600A: return NEGC;
    case 0x600B: return NEG;
    case 0x600C: return EXTUB;
    case 0x600D: return EXTUW;
    case 0x600E: return EXTSB;
    case 0x600F: return EXTSW;
    case 0xF000: return FADD;
    case 0xF001: return FSUB;
    case 0xF002: return FMUL;
    case 0xF003: return FDIV;
    case 0xF004: return FCMPEQ;
    case 0xF005: return FCMPGT;
    case 0xF006: return FMOV_R0LD;
    case 0xF007: return FMOV_R0ST;
    case 0xF008: return FMOV_LD;
    case 0xF009: return FMOV_INC;
    case 0xF00A: return FMOV_ST;
    case 0xF00B: return FMOV_DEC;
    case 0xF00C: return FMOV;
    case 0xF00E: return FMAC;
    }
    return INCONNUE;
}

static void preparer(void) {
    for (unsigned op = 0; op < 65536; op++) g_forme[op] = (uint8_t)forme_de(op);
    g_pret = 1;
}

#define R(i) cpu->r[i]
#define F(i) cpu->fr[i]
#define T(v) sh4_set_t(cpu, (v))
#define LIRE32(a) sh4_read32(cpu, (a))
#define LIRE16S(a) ((uint32_t)(int32_t)(int16_t)sh4_read16(cpu, (a)))
#define LIRE8S(a) ((uint32_t)(int32_t)(int8_t)sh4_read8(cpu, (a)))
#define EMPILER(v) { uint32_t a = R(n) - 4u; sh4_write32(cpu, a, (v)); R(n) = a; } break
#define DEPILER(x) x = LIRE32(R(n)); R(n) += 4; break
#define SIMPLE_DOUBLE(s, d) if (SH4_PR(cpu)) { d; } else { s; } break

/* Une instruction qui n'est pas un saut. pc : son adresse ; slot : elle suit
 * un saut retardé. Les effets sont ceux qu'écrit static_recompile.py. */
static inline __attribute__((always_inline)) void instruction(SH4CPU *cpu, unsigned op, uint32_t pc, int slot) {
    unsigned n = (op >> 8) & 15, m = (op >> 4) & 15, d = op & 15, i = op & 255;
    unsigned forme = g_forme[op];
    if (forme >= PREMIERE_FPU && (cpu->sr & SR_FD)) sh4_fpu_disabled(cpu, pc, slot);
    switch (forme) {
    default: break;
    case NOP: break;
    case LDTLB: sh4_ldtlb(cpu); break;
    case CLRT: cpu->sr &= ~SR_T; break;
    case SETT: cpu->sr |= SR_T; break;
    case CLRS: cpu->sr &= ~SR_S; break;
    case SETS: cpu->sr |= SR_S; break;
    case CLRMAC: cpu->mach = 0; cpu->macl = 0; break;

    /* Charger la pile, plutôt que la déplacer : compté (changement de tâche). */
    case MOV_RR: R(n) = R(m); if (n == 15 && m != 15) sh4_sp_loads++; break;
    case MOV_I: R(n) = (uint32_t)(int32_t)(int8_t)i; break;
    case MOVL_PC: R(n) = LIRE32((pc & ~3u) + 4u + i * 4u); if (n == 15) sh4_sp_loads++; break;
    case MOVW_PC: R(n) = LIRE16S(pc + 4u + i * 2u); break;
    case MOVA: R(0) = (pc & ~3u) + 4u + i * 4u; break;
    case MOVT: R(n) = (cpu->sr & SR_T) ? 1 : 0; break;

    case MOVB_ST: sh4_write8(cpu, R(n), (uint8_t)R(m)); break;
    case MOVW_ST: sh4_write16(cpu, R(n), (uint16_t)R(m)); break;
    case MOVL_ST: sh4_write32(cpu, R(n), R(m)); break;
    case MOVCA: sh4_write32(cpu, R(n), R(0)); break;
    case MOVB_DEC: { uint32_t a = R(n) - 1u; sh4_write8(cpu, a, (uint8_t)R(m)); R(n) = a; } break;
    case MOVW_DEC: { uint32_t a = R(n) - 2u; sh4_write16(cpu, a, (uint16_t)R(m)); R(n) = a; } break;
    case MOVL_DEC: { uint32_t a = R(n) - 4u; sh4_write32(cpu, a, R(m)); R(n) = a; } break;
    case MOVL_DISP_ST: sh4_write32(cpu, R(n) + d * 4u, R(m)); break;
    case MOVB_DISP_ST: sh4_write8(cpu, R(m) + d, (uint8_t)R(0)); break;
    case MOVW_DISP_ST: sh4_write16(cpu, R(m) + d * 2u, (uint16_t)R(0)); break;
    case MOVB_LD: R(n) = LIRE8S(R(m)); break;
    case MOVW_LD: R(n) = LIRE16S(R(m)); break;
    case MOVL_LD: R(n) = LIRE32(R(m)); if (n == 15) sh4_sp_loads++; break;
    /* Avec n == m, la valeur lue l'emporte sur l'incrément. */
    case MOVB_INC: R(n) = LIRE8S(R(m)); if (n != m) R(m) += 1; break;
    case MOVW_INC: R(n) = LIRE16S(R(m)); if (n != m) R(m) += 2; break;
    case MOVL_INC: R(n) = LIRE32(R(m)); if (n != m) R(m) += 4; if (n == 15) sh4_sp_loads++; break;
    case MOVL_DISP_LD: R(n) = LIRE32(R(m) + d * 4u); if (n == 15) sh4_sp_loads++; break;
    case MOVB_DISP_LD: R(0) = LIRE8S(R(m) + d); break;
    case MOVW_DISP_LD: R(0) = LIRE16S(R(m) + d * 2u); break;
    case MOVB_R0LD: R(n) = LIRE8S(R(0) + R(m)); break;
    case MOVW_R0LD: R(n) = LIRE16S(R(0) + R(m)); break;
    case MOVL_R0LD: R(n) = LIRE32(R(0) + R(m)); if (n == 15) sh4_sp_loads++; break;
    case MOVB_R0ST: sh4_write8(cpu, R(0) + R(n), (uint8_t)R(m)); break;
    case MOVW_R0ST: sh4_write16(cpu, R(0) + R(n), (uint16_t)R(m)); break;
    case MOVL_R0ST: sh4_write32(cpu, R(0) + R(n), R(m)); break;
    case MOVB_GST: sh4_write8(cpu, cpu->gbr + i, (uint8_t)R(0)); break;
    case MOVW_GST: sh4_write16(cpu, cpu->gbr + i * 2u, (uint16_t)R(0)); break;
    case MOVL_GST: sh4_write32(cpu, cpu->gbr + i * 4u, R(0)); break;
    case MOVB_GLD: R(0) = LIRE8S(cpu->gbr + i); break;
    case MOVW_GLD: R(0) = LIRE16S(cpu->gbr + i * 2u); break;
    case MOVL_GLD: R(0) = LIRE32(cpu->gbr + i * 4u); break;

    case ADD_RR: R(n) += R(m); break;
    case ADD_I: R(n) += (uint32_t)(int32_t)(int8_t)i; break;
    case SUB_RR: R(n) -= R(m); break;
    case ADDC: { uint32_t a = R(n), t = sh4_get_t(cpu) ? 1 : 0; R(n) += R(m) + t; T(R(n) < a || (t && R(n) == a)); } break;
    case SUBC: { uint32_t a = R(n), t = sh4_get_t(cpu) ? 1 : 0; R(n) -= R(m) + t; T(a < R(n) || (t && a == R(n))); } break;
    case ADDV: { uint32_t a = R(n), b = R(m), s = a + b; T((int32_t)((a ^ s) & (b ^ s)) < 0); R(n) = s; } break;
    case SUBV: { uint32_t a = R(n), b = R(m), s = a - b; T((int32_t)((a ^ b) & (a ^ s)) < 0); R(n) = s; } break;
    case NEG: R(n) = 0u - R(m); break;
    case NEGC: { uint32_t t = sh4_get_t(cpu) ? 1 : 0; R(n) = 0u - R(m) - t; T(R(m) != 0 || t != 0); } break;
    case NOT: R(n) = ~R(m); break;
    case CMPEQ: T(R(n) == R(m)); break;
    case CMPEQ_I: T((int32_t)R(0) == (int32_t)(int8_t)i); break;
    case CMPGT: T((int32_t)R(n) > (int32_t)R(m)); break;
    case CMPGE: T((int32_t)R(n) >= (int32_t)R(m)); break;
    case CMPHI: T(R(n) > R(m)); break;
    case CMPHS: T(R(n) >= R(m)); break;
    case CMPPL: T((int32_t)R(n) > 0); break;
    case CMPPZ: T((int32_t)R(n) >= 0); break;
    case CMPSTR: { uint32_t x = R(n) ^ R(m); T(!(x & 0xFF) || !((x >> 8) & 0xFF) || !((x >> 16) & 0xFF) || !(x >> 24)); } break;
    case DT: R(n)--; T(R(n) == 0); break;
    case TST_RR: T((R(n) & R(m)) == 0); break;
    case TST_I: T((R(0) & i) == 0); break;
    case AND_RR: R(n) &= R(m); break;
    case AND_I: R(0) &= i; break;
    case OR_RR: R(n) |= R(m); break;
    case OR_I: R(0) |= i; break;
    case XOR_RR: R(n) ^= R(m); break;
    case XOR_I: R(0) ^= i; break;
    case TSTB_G: T((sh4_read8(cpu, cpu->gbr + R(0)) & i) == 0); break;
    case ANDB_G: { uint32_t a = cpu->gbr + R(0); uint8_t v = sh4_read8(cpu, a); sh4_write8(cpu, a, (uint8_t)(v & i)); } break;
    case ORB_G: { uint32_t a = cpu->gbr + R(0); uint8_t v = sh4_read8(cpu, a); sh4_write8(cpu, a, (uint8_t)(v | i)); } break;
    case XORB_G: { uint32_t a = cpu->gbr + R(0); uint8_t v = sh4_read8(cpu, a); sh4_write8(cpu, a, (uint8_t)(v ^ i)); } break;
    case TASB: { uint8_t v = sh4_read8(cpu, R(n)); T(v == 0); sh4_write8(cpu, R(n), (uint8_t)(v | 0x80)); } break;

    case SHLL: case SHAL: T((R(n) >> 31) & 1); R(n) <<= 1; break;
    case SHLR: T(R(n) & 1); R(n) >>= 1; break;
    case SHAR: T(R(n) & 1); R(n) = (uint32_t)((int32_t)R(n) >> 1); break;
    case SHLL2: R(n) <<= 2; break;
    case SHLR2: R(n) >>= 2; break;
    case SHLL8: R(n) <<= 8; break;
    case SHLR8: R(n) >>= 8; break;
    case SHLL16: R(n) <<= 16; break;
    case SHLR16: R(n) >>= 16; break;
    case SHAD: {
        int32_t s = (int32_t)R(m);
        if (s >= 0) R(n) <<= (s & 31);
        else if ((uint32_t)s & 31u) R(n) = (uint32_t)((int32_t)R(n) >> ((0u - (uint32_t)s) & 31u));
        else R(n) = ((int32_t)R(n) < 0) ? 0xFFFFFFFFu : 0;
    } break;
    case SHLD: {
        int32_t s = (int32_t)R(m);
        if (s >= 0) R(n) <<= (s & 31);
        else if ((uint32_t)s & 31u) R(n) >>= ((0u - (uint32_t)s) & 31u);
        else R(n) = 0;
    } break;
    case ROTL: T((R(n) >> 31) & 1); R(n) = (R(n) << 1) | (R(n) >> 31); break;
    case ROTR: T(R(n) & 1); R(n) = (R(n) >> 1) | (R(n) << 31); break;
    case ROTCL: { uint32_t t = sh4_get_t(cpu) ? 1 : 0; T((R(n) >> 31) & 1); R(n) = (R(n) << 1) | t; } break;
    case ROTCR: { uint32_t t = sh4_get_t(cpu) ? 1 : 0; T(R(n) & 1); R(n) = (R(n) >> 1) | (t << 31); } break;

    case EXTSB: R(n) = (uint32_t)(int32_t)(int8_t)R(m); break;
    case EXTSW: R(n) = (uint32_t)(int32_t)(int16_t)R(m); break;
    case EXTUB: R(n) = R(m) & 0xFF; break;
    case EXTUW: R(n) = R(m) & 0xFFFF; break;
    case SWAPB: R(n) = (R(m) & 0xFFFF0000u) | ((R(m) & 0xFF) << 8) | ((R(m) >> 8) & 0xFF); break;
    case SWAPW: R(n) = (R(m) << 16) | (R(m) >> 16); break;
    case XTRCT: R(n) = (R(n) >> 16) | (R(m) << 16); break;

    case MULUW: cpu->macl = (uint32_t)(uint16_t)R(n) * (uint32_t)(uint16_t)R(m); break;
    case MULSW: cpu->macl = (uint32_t)((int32_t)(int16_t)R(n) * (int32_t)(int16_t)R(m)); break;
    case MULL: cpu->macl = R(n) * R(m); break;
    case DMULU: { uint64_t p = (uint64_t)R(n) * (uint64_t)R(m); cpu->macl = (uint32_t)p; cpu->mach = (uint32_t)(p >> 32); } break;
    case DMULS: { uint64_t p = (uint64_t)((int64_t)(int32_t)R(n) * (int64_t)(int32_t)R(m)); cpu->macl = (uint32_t)p; cpu->mach = (uint32_t)(p >> 32); } break;
    case MACL: {
        uint64_t mac = ((uint64_t)cpu->mach << 32) | cpu->macl;
        int32_t a = (int32_t)LIRE32(R(n)), b = (int32_t)LIRE32(R(m) + (m == n ? 4u : 0u));
        mac += (uint64_t)((int64_t)a * (int64_t)b);
        if (cpu->sr & SR_S) {
            if ((int64_t)mac > 0x00007FFFFFFFFFFFLL) mac = 0x00007FFFFFFFFFFFull;
            else if ((int64_t)mac < -0x0000800000000000LL) mac = (uint64_t)-0x0000800000000000LL;
        }
        cpu->mach = (uint32_t)(mac >> 32); cpu->macl = (uint32_t)mac;
        R(n) += 4; R(m) += 4;
    } break;
    case MACW: {
        int32_t a = (int32_t)LIRE16S(R(n)), b = (int32_t)LIRE16S(R(m) + (m == n ? 2u : 0u));
        if (cpu->sr & SR_S) {
            int64_t s = (int64_t)(int32_t)cpu->macl + (int64_t)a * (int64_t)b;
            if (s > 0x7FFFFFFFLL) s = 0x7FFFFFFFLL;
            else if (s < -0x80000000LL) s = -0x80000000LL;
            cpu->macl = (uint32_t)(int32_t)s;
        } else {
            uint64_t mac = (((uint64_t)cpu->mach << 32) | cpu->macl) + (uint64_t)((int64_t)a * (int64_t)b);
            cpu->mach = (uint32_t)(mac >> 32); cpu->macl = (uint32_t)mac;
        }
        R(n) += 2; R(m) += 2;
    } break;
    case DIV0U: cpu->sr &= ~(SR_Q | SR_M | SR_T); break;
    case DIV0S: {
        unsigned q = R(n) >> 31, mm = R(m) >> 31;
        cpu->sr = (cpu->sr & ~(SR_Q | SR_M | SR_T)) | (q ? SR_Q : 0) | (mm ? SR_M : 0) | ((q ^ mm) ? SR_T : 0);
    } break;
    case DIV1: sh4_div1(cpu, (int)n, (int)m); break;

    case STS_MACH: R(n) = cpu->mach; break;
    case STS_MACL: R(n) = cpu->macl; break;
    case STS_PR: R(n) = cpu->pr; break;
    case LDS_MACH: cpu->mach = R(n); break;
    case LDS_MACL: cpu->macl = R(n); break;
    case LDS_PR: cpu->pr = R(n); break;
    case STSL_MACH: EMPILER(cpu->mach);
    case STSL_MACL: EMPILER(cpu->macl);
    case STSL_PR: EMPILER(cpu->pr);
    case LDSL_MACH: DEPILER(cpu->mach);
    case LDSL_MACL: DEPILER(cpu->macl);
    case LDSL_PR: DEPILER(cpu->pr);
    case STC_SR: R(n) = cpu->sr; break;
    case STC_GBR: R(n) = cpu->gbr; break;
    case STC_VBR: R(n) = cpu->vbr; break;
    case STC_SSR: R(n) = cpu->ssr; break;
    case STC_SPC: R(n) = cpu->spc; break;
    case STC_SGR: R(n) = cpu->sgr; break;
    case STC_DBR: R(n) = cpu->dbr; break;
    case STC_BANK: R(n) = cpu->r_bank[m & 7]; break;
    case LDC_SR: { uint32_t ancien = cpu->sr; cpu->sr = R(n); sh4_sr_written(cpu, ancien); } break;
    case LDC_GBR: cpu->gbr = R(n); break;
    case LDC_VBR: cpu->vbr = R(n); break;
    case LDC_SSR: cpu->ssr = R(n); break;
    case LDC_SPC: cpu->spc = R(n); break;
    case LDC_DBR: cpu->dbr = R(n); break;
    case LDC_BANK: cpu->r_bank[m & 7] = R(n); break;
    case STCL_SR: EMPILER(cpu->sr);
    case STCL_GBR: EMPILER(cpu->gbr);
    case STCL_VBR: EMPILER(cpu->vbr);
    case STCL_SSR: EMPILER(cpu->ssr);
    case STCL_SPC: EMPILER(cpu->spc);
    case STCL_SGR: EMPILER(cpu->sgr);
    case STCL_DBR: EMPILER(cpu->dbr);
    case STCL_BANK: EMPILER(cpu->r_bank[m & 7]);
    case LDCL_SR: { uint32_t ancien = cpu->sr; cpu->sr = LIRE32(R(n)); R(n) += 4; sh4_sr_written(cpu, ancien); } break;
    case LDCL_GBR: DEPILER(cpu->gbr);
    case LDCL_VBR: DEPILER(cpu->vbr);
    case LDCL_SSR: DEPILER(cpu->ssr);
    case LDCL_SPC: DEPILER(cpu->spc);
    case LDCL_DBR: DEPILER(cpu->dbr);
    case LDCL_BANK: DEPILER(cpu->r_bank[m & 7]);
    case PREF: sh4_sq_prefetch(cpu, R(n)); break;

    case STS_FPUL: R(n) = cpu->fpul; break;
    case STS_FPSCR: R(n) = cpu->fpscr; break;
    case LDS_FPUL: cpu->fpul = R(n); break;
    case LDS_FPSCR: sh4_set_fpscr(cpu, R(n)); break;
    case STSL_FPUL: sh4_fpu_store_sys_at(cpu, (int)n, 0, pc, slot); break;
    case STSL_FPSCR: sh4_fpu_store_sys_at(cpu, (int)n, 1, pc, slot); break;
    case LDSL_FPUL: sh4_fpu_load_sys_at(cpu, (int)n, 0, pc, slot); break;
    case LDSL_FPSCR: sh4_fpu_load_sys_at(cpu, (int)n, 1, pc, slot); break;
    case FMOV: sh4_fmov_reg(cpu, (int)n, (int)m); break;
    case FMOV_LD: sh4_fmov_load_at(cpu, (int)n, R(m), pc, slot); break;
    case FMOV_ST: sh4_fmov_store_at(cpu, (int)m, R(n), pc, slot); break;
    case FMOV_INC: sh4_fmov_load_inc_at(cpu, (int)n, (int)m, pc, slot); break;
    case FMOV_DEC: sh4_fmov_store_dec_at(cpu, (int)m, (int)n, pc, slot); break;
    case FMOV_R0LD: sh4_fmov_load_at(cpu, (int)n, R(0) + R(m), pc, slot); break;
    case FMOV_R0ST: sh4_fmov_store_at(cpu, (int)m, R(0) + R(n), pc, slot); break;
    case FADD: SIMPLE_DOUBLE(F(n) += F(m), sh4_set_dr(cpu, (int)n, sh4_dr(cpu, (int)n) + sh4_dr(cpu, (int)m)));
    case FSUB: SIMPLE_DOUBLE(F(n) -= F(m), sh4_set_dr(cpu, (int)n, sh4_dr(cpu, (int)n) - sh4_dr(cpu, (int)m)));
    case FMUL: SIMPLE_DOUBLE(F(n) *= F(m), sh4_set_dr(cpu, (int)n, sh4_dr(cpu, (int)n) * sh4_dr(cpu, (int)m)));
    case FDIV: SIMPLE_DOUBLE(F(n) /= F(m), sh4_set_dr(cpu, (int)n, sh4_dr(cpu, (int)n) / sh4_dr(cpu, (int)m)));
    case FCMPEQ: SIMPLE_DOUBLE(T(F(n) == F(m)), T(sh4_dr(cpu, (int)n) == sh4_dr(cpu, (int)m)));
    case FCMPGT: SIMPLE_DOUBLE(T(F(n) > F(m)), T(sh4_dr(cpu, (int)n) > sh4_dr(cpu, (int)m)));
    case FLOAT: SIMPLE_DOUBLE(F(n) = (float)(int32_t)cpu->fpul, sh4_set_dr(cpu, (int)n, (double)(int32_t)cpu->fpul));
    case FTRC: SIMPLE_DOUBLE(cpu->fpul = sh4_ftrc_s(F(n)), cpu->fpul = sh4_ftrc_d(sh4_dr(cpu, (int)n)));
    case FNEG: SIMPLE_DOUBLE(F(n) = -F(n), sh4_set_dr(cpu, (int)n, -sh4_dr(cpu, (int)n)));
    case FABS: SIMPLE_DOUBLE(F(n) = fabsf(F(n)), sh4_set_dr(cpu, (int)n, fabs(sh4_dr(cpu, (int)n))));
    case FSQRT: SIMPLE_DOUBLE(F(n) = sqrtf(F(n)), sh4_set_dr(cpu, (int)n, sqrt(sh4_dr(cpu, (int)n))));
    case FCNVSD: { float f; memcpy(&f, &cpu->fpul, 4); sh4_set_dr(cpu, (int)n, (double)f); } break;
    case FCNVDS: { float f = (float)sh4_dr(cpu, (int)n); memcpy(&cpu->fpul, &f, 4); } break;
    case FLDS: memcpy(&cpu->fpul, &F(n), 4); break;
    case FSTS: memcpy(&F(n), &cpu->fpul, 4); break;
    case FLDI0: F(n) = 0.0f; break;
    case FLDI1: F(n) = 1.0f; break;
    case FSRRA: F(n) = sh4_fsrra(cpu, F(n)); break;
    case FSCHG: cpu->fpscr ^= FPSCR_SZ; break;
    case FRCHG: sh4_frchg(cpu); break;
    case FSCA: {
        float a = (float)(cpu->fpul & 0xFFFF) * (2.0f * 3.14159265358979323846f / 65536.0f);
        F(n & 14) = sinf(a); F((n & 14) + 1) = cosf(a);
    } break;
    case FTRV: {
        unsigned b = n & 12;
        float v[4] = { F(b), F(b + 1), F(b + 2), F(b + 3) };
        for (unsigned k = 0; k < 4; k++)
            F(b + k) = cpu->xf[k] * v[0] + cpu->xf[k + 4] * v[1] + cpu->xf[k + 8] * v[2] + cpu->xf[k + 12] * v[3];
    } break;
    case FIPR: {
        unsigned a = n & 12, b = (n & 3) * 4;
        F(a + 3) = F(b) * F(a) + F(b + 1) * F(a + 1) + F(b + 2) * F(a + 2) + F(b + 3) * F(a + 3);
    } break;
    case FMAC: F(n) += F(0) * F(m); break;
    }
}

/* Pour les essais : une instruction seule, et sa forme. */
void sh4_interprete_une(SH4CPU *cpu, unsigned op, uint32_t pc, int slot) {
    if (!g_pret) preparer();
    instruction(cpu, op & 0xFFFF, pc, slot);
}
int sh4_interprete_forme(unsigned op) {
    if (!g_pret) preparer();
    return g_forme[op & 0xFFFF];
}

static __attribute__((noinline)) void retardee(SH4CPU *cpu, unsigned op, uint32_t pc) { instruction(cpu, op, pc, 1); }

/* ------------------------------------------------------------------ code */

/* Le morceau de mémoire où se lit le code : toute la RAM par une adresse
 * directe, une page de 1 Ko sous la MMU (Windows CE). */
typedef struct { const uint8_t *hote; uint32_t debut, taille; int virtuel; } Fenetre;

static int fenetre(SH4CPU *cpu, uint32_t pc, Fenetre *f) {
    uint32_t physique;
    f->taille = 0;
    if ((pc & 1u) || !cpu->ram) return 0;
    if ((cpu->mmucr & 1u) && (pc < 0x80000000u || pc >= 0xC0000000u)) {
        if (!sh4_code_address(cpu, pc, &physique)) return 0;
        physique &= 0x1FFFFC00u;
        if (physique < DC_RAM_BASE || physique - DC_RAM_BASE > cpu->ram_size - 0x400u) return 0;
        f->hote = cpu->ram + (physique - DC_RAM_BASE);
        f->debut = pc & ~0x3FFu; f->taille = 0x400u; f->virtuel = 1;
        return 1;
    }
    physique = pc & 0x1FFFFFFFu;
    if (physique < DC_RAM_BASE || physique - DC_RAM_BASE > cpu->ram_size - 2u) return 0;
    f->hote = cpu->ram;
    f->debut = (pc & 0xE0000000u) | DC_RAM_BASE; f->taille = cpu->ram_size - 1u; f->virtuel = 0;
    return 1;
}

static inline int mot(SH4CPU *cpu, Fenetre *f, uint32_t pc, unsigned *op) {
    uint32_t o = pc - f->debut;
    if (__builtin_expect(o >= f->taille, 0)) {
        if (!fenetre(cpu, pc, f)) return 0;
        o = pc - f->debut;
    }
    uint16_t v;
    memcpy(&v, f->hote + o, 2);
    *op = v;
    return 1;
}

/* Une routine qui garde le contexte de son appelant par r4 et rend 0, comme
 * setjmp (static_recompile.py, _setjmp_like) : son appel est un point de
 * reprise. */
static int comme_setjmp(SH4CPU *cpu, uint32_t adresse) {
    static struct { uint32_t adresse; uint16_t tete[4]; int oui; } vu[256];
    Fenetre f = {0};
    unsigned op, k = (adresse >> 1) & 255u;
    uint16_t tete[4] = {0};
    if (!mot(cpu, &f, adresse, &op)) return 0;
    if (f.taille >= 8u && adresse - f.debut <= f.taille - 8u) memcpy(tete, f.hote + (adresse - f.debut), 8);
    if (vu[k].adresse == adresse && !memcmp(vu[k].tete, tete, 8)) return vu[k].oui;
    int sp = 0, pr = 0, zero = 0, oui = 0;
    for (unsigned i = 0; i < 96 && mot(cpu, &f, adresse + 2 * i, &op); i++) {
        unsigned n = (op >> 8) & 15, m = (op >> 4) & 15, forme = g_forme[op], apres;
        if (forme == RTS) {
            zero |= mot(cpu, &f, adresse + 2 * i + 2, &apres) && apres == 0xE000;
            oui = sp && pr && zero;
            break;
        }
        if (forme <= DERNIER_SAUT && forme != INCONNUE && forme != TRAPA) break;
        if (n == 15 && (forme == MOV_RR || forme == MOVL_LD || forme == MOVL_INC || forme == MOVL_R0LD
                        || forme == MOVL_DISP_LD || forme == MOVL_PC)) break;
        zero |= op == 0xE000;
        sp |= n == 4 && m == 15 && (forme == MOVL_ST || forme == MOVL_DEC || forme == MOVL_DISP_ST);
        pr |= forme == STS_PR || op == 0x4422;
    }
    vu[k].adresse = adresse; memcpy(vu[k].tete, tete, 8); vu[k].oui = oui;
    return oui;
}

/* Ce jmp @Rn part-il à une adresse dépilée d'une pile tout juste chargée de
 * la mémoire ? (static_recompile.py, _popped_jump ; sh4_call_frame.h.) */
static int saut_depile(SH4CPU *cpu, Fenetre *f, uint32_t entree, uint32_t pc, unsigned registre) {
    unsigned op;
    int trouve = 0;
    for (uint32_t k = 1; k <= 40; k++) {
        uint32_t a = pc - 2 * k;
        if ((entree <= pc && a < entree) || !mot(cpu, f, a, &op)) return 0;
        unsigned forme = g_forme[op];
        if (((op >> 8) & 15) == 15 && ((op >> 4) & 15) != 15
            && (forme == MOVL_DISP_LD || forme == MOVL_LD || forme == MOVL_INC || forme == MOVL_R0LD)) return trouve;
        trouve |= op == (0x60F6u | registre << 8);
        if (!(op == 0x0009 || (op & 0xFF00) == 0x7F00 || (op & 0xF0FF) == 0x60F6 || (op & 0xF0FF) == 0xF0F9
              || (op & 0xFF0F) == 0x4F06 || (op & 0xFF0F) == 0x4F07)) return 0;
    }
    return 0;
}

static uint64_t g_appels, g_instructions;
static unsigned g_perdus;

static Suite boucle(SH4CPU *cpu, uint32_t pc);

/* La suite d'une fonction après un appel à setjmp : le cadre natif d'ici est
 * celui où un longjmp du jeu revient (pal-prototype/threads.c). */
static __attribute__((noinline)) Suite apres_setjmp(SH4CPU *cpu, uint32_t retour) {
    volatile uint32_t suite = retour;
    volatile uint64_t portee = phantom_resume_scope_begin();
    if (!phantom_ctx_save(phantom_setjmp_slot_scoped(cpu, portee))) sh4_call_indirect(cpu);
    Suite fin = boucle(cpu, suite);
    phantom_resume_scope_end(portee);
    return fin;
}

/* Plus une instruction : l'appel est signalé comme avant, et rendu. */
static __attribute__((noinline)) void perdu(SH4CPU *cpu, uint32_t entree, uint32_t pc, unsigned op) {
    if (g_perdus++ < 50)
        printf("[DISPATCH] unresolved call to 0x%08X (pr=0x%08X) : mot %04X en 0x%08X\n", entree, cpu->pr, op, pc);
    sh4_unresolved_count++;
    const char *stop = getenv("DCRECOMP_TEST_STOP_ON_UNRESOLVED");
    if (stop && stop[0] == '1' && !stop[1]) { fflush(NULL); exit(1); }
}

static inline uint32_t ecart8(unsigned op) { return (uint32_t)((int32_t)(int8_t)(op & 255) * 2); }
static inline uint32_t ecart12(unsigned op) { return (uint32_t)((int32_t)(op << 20) >> 19); }

/* De pc jusqu'au retour de la fonction. Rend la fonction traduite où elle
 * finit par sauter, ou nul quand elle a rendu la main. */
static Suite boucle(SH4CPU *cpu, uint32_t pc) {
    Fenetre f = {0};
    const uint32_t entree = pc;
    uint64_t faites = 0;
    unsigned op = 0, retard = 0;
    Suite fin = NULL;
/* L'instruction retardée est lue d'abord, et exécutée après l'effet du saut. */
#define RETARD() if (!mot(cpu, &f, pc + 2, &retard)) break
#define DELAI() do { retardee(cpu, retard, pc + 2); faites++; } while (0)
    for (;;) {
        if (!mot(cpu, &f, pc, &op)) { op = 0; perdu(cpu, entree, pc, op); goto rendu; }
        faites++;
        unsigned forme = g_forme[op], n = (op >> 8) & 15;
        if (__builtin_expect(forme > DERNIER_SAUT, 1)) {
            instruction(cpu, op, pc, 0);
            pc += 2;
            if (__builtin_expect(forme == LDTLB, 0)) f.taille = 0;
            continue;
        }
        uint32_t cible;
        switch (forme) {
        case TRAPA: pc += 2; continue;
        case BT: pc += (cpu->sr & SR_T) ? 4u + ecart8(op) : 2u; continue;
        case BF: pc += (cpu->sr & SR_T) ? 2u : 4u + ecart8(op); continue;
        case BTS: case BFS: {
            int t = (cpu->sr & SR_T) != 0;
            RETARD();
            DELAI();
            pc += 4u + (t == (forme == BTS) ? ecart8(op) : 0u);
            continue;
        }
        case BRA:
            RETARD();
            DELAI();
            pc += 4u + ecart12(op);
            continue;
        case RTS:
            RETARD();
            cible = cpu->pr;
            DELAI();
            cpu->pc = cible; sh4_rts_completed(cpu);
            goto rendu;
        case RTE: {
            uint32_t ancien = cpu->sr;
            RETARD();
            cpu->pc = cpu->spc; cpu->sr = cpu->ssr; sh4_sr_restored(cpu, ancien);
            DELAI();
            sh4_rte_completed(cpu);
            goto rendu;
        }
        case JMP: case BRAF:
            RETARD();
            cpu->pc = forme == JMP ? R(n) : pc + 4 + R(n);
            DELAI();
            if (forme == JMP && saut_depile(cpu, &f, entree, pc, n) && sh4_jump_switches(cpu)) goto rendu;
            fin = phantom_checked_native_tail(cpu);
            if (fin != sh4_interprete) goto rendu;
            fin = NULL; pc = cpu->pc; f.taille = 0;
            continue;
        case BSR:
            RETARD();
            cible = pc + 4u + ecart12(op);
            cpu->pr = pc + 4;
            DELAI();
            pc += 4;
            if (cible == pc) continue;        /* bsr vers la suite : il lit son adresse */
            cpu->pc = cible;
            goto appel;
        case JSR: case BSRF:
            RETARD();
            cpu->pr = pc + 4;
            cpu->pc = forme == JSR ? R(n) : pc + 4 + R(n);
            DELAI();
            pc += 4;
        appel:
            if (!(cpu->pc & 1u) && comme_setjmp(cpu, cpu->pc)) { fin = apres_setjmp(cpu, pc); goto rendu; }
            sh4_call_indirect(cpu);
            if (f.virtuel) f.taille = 0;      /* le système du jeu a pu déplacer ses pages */
            continue;
        }
        perdu(cpu, entree, pc, op);           /* INCONNUE, ou un saut coupé de son délai */
        goto rendu;
    }
rendu:
    g_instructions += faites;
    return fin;
#undef RETARD
#undef DELAI
}

void sh4_interprete(SH4CPU *cpu) {
    Suite fin = boucle(cpu, cpu->pc);
    g_appels++;
    if (fin) { __attribute__((musttail)) return fin(cpu); }
}

/* ---------------------------------------------------------------- choix */

static void bilan(void) {
    fprintf(stderr, "[INTERPRETE] %llu appels, %llu instructions\n",
            (unsigned long long)g_appels, (unsigned long long)g_instructions);
}

/* Le répartiteur n'a aucune traduction pour cpu->pc (lookup : son adresse
 * physique). Rend sh4_interprete si la mémoire y contient du code, nul sinon :
 * un appel dans le vide reste signalé et sauté. */
/* Aucune instruction à l'adresse appelée : sur la console, une exception que
 * le noyau du jeu reçoit. S'il ne peut pas, l'appel est signalé comme avant. */
static void impossible(SH4CPU *cpu) {
    static uint32_t deja[16];
    static unsigned vus;
    unsigned k = 0;
    while (k < vus && deja[k] != cpu->pc) k++;
    if (k == vus && vus < 16) {
        deja[vus++] = cpu->pc;
        printf("[INTERPRETE] 0x%08X (pr=0x%08X) : aucune instruction, exception pour le noyau du jeu\n", cpu->pc, cpu->pr);
    }
    if (!sh4_illegal_instruction(cpu)) { phantom_unresolved(cpu); sh4_unresolved_count++; }
}

Suite sh4_interprete_choix(SH4CPU *cpu, uint32_t lookup, int remplace) {
    static int actif = -1;
    if (actif < 0) {
        const char *e = getenv("PHANTOM_DC_INTERPRETE");
        actif = !(e && e[0] == '0');
        if (getenv("PHANTOM_DC_INTERPRETE_STATS")) atexit(bilan);
    }
    uint32_t physique = lookup & 0x1FFFFFFFu;
    if (!actif || lookup == 0xFFFFFFFFu || (cpu->pc & 1u) || !cpu->ram || physique < DC_RAM_BASE
        || physique - DC_RAM_BASE > cpu->ram_size - 32u) return NULL;
    if (!g_pret) preparer();
    uint32_t o = physique - DC_RAM_BASE;
    /* Les mots jusqu'au premier saut sans retour : tous des instructions. */
    for (unsigned k = 0; k < 16; k++) {
        uint16_t op;
        memcpy(&op, cpu->ram + o + 2 * k, 2);
        unsigned forme = g_forme[op];
        if (forme == INCONNUE) {
            if (k || !sh4_wince_threads()) return NULL;
            if (sh4_proof_bytes)
                sh4_proof_bytes((cpu->mmucr & 1u) && (cpu->pc < 0x80000000u || cpu->pc >= 0xC0000000u), cpu->pc, o, 2u);
            return impossible;
        }
        if (forme == RTS || forme == RTE || forme == BRA || forme == JMP || forme == BRAF) break;
    }
    /* Ce choix vaut tant que ces octets ne changent pas (sh4_guard_memo.h). */
    if (sh4_proof_bytes)
        sh4_proof_bytes((cpu->mmucr & 1u) && (cpu->pc < 0x80000000u || cpu->pc >= 0xC0000000u), cpu->pc, o, 32u);
    /* Noté pour la prochaine compilation. */
    if (remplace) phantom_replaced_boot(cpu); else phantom_unresolved(cpu);
    static uint32_t deja[200];
    static unsigned vus;
    unsigned k = 0;
    while (k < vus && deja[k] != cpu->pc) k++;
    if (k == vus && vus < 200) {
        deja[vus++] = cpu->pc;
        printf("[INTERPRETE] 0x%08X (pr=0x%08X) : code non traduit\n", cpu->pc, cpu->pr);
    }
    return sh4_interprete;
}
