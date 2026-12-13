"""Deux profondeurs voisines restent rangées, de 1e-12 à 1e11 (vrai TA, vrai rendu OpenGL).

Le film d'introduction de Tomb Raider (13/12/2026) est posé à 1e-6 devant un fond noir à
9,9999985e-7, « plus grand » exigé : arrondies sur 24 bits, les deux valeurs étaient
égales et le film restait noir, son présent."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]


class Profondeur(unittest.TestCase):
    @unittest.skipUnless((ROOT / 'toolchain/bin/clang.exe').exists(), 'Windows project toolchain unavailable')
    def test_voisins(self):
        with tempfile.TemporaryDirectory(prefix='pvr2-profondeur-') as tmp:
            exe = Path(tmp) / 'essai.exe'
            construit = subprocess.run(
                [str(ROOT / 'toolchain/bin/clang.exe'), '-O1', '-DHAS_OPENGL', '-DGLEW_STATIC',
                 '-I' + str(LAB / 'dcrecomp/include'), '-I' + str(LAB / 'glew-2.2.0/include'),
                 '-I' + str(ROOT / 'n64-engine/generique/SDL2/include/SDL2'), str(LAB / 'tests/pvr2_profondeur_test.c'),
                 *[str(LAB / 'dcrecomp/src/hal' / s) for s in ('pvr2_render.c', 'pvr2_ta.c', 'pvr2_texture.c', 'pvr2_viewport.c')],
                 str(LAB / 'glew-2.2.0/src/glew.c'), str(ROOT / 'n64-engine/generique/SDL2/lib/libSDL2.dll.a'),
                 '-lopengl32', '-lgdi32', '-luser32', '-o', str(exe)], capture_output=True, text=True, timeout=120)
            self.assertEqual(construit.returncode, 0, construit.stderr)
            env = {k: v for k, v in os.environ.items() if not k.startswith(('PHANTOM_DC_', 'DCRECOMP_'))}
            env['PATH'] = str(ROOT / 'n64-engine/generique/SDL2/bin') + os.pathsep + env.get('PATH', '')
            fait = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=45)
            self.assertEqual((fait.returncode, fait.stdout.count('PASS'), fait.stdout.count('FAIL')), (0, 62, 0),
                             '\n'.join(l for l in fait.stdout.splitlines() if 'FAIL' in l) + fait.stderr)


if __name__ == '__main__':
    unittest.main()
