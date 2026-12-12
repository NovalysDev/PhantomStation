"""Code appris retrouvé quelle que soit la place physique des pages Windows CE.

Windows CE ne pose pas les pages d'un module au même endroit de la mémoire
physique d'un lancement à l'autre (les défauts de page n'arrivent pas dans le
même ordre). Sega Rally 2 avait 0x00099A8C en 0x8CE7CA8C à un essai, en
0x8CE7AA8C à un autre (02/12/2026) : le code appris dans une disposition
n'était pas retrouvé dans l'autre. Le répartiteur essaie maintenant la même
adresse virtuelle dans chaque disposition apprise (phantom_learned_virtual) ;
la garde complète, qui relit les octets par l'adresse virtuelle, reste seule
juge. Code SH-4 synthétique, vraie MMU de sh4_cpu.c ; aucun jeu."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / 'dcrecomp/tools'), str(HERE)]
import emission_identity as identity
import apprentissage as learning
import test_complete_guards as gardes

BASE = gardes.BASE
VIRTUEL = 0x01C40000


class Generation(unittest.TestCase):
    def test_la_table_porte_la_disposition_des_seuls_blocs_virtuels(self):
        blocs = [{'base': 0x8CE7B000, 'data': b'\x09\x00' * 0x800, 'virtuel': 0x00098000},
                 {'base': 0x8C200000, 'data': b'\x09\x00' * 16}]   # vu en ligne : aucune disposition
        with tempfile.TemporaryDirectory(prefix='phantom-dispositions-') as dossier:
            stats = learning.write_learned_table(Path(dossier), [], blocs)
            texte = (Path(dossier) / 'src/game/learned_table.c').read_text(encoding='utf-8')
            sans = learning.write_learned_table(Path(dossier), [])
            vide = (Path(dossier) / 'src/game/learned_table.c').read_text(encoding='utf-8')
        self.assertEqual((stats['virtual_layouts'], sans['virtual_layouts']), (1, 0))
        self.assertIn('    {0x00098000u,0x8CE7B000u,0x1000u},\n', texte)
        self.assertIn('#define LAYOUT_COUNT 1u', texte)
        self.assertIn('#define LAYOUT_COUNT 0u', vide)
        for t in (texte, vide):
            self.assertEqual(t.count('void (*phantom_learned_virtual(SH4CPU *cpu,uint32_t *key))(SH4CPU*) {'), 1)

    def test_une_disposition_impossible_est_refusee(self):
        for mauvaise in ((0x8C010000, BASE, 0x100),        # P1 : pas une adresse virtuelle
                         (VIRTUEL, 0x0C010000, 0x100),     # place hors de P1
                         (VIRTUEL, BASE, 0),
                         (VIRTUEL, 0x8CFFFF00, 0x200)):    # déborde de la RAM
            with self.subTest(mauvaise=[hex(v) for v in mauvaise]), self.assertRaises(ValueError):
                identity.layout_source([mauvaise])

    def test_le_repartiteur_essaie_les_dispositions_apres_la_place_physique(self):
        # Neuf, ou déjà relié au code appris avant ce correctif : la recherche
        # est ajoutée une fois, dans la sélection et dans la copie du résolveur
        # terminal, juste après la recherche par la place physique.
        variant = gardes.program(gardes.words(0xE007, 0x000B, 0x0009), 'main', guarded=True)
        with tempfile.TemporaryDirectory(prefix='phantom-dispositions-') as dossier:
            etape = Path(dossier)
            source = etape / 'src/game/dispatch_table.c'
            source.parent.mkdir(parents=True)
            variant['compiler'].generate_dispatch_table(str(source))
            learning.patch_dispatch(etape)
            neuf = source.read_text(encoding='utf-8')
            ancien = neuf.replace(learning.VIRTUAL_LOOKUP, '').replace(learning.VIRTUAL_DECLARATION, '')
            self.assertNotIn('phantom_learned_virtual', ancien)
            source.write_text(ancien, encoding='utf-8', newline='\n')
            learning.patch_dispatch(etape)
            repris = source.read_text(encoding='utf-8')
            learning.patch_dispatch(etape)
            encore = source.read_text(encoding='utf-8')
        self.assertEqual(neuf.count(learning.LEARNED_LOOKUP + learning.VIRTUAL_LOOKUP), 2)
        self.assertEqual(neuf.count(learning.VIRTUAL_LOOKUP), 2)
        self.assertEqual(neuf.count(learning.VIRTUAL_DECLARATION), 1)
        self.assertEqual(repris, neuf)
        self.assertEqual(encore, neuf)


def primitives_mmu():
    source = (HERE / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')
    parties = ['#if defined(__SSE2__)\n#include <emmintrin.h>\n#endif']
    for signature in ('static int mmu_matches(', 'static __attribute__((noinline)) Sh4MmuResult mmu_lookup_scalar(',
                      'static __attribute__((noinline)) uint64_t mmu_refine_candidates(',
                      'static Sh4MmuResult mmu_lookup(', 'Sh4MmuResult sh4_mmu_translate('):
        debut = source.index(signature)
        fin = source.index('{', debut) + 1
        profondeur = 1
        while profondeur:
            profondeur += (source[fin] == '{') - (source[fin] == '}')
            fin += 1
        fonction = source[debut:fin]
        if 'mmu_refine_candidates(' in signature:
            fonction = '#if defined(__SSE2__)\n' + fonction + '\n#endif'
        parties.append(fonction)
    return '\n'.join(parties)


@unittest.skipUnless(gardes.CLANG.is_file(), 'compilateur natif requis')
class Execution(unittest.TestCase):
    def setUp(self):
        temporaire = gardes.ROOT / 'work/dreamcast-guard-tests'
        temporaire.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix='native-layout-', dir=temporaire)
        self.folder = Path(self.temporary.name)
        assert self.folder.resolve().is_relative_to(temporaire.resolve())
        self.addCleanup(gardes.cleanup_temporary, self.temporary)

    def natif(self, appris, original, dispositions, corps):
        table, _ = identity.table_source(appris['entries'], appris['registry'], dispositions)
        (self.folder / 'table.c').write_text(table, encoding='utf-8')
        texte_original, _ = identity.original_table_source(original['registry'])
        (self.folder / 'original.c').write_text(texte_original, encoding='utf-8')
        variantes = (appris, original)
        prototypes = ''.join('void ' + e['name'] + '(SH4CPU*);\n' for v in variantes for e in v['registry']['entries'])
        tableaux = '\n'.join('static const unsigned char data_%d[]={%s};' % (i, ','.join(map(str, v['data'])))
                             for i, v in enumerate(variantes))
        sources = '\n'.join(s for v in variantes for s in v['sources'])
        repartiteur = gardes.CompleteNativeGuards.dispatcher(self, original)
        principal = r'''
int main(void){
    SH4CPU c={0};c.ram_size=16u<<20;c.ram=calloc(1,c.ram_size);CHECK(c.ram);
''' + corps + r'''
    puts("PASS dispositions");free(c.ram);return 0;
}
'''
        (self.folder / 'test.c').write_text(gardes.PRE + prototypes + primitives_mmu() + '\n' + tableaux + '\n'
                                            + sources + '\n' + repartiteur + '\n' + principal, encoding='utf-8')
        exe = self.folder / 'test.exe'
        env = dict(os.environ, TEMP=str(self.folder), TMP=str(self.folder))
        construit = subprocess.run([str(gardes.CLANG), '-std=c11', '-O0', '-I' + str(HERE / 'dcrecomp/include'),
                                    str(self.folder / 'test.c'), str(self.folder / 'table.c'),
                                    str(self.folder / 'original.c'), '-o', str(exe)],
                                   capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(construit.returncode, 0, construit.stdout + construit.stderr)
        lance = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(lance.returncode, 0, lance.stdout + lance.stderr)
        self.assertIn('PASS dispositions', lance.stdout)

    def test_le_code_appris_dans_une_disposition_sert_dans_une_autre(self):
        # mov #1,r1 ; 518 nop ; mov #7,r0 ; rts ; nop : la fonction traverse la
        # limite de deux pages de 1 Ko, comme une fonction de module.
        data = gardes.words(0xE101, *([9] * 518), 0xE007, 0x000B, 0x0009)
        appris = gardes.program(data, 'learned', {BASE: {'end': BASE + len(data)}}, guarded=True, relocatable=True)
        # Programme principal sans rien à ces adresses-là.
        original = gardes.program(gardes.words(0xE009, 0x000B, 0x0009), 'boot', guarded=True)
        self.natif(appris, original, [(VIRTUEL, BASE, len(data))], r'''
    /* Apprise : virtuel 0x01C40000 en 0x0C010000. Ce lancement-ci : mêmes
     * octets, pages posées en 0x0C090000 puis 0x0C0A0000. */
    memcpy(c.ram+0x90000,data_0,1024);memcpy(c.ram+0xA0000,data_0+1024,sizeof data_0-1024);
    c.pc=0x01c40000u;c.mmucr=1u|(12u<<10);c.pteh=3;c.tea=0x111;c.expevt=0x222;
    c.utlb_addr[0]=0x01c40103u;c.utlb_data1[0]=0x0c090040u;
    c.utlb_addr[1]=0x01c40503u;c.utlb_data1[1]=0x0c0a0040u;
    uint32_t saved_mmucr=c.mmucr;
    CHECK(!phantom_learned_function(&c,0x8c090000u));
    uint32_t key=0x8c090000u;
    CHECK(phantom_learned_virtual(&c,&key)==learned_func_8C010000&&key==0x8c010000u);
    CHECK(c.mmucr==saved_mmucr&&c.pteh==3&&c.tea==0x111&&c.expevt==0x222&&c.pc==0x01c40000u);
    /* Par le répartiteur : choisie, exécutée avec sh4_reloc = pc - place traduite. */
    c.pr=0x01c41234u;sh4_call_indirect(&c);
    CHECK(c.r[0]==7&&c.r[1]==1&&!unresolved_calls);
    /* Un octet de la seconde page change : aucune disposition ne passe. */
    c.pc=0x01c40000u;c.ram[0xA0000+8]^=255;key=0x8c090000u;
    CHECK(!phantom_learned_virtual(&c,&key)&&key==0x8c090000u);
    c.r[0]=0;c.r[1]=0;sh4_call_indirect(&c);CHECK(c.r[0]==0&&c.r[1]==0&&unresolved_calls==1);
    c.ram[0xA0000+8]^=255;
    /* Le même module vu dans l'emplacement de 32 Mo de son processus. */
    c.utlb_addr[2]=0x07c40103u;c.utlb_data1[2]=0x0c090040u;
    c.utlb_addr[3]=0x07c40503u;c.utlb_data1[3]=0x0c0a0040u;
    c.pc=0x07c40000u;key=0x8c090000u;
    CHECK(phantom_learned_virtual(&c,&key)==learned_func_8C010000&&key==0x8c010000u);
    /* Hors de la disposition, code P1, MMU coupée : rien. */
    c.pc=0x01c40000u+sizeof data_0;key=0;CHECK(!phantom_learned_virtual(&c,&key));
    c.pc=0x8c090000u;key=0;CHECK(!phantom_learned_virtual(&c,&key));
    c.pc=0x01c40000u;c.mmucr=0;key=0;CHECK(!phantom_learned_virtual(&c,&key));
''')


if __name__ == '__main__':
    unittest.main()
