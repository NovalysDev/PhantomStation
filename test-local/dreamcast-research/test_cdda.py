"""CD audio regressions with hand-written PCM fixtures; no disc or game."""
from pathlib import Path
import ast
import os
import re
import subprocess
import tempfile
import unittest

LAB=Path(__file__).resolve().parent
PROJECT=LAB.parents[1]
CLANG=PROJECT/'toolchain/bin/clang.exe'
READER=LAB/'pal-prototype/pal_chd.c'

def extract(text,signature):
    start=text.index(signature);end=text.index('{',start)+1;depth=1
    while depth:
        depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[start:end]

def transport(text):
    return text[text.index('/* CD audio transport.'):text.index('static uint32_t le32')]

TRANSPORT_PREFIX = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stddef.h>
static int reads,failed;
unsigned pal_chd_track_count(void){return 4;}
int pal_chd_track_info(unsigned n,uint32_t *first,uint32_t *end,unsigned *flags){
 const uint32_t a[]={150,450,45150,50150},b[]={450,452,50150,50152};
 if(!n||n>4)return -1;
 if(first)*first=a[n-1];if(end)*end=b[n-1];if(flags)*flags=(n&1)?4:0;return 0;
}
int pal_chd_audio_sector(uint32_t fad,int16_t out[1176]){
 reads++;if(failed || (fad!=450 && fad!=451 && fad!=50150 && fad!=50151))return -1;
 for(unsigned i=0;i<588;i++){out[i*2]=(int16_t)(1000+i);out[i*2+1]=(int16_t)(-2000-(int)i);}return 0;
}
'''

TRANSPORT_MAIN = r'''
int main(void){
 int16_t pcm[2];uint32_t fad;unsigned repeat;
 assert(pal_cdda_status(&fad,&repeat)==0x15 && !fad && !repeat);
 assert(pal_cdda_play(45150,45152,0)==-1); /* data is not audio */
 assert(pal_cdda_play(450,450,0)==-1 && pal_cdda_play(450,452,16)==-1);
 assert(pal_cdda_play(450,452,0)==0);
 for(int i=0;i<17;i++)pal_cdda_sample(pcm);
 assert(pcm[0]==1016 && pcm[1]==-2016 && reads==1);
 pal_cdda_pause();for(int i=0;i<30;i++){pal_cdda_sample(pcm);assert(!pcm[0]&&!pcm[1]);}
 assert(pal_cdda_status(&fad,&repeat)==0x12 && fad==450 && reads==1);
 pal_cdda_resume();pal_cdda_sample(pcm);assert(pcm[0]==1017 && pcm[1]==-2017);
 pal_cdda_stop();assert(pal_cdda_status(&fad,&repeat)==0x15);
 assert(!pal_cdda_play(450,452,2));reads=0;
 for(int i=0;i<588*2*3;i++)pal_cdda_sample(pcm);
 assert(reads==6 && pal_cdda_status(&fad,&repeat)==0x13 && fad==451 && !repeat);
 pal_cdda_sample(pcm);assert(!pcm[0]&&!pcm[1]);
 assert(!pal_cdda_play(50150,50152,15));reads=0;
 for(int i=0;i<588*2*4+1;i++)pal_cdda_sample(pcm);
 assert(pal_cdda_status(&fad,&repeat)==0x11 && repeat==15 && fad==50150 && reads==9);
 assert(pal_cdda_seek(10000)==-1);
 assert(!pal_cdda_seek(50151));assert(pal_cdda_status(&fad,&repeat)==0x12 && fad==50151);
 pal_cdda_resume();pal_cdda_sample(pcm);assert(pcm[0]==1000);
 failed=1;assert(!pal_cdda_play(450,452,0));pal_cdda_sample(pcm);
 assert(!pcm[0]&&!pcm[1] && pal_cdda_status(&fad,&repeat)==0x14);
 pal_cdda_stop();assert(pal_cdda_status(0,0)==0x15);
 puts("PASS: actual PCM, boundaries, pause/resume, repeats, seek, read error, data rejection");
 return 0;
}
'''

RAW_PREFIX = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef void chd_file;
#define CHDERR_NONE 0
static unsigned ntracks,per_hunk,hunk_bytes,cached=UINT32_MAX;
static chd_file *disc;
static unsigned char *buffer;
static unsigned reads;static int fail_read;
static int chd_read(chd_file *f,uint32_t hunk,void *out){
 (void)f;(void)hunk;reads++;if(fail_read)return -1;
 unsigned char *bytes=out;memset(bytes,0,hunk_bytes);
 for(unsigned frame=0;frame<per_hunk;frame++)for(unsigned i=0;i<1176;i++){
  uint16_t sample=(uint16_t)(int16_t)((i&1)?-1000-(int)frame:2000+(int)frame);
  bytes[frame*2448+i*2]=(unsigned char)(sample>>8);bytes[frame*2448+i*2+1]=(unsigned char)sample;
 }return 0;
}
'''

RAW_MAIN = r'''
int main(void){
 per_hunk=4;hunk_bytes=2448*4;buffer=calloc(hunk_bytes,1);assert(buffer);
 ntracks=4;tracks[0]=(Track){0,300,0,1,4};tracks[1]=(Track){300,302,4,0,0};
 tracks[2]=(Track){45000,45010,8,1,4};tracks[3]=(Track){45010,45012,20,0,0};
 int16_t samples[1176];assert(!pal_chd_audio_sector(450,samples));
 assert(samples[0]==2000 && samples[1]==-1000 && samples[1174]==2000);
 assert(!pal_chd_audio_sector(451,samples));assert(samples[0]==2001 && samples[1]==-1001);
 assert(pal_chd_audio_sector(45150,samples)==-1 && pal_chd_audio_sector(149,samples)==-1);
 assert(!pal_cdda_play(450,452,0));int16_t pcm[2];pal_cdda_sample(pcm);
 assert(pcm[0]==2000 && pcm[1]==-1000);
 unsigned char data[2048];assert(!pal_chd_sector(45000,data));
 pal_cdda_sample(pcm);assert(pcm[0]==2000 && pcm[1]==-1000); /* shared hunk cache was overwritten */
 for(unsigned i=2;i<588;i++)pal_cdda_sample(pcm);
 pal_cdda_sample(pcm);assert(pcm[0]==2001 && pcm[1]==-1001);
 for(unsigned i=1;i<588;i++)pal_cdda_sample(pcm);
 assert(pal_cdda_status(NULL,NULL)==0x13);
 fail_read=1;cached=UINT32_MAX;assert(!pal_cdda_play(450,452,0));pal_cdda_sample(pcm);
 assert(pal_cdda_status(NULL,NULL)==0x14 && !pcm[0]&&!pcm[1]);
 free(buffer);puts("PASS: real reader big-endian stereo, data rejection, shared-cache isolation, end-of-play, read failure");
 return 0;
}
'''

AICA_BODY = r'''
#include <assert.h>
#define MARGE(v) ((int)(((long long)(v)*20000)>>15))
static unsigned provided;
static void provider(int16_t stereo[2]) {stereo[0]=1234;stereo[1]=-2345;provided++;}
static uint32_t regs[0x8000/4];
static void program(unsigned input) {
 memset(regs,0,sizeof regs);
 regs[DSP_MPRO+1]=0x8000u|(1u<<13)|(input<<7);
 regs[DSP_MPRO+2]=2;
 regs[DSP_MPRO+6]=0x1000u|(2u<<8)|2u;
 regs[DSP_COEF]=0x7ff8;
 regs[DSP_SORTIES+2]=0xf1f;
}
int main(void) {
 uint8_t *ram=calloc(0x200000,1);int16_t out[64];assert(ram);
 aica_pcm_reset();aica_pcm_set_external(provider);
 regs[DSP_SORTIES+16]=0xf1f;regs[DSP_SORTIES+17]=0xf0f;
 aica_pcm_mix(regs,ram,out,1);
 assert(out[0]==MARGE(1234) && out[1]==MARGE(-2345) && provided==1);
 aica_pcm_set_master(0,0);aica_pcm_mix(regs,ram,out,16);
 assert(provided==17);for(int i=0;i<32;i++)assert(out[i]==0);
 aica_pcm_set_master(15,1);aica_pcm_mix(regs,ram,out,1);
 assert(out[0]==MARGE((1234-2345)/2) && out[1]==out[0]);
 aica_pcm_reset();program(0x30);aica_pcm_mix(regs,ram,out,8);
 assert(abs(out[14]-MARGE(1234))<=2 && !out[15]);
 aica_pcm_reset();program(0x31);aica_pcm_mix(regs,ram,out,8);
 assert(abs(out[14]-MARGE(-2345))<=2 && !out[15]);
 aica_pcm_set_external(NULL);aica_pcm_mix(regs,ram,out,8);assert(!out[14]&&!out[15]);
 free(ram);puts("PASS: CDDA stereo routes, master mute keeps transport running, mono, DSP EXTS left/right, disconnect");
 return 0;
}
'''

END_TO_END = r'''
static int fail_hunk;
chd_error chd_read(chd_file *file,uint32_t hunk,void *out){
 (void)file;(void)hunk;
 if(fail_hunk)return CHDERR_READ_ERROR;
 unsigned char *bytes=out;memset(bytes,0,4*2448);
 for(unsigned frame=0;frame<4;frame++)for(unsigned i=0;i<1176;i++){
  uint16_t sample=(uint16_t)(int16_t)((i&1)?-1000-(int)frame:2000+(int)frame);
  bytes[frame*2448+i*2]=(unsigned char)(sample>>8);bytes[frame*2448+i*2+1]=(unsigned char)sample;
 }return CHDERR_NONE;
}
#define MARGE(v) ((int)(((long long)(v)*20000)>>15))
int main(void){
 per_hunk=4;hunk_bytes=4*2448;buffer=calloc(hunk_bytes,1);assert(buffer);
 ntracks=5;tracks[0]=(Track){0,300,0,1,4};tracks[1]=(Track){300,302,4,0,0};
 tracks[2]=(Track){45000,50000,8,1,4};tracks[3]=(Track){50000,50002,20,0,0};
 tracks[4]=(Track){50004,50006,24,0,0};
 SH4CPU c={0};c.ram=ram;c.ram_size=sizeof ram;c.ram_mask=sizeof ram-1;c.pr=0x8c123456;
 uint8_t *sound=calloc(0x200000,1);static uint32_t regs[0x8000/4];static int16_t out[2*5000];assert(sound);
 aica_pcm_reset();regs[0x2040/4]=0xf1f;regs[0x2044/4]=0xf0f;
 sh4_write32(&c,0x8c003000,4);sh4_write32(&c,0x8c003004,4);sh4_write32(&c,0x8c003008,0);
 c.r[4]=20;c.r[5]=0x8c003000;commande(&c,BIOS_ENTRY_GDROM2);
 assert(pal_cdda_status(0,0)==0x11);
 aica_pcm_mix(regs,sound,out,100);assert(out[0]==MARGE(2000)&&out[1]==MARGE(-1000));
 sh4_write32(&c,0x8c003020,1);sh4_write32(&c,0x8c003024,14);sh4_write32(&c,0x8c003028,0x8c003200);
 c.r[4]=34;c.r[5]=0x8c003020;commande(&c,BIOS_ENTRY_GDROM2);
 assert(sh4_read8(&c,0x8c003201)==0x11&&sh4_read8(&c,0x8c003205)==4);
 c.r[4]=22;c.r[5]=0;commande(&c,BIOS_ENTRY_GDROM2);aica_pcm_mix(regs,sound,out,30);
 for(int i=0;i<60;i++)assert(out[i]==0);assert(g_cdda.offset==100);
 c.r[4]=23;commande(&c,BIOS_ENTRY_GDROM2);aica_pcm_mix(regs,sound,out,488);aica_pcm_mix(regs,sound,out,1);
 assert(out[0]==MARGE(2001)&&out[1]==MARGE(-1001));
 for(unsigned i=0;i<4;i++)sh4_write32(&c,0x8c003040+i*4,0x8c003240+i*4);
 c.r[4]=36;c.r[5]=0x8c003040;commande(&c,BIOS_ENTRY_GDROM2);
 assert(sh4_read32(&c,0x8c003240)==3 && sh4_read32(&c,0x8c003244)==4);
 assert(sh4_read32(&c,0x8c003248)==(0x10000000u|50151u));
 aica_pcm_set_master(0,0);aica_pcm_mix(regs,sound,out,587);
 assert(pal_cdda_status(0,0)==0x13);for(unsigned i=0;i<587*2;i++)assert(!out[i]);
 sh4_write32(&c,0x8c003000,50150);sh4_write32(&c,0x8c003004,50151);sh4_write32(&c,0x8c003008,15);
 c.r[4]=21;c.r[5]=0x8c003000;commande(&c,BIOS_ENTRY_GDROM2);aica_pcm_mix(regs,sound,out,5000);
 unsigned repeat;assert(pal_cdda_status(0,&repeat)==0x11 && repeat==15);
 c.r[4]=33;c.r[5]=0;commande(&c,BIOS_ENTRY_GDROM2);aica_pcm_mix(regs,sound,out,16);
 assert(pal_cdda_status(0,0)==0x15);for(int i=0;i<32;i++)assert(!out[i]);
 c.r[4]=36;c.r[5]=0x8c003040;commande(&c,BIOS_ENTRY_GDROM2);
 assert(sh4_read32(&c,0x8c003248)==(0x10000000u|50150u)); /* stop preserves drive head */
 fail_hunk=1;cached=UINT32_MAX;
 c.r[4]=21;c.r[5]=0x8c003000;commande(&c,BIOS_ENTRY_GDROM2);aica_pcm_mix(regs,sound,out,1);
 assert(pal_cdda_status(0,0)==0x14 && !out[0]&&!out[1]);
 c.r[4]=0x8c003280;call(&c,BIOS_ENTRY_GDROM2,4);assert(sh4_read32(&c,0x8c003280)==9);
 fail_hunk=0;cached=UINT32_MAX;aica_pcm_set_master(15,0);
 sh4_write32(&c,0x8c003000,4);sh4_write32(&c,0x8c003004,5);sh4_write32(&c,0x8c003008,0);
 c.r[4]=20;c.r[5]=0x8c003000;commande(&c,BIOS_ENTRY_GDROM2);
 aica_pcm_mix(regs,sound,out,6*588);
 assert(out[0]!=0 && out[(1176-1)*2]!=0 && out[2352*2]!=0);
 for(unsigned i=1176;i<2352;i++)assert(!out[i*2]&&!out[i*2+1]);
 assert(pal_cdda_status(0,0)==0x13);
 free(sound);free(buffer);
 puts("PASS: complete native BIOS/CDDA/CHD/AICA path, actual stereo samples, pause/resume, drive status, muted completion, infinite repeat, stop and read error");
 return 0;
}
'''

@unittest.skipUnless(CLANG.is_file(), 'native Windows compiler required')
class CdAudioTests(unittest.TestCase):
    def native(self,code,extras=()):
        with tempfile.TemporaryDirectory(prefix='phantom-cdda-') as tmp:
            folder=Path(tmp).resolve()
            self.assertTrue(folder.is_relative_to(Path(tempfile.gettempdir()).resolve()))
            source=folder/'probe.c';source.write_text(code,encoding='utf-8')
            executable=folder/'probe.exe'
            env=os.environ.copy()
            env['PATH']=str(LAB/'libchdr-build')+os.pathsep+str(CLANG.parent)+os.pathsep+env.get('PATH','')
            for key in ('PHANTOM_DC_DSP','PHANTOM_DC_MIX_TRACE','PHANTOM_DC_DSP_REGS'):
                env.pop(key,None)
            command=[str(CLANG),'-std=c11','-O1','-I',str(LAB/'dcrecomp/include'),
                     '-I',str(LAB/'libchdr-6cde5348eb118da3baf94f75a69577a005a484fd/include'),
                     str(source),*map(str,extras),'-o',str(executable)]
            build=subprocess.run(command,capture_output=True,text=True,env=env,timeout=30)
            self.assertEqual(build.returncode,0,build.stderr)
            run=subprocess.run([str(executable)],capture_output=True,text=True,env=env,timeout=10)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            self.assertIn('PASS:',run.stdout)

    def test_transport_repeat_pause_seek_and_errors(self):
        self.native(TRANSPORT_PREFIX+transport(READER.read_text())+TRANSPORT_MAIN)

    def test_real_chd_audio_endian_and_cache_isolation(self):
        text=READER.read_text()
        declaration=re.search(r'typedef struct \{[^\n]+\} Track;',text).group()
        functions='\n'.join(extract(text,s) for s in ('unsigned pal_chd_track_count(void)',
            'int pal_chd_track_info(', 'int pal_chd_audio_sector(', 'int pal_chd_sector('))
        self.native(RAW_PREFIX+declaration+'\nstatic Track tracks[99];\n'+functions+transport(text)+RAW_MAIN)

    def test_external_volume_pan_mute_mono_and_dsp(self):
        include='#include "'+(LAB/'dcrecomp/src/hal/aica_pcm.c').as_posix()+'"\n'
        self.native(include+AICA_BODY)

    def test_real_bios_reader_transport_and_mixer_together(self):
        tree=ast.parse((LAB/'test_bios_gd2.py').read_text())
        harness=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign)
                     and any(isinstance(t,ast.Name) and t.id=='HARNESS' for t in n.targets))
        harness=harness[:harness.index('int main(void)')]
        first=harness.index('unsigned pal_chd_track_count(void)')
        last=harness.index('void phantom_learn_note_gd',first)
        harness=harness[:first]+harness[last:]
        include='\n#include "'+READER.as_posix()+'"\n#include "hal/aica_pcm.h"\n'
        self.native(harness+include+END_TO_END,[LAB/'pal-prototype/dc_bios.c',
                    LAB/'dcrecomp/src/hal/aica_pcm.c',LAB/'libchdr-build/libchdr.dll.a'])

if __name__=='__main__':unittest.main()
