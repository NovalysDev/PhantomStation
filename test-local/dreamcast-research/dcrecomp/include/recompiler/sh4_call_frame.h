/**
 * Appels en cours du programme traduit : où chacun doit revenir.
 *
 * Un appel du jeu (jsr, bsr) est un appel natif. Le SH-4, lui, ne connaît que
 * des sauts : une routine peut rendre la main autrement que par RTS.
 *
 *  - sts pr,r2 ... jmp @r2 : le retour est un saut. La bibliothèque de matrices
 *    de Toy Commander (0x8C0615E4) fait ainsi. Pris pour un saut ordinaire, il
 *    faisait exécuter la suite de l'appelant par le répartiteur, puis une
 *    deuxième fois au retour natif : la pile remontait de 0x108 octets par
 *    tour de boucle, jusqu'à écraser le gestionnaire d'interruption du jeu
 *    (12/12/2026, aucune image).
 *  - lds r1,pr ; jmp @r0 ... rts : le RTS part ailleurs que chez l'appelant
 *    (0x8C0616A4 du même jeu). L'appel natif revenait quand même, et ce code
 *    n'était jamais exécuté.
 *
 * Chaque appel du répartiteur garde donc son adresse de retour et sa pile. Un
 * saut calculé vers les deux à la fois est un retour ; un RTS vers une autre
 * adresse continue là-bas avant de rendre la main.
 *
 * PHANTOM_CALL_FRAMES_DISABLE=1 rend l'ancien comportement.
 */
#ifndef SH4_CALL_FRAME_H
#define SH4_CALL_FRAME_H
#include <stdlib.h>
#include "recompiler/sh4_cpu.h"

typedef struct Sh4CallFrame {
    struct Sh4CallFrame *outer;
    uint32_t ret, sp, rte;
} Sh4CallFrame;

/* Définies par chaque fichier qui les emploie, une seule gardée à l'édition de
 * liens : une table générée se lie ainsi sans le moteur complet (essais). */
#define SH4_CALL_SHARED __attribute__((selectany))
SH4_CALL_SHARED Sh4CallFrame *sh4_call_frames = 0;     /* l'appel en cours, sur la fibre qui tourne */
SH4_CALL_SHARED unsigned sh4_stack_switches = 0;       /* changements de tâche et contextes restaurés (threads.c) */
SH4_CALL_SHARED int sh4_return_follow = 1;             /* 0 : Windows CE, où sh4_cpu.c suit déjà les retours */
SH4_CALL_SHARED int sh4_call_frames_off = -1;
SH4_CALL_SHARED int sh4_jump_switched = 0;             /* ce changement de tâche finit par un saut (threads.c) */
SH4_CALL_SHARED void (*sh4_far_return)(Sh4CallFrame *target) = 0;   /* remonte la pile native (threads.c) ; ne revient que s'il n'a pas pu */

/* À l'entrée d'un appel : cpu->pc est la cible, cpu->pr le retour. L'entrée
 * d'une exception n'a pas d'appelant : PR y est celui du code interrompu. */
static inline void sh4_call_frame_open(Sh4CallFrame *frame, const SH4CPU *cpu) {
    if (sh4_call_frames_off < 0) {
        const char *off = getenv("PHANTOM_CALL_FRAMES_DISABLE");
        sh4_call_frames_off = off && off[0] == '1';
    }
    uint32_t vector = cpu->pc - cpu->vbr;
    int exception = cpu->vbr && (vector == 0x100u || vector == 0x400u || vector == 0x600u);
    frame->outer = sh4_call_frames;
    frame->ret = exception || sh4_call_frames_off ? 1u : cpu->pr;   /* impaire : jamais atteinte */
    frame->sp = cpu->r[15];
    frame->rte = sh4_rte_count;
    sh4_call_frames = frame;
}
static inline void sh4_call_frame_close(const Sh4CallFrame *frame) { sh4_call_frames = frame->outer; }

/* Ce saut calculé rend-il la main à l'appelant ? */
static inline int sh4_jump_returns(const SH4CPU *cpu) {
    const Sh4CallFrame *frame = sh4_call_frames;
    return frame && cpu->pc == frame->ret && cpu->r[15] == frame->sp;
}

/* Le saut, dont l'adresse vient d'être dépilée d'une pile tout juste chargée
 * (static_recompile.py, _popped_jump), part-il chez une autre tâche ? La
 * bibliothèque de tâches de Sonic Adventure (0x8C099990) range son adresse de
 * reprise sur sa pile, charge celle de la tâche suivante et finit par
 * mov.l @r15+,r0 ; jmp @r0 ; lds.l @r15+,pr. Pris pour un saut ordinaire, il
 * exécutait la tâche suivante sur la fibre de la précédente (13/12/2026).
 * Sinon, ce n'est qu'une fin de routine sur la même pile. */
static inline int sh4_jump_to_task(const SH4CPU *cpu) {
    const Sh4CallFrame *frame = sh4_call_frames;
    uint32_t sp = cpu->r[15], physical = cpu->pc & 0x1FFFFFFFu;
    if (!frame || sh4_call_frames_off > 0 || !sh4_return_follow) return 0;
    if ((cpu->pc & 1u) || physical < 0x0C000000u || physical >= 0x0D000000u) return 0;
    return (sp > frame->sp ? sp - frame->sp : frame->sp - sp) >= 0x200u;
}

/* L'appel vient de revenir par un RTS qui visait une autre adresse, sur la
 * même pile : le jeu continue là-bas. Un RTE garde le chemin ordinaire.
 *
 * Un RTS peut aussi rendre la main à un appelant plus lointain, plusieurs
 * niveaux d'un coup. Les scènes de Shenmue sont des scripts compilés qui ont
 * leur propre pile (r13) ; leur pause (0x8C3C696C) range l'adresse de reprise,
 * dépile les registres de l'appelant du script et part chez lui. Pris pour un
 * retour ordinaire, il faisait continuer le script, avec les registres de cet
 * appelant : appel à l'adresse 0, puis plantage (13/12/2026). Quand l'adresse
 * et la pile sont toutes deux celles d'un appel en cours, sh4_far_return y
 * remonte. Pas à travers une exception, que seul son RTE termine. */
static inline int sh4_return_elsewhere(const SH4CPU *cpu, const Sh4CallFrame *frame) {
    uint32_t pc = cpu->pc, sp = cpu->r[15], physical = pc & 0x1FFFFFFFu;
    if (pc == frame->ret || pc != cpu->pr || ((pc | frame->ret) & 1u) || !sh4_return_follow) return 0;
    if (physical < 0x0C000000u || physical >= 0x0D000000u) return 0;
    if ((sp > frame->sp ? sp - frame->sp : frame->sp - sp) >= 0x200u) return 0;
    if (sh4_rte_count != frame->rte && sh4_rte_pc == pc && sh4_rte_sp == sp) return 0;
    int known = 0, exception = 0;
    for (Sh4CallFrame *f = frame->outer; f; f = f->outer) {
        exception |= f->ret == 1u;
        if (f->ret != pc) continue;
        known = 1;
        if (f->sp != sp || exception) continue;
        if (sh4_far_return) sh4_far_return(f);
        break;
    }
    return !known;
}

#endif
