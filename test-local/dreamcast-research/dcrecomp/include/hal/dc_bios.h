/**
 * Dreamcast BIOS syscall emulation.
 *
 * The BIOS leaves a small table of function pointers in low RAM and games call
 * through it for anything it owns - system settings in flash, the ROM font, the
 * GD-ROM drive. A game reaches one via a thunk like:
 *
 *     mov.l  @(sel), r7      ; function selector
 *     mov.l  @(vec), r0      ; r0 = 0x8C0000B8, say
 *     mov.l  @r0, r0         ; load the BIOS entry point
 *     jmp    @r0
 *
 * We boot without a BIOS, so that table reads back as zeros and the jump lands
 * on address 0. Installing recognisable values and intercepting calls to them
 * lets the syscalls be serviced natively instead.
 *
 * Arguments follow the BIOS convention: r4-r6 are parameters, r7 selects the
 * function within a vector, and r0 carries the result.
 */

#ifndef DC_BIOS_H
#define DC_BIOS_H

#include "recompiler/sh4_cpu.h"
#include <stdio.h>

/* The vector table the BIOS leaves in low RAM. */
#define BIOS_VEC_SYSINFO   0x8C0000B0u
#define BIOS_VEC_ROMFONT   0x8C0000B4u
#define BIOS_VEC_FLASHROM  0x8C0000B8u
#define BIOS_VEC_GDROM     0x8C0000BCu
#define BIOS_VEC_GDROM2    0x8C0000C0u
/* The second GD-ROM vector uses the same ABI: r6=0 selects GD-ROM, -1
 * manages superfunctions, 1..7 call guest handlers; r7 is the selector.
 * Some games also call its BIOS entry point directly. */
#define BIOS_ENTRY_GDROM2  0x8C0010F0u

#define BIOS_VEC_FIRST     BIOS_VEC_SYSINFO
#define BIOS_VEC_LAST      BIOS_VEC_GDROM
/* Vecteur « divers », à part : r4 = 2 vérifie le disque (en-tête relu en
 * 0x8C008100, où le jeu compare son numéro de produit). */
#define BIOS_VEC_MISC      0x8C0000E0u

/* Install recognisable entry points. GDROM2 points at BIOS_ENTRY_GDROM2,
 * which is also accepted when called directly. Call after loading the game. */
void sh4_bios_install_vectors(SH4CPU *cpu);

/* Service a call to a vector or supported BIOS entry point, including its
 * physical/P1/P2 aliases. Returns false for normal guest code. */
bool sh4_bios_syscall(SH4CPU *cpu);

/* Where flashrom reads come from. Without this, reads return zeros, which most
 * games treat as "settings not initialised" rather than as an error. */
void sh4_bios_set_flashrom(const void *data, uint32_t size);
/* Langue de la console : 0 japonais, 1 anglais, 2 allemand, 3 français,
 * 4 espagnol, 5 italien (PHANTOM_DC_LANGUE, sinon celle de PhantomStation). */
int dc_bios_console_language(void);
/* Réglages d'usine de la console, selon la région du disque. */
const char *dc_bios_factory_settings(void);

/* Serve GD-ROM sector reads from a disc data track. `start_lba` is the absolute
 * LBA the track begins at, which for a Dreamcast GD-ROM is not 0 - the
 * high-density area starts at 45000 and later tracks start higher still. */
void sh4_bios_set_gdrom_track(const char *path, uint32_t start_lba);

#endif /* DC_BIOS_H */
