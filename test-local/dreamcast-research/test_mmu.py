"""SH-4 MMU regressions with synthetic memory and actual runtime sources.

No disc, ROM, game, user cache, or private work directory is used. Native
fixtures include MMU functions extracted unchanged from the installed CPU.
The complete CPU is also syntax-checked against the installed headers.
"""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


LAB = Path(__file__).resolve().parent
ENGINE = LAB / 'dcrecomp'
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'
FIXTURES = LAB / 'fixtures/mmu'


def extract_function(source, signature):
    start = source.index(signature)
    end = source.index('{', start) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


def load_tool(name):
    spec = importlib.util.spec_from_file_location('phantom_test_mmu_' + name,
                                                 ENGINE / 'tools' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    original_path = sys.path[:]
    try:
        sys.path.insert(0, str(ENGINE / 'tools'))
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = original_path
    return module


@unittest.skipUnless(CLANG.is_file(), 'native Windows compiler required')
class MmuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='phantom-mmu-')
        cls.addClassCleanup(cls.work.cleanup)
        cls.folder = Path(cls.work.name).resolve()
        cls.env = os.environ.copy()
        cls.env['PATH'] = str(CLANG.parent) + os.pathsep + cls.env.get('PATH', '')
        cpu = (ENGINE / 'src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')
        start = cpu.index('/* MMU primitives:')
        end = cpu.index('/* End MMU primitives. */', start) + len('/* End MMU primitives. */')
        (cls.folder / 'mmu-block.c').write_text(cpu[start:end], encoding='utf-8')
        translate = extract_function(cpu, 'static uint32_t translate_addr_cpu(')
        (cls.folder / 'mmu-translation.c').write_text(translate, encoding='utf-8')

    def build(self, fixture, optimization='-O1', extras=(), stem=None):
        executable = self.folder / ((stem or fixture.removesuffix('.c')) + '.exe')
        result = subprocess.run([
            str(CLANG), '-std=c11', optimization,
            '-I', str(self.folder), '-I', str(ENGINE / 'include'),
            str(FIXTURES / fixture), *map(str, extras), '-o', str(executable),
        ], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return executable

    def run_native(self, executable, *arguments, expected=0):
        result = subprocess.run([str(executable), *map(str, arguments)],
                                capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def test_native_mmu_checkpoint_and_explicit_faults(self):
        for optimization in ('-O0', '-O1', '-O2'):
            with self.subTest(optimization=optimization):
                executable = self.build('mmu_native.c', optimization,
                    extras=(ENGINE / 'src/recompiler/sh4_checkpoint.c',),
                    stem='native' + optimization)
                result = self.run_native(executable)
                self.assertIn('PASS 196 native MMU/checkpoint checks', result.stdout)
                for mode in (1, 2, 3):
                    with self.subTest(fault=mode):
                        result = self.run_native(executable, mode, expected=1)
                        self.assertIn('exception/retry unavailable', result.stderr)

    def test_mmu_off_compatibility_direct_regions_and_inline_access(self):
        result = self.run_native(self.build('mmu_compat.c', '-O2'))
        self.assertIn('MMU-off physical translations identical', result.stdout)
        self.assertIn('48 actual AT-on P1/P2 translations', result.stdout)
        result = self.run_native(self.build('mmu_inline.c', '-O2'))
        self.assertIn('PASS actual header inline routing:', result.stdout)

    def test_instruction_and_generated_dispatcher_use_real_mmu_mapping(self):
        generator = load_tool('static_recompile')
        disassembler = load_tool('sh4_disasm')
        compiler = generator.SH4Recompiler(b'\x38\x00\x0b\x00\x09\x00')
        self.assertEqual(compiler.recompile_instruction(0x0038, 0x8C010000),
                         ('sh4_ldtlb(cpu);', False, None, False))
        self.assertEqual(disassembler.decode_sh4(0x0038, 0x8C010000),
                         ('ldtlb', '', False, None))
        game = self.folder / 'game'
        game.mkdir(exist_ok=True)
        compiler.functions = {0x8C010000: {}, 0x8C010390: {}}
        compiler.generate_header(str(game / 'game_functions.h'))
        dispatch = self.folder / 'dispatch.c'
        compiler.generate_dispatch_table(str(dispatch))
        result = self.run_native(self.build('mmu_dispatch.c', '-O2', extras=(dispatch,)))
        self.assertIn('PASS generated dispatcher:', result.stdout)

    def test_complete_cpu_compiles_against_actual_headers(self):
        result = subprocess.run([
            str(CLANG), '-std=c11', '-fsyntax-only', '-I', str(ENGINE / 'include'),
            str(ENGINE / 'src/recompiler/sh4_cpu.c'),
        ], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
