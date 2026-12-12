"""Registres de contrôle du SH-4 atteints par la zone 7 sous MMU.

La bibliothèque graphique de Sega Rally 2 (module Windows CE en mode
utilisateur) projette 0x1FA00000, le contrôleur DMA, par une page du TLB, et
programme SAR2 par cette page. Le moteur ignorait les accès traduits vers la
zone 7 (physique 0x1F000000-0x1FFFFFFF) : SAR2 restait à 0 et l'envoi
CH2-DMA vers la carte graphique partait de l'adresse 0 (03/12/2026). Le SH-4
y place les registres du P4 (0xFF000000-0xFFFFFFFF) pour un accès traduit.
Vraies fonctions extraites de sh4_cpu.c (règle, blocs P4, TLB) ; entrées du
TLB synthétiques ; aucun jeu."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

LAB = Path(os.environ.get('PHANTOM_DC_LAB', Path(__file__).resolve().parent))
ENGINE = LAB / 'dcrecomp'
CLANG = Path(os.environ.get('PHANTOM_DC_CLANG') or LAB.parents[1] / 'toolchain/bin/clang.exe')
CPU = (ENGINE / 'src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig').replace('\r\n', '\n')


def fonction(signature):
    debut = CPU.index(signature)
    fin = CPU.index('{', debut) + 1
    profondeur = 1
    while profondeur:
        profondeur += (CPU[fin] == '{') - (CPU[fin] == '}')
        fin += 1
    return CPU[debut:fin]


HARNAIS = r'''
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "mmu-block.c"
/* Dépendances des blocs P4 : gestionnaire précis relevé, horloge fixe. */
static int g_accurate_p4;
static unsigned p4_calls;
static uint32_t p4_last;
static int p4_access(uint32_t addr,int write,uint32_t *val){p4_calls++;p4_last=addr;(void)write;(void)val;return 0;}
static uint64_t tmu_write_time_ms[3];
uint64_t platform_get_ticks_ms(void){return 0;}
$P4

static unsigned checks;
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"FAIL %u line %d: %s\n",checks,__LINE__,#x); return 1; } checks++; } while(0)

static void map(SH4CPU *c,unsigned index,uint32_t va,uint32_t pa,unsigned size,unsigned pr) {
    uint32_t sr=c->sr;c->sr|=SR_MD;
    c->pteh=va&0xfffffc00u;
    c->ptel=pa|0x100u|((size&2u)<<6)|((size&1u)<<4)|(pr<<5)|4u|2u;
    c->mmucr=(c->mmucr&~0xfc00u)|(index<<10);
    sh4_ldtlb(c);c->sr=sr;
}
static uint32_t traduit(SH4CPU *c,uint32_t va,Sh4MmuAccess a){
    uint32_t p=0;
    return sh4_mmu_translate(c,va,a,&p)==SH4_MMU_OK?p:0xFFFFFFFFu;
}

int main(void) {
    SH4CPU c;memset(&c,0,sizeof c);
    /* MMU coupée : rien ne change, même pour une adresse de la zone 7. */
    CHECK(zone7_p4(&c,0x1FA00020u,0x1FA00020u)==0);
    CHECK(zone7_p4(&c,0xBFA00020u,0x1FA00020u)==0);
    CHECK(zone7_p4(&c,0x7FA00020u,0x1FA00020u)==0);
    c.mmucr=1;
    map(&c,1,0x00400000u,0x1FA00000u,1,3);    /* 4 Ko, utilisateur lecture-écriture : la projection du jeu */
    map(&c,2,0xC0000000u,0x1FD80000u,1,1);    /* P3, noyau seul : minuteries */
    map(&c,3,0x00410000u,0x0C100000u,1,3);    /* page ordinaire de la RAM */
    map(&c,4,0x00420000u,0x1EFFF000u,1,3);    /* juste sous la zone 7 */
    /* Mode utilisateur : la page projetée mène aux registres du P4. */
    c.sr=0;
    uint32_t p=traduit(&c,0x00400020u,SH4_MMU_WRITE);
    CHECK(p==0x1FA00020u);
    CHECK(zone7_p4(&c,0x00400020u,p)==0xFFA00020u);
    CHECK(zone7_p4(&c,0x00400FFCu,traduit(&c,0x00400FFCu,SH4_MMU_READ))==0xFFA00FFCu);
    CHECK(zone7_p4(&c,0x00410020u,traduit(&c,0x00410020u,SH4_MMU_READ))==0);
    CHECK(zone7_p4(&c,0x00420FFCu,traduit(&c,0x00420FFCu,SH4_MMU_READ))==0);
    /* Mode privilégié : P0 et P3 traduits aussi. */
    c.sr=SR_MD;
    CHECK(zone7_p4(&c,0x00400028u,traduit(&c,0x00400028u,SH4_MMU_READ))==0xFFA00028u);
    CHECK(zone7_p4(&c,0xC000000Cu,traduit(&c,0xC000000Cu,SH4_MMU_READ))==0xFFD8000Cu);
    /* P1 et P2 ne passent pas par le TLB : pas de zone 7. */
    CHECK(traduit(&c,0xBFA00020u,SH4_MMU_READ)==0x1FA00020u);
    CHECK(zone7_p4(&c,0xBFA00020u,0x1FA00020u)==0);
    CHECK(zone7_p4(&c,0x9FA00020u,0x1FA00020u)==0);
    /* Bornes de la zone. */
    CHECK(zone7_p4(&c,0x00400000u,0x1EFFFFFCu)==0);
    CHECK(zone7_p4(&c,0x00400000u,0x1F000000u)==0xFF000000u);
    CHECK(zone7_p4(&c,0x00400000u,0x1FFFFFFCu)==0xFFFFFFFCu);
    CHECK(zone7_p4(&c,0xDFFFFFFCu,0x1FFFFFFCu)==0xFFFFFFFCu);
    /* Par la zone 7, le canal 2 du contrôleur DMA est celui de l'accès
     * direct : SAR2, DMATCR2, CHCR2 écrits puis relus. */
    p4_write32(&c,zone7_p4(&c,0x00400020u,0x1FA00020u),0x0C123400u);
    p4_write32(&c,zone7_p4(&c,0x00400028u,0x1FA00028u),8u);
    p4_write32(&c,zone7_p4(&c,0x0040002Cu,0x1FA0002Cu),0x12C1u);
    CHECK(c.dmac_regs[8]==0x0C123400u&&c.dmac_regs[10]==8u&&c.dmac_regs[11]==0x12C1u);
    CHECK(p4_read32(&c,0xFFA00020u)==0x0C123400u);
    CHECK(p4_read32(&c,zone7_p4(&c,0x0040002Cu,0x1FA0002Cu))==0x12C1u);
    /* Les autres registres du bloc, inchangés : QACR, minuteries. */
    p4_write32(&c,0xFF000038u,0x10u);
    CHECK(c.qacr[0]==0x10u&&p4_read32(&c,0xFF000038u)==0x10u);
    p4_write32(&c,0xFFD80008u,1234u);
    CHECK(c.tmu_regs[2]==1234u&&p4_read32(&c,0xFFD80008u)==1234u);
    CHECK(p4_read32(&c,0xFFE80000u)==0);
    /* Mode précis : son gestionnaire est consulté avant le bloc. */
    g_accurate_p4=1;p4_calls=0;
    CHECK(p4_read32(&c,0xFFA00020u)==0x0C123400u&&p4_calls==1&&p4_last==0xFFA00020u);
    printf("PASS %u area 7 checks\n",checks);
    return 0;
}
'''


class Source(unittest.TestCase):
    def test_les_six_acces_envoient_la_zone7_au_p4_apres_traduction(self):
        for taille, acces in ((8, 'READ'), (16, 'READ'), (32, 'READ'), (8, 'WRITE'), (16, 'WRITE'), (32, 'WRITE')):
            nom = ('uint%d_t sh4_read%d(SH4CPU *cpu, uint32_t addr) {' % (taille, taille) if acces == 'READ'
                   else 'void sh4_write%d(SH4CPU *cpu, uint32_t addr, uint%d_t val) {' % (taille, taille))
            if taille == 32 and acces == 'READ':
                nom = 'static uint32_t sh4_read32_impl(SH4CPU *cpu, uint32_t addr, bool *poll_due) {'
            with self.subTest(fonction=nom):
                corps = fonction(nom)
                traduction = '    uint32_t phys = translate_addr_cpu(cpu, addr, SH4_MMU_%s);\n' % acces
                self.assertEqual(corps.count(traduction), 1)
                suite = corps.split(traduction)[1].split('\n')
                self.assertEqual(suite[0].strip(), 'uint32_t p4 = zone7_p4(cpu, addr, phys);')
                self.assertEqual(suite[1].strip(), 'if (p4) {')
                bloc = '\n'.join(suite[2:7])
                if taille == 32:
                    self.assertIn('p4_read32(cpu, p4)' if acces == 'READ' else 'p4_write32(cpu, p4, val)', bloc)
                else:
                    self.assertIn('if (g_accurate_p4) p4_access(p4, %d, &v);' % (acces == 'WRITE'), bloc)
                self.assertIn('return', bloc)

    def test_l_acces_direct_passe_par_les_memes_blocs(self):
        self.assertIn('    if (addr >= 0xFF000000) return p4_read32(cpu, addr);',
                      fonction('static uint32_t sh4_read32_impl(SH4CPU *cpu, uint32_t addr, bool *poll_due) {'))
        self.assertIn('return sh4_read32_impl(cpu, addr, NULL);',
                      fonction('uint32_t sh4_read32(SH4CPU *cpu, uint32_t addr) {'))
        self.assertIn('        if (addr >= 0xFF000000) { p4_write32(cpu, addr, val); return; }',
                      fonction('void sh4_write32(SH4CPU *cpu, uint32_t addr, uint32_t val) {'))
        debut, fin = CPU.index('/* MMU primitives:'), CPU.index('/* End MMU primitives. */')
        self.assertTrue(debut < CPU.index('static inline uint32_t zone7_p4(') < fin)


@unittest.skipUnless(CLANG.is_file(), 'compilateur natif requis')
class Natif(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.travail = tempfile.TemporaryDirectory(prefix='phantom-zone7-')
        cls.addClassCleanup(cls.travail.cleanup)
        cls.dossier = Path(cls.travail.name).resolve()
        debut = CPU.index('/* MMU primitives:')
        fin = CPU.index('/* End MMU primitives. */', debut) + len('/* End MMU primitives. */')
        (cls.dossier / 'mmu-block.c').write_text(CPU[debut:fin], encoding='utf-8')
        p4 = (fonction('static uint32_t p4_read32(SH4CPU *cpu, uint32_t addr) {') + '\n'
              + fonction('static void p4_write32(SH4CPU *cpu, uint32_t addr, uint32_t val) {'))
        (cls.dossier / 'zone7.c').write_text(HARNAIS.replace('$P4', p4), encoding='utf-8')
        cls.env = dict(os.environ, PATH=str(CLANG.parent) + os.pathsep + os.environ.get('PATH', ''))

    def test_regle_et_registres_par_le_tlb(self):
        for niveau in ('-O0', '-O1', '-O2'):
            with self.subTest(niveau=niveau):
                exe = self.dossier / ('zone7' + niveau + '.exe')
                r = subprocess.run([str(CLANG), '-std=c11', niveau, '-Wall', '-Werror=implicit-function-declaration',
                                    '-I', str(self.dossier), '-I', str(ENGINE / 'include'),
                                    str(self.dossier / 'zone7.c'), '-o', str(exe)],
                                   capture_output=True, text=True, env=self.env, timeout=60)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                r = subprocess.run([str(exe)], capture_output=True, text=True, env=self.env, timeout=30)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertRegex(r.stdout, r'PASS \d+ area 7 checks')


if __name__ == '__main__':
    unittest.main(verbosity=2)
