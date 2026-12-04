"""Native YUV converter reset and transfer regression checks."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
PROJECT = LAB.parents[1]


def native_source(text):
    start = text.index("struct DCHardware {")
    end = text.index("\nvoid dc_hw_destroy(", start)
    init = text[start:end]
    start = text.index("#define TA_YUV_TEX_BASE ")
    end = text.index("\nstatic int hw_write_log", start)
    converter = text[start:end]
    start = text.index("        if (phys >= 0x005F6800 && phys < 0x005FA000) {",
                       text.index("void dc_hw_write32("))
    end = text.index("        /* TA FIFO writes", start)
    branch = text[start:end]
    return init + "\n" + converter + "\n" + (
        "static void fixture_write32(DCHardware *hw, uint32_t addr, uint32_t val) {\n"
        "    uint32_t phys = addr & 0x1FFFFFFF;\n"
        "    switch (0) { default:\n" + branch + "        break;\n    }\n}\n")


class YUVResetNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get("PHANTOM_DC_NATIVE_CLANG")
        bundled = PROJECT / "toolchain/bin/clang.exe"
        clang = configured or (str(bundled) if bundled.is_file() else shutil.which("clang"))
        if not clang:
            raise unittest.SkipTest("Native clang unavailable")
        cls.temporary = tempfile.TemporaryDirectory(prefix="phantom-yuv-reset-")
        cls.addClassCleanup(cls.temporary.cleanup)
        folder = Path(cls.temporary.name)
        actual = (LAB / "dcrecomp/src/hal/dc_hardware.c").read_text(encoding="utf-8")
        fixture = (LAB / "fixtures/yuv/yuv_reset_native.c").read_text(encoding="utf-8")
        source = folder / "native.c"
        source.write_text(fixture.replace("/* @ACTUAL_HARDWARE_SOURCE@ */", native_source(actual)),
                          encoding="utf-8")
        cls.executables = []
        for level in ("O0", "O1", "O2"):
            exe = folder / ("yuv-" + level + (".exe" if os.name == "nt" else ""))
            built = subprocess.run([clang, "-std=c11", "-" + level,
                                    "-I" + str(LAB / "dcrecomp/include"), str(source), "-o", str(exe)],
                                   capture_output=True, text=True, timeout=60)
            if built.returncode:
                raise AssertionError(built.stdout + built.stderr)
            cls.executables.append((level, exe))
        cls.environment = os.environ.copy()
        for key in ("PHANTOM_DC_YUV_TRACE", "PHANTOM_DC_YUV_DUMP", "PHANTOM_DC_YUV_RAMDUMP"):
            cls.environment.pop(key, None)

    def run_case(self, case, expected):
        for level, exe in self.executables:
            with self.subTest(optimization=level):
                result = subprocess.run([str(exe), case], capture_output=True, text=True,
                                        timeout=20, env=self.environment)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(expected, result.stdout)

    def test_fifo_before_register_setup(self):
        self.run_case("cold", "PASS cold")

    def test_configured_conversion_and_geometry(self):
        self.run_case("configured", "PASS configured conversion")

    def test_reset_discards_partial_and_movie_state(self):
        self.run_case("suite", "PASS reset/conversion")


if __name__ == "__main__":
    unittest.main()
