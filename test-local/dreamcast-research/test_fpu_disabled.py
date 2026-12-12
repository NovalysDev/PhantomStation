"""SR.FD exceptions: actual CPU helpers and emitted synthetic SH-4 programs.

No BIOS, ROM, game, learned profile or game build is used. Temporary files
follow TEMP/TMP; PHANTOM_DC_LAB and PHANTOM_DC_CLANG allow source audits.
"""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

LAB = Path(os.environ.get('PHANTOM_DC_LAB', Path(__file__).resolve().parent))
BUNDLED = LAB.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(BUNDLED) if BUNDLED.is_file() else shutil.which('clang'))
PROBE = Path(__file__).resolve().parent / 'fixtures/fpu_disabled/probe.py'


@unittest.skipUnless(CLANG, 'native clang required')
class FpuDisabledTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='fpu-disabled-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.folder = Path(cls.temp.name)
        env = dict(os.environ, PHANTOM_DC_LAB=str(LAB), PHANTOM_DC_CLANG=str(CLANG),
                   PHANTOM_DC_FPU_BUILD=str(cls.folder), PYTHONDONTWRITEBYTECODE='1')
        run = subprocess.run([sys.executable, str(PROBE)], capture_output=True, text=True, env=env, timeout=120)
        if run.returncode:
            raise RuntimeError(run.stdout + '\n' + run.stderr)
        cls.report = json.loads((cls.folder / 'results.json').read_text(encoding='utf-8'))
        run = subprocess.run([sys.executable, str(PROBE.with_name('probe_irq.py'))],
                             capture_output=True, text=True, env=env, timeout=120)
        if run.returncode:
            raise RuntimeError(run.stdout + '\n' + run.stderr)
        cls.irq_report = json.loads((cls.folder / 'irq-results.json').read_text(encoding='utf-8'))

    def check_group(self, group):
        rows = [r for r in self.report['rows'] if r['group'] == group]
        self.assertTrue(rows, group)
        self.assertTrue(all(r['passed'] for r in rows), rows)
        self.assertFalse(self.report['game_started'])

    def test_fd_clear_never_calls_handler(self):
        self.check_group('fd_clear')

    def test_lazy_restore_precedes_memory_and_float_effects(self):
        self.check_group('normal')

    def test_control_register_instructions_also_raise(self):
        self.check_group('controls')

    def test_delay_slots_preserve_branch_selection_and_state(self):
        self.check_group('slots')

    def test_entry_at_slot_address_is_general_exception(self):
        self.check_group('slot_entry')

    def test_invalid_exception_paths_fail_explicitly(self):
        self.check_group('refusals')

    def test_instruction_is_redecoded_if_kernel_releases_fpu_after_rte(self):
        self.check_group('post_return_retry')

    def test_guest_fpu_ownership_survives_tmu_and_holly_interrupts(self):
        self.assertTrue(self.irq_report['passed'], self.irq_report)
        self.assertEqual(len(self.irq_report['rows']), 8)
        self.assertFalse(self.irq_report['game_started'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
