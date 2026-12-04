"""Callable call-return labels for guest contexts that outlive native frames.

Pure source-generation tests; no game, native executable, or title bytes.
"""
from pathlib import Path
import contextlib,importlib.util,io,json,os,struct,sys,tempfile,unittest
HERE=Path(__file__).resolve().parent
LAB=Path(os.environ.get('PHANTOM_DC_LAB',HERE))
SOURCE=Path(os.environ.get('PHANTOM_DC_RECOMPILER_SOURCE',LAB/'dcrecomp/tools/static_recompile.py'))
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec);previous=sys.path[:]
    try:
        sys.path.insert(0,str(path.parent));spec.loader.exec_module(m)
    finally:sys.path[:]=previous
    return m
sr=load('call_return_recompiler',SOURCE)

class CallReturnCfg(unittest.TestCase):
    base=0x8c010000
    def setUp(self):
        self.previous_setjmp=sr.SETJMP_SITES
        self.previous_guarded=sr.GUARDED_NATIVE_CALLS
        self.previous_relocatable=sr.RELOCATABLE
    def tearDown(self):
        sr.SETJMP_SITES=self.previous_setjmp
        sr.GUARDED_NATIVE_CALLS=self.previous_guarded
        sr.RELOCATABLE=self.previous_relocatable
    def compiler(self,words,functions=None,hints=()):
        c=sr.SH4Recompiler(struct.pack('<'+'H'*len(words),*words),self.base)
        c.functions=functions or {self.base:{'end':self.base+2*len(words)}}
        c.entry_hints=set(hints)
        return c
    def test_bsr_jsr_bsrf_returns_and_delay_words(self):
        for op in (0xb00c,0x4c0b,0x0303):
            with self.subTest(op=hex(op)):
                c=self.compiler([op,0x4d0b,0x000b,0x0009])
                self.assertEqual(c._call_return_continuations(),{self.base+4})
    def test_dead_code_after_rts_and_bra_is_excluded(self):
        c=self.compiler([0x000b,0x0009,0x4c0b,0x0009,0x0009])
        self.assertEqual(c._call_return_continuations(),set())
        c=self.compiler([0xa002,0x0009,0x4c0b,0x0009,0x000b,0x0009])
        self.assertEqual(c._call_return_continuations(),set())
    def test_conditional_branches_follow_both_sides(self):
        c=self.compiler([0x8903,0x4c0b,0x0009,0x000b,0x0009,0x4d0b,0x0009,0x000b,0x0009])
        self.assertEqual(c._call_return_continuations(),{self.base+6,self.base+14})
    def test_delayed_conditional_does_not_decode_slot_as_call(self):
        c=self.compiler([0x8d02,0x4e0b,0x4c0b,0x0009,0x000b,0x0009])
        self.assertEqual(c._call_return_continuations(),{self.base+8})
    def test_preexisting_switch_entry_roots_are_retained(self):
        c=self.compiler([0x402b,0x0009,0x0009,0x0009,0x4c0b,0x0009,0x000b,0x0009],hints={self.base+8})
        self.assertEqual(c._call_return_continuations(),{self.base+12})
    def test_setjmp_option_controls_new_wrappers_without_splitting(self):
        data=struct.pack('<8H',0x4f22,0x6c42,0x4c0b,0x0009,0x7404,0x4f26,0x000b,0x0009)
        observed=[]
        for enabled in (False,True):
            sr.SETJMP_SITES=enabled;c=sr.SH4Recompiler(data,self.base)
            with contextlib.redirect_stdout(io.StringIO()):c.find_functions()
            observed.append(c)
        self.assertEqual(observed[0].functions,observed[1].functions)
        self.assertNotIn(self.base+8,observed[0].mid_entry_addrs)
        self.assertIn(self.base+8,observed[1].mid_entry_addrs)
        code=observed[1].recompile_function(self.base,observed[1].functions[self.base])
        self.assertIn('void func_8C010008(SH4CPU *cpu)',code)
        self.assertIn('case 0x8C010008u: goto L_8C010008;',code)

    def test_learned_block_return_is_renamed_with_shared_parent_proof(self):
        learn=load('call_return_learning',LAB/'apprentissage.py')
        data=struct.pack('<8H',0x4f22,0x6c42,0x4c0b,0x0009,0x7404,0x4f26,0x000b,0x0009)
        block={'base':0x8c008000,'data':data,'targets':{0x8c008000},'disc':False,
               'file':'bloc-0123456789ab.bin'}
        sr.SETJMP_SITES=True;sr.GUARDED_NATIVE_CALLS=True;sr.RELOCATABLE=True
        with tempfile.TemporaryDirectory(prefix='call-return-learned-') as temp:
            folder=Path(temp).resolve()
            self.assertTrue(folder.is_relative_to(Path(tempfile.gettempdir()).resolve()))
            stage=folder/'stage';stage.mkdir()
            self.assertFalse((folder/'blocs'/learn._key(block)).exists())
            def recompile(binary,source,include,base,entries):
                source.mkdir(parents=True,exist_ok=True);include.mkdir(parents=True,exist_ok=True)
                c=sr.SH4Recompiler(binary.read_bytes(),base,extra_entries={base})
                with contextlib.redirect_stdout(io.StringIO()):
                    c.find_functions();c.recompile_stable(str(source));c.generate_header(str(include/'game_functions.h'))
                self.assertIn(base+8,c.mid_entry_addrs)
            entries=learn.translate_block(block,folder,recompile,stage,translator='synthetic-call-return')
            row=next(entry for entry in entries if entry['address']==block['base']+8)
            self.assertTrue(row['name'].endswith('_func_8C008008'))
            parent=next(entry for entry in entries if entry['address']==block['base'])
            registry=json.loads((stage/'src/game'/('guards-'+learn._key(block)+'.json')).read_text(encoding='utf-8'))
            guards=registry['guards']
            # Entry guards (V3): the continuation has its own reachable proof
            # inside the same emitted parent, and the parent's proof covers it.
            self.assertEqual(guards[row['guard']]['owner'],guards[parent['guard']]['owner'])
            def proved(key):
                pending,seen,parts=[key],set(),[]
                while pending:
                    key=pending.pop()
                    if key in seen:continue
                    seen.add(key);self.assertFalse(guards[key]['missing'])
                    parts+=guards[key]['samples'];pending+=guards[key]['dependencies']
                return seen,b''.join(bytes.fromhex(value) for _,value in sorted(parts)),min(a for a,_ in parts)
            parent_keys,parent_bytes,parent_start=proved(parent['guard'])
            row_keys,row_bytes,row_start=proved(row['guard'])
            self.assertIn(row['guard'],parent_keys)
            self.assertEqual((parent_start,parent_bytes),(block['base'],data))
            self.assertEqual((row_start,row_bytes),(block['base']+8,data[8:]))
            code='\n'.join(path.read_text(encoding='utf-8') for path in (stage/'src/game').glob('*.c'))
            self.assertIn('void '+row['name']+'(SH4CPU *cpu)',code)
            self.assertNotIn('void func_8C008008(SH4CPU *cpu)',code)
            learn.write_learned_table(stage,entries)
            self.assertIn(row['name'],(stage/'src/game/learned_table.c').read_text(encoding='utf-8'))

if __name__=="__main__":unittest.main(verbosity=2)
