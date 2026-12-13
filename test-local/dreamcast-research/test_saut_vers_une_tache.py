"""Un saut vers l'adresse dépilée d'une autre pile rend la main à une autre tâche.

Sonic Adventure (13/12/2026) : sa bibliothèque de tâches (0x8C099990) empile
l'adresse de reprise, charge la pile de la tâche suivante et finit par
mov.l @r15+,r0 ; jmp @r0 ; lds.l @r15+,pr. Le répartiteur y voyait un saut
ordinaire et exécutait la tâche suivante sur la fibre de la précédente : le
lanceur changeait de fibre à chaque tour et la table des points de reprise
finissait pleine.

Trois niveaux : la reconnaissance par le traducteur, le vrai répartiteur
généré, et le vrai threads.c avec de vraies fibres. Aucun jeu n'est lancé."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_complete_guards as guards
import test_retours_par_saut as sauts

HERE = Path(__file__).resolve().parent
THREADS = Path(os.environ.get('PHANTOM_TEST_THREADS') or HERE / 'pal-prototype/threads.c')
INCLUDE = Path(os.environ.get('PHANTOM_TEST_INCLUDE') or HERE / 'dcrecomp/include')
B = guards.BASE
NOP = 9
# Fin de 0x8C099990, telle quelle : r15 = @(16,r1), fr12..fr15, r4, r8..r14, macl, mach, gbr, r0.
SONIC = [0x5F14, 0xFCF9, 0xFDF9, 0xFEF9, 0xFFF9, 0x64F6, 0x68F6, 0x69F6, 0x6AF6, 0x6BF6, 0x6CF6, 0x6DF6, 0x6EF6,
         0x4F16, 0x4F06, 0x4F17, 0x60F6, 0x402B, 0x4F26]


class Reconnaissance(unittest.TestCase):
    def reconnu(self, mots, *, sp_loads=True, debut=0):
        c = guards.sr.SH4Recompiler(guards.words(*mots, NOP, NOP), B)
        place = next(i for i in reversed(range(len(mots))) if mots[i] & 0xF0FF in (0x402B, 0x400B))
        with patch.object(guards.sr, 'SP_LOADS', sp_loads):
            return c._popped_jump(B + 2 * debut, 2 * place, mots[place])

    def test_la_routine_de_sonic(self):
        self.assertTrue(self.reconnu(SONIC))
        self.assertFalse(self.reconnu(SONIC, sp_loads=False))

    def test_les_autres_lectures_de_la_pile(self):
        for charge in (0x6F12, 0x6F16, 0x0F1E, 0x5F10, 0x5F8C):
            self.assertTrue(self.reconnu([charge, 0x63F6, 0x7F04, NOP, 0x432B, 0x4F26]), hex(charge))

    def test_ce_qui_n_est_pas_ce_retour(self):
        cas = dict(sans_pile_chargee=[NOP, 0x60F6, 0x402B, 0x4F26],
                   pile_deplacee=[0x6FE3, 0x60F6, 0x402B, 0x4F26],
                   pile_constante=[0xDF02, 0x60F6, 0x402B, 0x4F26],
                   pile_lue_sur_elle_meme=[0x6FF6, 0x60F6, 0x402B, 0x4F26],
                   pile_lue_sur_elle_meme_plus_loin=[0x5FF4, 0x60F6, 0x402B, 0x4F26],
                   adresse_constante=[0x5F14, 0x4F26, 0xD002, 0x402B, NOP],
                   adresse_d_un_autre_registre=[0x5F14, 0x61F6, 0x402B, 0x4F26],
                   adresse_changee_ensuite=[0x5F14, 0x60F6, 0x6043, 0x402B, 0x4F26],
                   adresse_lue_avant=[0x60F6, 0x5F14, 0x402B, 0x4F26],
                   un_branchement_entre=[0x5F14, 0x8900, 0x60F6, 0x402B, 0x4F26],
                   un_appel=[0x5F14, 0x60F6, 0x400B, 0x4F26])
        for nom, mots in cas.items():
            with self.subTest(nom):
                self.assertFalse(self.reconnu(mots))

    def test_rien_avant_le_debut_de_la_fonction(self):
        self.assertFalse(self.reconnu(SONIC, debut=1))


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class Repartiteur(unittest.TestCase):
    executer = sauts.RetoursParSaut.executer
    # Appelant 0 ; routine 0x20 ; 0x40 : ce que ferait l'autre tâche (r2 += 16).
    APPELANT = [0x4F22, sauts.bsr(2, 0x20), NOP, 0x7201, 0x4F26, 0x000B, NOP]
    PREPARER = sauts.DEPART + r'''
    #define MOT(a,v) sh4_write32(&c,(a),(v))
    c.r[1]=0x8c020000u;
'''

    def programme(self, routine, *, traversee=False):
        with patch.object(guards.sr, 'SP_LOADS', True):
            if not traversee:
                return sauts.programme({0: self.APPELANT, 0x20: routine, 0x40: [0x7210, 0x000B, NOP]}, mids=(0x06,))
            # La case de retard du saut commence une autre fonction.
            fin = 0x20 + 2 * len(routine) - 2
            return sauts.programme({0: self.APPELANT, 0x20: routine[:-1], fin: [routine[-1], 0x000B, NOP],
                                    0x40: [0x7210, 0x000B, NOP]}, mids=(0x06,))

    def test_le_saut_rend_la_main_avec_pc_et_pr_de_l_autre_tache(self):
        for traversee in (False, True):
            with self.subTest(traversee=traversee):
                self.executer(self.programme([0x5F14, 0x68F6, 0x60F6, 0x402B, 0x4F26], traversee=traversee), self.PREPARER + r'''
    MOT(0x8c020010u,0x8c028000u);MOT(0x8c028000u,0x11223344u);MOT(0x8c028004u,0x8c010040u);MOT(0x8c028008u,0x8c0100f4u);
    c.pc=0x8c010020u;sh4_call_indirect(&c);
    CHECK(stack_switches==1u&&sh4_jump_switched==1&&c.r[2]==0u&&!unresolved_calls);
    CHECK(c.pc==0x8c010040u&&c.pr==0x8c0100f4u&&c.r[15]==0x8c02800cu&&c.r[8]==0x11223344u);
''')

    def test_reprendre_sa_propre_pile_est_un_retour_ordinaire(self):
        self.executer(self.programme([0x5F14, 0x68F6, 0x60F6, 0x402B, 0x4F26]), self.PREPARER + r'''
    /* L'appelant a déjà empilé PR : la routine est appelée avec r15 = 0x8c03fefc. */
    MOT(0x8c020010u,0x8c03fef0u);MOT(0x8c03fef0u,0x87654321u);MOT(0x8c03fef4u,0x8c010006u);MOT(0x8c03fef8u,0x8c010006u);
    sh4_call_indirect(&c);CHECK(c.r[2]==1u&&!unresolved_calls&&!sh4_jump_switched);
''' + sauts.FIN)

    def test_une_fin_de_routine_sur_la_meme_pile_saute_comme_avant(self):
        self.executer(self.programme([0x5F14, 0x68F6, 0x60F6, 0x402B, 0x4F26]), self.PREPARER + r'''
    MOT(0x8c020010u,0x8c03fef0u);MOT(0x8c03fef0u,0x87654321u);MOT(0x8c03fef4u,0x8c010040u);MOT(0x8c03fef8u,0x8c010006u);
    sh4_call_indirect(&c);CHECK(c.r[2]==17u&&!unresolved_calls&&!sh4_jump_switched);
''' + sauts.FIN)

    def test_une_adresse_hors_du_jeu_reste_un_saut(self):
        for adresse in ('0x8c010041u', '0xa0000040u', '0x8d000040u'):
            self.executer(self.programme([0x5F14, 0x68F6, 0x60F6, 0x402B, 0x4F26]), self.PREPARER + r'''
    MOT(0x8c020010u,0x8c028000u);MOT(0x8c028004u,''' + adresse + r''');MOT(0x8c028008u,0x8c0100f4u);
    c.pc=0x8c010020u;sh4_call_indirect(&c);CHECK(!sh4_jump_switched);
''')

    def test_windows_ce_et_l_interrupteur_gardent_le_saut(self):
        for reglage in ('sh4_return_follow=0;', '_putenv("PHANTOM_CALL_FRAMES_DISABLE=1");'):
            self.executer(self.programme([0x5F14, 0x68F6, 0x60F6, 0x402B, 0x4F26]), self.PREPARER + reglage + r'''
    MOT(0x8c020010u,0x8c028000u);MOT(0x8c028004u,0x8c010040u);MOT(0x8c028008u,0x8c0100f4u);
    c.pc=0x8c010020u;sh4_call_indirect(&c);CHECK(!sh4_jump_switched&&c.r[2]>=16u);
''')


FIXTURE = r'''
uint32_t sh4_sp_loads, sh4_rte_count, sh4_rte_pc, sh4_rte_sp;
int sh4_ended_by_rte(const SH4CPU *cpu, uint32_t avant) { (void)cpu; (void)avant; return 0; }
void (*sh4_on_exception)(SH4CPU *cpu);
void (*sh4_native_unwind_hook)(uintptr_t frame);
int sh4_irq_depth(void) { return 0; }
void sh4_set_irq_depth(int value) { (void)value; }
uint32_t sh4_irq_vectors(void) { return 0; }
void sh4_set_irq_vectors(uint32_t mask) { (void)mask; }
int sh4_api_return_pending(void) { return 0; }
int sh4_wince_threads(void) { return 0; }
void dcrecomp_dump_calltrace(int count) { (void)count; }

enum { LANCEUR = 0x8C00BF4Cu, PILE = 0x8C8275D4u, ENTREE = 0x8CB800B8u, FIN_DE_TACHE = 0x8C0999ECu,
       CHEZ_LANCEUR = 0x8C04E730u, CHEZ_TACHE = 0x8CB801F0u };
static SH4CPU cpu;
static const char *cas;
static int est(const char *c) { return !strcmp(cas, c); }
static int departs;
/* La bibliothèque du jeu : ranger la tâche, charger l'autre pile, sauter. */
static void saut(uint32_t sp0, uint32_t ret, uint32_t pc, uint32_t sp, uint32_t pr) {
    cpu.r[15] = sp; cpu.pc = pc; cpu.pr = pr; cpu.spc = est("interruption") || est("seconde-interruption") ? pc : 0;
    sh4_jump_switched = 1;
    phantom_stack_switched(&cpu, sp0, ret, 1);
}
static void fin(const char *quoi) {
    int vivantes = 0; for (int i = 0; i < g_count; i++) vivantes += g_threads[i].alive;
    printf("%s departs=%d fibres=%d vivantes=%d saut=%d\n", quoi, departs, g_count, vivantes, sh4_jump_switched);
    fflush(stdout); exit(0);
}
void sh4_call_indirect(SH4CPU *c) {
    departs++;
    if (departs == 1) {
        if (c->pc != ENTREE || c->pr != FIN_DE_TACHE || c->r[15] != PILE) fin("mauvais depart");
        if (est("meme-adresse")) fin("parti");
        if (est("point")) fin(g_resume[5].owner == 1 ? "point repris" : "point oublie");
        for (int tour = 0; tour < 300; tour++) saut(PILE - 0x20u, CHEZ_TACHE, CHEZ_LANCEUR, LANCEUR, CHEZ_LANCEUR);
        saut(PILE - 0x20u, CHEZ_TACHE, CHEZ_LANCEUR, LANCEUR, CHEZ_LANCEUR);
        fin("trop loin");
    }
    /* Une nouvelle tâche sur la même pile : son entrée, pas la suite de l'ancienne. */
    if (c->pc != ENTREE + 0x1AEu || c->pr != FIN_DE_TACHE) fin("mauvais second depart");
    fin("seconde tache");
}
int main(int argc, char **argv) {
    (void)argc; cas = argv[1];
    if (!fibers_ready(&cpu)) return 3;
    phantom_threads_enable();
    if (est("points")) {
        /* Table pleine de points vivants, d'autres fibres : deux contextes différents, et
         * un lanceur sauvé 126 fois. Le plus ancien du lanceur cède, rien d'autre. */
        for (int i = 1; i <= 3; i++) g_threads[i].alive = 1;
        g_count = 4;
        for (int i = 0; i < MAX_RESUME; i++)
            g_resume[i] = (ResumePoint){ .buf = 0x8C8D687Cu, .sp = i ? 0x8C8925BCu : 0x8C895474u, .ret = i == 1 ? 0x8C668D88u : 0x8C668DD2u,
                                         .owner = 1 + i % 3, .mark = 1, .saved = i < 2 ? (uint64_t)i + 1 : (uint64_t)(i * 37 % MAX_RESUME + 3) };
        int attendu = -1;
        for (int i = 2; i < MAX_RESUME; i++) if (attendu < 0 || g_resume[i].saved < g_resume[attendu].saved) attendu = i;
        cpu.r[4] = 0x8C8D6000u; cpu.r[15] = 0x8C123450u; cpu.pr = 0x8C668D88u;
        void *place = phantom_setjmp_slot(&cpu);
        printf("%s\n", place == g_resume[attendu].ctx && g_resume[attendu].sp == 0x8C123450u ? "bonne place" : "mauvaise place");
        return 0;
    }
    if (est("sans-double") || est("place-libre")) {
        for (int i = 1; i <= 3; i++) g_threads[i].alive = 1;
        g_count = 4;
        for (int i = 0; i < MAX_RESUME; i++)
            g_resume[i] = (ResumePoint){ .buf = 1, .sp = est("sans-double") ? 0x8C800000u + 4u * i : 0x8C800000u, .ret = 2,
                                         .owner = 1 + i % 3, .mark = 1, .saved = (uint64_t)i + 1 };
        if (est("place-libre")) g_resume[77].mark = 0;
        void *place = phantom_setjmp_slot(&cpu);
        printf("%d\n", place == g_resume[77].ctx);
        return 0;
    }
    if (est("meme-adresse")) {          /* les deux tâches s'arrêtent au même endroit du jeu */
        saut(LANCEUR, ENTREE, ENTREE, PILE, FIN_DE_TACHE); fin("rien n'est parti");
    }
    if (est("point")) {                 /* un contexte de setjmp, dont le cadre natif n'existe plus */
        g_resume[5] = (ResumePoint){ .sp = PILE, .ret = ENTREE, .mark = 1, .saved = 1, .native_expired = 1 };
    }
    saut(LANCEUR, CHEZ_LANCEUR, ENTREE, PILE, FIN_DE_TACHE);
    int tours = 0;
    while (tours < 300) { tours++; saut(LANCEUR, CHEZ_LANCEUR, CHEZ_TACHE, PILE - 0x20u, FIN_DE_TACHE); }
    if (est("seconde") || est("seconde-interruption")) saut(LANCEUR, CHEZ_LANCEUR, ENTREE + 0x1AEu, PILE, FIN_DE_TACHE);
    fin(tours == 300 ? "aller-retour" : "perdu");
}
'''


@unittest.skipUnless(sys.platform == 'win32' and guards.CLANG.is_file(), 'needs Windows fibers and clang')
class Fibres(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='phantom-saut-')
        cls.addClassCleanup(cls.temporary.cleanup)
        dossier = Path(cls.temporary.name)
        source = dossier / 'saut.c'
        source.write_text(THREADS.read_text(encoding='utf-8') + '\n' + FIXTURE, encoding='utf-8')
        cls.programmes = []
        for niveau in ('O0', 'O2'):
            exe = dossier / f'saut-{niveau}.exe'
            fait = subprocess.run([str(guards.CLANG), '-std=gnu11', '-' + niveau, '-I' + str(INCLUDE), str(source), '-o', str(exe)],
                                  capture_output=True, text=True, timeout=60)
            if fait.returncode:
                raise AssertionError(fait.stdout + fait.stderr)
            cls.programmes.append((niveau, exe))

    def verifier(self, cas, attendu, code=0):
        for niveau, exe in self.programmes:
            fait = subprocess.run([str(exe), cas], capture_output=True, text=True, timeout=60)
            self.assertEqual((fait.returncode, fait.stdout.strip()), (code, attendu), f'{cas} {niveau} {fait.stderr[-400:]}')

    def test_une_seule_fibre_par_tache(self):
        self.verifier('aller-retour', 'aller-retour departs=1 fibres=2 vivantes=2 saut=0')

    def test_une_interruption_prise_au_meme_endroit_ne_change_rien(self):
        self.verifier('interruption', 'aller-retour departs=1 fibres=2 vivantes=2 saut=0')

    def test_une_tache_neuve_sur_la_meme_pile_part_de_son_entree(self):
        for cas in ('seconde', 'seconde-interruption'):
            self.verifier(cas, 'seconde tache departs=2 fibres=3 vivantes=2 saut=0')

    def test_deux_taches_arretees_au_meme_endroit(self):
        self.verifier('meme-adresse', 'parti departs=1 fibres=2 vivantes=2 saut=0')

    def test_un_contexte_de_setjmp_est_retrouve_par_son_adresse(self):
        self.verifier('point', 'point repris departs=1 fibres=2 vivantes=2 saut=0')

    def test_table_des_points_pleine(self):
        self.verifier('points', 'bonne place')
        self.verifier('place-libre', '1')
        self.verifier('sans-double', '', code=1)


if __name__ == '__main__':
    unittest.main()
