/**
 * Gardes prouvées, gardées en mémoire tant que rien n'a changé.
 *
 * Le répartiteur généré compare, à chaque appel indirect, tous les octets de
 * code dont dépend la fonction choisie (emission_identity.py). Sega Rally 2 y
 * passait plus de la moitié de son temps (12/12/2026). La preuve reste
 * entière ; on évite seulement de la refaire à l'identique. Une preuve
 * réussie garde la liste de ses pages de 4 Ko, et ne ressert que si :
 *  - chacune se traduit encore vers la même page physique (UTLB du jeu, ou
 *    table des pages de son système, relues à chaque appel) ;
 *  - aucune n'a été écrite depuis. Les pages prouvées sont mises en lecture
 *    seule chez Windows : la première écriture, d'où qu'elle vienne (code
 *    traduit, DMA, copie du moteur), change leur version avant d'avoir lieu.
 * Dans tous les autres cas, la preuve complète est refaite.
 *
 * PHANTOM_GUARD_MEMO_DISABLE=1 coupe ; PHANTOM_GUARD_MEMO_CHECK=1 refait
 * toujours la preuve complète et signale un écart ; PHANTOM_GUARD_MEMO_STATS=1
 * affiche les compteurs à la fin.
 */
#ifndef SH4_GUARD_MEMO_H
#define SH4_GUARD_MEMO_H
#include "recompiler/sh4_cpu.h"

/* Références faibles : une table générée liée sans le moteur complet (essais)
 * garde simplement la preuve complète à chaque appel. */
#if (defined(__GNUC__) || defined(__clang__)) && !defined(SH4_GUARD_MEMO_IMPLEMENTATION)
#define SH4_MEMO_WEAK __attribute__((weak))
#else
#define SH4_MEMO_WEAK
#endif

/* La fonction déjà prouvée pour cpu->pc, dont `lookup` est la clé physique,
 * ou nul ; `relocation` reçoit alors la valeur de sh4_reloc de la preuve. */
extern void (*sh4_memo_find(SH4CPU *cpu, uint32_t lookup, uint32_t *relocation))(SH4CPU *cpu) SH4_MEMO_WEAK;
/* Autour de la sélection complète : début, puis résultat (nul : rien gardé). */
extern void sh4_memo_begin(SH4CPU *cpu) SH4_MEMO_WEAK;
extern void sh4_memo_store(SH4CPU *cpu, uint32_t lookup, uint32_t relocation, void (*fn)(SH4CPU *cpu)) SH4_MEMO_WEAK;
/* Appelés par complete_guard : nouvelle preuve, puis chaque morceau de RAM
 * AVANT que ses octets soient lus. */
extern void sh4_proof_start(void) SH4_MEMO_WEAK;
extern void sh4_proof_bytes(int virtual_map, uint32_t virtual_address, uint32_t ram_offset, uint32_t length) SH4_MEMO_WEAK;

#endif
