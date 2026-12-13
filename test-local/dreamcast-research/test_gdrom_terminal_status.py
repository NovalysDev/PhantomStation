"""Native lifecycle checks for consumed GD-ROM success/error results.

Uses the real BIOS with an invented sector source and polling clients. No
game code or game executable is compiled or launched. Optional overrides:
PHANTOM_DC_LAB, PHANTOM_DC_BIOS_SOURCE, PHANTOM_DC_CLANG.
"""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
LAB=Path(os.environ.get('PHANTOM_DC_LAB',HERE))
BIOS=Path(os.environ.get('PHANTOM_DC_BIOS_SOURCE',LAB/'pal-prototype/dc_bios.c'))
bundled=LAB.parents[1]/'toolchain/bin/clang.exe'
CLANG=os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))


@unittest.skipUnless(sys.platform=='win32' and CLANG,'Windows native clang required')
class GdromTerminalStatusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original=BIOS.read_bytes()
        cls.temp=tempfile.TemporaryDirectory(prefix='phantom-gdrom-terminal-')
        cls.addClassCleanup(cls.temp.cleanup)
        folder=Path(cls.temp.name)
        module=ast.parse((LAB/'test_bios_gd2.py').read_text(encoding='utf-8'))
        harness=next(ast.literal_eval(node.value) for node in module.body
            if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='HARNESS' for t in node.targets))
        prefix=harness[:harness.index('int main(void) {')]
        fixture=(HERE/'fixtures/gdrom/terminal_status.c').read_text(encoding='utf-8')
        source=folder/'probe.c';source.write_text(prefix+fixture,encoding='utf-8')
        cls.executables=[]
        for level in ('O0','O1','O2'):
            exe=folder/('terminal-'+level+'.exe')
            built=subprocess.run([str(CLANG),'-std=c11','-'+level,
                '-I'+str(LAB/'dcrecomp/include'),'-I'+str(LAB/'pal-prototype'),
                str(source),str(BIOS),'-o',str(exe)],capture_output=True,text=True,timeout=60)
            if built.returncode:raise AssertionError(built.stdout+built.stderr)
            cls.executables.append((level,exe))

    def tearDown(self):
        self.assertEqual(BIOS.read_bytes(),self.original)

    def run_case(self,mode):
        for level,exe in self.executables:
            with self.subTest(optimization=level):
                ran=subprocess.run([str(exe),str(mode)],capture_output=True,text=True,timeout=10)
                self.assertEqual(ran.returncode,0,ran.stdout+ran.stderr)
                self.assertIn('PASS synthetic terminal status lifecycle',ran.stdout)

    def test_read_completes_once_and_does_not_repeat_transfer(self):self.run_case(0)
    def test_seek_completes_once_without_transfer(self):self.run_case(1)
    def test_read_error_is_consumed_without_fake_bytes(self):self.run_case(2)
    def test_alternating_clients_keep_independent_terminal_results(self):self.run_case(3)
    def test_seek_error_is_consumed_without_fake_success(self):self.run_case(4)
    def test_poll_until_nonpositive_client_finishes(self):self.run_case(5)
    def test_ring_slot_reuse_clears_old_consumption(self):self.run_case(6)
    def test_driver_reset_clears_consumed_requests(self):self.run_case(7)
    def test_terminal_read_result_keeps_actual_transfer_count(self):self.run_case(8)
    def test_busy_dma_read_waits_for_drive_interrupt(self):self.run_case(9)
    # Sega Rally 2 (03/12/2026) : la demande d'état du fil de contrôle est
    # achevée par la tâche d'interruption du pilote, pas sur ce fil.
    def test_status_request_is_left_to_driver_interrupt_task(self):self.run_case(10)
    # Shenmue II (13/12/2026) : une commande envoyée pendant une lecture.
    def test_command_is_refused_until_previous_result_is_read(self):self.run_case(11)
    def test_forgotten_result_frees_the_drive_after_three_seconds(self):self.run_case(12)


if __name__=='__main__':unittest.main(verbosity=2)
