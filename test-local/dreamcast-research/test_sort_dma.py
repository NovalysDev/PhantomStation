"""Sort-DMA : les morceaux chaînés arrivent à la puce graphique, dans l'ordre (vrai code de dc_hardware.c).

Les jeux Windows CE (Nightmare Creatures II, Tomb Raider, 13/12/2026) envoient par là
tout ce qui est transparent ou rangé par profondeur. Rien ne partait : le héros, le lit
et les menus manquaient. Le registre SB_RBSPLT, qui dit à Windows CE s'il tourne sur une
console du commerce, est vérifié ici aussi."""
from pathlib import Path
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
static uint8_t ram[0x01000000 + 64]; static uint32_t recus[2048]; static int n, fautes, cas;
uint8_t *sh4_get_ram_ptr(void) { return ram; }
void pvr2_ta_write(const uint32_t *d) { if (n < 2048) recus[n] = d[0]; n++; }
typedef struct { uint32_t hw_regs[0x2000]; } Faux;
static uint32_t hw_reg_idx(uint32_t a) { return a >= 0x005F6800 && a < 0x005FA000 ? (a - 0x005F6800) / 4 : 0; }
#define DCHardware Faux
$FONCTION
static Faux hw;
static void reg(uint32_t a, uint32_t v) { hw.hw_regs[hw_reg_idx(a)] = v; }
static void mot(uint32_t a, uint32_t v) { memcpy(ram + (a & 0xFFFFFF), &v, 4); }
static void court(uint32_t a, uint16_t v) { memcpy(ram + (a & 0xFFFFFF), &v, 2); }
/* Un morceau : chaque paquet porte son numéro dans le premier mot. */
static void morceau(uint32_t a, uint32_t numero, uint32_t taille, uint32_t suivant) {
    for (uint32_t k = 0; k < (taille ? taille : 256); k++) mot(a + 32 * k, numero + k);
    mot(a + 24, taille); mot(a + 28, suivant);
}
static void lance(uint32_t table, uint32_t base, int large, int par32) {
    reg(SB_SDSTAW, table); reg(SB_SDBAAW, base); reg(SB_SDWLT, large); reg(SB_SDLAS, par32); reg(SB_SDDIV, 99);
    n = 0; sort_dma(&hw);
}
static void attendu(const char *quoi, int nombre, const uint32_t *liste, uint32_t tranches) {
    int ok = n == nombre && hw.hw_regs[hw_reg_idx(SB_SDDIV)] == tranches;
    for (int i = 0; ok && liste && i < nombre; i++) ok = recus[i] == liste[i];
    printf("%s %s : %d paquets, %u tranches\n", ok ? "PASS" : "FAIL", quoi, n, hw.hw_regs[hw_reg_idx(SB_SDDIV)]); cas++; fautes += !ok;
}
int main(void) {
    const uint32_t T = 0x0CB5E000, B = 0x0C000000;
    /* Trois tranches : deux morceaux, aucune, un morceau ; puis la fin. */
    mot(T, 0x1000); mot(T + 4, 1); mot(T + 8, 0x3000); mot(T + 12, 2); mot(T + 16, 0x5000);
    morceau(B + 0x1000, 100, 3, 0x2000); morceau(B + 0x2000, 200, 1, 1); morceau(B + 0x3000, 300, 2, 1);
    morceau(B + 0x5000, 500, 1, 2);
    const uint32_t tout[] = {100, 101, 102, 200, 300, 301};
    lance(T, B, 1, 0); attendu("chaines de 32 bits", 6, tout, 4);
    court(T, 0x1000); court(T + 2, 1); court(T + 4, 0x3000); court(T + 6, 2);
    lance(T, B, 0, 0); attendu("table de 16 bits", 6, tout, 4);
    court(T, 0x1000 >> 5); court(T + 2, 2);
    morceau(B + 0x1000, 100, 3, 0x2000 >> 5); morceau(B + 0x2000, 200, 1, 0x3000 >> 5); morceau(B + 0x3000, 300, 2, 2);
    lance(T, B, 0, 1); attendu("adresses par 32 octets, fin dans un morceau", 6, tout, 1);
    /* La base s'ajoute ; une adresse complete marche avec une base nulle (aire sans cache). */
    mot(T, 0x20); mot(T + 4, 2); morceau(B + 0x8020, 800, 2, 1);
    const uint32_t huit[] = {800, 801};
    lance(T, B + 0x8000, 1, 0); attendu("base ajoutee", 2, huit, 2);
    mot(T, 0xAC008020); lance(0xACB5E000, 0, 1, 0); attendu("adresses P2", 2, huit, 2);
    mot(T, 0x100000); morceau(B + 0x100000, 1000, 0, 1);
    lance(T, B, 1, 0); attendu("taille nulle : 256 paquets", 256, NULL, 2);
    mot(T, 2); lance(T, B, 1, 0); attendu("table vide", 0, NULL, 1);
    /* Données abîmées : arrêt, jamais de boucle sans fin ni de lecture hors mémoire. */
    mot(T, 0x1000); morceau(B + 0x1000, 100, 1, 0x1000); lance(T, B, 1, 0); attendu("chaine qui se mord la queue", 0x40000, NULL, 1);
    mot(T, 0x1000); morceau(B + 0x1000, 100, 1, 0xF4000000); lance(T, B, 1, 0); attendu("maillon hors memoire", 1, NULL, 1);
    mot(T, 0xFFFFE0); mot(B + 0xFFFFE0 + 24, 2); lance(T, B, 1, 0); attendu("morceau qui depasse la memoire", 0, NULL, 1);
    mot(B + 0xFFFFE0 + 24, 1); mot(B + 0xFFFFE0 + 28, 2); lance(T, B, 1, 0); attendu("dernier morceau de la memoire", 1, NULL, 1);
    lance(0x04000000, B, 1, 0); attendu("table hors memoire", 0, NULL, 0);
    for (uint32_t a = 0; a < 0x01000000; a += 4) mot(a, 1);
    lance(0x0C000000, B, 1, 0); attendu("table sans fin", 0, NULL, 0x10000);
    return fautes || cas != 13;
}
'''

def fonction(source, debut):
    i = source.index(debut)
    j = source.index('\n}\n', i) + 3
    return source[i:j]


@unittest.skipUnless(CLANG.exists(), 'Windows project toolchain unavailable')
class SortDma(unittest.TestCase):
    def test_chaines(self):
        source = (LAB / 'dcrecomp/src/hal/dc_hardware.c').read_text(encoding='utf-8')
        self.assertEqual(source.count('            sort_dma(hw);\n            hw->sb_istnrm |= (1 << 20);'), 1)
        with tempfile.TemporaryDirectory(prefix='sort-dma-') as tmp:
            src, exe = Path(tmp) / 'essai.c', Path(tmp) / 'essai.exe'
            src.write_text(ESSAI.replace('$FONCTION', fonction(source, 'static void sort_dma(DCHardware *hw) {')), encoding='utf-8')
            construit = subprocess.run([str(CLANG), '-O1', '-I' + str(LAB / 'dcrecomp/include'), str(src), '-o', str(exe)],
                                       capture_output=True, text=True, timeout=120)
            self.assertEqual(construit.returncode, 0, construit.stderr)
            fait = subprocess.run([str(exe)], capture_output=True, text=True, timeout=45)
            self.assertEqual((fait.returncode, fait.stdout.count('PASS')), (0, 13), fait.stdout)

    def test_console_du_commerce(self):
        """Le noyau de Windows CE y écrit FFFFFFFF : 80000000 relu, console du commerce."""
        source = (LAB / 'dcrecomp/src/hal/dc_hardware.c').read_text(encoding='utf-8')
        i = source.index('    case 0x005F68A0:')
        corps = source[i:source.index('    case 0x005F6880:', i)]
        self.assertIn('return hw->hw_regs[hw_reg_idx(phys)] & 0x80000000u;', corps)


if __name__ == '__main__':
    unittest.main()
