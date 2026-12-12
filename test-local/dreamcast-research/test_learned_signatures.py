"""Identity masks for learned instructions, constants and mutable contexts.

Synthetic programs exercise actual translation/table generation. Native tests
link the real generated dispatcher and MMU primitives, with marker functions
as learned-code bodies. No ROM, game, player profile or game build is used.
"""
from pathlib import Path
import contextlib,importlib.util,io,json,os,shutil,struct,subprocess,sys,tempfile,unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
LAB=Path(os.environ.get('PHANTOM_DC_LAB',HERE))
LEARNING=Path(os.environ.get('PHANTOM_DC_LEARNING_SOURCE',LAB/'apprentissage.py'))
SIGNATURE=Path(os.environ.get('PHANTOM_DC_SIGNATURE_SOURCE',LAB/'replaced_boot.py'))
RECOMPILER=Path(os.environ.get('PHANTOM_DC_RECOMPILER_SOURCE',LAB/'dcrecomp/tools/static_recompile.py'))
bundled=LAB.parents[1]/'toolchain/bin/clang.exe'
CLANG=os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

learn=load('masked_learning_under_test',LEARNING)
sign=load('masked_signature_under_test',SIGNATURE)
sr=load('masked_recompiler_under_test',RECOMPILER)
BASE=0x8c004000

def words(*items):return struct.pack('<'+'H'*len(items),*items)

def trampoline(base,pointer=None,mutable_pool=False):
    data=bytearray(b'\xa1'*64)
    data[:12]=words(0xd002,0x6306,0x6406,0x6002,0x002b,0x6003)
    data[12:16]=struct.pack('<I',base+16 if pointer is None else pointer)
    if mutable_pool:data[48:52]=struct.pack('<I',base+12)
    return bytes(data)

def identity(data,base,address=None):
    address=base if address is None else address
    return sign._signature(data,address,base+len(data),sign._runtime_literals(data,base=base),base=base)

def matches(sig,mask,data):
    return len(data)>=len(mask) and all(not m or a==b for a,b,m in zip(sig,data,mask))

class SignaturePlanning(unittest.TestCase):
    def test_base_argument_preserves_default_and_runtime_literal_addresses(self):
        data=trampoline(sign.BASE)
        self.assertEqual(sign._runtime_literals(data),sign._runtime_literals(data,base=sign.BASE))
        self.assertEqual(sign._signature(data,sign.BASE,sign.BASE+len(data)),
                         sign._signature(data,sign.BASE,sign.BASE+len(data),base=sign.BASE))
        relocated=trampoline(BASE,mutable_pool=True)
        self.assertIn(BASE+12,sign._runtime_literals(relocated,base=BASE))
        self.assertEqual(sign.BASE,0x8c010000)

    def test_rte_code_delay_and_fixed_literal_are_signed_but_context_is_not(self):
        data=trampoline(BASE);sig,mask=identity(data,BASE)
        self.assertEqual((len(sig),mask),(16,b'\xff'*16))
        changed=bytearray(data);changed[16:]=bytes(range(48))
        self.assertTrue(matches(sig,mask,changed))
        for offset in range(16):
            with self.subTest(offset=offset):
                changed=bytearray(data);changed[offset]^=255
                self.assertFalse(matches(sig,mask,changed))

    def test_runtime_and_zero_literals_follow_the_recompiler_folding_rules(self):
        for data in (trampoline(BASE,mutable_pool=True),trampoline(BASE,pointer=0)):
            with self.subTest(data=data.hex()):
                sig,mask=identity(data,BASE)
                self.assertEqual((len(sig),mask),(12,b'\xff'*12))
                changed=bytearray(data);changed[12:16]=struct.pack('<I',0x8c005000)
                self.assertTrue(matches(sig,mask,changed))

    def test_small_leaf_keeps_its_slot_and_omits_following_data(self):
        data=words(0xe007,0x000b,0x7001)+b'\x11'*40
        sig,mask=identity(data,BASE)
        self.assertEqual((sig,mask),(data[:6],b'\xff'*6))
        changed=bytearray(data);changed[6:]=b'\x22'*40
        self.assertTrue(matches(sig,mask,changed))
        changed[4]^=1;self.assertFalse(matches(sig,mask,changed))

    def test_real_translation_does_not_shorten_entries_two_bytes_apart(self):
        data=words(0x0009,0xe007,0x000b,0x0009)+b'\x11'*8
        old_stable=sr.STABLE_FILES
        try:
            for stable in (False,True):
                with self.subTest(stable=stable),tempfile.TemporaryDirectory(prefix='masked-close-entries-') as tmp:
                    folder=Path(tmp);stage=folder/'stage';stage.mkdir()
                    def recompile(binary,source,include,base,entries):
                        source.mkdir(parents=True);include.mkdir(parents=True)
                        with patch.multiple(sr,GUARDED_NATIVE_CALLS=True,RELOCATABLE=True):
                            c=sr.SH4Recompiler(binary.read_bytes(),base)
                            c.functions={base:{'end':base+2},base+2:{'end':base+8}}
                            c.mid_entries={};c.mid_entry_addrs=set();sr.STABLE_FILES=stable
                            with contextlib.redirect_stdout(io.StringIO()):
                                c.recompile_all(str(source));c.generate_header(str(include/'game_functions.h'))
                    block={'base':BASE,'data':data,'targets':{BASE,BASE+2},'disc':False,
                           'file':'bloc-0123456789ab.bin'}
                    with patch.dict(sys.modules,{'replaced_boot':sign}):
                        rows=learn.translate_block(block,folder,recompile,stage,'synthetic-masked-close-entry')
                    indexed={row['address']:row for row in rows}
                    self.assertEqual(set(indexed),{BASE,BASE+2})
                    registry=json.loads((stage/'src/game'/('guards-'+learn._key(block)+'.json')).read_text(encoding='utf-8'))
                    first=registry['guards'][indexed[BASE]['guard']]
                    second=registry['guards'][indexed[BASE+2]['guard']]
                    # The first owner is one NOP, whose direct continuation
                    # must be proved before selecting it. The second keeps
                    # its entire leaf, including RTS and slot, despite the
                    # two entries being two bytes apart.
                    self.assertEqual(first['samples'],[[BASE,data[:2].hex()]])
                    self.assertEqual(second['samples'],[[BASE+2,data[2:8].hex()]])
                    self.assertNotEqual(indexed[BASE]['guard'],indexed[BASE+2]['guard'])
                    self.assertEqual(first['dependencies'],[indexed[BASE+2]['guard']])
                    self.assertEqual(second['dependencies'],[])
                    self.assertEqual(first['missing'],[])
        finally:sr.STABLE_FILES=old_stable

    def test_invalid_masks_fail_and_legacy_empty_table_remains_supported(self):
        with tempfile.TemporaryDirectory(prefix='masked-invalid-table-') as tmp:
            stage=Path(tmp)
            for sig,mask in ((b'abc',b'\xff'),(b'ab',b'\0\0'),(b'ab',b'\xff\x0f')):
                with self.subTest(sig=sig,mask=mask),self.assertRaises(ValueError):
                    learn.write_learned_table(stage,[(BASE,'candidate_a',sig,mask)])
            learn.write_learned_table(stage,[])
            self.assertIn('#define LEARNED_COUNT 0',(stage/'src/game/learned_table.c').read_text())

@unittest.skipUnless(CLANG,'Native clang required')
class NativeLearnedIdentity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix='masked-learned-identity-')
        cls.addClassCleanup(cls.temp.cleanup);cls.root=Path(cls.temp.name)
        cls.stage=cls.root/'stage';(cls.stage/'include/game').mkdir(parents=True)
        (cls.stage/'src/game').mkdir(parents=True)
        data_a=trampoline(BASE);data_b=trampoline(BASE,pointer=BASE+32)
        leaf=words(0xe007,0x000b,0x7001)+b'\xa1'*58
        sparse=bytearray(b'\xa1'*80);sparse[:6]=words(0xd00f,0x000b,0x0009)
        sparse[64:68]=struct.pack('<I',0x12345678)
        runtime=trampoline(BASE+0x300,mutable_pool=True)
        legacy=bytes(range(32))
        entries=[]
        for addr,name,data in [(BASE,'candidate_a',data_a),(BASE,'candidate_b',data_b),
            (BASE+0x100,'candidate_leaf',leaf),(BASE+0x200,'candidate_sparse',bytes(sparse)),
            (BASE+0x300,'candidate_runtime',runtime)]:
            sig,mask=identity(data,addr);entries.append((addr,name,sig,mask))
        entries.append((BASE+0x500,'candidate_legacy',legacy))
        learn.write_learned_table(cls.stage,entries)
        arrays=[]
        for name,data in [('data_a',data_a),('data_b',data_b),('leaf',leaf),('sparse',sparse),('runtime',runtime),('legacy',legacy)]:
            arrays.append('static const unsigned char '+name+'[] = {'+','.join(map(str,data))+'};')
        (cls.root/'fixture_data.h').write_text('\n'.join(arrays),encoding='utf-8')
        c=sr.SH4Recompiler(b'\x0b\x00\x09\x00',0x8c020000)
        c.functions={0x8c020000:{}};c.mid_entry_addrs=set()
        c.generate_header(str(cls.stage/'include/game/game_functions.h'))
        c.generate_dispatch_table(str(cls.stage/'src/game/dispatch_table.c'))
        learn.patch_dispatch(cls.stage)
        cpu=(LAB/'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')
        start=cpu.index('/* MMU primitives:');end=cpu.index('/* End MMU primitives. */',start)+len('/* End MMU primitives. */')
        (cls.root/'mmu-block.c').write_text(cpu[start:end],encoding='utf-8')

    def test_contexts_code_constants_program_selection_bounds_and_mapped_aliases(self):
        observations=[]
        for level in ('O0','O1','O2'):
            with self.subTest(level=level):
                exe=self.root/('signature-'+level+'.exe')
                built=subprocess.run([str(CLANG),'-std=c11','-'+level,'-Werror=implicit-function-declaration',
                    '-I'+str(self.root),'-I'+str(LAB/'dcrecomp/include'),'-I'+str(self.stage/'include'),
                    str(HERE/'fixtures/learned_signatures/dispatch.c'),
                    str(self.stage/'src/game/dispatch_table.c'),str(self.stage/'src/game/learned_table.c'),
                    '-o',str(exe)],capture_output=True,text=True,timeout=60)
                self.assertEqual(built.returncode,0,built.stdout+built.stderr)
                run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=15)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                result=json.loads(run.stdout.strip().splitlines()[-1])
                self.assertGreaterEqual(result['checks'],220)
                self.assertEqual(result['mapped_aliases'],5)
                observations.append({'optimization':level,**result})
        destination=os.environ.get('PHANTOM_DC_SIGNATURE_REPORT')
        if destination:
            Path(destination).write_text(json.dumps({'passed':True,'native':observations,
                'game_started':False,'native_game_build_started':False,
                'scope':'Actual generated learned table and dispatcher, actual MMU primitives; marker functions stand in for learned guest bodies.'},indent=2)+'\n',encoding='utf-8')
if __name__=='__main__':unittest.main(verbosity=2)
