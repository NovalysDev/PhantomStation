"""Registres du bus système lus par les jeux (dc_hardware.c, dc_hw_read32).

La vraie fonction est compilée à part, avec l'initialisation du matériel prise
dans le même fichier (comme test_yuv_reset.py). Aucun jeu."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import test_yuv_reset as yuv

LAB = Path(__file__).resolve().parent
PROJECT = LAB.parents[1]

MAIN = r'''
uint64_t platform_get_ticks_ms(void) { return 0; }
/* Les transferts G2 ne sont pas l'objet de ce test (aucun n'est lancé). */
void dc_g2_retire_finished(DCHardware *hw) { (void)hw; }
int main(void) {
    DCHardware *hw = dc_hw_init();
    if (!hw) return 2;
    /* SB_TFREM par P2, sans les bits de zone, et par l'adresse d'une page
     * projetée (l'appelant passe l'adresse physique). */
    printf("TFREM %u %u\n", dc_hw_read32(hw, 0xA05F6880u), dc_hw_read32(hw, 0x005F6880u));
    printf("FFST %u\n", dc_hw_read32(hw, 0xA05F688Cu));
    /* Le registre voisin garde la valeur écrite (registres génériques). */
    fixture_write32(hw, 0xA05F6884u, 0x12345678u);
    printf("LMMODE0 %08X\n", dc_hw_read32(hw, 0xA05F6884u));
    return 0;
}
'''


def read_source(text):
    start = text.index("/* Polling detector state */")
    end = text.index("/* ---- G2 and PVR DMA", start)
    return text[start:end]


class RegistresBus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get("PHANTOM_DC_NATIVE_CLANG")
        bundled = PROJECT / "toolchain/bin/clang.exe"
        clang = configured or (str(bundled) if bundled.is_file() else shutil.which("clang"))
        if not clang:
            raise unittest.SkipTest("Native clang unavailable")
        cls.temporary = tempfile.TemporaryDirectory(prefix="phantom-registres-bus-")
        cls.addClassCleanup(cls.temporary.cleanup)
        folder = Path(cls.temporary.name)
        actual = (LAB / "dcrecomp/src/hal/dc_hardware.c").read_text(encoding="utf-8-sig")
        fixture = (LAB / "fixtures/yuv/yuv_reset_native.c").read_text(encoding="utf-8")
        prelude = fixture[:fixture.index("static unsigned checks;")]
        source = folder / "registres.c"
        source.write_text('#include "platform/platform.h"\n' + prelude.replace(
            "/* @ACTUAL_HARDWARE_SOURCE@ */", yuv.native_source(actual) + "\n" + read_source(actual)) + MAIN,
            encoding="utf-8")
        cls.executables = []
        for level in ("O0", "O2"):
            exe = folder / ("registres-" + level + (".exe" if os.name == "nt" else ""))
            built = subprocess.run([clang, "-std=c11", "-" + level, "-I" + str(LAB / "dcrecomp/include"),
                                    str(source), "-o", str(exe)], capture_output=True, text=True, timeout=60)
            if built.returncode:
                raise AssertionError(built.stdout + built.stderr)
            cls.executables.append((level, exe))

    def run_all(self):
        outputs = []
        for level, exe in self.executables:
            result = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, level + ": " + result.stdout + result.stderr)
            outputs.append((level, result.stdout))
        return outputs

    def test_ta_fifo_is_always_empty(self):
        # SB_TFREM vaut 8 quand la file du TA est vide : le moteur traite les
        # listes à l'écriture. Sega Rally 2 attend 8 avant chaque envoi.
        for level, out in self.run_all():
            with self.subTest(optimization=level):
                self.assertIn("TFREM 8 8", out)
                self.assertIn("FFST 0", out)

    def test_other_registers_keep_what_was_written(self):
        for level, out in self.run_all():
            with self.subTest(optimization=level):
                self.assertIn("LMMODE0 12345678", out)


if __name__ == "__main__":
    unittest.main()
