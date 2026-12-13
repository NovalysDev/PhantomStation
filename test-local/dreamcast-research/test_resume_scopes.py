"""Native saved-context lifetime, both generated-source writers, and fibers.

Place beside dcrecomp/ and pal-prototype/ in test-local/dreamcast-research,
with fixtures/scopes beside this file. PHANTOM_DC_LAB overrides that root;
PHANTOM_DC_RECOMPILER_SOURCE selects a private compiler copy.
PHANTOM_DC_CLANG selects clang, otherwise use bundled clang or PATH clang.

Native checks require Windows and exercise the real threads.c implementation
with synthetic guest control flow. They do not qualify a game or every IRQ,
checkpoint, copied-context, or translated-memory-fault path. A restarted-fiber
route uses a fixed success marker; the roundtrip checks an actual live local.
"""
from pathlib import Path
import contextlib,importlib.util,io,json,os,shutil,subprocess,sys,tempfile,types,unittest

HERE=Path(__file__).resolve().parent
LAB=Path(os.environ.get('PHANTOM_DC_LAB',HERE))
SOURCE=Path(os.environ.get('PHANTOM_DC_RECOMPILER_SOURCE',LAB/'dcrecomp/tools/static_recompile.py'))
spec=importlib.util.spec_from_file_location('resume_scope_recompiler_under_test',SOURCE)
compiler_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(compiler_module)
COMPILER=compiler_module.SH4Recompiler
THREADS=LAB/'pal-prototype/threads.c'
bundled=LAB.parents[1]/'toolchain/bin/clang.exe'
CLANG=os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))
FIXTURES=HERE/'fixtures/scopes'
CANARY=0x1122334455667788
FALLTHROUGH='    func_8C002000(cpu); /* fall-through */'

def fixture(name):
    pre,rest=(FIXTURES/(name+'.c')).read_text(encoding='utf-8').split('/* BEGIN_TRANSLATED_BODY */')
    body,post=rest.split('/* END_TRANSLATED_BODY */')
    return pre,body,post

def write_sources(folder,body,post=None,pre=None,*,name='native'):
    default_pre,_,default_post=fixture('lifetime')
    source=folder/(name+'.c')
    rte='uint32_t sh4_rte_count;\nint sh4_ended_by_rte(const SH4CPU *cpu,uint32_t avant){(void)cpu;(void)avant;return 0;}\n'
    source.write_text(THREADS.read_text(encoding='utf-8')+'\n'+rte+
        (default_pre if pre is None else pre)+body+(default_post if post is None else post),encoding='utf-8')
    return source

def compile_and_run(source,level,extra_includes=()):
    exe=source.with_name(source.stem+'-'+level+'.exe')
    built=subprocess.run([CLANG,'-std=gnu11','-'+level,'-I'+str(LAB/'dcrecomp/include'),
        *('-I'+str(path) for path in extra_includes),str(source),'-o',str(exe)],
        capture_output=True,text=True,timeout=30)
    if built.returncode:raise AssertionError(built.stderr)
    result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=10)
    if result.returncode:raise AssertionError(f'{result.returncode}: {result.stdout}\n{result.stderr}')
    return json.loads(result.stdout)

class ScopeEmitterTests(unittest.TestCase):
    def test_function_without_saved_context_is_byte_identical(self):
        code='void func_8C001234(SH4CPU *cpu) { func_8C000000(cpu); return; }'
        self.assertEqual(compiler_module.with_resume_scopes(code),code)

    def test_conditional_returns_retire_only_the_activation_they_leave(self):
        code='''static void impl_8C001234(SH4CPU *cpu) {
    if (!phantom_ctx_save(phantom_setjmp_slot(cpu))) func_8C000000(cpu);
    if (cpu->r[0]) return;
    if (cpu->r[1]) __attribute__((musttail)) return func_8C002345(cpu);
    /* return; { fake brace */
    printf("return; } fake brace");
}
void func_8C001234(SH4CPU *cpu) { impl_8C001234(cpu); }
'''
        guarded=compiler_module.with_resume_scopes(code)
        self.assertEqual(guarded.count('phantom_resume_scope_begin()'),1)
        self.assertEqual(guarded.count('phantom_resume_scope_end(phantom_scope)'),3)
        self.assertIn('if (cpu->r[0]) { phantom_resume_scope_end(phantom_scope); return; }',guarded)
        self.assertIn('if (cpu->r[1]) { phantom_resume_scope_end(phantom_scope); __attribute__((musttail)) return func_8C002345(cpu); }',guarded)
        self.assertIn('printf("return; } fake brace");',guarded)
        self.assertIn('/* return; { fake brace */',guarded)
        self.assertIn('void func_8C001234(SH4CPU *cpu) { impl_8C001234(cpu); }',guarded)

    def test_unbraced_return_before_else_stays_one_statement(self):
        code='void func_8C001234(SH4CPU *cpu) { phantom_setjmp_slot(cpu); if (cpu->r[0]) return; else cpu->r[0]=1; }'
        self.assertIn('return; } else cpu->r[0]=1;',compiler_module.with_resume_scopes(code))

@unittest.skipUnless(sys.platform=='win32' and CLANG,'native saved-context checks need Windows fibers, Win64 ABI, and clang')
class NativeScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not THREADS.is_file():raise AssertionError(THREADS)
        cls.original_threads=THREADS.read_bytes()
        cls.original_compiler=SOURCE.read_bytes()

    def tearDown(self):
        self.assertEqual(THREADS.read_bytes(),self.original_threads)
        self.assertEqual(SOURCE.read_bytes(),self.original_compiler)

    def assert_route(self,observation,expected):
        self.assertEqual(observation['route'],expected)
        self.assertEqual(observation['canary'],CANARY)
        self.assertEqual(observation['fibers'],1 if expected=='native_resume' else 2)

    def test_manual_and_emitted_live_tail_and_return_lifetimes(self):
        pre,body,post=fixture('lifetime')
        self.assertEqual(body.count(FALLTHROUGH),1)
        guarded=body.replace('    volatile unsigned long long canary=',
            '    uint64_t scope=phantom_resume_scope_begin();\n    volatile unsigned long long canary=')
        guarded=guarded.replace('phantom_setjmp_slot(cpu)','phantom_setjmp_slot_scoped(cpu,scope)')
        ordinary=guarded.replace(FALLTHROUGH,FALLTHROUGH+'\n    phantom_resume_scope_end(scope);')
        tail=guarded.replace(FALLTHROUGH,'    phantom_resume_scope_end(scope);\n    __attribute__((musttail)) return func_8C002000(cpu);')
        returned=guarded.replace(FALLTHROUGH,'    phantom_resume_scope_end(scope);\n    return;')
        return_post=post.replace('    func_8C001000(&cpu);return 2;',
            '    func_8C001000(&cpu);func_8C002000(&cpu);return 2;')
        self.assertNotEqual(return_post,post)
        # This terminal transfer already exists independently of the proposed
        # fall-through selection/optimization change.
        existing_tail=COMPILER.guaranteed_tail_calls(body.replace(FALLTHROUGH,'    func_8C002000(cpu); return;'))
        self.assertIn('__attribute__((musttail)) return func_8C002000(cpu);',existing_tail)
        variants=(
            ('manual_live',ordinary,post,'native_resume'),
            ('manual_tail',tail,post,'restarted_fiber'),
            ('manual_return',returned,return_post,'restarted_fiber'),
            ('emitted_live',compiler_module.with_resume_scopes(body),post,'native_resume'),
            ('emitted_tail',compiler_module.with_resume_scopes(existing_tail),post,'restarted_fiber'),
            ('emitted_return',compiler_module.with_resume_scopes(body.replace(FALLTHROUGH,'    return;')),return_post,'restarted_fiber'))
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder)
            for name,code,footer,expected in variants:
                source=write_sources(folder,code,footer,pre,name=name)
                for level in ('O0','O1','O2'):
                    with self.subTest(variant=name,level=level):
                        self.assert_route(compile_and_run(source,level),expected)

    def test_both_real_writers_instrument_normal_and_heavy_functions(self):
        pre,body,post=fixture('lifetime')
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder)
            for stable in (False,True):
                for heavy in (False,True):
                    case=folder/f'writer-{int(stable)}-{int(heavy)}';case.mkdir()
                    generated=case/'generated';generated.mkdir()
                    include=case/'include/game';include.mkdir(parents=True)
                    (include/'game_functions.h').write_text('/* synthetic declaration-only header */\n')
                    compiler=COMPILER(b'',0x8C001000)
                    compiler.guarded_native_calls=False # supplied C-body writer, legacy call mode
                    compiler.functions={0x8C001000:{}}
                    compiler.recompile_function=types.MethodType(lambda self,*args,**kwargs:body,compiler)
                    compiler.is_giant_function=lambda code:heavy
                    with contextlib.redirect_stdout(io.StringIO()):
                        if stable:compiler.recompile_stable(str(generated))
                        else:compiler.recompile_all(str(generated))
                    code='\n'.join(p.read_text(encoding='utf-8') for p in sorted(generated.glob('*.c')))
                    self.assertEqual(code.count('phantom_resume_scope_begin()'),1)
                    self.assertEqual(code.count('phantom_setjmp_slot_scoped(cpu, phantom_scope)'),1)
                    source=write_sources(case,code,post,pre)
                    for level in ('O0','O1','O2'):
                        with self.subTest(stable=stable,heavy=heavy,level=level):
                            self.assert_route(compile_and_run(source,level,(case/'include',)),
                                'restarted_fiber' if heavy else 'native_resume')

    def test_nonlocal_return_retires_younger_context_and_preserves_live_parent(self):
        pre,body,post=fixture('roundtrip')
        with tempfile.TemporaryDirectory() as folder:
            source=write_sources(Path(folder),compiler_module.with_resume_scopes(body),post,pre)
            for level in ('O0','O1','O2'):
                with self.subTest(level=level):
                    observation=compile_and_run(source,level)
                    self.assertEqual(observation['rounds'],600)
                    self.assertEqual(observation['fibers'],2)
                    self.assertEqual(observation['owner_a'],0)
                    self.assertEqual(observation['owner_b'],1)
                    self.assertEqual(observation['irq'],3)
                    self.assertEqual(observation['live_value'],CANARY)

if __name__=='__main__':unittest.main(verbosity=2)
