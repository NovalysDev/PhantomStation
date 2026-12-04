"""Opt-in visual regression of the Crazy Taxi PAL menu and VMU labels."""
import os,subprocess,tempfile,unittest
from pathlib import Path
from PIL import Image

LAB=Path(__file__).resolve().parent
GAME=os.environ.get('PHANTOM_TEST_DC_CHD')

@unittest.skipUnless(GAME,'Set PHANTOM_TEST_DC_CHD to the user-owned Crazy Taxi Europe CHD')
class TransparencyTest(unittest.TestCase):
    def capture(self,folder,name,frame,extra):
        path=folder/(name+'.ppm')
        env=dict(os.environ,DCRECOMP_NO_PRESENT='1',DCRECOMP_TEST_HIDDEN='1',
                 DCRECOMP_TEST_NO_CONTROLLERS='1',SDL_AUDIODRIVER='dummy',
                 DCRECOMP_SCREENSHOT=str(path),DCRECOMP_SCREENSHOT_FRAME=str(frame),
                 DCRECOMP_TEST_CLOSE_MS='15000' if frame==400 else '28000')
        env.update(extra)
        runtime=Path(os.environ.get('PHANTOM_TEST_DC_RUNTIME', LAB/'pal-build/pal_probe.exe'))
        boot=Path(os.environ.get('PHANTOM_TEST_DC_BOOT', LAB/'europe-boot.bin'))
        result=subprocess.run([str(runtime),str(boot),str(Path(GAME).resolve())],
                              cwd=runtime.parent,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=45)
        self.assertEqual(result.returncode,0,result.stdout.decode('utf-8','replace')[-3000:])
        self.assertTrue(path.is_file(),'Image de vérification absente')
        with Image.open(path) as image:return image.convert('RGB')

    def test_vmu_port_and_menu_text_are_visible(self):
        with tempfile.TemporaryDirectory(prefix='phantom-texte-dc-') as tmp:
            folder=Path(tmp)
            vmu=self.capture(folder,'vmu',400,{'DCRECOMP_TEST_VMU':str(folder/'vmu.vmu'),'DCRECOMP_TEST_SAVE_SCHEDULER':'1'})
            bright=sum(1 for r,g,b in vmu.crop((296,358,329,376)).getdata() if (r+g+b)>525)
            self.assertGreater(bright,30,'Le nom A1 de la carte mémoire ne s’affiche pas')
            menu=self.capture(folder,'menu',1000,{'DCRECOMP_TEST_START_MS':'4000','DCRECOMP_TEST_START_EVERY_MS':'5000','DCRECOMP_TEST_START_COUNT':'3','DCRECOMP_TEST_A_MS':'999999'})
            px=list(menu.crop((125,143,225,161)).getdata())
            bright=sum(1 for r,g,b in px if (r+g+b)>600);dark=sum(1 for r,g,b in px if (r+g+b)<105)
            self.assertGreater(bright,500,'Le fond clair est masqué par un rectangle sombre')
            self.assertGreater(dark,250,'Le texte du menu a disparu')

if __name__=='__main__':unittest.main()
