"""Real BIOS PIO copies must retain physical disc provenance for learning.

Synthetic sectors, actual MMU primitives and actual C learning recorder.
No game, ROM, public archive or personal cache is used.
"""
from pathlib import Path
import ast,os,subprocess,tempfile,unittest
import apprentissage as learn
LAB=Path(__file__).resolve().parent
CLANG=LAB.parents[1]/'toolchain/bin/clang.exe'

def replace_function(text,signature,replacement):
    start=text.index(signature);end=text.index('{',start)+1;depth=1
    while depth:
        depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[:start]+replacement+text[end:]

BODY=r'''
void phantom_unresolved(SH4CPU*);
void phantom_learn_set_boot(uint32_t);
void phantom_learn_note_gd(uint32_t,uint32_t);
/* No prior translations: this fixture records newly loaded disc code. */
int phantom_learned_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
int phantom_original_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
static uint32_t request(SH4CPU*c,uint32_t a,uint32_t b,uint32_t op){
 c->r[4]=a;c->r[5]=b;call(c,BIOS_ENTRY_GDROM2,op);return c->r[0];
}
int main(int argc,char**argv){
 if(argc!=2)return 2;unsigned mode=(unsigned)atoi(argv[1]);
 SH4CPU c={0};active_cpu=&c;c.ram=ram;c.ram_size=sizeof ram;c.ram_mask=sizeof ram-1;c.pr=0x8c123456;c.sr=SR_MD;
 sh4_bios_install_vectors(&c);call(&c,BIOS_ENTRY_GDROM2,3);phantom_learn_set_boot(0x10000);
 /* The leaf intentionally has no stack prologue or return in its first 16 bytes. */
 for(unsigned i=0x3ff00;i<0x41000;i+=2){ram[i]=1;ram[i+1]=0xe0;}
 if(mode==7 || mode==8){
  phantom_learn_note_gd(0x8c040000u,0x1000u);c.pc=0x8c040000u;phantom_unresolved(&c);
  if(mode==7){assert(!remove(getenv("PHANTOM_DC_LEARN_DIR")));}
  else{char path[1024];snprintf(path,sizeof path,"%s/bloc-000.bin",getenv("PHANTOM_DC_LEARN_DIR"));assert(!_rmdir(path));}
  c.pc=0x8c040000u;phantom_unresolved(&c);return 0;
 }
 if(mode>=9){
  sh4_write32(&c,0x8c003000,mode>=11?UINT32_MAX:45166u);
  sh4_write32(&c,0x8c003004,mode==10?0x200000u:mode>=11?2u:1u);
  sh4_write32(&c,0x8c003008,0x0c040000u);
  if(mode==9){
   c.mmucr=1;c.pteh=0x0c040007u;c.ptel=0x0c080164u;sh4_ldtlb(&c);
  }else fail_sector=1; /* invalid ranges must be rejected before any read */
  uint32_t id=request(&c,mode==12?39u:17u,0x8c003000,0);
  if(mode>=10){
   assert(read_count==0 && dma_completions==0);
   assert(request(&c,id,0x8c003200u,1)==1u);
   assert((int)request(&c,id,0x8c003200u,1)==-1);return 0;
  }
  assert(ram[0x40000]==1 && ram[0x80000]==0);
  c.pc=0x8c040000u;phantom_unresolved(&c);return 0;
 }
 if(mode==2){
  for(unsigned i=0;i<512;i++)phantom_learn_note_gd(0x8c040000u+i*32u,32);
  c.pc=0x8c040000;phantom_unresolved(&c);return 0;
 }
 uint32_t dest=0x8c040000;
 if(mode==1 || mode==4 || mode==5 || mode==6){
  const uint32_t physical[]={0x0c040000u,0x0c080000u,0x0c060000u,0x0c0a0000u};
  uint32_t virtual_base=mode==5 ? 0x0c100000u : 0x00100000u;
  for(unsigned i=0;i<4;i++){
   c.mmucr=1u|(i<<10);c.pteh=(virtual_base+i*1024u)|7u;c.ptel=physical[i]|0x164u;sh4_ldtlb(&c);
   memset(ram+physical[i]-0x0c000000u,0,1024);
   if(mode==6)break; /* following page faults after 256 committed bytes */
  }
  c.mmucr=1;dest=virtual_base+0x300u;
 }
 sh4_write32(&c,0x8c003000,45166);sh4_write32(&c,0x8c003004,2);
 if(mode==6){
  uint32_t id=request(&c,39,0x8c003000,0);
  sh4_write32(&c,0x8c003100,dest);sh4_write32(&c,0x8c003104,2048);
  trap_active=1;
  if(!setjmp(write_fault)){request(&c,id,0x8c003100,12);return 6;}
  trap_active=0;c.pc=dest;phantom_unresolved(&c);return 0;
 }
 if(mode>=3){
  sh4_write32(&c,0x8c003004,1);sh4_write32(&c,0x8c003008,dest);
  request(&c,16,0x8c003000,0);
 }else{
  uint32_t id=request(&c,39,0x8c003000,0);
  sh4_write32(&c,0x8c003100,dest);sh4_write32(&c,0x8c003104,2048);
  if((int)request(&c,id,0x8c003100,12))return 3;
 }
 if(mode==0 || mode==3){c.pc=dest;phantom_unresolved(&c);}
 else {
  const uint32_t targets[]={dest,dest+0x100u,dest+0x500u};
  for(unsigned i=0;i<3;i++){c.pc=targets[i];phantom_unresolved(&c);}
  assert(ram[0x40300]==1 && ram[0x80000]==1 && ram[0x60000]==1);
 }
 return 0;
}
'''

@unittest.skipUnless(CLANG.is_file(),'native clang required')
class PioLearningOrigin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix='pio-learning-origin-');cls.addClassCleanup(cls.temp.cleanup)
        cls.root=Path(cls.temp.name)
        tree=ast.parse((LAB/'test_bios_gd2.py').read_text(encoding='utf-8'))
        harness=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign)
                     and any(isinstance(t,ast.Name) and t.id=='HARNESS' for t in n.targets))
        prefix=harness[:harness.index('int main(void) {')]
        prefix=prefix.replace('static size_t offset(', 'static SH4CPU *active_cpu;\nstatic jmp_buf write_fault;\nstatic int trap_active;\nstatic size_t offset(')
        prefix=prefix.replace('uint32_t phys=address & 0x1fffffffu;', '''uint32_t phys=address & 0x1fffffffu;
    if(active_cpu && (active_cpu->mmucr&1u) && (address<0x80000000u || address>=0xc0000000u)) {
        Sh4MmuResult mapped=sh4_mmu_translate(active_cpu,address,SH4_MMU_WRITE,&phys);
        if(mapped!=SH4_MMU_OK && trap_active)longjmp(write_fault,1);
        assert(mapped==SH4_MMU_OK);
    }''')
        prefix=replace_function(prefix,'void phantom_learn_note_gd(', '')
        if 'Sh4MmuResult sh4_mmu_translate(' in prefix:
            prefix=replace_function(prefix,'Sh4MmuResult sh4_mmu_translate(', '')
        prefix=replace_function(prefix,'int pal_chd_sector(', '''int pal_chd_sector(uint32_t lba,unsigned char out[2048]) {
    (void)lba;++read_count;if(fail_sector)return -1;for(unsigned i=0;i<2048;i+=2){out[i]=1;out[i+1]=0xe0;}return 0;
}''')
        core=(LAB/'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')
        start=core.index('/* MMU primitives:');end=core.index('/* End MMU primitives. */',start)+len('/* End MMU primitives. */')
        source=cls.root/'origin.c';source.write_text('#include <stdlib.h>\n#include <setjmp.h>\n#include <direct.h>\n'+prefix+core[start:end]+BODY,encoding='utf-8')
        cls.exe=cls.root/'origin.exe'
        built=subprocess.run([str(CLANG),'-std=c11','-O1','-I'+str(LAB/'dcrecomp/include'),
            '-I'+str(LAB/'pal-prototype'),str(source),str(LAB/'pal-prototype/dc_bios.c'),
            str(LAB/'pal-prototype/learn.c'),'-o',str(cls.exe)],capture_output=True,text=True,timeout=60)
        if built.returncode:raise AssertionError(built.stdout+built.stderr)

    def run_mode(self,mode,targets):
        folder=self.root/str(mode);folder.mkdir();out=folder/'recorded'
        if mode==7:out.write_text('temporarily blocked',encoding='ascii')
        if mode==8:(out/'bloc-000.bin').mkdir(parents=True)
        env=dict(os.environ,PHANTOM_DC_LEARN_DIR=str(out))
        run=subprocess.run([str(self.exe),str(mode)],env=env,capture_output=True,text=True,timeout=10)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        if not targets:
            self.assertFalse((out/'appels.txt').exists());return
        lines=(out/'appels.txt').read_text(encoding='ascii').splitlines()
        self.assertEqual({int(line.split()[1],16) for line in lines},set(targets))
        self.assertTrue(all(line.split()[6]=='disque' for line in lines),lines)
        # Sous la MMU, learn.c note l'adresse virtuelle du début (8e champ) :
        # celle de la page du processus, au même décalage que la place physique.
        virtual=mode in (1,4,5,6)
        self.assertTrue(all(len(line.split())==(8 if virtual else 7) for line in lines),lines)
        if virtual:
            base=0x0c100000 if mode==5 else 0x00100000
            pages={0x8c040000:0,0x8c080000:1,0x8c060000:2,0x8c0a0000:3}
            for line in lines:
                start=int(line.split()[3],16)
                self.assertEqual(int(line.split()[7],16),base+pages[start&~0x3ff]*1024+(start&0x3ff),line)
        profile=learn.Learned(folder/'profile')
        self.assertEqual(profile.merge_run(out,0x8c020000),len(targets))
        self.assertEqual(set.union(*(b['targets'] for b in profile.blocks)),set(targets))

    def test_pio_direct_ram_retains_disc_origin(self):
        self.run_mode(0,[0x8c040000])

    def test_pio_virtual_noncontiguous_pages_record_actual_physical_spans(self):
        self.run_mode(1,[0x8c040300,0x8c080000,0x8c060000])

    def test_many_contiguous_reads_keep_origin_of_first_code_bytes(self):
        self.run_mode(2,[0x8c040000])

    def test_classic_pio_direct_ram_retains_disc_origin(self):
        self.run_mode(3,[0x8c040000])

    def test_classic_pio_virtual_noncontiguous_pages_record_physical_spans(self):
        self.run_mode(4,[0x8c040300,0x8c080000,0x8c060000])

    def test_classic_pio_virtual_ram_looking_address_does_not_bypass_mmu(self):
        self.run_mode(5,[0x8c040300,0x8c080000,0x8c060000])

    def test_pio_page_fault_keeps_origin_of_already_committed_bytes(self):
        self.run_mode(6,[0x8c040300])

    def test_recorder_retries_after_listing_directory_becomes_available(self):
        self.run_mode(7,[0x8c040000])

    def test_recorder_retries_after_dump_file_becomes_available(self):
        self.run_mode(8,[0x8c040000])

    def test_classic_dma_uses_physical_destination_with_mmu_enabled(self):
        self.run_mode(9,[0x8c040000])

    def test_classic_read_rejects_byte_count_overflow_before_io(self):
        self.run_mode(10,[])

    def test_classic_read_rejects_fad_range_overflow_before_io(self):
        self.run_mode(11,[])

    def test_stream_read_rejects_fad_range_overflow_before_io(self):
        self.run_mode(12,[])

if __name__=='__main__':unittest.main(verbosity=2)
