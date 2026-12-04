"""Discover callable SDK setjmp returns with the production recompiler."""
import contextlib
import importlib.util
import io
from pathlib import Path
import struct
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('setjmp_recomp', HERE / 'dcrecomp/tools/static_recompile.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
BASE = 0x8C010000


def fixture(kind):
    words = [0x0009] * 64
    # Save SP through r4, read PR, and return zero: a real context saver.
    words[32:38] = [0x24F2, 0x002A, 0x1401, 0xE000, 0x000B, 0x0009]
    words[48:51] = [0xE000, 0x000B, 0x0009]  # ordinary zero-return routine
    if kind == 'bsr':
        words[:5] = [0xB01E, 0x0009, 0xE107, 0x000B, 0x0009]
    elif kind == 'jsr':
        words[:6] = [0xD10B, 0x410B, 0x0009, 0xE107, 0x000B, 0x0009]
    elif kind == 'ordinary':
        words[:5] = [0xB02E, 0x0009, 0xE107, 0x000B, 0x0009]
    elif kind == 'tail':
        words[:6] = [0xD10B, 0x412B, 0x0009, 0xE107, 0x000B, 0x0009]
    elif kind == 'clobbered':
        words[:7] = [0xD10B, 0xE101, 0x410B, 0x0009, 0xE107, 0x000B, 0x0009]
    elif kind == 'delay':
        words[:5] = [0xA001, 0x410B, 0xE107, 0x000B, 0x0009]
    words[24:26] = [0x0040, 0x8C01]  # pointer literal at BASE+0x30
    return struct.pack('<' + 'H' * len(words), *words)


class SetjmpContinuationTests(unittest.TestCase):
    def setUp(self):
        before = module.SETJMP_SITES
        module.SETJMP_SITES = True
        self.addCleanup(setattr, module, 'SETJMP_SITES', before)

    def discover(self, kind):
        compiler = module.SH4Recompiler(fixture(kind))
        with contextlib.redirect_stdout(io.StringIO()):
            compiler.find_functions()
        return compiler

    def test_direct_setjmp_return_is_callable_without_splitting_function(self):
        compiler = self.discover('bsr')
        self.assertEqual(compiler._setjmp_continuations(), {BASE + 4})
        self.assertIn(BASE + 4, compiler.mid_entry_addrs)
        self.assertNotIn(BASE + 4, compiler.functions)
        code = compiler.recompile_function(BASE, compiler.functions[BASE])
        self.assertIn('void func_8C010004', code)
        self.assertIn('case 0x8C010004u: goto L_8C010004;', code)
        self.assertIn('/* setjmp 0x8C010040 */', code)

    def test_literal_jsr_setjmp_return_is_callable(self):
        compiler = self.discover('jsr')
        self.assertEqual(compiler._setjmp_continuations(), {BASE + 6})
        self.assertIn(BASE + 6, compiler.mid_entry_addrs)
        code = compiler.recompile_function(BASE, compiler.functions[BASE])
        self.assertIn('void func_8C010006', code)
        self.assertIn('/* setjmp 0x8C010040 */', code)

    def test_ordinary_call_exposes_return_without_becoming_setjmp(self):
        compiler = self.discover('ordinary')
        self.assertEqual(compiler._setjmp_continuations(), set())
        self.assertIn(BASE + 4, compiler.mid_entry_addrs)
        code = compiler.recompile_function(BASE, compiler.functions[BASE])
        self.assertNotIn('phantom_ctx_save', code)

    def test_tail_jump_clobbered_target_and_delay_slot_do_not_create_returns(self):
        for kind in ('tail', 'clobbered', 'delay'):
            with self.subTest(kind=kind):
                self.assertEqual(self.discover(kind)._setjmp_continuations(), set())

    def test_feature_off_preserves_existing_function_boundaries_and_entries(self):
        enabled = self.discover('jsr')
        module.SETJMP_SITES = False
        disabled = self.discover('jsr')
        self.assertNotIn(BASE + 6, disabled.mid_entry_addrs)
        self.assertEqual(set(enabled.functions), set(disabled.functions))

    def test_discovered_return_is_in_generated_header_and_dispatch_table(self):
        compiler = self.discover('jsr')
        with tempfile.TemporaryDirectory(prefix='phantom-setjmp-entries-test-') as directory:
            path = Path(directory)
            compiler.generate_header(str(path / 'functions.h'))
            compiler.generate_dispatch_table(str(path / 'dispatch.c'))
            self.assertIn('void func_8C010006(SH4CPU *cpu);', (path / 'functions.h').read_text())
            self.assertIn('{ 0x8C010006u, func_8C010006 }', (path / 'dispatch.c').read_text())


if __name__ == '__main__':
    unittest.main(verbosity=2)
