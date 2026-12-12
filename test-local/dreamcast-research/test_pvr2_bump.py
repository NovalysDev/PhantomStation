"""Pixel regression through the real TA parser, texture decoder and GL renderer."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]


class BumpRenderTest(unittest.TestCase):
    def test_native_pixels(self):
        clang = ROOT / 'toolchain/bin/clang.exe'
        if not clang.exists():
            self.skipTest('Windows project toolchain is unavailable')
        with tempfile.TemporaryDirectory(prefix='pvr2-bump-') as tmp:
            exe = Path(tmp) / 'pvr2-bump.exe'
            cmd = [str(clang), '-O1', '-DHAS_OPENGL', '-DGLEW_STATIC',
                   '-I'+str(LAB/'dcrecomp/include'), '-I'+str(LAB/'glew-2.2.0/include'),
                   '-I'+str(ROOT/'n64-engine/generique/SDL2/include/SDL2'),
                   str(LAB/'tests/pvr2_bump_test.c'),
                   *[str(LAB/'dcrecomp/src/hal'/s) for s in
                     ('pvr2_ta.c', 'pvr2_texture.c', 'pvr2_render.c', 'pvr2_viewport.c')],
                   str(LAB/'glew-2.2.0/src/glew.c'),
                   str(ROOT/'n64-engine/generique/SDL2/lib/libSDL2.dll.a'),
                   '-lopengl32', '-lgdi32', '-luser32', '-o', str(exe)]
            built = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            self.assertEqual(built.returncode, 0, built.stdout+built.stderr)
            env = os.environ.copy()
            env['PATH'] = str(ROOT/'n64-engine/generique/SDL2/bin')+os.pathsep+env.get('PATH','')
            # User display/filter preferences must not change synthetic expectations.
            for name in list(env):
                if name.startswith(('PHANTOM_DC_', 'DCRECOMP_')):
                    env.pop(name)
            ran = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=45)
            print(ran.stdout, end='')
            self.assertEqual(ran.returncode, 0, ran.stdout+ran.stderr)


if __name__ == '__main__':
    unittest.main()
