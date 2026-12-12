"""FPU memory commit boundaries, lazy contexts, real fibers and FPSCR banks.

Actual CPU helpers and emitted instructions run with a synthetic guest kernel.
MMU exception delivery and hardware IRQ wrappers are real; RAM/peripherals are
synthetic. No game, BIOS, disc or learned profile is used.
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
FIXTURES = Path(__file__).resolve().parent / 'fixtures'


@unittest.skipUnless(sys.platform == 'win32' and CLANG, 'Windows fibers and native clang required')
class FpuMemoryAtomicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='fpu-memory-atomic-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.folder = Path(cls.temp.name)
        env = dict(os.environ, PHANTOM_DC_LAB=str(LAB), PHANTOM_DC_CLANG=str(CLANG),
                   PHANTOM_DC_FPU_BUILD=str(cls.folder), PYTHONDONTWRITEBYTECODE='1')
        for script in (FIXTURES/'fpu_disabled/probe_irq.py', FIXTURES/'fpu_memory_atomic/probe.py'):
            run = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=env, timeout=120)
            if run.returncode:
                raise RuntimeError(run.stdout+'\n'+run.stderr)
        cls.report = json.loads((cls.folder/'memory-results.json').read_text(encoding='utf-8'))

    def group(self, name):
        rows = [r for r in self.report['rows'] if r['group'] == name]
        self.assertTrue(rows, name)
        self.assertTrue(all(r['passed'] for r in rows), rows)
        self.assertFalse(self.report['game_started'])

    def test_irq_runs_after_fr_and_address_commit(self):
        self.group('deferred_irq')

    def test_mmu_can_switch_real_fibers_and_restore_lazy_context(self):
        self.group('mmu_fibers')

    def test_fpul_fpscr_memory_transfers_commit_after_mmu(self):
        self.group('system_memory')

    def test_lds_and_frchg_select_the_same_physical_banks(self):
        self.group('fpscr_banks')


if __name__ == '__main__':
    unittest.main(verbosity=2)
