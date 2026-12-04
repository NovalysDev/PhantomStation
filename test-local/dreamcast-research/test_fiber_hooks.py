"""Regressions for reproducible, guarded generated-code fiber hooks."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('fiber_hooks', HERE/'pal-prototype/apply_fiber_hooks.py')
hooks=importlib.util.module_from_spec(spec)
spec.loader.exec_module(hooks)

class HooksTest(unittest.TestCase):
    def test_hooks_are_guarded_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'game_code_000.c'
            path.write_text('\n'.join(f'void func_{a:08X}(SH4CPU *cpu) {{ impl(cpu); }}' for a in hooks.HOOKS))
            self.assertEqual(hooks.apply_hooks(path.parent),4)
            first=path.read_text()
            self.assertEqual(first.count(hooks.MARKER),1)
            self.assertEqual(first.count('DCRECOMP_TEST_SAVE_SCHEDULER'),4)
            hooks.apply_hooks(path.parent)
            self.assertEqual(path.read_text(),first)

    def test_missing_function_does_not_write_partial_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'game_code_000.c'
            original='void func_8C17020A(SH4CPU *cpu) { impl(cpu); }'
            path.write_text(original)
            with self.assertRaises(ValueError): hooks.apply_hooks(path.parent)
            self.assertEqual(path.read_text(),original)

if __name__=='__main__': unittest.main()
