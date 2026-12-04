"""Stress the Dreamcast audio queue using a private Crazy Taxi PAL disc."""
import os,re,subprocess,tempfile,unittest
from pathlib import Path
LAB=Path(__file__).resolve().parent
GAME=os.environ.get('PHANTOM_TEST_DC_CHD')
@unittest.skipUnless(GAME,'Set PHANTOM_TEST_DC_CHD to the user-owned Crazy Taxi Europe CHD')
class AudioBufferTest(unittest.TestCase):
    def test_queue_survives_short_render_stalls(self):
        with tempfile.TemporaryDirectory(prefix='phantom-audio-dc-') as tmp:
            env=dict(os.environ,DCRECOMP_NO_PRESENT='1',DCRECOMP_TEST_HIDDEN='1',DCRECOMP_TEST_NO_CONTROLLERS='1',
                     PHANTOM_DC_VMU=str(Path(tmp)/'vmu.vmu'),PHANTOM_DC_FIBERS='1',PHANTOM_DC_AUDIO='1',
                     SDL_AUDIODRIVER='dummy',DCRECOMP_AUDIO_STATS='1',DCRECOMP_TEST_RENDER_STALL_MS='70',DCRECOMP_TEST_CLOSE_MS='16000')
            p=subprocess.run([str(LAB/'pal-build/pal_probe.exe'),str(LAB/'europe-boot.bin'),str(Path(GAME).resolve())],
                             env=env,cwd=LAB/'pal-build',stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=26)
            out=p.stdout.decode('utf-8','replace');self.assertEqual(p.returncode,0,out[-3000:])
            match=re.search(r'\[AUDIO-STATS\] polls=(\d+) underruns=(\d+) batches=(\d+)',out)
            self.assertIsNotNone(match,'Statistiques audio absentes')
            polls,underruns,batches=map(int,match.groups())
            self.assertGreater(polls,200);self.assertGreater(batches,100)
            self.assertLessEqual(underruns,2,'Le tampon audio se vide pendant les ralentissements')
if __name__=='__main__':unittest.main()
