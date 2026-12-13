"""Raccourci de traduction et gardes mémorisées : mêmes réponses qu'avant.

Sega Rally 2 refaisait la preuve complète de chaque fonction à chaque appel et
cherchait chaque adresse dans les 64 entrées de l'UTLB (12/12/2026). Le moteur
garde maintenant ces réponses tant que rien n'a changé. Ici :
 - le raccourci est comparé à la recherche complète sur des suites d'accès et
   de changements de l'UTLB tirés au hasard (réponse et MMUCR.URC) ;
 - le vrai répartiteur généré doit refuser un code modifié, une page déplacée
   ou retirée, quelle que soit l'origine de l'écriture.
Chaque défaut volontaire (MUTATIONS) doit faire échouer l'essai. Blocs
extraits tels quels de sh4_cpu.c ; code synthétique, aucun jeu."""
from pathlib import Path
import os, struct, subprocess, sys, tempfile, unittest
import apprentissage as learning
from replaced_boot import write_boot_signatures
from test_mmu import load_tool, extract_function

LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'
CORE = (LAB / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')


def block(first, last):
    start = CORE.index(first)
    return CORE[start:CORE.index(last, start)]


MMU = block('/* MMU primitives:', '/* End MMU primitives. */')
MEMO = block('/* ========== Gardes prouvées', '/* Instruction-address errors occur')

HEAD = r'''
#define SH4_GUARD_MEMO_IMPLEMENTATION
#include "recompiler/sh4_guard_memo.h"
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <windows.h>
static int line;
#define CHECK(x) do{if(!(x)){fprintf(stderr,"FAIL ligne %d (etape %d): %s\n",__LINE__,line,#x);exit(1);}}while(0)
'''

FUZZ = HEAD + '#include "mmu.c"\n' + r'''
static uint32_t seed=1;
static uint32_t rnd(uint32_t n){seed=seed*1664525u+1013904223u;return (seed>>8)%n;}
int main(void){
    static SH4CPU c;static unsigned long long hits,oks,faults,doubles,direct;
    c.ram_size=16u<<20;c.ram_mask=c.ram_size-1;c.ram=calloc(1,c.ram_size);
    sh4_mmu_cache_bind(&c);
    static const uint32_t sizes[4]={0x00u,0x10u,0x80u,0x90u};
    for(unsigned round=0;round<400;round++){
        seed=round*7919u+1;memset(c.utlb_addr,0,sizeof c.utlb_addr);memset(c.utlb_data1,0,sizeof c.utlb_data1);
        sh4_mmu_cache_flush();c.sr=0;c.mmucr=1|(rnd(2)?rnd(64)<<18:0);c.pteh=0;
        for(line=0;line<3000;line++){
            uint32_t va=(rnd(3)?0x00400000u:0x00500000u)+rnd(40)*1024u;
            unsigned op=rnd(90);
            if(op<3){ /* LDTLB, surtout des pages de 4 Ko */
                unsigned sz=rnd(8)?1:rnd(4);uint32_t sr=c.sr,asid=c.pteh&255u;
                c.sr|=SR_MD;c.pteh=(va&0xfffffc00u)|rnd(3);
                c.ptel=(0x0c000000u+rnd(64)*1024u*(sz==0?1:sz==1?4:64))|(rnd(12)?0x100u:0)|sizes[sz]|(rnd(4)<<5)|(rnd(3)?4u:0)|(rnd(5)?0:2u);
                c.ptel&=0x1ffffdffu;
                if(rnd(2))c.mmucr=(c.mmucr&~0xfc00u)|(rnd(12)<<10);
                sh4_ldtlb(&c);c.sr=sr;c.pteh=asid;
            } else if(op==3){unsigned i=rnd(64);mmu_utlb_addr_write(&c,0xf6000000u|(i<<8),(va&0xfffffc00u)|(rnd(3)?0x100u:0)|(rnd(2)<<9)|rnd(3));}
            else if(op==4){unsigned i=rnd(64);mmu_utlb_data_write(&c,i,(c.utlb_data1[i]^(1u<<rnd(8)))|(rnd(3)?0x100u:0));}
            else if(op==5)c.pteh=rnd(3);
            else if(op==6)c.sr^=SR_MD;
            else if(op==7)c.mmucr^=0x100u;
            else if(op==8&&!rnd(3)){uint32_t v=c.mmucr|4u,sr=c.sr;c.sr|=SR_MD;mmu_register(&c,0xff000010u,1,&v);c.sr=sr;}
            else {
                Sh4MmuAccess access=(Sh4MmuAccess)rnd(3);uint32_t addr=va+(rnd(256)*4u),expected=0;
                SH4CPU shadow=c;
                Sh4MmuResult result=sh4_mmu_translate(&shadow,addr,access,&expected);
                MmuCacheSlot *slot=mmu_cache_find(&c,addr);
                int usable=slot&&(access!=SH4_MMU_WRITE||slot->writable);
                if(result!=SH4_MMU_OK){
                    CHECK(!usable);
                    CHECK(!mmu_cache_ram(&c,addr,4,access==SH4_MMU_WRITE));
                    c.mmucr=shadow.mmucr;faults++;doubles+=result==SH4_MMU_MULTIPLE_HIT;continue;
                }
                if(usable)hits++;
                oks++;
                if(rnd(2)&&access!=SH4_MMU_INSTRUCTION){
                    SH4CPU before=c;uint8_t *p=mmu_cache_ram(&c,addr,4,access==SH4_MMU_WRITE);
                    if(p){CHECK(p==c.ram+(expected&c.ram_mask));CHECK(c.mmucr==shadow.mmucr);direct++;continue;}
                    CHECK(c.mmucr==before.mmucr);
                }
                CHECK(mmu_resolve(&c,addr,access)==expected);
                CHECK(c.mmucr==shadow.mmucr);
            }
        }
    }
    printf("acces=%llu raccourcis=%llu directs=%llu defauts=%llu doubles=%llu\n",oks,hits,direct,faults,doubles);
    CHECK(oks>100000&&hits>50000&&direct>10000&&faults>10000&&doubles>1000);
    return 0;
}
'''

# Fonction de 5 Ko et plus : elle commence en 0x8C010800 et finit trois pages
# de 4 Ko plus loin ; sous MMU, chacune peut être projetée ailleurs.
PROBE = HEAD + '#include "mmu.c"\n#include "memo.c"\n' + r'''
uint32_t sh4_reloc,sh4_sp_loads,sh4_unresolved_count,sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
void sh4_rts_completed(SH4CPU*c){(void)c;}
static unsigned calls,replaced,unresolved;
static uint32_t observed_reloc;
bool sh4_bios_syscall(SH4CPU*c){(void)c;return false;}
bool sh4_stubbed_function(uint32_t a,uint32_t*v){(void)a;(void)v;return false;}
int sh4_handle_instruction_exception(SH4CPU*c){(void)c;return 0;}
void phantom_stack_switched(SH4CPU*c,uint32_t a,uint32_t b,int d){(void)c;(void)a;(void)b;(void)d;abort();}
void phantom_replaced_boot(SH4CPU*c){(void)c;replaced++;}
void phantom_unresolved(SH4CPU*c){(void)c;unresolved++;}
void (*phantom_learned_function(SH4CPU*c,uint32_t a))(SH4CPU*){(void)c;(void)a;return 0;}
void (*phantom_learned_virtual(SH4CPU*c,uint32_t*k))(SH4CPU*){(void)c;(void)k;return 0;}
void func_8C010800(SH4CPU*c){(void)c;calls++;observed_reloc=sh4_reloc;}
void sh4_call_indirect(SH4CPU*);
uint64_t phantom_original_compared_bytes(void);
extern const unsigned char body[];extern const unsigned body_size;
static SH4CPU c;
static void map(unsigned i,uint32_t va,uint32_t pa){
    uint32_t keep=c.pteh;c.pteh=va|(keep&255u);c.ptel=pa|0x174u;
    c.mmucr=(c.mmucr&~0xfc00u)|(i<<10);uint32_t sr=c.sr;c.sr|=SR_MD;sh4_ldtlb(&c);c.sr=sr;c.pteh=keep;
}
static void unmap(unsigned i){mmu_utlb_data_write(&c,i,0);}
/* 1 : la traduction a tourné ; 0 : refusée. */
static int run(uint32_t pc){unsigned a=calls,b=unresolved;sh4_reloc=0x55;c.pc=pc;sh4_call_indirect(&c);
    CHECK(sh4_reloc==0x55);CHECK((calls-a)+(unresolved-b)==1);return calls-a;}
static uint32_t walk_from,walk_to;static unsigned walks;
static int walk(SH4CPU*cpu,uint32_t a,uint32_t*p){(void)cpu;walks++;if((a&~4095u)!=walk_from)return 0;*p=walk_to|(a&4095u);return 1;}
static void restore(void){memcpy(c.ram+0x10800,body,body_size);}
int main(void){
    c.sr=SR_MD;c.ram_size=16u<<20;c.ram_mask=c.ram_size-1;
    c.ram=memo_allocate_ram(&c,c.ram_size);CHECK(c.ram);sh4_mmu_cache_bind(&c);restore();
    const int memo=!getenv("PHANTOM_GUARD_MEMO_DISABLE")&&!getenv("PHANTOM_GUARD_MEMO_CHECK");
    /* 1. MMU coupée : une preuve, puis des reprises sans rien recomparer. */
    line=1;CHECK(run(0x8c010800u)&&!observed_reloc);
    uint64_t compared=phantom_original_compared_bytes();CHECK(compared>=body_size);
    for(int i=0;i<100;i++)CHECK(run(0x8c010800u)&&!observed_reloc);
    if(memo){CHECK(phantom_original_compared_bytes()==compared);CHECK(g_memo_stats.hit==100);}
    /* 2. Chaque octet du code, changé par le moteur lui-même (copie, DMA). */
    line=2;
    for(unsigned at=0;at<body_size;at+=at<64||at>body_size-64?1:61){
        c.ram[0x10800+at]^=0x40;CHECK(!run(0x8c010800u));CHECK(!run(0x8c010800u));
        c.ram[0x10800+at]^=0x40;CHECK(run(0x8c010800u));CHECK(run(0x8c010800u));
    }
    /* 3. Une donnée voisine, dans la même page : le code est toujours bon. */
    line=3;for(int i=0;i<50;i++){c.ram[0x10000]=(uint8_t)i;CHECK(run(0x8c010800u));CHECK(c.ram[0x10000]==i);}
    /* 4. Page écrite sans arrêt : jamais de mauvaise réponse. */
    line=4;for(int i=0;i<200;i++){c.ram[0x11000]^=1;CHECK(run(0x8c010800u)==(i&1));}
    /* 5. MMU : les trois pages du code, puis la deuxième ailleurs. */
    line=5;c.ram=c.ram;
    memset(g_page_hot_until,0,sizeof g_page_hot_until);
    c.pteh=7;c.mmucr=1;
    map(0,0x00400000u,0x0c010000u);map(1,0x00401000u,0x0c011000u);map(2,0x00402000u,0x0c012000u);
    for(int i=0;i<20;i++)CHECK(run(0x00400800u)&&observed_reloc==0x00400800u-0x8c010800u);
    if(memo){uint64_t h=g_memo_stats.hit;CHECK(run(0x00400800u));CHECK(g_memo_stats.hit==h+1);}
    line=6;map(1,0x00401000u,0x0c051000u);                       /* vide */
    CHECK(!run(0x00400800u));CHECK(!run(0x00400800u));
    memcpy(c.ram+0x51000,c.ram+0x11000,4096);CHECK(run(0x00400800u));CHECK(run(0x00400800u));
    c.ram[0x51010]^=2;CHECK(!run(0x00400800u));c.ram[0x51010]^=2;CHECK(run(0x00400800u));
    map(1,0x00401000u,0x0c011000u);CHECK(run(0x00400800u));
    /* 7. Page absente de l'UTLB : la table du système, relue à chaque fois. */
    line=7;unmap(1);CHECK(!run(0x00400800u));
    sh4_mmu_walk_hook=walk;walk_from=0x00401000u;walk_to=0x0c011000u;
    CHECK(run(0x00400800u));unsigned w=walks;CHECK(run(0x00400800u));CHECK(walks>w);
    walk_to=0x0c060000u;CHECK(!run(0x00400800u));CHECK(!run(0x00400800u));
    walk_to=0x0c011000u;CHECK(run(0x00400800u));
    walk_from=0;CHECK(!run(0x00400800u));walk_from=0x00401000u;CHECK(run(0x00400800u));
    sh4_mmu_walk_hook=NULL;CHECK(!run(0x00400800u));
    map(1,0x00401000u,0x0c011000u);CHECK(run(0x00400800u));
    /* 8. Autre processus (ASID) : sa deuxième page est différente. */
    line=8;c.pteh=9;map(3,0x00400000u,0x0c010000u);map(4,0x00401000u,0x0c060000u);map(5,0x00402000u,0x0c012000u);
    CHECK(!run(0x00400800u));c.pteh=7;CHECK(run(0x00400800u));c.pteh=9;CHECK(!run(0x00400800u));c.pteh=7;
    /* 9. Écriture par une autre adresse virtuelle (raccourci des accès). */
    line=9;map(6,0x00700000u,0x0c011000u);CHECK(run(0x00400800u));
    CHECK(mmu_resolve(&c,0x00700020u,SH4_MMU_WRITE)==0x0c011020u);
    uint8_t *p=mmu_cache_ram(&c,0x00700020u,4,1);CHECK(p==c.ram+0x11020);
    *p^=1;CHECK(!run(0x00400800u));*p^=1;CHECK(run(0x00400800u));
    CHECK(!g_memo_stats.differ);
    printf("OK reprises=%llu ecritures=%llu\n",(unsigned long long)g_memo_stats.hit,(unsigned long long)g_memo_stats.fault);
    return 0;
}
'''

# (nom, essai, bloc, texte, remplacement) : chacun doit être vu.
MUTATIONS = (
    ('asid-oublie', 'fuzz', 'mmu', ' | ((cpu->pteh & 255u) << 20)', ''),
    ('mode-oublie', 'fuzz', 'mmu', ' | (((cpu->sr >> 30) & 1u) << 28)', ''),
    ('sv-oublie', 'fuzz', 'mmu', '\n         | (((cpu->mmucr >> 8) & 1u) << 29)', ''),
    ('entree-non-verifiee', 'fuzz', 'mmu', 'cpu->utlb_addr[slot->index] != slot->address || cpu->utlb_data1[slot->index] != slot->data', '0'),
    ('nouvelle-entree-ignoree', 'fuzz', 'mmu', 'mmu_cache_changed(cpu, index);', ';'),
    ('grande-page-ignoree', 'fuzz', 'mmu', 'sh4_mmu_cache_flush(); /* 64 Ko, 1 Mo */', ';'),
    ('double-ignoree', 'fuzz', 'mmu', 'if (index >= 0 || !sz) return;', 'if (index >= 0) continue; if (!sz) return;'),
    ('page-1k-gardee', 'fuzz', 'mmu', 'if (index >= 0 || !sz) return;', 'if (index >= 0) return;'),
    ('premiere-ecriture', 'fuzz', 'mmu', '(data & 0x20u) && (data & 4u)', '(data & 0x20u)'),
    ('lecture-seule', 'fuzz', 'mmu', '(data & 0x20u) && (data & 4u)', '(data & 4u)'),
    ('urc-fige', 'fuzz', 'mmu', '            mmu_advance_urc(cpu);\n            return slot->physical | (addr & 4095u);', '            return slot->physical | (addr & 4095u);'),
    ('version-figee', 'probe', 'memo', '    g_page_version[page]++;\n', ''),
    ('version-non-relue', 'probe', 'memo', 'g_page_version[page->page] != page->version', '0'),
    ('pages-non-relues', 'probe', 'memo', '!page->direct && !memo_page_in_place(cpu, page)', '0'),
    ('systeme-non-relu', 'probe', 'memo', 'if (physical != wanted + (part << 10)) return 0;', ''),
    ('premiere-page-seule', 'probe', 'memo', 'i == g_proof.count) {', 'i == g_proof.count && !g_proof.count) {'),
    ('trop-de-pages', 'probe', 'memo', 'slot->count = g_proof.count;', 'slot->count = 1;'),
    ('version-notee-trop-tard', 'probe', 'memo', 'g_proof.page[i].version = g_page_version[page];', 'g_proof.page[i].version = g_page_version[page] + 1u;'),
)


@unittest.skipUnless(sys.platform == 'win32' and CLANG.is_file(), 'compilateur natif et protection de pages Windows requis')
class GardesMemorisees(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory(prefix='phantom-gardes-', ignore_cleanup_errors=True)
        cls.addClassCleanup(work.cleanup)
        cls.stage = Path(work.name).resolve()
        cls.env = {k: v for k, v in os.environ.items() if not k.startswith('PHANTOM_GUARD')}
        src, inc = cls.stage / 'src/game', cls.stage / 'include/game'
        src.mkdir(parents=True); inc.mkdir(parents=True)
        body = struct.pack('<' + 'H' * 5002, *([0x8900, 0x0009] * 2500), 0x000B, 0x0009)
        boot = b'\0' * 0x800 + body
        compiler = load_tool('static_recompile').SH4Recompiler(boot)
        compiler.guarded_native_calls = True
        compiler.functions = {0x8C010800: {'end': 0x8C010800 + len(body)}}
        compiler.recompile_all(str(src))
        compiler.generate_header(str(inc / 'game_functions.h'))
        compiler.generate_dispatch_table(str(src / 'dispatch_table.c'))
        learning.patch_dispatch(cls.stage)
        write_boot_signatures(cls.stage, boot)
        cls.sources = [src / 'dispatch_table.c', src / 'boot_signatures.c', cls.stage / 'body.c']
        cls.sources[2].write_text(f'const unsigned body_size={len(body)}u;\nconst unsigned char body[]={{'
                                  + ','.join(map(str, body)) + '};\n', encoding='utf-8')

    def build(self, essai, name, mmu=MMU, memo=MEMO, level='-O2'):
        folder = self.stage / name
        folder.mkdir()
        (folder / 'mmu.c').write_text(mmu, encoding='utf-8')
        (folder / 'memo.c').write_text(memo, encoding='utf-8')
        (folder / 'essai.c').write_text(FUZZ if essai == 'fuzz' else PROBE, encoding='utf-8')
        exe = folder / 'essai.exe'
        run = subprocess.run([str(CLANG), '-std=gnu11', level, '-w', '-I' + str(folder), '-I' + str(self.stage / 'include'),
                              '-I' + str(LAB / 'dcrecomp/include'), str(folder / 'essai.c'),
                              *([] if essai == 'fuzz' else map(str, self.sources)), '-o', str(exe)],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return exe

    def execute(self, exe, **env):
        return subprocess.run([str(exe)], capture_output=True, text=True, timeout=120, env=dict(self.env, **env))

    def test_raccourci_identique_a_la_recherche_complete(self):
        for level in ('-O0', '-O2'):
            with self.subTest(level=level):
                run = self.execute(self.build('fuzz', 'fuzz' + level, level=level))
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_repartiteur_refuse_tout_code_change(self):
        for level in ('-O0', '-O2'):
            exe = self.build('probe', 'probe' + level, level=level)
            for env in ({}, {'PHANTOM_GUARD_MEMO_DISABLE': '1'}, {'PHANTOM_GUARD_MEMO_CHECK': '1'}):
                with self.subTest(level=level, env=env):
                    run = self.execute(exe, **env)
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                    self.assertNotIn('ECART', run.stderr)

    def test_defauts_volontaires_vus(self):
        for essai in ('fuzz', 'probe'):     # sans défaut, les deux réussissent
            run = self.execute(self.build(essai, 'temoin-' + essai))
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        for name, essai, which, old, new in MUTATIONS:
            with self.subTest(mutation=name):
                text = {'mmu': MMU, 'memo': MEMO}[which]
                self.assertIn(old, text)
                run = self.execute(self.build(essai, name, **{which: text.replace(old, new)}))
                self.assertNotEqual(run.returncode, 0, name + ' : défaut non détecté\n' + run.stdout)
                self.assertIn('FAIL ligne', run.stderr)
                self.assertNotIn('oks>', run.stderr)     # une vraie mauvaise réponse, pas la couverture

    def test_tous_les_acces_passent_par_le_meme_controle(self):
        """Les cinq accès essaient le raccourci, la sonde des 256 lectures reste au chemin complet."""
        for name, kind in (('uint8_t sh4_read8(', 'READ(uint8_t)'), ('uint16_t sh4_read16(', 'READ(uint16_t)'),
                           ('static uint32_t sh4_read32_impl(', 'READ(uint32_t)'), ('void sh4_write8(', 'WRITE(uint8_t)'),
                           ('void sh4_write16(', 'WRITE(uint16_t)'), ('void sh4_write32(', 'WRITE(uint32_t)')):
            self.assertIn('MMU_CACHE_' + kind, extract_function(CORE, name + 'SH4CPU *cpu, uint32_t addr'))
        self.assertIn('if ((g_read_seq + 1u) & 0xFFu)', CORE)
        self.assertIn('if (sh4_fast_writes > 0) {', CORE)


if __name__ == '__main__':
    unittest.main(verbosity=2)
