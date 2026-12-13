"""Real BIOS and disc tray state, synthetic sectors/audio only; no game.

F4 must not read the previous disc while open, continue its stream on the next
disc, or invoke a pending PIO callback after media removal. Override the BIOS
source with PHANTOM_DC_BIOS_SOURCE for baseline and mutation checks.
"""
import ast
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
CLANG = ROOT / 'toolchain/bin/clang.exe'
BIOS = Path(os.environ.get('PHANTOM_DC_BIOS_SOURCE', LAB / 'pal-prototype/dc_bios.c'))

BODY = r'''
static uint64_t ticks;
static unsigned changed, callbacks;
uint64_t platform_get_ticks_us(void) { return ticks; }
static int change_disc(int index) { ++changed; return index == 1 ? 0 : -1; }
static unsigned api(SH4CPU *c,unsigned r4,unsigned r5,unsigned fn) {
    c->r[4]=r4;c->r[5]=r5;call(c,BIOS_ENTRY_GDROM2,fn);return c->r[0];
}
void sh4_call_indirect(SH4CPU *c) {
    if(c->pc==0x8c007000u) { ++callbacks; return; }
    harness_indirect(c);
}
static void open_tray(void) { ticks += 10000000; dc_disques_suivant(); }
static unsigned poll(SH4CPU *c,unsigned id) { return api(c,id,0x8c004000u,1); }
static void failed_read(SH4CPU *c,unsigned id,unsigned bytes,unsigned error,unsigned asc) {
    unsigned s=poll(c,id);if(s==1)s=poll(c,id);assert((int)s==-1);
    assert(sh4_read32(c,0x8c004000u)==error && sh4_read32(c,0x8c004004u)==asc);
    assert(sh4_read32(c,0x8c004008u)==bytes);
}
int main(int argc,char **argv) {
    assert(argc==2);unsigned mode=(unsigned)atoi(argv[1]);
    SH4CPU c={0}; c.ram=ram;c.ram_size=sizeof ram;c.ram_mask=sizeof ram-1;c.pr=0x8c123456;
    sh4_bios_install_vectors(&c);dc_disques_configure(2,change_disc);api(&c,0,0,3);
    sh4_write32(&c,0x8c003000,45166);sh4_write32(&c,0x8c003004,2);sh4_write32(&c,0x8c003008,0x8c020000);
    sh4_write32(&c,0x8c003300,0x0c020000);sh4_write32(&c,0x8c003304,512);
    if(mode==0) {
        /* REQSTAT deliberately maps standby to pause, unlike GetDrvStat. */
        for(unsigned i=0;i<4;i++)sh4_write32(&c,0x8c0030a0+i*4,0x8c0031a0+i*4);
        api(&c,0x8c003180,0,4);assert(sh4_read32(&c,0x8c003180)==2);
        unsigned etat=api(&c,36,0x8c0030a0,0);assert(sh4_read32(&c,0x8c0031a0)==1);
        assert(poll(&c,etat)==1 && poll(&c,etat)==2);
        unsigned id=api(&c,17,0x8c003000,0);assert(poll(&c,id)==1 && poll(&c,id)==2);
        assert(read_count==2 && dma_completions==1 && learned_bytes==4096);
    } else if(mode>=1 && mode<=4) {
        open_tray();unsigned cmd=mode==1?17:mode==2?16:mode==3?38:39;
        unsigned id=api(&c,cmd,0x8c003000,0);
        failed_read(&c,id,0,2,0x3a);
        assert(!read_count && !dma_completions && !stream_dma_ends && !learned_bytes);
        if(mode>=3)assert((int)api(&c,id,0x8c003300,mode==3?6:12)==-1);
    } else if(mode==5 || mode==6 || mode==7 || mode==8 || mode==11) {
        unsigned id=api(&c,mode==6?39:38,0x8c003000,0);
        assert(poll(&c,id)==3);
        if(mode==6)api(&c,0x8c007000u,0x77,11);
        if(mode==11)sh4_write32(&c,0x8c003304,4096);
        assert(api(&c,id,0x8c003300,mode==6?12:6)==0);
        unsigned before_read=read_count,before_dma=stream_dma_ends,before_notes=learned_bytes;
        if(mode==11)assert(poll(&c,id)==2);
        open_tray();
        if(mode==7 || mode==8)ticks+=2000000; /* no intermediate status poll */
        if(mode==6)api(&c,0,0,2); /* pending callback must be cancelled first */
        if(mode==11)assert(poll(&c,id)==2); /* already finished retains its result */
        else {
            failed_read(&c,id,512,mode==7||mode==8?6:2,mode==7||mode==8?0x28:0x3a);
            assert((int)poll(&c,id)==-1); /* durable error, never revived */
            assert((int)api(&c,id,0x8c003300,mode==6?12:6)==-1);
        }
        assert(!callbacks && read_count==before_read && stream_dma_ends==before_dma && learned_bytes==before_notes);
        if(mode==7 || mode==8)assert(changed==1 && dc_disques_courant()==1);
        if(mode==8) {
            unsigned next=api(&c,17,0x8c003000,0);assert(poll(&c,next)==1 && poll(&c,next)==2);
            assert(read_count==before_read+2 && dma_completions==1);
        }
    } else if(mode==9) {
        open_tray();
        const unsigned commands[]={20,21,23,27};
        for(unsigned k=0;k<4;k++) {
            unsigned cmd=commands[k];
            sh4_write32(&c,0x8c003000,cmd==20?4:50150);sh4_write32(&c,0x8c003004,cmd==20?4:50160);
            sh4_write32(&c,0x8c003008,0);
            unsigned id=api(&c,cmd,0x8c003000,0);failed_read(&c,id,0,2,0x3a);
            assert(audio_status==0x15 && !external_provider);
        }
    } else if(mode==10) {
        sh4_write32(&c,0x8c003000,50150);sh4_write32(&c,0x8c003004,50160);sh4_write32(&c,0x8c003008,0);
        api(&c,21,0x8c003000,0);assert(audio_status==0x11);
        open_tray();api(&c,0x8c003180,0,4);
        assert(sh4_read32(&c,0x8c003180)==6 && audio_status==0x15);
        ticks+=2000000;api(&c,0x8c003180,0,4);
        assert(sh4_read32(&c,0x8c003180)==2 && dc_disques_courant()==1);
    } else if(mode>=12 && mode<=14) {
        unsigned fn=mode==13?12:6;
        unsigned id=api(&c,mode==13?39:38,0x8c003000,0);
        assert(poll(&c,id)==3);
        sh4_write32(&c,0x8c003304,mode==14?0:4097);
        memset(ram+0x20000,0xa5,4096);
        unsigned before_commands=command_ends;
        assert((int)api(&c,id,0x8c003300,fn)==-1);
        assert(!read_count && !stream_dma_ends && !learned_bytes && command_ends==before_commands);
        for(unsigned i=0;i<4096;i++)assert(ram[0x20000+i]==0xa5);
        assert(poll(&c,id)==3 && !sh4_read32(&c,0x8c004008));
        assert(api(&c,id,0x8c003200,mode==13?13:7)==0 && sh4_read32(&c,0x8c003200)==4096);
        /* A rejected fragment leaves the valid stream available for retry. */
        sh4_write32(&c,0x8c003304,4096);
        assert(api(&c,id,0x8c003300,fn)==0 && poll(&c,id)==2);
        assert(read_count==2 && learned_bytes==4096 && stream_dma_ends==(mode==13?0:1));
        for(unsigned i=0;i<4096;i++)assert(ram[0x20000+i]==(uint8_t)(45166-150+i/2048+i%2048));
    } else return 2;
    puts("PASS synthetic BIOS tray/media regression");return 0;
}
'''


@unittest.skipUnless(CLANG.is_file(), 'Windows native clang required')
class GdromTrayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parsed=ast.parse((LAB/'test_bios_gd2.py').read_text(encoding='utf-8'))
        text=next(ast.literal_eval(n.value) for n in parsed.body if isinstance(n,ast.Assign)
                  and any(isinstance(t,ast.Name) and t.id=='HARNESS' for t in n.targets))
        text=text[:text.index('int main(void) {')]
        text=re.sub(r'int dc_disques_(?:etat_lecteur|courant)\(void\) \{ return [0-9]+; \}\n', '', text)
        text=text.replace('void sh4_call_indirect(', 'void harness_indirect(')
        text=text.replace('assert(dest==0x8c020000);', 'assert((dest & 0x1fffffffu)>=0x0c020000u && (dest & 0x1fffffffu)<0x0c021000u);')
        cls.temp=tempfile.TemporaryDirectory(prefix='phantom-gd-tray-');cls.addClassCleanup(cls.temp.cleanup)
        folder=Path(cls.temp.name);source=folder/'probe.c'
        source.write_text('#include <stdlib.h>\n#include "hal/dc_disques.h"\n'+text+BODY,encoding='utf-8')
        cls.binaries=[]
        for opt in ('O0','O2'):
            exe=folder/('tray-'+opt+'.exe')
            build=subprocess.run([str(CLANG),'-std=c11','-'+opt,'-I'+str(LAB/'dcrecomp/include'),'-I'+str(LAB/'pal-prototype'),
                str(source),str(BIOS),str(LAB/'dcrecomp/src/hal/dc_disques.c'),'-o',str(exe)],
                capture_output=True,text=True,timeout=60)
            if build.returncode:raise AssertionError(build.stdout+build.stderr)
            cls.binaries.append((opt,exe))

    def check(self,mode):
        for opt,exe in self.binaries:
            with self.subTest(optimization=opt):
                run=subprocess.run([str(exe),str(mode)],capture_output=True,text=True,timeout=10)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                self.assertIn('PASS synthetic BIOS tray/media regression',run.stdout)

    def test_closed_tray_and_reqstat_standby_encoding(self):self.check(0)
    def test_dma_read_rejects_open_tray(self):self.check(1)
    def test_pio_read_rejects_open_tray(self):self.check(2)
    def test_new_dma_stream_rejects_open_tray(self):self.check(3)
    def test_new_pio_stream_rejects_open_tray(self):self.check(4)
    def test_partial_dma_stream_fails_without_extra_bytes(self):self.check(5)
    def test_partial_pio_cancels_pending_callback(self):self.check(6)
    def test_stream_cannot_continue_on_new_disc_after_unobserved_open(self):self.check(7)
    def test_new_command_can_read_the_new_disc(self):self.check(8)
    def test_audio_and_seek_reject_open_tray(self):self.check(9)
    def test_drive_status_stops_audio_when_tray_opens(self):self.check(10)
    def test_already_finished_stream_keeps_claude_completion_result(self):self.check(11)
    def test_oversized_dma_fragment_rejected_without_progress_or_irq(self):self.check(12)
    def test_oversized_pio_fragment_rejected_without_progress_or_irq(self):self.check(13)
    def test_empty_dma_fragment_rejected_without_progress_or_irq(self):self.check(14)


if __name__=='__main__':unittest.main(verbosity=2)
