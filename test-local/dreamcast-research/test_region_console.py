"""La console annoncée est celle de la région du disque (vrai dc_bios.c, faux disque)."""
import subprocess, tempfile, unittest, os, re
from pathlib import Path
import build_pal_prototype as B
ICI = Path(__file__).resolve().parent
BANC = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static char zone[9]; static uint32_t ou; static unsigned pistes;
int pal_chd_sector(uint32_t lba, unsigned char out[2048]) {
    if (lba != ou) { if (lba == 45000) return -1; memset(out, 0, 2048); return 0; }
    memset(out, 32, 2048); memcpy(out, "SEGA SEGAKATANA SEGA ENTERPRISES", 32); memcpy(out + 0x30, zone, 8); return 0;
}
unsigned pal_chd_track_count(void) { return pistes; }
int pal_chd_track_info(unsigned n, uint32_t *d, uint32_t *f, unsigned *c) {
    if (!n || n > pistes) return -1;
    *d = (n - 1) * 11702 + 150; *f = *d + 1000; *c = 4; return 0;
}
%s
int main(int argc, char **argv) {
    snprintf(zone, sizeof zone, "%%-8s", argv[1]); ou = (uint32_t)strtoul(argv[2], 0, 0); pistes = (unsigned)atoi(argv[3]);
    flash_init();
    const uint8_t *b = g_flash_store + 0x1C000 + 64; uint16_t crc = flash_crc(b);
    printf("%%.5s %%.5s %%d %%d %%d\n", dc_bios_factory_settings(), g_flash_store + 0x1A000, dc_bios_console_language(), b[7],
           b[62] == (uint8_t)crc && b[63] == (uint8_t)(crc >> 8));
    return 0;
}
'''

def extrait(source):
    a = source.index('#define FLASH_SIZE'); b = source.index('void sh4_bios_set_flashrom')
    return source[a:b]

class RegionConsole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.TemporaryDirectory(prefix='phantom-region-'); d = Path(cls.t.name)
        cls.profil = d / 'profil'; (cls.profil / 'PhantomStation').mkdir(parents=True)
        (d / 'b.c').write_text(BANC % extrait((ICI / 'pal-prototype/dc_bios.c').read_text('utf-8')), 'utf-8')
        cls.exe = d / 'b.exe'
        r = subprocess.run([str(B.TOOLS / 'clang.exe'), '-std=c11', '-w', str(d / 'b.c'), '-o', str(cls.exe)], capture_output=True, text=True)
        if r.returncode: raise AssertionError(r.stderr)
    @classmethod
    def tearDownClass(cls): cls.t.cleanup()
    def console(self, zone, langue='fr', force=None, secteur=45000, pistes=3):
        (self.profil / 'PhantomStation/language.txt').write_text(langue)
        env = {k: v for k, v in os.environ.items() if not k.startswith('PHANTOM_')}; env['LOCALAPPDATA'] = str(self.profil)
        if force: env['PHANTOM_DC_LANGUE'] = force
        r = subprocess.run([str(self.exe), zone, str(secteur), str(pistes)], capture_output=True, text=True, env=env, check=True).stdout.split()
        self.assertEqual(r[0], r[1], 'usine'); self.assertEqual(r[2], r[3], 'langue'); self.assertEqual(r[4], '1', 'somme')
        return r[0], int(r[2])
    def test_disque_europeen_garde_la_langue_choisie(self):
        self.assertEqual(self.console('  E'), ('00211', 3)); self.assertEqual(self.console('  E', 'de'), ('00211', 2))
    def test_disque_americain(self):
        self.assertEqual(self.console(' U'), ('00110', 1))
    def test_disque_japonais(self):
        self.assertEqual(self.console('J'), ('00000', 0))
    def test_disque_de_plusieurs_regions(self):
        self.assertEqual(self.console('JUE'), ('00211', 3)); self.assertEqual(self.console('JU'), ('00110', 1))
    def test_langue_imposee(self):
        self.assertEqual(self.console(' U', force='es'), ('00110', 4)); self.assertEqual(self.console('J', force='fr'), ('00000', 3))
    def test_en_tete_sur_une_autre_piste(self):
        self.assertEqual(self.console(' U', secteur=11702, pistes=2), ('00110', 1))
    def test_sans_en_tete_ou_region_vide(self):
        self.assertEqual(self.console(' U', secteur=999999), ('00211', 3)); self.assertEqual(self.console(''), ('00211', 3))
    def test_memoire_du_demarrage(self):
        s = (ICI / 'pal-prototype/generic_main.c').read_text('utf-8')
        self.assertRegex(s, r'memcpy\(cpu\.ram \+ 0x70, dc_bios_factory_settings\(\), 5\)')
        self.assertLess(s.index('pal_chd_open_stream(disc)'), s.index('dc_bios_factory_settings()'))

if __name__ == '__main__': unittest.main()
