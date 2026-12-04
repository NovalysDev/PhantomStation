"""Default Maple DeviceInfo layout and exact response size, no game or SDL.

Primary reference: Flycast core/hw/maple/maple_devs.cpp,
maple_sega_controller::dma/get_capabilities/get_device_current.
The 112-byte payload is functions+3 function-data words, area/connector,
name[30], license[60], standby/max currents[2] each.
"""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

import test_balayage_holly as holly

LAB=holly.LAB
ROOT=LAB.parents[1]
HW=holly.HW

HARNESS=r'''
#include "hal/dc_hardware.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
$STRUCT
static uint8_t ram[16*1024*1024];
uint8_t *sh4_get_ram_ptr(void) { return ram; }
uint32_t sh4_get_ram_size(void) { return sizeof ram; }
uint32_t sh4_get_ram_mask(void) { return sizeof ram-1; }
int dc_vmu_active(void) { return 0; }
int dc_vmu_read(unsigned b,uint8_t out[512]) { (void)b;(void)out;return 0; }
int dc_vmu_write(unsigned b,unsigned phase,const uint8_t *p,size_t n) { (void)b;(void)phase;(void)p;(void)n;return 0; }
uint16_t dc_cinematic_buttons(void) { return 0; }
static const char *legacy_flag;
static char *fixture_getenv(const char *key) {
    return !strcmp(key,"DCRECOMP_TEST_CONTROLLER_DESCRIPTOR") ? (char *)legacy_flag : NULL;
}
#define getenv fixture_getenv
$DMA
static unsigned checks;
#define CHECK(x) do { ++checks; if(!(x)) { fprintf(stderr,"FAIL line %d: %s\n",__LINE__,#x);return 1; } } while(0)
static uint32_t *response(void) { return (uint32_t *)(ram+0x2000); }
static void request(DCHardware *hw,unsigned port,unsigned host) {
    uint32_t *table=(uint32_t *)(ram+0x1000);
    table[0]=0x80000000u|(port<<16); /* last, one-word DeviceRequest frame */
    table[1]=0x0c002000u;
    table[2]=(host<<16)|(((port<<6)|0x20u)<<8)|1u;
    memset((uint8_t *)response()-4,0xa5,4+116+32);
    dc_maple_dma(hw,0x0c001000u);
}
static int check_response(unsigned port,unsigned host) {
    const uint32_t *resp=response();
    const uint8_t *payload=(const uint8_t *)&resp[1];
    static const char name[]="Dreamcast Controller";
    static const char brand[]="Produced By or Under License From SEGA ENTERPRISES,LTD.";
    /* No write before the response or beyond its 4 + 112 advertised bytes. */
    CHECK(resp[-1]==0xa5a5a5a5u);
    for(unsigned i=116;i<148;i++)CHECK(((const uint8_t *)resp)[i]==0xa5);
    CHECK(resp[0]==(0x05u|(host<<8)|(((port<<6)|0x20u)<<16)|(28u<<24)));
    CHECK((resp[0]>>24)*4u==112u);
    CHECK(resp[1]==0x01000000u);
    CHECK(resp[2]==0xfe060f00u);
    CHECK(resp[3]==0 && resp[4]==0);
    CHECK(payload[16]==0xff && payload[17]==0);
    CHECK(!memcmp(payload+18,name,sizeof name-1));
    for(unsigned i=sizeof name-1;i<30;i++)CHECK(payload[18+i]==' ');
    CHECK(!memcmp(payload+48,brand,sizeof brand-1));
    for(unsigned i=sizeof brand-1;i<60;i++)CHECK(payload[48+i]==' ');
    for(unsigned i=18;i<108;i++)CHECK(payload[i]!=0);
    CHECK((payload[108]|((unsigned)payload[109]<<8))==0x01aeu);
    CHECK((payload[110]|((unsigned)payload[111]<<8))==0x01f4u);
    return 0;
}
int main(void) {
    static DCHardware hw;
    unsigned char baseline[116];
    hw.controller_connected[0]=hw.controller_connected[2]=true;
    legacy_flag=NULL;
    request(&hw,0,0);
    if(check_response(0,0))return 1;
    memcpy(baseline,response(),sizeof baseline);
    /* Existing diagnostic scripts may still pass the obsolete flag. Its
     * presence and textual value must never change a real device response. */
    legacy_flag="1";request(&hw,0,0);
    if(check_response(0,0))return 1;
    CHECK(!memcmp(baseline,response(),sizeof baseline));
    legacy_flag="0";request(&hw,0,0);
    if(check_response(0,0))return 1;
    CHECK(!memcmp(baseline,response(),sizeof baseline));
    /* Address bytes still route a nonzero host on another Maple bus. */
    legacy_flag=NULL;request(&hw,2,0x80);
    if(check_response(2,0x80))return 1;
    printf("PASS %u default Maple descriptor checks\n",checks);
    return 0;
}
'''


def native_source():
    return (HARNESS.replace('$STRUCT',holly.structure())
            .replace('$DMA',holly.fonction(HW,'void dc_maple_dma(DCHardware *hw, uint32_t mdstar) {')))


class DefaultDescriptor(unittest.TestCase):
    def test_default_and_legacy_flag_have_exact_same_safe_device_info(self):
        clang=ROOT/'toolchain/bin/clang.exe'
        if not clang.is_file():
            self.skipTest('bundled native compiler required')
        temp=ROOT/'work/reprise-20261204/descriptor-dc/tmp';temp.mkdir(parents=True,exist_ok=True)
        env=dict(os.environ,TEMP=str(temp),TMP=str(temp),PATH=str(clang.parent)+os.pathsep+os.environ.get('PATH',''))
        with tempfile.TemporaryDirectory(prefix='descriptor-',dir=temp)as directory:
            work=Path(directory);source=work/'descriptor.c';source.write_text(native_source(),encoding='utf-8')
            for level in ('-O0','-O2'):
                with self.subTest(level=level):
                    exe=work/('descriptor'+level+'.exe')
                    build=subprocess.run([str(clang),'-std=c11',level,'-Wall','-Werror=implicit-function-declaration',
                                          '-I',str(holly.ENGINE/'include'),str(source),'-o',str(exe)],
                                         cwd=ROOT,env=env,capture_output=True,text=True,timeout=60)
                    self.assertEqual(build.returncode,0,build.stdout+build.stderr)
                    run=subprocess.run([str(exe)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=30)
                    self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                    self.assertRegex(run.stdout,r'PASS \d+ default Maple descriptor checks')


if __name__=='__main__':
    unittest.main(verbosity=2)
