"""Opaque overlap and non-opaque witnesses through the real TA and GL renderer."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

LAB=Path(__file__).resolve().parent
ROOT=LAB.parents[1]


def run_pixels(renderer, output):
    exe=output/'pvr2-translucent-depth.exe'
    cmd=[str(ROOT/'toolchain/bin/clang.exe'),'-O1','-DHAS_OPENGL','-DGLEW_STATIC',
         '-I'+str(LAB/'dcrecomp/include'),'-I'+str(LAB/'glew-2.2.0/include'),
         '-I'+str(ROOT/'n64-engine/generique/SDL2/include/SDL2'),
         str(LAB/'tests/pvr2_translucent_depth_test.c'),str(renderer),
         *[str(LAB/'dcrecomp/src/hal'/s) for s in ('pvr2_ta.c','pvr2_texture.c','pvr2_viewport.c')],
         str(LAB/'glew-2.2.0/src/glew.c'),str(ROOT/'n64-engine/generique/SDL2/lib/libSDL2.dll.a'),
         '-lopengl32','-lgdi32','-luser32','-o',str(exe)]
    build=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
    if build.returncode:return build
    env=os.environ.copy()
    env['PATH']=str(ROOT/'n64-engine/generique/SDL2/bin')+os.pathsep+env.get('PATH','')
    for name in list(env):
        if name.startswith(('PHANTOM_DC_','DCRECOMP_')):env.pop(name)
    return subprocess.run([str(exe)],capture_output=True,text=True,env=env,timeout=45)


class TranslucentDepthTest(unittest.TestCase):
    def test_native_pixels(self):
        if not (ROOT/'toolchain/bin/clang.exe').exists():self.skipTest('Windows project toolchain unavailable')
        with tempfile.TemporaryDirectory(prefix='pvr2-depth-') as tmp:
            result=run_pixels(LAB/'dcrecomp/src/hal/pvr2_render.c',Path(tmp))
            print(result.stdout,end='')
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)


if __name__=='__main__':unittest.main()
