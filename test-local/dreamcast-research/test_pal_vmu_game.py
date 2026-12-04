"""Opt-in game test: create and reload a save using only a temporary VMU."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

LAB=Path(__file__).resolve().parent
GAME=os.environ.get('PHANTOM_TEST_DC_CHD')

@unittest.skipUnless(GAME, 'Set PHANTOM_TEST_DC_CHD to the Crazy Taxi Europe CHD for this test')
class GameSaveRoundTrip(unittest.TestCase):
    def test_game_writes_and_reloads_its_complete_save(self):
        image=Path(GAME).resolve(strict=True); before=image.stat()
        with tempfile.TemporaryDirectory(prefix='phantom-vmu-roundtrip-') as tmp:
            folder=Path(tmp)/'Sauvegardes é 中文';folder.mkdir()
            card=folder/'carte mémoire.vmu'
            env=dict(os.environ,DCRECOMP_NO_PRESENT='1',DCRECOMP_TEST_VMU=str(card),
                     DCRECOMP_TEST_VMU_TRACE='1',DCRECOMP_TEST_SAVE_SCHEDULER='1')
            logs=[]
            for create in (True,False):
                run_env=env.copy()
                run_env['DCRECOMP_TEST_CLOSE_MS']='21000' if create else '13000'
                if create:
                    run_env.update(DCRECOMP_TEST_A_MS='7000',DCRECOMP_TEST_A_EVERY_MS='5000')
                runtime=Path(os.environ.get('PHANTOM_TEST_DC_RUNTIME', LAB/'pal-build/pal_probe.exe'))
                boot=Path(os.environ.get('PHANTOM_TEST_DC_BOOT', LAB/'europe-boot.bin'))
                result=subprocess.run([str(runtime),str(boot),str(image)],
                                      cwd=runtime.parent,env=run_env,stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT,timeout=35)
                output=result.stdout.decode('utf-8','replace')
                self.assertEqual(result.returncode,0,output[-5000:])
                self.assertNotIn('unresolved call',output)
                self.assertIn('[PLATFORM] Window closed by user',output)
                logs.append(output)
            data=card.read_bytes();self.assertEqual(len(data),131072)
            fat=data[254*512:255*512]; entries=[]
            for block in range(253,240,-1):
                for offset in range(block*512,(block+1)*512,32):
                    entry=data[offset:offset+32]
                    if entry[0] in (0x33,0xcc): entries.append(entry)
            self.assertEqual(len(entries),1)
            entry=entries[0];self.assertEqual(entry[4:16].strip(),b'CRAZYTAXI_DC')
            block=int.from_bytes(entry[2:4],'little'); chain=[]
            for _ in range(256):
                self.assertTrue(0<=block<200 and block not in chain)
                chain.append(block);block=int.from_bytes(fat[block*2:block*2+2],'little')
                if block==0xfffa:break
            self.assertEqual(len(chain),23)
            self.assertEqual(len(chain),int.from_bytes(entry[24:26],'little'))
            writes={int(x) for x in re.findall(r'\[VMU-WRITE\] block=(\d+)',logs[0])}
            reads={int(x) for x in re.findall(r'\[VMU-READ\] block=(\d+)',logs[1])}
            self.assertTrue(set(chain)<=writes)
            self.assertTrue(set(chain)<=reads)
        after=image.stat();self.assertEqual((before.st_size,before.st_mtime_ns),(after.st_size,after.st_mtime_ns))

if __name__=='__main__': unittest.main()
