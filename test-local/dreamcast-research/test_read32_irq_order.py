"""READ32 translates after IRQ; FPU noirq still commits before delivery.

Real memory/MMU/P4/IRQ functions and emitted MOV/FMOV/RTE run with a small
synthetic kernel, deterministic devices and real Windows fiber suspension.
No game or private work path is used. TEMP/TMP controls temporary artifacts.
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
PROBE = Path(__file__).resolve().parent / 'fixtures/read32_irq_order/probe.py'


@unittest.skipUnless(sys.platform == 'win32' and CLANG, 'Windows fibers and native clang required')
class Read32IrqOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='read32-irq-order-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.folder = Path(cls.temp.name)
        env = dict(os.environ, PHANTOM_DC_LAB=str(LAB), PHANTOM_DC_CLANG=str(CLANG),
                   PHANTOM_DC_READ32_BUILD=str(cls.folder), PYTHONDONTWRITEBYTECODE='1')
        run = subprocess.run([sys.executable,str(PROBE)],capture_output=True,text=True,env=env,timeout=180)
        if run.returncode:
            raise RuntimeError(run.stdout+'\n'+run.stderr)
        cls.report = json.loads((cls.folder/'results.json').read_text(encoding='utf-8'))

    def rows(self, groups, variant='current'):
        selected = [row for row in self.report['rows'] if row['variant']==variant and row['group'] in groups]
        self.assertEqual(len(selected),len(groups)*8, selected)
        return selected

    def check_current(self, groups):
        for row in self.rows(groups):
            with self.subTest(group=row['group'],optimization=row['optimization'],inline=row['inline'],holly=row['holly']):
                self.assertEqual(row['returncode'],0,row)
                self.assertEqual(row['observed']['failures'],0,row)

    def test_irq_before_and_irq_after_are_both_legal_distinct_oracles(self):
        self.check_current(('oracle_before','oracle_after'))
        for row in self.rows(('oracle_before','oracle_after')):
            observed = row['observed']
            if row['group']=='oracle_before':
                self.assertEqual(observed['seen_r1'],0x13572468,row)
                self.assertEqual(observed['r1'],observed['value_b'],row)
            else:
                self.assertEqual(observed['seen_r1'],observed['value_a'],row)
                self.assertEqual(observed['r1'],observed['value_a'],row)
            self.assertEqual(observed['events'],1,row)
            self.assertEqual(observed['rte'],1,row)

    def test_live_integer_loads_translate_after_irq_and_native_suspend(self):
        self.check_current(('integer32','integer32_postinc','integer32_null','integer32_native_suspend'))
        for row in self.rows(('integer32_native_suspend',)):
            self.assertEqual(row['observed']['fiber_remaps'],1,row)

    def test_noirq_fmov_and_system_loads_commit_before_delivery(self):
        self.check_current(('noirq_direct','fmov_scalar','fmov_pair_first_due','fmov_pair_second_due',
                            'noirq_sync_mmu','fpul_load','fpscr_load','fmov_native_suspend','fmov_mmu_off'))
        for row in self.rows(('fmov_native_suspend',)):
            self.assertEqual(row['observed']['fiber_remaps'],1,row)

    def test_widths_direct_routes_and_absent_masked_or_not_due_irq(self):
        self.check_current(('integer8','integer16','mmu_off','p1_direct','p2_direct','no_irq','masked_irq','not_due'))

    def test_p4_bypasses_and_zone7_share_the_actual_timer_value(self):
        self.check_current(('zone7_timer','p4_timer_bypass','p4_timer_noirq_bypass',
                            'mmu_register_bypass','utlb_array_bypass'))
        for row in self.rows(('zone7_timer','p4_timer_bypass','p4_timer_noirq_bypass')):
            observed = row['observed']
            self.assertEqual(observed['noirq_value'],990,row)
            counted = row['group']=='zone7_timer'
            self.assertEqual(observed['read_seq'],256 if counted else 255,row)
            self.assertEqual(observed['device_updates'],1 if counted else 0,row)

    def test_frozen_before_is_rejected_for_the_observed_hybrid_order(self):
        groups = ('integer32','integer32_postinc','integer32_null','integer32_native_suspend')
        for row in self.rows(groups,'frozen_before'):
            observed = row['observed']
            self.assertEqual(row['returncode'],99,row)
            self.assertEqual(observed['events'],1,row)
            self.assertEqual(observed['rte'],1,row)
            target = 'r9' if row['group']=='integer32_postinc' else 'r1'
            self.assertEqual(observed['seen_'+target],0x13572468,row)
            self.assertEqual(observed[target],observed['value_a'],row)
            self.assertNotEqual(observed[target],observed['value_b'],row)
        # The frozen helper must still satisfy both complete boundary oracles.
        for row in self.rows(('oracle_before','oracle_after'),'frozen_before'):
            self.assertEqual(row['returncode'],0,row)

    def test_noirq_mutation_is_rejected(self):
        groups = ('noirq_direct','fmov_scalar','fmov_pair_first_due','fmov_pair_second_due',
                  'noirq_sync_mmu','fpul_load','fpscr_load','fmov_native_suspend','fmov_mmu_off')
        for row in self.rows(groups,'mutant_noirq'):
            self.assertEqual(row['returncode'],99,row)
            self.assertGreater(row['observed']['failures'],0,row)

    def test_all_expected_results_match_and_runtime_sources_are_read_only(self):
        self.assertTrue(self.report['passed'],[row for row in self.report['rows'] if not row['passed']])
        self.assertEqual(len(self.report['rows']),672)
        self.assertTrue(self.report['production_unchanged'])
        self.assertFalse(self.report['game_started'])
        self.assertFalse(self.report['game_recompiled'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
