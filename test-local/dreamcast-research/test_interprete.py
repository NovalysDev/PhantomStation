"""Le code que rien ne traduit est exécuté instruction par instruction.

Sonic Adventure 2 (13/12/2026) : un fichier compressé par niveau, tous déposés
à la même adresse. Seul le niveau vu pendant la compilation était traduit ;
l'entrée dans le suivant était un appel inconnu, sauté.

L'interpréteur doit faire exactement ce que fait le code traduit :
 - chaque instruction est comparée au texte C du traducteur, sur des états tirés
   au hasard (registres, mémoire, drapeaux, modes du calcul flottant) ;
 - des programmes entiers tirés au hasard (branches, délais, boucles, appels)
   sont traduits d'un côté, interprétés de l'autre, et finissent pareil ;
 - le vrai répartiteur généré lui confie les appels inconnus, et eux seuls.
Aucun jeu n'est lancé."""
import os
from pathlib import Path
import random
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import apprentissage as learning
import test_complete_guards as guards

HERE = Path(__file__).resolve().parent
INTERPRETE = Path(os.environ.get('PHANTOM_TEST_INTERPRETE') or HERE / 'pal-prototype/interprete.c')
INCLUDE = HERE / 'dcrecomp/include'
CPU = (HERE / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')
B = guards.BASE
sr = guards.sr
NOP, RTS = 0x0009, 0x000B


def fonction_c(signature):
    """Le texte d'une fonction de sh4_cpu.c, tel quel."""
    debut = CPU.index('\n' + signature) + 1
    fin = CPU.index('{', debut) + 1
    profondeur = 1
    while profondeur:
        profondeur += (CPU[fin] == '{') - (CPU[fin] == '}')
        fin += 1
    return CPU[debut:fin] + '\n'


# Une petite mémoire de 128 Ko, la même à toutes les adresses ; ce que le moteur
# fait d'autre est compté dans `effets`.
BANC = r'''
#include "recompiler/sh4_cpu.h"
#include "recompiler/sh4_guard_memo.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if(!(x)){printf("ligne %d : %s\n",__LINE__,#x);return 1;} } while(0)
uint32_t sh4_reloc, sh4_sp_loads, sh4_unresolved_count; uint32_t sh4_read_seq;  /* tours des boucles sans mémoire */
#define TAILLE 0x20000u
static uint8_t memoire[TAILLE];
static uint32_t effets;
static void effet(uint32_t a, uint32_t b) { effets = (effets ^ a) * 16777619u; effets = (effets ^ b) * 16777619u; }
static uint8_t *ou(uint32_t a, uint32_t n) { return memoire + (a & (TAILLE - 1u) & ~(n - 1u)); }
uint8_t sh4_read8(SH4CPU *c, uint32_t a) { (void)c; return *ou(a, 1); }
uint16_t sh4_read16(SH4CPU *c, uint32_t a) { (void)c; uint16_t v; memcpy(&v, ou(a, 2), 2); return v; }
uint32_t sh4_read32(SH4CPU *c, uint32_t a) { (void)c; uint32_t v; memcpy(&v, ou(a, 4), 4); return v; }
void sh4_write8(SH4CPU *c, uint32_t a, uint8_t v) { (void)c; *ou(a, 1) = v; }
void sh4_write16(SH4CPU *c, uint32_t a, uint16_t v) { (void)c; memcpy(ou(a, 2), &v, 2); }
void sh4_write32(SH4CPU *c, uint32_t a, uint32_t v) { (void)c; memcpy(ou(a, 4), &v, 4); }
uint32_t sh4_read32_noirq(SH4CPU *c, uint32_t a, bool *d) { (void)d; return sh4_read32(c, a); }
void sh4_poll_irq(SH4CPU *c) { (void)c; }
void sh4_sq_prefetch(SH4CPU *c, uint32_t a) { (void)c; effet(1, a); }
static uint32_t vers_ldtlb, pages[8];
void sh4_ldtlb(SH4CPU *c) { (void)c; effet(2, 0); if (vers_ldtlb) pages[0] = vers_ldtlb; }
void sh4_sr_written(SH4CPU *c, uint32_t ancien) { effet(3, ancien ^ c->sr * 3u); }
void sh4_sr_restored(SH4CPU *c, uint32_t ancien) { effet(4, ancien ^ c->sr * 3u); }
void sh4_fpu_disabled(SH4CPU *c, uint32_t pc, int slot) { effet(5, pc + (uint32_t)slot); c->sr &= ~SR_FD; }
void sh4_rts_completed(SH4CPU *c) { effet(6, c->pc); }
void sh4_rte_completed(SH4CPU *c) { effet(7, c->pc); }
/* Sous la MMU, la page virtuelle 0x00400000 + 1 Ko x k est en pages[k]. */
static uint32_t cherchees;
int sh4_code_address(SH4CPU *c, uint32_t a, uint32_t *p) {
    (void)c; cherchees++;
    uint32_t k = (a - 0x00400000u) >> 10;
    if (k >= 8 || !pages[k]) return 0;
    *p = pages[k] + (a & 0x3FFu);
    return 1;
}
void sh4_interprete(SH4CPU *cpu);
void sh4_interprete_une(SH4CPU *cpu, unsigned op, uint32_t pc, int slot);
int sh4_interprete_forme(unsigned op);
void (*sh4_interprete_choix(SH4CPU *cpu, uint32_t lookup, int remplace))(SH4CPU *cpu);
static unsigned appris, remplaces;
void phantom_unresolved(SH4CPU *c) { (void)c; appris++; }
static int noyau_ce, prend_exception, exceptions;
int sh4_wince_threads(void) { return noyau_ce; }
int sh4_illegal_instruction(SH4CPU *c) { if (!prend_exception) return 0; exceptions++; c->pc = c->pr; return 1; }
void phantom_replaced_boot(SH4CPU *c) { (void)c; remplaces++; }
static uint32_t alea_;
static uint32_t alea(void) { alea_ ^= alea_ << 13; alea_ ^= alea_ >> 17; alea_ ^= alea_ << 5; return alea_; }
'''
BANC += ''.join(fonction_c(s) for s in (
    'static float *fmov_pair(', 'static unsigned fmov_load_staged(', 'static unsigned fmov_store_staged(',
    'void sh4_fmov_load_at(', 'void sh4_fmov_load_inc_at(', 'void sh4_fmov_store_at(', 'void sh4_fmov_store_dec_at(',
    'void sh4_fpu_load_sys_at(', 'void sh4_fpu_store_sys_at(', 'void sh4_fmov_reg(', 'void sh4_frchg(', 'void sh4_div1('))

CONTEXTES = r'''
int phantom_ctx_save(void *ctx) { (void)ctx; return 0; }
void *phantom_setjmp_slot_scoped(SH4CPU *c, uint64_t s) { (void)c; (void)s; return memoire; }
static int portees;
uint64_t phantom_resume_scope_begin(void) { return (uint64_t)++portees; }
void phantom_resume_scope_end(uint64_t s) { (void)s; portees--; }
static int sauts_de_tache, rend_tache;
int sh4_jump_switches(SH4CPU *c) { (void)c; sauts_de_tache++; return rend_tache; }
'''


def executer(test, source, *, optimisation='-O1', attendu=0, env=()):
    """Compile source avec l'interpréteur et rend ce que le programme affiche."""
    with tempfile.TemporaryDirectory(prefix='phantom-interprete-') as tmp:
        essai = Path(tmp, 'essai.c')
        essai.write_text(source, encoding='utf-8')
        exe = Path(tmp, 'essai.exe')
        construit = subprocess.run(
            [str(guards.CLANG), '-std=gnu11', optimisation, '-w', '-Werror=implicit-function-declaration',
             '-Werror=return-type', '-I' + str(INCLUDE), str(essai), str(INTERPRETE), '-o', str(exe)],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            env=dict(os.environ, TEMP=tmp, TMP=tmp))
        test.assertEqual(construit.returncode, 0, construit.stderr[-3000:])
        milieu = {k: v for k, v in os.environ.items()
                  if not k.startswith(('PHANTOM_DC_INTERPRETE', 'DCRECOMP_TEST_STOP'))}
        fini = subprocess.run([str(exe)], capture_output=True, text=True, encoding='utf-8', errors='replace',
                              env=dict(milieu, **dict(env)), timeout=120)
        test.assertEqual(fini.returncode, attendu, (fini.stdout + fini.stderr)[-3000:])
        return fini.stdout


def traducteur(donnees=b'\0' * 4):
    c = sr.SH4Recompiler(donnees, B)
    c.runtime_pc_literals = True
    return c


# Branches comprises dans static_recompile.py comme des sauts.
def est_un_saut(op):
    return traducteur()._recompile_instruction(op, B)[1]


def echantillon():
    """Toutes les formes, avec des registres et des constantes choisis : les
    bornes, et le même registre des deux côtés."""
    registres, octets, demis = (0, 1, 6, 9, 15), (0x00, 0x01, 0x3C, 0x7F, 0x80, 0xFF), (0, 1, 7, 15)
    ops = set()
    for haut in (0x0, 0x2, 0x3, 0x4, 0x6, 0xF):
        ops.update(haut << 12 | n << 8 | m << 4 | bas for n in registres for m in range(16) for bas in range(16))
    for haut in (0x1, 0x5):
        ops.update(haut << 12 | n << 8 | m << 4 | d for n in registres for m in registres for d in demis)
    for haut in (0x7, 0x9, 0xD, 0xE):
        ops.update(haut << 12 | n << 8 | i for n in registres for i in octets)
    ops.update(0x8000 | n << 8 | m << 4 | d for n in range(16) for m in registres for d in demis)
    ops.update(0xC000 | n << 8 | i for n in range(16) for i in octets)
    ops.update((0xF3FD, 0xFBFD, 0xFFFD, 0xF1FD, 0xF5FD, 0xF9FD, 0xFDFD))
    return sorted(ops)


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class ChaqueInstruction(unittest.TestCase):
    def test_tous_les_codes_sont_reconnus_pareil(self):
        """Pour les 65 536 codes : saut, instruction ou inconnu, comme le traducteur."""
        c = traducteur()
        etats = []
        with patch.object(sr, 'IRQ_ON_SR', True):
            for op in range(65536):
                texte, saut, *_ = c._recompile_instruction(op, B)
                etats.append(2 if saut else 0 if 'UNKNOWN' in texte else 1)
        source = BANC + CONTEXTES + '''
void sh4_call_indirect(SH4CPU *c) { abort(); }
void (*phantom_checked_native_tail(SH4CPU *c))(SH4CPU *) { abort(); }
static const uint8_t etat[65536] = {''' + ','.join(map(str, etats)) + '''};
int main(void) {
    int inconnue = sh4_interprete_forme(0), mal = 0, nop = sh4_interprete_forme(9);
    for (unsigned op = 0; op < 65536; op++) {
        int f = sh4_interprete_forme(op), vu = f == inconnue ? 0 : f < nop ? 2 : 1;
        if (vu != etat[op] && mal++ < 20) printf("%04X : traducteur %d, interprete %d\\n", op, etat[op], vu);
    }
    return mal != 0;
}'''
        executer(self, source)

    def comparer(self, ops, tirages, *, retard=False):
        corps, table = [], []
        c = traducteur()
        with patch.multiple(sr, IRQ_ON_SR=True, SP_LOADS=True, RELOCATABLE=True):
            for rang, op in enumerate(ops):
                pc = B + 0x124 + 2 * (rang & 1)              # une adresse sur deux n'est pas multiple de 4
                texte, saut, *_ = c.recompile_instruction(op, pc, delay_slot=retard)
                if saut or 'UNKNOWN' in texte: continue
                corps.append(f'static void t_{op:04X}(SH4CPU *cpu) {{ {texte} }}')
                table.append(f'{{0x{op:04X}, t_{op:04X}, 0x{pc:08X}u}}')
        self.assertGreater(len(table), 0)
        source = BANC + CONTEXTES + '''
void sh4_call_indirect(SH4CPU *c) { abort(); }
void (*phantom_checked_native_tail(SH4CPU *c))(SH4CPU *) { abort(); }
''' + '\n'.join(corps) + '''
static const struct { unsigned op; void (*f)(SH4CPU *); uint32_t pc; } cas[] = {''' + ',\n'.join(table) + '''};
/* Un nombre quelconque : souvent petit ou une borne, parfois n'importe quoi. */
static uint32_t entier(void) {
    static const uint32_t bornes[] = {0, 1, 2, 0x7F, 0x80, 0xFF, 0x7FFF, 0x8000, 0xFFFF, 0x7FFFFFFF, 0x80000000u, 0xFFFFFFFFu, 0xFFFFFFE0u};
    uint32_t k = alea() % 4;
    return k == 0 ? bornes[alea() % 13] : k == 1 ? alea() % 64 : alea();
}
static uint32_t reel(void) {
    static const uint32_t bornes[] = {0, 0x80000000u, 0x3F800000, 0xBF800000u, 0x7F800000, 0xFF800000u, 0x7FC00000, 1, 0x00400000, 0x4F000000, 0xCF000000u, 0x41200000};
    uint32_t k = alea() % 4;
    return k == 0 ? bornes[alea() % 12] : k == 1 ? alea() : (alea() & 0x807FFFFFu) | (100u + alea() % 60u) << 23;
}
/* Deux « pas un nombre » se valent : x86 garde celui de l'opérande de gauche. */
static int pareils(const float *a, const float *b, int doubles) {
    for (int i = 0; i < 16; i++) {
        if (!memcmp(a + i, b + i, 4) || (a[i] != a[i] && b[i] != b[i])) continue;
        uint32_t ha, hb; memcpy(&ha, a + (i & 14), 4); memcpy(&hb, b + (i & 14), 4);
        if (doubles && (ha & 0x7FF00000u) == 0x7FF00000u && (hb & 0x7FF00000u) == 0x7FF00000u) continue;
        return 0;
    }
    return 1;
}
int main(void) {
    static uint8_t avant[TAILLE], apres[TAILLE];
    int mal = 0;
    alea_ = 0x12345678u;
    for (unsigned i = 0; i < TAILLE; i++) avant[i] = (uint8_t)alea();
    for (unsigned k = 0; k < sizeof cas / sizeof *cas; k++)
        for (int essai = 0; essai < ''' + str(tirages) + '''; essai++) {
            SH4CPU a, b;
            memset(&a, 0, sizeof a);
            for (int i = 0; i < 16; i++) { a.r[i] = entier(); uint32_t x = reel(), y = reel(); memcpy(a.fr + i, &x, 4); memcpy(a.xf + i, &y, 4); }
            for (int i = 0; i < 8; i++) a.r_bank[i] = alea();
            if (alea() % 4 == 0) a.r[cas[k].op >> 8 & 15] = a.r[cas[k].op >> 4 & 15];
            a.sr = alea() & 0x700083F3u; a.gbr = entier(); a.vbr = alea(); a.ssr = alea(); a.spc = alea(); a.sgr = alea(); a.dbr = alea();
            a.mach = entier(); a.macl = entier(); a.pr = alea(); a.pc = alea(); a.fpul = alea() & 1 ? entier() : reel();
            a.fpscr = alea() & (FPSCR_DN | FPSCR_PR | FPSCR_SZ | FPSCR_FR | 3u);
            if (cas[k].op >> 12 != 0xF && cas[k].op >> 12 != 4) a.fpscr &= ~FPSCR_PR;
            if (essai & 1) a.sr &= ~SR_FD;
            a.ram = memoire; a.ram_size = sizeof memoire; b = a;
            uint32_t charges = alea(), effets0 = alea();
            memcpy(memoire, avant, sizeof memoire); effets = effets0; sh4_sp_loads = charges; sh4_reloc = 0;
            cas[k].f(&a);
            uint32_t effets1 = effets, charges1 = sh4_sp_loads;
            memcpy(apres, memoire, sizeof memoire); memcpy(memoire, avant, sizeof memoire);
            effets = effets0; sh4_sp_loads = charges;
            sh4_interprete_une(&b, cas[k].op, cas[k].pc, ''' + str(int(retard)) + ''');
            int doubles = (a.fpscr & FPSCR_PR) != 0, bien = pareils(a.fr, b.fr, doubles) && pareils(a.xf, b.xf, doubles);
            memcpy(b.fr, a.fr, sizeof a.fr); memcpy(b.xf, a.xf, sizeof a.xf);
            if (doubles || cas[k].op >> 12 == 0xF) { float fa, fb; memcpy(&fa, &a.fpul, 4); memcpy(&fb, &b.fpul, 4); if (fa != fa && fb != fb) b.fpul = a.fpul; }
            if (!bien || memcmp(&a, &b, sizeof a) || memcmp(apres, memoire, sizeof memoire) || effets != effets1 || sh4_sp_loads != charges1) {
                if (mal++ < 20) printf("%04X, tirage %d : resultat different\\n", cas[k].op, essai);
                break;
            }
        }
    printf("%d instructions comparees\\n", (int)(sizeof cas / sizeof *cas));
    return mal != 0;
}'''
        sortie = executer(self, source)
        return int(re.search(r'(\d+) instructions comparees', sortie)[1])

    def test_chaque_instruction_fait_ce_qu_ecrit_le_traducteur(self):
        self.assertGreater(self.comparer(echantillon(), 60), 5000)

    def test_dans_la_case_de_retard(self):
        # L'adresse et le mot « slot » ne comptent que pour les erreurs du flottant.
        self.assertGreater(self.comparer([o for o in echantillon() if o >> 12 in (4, 9, 0xC, 0xD, 0xF)], 8, retard=True), 1500)


class TropLoin(Exception):
    """Un branchement conditionnel ne porte pas jusque-là : programme suivant."""


class Programme:
    """Un petit programme SH-4 tiré au hasard, qui finit toujours."""
    LIBRES = (0, 1, 2, 3, 4, 5, 6, 7)

    def __init__(self, graine):
        self.h = random.Random(graine)
        self.mots = []

    def met(self, *mots): self.mots += mots
    def ici(self): return len(self.mots)

    def simple(self):
        """Une instruction sans saut, qui ne touche que r0-r7 et la zone de r9."""
        h, n, m = self.h, self.h.choice(self.LIBRES), self.h.choice(self.LIBRES)
        return h.choice((
            0x300C | n << 8 | m << 4, 0x7000 | n << 8 | h.randrange(256), 0xE000 | n << 8 | h.randrange(256),
            0x3008 | n << 8 | m << 4, 0x200A | n << 8 | m << 4, 0x2009 | n << 8 | m << 4, 0x6003 | n << 8 | m << 4,
            0x3006 | n << 8 | m << 4, 0x3003 | n << 8 | m << 4, 0x3000 | n << 8 | m << 4, 0x0029 | n << 8,
            0x400C | n << 8 | m << 4, 0x400D | n << 8 | m << 4, 0x300E | n << 8 | m << 4, 0x4024 | n << 8, 0x4005 | n << 8,
            0x0007 | n << 8 | m << 4, 0x001A | n << 8, 0x300D | n << 8 | m << 4, 0x000A | n << 8, 0x3004 | n << 8 | m << 4,
            0x5090 | n << 8 | h.randrange(16), 0x1900 | m << 4 | h.randrange(16), 0x8490 | h.randrange(16),
            0x8090 | h.randrange(16), 0x600B | n << 8 | m << 4, 0x6009 | n << 8 | m << 4, NOP))

    def branche(self, vers=None, formes=(0x8900, 0x8B00, 0x8D00, 0x8F00, 0xA000)):
        """Un branchement en avant (comblé plus tard) ou en arrière, et son délai."""
        op = self.h.choice(formes)
        i = self.ici()
        self.met(op)
        if op >= 0x8D00: self.met(self.simple())
        if vers is None: return i
        self.comble(i, vers)

    def comble(self, i, vers):
        ecart = vers - i - 2
        portee = 0x800 if self.mots[i] >> 12 in (0xA, 0xB) else 0x80
        if not -portee <= ecart < portee: raise TropLoin
        self.mots[i] |= ecart & (2 * portee - 1)

    def corps(self, profondeur, feuilles):
        h = self.h
        for _ in range(h.randrange(2, 6)):
            sorte = h.randrange(7)
            if sorte < 2 or profondeur > 2:
                self.met(*(self.simple() for _ in range(h.randrange(1, 4))))
            elif sorte == 2:                                   # si
                i = self.branche(formes=(0x8900, 0x8B00, 0x8D00, 0x8F00))
                self.corps(profondeur + 1, feuilles)
                self.comble(i, self.ici())
            elif sorte == 3:                                   # si / sinon
                i = self.branche(formes=(0x8900, 0x8B00, 0x8D00, 0x8F00))
                self.corps(profondeur + 1, feuilles)
                j = self.branche(formes=(0xA000,))
                self.comble(i, self.ici())
                self.corps(profondeur + 1, feuilles)
                self.comble(j, self.ici())
            elif sorte == 4 and profondeur == 0:               # boucle comptée par r10
                self.met(0xEA00 | h.randrange(1, 9))
                haut = self.ici()
                self.corps(2, feuilles)
                self.met(0x4A10)
                self.branche(haut, formes=(0x8B00, 0x8F00))
            elif sorte == 5 and feuilles:                      # appels : bsr, jsr, bsrf
                cible = h.choice(feuilles)
                choix = h.randrange(3)
                if choix == 0:
                    i = self.ici()
                    self.met(0xB000, self.simple())
                    self.comble(i, cible)
                elif choix == 1:
                    # mov.w écart,r0 ; add r11,r0 ; jsr @r0 ; … ; bra après l'écart ; nop
                    self.met(0x9004, 0x30BC, 0x400B, self.simple(), 0xA001, NOP, 2 * cible)
                else:
                    i = self.ici()                             # mov.w écart,r0 ; bra ; nop ; écart ; bsrf r0
                    self.met(0x9001, 0xA001, NOP, 0, 0x0003, self.simple())
                    self.mots[i + 3] = (2 * (cible - (i + 4) - 2)) & 0xFFFF
            else:
                self.met(self.simple())

    def construit(self):
        """Rend (mots, fonctions, entrées) ; la fonction d'entrée est la dernière."""
        debuts, feuilles = [], []
        for _ in range(self.h.randrange(1, 4)):
            debuts.append(self.ici())
            self.corps(1, [])
            self.met(RTS, self.simple())
            if self.ici() & 1: self.met(NOP)
            feuilles.append(debuts[-1])
        debuts.append(self.ici())
        # r8 et PR sur la pile ; r9 : zone de données ; r11 : début du programme.
        self.met(0x2F86, 0x4F22)
        self.corps(0, feuilles)
        self.met(0x4F26, RTS, 0x68F6)
        return self.mots, debuts


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class ProgrammesEntiers(unittest.TestCase):
    NOMBRE = 60

    def test_un_programme_interprete_finit_comme_sa_traduction(self):
        textes, tables, lancements = [], [], []
        appels = boucles = 0
        for graine in range(self.NOMBRE):
            try: mots, debuts = Programme(graine).construit()
            except TropLoin: continue
            donnees = guards.words(*mots, NOP, NOP)
            bornes = debuts + [len(mots)]
            fonctions = {B + 2 * a: {'end': B + 2 * b} for a, b in zip(bornes, bornes[1:])}
            with patch.multiple(sr, SP_LOADS=True, IRQ_ON_SR=True):
                p = guards.program(donnees, f'p{graine}', fonctions, guarded=True, heavy=True, relocatable=True)
            textes.append('\n'.join(f'void p{graine}_func_{a:08X}(SH4CPU *);' for a in fonctions) + '\n' + '\n'.join(p['sources']))
            tables.append(f'static const uint8_t d{graine}[] = {{{",".join(map(str, donnees))}}};\n'
                          f'static const Entree e{graine}[] = {{' + ','.join(f'{{0x{a:08X}u, p{graine}_func_{a:08X}}}' for a in fonctions) + '};')
            lancements.append(f'    if (essai({graine}, d{graine}, sizeof d{graine}, e{graine}, {len(fonctions)}, 0x{B + 2 * debuts[-1]:08X}u)) return 1;')
            appels += sum(m & 0xF0FF in (0x400B, 0x0003) or m >> 12 == 0xB for m in mots)
            boucles += mots.count(0x4A10)
        self.assertGreater(appels, 40); self.assertGreater(boucles, 15)
        source = BANC + CONTEXTES + '''
typedef struct { uint32_t adresse; void (*f)(SH4CPU *); } Entree;
static const Entree *table; static int entrees, natifs, suites; static uint32_t perdue;
static void fait(SH4CPU *c) { (void)c; abort(); }
static void (*trouve(SH4CPU *c))(SH4CPU *) {
    for (int i = 0; i < entrees; i++) if (table[i].adresse == c->pc) { natifs++; return table[i].f; }
    suites++; perdue = c->pc;
    return sh4_interprete;
}
void sh4_call_indirect(SH4CPU *c) { trouve(c)(c); }
void (*phantom_checked_native_tail(SH4CPU *c))(SH4CPU *) { return trouve(c); }
''' + '\n'.join(textes) + '\n' + '\n'.join(tables) + '''
static int essai(int graine, const uint8_t *code, size_t taille, const Entree *t, int n, uint32_t entree) {
    static uint8_t resultat[TAILLE];
    alea_ = 0x9E3779B9u * (uint32_t)(graine + 1);
    for (int tirage = 0; tirage < 6; tirage++) {
        SH4CPU depart; memset(&depart, 0, sizeof depart);
        for (int i = 0; i < 8; i++) depart.r[i] = alea() & 1 ? alea() : alea() % 9;
        depart.r[8] = alea(); depart.r[9] = 0x8C014000u; depart.r[11] = 0x8C010000u; depart.r[15] = 0x8C01F000u;
        depart.sr = SR_MD | (alea() & 1); depart.pr = 0x8C01FF00u; depart.ram = memoire; depart.ram_size = sizeof memoire;
        uint32_t remplir = alea();
        SH4CPU fin[3]; uint32_t vus[3];
        /* 0 : tout traduit ; 1 : tout interprété ; 2 : l'entrée seule interprétée. */
        for (int mode = 0; mode < 3; mode++) {
            uint32_t garde = alea_; alea_ = remplir | 1;
            for (unsigned i = 0; i < TAILLE; i++) memoire[i] = (uint8_t)alea();
            alea_ = garde;
            memcpy(memoire + 0x10000, code, taille);
            SH4CPU c = depart;
            c.pc = entree; effets = 0; sh4_sp_loads = 0;
            table = t; entrees = mode == 0 ? n : mode == 1 ? 0 : n - 1;
            natifs = suites = 0; perdue = 0;
            sh4_call_indirect(&c);
            if (mode == 0 && suites) { printf("programme %d : %08X n'est pas traduite\\n", graine, perdue); return 1; }
            if (mode == 1 && natifs) return 1;
            if (c.r[15] != depart.r[15] || c.r[8] != depart.r[8] || c.pr != depart.pr) {
                printf("programme %d, mode %d : pile ou registres non rendus\\n", graine, mode); return 1; }
            fin[mode] = c; vus[mode] = effets;      /* chaque retour et son adresse */
            if (!mode) memcpy(resultat, memoire, sizeof memoire);
            else if (memcmp(resultat, memoire, sizeof memoire)) { printf("programme %d, mode %d : memoire differente\\n", graine, mode); return 1; }
        }
        for (int mode = 1; mode < 3; mode++) {
            fin[mode].pc = fin[0].pc;      /* le code traduit ne tient pas PC a jour entre deux appels directs */
            if (memcmp(&fin[0], &fin[mode], sizeof depart) || vus[0] != vus[mode] || sh4_unresolved_count) {
                printf("programme %d, tirage %d, mode %d : registres differents\\n", graine, tirage, mode);
                for (int i = 0; i < 16; i++) if (fin[0].r[i] != fin[mode].r[i]) printf("  r%d %08X / %08X\\n", i, fin[0].r[i], fin[mode].r[i]);
                return 1;
            }
        }
    }
    return 0;
}
int main(void) {
    sh4_interprete_forme(0);
''' + '\n'.join(lancements) + '\n    return 0;\n}'
        executer(self, source)


# Un banc où tout est interprété, sauf les adresses de `connues`.
SEUL = BANC + CONTEXTES + r'''
static void (*connues[4])(SH4CPU *); static uint32_t adresses[4];
static unsigned rendus, profondeur, profondeur_max;
static void rendu(SH4CPU *c) { (void)c; rendus++; }
static void deplace(SH4CPU *c) { (void)c; pages[0] = 0x0C005000u; }
static void (*trouve(SH4CPU *c))(SH4CPU *) {
    for (int i = 0; i < 4; i++) if (connues[i] && adresses[i] == c->pc) return connues[i];
    return c->pc == 0 ? rendu : sh4_interprete;
}
void sh4_call_indirect(SH4CPU *c) { if (++profondeur > profondeur_max) profondeur_max = profondeur; trouve(c)(c); profondeur--; }
void (*phantom_checked_native_tail(SH4CPU *c))(SH4CPU *) { return trouve(c); }
static void pose(uint32_t adresse, int n, const uint16_t *mots) { memcpy(ou(adresse, 2), mots, 2u * (unsigned)n); }
#define POSE(a, ...) do { static const uint16_t m_[] = {__VA_ARGS__}; pose(a, sizeof m_ / 2, m_); } while (0)
static SH4CPU neuf(uint32_t pc) {
    SH4CPU c; memset(&c, 0, sizeof c); c.ram = memoire; c.ram_size = sizeof memoire;
    c.sr = SR_MD; c.pc = pc; c.pr = 0x8C00FF00u; c.r[15] = 0x8C00F000u; return c; }
int main(void) {
    sh4_interprete_forme(0);               /* la table, que le choix prépare dans un jeu */
'''


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class Deroulement(unittest.TestCase):
    def lance(self, corps, **k):
        return executer(self, SEUL + corps + '\n    return 0;\n}', **k)

    def test_un_rts_lit_pr_avant_son_delai(self):
        # rts ; lds r1,pr : le retour va à l'ancien PR.
        self.lance('''
    POSE(0x8C001000u, 0x000B, 0x412A);
    SH4CPU c = neuf(0x8C001000u); c.r[1] = 0x1234u; sh4_interprete(&c);
    CHECK(c.pc == 0x8C00FF00u && c.pr == 0x1234u);''')

    def test_un_saut_lit_sa_cible_avant_son_delai(self):
        # jmp @r1 ; mov #0,r1, puis la même chose par jsr, braf et bsrf.
        self.lance('''
    POSE(0x8C002000u, 0x000B, 0x7201);                       /* r2 += 1 */
    POSE(0x8C001000u, 0x412B, 0xE100);
    POSE(0x8C001100u, 0x4F22, 0x410B, 0xE100, 0x7210, 0x4F26, 0x000B, 0x0009);
    POSE(0x8C001200u, 0x0123, 0xE100);
    POSE(0x8C001300u, 0x4F22, 0x0103, 0xE100, 0x7210, 0x4F26, 0x000B, 0x0009);
    SH4CPU c = neuf(0x8C001000u); c.r[1] = 0x8C002000u; sh4_interprete(&c); CHECK(c.r[2] == 1u && !c.r[1]);
    c = neuf(0x8C001100u); c.r[1] = 0x8C002000u; sh4_interprete(&c); CHECK(c.r[2] == 0x11u && c.pc == 0x8C00FF00u);
    c = neuf(0x8C001200u); c.r[1] = 0x8C002000u - 0x8C001204u; sh4_interprete(&c); CHECK(c.r[2] == 1u);
    c = neuf(0x8C001300u); c.r[1] = 0x8C002000u - 0x8C001306u; sh4_interprete(&c); CHECK(c.r[2] == 0x11u && c.pc == 0x8C00FF00u);''')

    def test_une_branche_lit_t_avant_son_delai(self):
        # bt/s et bf/s avec sett / clrt dans leur délai.
        self.lance('''
    POSE(0x8C001000u, 0x8D01, 0x0008, 0x7201, 0x000B, 0x0009);     /* bt/s +1 ; clrt */
    POSE(0x8C001100u, 0x8F01, 0x0018, 0x7201, 0x000B, 0x0009);     /* bf/s +1 ; sett */
    for (int t = 0; t < 2; t++) {
        SH4CPU c = neuf(0x8C001000u); c.sr |= (uint32_t)t; sh4_interprete(&c); CHECK(c.r[2] == (t ? 0u : 1u) && !(c.sr & 1));
        c = neuf(0x8C001100u); c.sr |= (uint32_t)t; sh4_interprete(&c); CHECK(c.r[2] == (t ? 1u : 0u) && (c.sr & 1));
    }''')

    def test_rte_reprend_spc_et_ssr(self):
        # rte ; stc sr,r3 : le délai voit déjà le SR remis.
        self.lance('''
    POSE(0x8C001000u, 0x002B, 0x0302);
    SH4CPU c = neuf(0x8C001000u); c.spc = 0x8C004444u; c.ssr = SR_MD | 0xF1u; effets = 0; sh4_interprete(&c);
    CHECK(c.pc == 0x8C004444u && c.sr == (SR_MD | 0xF1u) && c.r[3] == c.sr);
    uint32_t vus = effets; effets = 0; effet(4, SR_MD ^ (SR_MD | 0xF1u) * 3u); effet(7, 0x8C004444u); CHECK(vus == effets);
    /* Les banques de registres changent avant le délai. */
    POSE(0x8C001100u, 0x002B, 0x0183);                       /* rte ; pref @r1 */
    c = neuf(0x8C001100u); c.spc = 0x8C004444u; c.ssr = SR_MD | 0xF1u; c.r[1] = 0xE0000020u; effets = 0; sh4_interprete(&c);
    vus = effets; effets = 0; effet(4, SR_MD ^ (SR_MD | 0xF1u) * 3u); effet(1, 0xE0000020u); effet(7, 0x8C004444u); CHECK(vus == effets);''')

    def test_bsr_vers_la_suite_lit_seulement_son_adresse(self):
        self.lance('''
    POSE(0x8C001000u, 0xB000, 0x7201, 0x032A, 0x402A, 0x000B, 0x0009);   /* bsr +0 ; … ; sts pr,r3 ; lds r0,pr */
    SH4CPU c = neuf(0x8C001000u); c.r[0] = c.pr; sh4_interprete(&c);
    CHECK(c.r[2] == 1u && c.r[3] == 0x8C001004u && !profondeur_max && c.pc == 0x8C00FF00u);''')

    def test_une_longue_boucle_de_sauts_n_empile_rien(self):
        # Deux routines qui se renvoient la main par jmp, 2 millions de fois.
        self.lance('''
    POSE(0x8C001000u, 0x4110, 0x8901, 0x432B, 0x7201, 0x000B, 0x0009);
    POSE(0x8C001100u, 0x442B, 0x7501);
    SH4CPU c = neuf(0x8C001000u); c.r[1] = 2000000u; c.r[3] = 0x8C001100u; c.r[4] = 0x8C001000u;
    sh4_interprete(&c); CHECK(c.r[2] == 1999999u && c.r[5] == 1999999u);''')

    def test_le_code_traduit_reprend_la_main(self):
        # jsr vers une fonction traduite, puis saut final vers elle.
        self.lance('''
    POSE(0x8C001000u, 0x4F22, 0x410B, 0x0009, 0x4F26, 0x412B, 0x0009);
    adresses[0] = 0x8C002000u; connues[0] = rendu;
    SH4CPU c = neuf(0x8C001000u); c.r[1] = 0x8C002000u; sh4_interprete(&c);
    CHECK(rendus == 2u && c.r[15] == 0x8C00F000u && c.pr == 0x8C00FF00u && c.pc == 0x8C002000u);''')

    def test_un_mot_qui_n_est_pas_une_instruction_est_signale(self):
        # mov #5,r2 puis 0x0000 : signalé comme un appel inconnu, et rendu.
        sortie = self.lance('''
    POSE(0x8C001000u, 0xE205, 0x0000);
    POSE(0x8C001100u, 0x000B, 0x0009);
    SH4CPU c = neuf(0x8C001000u); sh4_interprete(&c); CHECK(c.r[2] == 5u && sh4_unresolved_count == 1u);
    c = neuf(0x8D000000u); sh4_interprete(&c); CHECK(sh4_unresolved_count == 2u);''')
        self.assertIn('[DISPATCH] unresolved call to 0x8C001000', sortie)
        self.lance('''
    POSE(0x8C001000u, 0x0000);
    SH4CPU c = neuf(0x8C001000u); sh4_interprete(&c);''', env={'DCRECOMP_TEST_STOP_ON_UNRESOLVED': '1'}, attendu=1)

    def test_le_retour_chez_une_autre_tache(self):
        # mov.l @r1,r15 ; mov.l @r15+,r0 ; jmp @r0 ; lds.l @r15+,pr (Sonic Adventure).
        self.lance('''
    POSE(0x8C001000u, 0x6F12, 0x60F6, 0x402B, 0x4F26);
    POSE(0x8C001100u, 0x6FE3, 0x60F6, 0x402B, 0x4F26);       /* pile déplacée, pas chargée de la mémoire */
    POSE(0x8C001200u, 0x6F12, 0x60F6, 0x402B, 0x4F26);
    POSE(0x8C002000u, 0x7201, 0x000B, 0x0009);
    POSE(0x8C003000u, 0x3100, 0x8C00); POSE(0x8C003100u, 0x2000, 0x8C00, 0x5678, 0x8C00);
    rend_tache = 1;
    SH4CPU c = neuf(0x8C001000u); c.r[1] = 0x8C003000u; sh4_interprete(&c);
    CHECK(sauts_de_tache == 1 && c.pc == 0x8C002000u && c.pr == 0x8C005678u && !c.r[2] && c.r[15] == 0x8C003108u);
    c = neuf(0x8C001100u); c.r[14] = 0x8C003100u; c.pr = 0; sh4_interprete(&c); CHECK(sauts_de_tache == 1 && c.r[2] == 1u);
    c = neuf(0x8C001202u); c.r[15] = 0x8C003100u; sh4_interprete(&c); CHECK(sauts_de_tache == 1);      /* rien avant l'entrée */
    rend_tache = 0;                                          /* même pile : un saut ordinaire */
    c = neuf(0x8C001000u); c.r[1] = 0x8C003000u; sh4_interprete(&c); CHECK(sauts_de_tache == 2 && c.r[2] == 1u);''')

    def test_un_appel_a_setjmp_est_un_point_de_reprise(self):
        # La routine range r15 et PR par r4 et rend 0 ; une autre, qui ne range pas PR, n'en est pas une.
        self.lance('''
    POSE(0x8C002000u, 0x1480, 0x14F1, 0x032A, 0x1432, 0x000B, 0xE000);
    POSE(0x8C002100u, 0x1480, 0x14F1, 0x000B, 0xE000);
    POSE(0x8C001000u, 0x4F22, 0x410B, 0x0009, 0x7201, 0x4F26, 0x000B, 0x0009);
    SH4CPU c = neuf(0x8C001000u); c.r[1] = 0x8C002000u; c.r[4] = 0x8C004000u; sh4_interprete(&c);
    CHECK(c.r[2] == 1u && points == 1 && !portees && c.pc == 0x8C00FF00u && c.r[15] == 0x8C00F000u);
    c = neuf(0x8C001000u); c.r[1] = 0x8C002100u; c.r[4] = 0x8C004000u; sh4_interprete(&c); CHECK(c.r[2] == 1u && points == 1);
    /* Le longjmp du jeu revient ici : l'appel est sauté, la suite s'exécute. */
    reprise = 1;
    c = neuf(0x8C001000u); c.r[1] = 0x8C002000u; c.r[4] = 0x8C004000u; memoire[0x4008] = 0x55; sh4_interprete(&c);
    CHECK(c.r[2] == 1u && points == 2 && memoire[0x4008] == 0x55);''')


SEUL = SEUL.replace('int phantom_ctx_save(void *ctx) { (void)ctx; return 0; }',
                    'static int points, reprise;\nint phantom_ctx_save(void *ctx) { (void)ctx; points++; return reprise; }')


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class PagesVirtuelles(unittest.TestCase):
    """Windows CE : le code se lit page par page, là où la MMU le place."""
    def lance(self, corps):
        return executer(self, SEUL + corps + '\n    return 0;\n}')

    def test_une_fonction_a_cheval_sur_deux_pages_eloignees(self):
        # La première page finit par mov #5,r2 ; la suivante est ailleurs en mémoire.
        self.lance('''
    pages[0] = 0x0C004000u; pages[1] = 0x0C001000u;
    POSE(0x8C0043FEu, 0xE205); POSE(0x8C004400u, 0xE277);          /* ce qui suit en mémoire n'est pas la suite */
    POSE(0x8C001000u, 0x7201, 0x000B, 0x0009);
    SH4CPU c = neuf(0x004003FEu); c.mmucr = 1; sh4_interprete(&c); CHECK(c.r[2] == 6u && c.pc == 0x8C00FF00u);
    c = neuf(0x00400BFEu); c.mmucr = 1; sh4_interprete(&c); CHECK(sh4_unresolved_count == 1u);      /* page absente */''')

    def test_la_page_est_relue_apres_un_appel_et_apres_ldtlb(self):
        self.lance('''
    pages[0] = 0x0C004000u;
    POSE(0x8C004000u, 0x4F22, 0x410B, 0x0009, 0xE205, 0x4F26, 0x000B, 0x0009);
    POSE(0x8C005000u, 0x4F22, 0x410B, 0x0009, 0xE206, 0x4F26, 0x000B, 0x0009);
    adresses[0] = 0x8C002000u; connues[0] = deplace;
    SH4CPU c = neuf(0x00400000u); c.mmucr = 1; c.r[1] = 0x8C002000u; sh4_interprete(&c); CHECK(c.r[2] == 6u);
    pages[0] = 0x0C006000u; vers_ldtlb = 0x0C007000u;
    POSE(0x8C006000u, 0x0038, 0xE207, 0x000B, 0x0009);
    POSE(0x8C007000u, 0x0038, 0xE208, 0x000B, 0x0009);
    c = neuf(0x00400000u); c.mmucr = 1; sh4_interprete(&c); CHECK(c.r[2] == 8u);''')


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class Choix(unittest.TestCase):
    def lance(self, corps, **k):
        return executer(self, SEUL + corps + '\n    return 0;\n}', **k)

    PREPARE = '''
    POSE(0x8C001000u, 0x7201, 0x000B, 0x0009, 0x0000);
    POSE(0x8C001100u, 0x7201, 0x0000, 0x000B, 0x0009);
    SH4CPU c = neuf(0x8C001000u); c.ram = memoire - 0; c.ram_size = sizeof memoire;
'''

    def test_du_code_est_interprete_et_note_pour_la_suite(self):
        sortie = self.lance(self.PREPARE + '''
    CHECK(sh4_interprete_choix(&c, 0x8C001000u, 0) == sh4_interprete && appris == 1u && !remplaces);
    CHECK(sh4_interprete_choix(&c, 0x8C001000u, 1) == sh4_interprete && appris == 1u && remplaces == 1u);''')
        self.assertEqual(sortie.count('[INTERPRETE] 0x8C001000'), 1)

    def test_un_appel_dans_le_vide_reste_un_appel_inconnu(self):
        self.lance(self.PREPARE + '''
    memset(memoire + 0x2000, 0, 256);
    CHECK(!sh4_interprete_choix(&c, 0x8C001100u, 0));        /* un mot inconnu avant la fin */
    CHECK(!sh4_interprete_choix(&c, 0x8C002000u, 0));        /* des zéros */
    CHECK(!sh4_interprete_choix(&c, 0xFFFFFFFFu, 0));        /* adresse sans traduction */
    CHECK(!sh4_interprete_choix(&c, 0x80000000u, 0));        /* la ROM */
    CHECK(!sh4_interprete_choix(&c, 0x8C000000u + sizeof memoire - 16u, 0));
    POSE(0x8C000000u + sizeof memoire - 16u, 0x000B, 0x0009);
    CHECK(!sh4_interprete_choix(&c, 0x8C000000u + sizeof memoire - 16u, 0));      /* 32 octets de preuve */
    for (int i = 0; i < 40; i++) POSE(0x8C001300u + 2u * (unsigned)i, 0x6363);
    c.pc = 0x8C001301u; CHECK(!sh4_interprete_choix(&c, 0x8C001301u, 0));
    c.pc = 0x8C001300u; CHECK(sh4_interprete_choix(&c, 0x8C001300u, 0) && appris == 1u); appris = 0;
    CHECK(!appris && !remplaces);''')

    def test_aucune_instruction_sous_windows_ce(self):
        """Le noyau du jeu reçoit l'exception ; rien n'est appris, rien ne reste en suspens."""
        self.lance(self.PREPARE + '''
    c.pc = 0x8C002000u; noyau_ce = 1; prend_exception = 1;
    void (*f)(SH4CPU *) = sh4_interprete_choix(&c, 0x8C002000u, 0);
    CHECK(f && f != sh4_interprete && !appris);
    f(&c); CHECK(exceptions == 1 && c.pc == c.pr && !appris && !sh4_unresolved_count);
    /* Le noyau ne peut pas la prendre : appel signalé et appris, comme avant. */
    c.pc = 0x8C002000u; prend_exception = 0; f(&c);
    CHECK(exceptions == 1 && appris == 1u && sh4_unresolved_count == 1u);
    /* Du code qui ne commence pas par là, ou un autre jeu : pas d'exception. */
    CHECK(!sh4_interprete_choix(&c, 0x8C001100u, 0)); noyau_ce = 0;
    CHECK(!sh4_interprete_choix(&c, 0x8C002000u, 0));''')

    def test_l_interrupteur_rend_l_ancien_comportement(self):
        self.lance(self.PREPARE + 'CHECK(!sh4_interprete_choix(&c, 0x8C001000u, 0) && !appris);',
                   env={'PHANTOM_DC_INTERPRETE': '0'})


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class Repartiteur(unittest.TestCase):
    """Le vrai répartiteur généré, avec l'interpréteur lié ou non."""
    def programme(self):
        # 0 : appelle r1 (inconnu, 0x100 plus loin), puis r2 += 1 ; 0x20 : traduite.
        mots = [0x4F22, 0x410B, NOP, 0x7201, 0x4F26, RTS, NOP] + [NOP] * 9 + [0x7210, RTS, NOP, NOP]
        return guards.program(guards.words(*mots), 'boot', {B: {'end': B + 0x20}, B + 0x20: {'end': B + 0x28}},
                              mids={B: [B + 6]}, guarded=True, heavy=True, relocatable=True)

    FAUX = r'''
static unsigned choisis, interpretes;static int refuse;static uint32_t cle;static int change;
static void faux_interprete(SH4CPU*c){interpretes++;c->r[3]=sh4_reloc;c->pc=c->pr;sh4_rts_completed(c);}
void (*sh4_interprete_choix(SH4CPU*c,uint32_t l,int r))(SH4CPU*){(void)c;choisis++;cle=l;change=r;return refuse?0:faux_interprete;}
'''

    def lance(self, corps, *, avec=True):
        banc = guards.CompleteNativeGuards('runTest')
        banc.setUp()
        try:
            p = self.programme()
            banc.native([], '    memcpy(live,data_0,sizeof data_0);c.pc=0x8c010000u;c.pr=0x8c0100f0u;c.sr=SR_MD;'
                            'c.r[15]=0x8c03ff00u;c.r[1]=0x8c010200u;\n' + corps,
                        original=p, extra_sources=banc.dispatcher(p) + (self.FAUX if avec else ''))
        finally:
            banc.doCleanups()

    def test_l_appel_inconnu_lui_est_confie(self):
        self.lance('''
    sh4_reloc=0x40u;sh4_call_indirect(&c);
    CHECK(choisis==1u&&interpretes==1u&&cle==0x8c010200u&&!change&&!unresolved_calls&&!sh4_unresolved_count);
    CHECK(c.r[2]==1u&&!c.r[3]&&sh4_reloc==0x40u);''')

    def test_par_un_saut_final_aussi(self):
        self.lance('''
    c.pc=0x8c010200u;void(*f)(SH4CPU*)=phantom_checked_native_tail(&c);
    CHECK(f==faux_interprete&&choisis==1u&&!unresolved_calls);
    c.pc=0x8c010020u;CHECK(phantom_checked_native_tail(&c)!=faux_interprete&&choisis==1u);''')

    def test_un_programme_remplace_est_dit_remplace(self):
        self.lance('''
    live[0x20]^=1;c.r[1]=0x8c010020u;sh4_call_indirect(&c);
    CHECK(choisis==1u&&change==1&&cle==0x8c010020u&&c.r[2]==1u&&!replaced_calls);''')

    def test_s_il_refuse_l_appel_reste_inconnu(self):
        self.lance('refuse=1;sh4_call_indirect(&c);CHECK(choisis==1u&&!interpretes&&unresolved_calls==1u&&sh4_unresolved_count==1u&&c.r[2]==1u);')

    def test_sans_lui_rien_ne_change(self):
        self.lance('sh4_call_indirect(&c);CHECK(unresolved_calls==1u&&c.r[2]==1u);', avec=False)

    def test_une_table_inattendue_arrete_la_construction(self):
        with self.assertRaises(RuntimeError): learning._interprete('#include "recompiler/sh4_guard_memo.h"\n')
        deja = 'sh4_interprete_choix'
        self.assertEqual(learning._interprete(deja), deja)


if __name__ == '__main__':
    unittest.main()
