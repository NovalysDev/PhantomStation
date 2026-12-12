"""Physical Area 3 RAM mirrors: actual SH4 access/SQ functions, synthetic data.

WinCE can fill a physical 0x0CFxxxxx DMA source through a Store Queue whose
TLB entry targets its 0x0EFxxxxx RAM image. The complete 64 MiB Area 3 must
be decoded, then masked to the 16/32 MiB actually allocated. These checks
exercise the actual runtime functions and actual conservative inline header.
No game, BIOS, disc, profile, build cache or private trace is required.

The fixture extracts functions unchanged; peripheral stubs keep the checks
independent of SDL, graphics and sound. test_c2dma_status covers the complete
CPU/HAL transfer separately. Set TEMP/TMP to choose the temporary directory.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ENGINE = LAB / 'dcrecomp'
BUNDLED = LAB.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(BUNDLED) if BUNDLED.is_file() else shutil.which('clang'))


def extract_function(source, signature):
    start = source.index(signature)
    end = source.index('{', start) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


PRE = r'''
#include "recompiler/sh4_cpu.h"
#include "hal/dc_hardware.h"
#include "hal/pvr2.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(__SSE2__)
#include <emmintrin.h>
#endif
static SH4CPU *g_cpu_ref;
static DCHardware *g_hardware;
static int g_accurate_p4,g_legacy_guards,g_in_irq;
static uint64_t g_irq_delivered,g_irq_reentrant,g_irq_masked;
uint32_t sh4_read_seq,g_write_seq;
#define g_read_seq sh4_read_seq
int sh4_fast_writes=1;
static unsigned g_aica_published_n;
static struct { uint32_t offset,value,after_ms; } g_aica_published[1];
uint32_t dc_aica_bus_reads;
int dc_aica_access_width,dc_aica_surveille_actif;
static int p4_access(uint32_t a,int w,uint32_t*v){(void)a;(void)w;(void)v;return 0;}
static uint32_t p4_read32(SH4CPU*c,uint32_t a){(void)c;(void)a;return 0;}
static void p4_write32(SH4CPU*c,uint32_t a,uint32_t v){(void)c;(void)a;(void)v;}
static int aica_driver_up_for(uint32_t a){(void)a;return 0;}
static void aica_narrow_trace(SH4CPU*c,uint32_t a,int b,int w){(void)c;(void)a;(void)b;(void)w;}
static void zone7_trace(const SH4CPU*c,uint32_t a,uint32_t p,uint32_t v,int b,int w){(void)c;(void)a;(void)p;(void)v;(void)b;(void)w;}
static void watch_check(uint32_t a,uint32_t v){(void)a;(void)v;}
unsigned test_irq_polls;
void sh4_poll_irq(SH4CPU*c){(void)c;test_irq_polls++;}
void sh4_dump_native_stack(const char*t){(void)t;}
uint64_t platform_get_ticks_ms(void){return 0;}
uint64_t dc_aica_arm_instructions(void){return 0;}
uint32_t dc_aica_reg_read(uint32_t a){(void)a;return 0;}
uint8_t dc_aica_reg_read8(uint32_t a){(void)a;return 0;}
uint32_t dc_aica_reg_peek(uint32_t a){(void)a;return 0;}
void dc_aica_reg_write(uint32_t a,uint32_t v){(void)a;(void)v;}
void dc_aica_surveille(const char*q,uint32_t a,uint32_t l,uint32_t v){(void)q;(void)a;(void)l;(void)v;}
uint32_t dc_hw_read32(DCHardware*h,uint32_t a){(void)h;(void)a;return 0;}
void dc_hw_write32(DCHardware*h,uint32_t a,uint32_t v){(void)h;(void)a;(void)v;}
void pvr2_ta_write(const uint32_t*d){(void)d;fprintf(stderr,"unexpected TA path\n");exit(93);}
'''

TEST = r'''
#include "recompiler/sh4_cpu.h"
#ifdef CHECK_NEW_HELPER
uint8_t *test_ram_pointer(SH4CPU*,uint32_t,unsigned);
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static unsigned checks,failures;
extern unsigned test_irq_polls;
extern uint32_t sh4_read_seq;
#define CHECK(x) do { checks++;if(!(x)){if(failures++<12)fprintf(stderr,"FAIL %u line %d: %s\n",checks,__LINE__,#x);}}while(0)
static void map(SH4CPU*c,uint32_t va,uint32_t pa,unsigned size) {
    memset(c->utlb_addr,0,sizeof c->utlb_addr);memset(c->utlb_data1,0,sizeof c->utlb_data1);
    uint32_t sr=c->sr;c->sr=SR_MD;c->pteh=va&0xfffffc00u;
    c->ptel=pa|0x100u|((size&2u)<<6)|((size&1u)<<4)|0x60u|4u|2u;
    c->mmucr=1;sh4_ldtlb(c);c->sr=sr;
}
static void writes(SH4CPU*c,uint32_t a){sh4_write8(c,a,0x93);sh4_write16(c,a+2,0xa5c7);sh4_write32(c,a+4,0x76543210u);}
static void reads(SH4CPU*c,uint32_t a){CHECK(sh4_read8(c,a)==0x93);CHECK(sh4_read16(c,a+2)==0xa5c7);CHECK(sh4_read32(c,a+4)==0x76543210u);}
static void memory(SH4CPU*c) {
    for(unsigned at=0;at<2;at++)for(unsigned area=0;area<4;area++)for(unsigned direct=0;direct<3;direct++) {
        uint32_t physical=0x0c001000u+(area<<24),a=physical;
        c->mmucr=at;c->sr=SR_MD;
        if(direct==1)a|=0x80000000u;
        if(direct==2)a|=0xa0000000u;
        if(at&&direct==0){map(c,0x00330000u,physical&~0xfffu,1);a=0x00330000u;c->sr=0;}
        memset(c->ram+(physical&c->ram_mask),0,8);writes(c,a);
        c->sr=SR_MD;c->mmucr=1;reads(c,0xac000000u+(physical&c->ram_mask));
        c->mmucr=at;
        if(at&&direct==0)c->sr=0;
        reads(c,a);
    }
    /* A 32 MiB configuration has independent lower/upper halves, mirrored at +32 MiB. */
    c->mmucr=1;c->sr=SR_MD;
    sh4_write32(c,0xac000100u,0x11111111u);sh4_write32(c,0xad000100u,0x22222222u);
    CHECK(sh4_read32(c,0xae000100u)==(c->ram_size==0x02000000u?0x11111111u:0x22222222u));
    CHECK(sh4_read32(c,0xaf000100u)==0x22222222u);
}
static void bounds(SH4CPU*c,uint8_t*allocation) {
    c->sr=SR_MD;c->mmucr=1;
    const uint32_t bases[]={0xac000000u,0xad000000u,0xae000000u,0xaf000000u};
    for(unsigned i=0;i<4;i++) {
        uint32_t end=bases[i]+0x00ffffffu;
        sh4_write8(c,end,0x73);CHECK(sh4_read8(c,end)==0x73);
        sh4_write16(c,end-1,0xb492);CHECK(sh4_read16(c,end-1)==0xb492);
        sh4_write32(c,end-3,0x3456789au);CHECK(sh4_read32(c,end-3)==0x3456789au);
    }
    const uint32_t crosses[]={0xacffffffu,0xadffffffu,0xaeffffffu,0xafffffffu};
    for(unsigned i=0;i<4;i++)if((crosses[i]&c->ram_mask)==c->ram_size-1u) {
        /* Nonaligned accesses are not SH4 instructions; verify scalar bounds
         * explicitly. The inline path above uses valid aligned SH4 addresses. */
        CHECK((sh4_read16)(c,crosses[i])==0);CHECK((sh4_read32)(c,crosses[i]-1)==0);
        (sh4_write16)(c,crosses[i],0x1234);(sh4_write32)(c,crosses[i]-1,0x12345678);
    }
    uint32_t old=*(uint32_t*)c->ram;
    const uint32_t outside[]={0xabfffffcu,0xb0000000u,0xb3fffffcu,0xb4000000u};
    for(unsigned i=0;i<4;i++){
        CHECK(sh4_read8(c,outside[i])==0);CHECK(sh4_read16(c,outside[i])==0);CHECK(sh4_read32(c,outside[i])==0);
        sh4_write8(c,outside[i],1);sh4_write16(c,outside[i],2);sh4_write32(c,outside[i],3);
        CHECK(*(uint32_t*)c->ram==old);
    }
    for(unsigned i=0;i<16;i++){CHECK(allocation[i]==0xa5);CHECK(allocation[c->ram_size+16u+i]==0xa5);}
#ifdef CHECK_NEW_HELPER
    CHECK(test_ram_pointer(NULL,0x0c000000u,1)==NULL);
    CHECK(test_ram_pointer(c,0x0bffffffu,1)==NULL);
    CHECK(test_ram_pointer(c,0x10000000u,1)==NULL);
    CHECK(test_ram_pointer(c,0x0c000000u,0)==NULL);
    CHECK(test_ram_pointer(c,0x0c000000u,0xffffffffu)==NULL);
    uint8_t*saved=c->ram;c->ram=NULL;CHECK(test_ram_pointer(c,0x0c000000u,4)==NULL);
    CHECK(sh4_read8(c,0xae000000u)==0);CHECK(sh4_read16(c,0xae000000u)==0);CHECK(sh4_read32(c,0xae000000u)==0);
    sh4_write8(c,0xae000000u,1);sh4_write16(c,0xae000000u,2);sh4_write32(c,0xae000000u,3);c->ram=saved;
    uint32_t size=c->ram_size;c->ram_size=0;CHECK(test_ram_pointer(c,0x0c000000u,1)==NULL);
    CHECK(sh4_read8(c,0xae000000u)==0);CHECK(sh4_read16(c,0xae000000u)==0);CHECK(sh4_read32(c,0xae000000u)==0);
    sh4_write8(c,0xae000000u,1);sh4_write16(c,0xae000000u,2);sh4_write32(c,0xae000000u,3);c->ram_size=size;
#endif
}
static void prefetch(SH4CPU*c) {
    uint32_t packet[8]={0xe0000000u,0x41200000u,0x41a00000u,0x3f800000u,0xff807060u,0,0,0xf0000000u};
    c->sr=0;map(c,0xe0f00000u,0x0ef00000u,3);c->qacr[0]=0;c->qacr[1]=0x1cu;
    CHECK(sh4_sq_destination(c,0xe0f13000u)==0x0ef13000u);
    memset(c->ram+0xf13000u,0,64);
    for(unsigned queue=0;queue<2;queue++){
        uint32_t a=0xe0f13000u+queue*32u;
        for(unsigned i=0;i<8;i++)sh4_write32(c,a+i*4u,packet[i]+queue);
        uint32_t sr=c->sr;sh4_sq_prefetch(c,a);CHECK(c->sr==sr);
        /* CH2-DMA uses this exact backing RAM + masked physical-source expression. */
        uint32_t sar=0x0cf13000u+queue*32u;
        const uint32_t*dma=(const uint32_t*)(c->ram+(sar&c->ram_mask));
        for(unsigned i=0;i<8;i++)CHECK(dma[i]==packet[i]+queue);
    }
    c->sr=SR_MD;CHECK(sh4_read32(c,0xacf13000u)==packet[0]);
    /* Actual float and double-width FMOV store paths also reach the mirror. */
    c->fpscr=0;c->fr[2]=12.5f;sh4_fmov_store(c,2,0xaef14000u);
    CHECK(sh4_read_float(c,0xacf14000u)==12.5f);
    c->fpscr=FPSCR_SZ;c->fr[2]=13.5f;c->fr[3]=14.5f;sh4_fmov_store(c,2,0xaef14008u);
    CHECK(sh4_read_float(c,0xacf14008u)==13.5f);CHECK(sh4_read_float(c,0xacf1400cu)==14.5f);
}
static void guards(SH4CPU*c) {
    c->mmucr=1;c->sr=SR_MD;sh4_set_legacy_write_guards(1);
    uint32_t*vt=(uint32_t*)(c->ram+0x1733a4u);*vt=0x10203040u;
    sh4_write32(c,0xae1733a4u,0x55667788u);CHECK(*vt==0x10203040u);
    sh4_write8(c,0xae1733a4u,0x99);CHECK(*vt==0x10203040u);
    uint32_t*ptr=(uint32_t*)(c->ram+0x2fb7a4u);*ptr=0x8c1733a4u;
    sh4_write32(c,0xae2fb7a4u,0x12345678u);CHECK(*ptr==0x8c1733a4u);
    sh4_set_legacy_write_guards(0);sh4_write32(c,0xae1733a4u,0x55667788u);CHECK(*vt==0x55667788u);
}
static void deferred_poll(SH4CPU*c) {
    c->mmucr=0;c->sr=SR_MD;
    uint32_t expected=0x5a17c3e9u;memcpy(c->ram,&expected,4);
    bool due=false;test_irq_polls=0;sh4_read_seq=255;
    CHECK(sh4_read32_noirq(c,0xac000000u,&due)==expected);
    CHECK(due);CHECK(test_irq_polls==0);CHECK(sh4_read_seq==256);
    due=false;test_irq_polls=0;sh4_read_seq=255;
    CHECK((sh4_read32)(c,0xac000000u)==expected);
    CHECK(!due);CHECK(test_irq_polls==1);CHECK(sh4_read_seq==256);
    due=true;test_irq_polls=0;sh4_read_seq=1;
    CHECK(sh4_read32_noirq(c,0xac000000u,&due)==expected);
    CHECK(due);CHECK(test_irq_polls==0);CHECK(sh4_read_seq==2);
}
int main(int argc,char**argv) {
    const char*mode=argc>1?argv[1]:"all";
    for(unsigned mib=16;mib<=32;mib+=16) {
        SH4CPU c={0};c.ram_size=mib*1024u*1024u;c.ram_mask=c.ram_size-1;
        uint8_t*allocation=malloc(c.ram_size+32u);if(!allocation)return 98;
        memset(allocation,0xa5,c.ram_size+32u);c.ram=allocation+16;memset(c.ram,0,c.ram_size);
        sh4_set_cpu_ref(&c);sh4_set_legacy_write_guards(0);
        if(!strcmp(mode,"all")||!strcmp(mode,"pref"))prefetch(&c);
        if(!strcmp(mode,"all")||!strcmp(mode,"memory"))memory(&c);
        if(!strcmp(mode,"all")||!strcmp(mode,"bounds"))bounds(&c,allocation);
        if(!strcmp(mode,"all")||!strcmp(mode,"guards"))guards(&c);
        if(!strcmp(mode,"all")||!strcmp(mode,"deferred"))deferred_poll(&c);
        free(allocation);
    }
    printf("%s %u checks, %u failures (%s)\n",failures?"FAIL":"PASS",checks,failures,mode);
    return failures?1:0;
}
'''


@unittest.skipUnless(CLANG, 'native clang compiler required')
class RamMirrorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='phantom-ram-mirrors-')
        cls.addClassCleanup(cls.work.cleanup)
        cls.folder = Path(cls.work.name).resolve()
        cls.env = os.environ.copy()
        cls.env['PATH'] = str(Path(CLANG).parent) + os.pathsep + cls.env.get('PATH', '')
        source = (ENGINE / 'src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')
        start = source.index('/* MMU primitives:')
        end = source.index('/* End MMU primitives. */', start) + len('/* End MMU primitives. */')
        signatures = ['static void refresh_fast_writes(', 'static int sh4_ram_area(',
            'static uint8_t *sh4_ram_pointer(', 'static uint32_t translate_addr_cpu(',
            'static bool is_hw_register(', 'static int sq_write(', 'void sh4_set_cpu_ref(',
            'void sh4_set_legacy_write_guards(', 'float sh4_read_float(', 'void sh4_write_float(',
            'static float *fmov_pair(', 'void sh4_fmov_store(', 'static int sq_texture_path(',
            'void sh4_sq_prefetch(']
        signatures += ['static uint32_t sh4_read32_impl(']
        signatures += [f'uint{n}_t sh4_read{n}(' for n in (8, 16, 32)]
        signatures += ['uint32_t sh4_read32_noirq(']
        signatures += [f'void sh4_write{n}(' for n in (8, 16, 32)]
        core = PRE + '\n' + source[start:end] + '\nstatic int sq_log_count;\n' + '\n\n'.join(
            extract_function(source, signature) for signature in signatures)
        core += '\nuint8_t *test_ram_pointer(SH4CPU*c,uint32_t a,unsigned s){return sh4_ram_pointer(c,a,s);}\n'
        (cls.folder / 'core.c').write_text(core, encoding='utf-8')
        (cls.folder / 'test.c').write_text(TEST, encoding='utf-8')
        cls.executables = []
        for opt in ('-O0', '-O2'):
            for inline in (False, True):
                name = opt[1:] + ('-inline' if inline else '-scalar')
                common = [str(CLANG), '-std=c11', opt, '-I', str(ENGINE / 'include')]
                obj = cls.folder / (name + '.obj')
                exe = cls.folder / (name + '.exe')
                commands = [common + ['-c', str(cls.folder / 'core.c'), '-o', str(obj)],
                    common + (['-DSH4_FAST_RAM'] if inline else []) + ['-DCHECK_NEW_HELPER',
                    str(cls.folder / 'test.c'), str(obj), '-o', str(exe)]]
                for command in commands:
                    result = subprocess.run(command, cwd=cls.folder, env=cls.env,
                        capture_output=True, text=True, timeout=60)
                    if result.returncode:
                        raise AssertionError(name + '\n' + result.stdout + result.stderr)
                cls.executables.append((name, exe))

    def check_mode(self, mode):
        for name, executable in self.executables:
            with self.subTest(build=name):
                result = subprocess.run([str(executable), mode], cwd=self.folder,
                    env=self.env, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('0 failures', result.stdout)

    def test_pref_mmu_ram_mirror_and_fmov(self):
        self.check_mode('pref')

    def test_all_widths_p0_p1_p2_16mb_32mb(self):
        self.check_mode('memory')

    def test_boundaries_null_ram_zero_size_and_outside_area3(self):
        self.check_mode('bounds')

    def test_legacy_guards_cover_the_same_ram_through_mirrors(self):
        self.check_mode('guards')

    def test_actual_read32_defers_only_the_requested_hardware_poll(self):
        self.check_mode('deferred')


if __name__ == '__main__':
    unittest.main(verbosity=2)
