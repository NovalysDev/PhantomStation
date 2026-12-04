import importlib.util
import tempfile
import unittest
from pathlib import Path

path = Path(__file__).parent / 'pal-prototype' / 'apply_texture_hooks.py'
spec = importlib.util.spec_from_file_location('texture_hooks', path)
hooks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hooks)


class TextureHooksTest(unittest.TestCase):
    def test_both_hooks_are_inserted_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            load = source / 'game_code_005.c'
            free = source / 'game_code_023.c'
            load.write_text(hooks.HEADER + '\n' + hooks.LOAD, encoding='utf8')
            free.write_text(hooks.HEADER + '\n' + hooks.FREE, encoding='utf8')
            hooks.apply_hooks(source)
            hooks.apply_hooks(source)
            self.assertEqual(load.read_text().count(hooks.LOAD_HOOK), 1)
            self.assertEqual(free.read_text().count(hooks.FREE_HOOK), 1)
            self.assertEqual(load.read_text().count(hooks.MARKER), 1)
            self.assertEqual(free.read_text().count(hooks.MARKER), 1)

    def test_missing_hook_leaves_source_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            load = source / 'game_code_005.c'
            text = hooks.HEADER + '\n' + hooks.LOAD
            load.write_text(text, encoding='utf8')
            with self.assertRaises(ValueError):
                hooks.apply_hooks(source)
            self.assertEqual(load.read_text(), text)


if __name__ == '__main__':
    unittest.main()
