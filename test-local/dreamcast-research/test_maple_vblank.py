"""Maple DMA hardware/software triggers, extracted from the real C engine.

SR2's WinCE maple.dll enables MDTSEL=1 and MSYS=C3501000: the old engine
handled only MDST writes, so even correctly injected Start/A never reached
GetCondition. Synthetic RAM/SDL polling only; no game, BIOS or real device.
Reference: Flycast core/hw/maple/maple_if.cpp (maple_vblank and MSHTCL_Write).
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

import test_balayage_holly as holly

HW = holly.HW
START = '/* Maple DMA trigger control.'
END = '/* End Maple DMA trigger control. */'

HARNESS = r'''
#include "hal/dc_hardware.h"
#include "hal/pvr2.h"
#include "platform/platform.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
$STRUCT
$IDX
static uint8_t ram[16 * 1024 * 1024];
uint8_t *sh4_get_ram_ptr(void) { return ram; }
uint32_t sh4_get_ram_size(void) { return sizeof ram; }
uint32_t sh4_get_ram_mask(void) { return sizeof ram - 1; }
int dc_vmu_active(void) { return 0; }
int dc_vmu_read(unsigned b, uint8_t out[512]) { (void)b; (void)out; return 0; }
int dc_vmu_write(unsigned b, unsigned p, const uint8_t *d, size_t n) { (void)b; (void)p; (void)d; (void)n; return 0; }
uint16_t dc_cinematic_buttons(void) { return 0; }
static int next_buttons = -1;
uint64_t platform_get_ticks_us(void) { return 1000000; }
int pvr2_ta_has_drawn(void) { return 1; }
int pvr2_present_framebuffer(uint32_t a, uint32_t c, int w, int h) { (void)a; (void)c; (void)w; (void)h; return 0; }
void platform_swap_buffers(void) {}
bool platform_poll_events(DCHardware *hw) {
    if (next_buttons >= 0) {
        hw->controllers[0].buttons = (uint16_t)next_buttons;
        next_buttons = -1;
    }
    return true;
}
void dc_rythme(const char *quoi) { (void)quoi; }
$CONTROL
$DMA
$SPG
$VBLANK
static unsigned checks;
#define CHECK(x) do { ++checks; if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static uint32_t *response(void) { return (uint32_t *)(ram + 0x2000); }
static void clear_response(DCHardware *hw) {
    memset(response(), 0xcd, 32);
    hw->sb_istnrm = 0;
}
static void init(DCHardware *hw) {
    memset(hw, 0, sizeof *hw);
    memset(ram, 0, sizeof ram);
    uint32_t *table = (uint32_t *)(ram + 0x1000);
    table[0] = 0x80000001u; /* last transfer, frame header + one payload word */
    table[1] = 0x0C002000u;
    table[2] = 0x01002009u; /* GetCondition, port A main device, 1 payload */
    table[3] = 0x01000000u;
    hw->controller_connected[0] = true;
    hw->controllers[0].buttons = 0xffffu;
    hw->hw_regs[hw_reg_idx(MAPLE_DMA_ADDR)] = 0x0C001000u;
}
int main(void) {
    static DCHardware hw, other;
    init(&hw);
    /* No physical SDL controller is needed for the guest's keyboard pad. */
    hw.hw_regs[hw_reg_idx(MAPLE_MDTSEL)] = 1u;
    CHECK(maple_write_control(&hw, MAPLE_MDEN, 3u));
    CHECK(hw.hw_regs[hw_reg_idx(MAPLE_MDEN)] == 1u);
    next_buttons = 0xfff7u;
    dc_pvr_wait_vblank(&hw);
    CHECK(response()[0] == 0x03200008u);
    CHECK((response()[2] & 0xffffu) == 0xfff7u); /* Start, after SDL polling */
    CHECK(hw.sb_istnrm & (1u << 12));
    CHECK(hw.hw_regs[hw_reg_idx(MAPLE_MDST)] == 0u);
    next_buttons = 0xfffbu;
    clear_response(&hw); dc_pvr_wait_vblank(&hw);
    CHECK((response()[2] & 0xffffu) == 0xfffbu); /* A, next frame */
    CHECK(hw.sb_istnrm & (1u << 12));
    next_buttons = 0xffffu;
    clear_response(&hw); dc_pvr_wait_vblank(&hw);
    CHECK((response()[2] & 0xffffu) == 0xffffu); /* release, not stuck */
    /* WinCE enables manual trigger reset in MSYS. Exactly one transfer until
     * MSHTCL bit 0 is written, even if subsequent frames have new input. */
    hw.hw_regs[hw_reg_idx(MAPLE_MSYS)] = 0xc3501000u;
    clear_response(&hw); dc_pvr_wait_vblank(&hw);
    CHECK(hw.maple_pending_reset);
    CHECK(response()[0] == 0x03200008u);
    next_buttons = 0xfff7u;
    clear_response(&hw); dc_pvr_wait_vblank(&hw);
    CHECK(response()[0] == 0xcdcdcdcdu);
    CHECK(!(hw.sb_istnrm & (1u << 12)));
    CHECK(maple_write_control(&hw, MAPLE_MSHTCL, 0));
    dc_pvr_wait_vblank(&hw); CHECK(response()[0] == 0xcdcdcdcdu);
    CHECK(maple_write_control(&hw, MAPLE_MSHTCL, 2));
    dc_pvr_wait_vblank(&hw); CHECK(response()[0] == 0xcdcdcdcdu);
    CHECK(maple_write_control(&hw, MAPLE_MSHTCL, 1));
    dc_pvr_wait_vblank(&hw);
    CHECK((response()[2] & 0xffffu) == 0xfff7u);
    CHECK(hw.sb_istnrm & (1u << 12));
    /* Latch belongs to each hardware instance. */
    init(&other);
    other.hw_regs[hw_reg_idx(MAPLE_MDTSEL)] = 1;
    other.hw_regs[hw_reg_idx(MAPLE_MSYS)] = 0xc3501000u;
    maple_write_control(&other, MAPLE_MDEN, 1);
    clear_response(&other); dc_pvr_wait_vblank(&other);
    CHECK(response()[0] == 0x03200008u);
    CHECK(other.maple_pending_reset);
    /* Disabling blocks both manual and VBlank starts. Only bit0 enables. */
    CHECK(maple_write_control(&hw, MAPLE_MDEN, 2));
    CHECK(hw.hw_regs[hw_reg_idx(MAPLE_MDEN)] == 0);
    clear_response(&hw); maple_write_control(&hw, MAPLE_MSHTCL, 1);
    dc_pvr_wait_vblank(&hw);
    CHECK(response()[0] == 0xcdcdcdcdu);
    CHECK(!(hw.sb_istnrm & (1u << 12)));
    CHECK(maple_write_control(&hw, MAPLE_MDST, 1));
    CHECK(response()[0] == 0xcdcdcdcdu);
    CHECK(!(hw.sb_istnrm & (1u << 12)));
    /* Software mode stays idle on VBlank; MDST bit0 performs one transfer. */
    maple_write_control(&hw, MAPLE_MDEN, 1);
    hw.hw_regs[hw_reg_idx(MAPLE_MDTSEL)] = 0;
    dc_pvr_wait_vblank(&hw); CHECK(response()[0] == 0xcdcdcdcdu);
    maple_write_control(&hw, MAPLE_MDST, 2);
    CHECK(response()[0] == 0xcdcdcdcdu);
    maple_write_control(&hw, MAPLE_MDST, 1);
    CHECK(response()[0] == 0x03200008u);
    CHECK(hw.sb_istnrm & (1u << 12));
    CHECK(hw.hw_regs[hw_reg_idx(MAPLE_MDST)] == 0);
    /* Software-trigger mode clears a previously latched hardware trigger. */
    hw.hw_regs[hw_reg_idx(MAPLE_MDTSEL)] = 1;
    clear_response(&hw); dc_pvr_wait_vblank(&hw);
    CHECK(response()[0] == 0x03200008u);
    CHECK(hw.maple_pending_reset);
    hw.hw_regs[hw_reg_idx(MAPLE_MDTSEL)] = 0;
    clear_response(&hw); dc_pvr_wait_vblank(&hw);
    CHECK(!hw.maple_pending_reset);
    CHECK(response()[0] == 0xcdcdcdcdu);
    hw.hw_regs[hw_reg_idx(MAPLE_MDTSEL)] = 1;
    dc_pvr_wait_vblank(&hw); CHECK(response()[0] == 0x03200008u);
    CHECK(!maple_write_control(&hw, MAPLE_DMA_ADDR, 0)); /* generic register */
    printf("PASS %u Maple trigger/input checks\n", checks);
    return 0;
}
'''


def native_source():
    return (HARNESS.replace('$STRUCT', holly.structure())
            .replace('$IDX', holly.fonction(HW, 'static inline uint32_t hw_reg_idx(uint32_t addr) {'))
            .replace('$CONTROL', HW[HW.index(START):HW.index(END)])
            .replace('$DMA', holly.fonction(HW, 'void dc_maple_dma(DCHardware *hw, uint32_t mdstar) {'))
            .replace('$SPG', HW[HW.index(holly.DEBUT):HW.index(holly.FIN)])
            .replace('$VBLANK', holly.fonction(HW, 'void dc_pvr_wait_vblank(DCHardware *hw) {')))


class Wiring(unittest.TestCase):
    def test_guest_writes_use_the_controller_and_poll_precedes_vblank_dma(self):
        write = holly.fonction(HW, 'void dc_hw_write32(DCHardware *hw, uint32_t addr, uint32_t val) {')
        self.assertIn('if (maple_write_control(hw, phys, val)) return;', write)
        self.assertEqual(write.count('dc_maple_dma('), 0)
        vblank = holly.fonction(HW, 'void dc_pvr_wait_vblank(DCHardware *hw) {')
        self.assertEqual(vblank.count('maple_vblank(hw);'), 1)
        self.assertLess(vblank.index('platform_poll_events(hw);'), vblank.index('maple_vblank(hw);'))
        self.assertLess(vblank.index('maple_vblank(hw);'), vblank.index('hw->sb_istnrm |= (1 << 3);'))


class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get('PHANTOM_DC_NATIVE_CLANG') or os.environ.get('PHANTOM_DC_CLANG')
        bundled = holly.LAB.parents[1] / 'toolchain/bin/clang.exe'
        cls.clang = configured or (str(bundled) if bundled.is_file() else shutil.which('clang'))
        if not cls.clang:
            raise unittest.SkipTest('native compiler required')
        cls.temp = tempfile.TemporaryDirectory(prefix='phantom-maple-trigger-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.work = Path(cls.temp.name)
        cls.source = cls.work / 'maple.c'
        cls.source.write_text(native_source(), encoding='utf-8')
        cls.env = dict(os.environ, PATH=str(Path(cls.clang).parent) + os.pathsep + os.environ.get('PATH', ''))
        # A shell's debug flags must not change this isolated protocol test.
        for key in list(cls.env):
            if key.startswith(('DCRECOMP_', 'PHANTOM_DC_')):
                cls.env.pop(key)

    def test_hardware_rearm_software_enable_and_active_low_buttons(self):
        for level in ('-O0', '-O1', '-O2'):
            with self.subTest(level=level):
                exe = self.work / ('maple' + level + '.exe')
                result = subprocess.run([self.clang, '-std=c11', level, '-Wall', '-Werror=implicit-function-declaration',
                                         '-I', str(holly.ENGINE / 'include'), str(self.source), '-o', str(exe)],
                                        capture_output=True, text=True, env=self.env, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                run = subprocess.run([str(exe)], capture_output=True, text=True, env=self.env, timeout=30)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertRegex(run.stdout, r'PASS \d+ Maple trigger/input checks')


if __name__ == '__main__':
    unittest.main(verbosity=2)
