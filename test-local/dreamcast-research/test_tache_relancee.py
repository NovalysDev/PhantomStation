"""Une tâche relancée sur sa pile remplace l'ancienne (pal-prototype/threads.c).

Tony Hawk's Pro Skater 2 (13/12/2026) : le jeu arrête sa tâche principale et la
relance depuis son entrée, sur la même pile. L'ancienne restait en attente
0x30 octets plus bas et reprenait à la place de la nouvelle.

Le vrai threads.c est compilé avec de vraies fibres Windows ; le noyau du jeu
est simulé, aux adresses relevées. Aucun jeu n'est lancé."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
THREADS = Path(os.environ.get('PHANTOM_TEST_THREADS') or HERE / 'pal-prototype/threads.c')
bundled = HERE.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))

FIXTURE = r'''
uint32_t sh4_rte_count, sh4_rte_pc, sh4_rte_sp;
int sh4_ended_by_rte(const SH4CPU *cpu, uint32_t avant) { (void)cpu; (void)avant; return 0; }
void (*sh4_on_exception)(SH4CPU *cpu);
void (*sh4_native_unwind_hook)(uintptr_t frame);
int sh4_irq_depth(void) { return 0; }
void sh4_set_irq_depth(int value) { (void)value; }
uint32_t sh4_irq_vectors(void) { return 0; }
void sh4_set_irq_vectors(uint32_t mask) { (void)mask; }
int sh4_api_return_pending(void) { return 0; }
static int wince;
int sh4_wince_threads(void) { return wince; }
void dcrecomp_dump_calltrace(int count) { (void)count; }

enum { NOYAU = 0x8C330000u, PILE = 0x8C334B70u, ENTREE = 0x8C03C55Cu, REPRISE = 0x8C028F5Eu, RETOUR = 0x8C045D1Cu };
static SH4CPU cpu;
static const char *cas;
static int departs, reprises[8];           /* quelle tâche (1, 2...) a repris la main */
static int n_reprises;
static int est(const char *c) { return !strcmp(cas, c); }
static void fin(void) {
    for (int i = 0; i < n_reprises; i++) printf("%d ", reprises[i]);
    printf("|");
    for (int i = 1; i < g_count; i++) printf(" %d", g_threads[i].alive);
    printf("\n"); fflush(stdout); exit(0);
}
/* Le noyau rend la main par un RTE vers (pc, sp). */
static void rte(uint32_t sp0, uint32_t pc, uint32_t sp, uint32_t ret) {
    cpu.r[15] = sp; cpu.pc = cpu.spc = pc; cpu.pr = REPRISE;
    sh4_rte_count++; sh4_rte_pc = pc; sh4_rte_sp = sp;
    phantom_stack_switched(&cpu, sp0, ret, 1);
}
/* Un contexte rétabli à la main (longjmp), qui revient en pc. */
static void contexte(uint32_t sp0, uint32_t pc, uint32_t sp, uint32_t ret) {
    cpu.r[15] = sp; cpu.pc = cpu.pr = pc; cpu.spc = 0;
    phantom_stack_switched(&cpu, sp0, ret, 1);
}
static uint32_t pile2(void) { return est("autre-pile") ? PILE + 0x1000u : est("plus-bas") ? PILE - 0xFCu : PILE; }
static uint32_t entree2(void) { return est("autre-entree") || est("reveil") ? ENTREE + 0x100u : ENTREE; }
static uint32_t attente1(void) {
    if (est("heberge")) return PILE - 0x18000u;      /* la tâche d'une autre pile */
    if (est("au-dessus")) return PILE + 0x800u;
    if (est("profonde")) return PILE - 0xF000u;
    if (est("sommet") || est("interrompue") || est("sommet-wince") || est("reveil") || est("boucle")) return PILE;
    return PILE - 0xFCu;
}

void sh4_call_indirect(SH4CPU *c) {
    int moi = ++departs; (void)c;
    if (moi == 1) {
        if (est("soi")) rte(PILE - 0x300u, ENTREE, PILE, 0x8C045D2Cu);    /* se relance elle-même */
        else if (est("lanceur")) contexte(attente1(), RETOUR, NOYAU, 0x8C045D2Cu);
        /* Interrompue à son entrée, elle attend avec son propre PR ; sinon au
         * retour de l'appel qui rend la main. */
        else rte(attente1(), RETOUR, NOYAU, est("interrompue") ? REPRISE : est("boucle") ? ENTREE : 0x8C03C570u);
        reprises[n_reprises++] = 1;
        fin();
    }
    if (moi == 2) {
        rte(pile2() - 0xCCu, RETOUR, NOYAU, 0x8C045D2Eu);
        reprises[n_reprises++] = 2;
        if (est("autre-pile") || est("heberge") || est("au-dessus")) {
            /* L'ancienne, toujours vivante, doit reprendre à sa place. */
            rte(pile2() - 0xCCu, 0x8C045D2Cu, attente1(), 0x8C045D2Eu);
        }
        fin();
    }
    reprises[n_reprises++] = moi;                    /* une troisième fibre : reprise manquée */
    fin();
}
int main(int argc, char **argv) {
    (void)argc; cas = argv[1]; wince = est("wince") || est("sommet-wince");
    if (!fibers_ready(&cpu)) return 3;
    phantom_threads_enable();
    if (est("lanceur")) {
        contexte(NOYAU, ENTREE, PILE, RETOUR);
        contexte(NOYAU, ENTREE, PILE, RETOUR);            /* même départ, par contexte rétabli */
    } else if (est("contexte-rte")) {
        contexte(NOYAU, ENTREE, PILE, RETOUR);
        rte(NOYAU, ENTREE, PILE, RETOUR);
    } else if (est("rte-contexte")) {
        rte(NOYAU, ENTREE, PILE, RETOUR);
        contexte(NOYAU, ENTREE, PILE, RETOUR);
    } else {
        rte(NOYAU, ENTREE, PILE, 1);
        if (!est("soi")) rte(NOYAU, entree2(), pile2(), 2);
    }
    if (est("lanceur") || est("contexte-rte") || est("rte-contexte") || est("wince") || est("autre-entree") || est("profonde")) fin();
    rte(NOYAU, 0x8C0BB1B6u, pile2() - 0xCCu, 3);     /* réveil de la nouvelle */
    fin();
}
'''


@unittest.skipUnless(sys.platform == 'win32' and CLANG, 'needs Windows fibers and clang')
class TacheRelancee(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='phantom-relance-')
        cls.addClassCleanup(cls.temporary.cleanup)
        dossier = Path(cls.temporary.name)
        source = dossier / 'relance.c'
        source.write_text(THREADS.read_text(encoding='utf-8') + '\n' + FIXTURE, encoding='utf-8')
        cls.programmes = []
        for niveau in ('O0', 'O2'):
            exe = dossier / f'relance-{niveau}.exe'
            fait = subprocess.run([CLANG, '-std=gnu11', '-' + niveau, '-I' + str(HERE / 'dcrecomp/include'),
                                   str(source), '-o', str(exe)], capture_output=True, text=True, timeout=60)
            if fait.returncode:
                raise AssertionError(fait.stdout + fait.stderr)
            cls.programmes.append((niveau, exe))

    def verifier(self, cas, attendu):
        """attendu : tâches qui ont repris la main, dans l'ordre | tâches encore vivantes."""
        for niveau, exe in self.programmes:
            fait = subprocess.run([str(exe), cas], capture_output=True, text=True, timeout=60)
            self.assertEqual((fait.returncode, fait.stdout.strip()), (0, attendu), f'{cas} {niveau} {fait.stderr[-400:]}')

    def test_la_nouvelle_reprend(self):
        self.verifier('relance', '2 | 0 1')

    def test_une_tache_qui_se_relance_elle_meme(self):
        self.verifier('soi', '2 | 0 1')

    def test_l_ancienne_profonde_sur_sa_pile_est_oubliee(self):
        self.verifier('profonde', '| 0 1')

    def test_une_autre_pile_garde_l_ancienne(self):
        self.verifier('autre-pile', '2 1 | 1 1')

    def test_une_autre_entree_garde_l_ancienne(self):
        self.verifier('autre-entree', '| 1 1')

    def test_la_tache_hebergee_reste_vivante(self):
        self.verifier('heberge', '2 1 | 1 1')
        self.verifier('au-dessus', '2 1 | 1 1')

    def test_un_contexte_retabli_ne_prouve_rien(self):
        for cas in ('lanceur', 'contexte-rte', 'rte-contexte'):
            self.verifier(cas, '| 1 1')

    def test_relancee_quand_elle_attend_au_sommet_de_sa_pile(self):
        self.verifier('sommet', '2 | 0 1')

    def test_interrompue_a_son_entree_elle_reprend(self):
        self.verifier('interrompue', '1 | 1')

    def test_un_simple_reveil_reprend(self):
        # Plus bas que le départ ; ailleurs qu'à l'entrée ; ou l'entrée est
        # justement l'adresse où son appel revient.
        for cas in ('plus-bas', 'reveil', 'boucle'):
            self.verifier(cas, '1 | 1')

    def test_windows_ce_garde_sa_regle(self):
        self.verifier('wince', '| 1 1')
        self.verifier('sommet-wince', '1 | 1')


if __name__ == '__main__':
    unittest.main()
