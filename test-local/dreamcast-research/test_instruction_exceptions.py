"""Instruction-address exception delivery with synthetic kernel services.

Actual CPU exception/RTE code, generated dispatch, emitted RTS/RTE and real
Windows fibers are used. No ROM or game is launched. PHANTOM_DC_LAB and
PHANTOM_DC_CLANG support independent source checkouts. The guest kernel in
these fixtures is synthetic and does not qualify Windows CE games.
"""
from pathlib import Path
import json,os,shutil,subprocess,sys,tempfile,unittest
LAB=Path(os.environ.get('PHANTOM_DC_LAB',Path(__file__).resolve().parent))
bundled=LAB.parents[1]/'toolchain/bin/clang.exe'
CLANG=os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))
FIXTURES=Path(__file__).resolve().parent/'fixtures/instruction_exceptions'
REPORTS={'exceptions':'native-results.json','dispatch':'generated-dispatch-results.json',
         'returns':'emitted-return-results.json','fibers':'real-fiber-results.json'}
@unittest.skipUnless(sys.platform=='win32' and CLANG,'Windows ABI, fibers and native clang required')
class InstructionExceptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix='instruction-exceptions-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.folder=Path(cls.temp.name).resolve();cls.done={}
        cls.env=dict(os.environ,PHANTOM_DC_LAB=str(LAB),PHANTOM_DC_CLANG=str(CLANG),
            PHANTOM_DC_INSTRUCTION_BUILD=str(cls.folder),PYTHONDONTWRITEBYTECODE='1')
    def ensure(self,name):
        if name in self.done:return self.done[name]
        if name!='exceptions':self.ensure('exceptions')
        if name in ('returns','fibers'):self.ensure('dispatch')
        run=subprocess.run([sys.executable,str(FIXTURES/('probe_'+name+'.py'))],
            capture_output=True,text=True,env=self.env,timeout=120)
        self.assertEqual(run.returncode,0,run.stdout+'\n'+run.stderr)
        report=json.loads((self.folder/REPORTS[name]).read_text(encoding='utf-8'))
        self.assertTrue(report['passed'],report)
        self.assertFalse(report['game_started'])
        self.done[name]=report;return report
    def test_cpu_packet_banks_nested_services_and_explicit_refusals(self):
        self.assertEqual(len(self.ensure('exceptions')['rows']),27)
    def test_generated_dispatch_preserves_service_result_and_caller(self):
        self.assertEqual(len(self.ensure('dispatch')['rows']),21)
    def test_generated_returns_mark_after_delay_slot_event(self):
        self.assertEqual(len(self.ensure('returns')['rows']),30)
    def test_real_fibers_park_and_resume_pending_service(self):
        self.assertEqual(len(self.ensure('fibers')['rows']),3)
    def test_whole_cpu_and_bootstrap_compile_against_actual_headers(self):
        self.ensure('dispatch')
        for source in (LAB/'dcrecomp/src/recompiler/sh4_cpu.c',LAB/'pal-prototype/generic_main.c'):
            with self.subTest(source=source.name):
                run=subprocess.run([str(CLANG),'-std=gnu11','-fsyntax-only',
                    '-I'+str(self.folder/'include'),'-I'+str(LAB/'dcrecomp/include'),
                    '-I'+str(LAB/'pal-prototype'),str(source)],
                    capture_output=True,text=True,env=self.env,timeout=60)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
if __name__=='__main__':unittest.main(verbosity=2)
