"""Les places des tâches mortes resservent (pal-prototype/threads.c).

F355 Challenge (13/12/2026) : sa tâche principale lance les autres par un
simple appel, sur une autre pile. Chaque tâche finie ou annulée laissait une
fibre de trop ; au début de la course, la table était pleine et le jeu
continuait sur la pile d'une autre tâche.

Le vrai threads.c est compilé avec de vraies fibres Windows ; le gestionnaire
de tâches est simulé, aux adresses relevées sur le jeu. Aucun jeu n'est lancé."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
THREADS = HERE / 'pal-prototype/threads.c'
bundled = HERE.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))

AVANT = r'''
#include <windows.h>
static int supprimees;
#define DeleteFiber(f) (supprimees++, (DeleteFiber)(f))
'''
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
int sh4_wince_threads(void) { return 0; }
void dcrecomp_dump_calltrace(int count) { (void)count; }

enum { PRINCIPALE = 0x8C00F3C4u, TACHE = 0x0C1EE710u, LANCE = 0x8C02AD2Eu, REPRIS = 0x8C02AD02u, RENDU = 0x8C093B24u };
static SH4CPU cpu;
static uint8_t memoire[0x400000];                /* 0x0C000000, là où sont les piles */
static int annule, garde;
static uint32_t piles[200];
static void ranger(uint32_t adresse, uint32_t v) { memcpy(memoire + (adresse & 0x3FFFFF), &v, 4); }
static int lancements, voulus, finies, pile_tache;

static void bilan(const char *resultat) {
    int mortes = 0, points = 0, vivants = 0;
    for (int i = 0; i < g_count; i++) mortes += !g_threads[i].alive;
    for (int i = 0; i < MAX_RESUME; i++) if (g_resume[i].mark) {
        if (g_resume[i].owner < 0 && g_resume[i].native_expired) points++;
        if (g_resume[i].owner == 0 && !g_resume[i].native_expired) vivants++;
    }
    printf("{\"resultat\":\"%s\",\"finies\":%d,\"places\":%d,\"mortes\":%d,\"supprimees\":%d,"
           "\"points_orphelins\":%d,\"points_vivants\":%d,\"exception\":%d}\n",
           resultat, finies, g_count, mortes, supprimees, points, vivants, g_exc_thread != NULL);
    fflush(stdout);
    exit(0);
}
static void contexte(uint32_t sp, uint32_t pr) { cpu.r[15] = sp; cpu.pc = cpu.pr = pr; }

/* 0x8C0204A0 : la tâche rend la main ; le contexte du lanceur est rétabli. */
static void rend_la_main(void) {
    uint32_t sp = cpu.r[15];
    pile_tache = (int)sp;
    ranger(sp - 4, 0x11111111u); ranger(sp - 8, RENDU);      /* registres empilés, dont PR */
    contexte(PRINCIPALE, LANCE);
    phantom_stack_switched(&cpu, sp, RENDU, 1);
    if (cpu.r[15] != sp || cpu.pr != RENDU) bilan("tache reprise ailleurs");
}
/* 0x8C020404 : pose la pile de la tâche et appelle sa fonction. */
static void lance(void) {
    cpu.r[15] = TACHE + 0x400u * (uint32_t)(garde ? lancements : lancements % 8);
    /* Une tâche annulée : la suivante, sur sa pile, ne s'arrête pas au même endroit. */
    if (annule) {
        if (annule == 2) for (uint32_t k = 4; k < 0x200; k += 4) ranger(cpu.r[15] - k, 0);
        if (annule == 2) cpu.r[15] -= 4u * (uint32_t)(lancements / 8);
    }
    if (garde) piles[lancements - 1] = cpu.r[15];
    rend_la_main();
    finies++;
    if (garde) {                                 /* finie : le lanceur reprend où il attendait */
        contexte(PRINCIPALE, REPRIS);
        phantom_stack_switched(&cpu, TACHE, 0x8C02042Eu, 1);
        bilan("tache finie reprise");
    }
    contexte(PRINCIPALE, LANCE);                 /* la tâche est finie : retour au lanceur */
}
/* 0x8C02045E : rétablit le contexte de la tâche. */
static void principale(void);
static void reprend(void) {
    if (annule) principale();                    /* la tâche garée ne sera jamais reprise */
    if (garde) {
        if (lancements < voulus) principale();
        /* Toutes attendent : chacune doit reprendre sur sa pile, dans l'ordre. */
        pile_tache = (int)piles[finies];
    }
    contexte((uint32_t)pile_tache, RENDU);
    phantom_stack_switched(&cpu, PRINCIPALE, REPRIS, 1);
    if (garde) { if (finies < voulus) reprend(); bilan("fini"); }
    bilan("lanceur abandonne repris");
}
static void principale(void) {
    while (lancements < voulus) {
        lancements++;
        /* Un point sauvé par une tâche qui mourra, un autre par la première. */
        if (lancements == 3) {
            g_resume[7].mark = 1; g_resume[7].owner = 1; g_resume[7].sp = 0x1000; g_resume[7].ret = 0x2000;
            g_resume[8].mark = UINTPTR_MAX; g_resume[8].owner = 0;
            g_exc_thread = &g_threads[1];
        }
        lance();
    }
    bilan("fini");
}
static int doubles;
void sh4_call_indirect(SH4CPU *c) {
    if (doubles) {
        for (int i = 1; i < g_count; i++) if (g_threads[i].alive && g_threads[i].key) printf("%d ", (int)g_threads[i].parked);
        bilan("doubles");
    }
    if (c->pc != LANCE || c->r[15] != PRINCIPALE) bilan("depart inconnu");
    reprend();
}
int main(int argc, char **argv) {
    voulus = atoi(argv[1]);
    cpu.ram = memoire; cpu.ram_size = sizeof memoire; cpu.ram_mask = sizeof memoire - 1;
    if (argc > 2 && !strncmp(argv[2], "annule", 6)) { annule = atoi(argv[2] + 6); argc = 2; }
    if (argc > 2 && !strcmp(argv[2], "garde")) { garde = 1; argc = 2; }
    if (!fibers_ready(&cpu)) return 3;
    phantom_threads_enable();
    if (argc > 2) {                              /* toutes les places vivantes : rien à reprendre */
        for (g_count = 1; g_count < MAX_THREADS; g_count++) {
            GuestThread *t = &g_threads[g_count];
            t->alive = 1; t->key = TACHE + 0x400u * (uint32_t)g_count; t->park_ret = RENDU; t->parked = (uint64_t)g_count;
            /* Une sur deux range son contexte ailleurs que sur sa pile. */
            if (g_count & 1) { t->temoin = t->key - 8; ranger(t->temoin, argv[2][0] == 'm' ? 0 : RENDU); }
            if (argv[2][0] == 'd') { doubles = 1; t->key = TACHE; t->temoin = TACHE - 8; ranger(t->temoin, RENDU); t->parked = (uint64_t)(g_count * 7 % 256) + 1000; }
        }
        cpu.mmucr = (uint32_t)(argv[2][0] == 'm');
        contexte(0x0C300000u, 0x8C0A0000u);
        phantom_stack_switched(&cpu, PRINCIPALE, LANCE, 1);
        bilan("perdu");
    }
    contexte(PRINCIPALE, 0);
    principale();
}
'''


@unittest.skipUnless(sys.platform == 'win32' and CLANG, 'needs Windows fibers and clang')
class PlacesDesTaches(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='phantom-places-')
        cls.addClassCleanup(cls.temporary.cleanup)
        dossier = Path(cls.temporary.name)
        source = dossier / 'places.c'
        source.write_text(AVANT + THREADS.read_text(encoding='utf-8') + '\n' + FIXTURE, encoding='utf-8')
        cls.programmes = []
        for niveau in ('O0', 'O2'):
            exe = dossier / f'places-{niveau}.exe'
            fait = subprocess.run([CLANG, '-std=gnu11', '-' + niveau, '-I' + str(HERE / 'dcrecomp/include'),
                                   str(source), '-o', str(exe)], capture_output=True, text=True, timeout=60)
            if fait.returncode:
                raise AssertionError(fait.stdout + fait.stderr)
            cls.programmes.append((niveau, exe))

    def lancer(self, *options):
        for niveau, exe in self.programmes:
            fait = subprocess.run([str(exe), *map(str, options)], capture_output=True, text=True, timeout=60)
            self.assertEqual(fait.returncode, 0, niveau + fait.stdout + fait.stderr[-600:])

            yield json.loads(fait.stdout), fait.stderr

    def test_bien_plus_de_lancements_que_de_places(self):
        for r, erreurs in self.lancer(600):
            self.assertEqual(r['resultat'], 'fini', erreurs[-400:])
            self.assertEqual(r['finies'], 600)
            self.assertEqual(r['places'], 256)
            self.assertEqual(r['supprimees'], 600 + 1 - 256)      # une fibre neuve par lancement
            self.assertNotIn('table pleine', erreurs)

    def test_les_points_de_reprise_suivent(self):
        # Ceux d'une tâche morte ne désignent plus de cadre natif ; ceux de la
        # tâche vivante restent.
        for r, _ in self.lancer(600):
            self.assertEqual(r['points_orphelins'], 1)
            self.assertEqual(r['points_vivants'], 1)
            self.assertEqual(r['exception'], 0)

    def test_rien_ne_change_avant_la_table_pleine(self):
        for r, _ in self.lancer(20):
            self.assertEqual((r['resultat'], r['places'], r['supprimees']), ('fini', 21, 0))
            self.assertEqual(r['points_orphelins'], 0)

    def test_les_taches_annulees_rendent_leur_place(self):
        # Garées pour toujours, puis leur pile ressert : au même endroit, ou
        # décalée (contexte écrasé). La principale continue chaque fois.
        for facon in ('annule1', 'annule2'):
            for r, erreurs in self.lancer(600, facon):
                self.assertEqual(r['resultat'], 'fini', facon + erreurs[-400:])
                self.assertEqual(r['places'], 256)
                self.assertGreater(r['supprimees'], 200)
                self.assertNotIn('table pleine', erreurs)

    def test_cent_cinquante_taches_en_attente(self):
        for r, erreurs in self.lancer(150, 'garde'):
            self.assertEqual((r['resultat'], r['finies'], r['supprimees']), ('fini', 150, 0), erreurs[-400:])

    def test_la_derniere_garee_est_la_vivante(self):
        # 255 tâches au même mot de la même pile : seule la dernière y a son contexte.
        for niveau, exe in self.programmes:
            fait = subprocess.run([str(exe), '1', 'doubles'], capture_output=True, text=True, timeout=60)
            self.assertEqual(fait.stdout.split('{')[0], '1255 ', niveau + fait.stdout[:200])

    def test_table_pleine_de_taches_en_attente(self):
        for r, erreurs in self.lancer(300, 'garde'):
            self.assertEqual(r['supprimees'], 0)
            self.assertIn('table pleine', erreurs)

    def test_jamais_une_tache_vivante(self):
        # Contexte intact, rangé ailleurs, ou illisible (adresses virtuelles).
        for memoire in ('vivantes', 'mmu'):
            for r, erreurs in self.lancer(1, memoire):
                self.assertEqual((r['resultat'], r['places'], r['mortes'], r['supprimees']), ('perdu', 256, 0, 0), memoire)
                self.assertIn('table pleine', erreurs)


if __name__ == '__main__':
    unittest.main()
