"""Exercise the real BIOS GD2 route with a synthetic sector source, no game."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'

HARNESS = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "hal/dc_bios.h"
#include "hal/dc_hardware.h"
#include "hal/dc_ralentis.h"
static uint8_t ram[16u << 20];
static unsigned dma_completions, read_count, learned_bytes, read_timing, credits, custom_calls;
static unsigned stream_dma_ends, command_ends;
static int fail_sector;
void dc_vmu_close(void) { assert(!"unexpected BIOS exit"); }
void platform_shutdown(void) { assert(!"unexpected BIOS exit"); }
static size_t offset(uint32_t address, size_t width) {
    uint32_t phys=address & 0x1fffffffu;
    assert(phys>=DC_RAM_BASE && width<=sizeof ram && phys-DC_RAM_BASE<=sizeof ram-width);
    return phys-DC_RAM_BASE;
}
uint8_t sh4_read8(SH4CPU *c,uint32_t a) { (void)c; return ram[offset(a,1)]; }
uint32_t sh4_read32(SH4CPU *c,uint32_t a) { uint32_t v; (void)c; memcpy(&v,ram+offset(a,4),4); return v; }
void sh4_write8(SH4CPU *c,uint32_t a,uint8_t v) { (void)c; ram[offset(a,1)]=v; }
void sh4_write32(SH4CPU *c,uint32_t a,uint32_t v) { (void)c; memcpy(ram+offset(a,4),&v,4); }
uint8_t *sh4_get_ram_ptr(void) { return ram; }
uint32_t sh4_get_ram_size(void) { return sizeof ram; }
uint32_t sh4_get_ram_mask(void) { return sizeof ram-1; }
struct DCHardware *sh4_get_hardware(void) { return (struct DCHardware *)(uintptr_t)1; }
/* This fixture covers MMU-off BIOS calls; PIO/MMU provenance has its own
 * fixture using the actual MMU primitives. Unexpected translation fails. */
Sh4MmuResult sh4_mmu_translate(SH4CPU *c,uint32_t a,Sh4MmuAccess k,uint32_t *p) {
    (void)c;(void)a;(void)k;(void)p;assert(!"unexpected MMU in MMU-off BIOS fixture");return SH4_MMU_BAD_ADDRESS;
}
void sh4_credit_elapsed_ms(uint32_t ms) { credits+=ms; }
void dc_rythme(const char *tag) { assert(strcmp(tag,"lecture-disque")==0); }
void dc_ralentis_debut(int kind) { assert(kind==RAL_DISQUE); ++read_timing; }
void dc_ralentis_fin(int kind) { assert(kind==RAL_DISQUE && read_timing); --read_timing; }
int dc_disques_etat_lecteur(void) { return 2; }
int dc_disques_courant(void) { return 0; }
void dc_gdrom_signal_command_end(DCHardware *hw,int dma) {
    assert(hw==sh4_get_hardware()); if(dma) ++dma_completions; ++command_ends;
}
/* Fin d'un morceau DMA d'une lecture en flux (test_gdrom_flux.py). */
void dc_gdrom_signal_dma_end(DCHardware *hw) { assert(hw==sh4_get_hardware()); ++stream_dma_ends; }
void dc_hw_write32(DCHardware *hw,uint32_t addr,uint32_t value) {
    assert(hw==sh4_get_hardware() && addr==0x005f6900 && value==(1u<<14));
}
void sh4_call_indirect(SH4CPU *cpu) {
    assert(cpu->pc==0x8c005000 || cpu->pc==0x8c006000);
    assert(cpu->r[4]==23 && cpu->r[5]==45);
    assert(cpu->r[6]==0 || cpu->r[6]==1 || cpu->r[6]==7);
    ++custom_calls;
    cpu->r[0]=0x42000000u | cpu->r[6];
    /* A guest handler can leave the PC on its last nested call. The BIOS
       wrapper must return using its own original native call frame. */
    cpu->pc=0xdeadbeef; cpu->pr=0xcafebabe;
}
unsigned pal_chd_track_count(void) { return 4; }
int pal_chd_track_info(unsigned n,uint32_t *first,uint32_t *end,unsigned *control) {
    static const uint32_t starts[]={150,450,45150,50150}, ends[]={450,1150,50150,51150};
    if(!n || n>4)return -1;
    if(first)*first=starts[n-1];if(end)*end=ends[n-1];if(control)*control=(n&1)?4:0;
    return 0;
}
static unsigned audio_status=0x15,audio_repeat;
static uint32_t audio_fad;
static void (*external_provider)(int16_t stereo[2]);
void pal_cdda_sample(int16_t stereo[2]){stereo[0]=stereo[1]=0;}
void aica_pcm_set_external(void (*provider)(int16_t stereo[2])){external_provider=provider;}
int pal_cdda_play(uint32_t first,uint32_t end,unsigned repeat){
 if(first<50150 || end>51150 || first>=end || repeat>15)return -1;
 audio_fad=first;audio_repeat=repeat;audio_status=0x11;return 0;
}
int pal_cdda_seek(uint32_t fad){if(fad<150)return -1;audio_fad=fad;audio_repeat=0;audio_status=0x12;return 0;}
void pal_cdda_pause(void){if(audio_status==0x11)audio_status=0x12;}
void pal_cdda_resume(void){if(audio_status==0x12)audio_status=0x11;}
void pal_cdda_stop(void){audio_status=0x15;audio_repeat=0;audio_fad=0;}
unsigned pal_cdda_status(uint32_t *fad,unsigned *repeat){if(fad)*fad=audio_fad;if(repeat)*repeat=audio_repeat;return audio_status;}
int pal_chd_sector(uint32_t lba,unsigned char out[2048]) {
    ++read_count; if(fail_sector) return -1; for(unsigned i=0;i<2048;i++) out[i]=(uint8_t)(lba+i); return 0;
}
void phantom_learn_note_gd(uint32_t dest,uint32_t bytes) {
    assert(dest==0x8c020000); learned_bytes+=bytes;
}
static void call(SH4CPU *c,uint32_t pc,uint32_t selector) {
    c->pc=pc; c->r[6]=0; c->r[7]=selector;
    assert(sh4_bios_syscall(c)); assert(c->pr==0x8c123456);
}
/* Une commande du lecteur, comme un pilote l'envoie : le résultat de la
 * précédente est relevé d'abord, sinon le BIOS refuse (une seule place). */
__attribute__((unused)) static void commande(SH4CPU *c,uint32_t pc) {
    static uint32_t derniere;
    uint32_t r4=c->r[4],r5=c->r[5];
    for(int i=0;derniere && i<3;i++) {
        c->r[4]=derniere; c->r[5]=0; call(c,BIOS_ENTRY_GDROM2,1);
        if((int)c->r[0]<=0) break;
    }
    c->r[4]=r4; c->r[5]=r5; call(c,pc,0); derniere=c->r[0];
}
static void misc(SH4CPU *c,uint32_t selector,uint32_t slot,uint32_t handler,int expected) {
    c->pc=BIOS_ENTRY_GDROM2; c->r[6]=UINT32_MAX; c->r[7]=selector;
    c->r[4]=slot; c->r[5]=handler;
    assert(sh4_bios_syscall(c)); assert(c->r[0]==(uint32_t)expected);
    assert(c->pc==BIOS_ENTRY_GDROM2 && c->pr==0x8c123456);
}
static void custom(SH4CPU *c,uint32_t slot,int expected) {
    c->pc=BIOS_VEC_GDROM; c->r[4]=23; c->r[5]=45; c->r[6]=slot; c->r[7]=1;
    assert(sh4_bios_syscall(c)); assert(c->r[0]==(uint32_t)expected);
    assert(c->pc==BIOS_VEC_GDROM && c->pr==0x8c123456);
}
int main(void) {
    SH4CPU c={0}; c.ram=ram; c.ram_size=sizeof ram; c.ram_mask=sizeof ram-1;
    c.pr=0x8c123456;
    sh4_bios_install_vectors(&c);
    for(uint32_t v=BIOS_VEC_FIRST;v<=BIOS_VEC_LAST;v+=4) assert(sh4_read32(&c,v)==v);
    assert(sh4_read32(&c,BIOS_VEC_GDROM2)==BIOS_ENTRY_GDROM2);
    assert(sh4_read32(&c,BIOS_VEC_MISC)==BIOS_VEC_MISC);
    const uint32_t aliases[]={0x8c0010f0,0xac0010f0,0x0c0010f0,
                              0x8c0000c0,0xac0000c0,0x0c0000c0};
    for(unsigned i=0;i<sizeof aliases/sizeof *aliases;i++) {
        c.r[4]=0x8c002000; c.r[5]=0x11223344;
        memset(ram+0x2000,0xff,8); call(&c,aliases[i],4);
        assert(c.r[0]==0 && sh4_read32(&c,0x8c002000)==2 && sh4_read32(&c,0x8c002004)==0x80);
        assert(c.r[4]==0x8c002000 && c.r[5]==0x11223344 && c.r[6]==0 && c.r[7]==4);
    }
    /* A nonexistent request is idle, not fabricated busy/completed. */
    c.r[4]=0x1234; c.r[5]=0; call(&c,BIOS_ENTRY_GDROM2,1); assert(c.r[0]==0);
    /* BC and GD2 share state, not a second drive or a fabricated success. */
    call(&c,BIOS_ENTRY_GDROM2,3);
    c.r[4]=24; c.r[5]=0; commande(&c,BIOS_VEC_GDROM); assert(c.r[0]==1);
    c.r[4]=24; c.r[5]=0; commande(&c,BIOS_ENTRY_GDROM2); assert(c.r[0]==2);
    sh4_write32(&c,0x8c003000,45150);
    sh4_write32(&c,0x8c003004,1);
    sh4_write32(&c,0x8c003008,0x8c020000);
    c.r[4]=17; c.r[5]=0x8c003000; commande(&c,BIOS_ENTRY_GDROM2);
    uint32_t id=c.r[0]; assert(id==3 && read_count==1 && dma_completions==1 && learned_bytes==2048);
    for(unsigned i=0;i<2048;i++) assert(ram[0x20000+i]==(uint8_t)(45000+i));
    assert(!read_timing && credits>0);
    c.r[4]=id; c.r[5]=0x8c004000; call(&c,BIOS_VEC_GDROM,1); assert(c.r[0]==1);
    c.r[4]=id; c.r[5]=0x8c004000; call(&c,0xac0010f0,1); assert(c.r[0]==2);
    assert(sh4_read32(&c,0x8c004008)==2048);
    call(&c,BIOS_VEC_SYSINFO,3); assert(c.r[0]==0x8c000068);
    c.r[4]=0; call(&c,BIOS_VEC_MISC,0); assert(c.r[0]==0);
    /* MISC_SETVECTOR's r5 is executable code, never a status buffer. */
    memset(ram+0x5000,0xa5,16); memset(ram+0x6000,0x5a,16);
    misc(&c,1,1,0x8c005000,0);
    for(unsigned i=0;i<16;i++) assert(ram[0x5000+i]==0xa5);
    misc(&c,1,1,0x8c006000,-1); /* cannot replace an occupied handler */
    custom(&c,1,0x42000001); assert(custom_calls==1);
    misc(&c,1,7,0x8c006000,0);
    custom(&c,7,0x42000007); assert(custom_calls==2);
    misc(&c,1,8,0x8c005000,-1);
    misc(&c,1,1,0,0); custom(&c,1,-1); assert(custom_calls==2);
    misc(&c,1,0,0x8c005000,-1); /* GD-ROM is already installed by default */
    misc(&c,1,0,0,0); /* clear the built-in superfunction, then replace it */
    custom(&c,0,-1); assert(custom_calls==2);
    misc(&c,1,0,0x8c006000,0);
    custom(&c,0,0x42000000); assert(custom_calls==3);
    sh4_write32(&c,BIOS_VEC_SYSINFO,0x12345678);
    sh4_write32(&c,BIOS_VEC_GDROM2,0x12345678);
    misc(&c,0,0,0,0); /* reset vectors and restore built-in GD-ROM */
    assert(sh4_read32(&c,BIOS_VEC_SYSINFO)==BIOS_VEC_SYSINFO);
    assert(sh4_read32(&c,BIOS_VEC_GDROM2)==BIOS_ENTRY_GDROM2);
    custom(&c,7,-1); assert(custom_calls==3);
    c.r[4]=0x8c002000; call(&c,BIOS_ENTRY_GDROM2,4); assert(c.r[0]==0);
    misc(&c,2,1,0x8c005000,-1); /* unsupported MISC selector fails */
    custom(&c,8,-1); /* unsupported superfunction cannot become GetCmdStat */
    call(&c,BIOS_ENTRY_GDROM2,31); assert(c.r[0]==UINT32_MAX);
    for(unsigned i=0;i<16;i++) assert(ram[0x5000+i]==0xa5 && ram[0x6000+i]==0x5a);
    const uint32_t ordinary[]={0x8c0010ee,0x8c0010f2,0x8c001100,0x8c0000c1,0x8c010000};
    for(unsigned i=0;i<sizeof ordinary/sizeof *ordinary;i++) {
        c.pc=ordinary[i]; c.r[0]=0x1234; assert(!sh4_bios_syscall(&c)); assert(c.r[0]==0x1234);
    }
    puts("PASS: GD2 vector/direct aliases, shared BC requests, real DMA data/status, MISC registration/dispatch, ordinary code rejected");
    /* Seek updates subcode position; no data transfer is invented. */
    misc(&c,0,0,0,0);
    call(&c,BIOS_ENTRY_GDROM2,3);
    sh4_write32(&c,0x8c003000,0x0100b076u); /* upper byte ignored, FAD 45174 */
    c.r[4]=27; c.r[5]=0x8c003000; commande(&c,BIOS_ENTRY_GDROM2);
    uint32_t seek=c.r[0]; assert(seek==1);
    c.r[4]=seek;c.r[5]=0x8c003100;call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==1);
    call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==2 && sh4_read32(&c,0x8c003108)==0);
    sh4_write32(&c,0x8c003020,1);sh4_write32(&c,0x8c003024,14);sh4_write32(&c,0x8c003028,0x8c003200);
    c.r[4]=34;c.r[5]=0x8c003020;commande(&c,BIOS_ENTRY_GDROM2);
    assert(sh4_read8(&c,0x8c00320b)==0 && sh4_read8(&c,0x8c00320c)==0xb0 && sh4_read8(&c,0x8c00320d)==0x76);
    /* TOC preserves area selection, track numbers, controls and lead-out. */
    sh4_write32(&c,0x8c003040,1);sh4_write32(&c,0x8c003044,0x8c004000);
    c.r[4]=19;c.r[5]=0x8c003040;commande(&c,BIOS_ENTRY_GDROM2);
    assert(sh4_read32(&c,0x8c004000)==UINT32_MAX && sh4_read32(&c,0x8c004004)==UINT32_MAX);
    assert(sh4_read32(&c,0x8c004008)==(0x41000000u|45150u));
    assert(sh4_read32(&c,0x8c00400c)==(0x01000000u|50150u));
    assert(sh4_read32(&c,0x8c004000+99*4)==0x41030000u);
    assert(sh4_read32(&c,0x8c004000+100*4)==0x01040000u);
    assert(sh4_read32(&c,0x8c004000+101*4)==(0x01000000u|51150u));
    sh4_write32(&c,0x8c003040,0);
    c.r[4]=19;c.r[5]=0x8c003040;commande(&c,BIOS_ENTRY_GDROM2);
    assert(sh4_read32(&c,0x8c004000)==(0x41000000u|150u));
    assert(sh4_read32(&c,0x8c004004)==(0x01000000u|450u));
    assert(sh4_read32(&c,0x8c004008)==UINT32_MAX);
    assert(sh4_read32(&c,0x8c004000+99*4)==0x41010000u);
    assert(sh4_read32(&c,0x8c004000+100*4)==0x01020000u);
    assert(sh4_read32(&c,0x8c004000+101*4)==(0x01000000u|1150u));
    assert(sh4_read8(&c,0x8c003205)==3); /* seek FAD belongs to data track 3 */
    /* CD audio commands use the real track range and wire the AICA input. */
    sh4_write32(&c,0x8c003080,4);sh4_write32(&c,0x8c003084,4);sh4_write32(&c,0x8c003088,2);
    c.r[4]=20;c.r[5]=0x8c003080;commande(&c,BIOS_ENTRY_GDROM2);
    assert(audio_status==0x11 && audio_fad==50150 && audio_repeat==2 && external_provider==pal_cdda_sample);
    c.r[4]=0x8c003180;call(&c,BIOS_ENTRY_GDROM2,4);assert(sh4_read32(&c,0x8c003180)==3);
    c.r[4]=34;c.r[5]=0x8c003020;commande(&c,BIOS_ENTRY_GDROM2);
    assert(sh4_read8(&c,0x8c003201)==0x11 && sh4_read8(&c,0x8c003205)==4 && sh4_read8(&c,0x8c003204)==1);
    c.r[4]=22;c.r[5]=0;commande(&c,BIOS_ENTRY_GDROM2);assert(audio_status==0x12);
    c.r[4]=0x8c003180;call(&c,BIOS_ENTRY_GDROM2,4);assert(sh4_read32(&c,0x8c003180)==1);
    for(unsigned i=0;i<4;i++)sh4_write32(&c,0x8c0030a0+i*4,0x8c0031a0+i*4);
    c.r[4]=36;c.r[5]=0x8c0030a0;commande(&c,BIOS_ENTRY_GDROM2);uint32_t state_id=c.r[0];
    assert(sh4_read32(&c,0x8c0031a0)==0x201 && sh4_read32(&c,0x8c0031a4)==4);
    assert(sh4_read32(&c,0x8c0031a8)==(0x10000000u|50150u) && sh4_read32(&c,0x8c0031ac)==1);
    c.r[4]=state_id;c.r[5]=0x8c003100;call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==1);
    call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==2 && sh4_read32(&c,0x8c003108)==10);
    c.r[4]=23;c.r[5]=0;commande(&c,BIOS_ENTRY_GDROM2);assert(audio_status==0x11);
    c.r[4]=33;commande(&c,BIOS_ENTRY_GDROM2);assert(audio_status==0x15);
    /* Sector playback routes the FAD range rather than treating it as track numbers. */
    sh4_write32(&c,0x8c003080,50160);sh4_write32(&c,0x8c003084,50170);sh4_write32(&c,0x8c003088,0);
    c.r[4]=21;c.r[5]=0x8c003080;commande(&c,BIOS_ENTRY_GDROM2);
    assert(audio_status==0x11 && audio_fad==50160 && !audio_repeat);
    /* Two tasks share the drive: the second command is refused until the
     * first result has been read, and the first is never lost. */
    c.r[4]=27;c.r[5]=0x8c003000;commande(&c,BIOS_ENTRY_GDROM2);uint32_t first=c.r[0];
    c.r[4]=27;c.r[5]=0x8c003000;call(&c,BIOS_ENTRY_GDROM2,0);assert(first && c.r[0]==0);
    c.r[5]=0;
    c.r[4]=first;call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==1);
    c.r[4]=27;c.r[5]=0x8c003000;call(&c,BIOS_ENTRY_GDROM2,0);assert(c.r[0]==0);
    c.r[4]=first;c.r[5]=0;call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==2);
    c.r[4]=27;c.r[5]=0x8c003000;commande(&c,BIOS_ENTRY_GDROM2);uint32_t second=c.r[0];
    assert(second==first+1);c.r[4]=second;c.r[5]=0;
    call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==1);
    call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==2);
    /* Failed reads retain an ID but report a real medium error, no bytes. */
    fail_sector=1;
    sh4_write32(&c,0x8c003000,45166);sh4_write32(&c,0x8c003004,1);sh4_write32(&c,0x8c003008,0x8c020000);
    unsigned before_dma=dma_completions,before_learn=learned_bytes;
    c.r[4]=17;c.r[5]=0x8c003000;commande(&c,BIOS_ENTRY_GDROM2);uint32_t failed=c.r[0];
    c.r[4]=failed;c.r[5]=0x8c003100;call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==1);
    call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==UINT32_MAX);
    assert(sh4_read32(&c,0x8c003100)==3 && sh4_read32(&c,0x8c003104)==0x11 && sh4_read32(&c,0x8c003108)==0);
    assert(dma_completions==before_dma && learned_bytes==before_learn);
    call(&c,BIOS_ENTRY_GDROM2,3);
    c.r[4]=failed;c.r[5]=0;call(&c,BIOS_ENTRY_GDROM2,1);assert(c.r[0]==0);
    return 0;
}
'''


class BiosGd2Test(unittest.TestCase):
    @unittest.skipUnless(CLANG.is_file(), 'Windows C compiler unavailable')
    def test_real_gdrom_handler_via_vector_direct_entry_and_aliases(self):
        with tempfile.TemporaryDirectory(prefix='phantom-gd2-test-') as directory:
            root = Path(directory)
            source = root / 'probe.c'
            source.write_text(HARNESS, encoding='utf-8')
            env = os.environ.copy()
            env['PATH'] = str(CLANG.parent) + os.pathsep + env.get('PATH', '')
            build = subprocess.run([str(CLANG), '-std=c11', '-O1', '-Wall', '-Wextra',
                                    '-I', str(LAB / 'dcrecomp/include'), str(source),
                                    str(LAB / 'pal-prototype/dc_bios.c'), '-o', str(root / 'probe.exe')],
                                   capture_output=True, text=True, env=env)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(root / 'probe.exe')], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS: GD2 vector/direct aliases', result.stdout)



REENTRANT_PREFIX = r'''
#include <stdlib.h>

static int injected;
static unsigned nested_id,outer_id;
static unsigned injection_offset;
static void inject_nested(SH4CPU *cpu) {
    if(injected)return;
    injected=1;
    /* Model the register preservation around a guest IRQ. Globals in the
     * BIOS remain shared, exactly as during a real nested native call. */
    SH4CPU saved=*cpu;
    cpu->pc=BIOS_ENTRY_GDROM2;cpu->r[4]=17;cpu->r[5]=0x8c003100;
    cpu->r[6]=0;cpu->r[7]=0;
    assert(sh4_bios_syscall(cpu));nested_id=cpu->r[0];
    *cpu=saved;
}

'''


REENTRANT_READ = r'''

uint32_t sh4_read32(SH4CPU *c,uint32_t a) {
    /* sh4_read32 in the real runtime polls IRQs at bounded read counts.
     * The outer ReqCmd has already allocated its id before this access. */
    if(a==0x8c003000+injection_offset && !injected)inject_nested(c);
    uint32_t v;memcpy(&v,ram+offset(a,4),4);return v;
}

'''


REENTRANT_MAIN = r'''

static unsigned poll(SH4CPU *c,unsigned id,uint32_t *bytes) {
    c->pc=BIOS_ENTRY_GDROM2;c->r[6]=0;c->r[7]=1;c->r[4]=id;c->r[5]=0x8c003200;
    assert(sh4_bios_syscall(c));unsigned status=c->r[0];
    *bytes=sh4_read32(c,0x8c003208);return status;
}
int main(int argc,char **argv) {
    assert(argc==2);injection_offset=(unsigned)strtoul(argv[1],NULL,0);
    SH4CPU c={0};c.ram=ram;c.ram_size=sizeof ram;c.ram_mask=sizeof ram-1;c.pr=0x8c123456;
    const uint32_t a[]={500,2,0x8c020000},b[]={700,1,0x8c030000};
    for(unsigned i=0;i<3;i++){sh4_write32(&c,0x8c003000+i*4,a[i]);sh4_write32(&c,0x8c003100+i*4,b[i]);}
    c.pc=BIOS_ENTRY_GDROM2;c.r[6]=0;c.r[7]=0;c.r[4]=17;c.r[5]=0x8c003000;
    assert(sh4_bios_syscall(&c));outer_id=c.r[0];
    for(unsigned i=0;i<4096;i++)assert(ram[0x20000+i]==(uint8_t)(500-150+i/2048+i%2048));
    for(unsigned i=0;i<2048;i++)assert(ram[0x30000+i]==(uint8_t)(700-150+i));
    uint32_t outer_bytes,inner_bytes;unsigned outer_status,inner_status;
    poll(&c,outer_id,&outer_bytes);outer_status=poll(&c,outer_id,&outer_bytes);
    poll(&c,nested_id,&inner_bytes);inner_status=poll(&c,nested_id,&inner_bytes);
    assert(outer_id==1 && nested_id==2 && outer_status==2 && inner_status==2);
    assert(outer_bytes==4096 && inner_bytes==2048);
    printf("PASS: reentrant ReqCmd outer=%u inner=%u outer_status=%u inner_status=%u outer_bytes=%u inner_bytes=%u destinations=OK\n",
           outer_id,nested_id,outer_status,inner_status,outer_bytes,inner_bytes);
    return 0;
}

'''


class BiosGd2ReentrantTest(unittest.TestCase):
    """An IRQ may submit a second command while ReqCmd reads its parameters."""
    @unittest.skipUnless(CLANG.is_file(), 'Windows C compiler unavailable')
    def probe_reentrant(self, offset):
        text = HARNESS[:HARNESS.index('int main(void) {')]
        point = text.index('uint8_t sh4_read8(')
        text = text[:point] + REENTRANT_PREFIX + text[point:]
        original_read = 'uint32_t sh4_read32(SH4CPU *c,uint32_t a) { uint32_t v; (void)c; memcpy(&v,ram+offset(a,4),4); return v; }'
        self.assertEqual(text.count(original_read), 1)
        text = text.replace(original_read, REENTRANT_READ)
        original_learn = """void phantom_learn_note_gd(uint32_t dest,uint32_t bytes) {
    assert(dest==0x8c020000); learned_bytes+=bytes;
}"""
        self.assertEqual(text.count(original_learn), 1)
        text = text.replace(original_learn, """void phantom_learn_note_gd(uint32_t dest,uint32_t bytes) {
    assert((dest==0x8c020000 && bytes==4096)||(dest==0x8c030000 && bytes==2048));
}""")
        with tempfile.TemporaryDirectory(prefix='phantom-gd-reentrant-') as directory:
            root = Path(directory)
            source = root / 'probe.c'
            source.write_text(text + REENTRANT_MAIN, encoding='utf-8')
            env = os.environ.copy()
            env['PATH'] = str(CLANG.parent) + os.pathsep + env.get('PATH', '')
            build = subprocess.run([str(CLANG), '-std=c11', '-O1',
                                    '-I', str(LAB / 'dcrecomp/include'), str(source),
                                    str(LAB / 'pal-prototype/dc_bios.c'), '-o', str(root / 'probe.exe')],
                                   capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            result = subprocess.run([str(root / 'probe.exe'), str(offset)],
                                    capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS: reentrant ReqCmd', result.stdout)

    def test_nested_request_during_sector_number_read(self):
        self.probe_reentrant(0)

    def test_nested_request_during_sector_count_read(self):
        self.probe_reentrant(4)

    def test_nested_request_during_destination_read(self):
        self.probe_reentrant(8)

if __name__ == '__main__':
    unittest.main()
