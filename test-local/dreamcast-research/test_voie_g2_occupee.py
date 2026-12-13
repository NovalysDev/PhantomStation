"""Une voie G2 (puce son, extensions) se dit occupée jusqu'à ce que le jeu ait vu la fin, et ignore un second départ (vrai code de dc_hardware.c).

102 Dalmatiens (13/12/2026) tient une file de transferts vers la puce son et lit le registre
de départ avant d'en lancer un autre. Il lisait toujours 0 : le même transfert partait
plusieurs fois, une fin de trop arrivait, et une demande était perdue ; le film du début
se figeait. Même corrigé, il pouvait lire 0 pendant l'interruption de l'écran, avant celle
de fin de transfert. La file du jeu est rejouée ici avec le vrai moteur de transfert."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'

ESSAI = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hal/dc_hardware.h"
typedef struct { uint32_t hw_regs[0x2000]; uint32_t sb_istnrm; } Faux;
#define DCHardware Faux
static uint32_t hw_reg_idx(uint32_t a) { return a >= 0x005F6800 && a < 0x005FA000 ? (a - 0x005F6800) / 4 : 0; }
static uint8_t ram[1 << 16], aica[1 << 16]; static int copies;
#define DMA_OFF_DEVICE 0x00
#define DMA_OFF_ROOT   0x04
#define DMA_OFF_LEN    0x08
#define DMA_OFF_START  0x18
$OCCUPE
static void run_dma(DCHardware *hw, uint32_t base, int bit, const char *nom) {
    uint32_t len = hw->hw_regs[hw_reg_idx(base + DMA_OFF_LEN)]; (void)nom; copies++;
    memcpy(aica + hw->hw_regs[hw_reg_idx(base)], ram + hw->hw_regs[hw_reg_idx(base + DMA_OFF_ROOT)], len);
    g2_start_busy(base, bit, len);
}
$DEPART
static void ecrire(DCHardware *hw, uint32_t phys, uint32_t val) { switch (phys) {
$CAS
    default: hw->hw_regs[hw_reg_idx(phys)] = val; } }
static void retirer(DCHardware *hw) {
    g_g2_polls++;
$FIN
}
static Faux hw; static int fautes;
static void voir(const char *quoi, int ok) { printf("%s %s\n", ok ? "PASS" : "FAIL", quoi); fautes += !ok; }
static uint32_t lire(uint32_t a) { DCHardware *h = &hw; retirer(h); switch (a) {
$LECTURES
    } return h->hw_regs[hw_reg_idx(a)]; }
/* La file du jeu : demande, lancement si la voie est libre, fin de transfert. */
static struct { uint32_t de, vers, len; int faite; } file[64]; static int lu, ecrit;
static void lancer(void) {
    if (lire(0x005F7818) || lu == ecrit) return;
    ecrire(&hw, 0x005F7800, file[lu].vers); ecrire(&hw, 0x005F7804, file[lu].de); ecrire(&hw, 0x005F7808, file[lu].len);
    ecrire(&hw, 0x005F7818, 1);
}
static void fin(void) { file[lu % 64].faite += lu < ecrit; lu++; hw.sb_istnrm &= ~0x8000u; lancer(); }
static void vider(void) { memset(file, 0, sizeof file); memset(aica, 0, sizeof aica); lu = ecrit = copies = 0; memset(&hw, 0, sizeof hw); memset(g_g2_busy, 0, sizeof g_g2_busy); memset(g_g2_lectures, 0, sizeof g_g2_lectures); }
int main(void) {
    static const struct { uint32_t voie; int bit; } v[4] = {{0x005F7800, 15}, {0x005F7820, 16}, {0x005F7840, 17}, {0x005F7860, 18}};
    char nom[80];
    for (int i = 0; i < 4; i++) {
        memset(&hw, 0, sizeof hw); copies = 0;
        ecrire(&hw, v[i].voie + 8, 2500); ecrire(&hw, v[i].voie + 0x18, 0);
        snprintf(nom, sizeof nom, "voie %d : ecrire 0 ne lance rien", v[i].bit); voir(nom, !copies && !hw.hw_regs[hw_reg_idx(v[i].voie + 0x18)]);
        ecrire(&hw, v[i].voie + 0x18, 1);
        snprintf(nom, sizeof nom, "voie %d : occupee apres le depart", v[i].bit); voir(nom, copies == 1 && lire(v[i].voie + 0x18) == 1 && !hw.sb_istnrm);
        ecrire(&hw, v[i].voie + 0x18, 1);
        snprintf(nom, sizeof nom, "voie %d : second depart ignore", v[i].bit); voir(nom, copies == 1);
        int tours = 0; while (lire(v[i].voie + 0x18) && tours < 1000) tours++;
        snprintf(nom, sizeof nom, "voie %d : finit et previent une fois", v[i].bit); voir(nom, tours > 3 && tours < 20 && hw.sb_istnrm == 1u << v[i].bit);
        ecrire(&hw, v[i].voie + 8, 250); ecrire(&hw, v[i].voie + 0x18, 1);
        snprintf(nom, sizeof nom, "voie %d : repart ensuite", v[i].bit); voir(nom, copies == 2);
        for (tours = 0; tours < 50; tours++) retirer(&hw);
    }
    memset(&hw, 0, sizeof hw); copies = 0;
    ecrire(&hw, 0x005F7808, 25000); ecrire(&hw, 0x005F7818, 1); ecrire(&hw, 0x005F7868, 250); ecrire(&hw, 0x005F7878, 1);
    voir("deux voies differentes ensemble", copies == 2 && hw.hw_regs[hw_reg_idx(0x005F7818)] && hw.hw_regs[hw_reg_idx(0x005F7878)]);
    for (int t = 0; t < 500; t++) retirer(&hw);
    for (int i = 0; i < (int)sizeof ram; i++) ram[i] = (uint8_t)(i * 7 + i / 256);
    /* L'ecran interrompt toutes les `pas` verifications et lance lui aussi la file ; la fin n'est traitee qu'au tour suivant. */
    for (int pas = 1; pas <= 7; pas++) {
        vider(); ecrire(&hw, 0x005F6920, 0x8000);
        for (int i = 0; i < 48; i++) {                     /* trois demandes d'affilee, comme les trois flux du jeu */
            file[ecrit].de = i * 1024; file[ecrit].vers = i * 1024; file[ecrit].len = 1024; ecrit++; lancer();
            if (i % 3 == 2) for (int t = 0; t < 60; t++) { int due = (hw.sb_istnrm & 0x8000u) != 0; retirer(&hw); if (t % pas == 0) lancer(); if (due) fin(); }
        }
        int faites = 0; for (int i = 0; i < 48; i++) faites += file[i].faite == 1;
        snprintf(nom, sizeof nom, "file du jeu, ecran tous les %d : chaque demande faite une fois", pas);
        voir(nom, faites == 48 && lu == ecrit && copies == 48 && !memcmp(ram, aica, 48 * 1024));
    }
    for (int i = 0; i < 4; i++) for (int m = 0; m < 4; m++) {
        static const uint32_t iml[4] = {0, 0x005F6910, 0x005F6920, 0x005F6930};
        vider(); if (m) ecrire(&hw, iml[m], 1u << v[i].bit);
        ecrire(&hw, v[i].voie + 8, 250); ecrire(&hw, v[i].voie + 0x18, 1); while (!hw.sb_istnrm) retirer(&hw);
        uint32_t avant = lire(v[i].voie + 0x18); int n = 1; while (lire(v[i].voie + 0x18) && n < 1000) n++;
        hw.sb_istnrm = 0; uint32_t apres = lire(v[i].voie + 0x18);
        ecrire(&hw, v[i].voie + 8, 250); ecrire(&hw, v[i].voie + 0x18, 1); while (!hw.sb_istnrm) retirer(&hw);
        uint32_t encore = lire(v[i].voie + 0x18);
        snprintf(nom, sizeof nom, "voie %d, masque %d : fin vue apres l'accuse de reception", v[i].bit, m);
        voir(nom, m ? avant == 1 && n >= 16 && n <= 256 && !apres && encore == 1 : !avant && n == 1 && !apres && !encore);
    }
    vider(); ecrire(&hw, 0x005F6920, 0x8000); hw.sb_istnrm = 0x8000; for (int i = 0; i < 1000; i++) lire(0x005F7818);
    ecrire(&hw, 0x005F7808, 2500); ecrire(&hw, 0x005F7818, 1); int occupee = lire(0x005F7818); hw.sb_istnrm = 0; while (!hw.sb_istnrm) retirer(&hw);
    voir("une attente epuisee ne gene pas le transfert suivant", occupee && lire(0x005F7818));
    vider(); ecrire(&hw, 0x005F6920, 0x18000); hw.sb_istnrm = 0x10000; voir("une autre voie finie ne compte pas", !lire(0x005F7818));
    return fautes != 0;
}
'''


def morceau(source, debut, fin):
    i = source.index(debut); return source[i:source.index(fin, i) + len(fin)]


class VoieG2(unittest.TestCase):
    def test_vrai_code(self):
        import os
        source = Path(os.environ.get('PHANTOM_TEST_HARDWARE') or LAB / 'dcrecomp/src/hal/dc_hardware.c').read_text(encoding='utf-8')
        occupe = '#define G2_BYTES_PER_POLL 250\n' + morceau(source, 'static struct {\n    uint32_t base;\n    int      bit;', '\n} g_g2_busy[5];') \
            + '\nstatic uint64_t g_g2_polls;\n' + morceau(source, 'static void g2_start_busy(', '\n}\n')
        cas = '\n'.join(re.findall(r'^    case 0x005F78[0-9]8: if .*$', source, re.M)); self.assertEqual(cas.count('case'), 4)
        lectures = '\n'.join(re.findall(r'^    case 0x005F78[0-9]8: return .*$', source, re.M)).replace('(hw,', '(h,'); self.assertEqual(lectures.count('case'), 4)
        code = (ESSAI.replace('$OCCUPE', occupe).replace('$DEPART', morceau(source, '#define G2_LECTURES_OCCUPEES', '\n}\n') + '\n' + morceau(source, 'static void g2_depart(', '\n}\n')).replace('$CAS', cas).replace('$LECTURES', lectures)
                .replace('$FIN', morceau(source, '    for (int i = 0; i < 5; i++) {\n        if (!g_g2_busy[i].busy || g_g2_polls', '\n    }\n')))
        with tempfile.TemporaryDirectory(prefix='phantom-g2-') as t:
            (Path(t) / 'g2.c').write_text(code, encoding='utf-8')
            r = subprocess.run([str(CLANG), '-std=c11', '-O1', '-Wall', '-Wno-unused-function', '-I', str(LAB / 'dcrecomp/include'), str(Path(t) / 'g2.c'), '-o', str(Path(t) / 'g2.exe')], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run([str(Path(t) / 'g2.exe')], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout); self.assertEqual(r.stdout.count('PASS'), 46, r.stdout)


if __name__ == '__main__':
    unittest.main()
