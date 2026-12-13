"""Type de la liste annoncée par un End Of List (vraie puce TA du moteur, paquets écrits à la main).

Sega GT (13/12/2026) n'envoie parfois, pour sa liste opaque vide, que des marqueurs
de fin : aucun en-tête n'ouvre la liste. La console lit alors le type dans le
marqueur lui-même. Le moteur annonçait le type de la liste précédente ; le jeu
attendait la fin de la sienne pendant dix balayages, une image sur deux (3 images/s)."""
from pathlib import Path
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'

ESSAI = r'''
#include "pvr2_ta.c"
static char vus[256]; static int n;
void dc_hw_raise_istnrm(int bit) { n += snprintf(vus + n, sizeof(vus) - n, "%d ", bit); }
struct DCHardware *sh4_get_hardware(void) { return NULL; }
uint32_t dc_hw_read32(struct DCHardware *hw, uint32_t phys) { return 0; }
static void paquet(uint32_t pcw) { uint32_t d[8] = { pcw }; pvr2_ta_write(d); }
static void attendu(const char *quoi, const char *bits) {
    printf("%s %s : %s\n", strcmp(vus, bits) ? "FAIL" : "PASS", quoi, vus); n = 0; vus[0] = 0;
}
int main(void) {
    pvr2_ta_init(); pvr2_ta_reset();
    paquet(0x80000000); paquet(0); paquet(0x81000000); paquet(0); paquet(0x82000000); paquet(0);
    attendu("trois listes ouvertes", "7 8 9 ");
    pvr2_ta_reset(); paquet(0); paquet(0);
    paquet(0x81000000); paquet(0); paquet(0x82000000); paquet(0);
    attendu("liste opaque reduite a ses marqueurs", "7 7 8 9 ");
    pvr2_ta_reset(); paquet(0x02000000); paquet(0x04000000);
    attendu("marqueurs qui portent leur type", "9 21 ");
    pvr2_ta_reset(); paquet(0x83000000); paquet(0x81000000); paquet(0);
    attendu("liste ouverte : son type, pas celui du marqueur", "10 ");
    return 0;
}
'''


@unittest.skipUnless(CLANG.exists(), 'Windows project toolchain unavailable')
class FinDeListe(unittest.TestCase):
    def test_type_annonce(self):
        with tempfile.TemporaryDirectory(prefix='pvr2-fin-') as tmp:
            src, exe = Path(tmp) / 'essai.c', Path(tmp) / 'essai.exe'
            src.write_text(ESSAI, encoding='utf-8')
            construit = subprocess.run(
                [str(CLANG), '-O1', '-ffunction-sections', '-Wl,--gc-sections', '-I' + str(LAB / 'dcrecomp/include'),
                 '-I' + str(LAB / 'dcrecomp/src/hal'), str(src), '-o', str(exe)], capture_output=True, text=True, timeout=120)
            self.assertEqual(construit.returncode, 0, construit.stderr)
            fait = subprocess.run([str(exe)], capture_output=True, text=True, timeout=45)
            lignes = [l for l in fait.stdout.splitlines() if l.startswith(('PASS', 'FAIL'))]
            self.assertEqual((fait.returncode, len(lignes), [l for l in lignes if l.startswith('FAIL')]), (0, 4, []), fait.stdout)


if __name__ == '__main__':
    unittest.main()
