"""Tri automatique : un point opaque cache ce qui est derrière lui.

Shenmue (13/12/2026) : les yeux et la bouche de Ryo étaient dessinés par-dessus
son visage. Le vrai envoi (pvr2_ta.c) et le vrai rendu, lus au pixel près."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

LAB=Path(__file__).resolve().parent
ROOT=LAB.parents[1]
RENDU=Path(os.environ.get('PHANTOM_TEST_RENDER') or LAB/'dcrecomp/src/hal/pvr2_render.c')


@unittest.skipUnless((ROOT/'toolchain/bin/clang.exe').is_file(),'Windows project toolchain unavailable')
class PointsOpaques(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dossier=tempfile.TemporaryDirectory(prefix='points-opaques-'); cls.addClassCleanup(cls.dossier.cleanup)
        cls.exe=Path(cls.dossier.name)/'points.exe'
        fait=subprocess.run([str(ROOT/'toolchain/bin/clang.exe'),'-O1','-w','-DHAS_OPENGL','-DGLEW_STATIC',
            '-I'+str(LAB/'dcrecomp/include'),'-I'+str(LAB/'dcrecomp/src/hal'),'-I'+str(LAB/'glew-2.2.0/include'),'-I'+str(ROOT/'n64-engine/generique/SDL2/include/SDL2'),
            str(LAB/'tests/pvr2_points_opaques_test.c'),str(RENDU),*[str(LAB/'dcrecomp/src/hal'/s) for s in ('pvr2_ta.c','pvr2_texture.c','pvr2_viewport.c')],
            str(LAB/'glew-2.2.0/src/glew.c'),str(ROOT/'n64-engine/generique/SDL2/lib/libSDL2.dll.a'),'-lopengl32','-lgdi32','-luser32','-o',str(cls.exe)],
            capture_output=True,text=True,timeout=120)
        if fait.returncode: raise AssertionError(fait.stdout+fait.stderr)

    def jouer(self,**reglages):
        env={k:v for k,v in os.environ.items() if not k.startswith(('PHANTOM_DC_','DCRECOMP_'))}
        env['PATH']=str(ROOT/'n64-engine/generique/SDL2/bin')+os.pathsep+env.get('PATH',''); env.update(reglages)
        return subprocess.run([str(self.exe)],capture_output=True,text=True,env=env,timeout=45)

    def test_pixels(self):
        fait=self.jouer(); self.assertEqual(fait.returncode,0,fait.stdout+fait.stderr)
        self.assertIn('\n0 faux',fait.stdout)

    def test_l_interrupteur_rend_l_ancien_dessin(self):
        fait=self.jouer(PHANTOM_DC_SANS_POINTS_OPAQUES='1')
        self.assertIn('FAUX peau 1555 sans opacite de sommet : 255,0,0',fait.stdout)
        self.assertIn('OK   peau 565 deja traitee',fait.stdout)


if __name__=='__main__': unittest.main()
