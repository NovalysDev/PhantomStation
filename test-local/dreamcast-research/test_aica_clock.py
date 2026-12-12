"""One hardware sample clock; output consumption cannot move the playhead."""
from pathlib import Path
import os,subprocess,tempfile,unittest

LAB=Path(__file__).resolve().parent
ROOT=LAB.parents[1]
CLANG=ROOT/'toolchain/bin/clang.exe'

class AicaClockTest(unittest.TestCase):
    def test_real_hal_arm_and_cross_translation_unit_audio(self):
        env=dict(os.environ,PATH=str(CLANG.parent)+os.pathsep+os.environ.get('PATH',''))
        for key in list(env):
            if key.startswith(('PHANTOM_DC_','DCRECOMP_')):env.pop(key)
        with tempfile.TemporaryDirectory(prefix='aica-runtime-clock-') as name:
            binary=Path(name)/'runtime.exe'
            built=subprocess.run([str(CLANG),'-std=c11','-O1','-ffunction-sections','-fdata-sections',
                '-Wl,--gc-sections','-I',str(LAB/'dcrecomp/include'),
                str(LAB/'tests/aica_runtime_clock_test.c'),str(LAB/'tests/aica_runtime_audio_consumer.c'),
                str(LAB/'dcrecomp/src/hal/arm7.c'),str(LAB/'dcrecomp/src/hal/aica_pcm.c'),
                '-ldbghelp','-o',str(binary)],cwd=LAB,env=env,capture_output=True,text=True,timeout=60)
            self.assertEqual(built.returncode,0,built.stdout+built.stderr)
            for case in ('running','fiq','stopped','transition','long-gap','fractional-hz'):
                with self.subTest(case=case):
                    case_env=dict(env,DCRECOMP_ARM7_HZ='2822400') if case=='fractional-hz' else env
                    run=subprocess.run([str(binary),case],cwd=LAB,env=case_env,capture_output=True,text=True,timeout=6)
                    self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                    self.assertIn('AICA runtime '+case,run.stdout)

    def test_native_clock_fifo_and_real_mixer(self):
        env=dict(os.environ,PATH=str(CLANG.parent)+os.pathsep+os.environ.get('PATH',''))
        for key in list(env):
            if key.startswith(('PHANTOM_DC_','DCRECOMP_')):env.pop(key)
        with tempfile.TemporaryDirectory(prefix='aica-clock-') as name:
            for optimization in ('-O0','-O2'):
                binary=Path(name)/('clock'+optimization+'.exe')
                built=subprocess.run([str(CLANG),'-std=c11',optimization,'-Wall','-Wextra',
                    '-I',str(LAB/'dcrecomp/include'),str(LAB/'tests/aica_clock_test.c'),
                    str(LAB/'dcrecomp/src/hal/aica_pcm.c'),'-o',str(binary)],
                    cwd=LAB,env=env,capture_output=True,text=True,timeout=60)
                self.assertEqual(built.returncode,0,built.stdout+built.stderr)
                run=subprocess.run([str(binary)],cwd=LAB,env=env,capture_output=True,text=True,timeout=30)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                self.assertIn('no double advance passed',run.stdout)

if __name__=='__main__':unittest.main()
