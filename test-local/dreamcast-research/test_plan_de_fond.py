"""Plan de fond demandé par le jeu (ISP_BACKGND_T et _D), vrai TA et vrai rendu.

Le moteur remplissait l'écran d'un bleu nuit fixe. On le voyait dans les trous du
décor de Dino Crisis (13/12/2026) et sur les écrans vides de tous les jeux.
Mémoire vidéo écrite à la main ; aucun fichier de jeu n'est utilisé."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
CLANG = ROOT / 'toolchain/bin/clang.exe'
HAL = LAB / 'dcrecomp/src/hal'


@unittest.skipUnless(CLANG.exists(), 'Windows project toolchain unavailable')
class PlanDeFond(unittest.TestCase):
    def test_points_de_l_image(self):
        with tempfile.TemporaryDirectory(prefix='pvr2-fond-') as tmp:
            exe = Path(tmp) / 'fond.exe'
            construit = subprocess.run(
                [str(CLANG), '-O1', '-DHAS_OPENGL', '-DGLEW_STATIC', '-I' + str(LAB / 'dcrecomp/include'),
                 '-I' + str(LAB / 'glew-2.2.0/include'), '-I' + str(ROOT / 'n64-engine/generique/SDL2/include/SDL2'),
                 str(LAB / 'tests/pvr2_fond_test.c'),
                 *[str(HAL / s) for s in ('pvr2_render.c', 'pvr2_ta.c', 'pvr2_texture.c', 'pvr2_viewport.c')],
                 str(LAB / 'glew-2.2.0/src/glew.c'), str(ROOT / 'n64-engine/generique/SDL2/lib/libSDL2.dll.a'),
                 '-lopengl32', '-lgdi32', '-luser32', '-o', str(exe)], capture_output=True, text=True, timeout=120)
            self.assertEqual(construit.returncode, 0, construit.stderr)
            env = {k: v for k, v in os.environ.items() if not k.startswith(('PHANTOM_DC_', 'DCRECOMP_'))}
            env['PATH'] = str(ROOT / 'n64-engine/generique/SDL2/bin') + os.pathsep + env.get('PATH', '')
            fait = subprocess.run([str(exe)], capture_output=True, text=True, timeout=45, env=env)
            rate = [l for l in fait.stdout.splitlines() if 'FAIL' in l]
            self.assertEqual((fait.returncode, rate), (0, []), fait.stdout[-1500:] + fait.stderr)
            self.assertEqual(fait.stdout.count(' PASS'), 45)


if __name__ == '__main__':
    unittest.main()
