"""Files d'écriture du SH-4 (store queues) sous MMU, en mode utilisateur.

Sega Rally 2 remplit ses files d'écriture (0xE3000200) depuis son processus
Windows CE, en mode utilisateur ; le moteur refusait tout accès au-dessus de
0x7FFFFFFF dans ce mode et s'arrêtait (03/12/2026). Le SH-4 permet cette zone
tant que MMUCR.SQMD vaut 0, et, MMU en service, l'envoi PREF prend sa
destination dans le TLB, pas dans QACR. Vraies fonctions MMU extraites de
sh4_cpu.c ; entrées du TLB synthétiques ; aucun jeu."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ENGINE = LAB / 'dcrecomp'
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'
CPU = (ENGINE / 'src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')

HARNAIS = r'''
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "mmu-block.c"

static unsigned checks;
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"FAIL %u line %d: %s\n",checks,__LINE__,#x); return 1; } checks++; } while(0)

static void map(SH4CPU *c,unsigned index,uint32_t va,uint32_t pa,unsigned size,unsigned pr,int dirty,int shared,unsigned asid) {
    uint32_t sr=c->sr;c->sr|=SR_MD;
    c->pteh=(va&0xfffffc00u)|asid;
    c->ptel=pa|0x100u|((size&2u)<<6)|((size&1u)<<4)|(pr<<5)|(dirty?4u:0u)|(shared?2u:0u);
    c->mmucr=(c->mmucr&~0xfc00u)|(index<<10);
    sh4_ldtlb(c);c->sr=sr;
}
/* Gestionnaire du jeu simulé : note le défaut, pose l'entrée (droits pleins,
 * page écrite) dans l'emplacement indiqué, et fait refaire l'accès. */
static unsigned hook_calls,hook_slot;
static uint32_t hook_addr,hook_pa;
static Sh4MmuAccess hook_access;
static Sh4MmuResult hook_result;
static int hook(SH4CPU *c,uint32_t a,Sh4MmuAccess access,Sh4MmuResult result) {
    hook_calls++;hook_addr=a;hook_access=access;hook_result=result;
    if(result==SH4_MMU_BAD_ADDRESS)return 0;
    map(c,hook_slot,a,hook_pa,0,3,1,1,0);
    return 1;
}

int main(int argc,char **argv) {
    SH4CPU c;memset(&c,0,sizeof c);
    if(argc>1){
        c.mmucr=1;c.sr=0;
        if(atoi(argv[1])==2)c.mmucr|=0x200u;      /* SQMD : files réservées au mode privilégié */
        sh4_sq_destination(&c,0xE3000200u);
        return 99;
    }
    /* MMU coupée : QACR, comme avant, et aucun refus. */
    c.qacr[0]=0x10;c.qacr[1]=0x14;
    CHECK(sh4_sq_destination(&c,0xE3000200u)==0x13000200u);
    CHECK(sh4_sq_destination(&c,0xE1000020u)==0x15000020u);
    CHECK(!sh4_mmu_user_refused(&c,0x8C000000u)&&!sh4_mmu_user_refused(&c,0xFF000010u));
    /* MMU en service, mode privilégié : aucun refus. */
    c.mmucr=1;c.sr=SR_MD;
    CHECK(!sh4_mmu_user_refused(&c,0x8C000000u)&&!sh4_mmu_user_refused(&c,0xFF000010u));
    /* Mode utilisateur : seule la zone des files au-dessus de 0x7FFFFFFF. */
    c.sr=0;
    CHECK(sh4_mmu_user_refused(&c,0x80000000u)&&sh4_mmu_user_refused(&c,0x8C000000u));
    CHECK(sh4_mmu_user_refused(&c,0xA0000000u)&&sh4_mmu_user_refused(&c,0xDFFFFFFCu));
    CHECK(sh4_mmu_user_refused(&c,0xE4000000u)&&sh4_mmu_user_refused(&c,0xFF000010u));
    CHECK(!sh4_mmu_user_refused(&c,0x7FFFFFFCu)&&!sh4_mmu_user_refused(&c,0x00011000u));
    CHECK(!sh4_mmu_user_refused(&c,0xE0000000u)&&!sh4_mmu_user_refused(&c,0xE3000200u));
    CHECK(!sh4_mmu_user_refused(&c,0xE3FFFFFCu));
    c.mmucr|=0x200u;
    CHECK(sh4_mmu_user_refused(&c,0xE3000200u)&&sh4_mmu_user_refused(&c,0xE0000000u));
    c.mmucr&=~0x200u;
    /* Envoi sous MMU : destination par le TLB ; QACR ne sert plus. */
    c.qacr[0]=c.qacr[1]=0x1C;
    map(&c,3,0xE3000000u,0x10000000u,0,3,1,1,0);          /* 1 Ko, utilisateur lecture-écriture */
    map(&c,4,0xE2000000u,0x10400000u,1,3,1,1,0);          /* 4 Ko */
    c.sr=0;
    CHECK(sh4_sq_destination(&c,0xE3000220u)==0x10000220u);
    CHECK(sh4_sq_destination(&c,0xE30003FCu)==0x100003E0u);
    CHECK(sh4_sq_destination(&c,0xE2000A40u)==0x10400A40u);
    CHECK(hook_calls==0);
    /* Défauts pris par le gestionnaire du jeu, puis traduction refaite. */
    sh4_mmu_exception_hook=hook;
    hook_slot=5;hook_pa=0x10100000u;
    CHECK(sh4_sq_destination(&c,0xE3100040u)==0x10100040u);
    CHECK(hook_calls==1&&hook_result==SH4_MMU_MISS&&hook_access==SH4_MMU_WRITE&&hook_addr==0xE3100040u);
    map(&c,6,0xE3200000u,0x10200000u,0,2,1,1,0);          /* utilisateur en lecture seule */
    c.sr=0;hook_slot=6;hook_pa=0x10200000u;
    CHECK(sh4_sq_destination(&c,0xE3200000u)==0x10200000u);
    CHECK(hook_calls==2&&hook_result==SH4_MMU_PROTECTION);
    map(&c,8,0xE3300000u,0x10300000u,0,3,0,1,0);          /* page pas encore écrite (D=0) */
    c.sr=0;hook_slot=8;hook_pa=0x10300000u;
    CHECK(sh4_sq_destination(&c,0xE3300000u)==0x10300000u);
    CHECK(hook_calls==3&&hook_result==SH4_MMU_FIRST_WRITE);
    /* Entrée d'un autre processus (ASID 9, non partagée) : défaut. */
    map(&c,9,0xE3400000u,0x10500000u,0,3,1,0,9);
    c.pteh=7;c.sr=0;hook_slot=9;hook_pa=0x10600000u;
    CHECK(sh4_sq_destination(&c,0xE3400000u)==0x10600000u);
    CHECK(hook_calls==4&&hook_result==SH4_MMU_MISS);
    printf("PASS %u store queue checks\n",checks);
    return 0;
}
'''


def fonction(signature):
    debut = CPU.index(signature)
    fin = CPU.index('{', debut) + 1
    profondeur = 1
    while profondeur:
        profondeur += (CPU[fin] == '{') - (CPU[fin] == '}')
        fin += 1
    return CPU[debut:fin]


class Source(unittest.TestCase):
    def test_les_six_acces_et_l_envoi_suivent_la_regle(self):
        ancien = re.compile(r"\(cpu->mmucr & 1u\) && !\(cpu->sr & SR_MD\) && addr >= 0x80000000u\) sh4_mmu_abort")
        self.assertIsNone(ancien.search(CPU))
        for taille, acces in ((8, 'READ'), (16, 'READ'), (32, 'READ'), (8, 'WRITE'), (16, 'WRITE'), (32, 'WRITE')):
            nom = ('static uint32_t sh4_read32_impl(SH4CPU *cpu, uint32_t addr, bool *poll_due) {' if (taille, acces) == (32, 'READ')
                   else 'uint%d_t sh4_read%d(SH4CPU *cpu, uint32_t addr) {' % (taille, taille) if acces == 'READ'
                   else 'void sh4_write%d(SH4CPU *cpu, uint32_t addr, uint%d_t val) {' % (taille, taille))
            with self.subTest(fonction=nom):
                corps = fonction(nom)
                lignes = [ligne.strip() for ligne in corps.split('\n')[1:]]
                # Le raccourci de traduction peut passer devant : il ne répond
                # que sous 0x80000000, où la règle ne refuse jamais rien.
                if re.fullmatch(r'MMU_CACHE_%s\(uint%d_t\)' % (acces, taille), lignes[0]): lignes.pop(0)
                premiere = lignes[0]
                self.assertEqual(premiere, 'if (sh4_mmu_user_refused(cpu, addr)) sh4_mmu_abort(cpu, addr, '
                                           'SH4_MMU_%s, SH4_MMU_BAD_ADDRESS);' % acces)
        raccourci = fonction('static inline __attribute__((always_inline)) uint8_t *mmu_cache_ram(')
        self.assertEqual(raccourci.split('\n')[1].strip(),
                         'if (!(cpu->mmucr & 1u) || addr >= 0x80000000u || (addr & (size - 1u))) return NULL;')
        envoi = fonction('void sh4_sq_prefetch(SH4CPU *cpu, uint32_t addr) {')
        self.assertIn('uint32_t dest = sh4_sq_destination(cpu, addr);', envoi)
        self.assertNotIn('>> 2) & 7', envoi)
        debut, fin = CPU.index('/* MMU primitives:'), CPU.index('/* End MMU primitives. */')
        for nom in ('int sh4_mmu_user_refused(', 'uint32_t sh4_sq_destination('):
            self.assertTrue(debut < CPU.index(nom) < fin, nom)
        entete = (ENGINE / 'include/recompiler/sh4_cpu.h').read_text(encoding='utf-8-sig')
        self.assertIn('int sh4_mmu_user_refused(const SH4CPU *cpu, uint32_t address);', entete)
        self.assertIn('uint32_t sh4_sq_destination(SH4CPU *cpu, uint32_t address);', entete)


@unittest.skipUnless(CLANG.is_file(), 'compilateur natif requis')
class Natif(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.travail = tempfile.TemporaryDirectory(prefix='phantom-files-ecriture-')
        cls.addClassCleanup(cls.travail.cleanup)
        cls.dossier = Path(cls.travail.name).resolve()
        debut = CPU.index('/* MMU primitives:')
        fin = CPU.index('/* End MMU primitives. */', debut) + len('/* End MMU primitives. */')
        (cls.dossier / 'mmu-block.c').write_text(CPU[debut:fin], encoding='utf-8')
        (cls.dossier / 'files.c').write_text(HARNAIS, encoding='utf-8')
        cls.env = dict(os.environ, PATH=str(CLANG.parent) + os.pathsep + os.environ.get('PATH', ''))

    def construire(self, niveau):
        exe = self.dossier / ('files' + niveau + '.exe')
        r = subprocess.run([str(CLANG), '-std=c11', niveau, '-Wall', '-Werror=implicit-function-declaration',
                            '-I', str(self.dossier), '-I', str(ENGINE / 'include'), str(self.dossier / 'files.c'),
                            '-o', str(exe)], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return exe

    def test_regle_et_destination_par_le_tlb(self):
        for niveau in ('-O0', '-O2'):
            with self.subTest(niveau=niveau):
                r = subprocess.run([str(self.construire(niveau))], capture_output=True, text=True,
                                   env=self.env, timeout=30)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertRegex(r.stdout, r'PASS \d+ store queue checks')

    def test_sans_entree_ni_gestionnaire_l_arret_est_explicite(self):
        exe = self.construire('-O1')
        for mode, attendu in (('1', 'miss address=E3000200 access=1 event=060'),
                              ('2', 'bad-address address=E3000200 access=1 event=100')):
            with self.subTest(mode=mode):
                r = subprocess.run([str(exe), mode], capture_output=True, text=True, env=self.env, timeout=30)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(attendu, r.stderr)

    def test_envoi_vers_les_textures_l_adaptateur_et_la_memoire(self):
        # Vrais sq_texture_path et sh4_sq_prefetch ; adaptateur, registres et
        # écritures ordinaires remplacés par des relevés.
        source = (ENVOI_DEBUT + fonction('static int sq_texture_path(') + '\n'
                  + fonction('void sh4_sq_prefetch(SH4CPU *cpu, uint32_t addr) {') + '\n' + ENVOI_FIN)
        (self.dossier / 'envoi.c').write_text(source, encoding='utf-8')
        for niveau in ('-O0', '-O2'):
            with self.subTest(niveau=niveau):
                exe = self.dossier / ('envoi' + niveau + '.exe')
                r = subprocess.run([str(CLANG), '-std=c11', niveau, '-Werror=implicit-function-declaration',
                                    '-I', str(self.dossier), '-I', str(ENGINE / 'include'),
                                    str(self.dossier / 'envoi.c'), '-o', str(exe)],
                                   capture_output=True, text=True, env=self.env, timeout=60)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                r = subprocess.run([str(exe)], capture_output=True, text=True, env=self.env, timeout=30)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertRegex(r.stdout, r'PASS \d+ burst checks')


ENVOI_DEBUT = r'''
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "mmu-block.c"
typedef struct DCHardware DCHardware;
static DCHardware *g_hardware;
static uint32_t lmmode[2];
uint32_t dc_hw_read32(DCHardware *h,uint32_t a){(void)h;return a==0x005F6884u?lmmode[0]:a==0x005F6888u?lmmode[1]:0xDEADu;}
static unsigned ta_packets;static uint32_t ta_first;
void pvr2_ta_write(const uint32_t *d){ta_packets++;ta_first=d[0];}
static unsigned writes;static uint32_t write_addr[16],write_val[16],write_sr[16];
void sh4_write32(SH4CPU *c,uint32_t a,uint32_t v){if(writes<16){write_addr[writes]=a;write_val[writes]=v;write_sr[writes]=c->sr;}writes++;}
static int sq_log_count;
'''

ENVOI_FIN = r'''
static unsigned checks;
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"FAIL %u line %d: %s\n",checks,__LINE__,#x); return 1; } checks++; } while(0)
static void map(SH4CPU *c,unsigned index,uint32_t va,uint32_t pa,unsigned size) {
    uint32_t sr=c->sr;c->sr|=SR_MD;
    c->pteh=va&0xfffffc00u;
    c->ptel=pa|0x100u|((size&2u)<<6)|((size&1u)<<4)|(3u<<5)|4u|2u;
    c->mmucr=(c->mmucr&~0xfc00u)|(index<<10);
    sh4_ldtlb(c);c->sr=sr;
}
static void fill(SH4CPU *c,unsigned q,uint32_t seed){for(unsigned i=0;i<8;i++)c->sq[q][i]=seed+i*0x01010101u;}
static uint32_t at(SH4CPU *c,uint32_t off){uint32_t v;memcpy(&v,c->vram+off,4);return v;}

int main(void) {
    SH4CPU c;memset(&c,0,sizeof c);c.vram=calloc(1,DC_VRAM_SIZE);CHECK(c.vram);
    g_hardware=(DCHardware*)&c;
    /* Sega Rally 2 : processus en mode utilisateur, MMU en service, la file
     * 0xE3000000 posée par Windows CE sur le chemin des textures. */
    c.mmucr=1;
    map(&c,1,0xE3000000u,0x11000000u,1);           /* 4 Ko */
    map(&c,2,0xE2000000u,0x13000000u,1);           /* reflet */
    map(&c,3,0xE1000000u,0x10000000u,0);           /* adaptateur (listes) */
    map(&c,4,0xE0000000u,0x0C010000u,0);           /* mémoire centrale */
    c.sr=0;
    fill(&c,0,0x11223344u);sh4_sq_prefetch(&c,0xE3000200u);              /* bus 64 bits */
    for(unsigned i=0;i<8;i++)CHECK(at(&c,0x200u+4u*i)==c.sq[0][i]);
    CHECK(!writes&&!ta_packets);
    lmmode[0]=1;fill(&c,1,0x55667788u);sh4_sq_prefetch(&c,0xE3000420u);  /* bus 32 bits */
    for(unsigned i=0;i<8;i++)CHECK(at(&c,dc_vram32(0x420u+4u*i))==c.sq[1][i]);
    CHECK(at(&c,0x420u)!=c.sq[1][0]||dc_vram32(0x420u)==0x420u);
    lmmode[0]=0;lmmode[1]=1;fill(&c,0,0x0A0B0C0Du);sh4_sq_prefetch(&c,0xE2000840u);  /* reflet : SB_LMMODE1 */
    for(unsigned i=0;i<8;i++)CHECK(at(&c,dc_vram32(0x840u+4u*i))==c.sq[0][i]);
    CHECK(!writes&&!ta_packets);
    fill(&c,0,0xC0DE0000u);sh4_sq_prefetch(&c,0xE1000000u);              /* listes de l'adaptateur */
    CHECK(ta_packets==1&&ta_first==0xC0DE0000u&&!writes);
    /* Mémoire centrale : l'adresse physique, par P2, en mode privilégié le
     * temps de l'envoi ; le mode utilisateur revient ensuite. */
    fill(&c,1,0x12340000u);sh4_sq_prefetch(&c,0xE0000020u);
    CHECK(writes==8&&c.sr==0);
    for(unsigned i=0;i<8;i++)CHECK(write_addr[i]==0xAC010020u+4u*i&&write_val[i]==c.sq[1][i]&&(write_sr[i]&SR_MD));
    /* MMU coupée : QACR, adresse physique telle quelle, mode inchangé. */
    c.mmucr=0;c.sr=SR_MD;c.qacr[0]=0x0C;writes=0;
    fill(&c,0,0x9A9B9C9Du);sh4_sq_prefetch(&c,0xE0001000u);
    CHECK(writes==8&&write_addr[0]==0x0C001000u&&write_sr[0]==SR_MD&&c.sr==SR_MD);
    c.qacr[0]=0x10;lmmode[1]=0;writes=0;                                   /* 0x13000200 : reflet des textures */
    fill(&c,0,0x77777777u);sh4_sq_prefetch(&c,0xE3000200u);
    for(unsigned i=0;i<8;i++)CHECK(at(&c,0x200u+4u*i)==c.sq[0][i]);
    CHECK(!writes);
    printf("PASS %u burst checks\n",checks);
    free(c.vram);return 0;
}
'''


if __name__ == '__main__':
    unittest.main(verbosity=2)
