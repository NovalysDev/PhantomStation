"""Exercise C2DMA status and SQ-to-DMA RAM identity using the real CPU/HAL.

No disc, renderer, game translation, or historical snapshot is required.
Temporary build files inherit TEMP/TMP from the caller.
"""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ENGINE = LAB / 'dcrecomp'


class C2DMAStatusTest(unittest.TestCase):
    def test_real_cpu_and_hal_completion(self):
        configured = os.environ.get('PHANTOM_DC_NATIVE_CLANG') or os.environ.get('PHANTOM_DC_CLANG')
        bundled = LAB.parents[1] / 'toolchain/bin/clang.exe'
        compiler = configured or (str(bundled) if bundled.is_file() else shutil.which('clang'))
        if not compiler:
            self.skipTest('native clang compiler required')
        inputs = [LAB / 'tests/c2dma_status_test.c',
                  ENGINE / 'src/hal/dc_hardware.c',
                  ENGINE / 'src/recompiler/sh4_cpu.c',
                  ENGINE / 'include/recompiler/sh4_cpu.h',
                  ENGINE / 'include/recompiler/sh4_dma.h']
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
        env = dict(os.environ, PATH=str(Path(compiler).parent) + os.pathsep + os.environ.get('PATH', ''))
        for key in list(env):
            if key.startswith(('PHANTOM_DC_', 'DCRECOMP_')):
                env.pop(key)
        with tempfile.TemporaryDirectory(prefix='phantom-c2dma-') as temporary:
            exe = Path(temporary) / ('c2dma-status.exe' if os.name == 'nt' else 'c2dma-status')
            command = [compiler, '-std=c11', '-O1', '-ffunction-sections', '-fdata-sections',
                       '-Werror=implicit-function-declaration', '-Wl,--gc-sections',
                       '-I', str(ENGINE / 'include'), str(inputs[0]), '-o', str(exe), '-lm']
            if os.name == 'nt':
                command.append('-ldbghelp')
            build = subprocess.run(command, cwd=LAB, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            run = subprocess.run([str(exe)], cwd=LAB, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertRegex(run.stdout, r'C2DMA checks=\d+ failures=0')
            print(run.stdout.strip().splitlines()[-1])
        self.assertEqual(before, {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},
                         'The test must not modify engine or harness sources')


if __name__ == '__main__':
    unittest.main(verbosity=2)
