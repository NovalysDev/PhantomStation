"""BSR-to-next-instruction has PR/delay effects and one continuation.

Synthetic source generation and native C checks, never a game. The emitted
RTE updates actual fixture PC/SR fields and returns normally; the completion
observers do not emulate a scheduler, interrupt system, or handoff.
"""
from pathlib import Path
import contextlib,importlib.util,io,json,os,shutil,struct,subprocess,sys,tempfile,unittest
HERE=Path(__file__).resolve().parent
LAB=Path(os.environ.get('PHANTOM_DC_LAB',HERE))
SOURCE=Path(os.environ.get('PHANTOM_DC_RECOMPILER_SOURCE',LAB/'dcrecomp/tools/static_recompile.py'))
bundled=LAB.parents[1]/'toolchain/bin/clang.exe'
CLANG=os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))
spec=importlib.util.spec_from_file_location('bsr_pc_acquire_under_test',SOURCE)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
BASE=0x8c300000

class OtherCallForms(unittest.TestCase):
    def body(self,opcode):
        c=module.SH4Recompiler(struct.pack('<9H',opcode,0x7401,0x7501,0x000b,9,9,0x7601,0x000b,9),BASE)
        c.functions={BASE:{'end':BASE+12},BASE+12:{'end':BASE+18}}
        return c.recompile_function(BASE,c.functions[BASE],BASE+12)
    def test_bsr_to_another_address_still_calls_then_continues(self):
        code=self.body(0xb004)
        self.assertIn('cpu->pr = 0x8C300004u;',code)
        self.assertIn('func_8C30000C(cpu); /* bsr */',code)
        self.assertLess(code.index('func_8C30000C(cpu); /* bsr */'),code.index('cpu->r[5] += 1;'))
    def test_indirect_jsr_is_not_assumed_to_acquire_pc(self):
        code=self.body(0x420b)
        self.assertIn('cpu->pc = cpu->r[2];',code)
        self.assertIn('sh4_call_indirect(cpu);',code)
        self.assertLess(code.index('cpu->pc = cpu->r[2];'),code.index('cpu->r[4] += 1;'))

@unittest.skipUnless(CLANG,'Native clang required')
class NativePcAcquisition(unittest.TestCase):
    def test_both_writers_preserve_link_delays_boundaries_and_single_rte(self):
        with tempfile.TemporaryDirectory(prefix='phantom-bsr-single-continuation-') as tmp:
            report=Path(tmp)/'result.json'
            env=dict(os.environ,PHANTOM_DC_LAB=str(LAB),PHANTOM_DC_CLANG=str(CLANG),
                PHANTOM_DC_RECOMPILER_SOURCE=str(SOURCE),PHANTOM_DC_BSR_REPORT=str(report),
                PYTHONDONTWRITEBYTECODE='1')
            run=subprocess.run([sys.executable,str(HERE/'fixtures/bsr/probe.py')],
                capture_output=True,text=True,env=env,timeout=120)
            self.assertEqual(run.returncode,0,run.stdout+'\n'+run.stderr)
            data=json.loads(report.read_text(encoding='utf-8'))
            self.assertTrue(data['passed']);self.assertFalse(data['game_started'])
            self.assertEqual(data['native_cases'],108)
            self.assertEqual({row['writer'] for row in data['rows']},{'legacy','stable'})
            self.assertEqual({row['level'] for row in data['rows']},{'O0','O1','O2'})
            self.assertEqual(len(data['rows']),6)
if __name__=='__main__':unittest.main(verbosity=2)
