"""Native synthetic regressions for complete emitted-code identities."""
from pathlib import Path
import contextlib
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
LAB = HERE
ROOT = LAB.parents[1]
TOOLS = LAB/"dcrecomp/tools"
sys.path[:0]=[str(TOOLS),str(LAB)]
import static_recompile as sr
import emission_identity as identity
import apprentissage as learning
from replaced_boot import _signature

BASE = 0x8c010000
CLANG = ROOT/"toolchain/bin/clang.exe"
REPORTS = []


def cleanup_temporary(temporary):
    # Windows may retain a just-linked executable's temporary file briefly.
    # Cleanup stays bounded and remains inside the asserted private root.
    # One second was not always enough (test.exe.tmp0 still locked three
    # times on 02/12/2026 during full runs): up to about ten seconds now.
    for attempt in range(12):
        try:
            temporary.cleanup()
            return
        except PermissionError:
            if attempt == 11:
                raise
            time.sleep(min(0.2 * (attempt + 1), 1.5))


def words(*values):
    return struct.pack("<"+"H"*len(values),*values)


def program(data, prefix, functions=None, mids=None, runtime=False, guarded=False, heavy=False, relocatable=False, setjmp=False):
    old = sr.RUNTIME_LITERALS
    old_guarded,old_relocatable=sr.GUARDED_NATIVE_CALLS,sr.RELOCATABLE
    old_setjmp=sr.SETJMP_SITES
    sr.RUNTIME_LITERALS = runtime
    sr.GUARDED_NATIVE_CALLS,sr.RELOCATABLE=guarded,relocatable
    sr.SETJMP_SITES=setjmp
    try:
        compiler = sr.SH4Recompiler(data, BASE)
        compiler.functions = functions or {BASE:{"end":BASE+len(data)}}
        compiler.mid_entries = mids or {}
        compiler.mid_entry_addrs = {a for values in compiler.mid_entries.values() for a in values}
        compiler.entry_hints = set(compiler.mid_entry_addrs)
        sources = []
        ordered = sorted(compiler.functions)
        for i,address in enumerate(ordered):
            code = compiler.recompile_function(address,compiler.functions[address],
                ordered[i+1] if i+1<len(ordered) else None)
            if heavy or guarded:
                code=compiler.output_code(code,heavy=heavy)
            sources.append(re.sub(r"\b(func|impl)_([0-9A-Fa-f]{8})\b",
                lambda m:prefix+"_"+m.group(),code))
        metadata = dict(format=identity.FORMAT,source_base=BASE,source_size=len(data),
            source_sha256=hashlib.sha256(data).hexdigest(),
            owners=[compiler.emission_identities[a] for a in sorted(compiler.emission_identities)])
        registry = identity.registry_from_metadata(metadata,data,prefix)
        return dict(data=data,prefix=prefix,sources=sources,compiler=compiler,
            metadata=metadata,registry=registry,entries=registry["entries"])
    finally:
        sr.RUNTIME_LITERALS = old
        sr.GUARDED_NATIVE_CALLS,sr.RELOCATABLE=old_guarded,old_relocatable
        sr.SETJMP_SITES=old_setjmp


PRE = r'''
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(__SSE2__)
#include <emmintrin.h>
#endif
#include <time.h>
#undef sh4_read32
#undef sh4_write32
uint32_t sh4_reloc,sh4_sp_loads;
void sh4_rts_completed(SH4CPU *c){(void)c;}
static unsigned rte_completions;
void sh4_rte_completed(SH4CPU *c){(void)c;rte_completions++;}
uint32_t sh4_read32(SH4CPU *c,uint32_t a){
    uint32_t o=(a&0x1fffffffu)-0x0c000000u,v;
    if(o>c->ram_size||4>c->ram_size-o)abort();
    memcpy(&v,c->ram+o,4);return v;
}
void sh4_write32(SH4CPU*c,uint32_t a,uint32_t value){
    uint32_t o=(a&0x1fffffffu)-0x0c000000u;
    if(o>c->ram_size||4>c->ram_size-o)abort();memcpy(c->ram+o,&value,4);
}
void (*phantom_learned_function(SH4CPU*,uint32_t))(SH4CPU*);
uint64_t phantom_identity_compared_bytes(void);
int phantom_learned_rejection_identity(SH4CPU*,uint32_t,uint64_t*);
int phantom_original_matches(SH4CPU*,uint32_t,uint32_t);
int phantom_original_rejection_identity(SH4CPU*,uint32_t,uint64_t*);
void sh4_call_indirect(SH4CPU*);
void sh4_jump_indirect(SH4CPU*);
void (*phantom_checked_native_tail(SH4CPU*))(SH4CPU*);
#define CHECK(x) do { if(!(x)){fprintf(stderr,"line %d: %s\n",__LINE__,#x);return 1;} } while(0)
'''


@unittest.skipUnless(CLANG.is_file(),"Native clang required")
class CompleteNativeGuards(unittest.TestCase):
    def setUp(self):
        temporary=ROOT/"work/dreamcast-guard-tests";temporary.mkdir(exist_ok=True)
        self.temporary=tempfile.TemporaryDirectory(prefix="native-guard-",dir=temporary)
        self.folder=Path(self.temporary.name)
        assert self.folder.resolve().is_relative_to(temporary.resolve())
        self.addCleanup(cleanup_temporary,self.temporary)

    def dispatcher(self,variant):
        stage=self.folder/'dispatcher';source=stage/'src/game/dispatch_table.c';source.parent.mkdir(parents=True,exist_ok=True)
        variant['compiler'].generate_dispatch_table(str(source));learning.patch_dispatch(stage)
        code=source.read_text(encoding='utf-8')
        code=code.replace('#include "game/game_functions.h"','').replace('#include "hal/dc_bios.h"','')
        code=re.sub(r'\bfunc_([0-9A-Fa-f]{8})\b',lambda m:variant['prefix']+'_'+m.group(),code)
        return r'''
static unsigned replaced_calls,unresolved_calls;
static uintptr_t observed_stack_min,observed_stack_max;
uint32_t sh4_unresolved_count,sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
bool sh4_bios_syscall(SH4CPU*c){(void)c;return false;}
bool sh4_stubbed_function(uint32_t a,uint32_t*v){(void)a;(void)v;return false;}
int sh4_handle_instruction_exception(SH4CPU*c){
    (void)c;char marker;uintptr_t address=(uintptr_t)&marker;
    if(!observed_stack_min||address<observed_stack_min)observed_stack_min=address;
    if(address>observed_stack_max)observed_stack_max=address;
    return 0;
}
int sh4_code_address(SH4CPU*c,uint32_t a,uint32_t*p){return sh4_mmu_translate(c,a,SH4_MMU_INSTRUCTION,p)==SH4_MMU_OK;}
void phantom_stack_switched(SH4CPU*c,uint32_t a,uint32_t b,int d){(void)c;(void)a;(void)b;(void)d;abort();}
void phantom_replaced_boot(SH4CPU*c){(void)c;replaced_calls++;}
void phantom_unresolved(SH4CPU*c){(void)c;unresolved_calls++;}
'''+code

    def native(self, variants, body, extra_entries=(), extra_sources="", original=None, optimization="-O1",include_mmu=True):
        entries=[];guards={}
        for variant in variants:
            entries.extend(variant["entries"]);guards.update(variant["registry"]["guards"])
        entries.extend(extra_entries)
        table,stats=identity.table_source(entries,dict(guards=guards))
        (self.folder/"table.c").write_text(table,encoding="utf-8")
        all_variants=variants+([original] if original else [])
        prototypes="".join("void "+e["name"]+"(SH4CPU*);\n" for v in all_variants for e in v["registry"]["entries"])
        arrays="\n".join("static const unsigned char data_"+str(i)+"[]={"+
            ",".join(map(str,v["data"]))+"};" for i,v in enumerate(all_variants))
        sources="\n".join(source for v in all_variants for source in v["sources"])
        cpu_source=(LAB/'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')
        mmu=[]
        for signature in ('static int mmu_matches(', 'static __attribute__((noinline)) Sh4MmuResult mmu_lookup_scalar(',
                          'static __attribute__((noinline)) uint64_t mmu_refine_candidates(',
                          'static Sh4MmuResult mmu_lookup(', 'Sh4MmuResult sh4_mmu_translate('):
            first=cpu_source.index(signature);last=cpu_source.index('{',first)+1;depth=1
            while depth:
                depth+=(cpu_source[last]=='{')-(cpu_source[last]=='}');last+=1
            function=cpu_source[first:last]
            if 'mmu_refine_candidates(' in signature:
                function='#if defined(__SSE2__)\n'+function+'\n#endif'
            mmu.append(function)
        extra_files=[]
        if original:
            original_text,original_stats=identity.original_table_source(original['registry'])
            original_path=self.folder/'original.c';original_path.write_text(original_text,encoding='utf-8')
            extra_files.append(str(original_path));stats['original']=original_stats
        main=r'''
int main(void){
    SH4CPU c={0};c.ram_size=16u<<20;c.ram=calloc(1,c.ram_size);CHECK(c.ram);
    unsigned char *live=c.ram+0x10000;
'''+body+r'''
    printf("CPU_SNAPSHOT_BYTES %zu\nPASS complete identity\n",sizeof(SH4CPU));free(c.ram);return 0;
}
'''
        (self.folder/"test.c").write_text(PRE+prototypes+('\n'.join(mmu) if include_mmu else '')+arrays+"\n"+sources+"\n"+extra_sources+"\n"+main,encoding="utf-8")
        exe=self.folder/"test.exe"
        env=dict(os.environ,TEMP=str(self.folder),TMP=str(self.folder))
        built=subprocess.run([str(CLANG),"-std=c11",optimization,"-I"+str(LAB/"dcrecomp/include"),
            str(self.folder/"test.c"),str(self.folder/"table.c"),*extra_files,"-o",str(exe)],
            capture_output=True,text=True,env=env,timeout=60)
        self.assertEqual(built.returncode,0,built.stdout+built.stderr)
        run=subprocess.run([str(exe)],capture_output=True,text=True,env=env,timeout=10)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertIn("PASS complete identity",run.stdout)
        stats['optimization']=optimization
        stats['cpu_snapshot_bytes']=int(re.search(r'CPU_SNAPSHOT_BYTES ([0-9]+)',run.stdout)[1])
        metrics = re.search(r'BENCHMARK ([0-9.]+) ([0-9]+)', run.stdout)
        if metrics:
            stats.update(benchmark_cpu_ms=float(metrics[1]),benchmark_lookups=int(metrics[2]),
                         benchmark_executable_bytes=exe.stat().st_size)
        mmu_metrics=re.search(r'BENCHMARK_MMU ([0-9.]+) ([0-9]+)',run.stdout)
        if mmu_metrics:
            stats.update(benchmark_mmu_cpu_ms=float(mmu_metrics[1]),benchmark_mmu_lookups=int(mmu_metrics[2]))
        REPORTS.append(dict(test=self.id().split(".")[-1],native=True,**stats))
        return stats

    def test_same_physical_same_32_different_body_and_unknown_are_distinguished(self):
        blobs=[words(0xe101,*([9]*15),value,0xb,9)+b"\x11"*26 for value in (0xe007,0xe009)]
        self.assertEqual(_signature(blobs[0],BASE,BASE+38,base=BASE),
                         _signature(blobs[1],BASE,BASE+38,base=BASE))
        variants=[program(blob,name,{BASE:{"end":BASE+38}}) for blob,name in zip(blobs,("pa","pb"))]
        stats=self.native(variants,r'''
    memcpy(live,data_0,sizeof data_0);
    void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8c010000u);CHECK(fn==pa_func_8C010000);fn(&c);CHECK(c.r[0]==7);
    memcpy(live,data_1,sizeof data_1);
    fn=phantom_learned_function(&c,0x8c010000u);CHECK(fn==pb_func_8C010000);fn(&c);CHECK(c.r[0]==9);
    live[50]^=255;CHECK(phantom_learned_function(&c,0x8c010000u)==pb_func_8C010000);
    live[32]=11;CHECK(!phantom_learned_function(&c,0x8c010000u));
''')
        self.assertEqual(stats["parent_guards"],2)
        self.assertEqual(stats["guarded_bytes"],76)

    def test_unreachable_fake_mid_change_does_not_make_identical_leaf_ambiguous(self):
        variants=[]
        for prefix,value in (('pa',0xe003),('pb',0xe005)):
            data=bytearray(words(*([9]*32)));data[:6]=words(0xe007,0xb,9);data[32:38]=words(value,0xb,9)
            variants.append(program(bytes(data),prefix,{BASE:{'end':BASE+38}},
                                    {BASE:[BASE+32]},guarded=True))
        self.assertEqual(variants[0]['entries'][0]['contract'],variants[1]['entries'][0]['contract'])
        self.native(variants,r'''
    memcpy(live,data_1,sizeof data_1);
    void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8c010000u);CHECK(fn);fn(&c);CHECK(c.r[0]==7);
    live[32]=11;fn=phantom_learned_function(&c,0x8c010000u);CHECK(fn);fn(&c);CHECK(c.r[0]==7);
    CHECK(!phantom_learned_function(&c,0x8c010020u));
    live[0]=9;CHECK(!phantom_learned_function(&c,0x8c010000u));
''')

    def test_two_different_complete_proofs_that_both_pass_select_one(self):
        # Same bytes, cut differently: one translation runs the whole body, the
        # other stops after the first instruction and calls the rest. Their
        # contracts differ and both complete guards pass on these bytes, as for
        # 0x8CC17874 of Sega Rally 2 (two learned blocks over the same page).
        data=words(0xe007,0x7001,0xb,9)
        variants=[program(data,'pa'),
                  program(data,'pb',{BASE:{'end':BASE+2},BASE+2:{'end':BASE+8}})]
        roots=[next(entry for entry in v['entries'] if entry['address']==BASE) for v in variants]
        self.assertNotEqual(roots[0]['contract'],roots[1]['contract'])
        self.native(variants,r'''
    memcpy(live,data_0,sizeof data_0);
    void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8c010000u);CHECK(fn==pa_func_8C010000);
    c.r[0]=0;fn(&c);CHECK(c.r[0]==8);
    live[2]=2;CHECK(!phantom_learned_function(&c,0x8c010000u));
''')

    def test_extra_mid_hint_does_not_change_the_same_entry_contract(self):
        data=words(0xe007,0x7001,0xb,9)
        variants=[program(data,'pa',guarded=True),program(data,'pb',mids={BASE:[BASE+2]},guarded=True)]
        roots=[next(entry for entry in v['entries'] if entry['address']==BASE) for v in variants]
        self.assertEqual(roots[0]['contract'],roots[1]['contract'])
        self.assertNotEqual(len(variants[0]['metadata']['owners'][0]['blocks']),len(variants[1]['metadata']['owners'][0]['blocks']))
        self.native(variants,r'''
    memcpy(live,data_0,sizeof data_0);void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8c010000u);
    CHECK(fn);fn(&c);CHECK(c.r[0]==8);
    c.r[0]=20;fn=phantom_learned_function(&c,0x8c010002u);CHECK(fn==pb_func_8C010002);fn(&c);CHECK(c.r[0]==21);
''')

    def test_conditional_arm_after_first_return_is_guarded_without_dead_gap(self):
        blobs=[]
        for value in (0xe009,0xe00b):
            data=bytearray(b"\x11"*64)
            data[:8]=words(0x8912,0xe007,0xb,9)
            data[40:46]=words(value,0xb,9);blobs.append(bytes(data))
        variants=[program(blob,name,{BASE:{"end":BASE+46}}) for blob,name in zip(blobs,("pa","pb"))]
        self.assertEqual(variants[0]["metadata"]["owners"][0]["samples"],[[BASE,8],[BASE+40,6]])
        self.native(variants,r'''
    memcpy(live,data_0,sizeof data_0);
    void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8c010000u);CHECK(fn==pa_func_8C010000);
    c.sr=0;fn(&c);CHECK(c.r[0]==7);c.sr=SR_T;fn(&c);CHECK(c.r[0]==9);
    live[20]^=255;CHECK(phantom_learned_function(&c,0x8c010000u)==pa_func_8C010000);
    memcpy(live,data_1,sizeof data_1);fn=phantom_learned_function(&c,0x8c010000u);CHECK(fn==pb_func_8C010000);
    c.sr=SR_T;fn(&c);CHECK(c.r[0]==11);
    live[40]=13;CHECK(!phantom_learned_function(&c,0x8c010000u));
''')

    def test_mid_entry_shares_parent_and_validates_reachable_back_edge(self):
        blobs=[words(0xe101,add,0x4210,0x8bfc,0xb,9)+b"\x11"*16 for add in (0x7001,0x7005)]
        variants=[program(blob,name,{BASE:{"end":BASE+12}}, {BASE:[BASE+4]})
                  for blob,name in zip(blobs,("pa","pb"))]
        registry=variants[0]['registry']
        self.assertEqual(len({registry['guards'][entry['guard']]['owner'] for entry in registry['entries']}),1)
        self.native(variants,r'''
    memcpy(live,data_0,sizeof data_0);c.r[0]=0;c.r[2]=2;
    void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8c010004u);CHECK(fn==pa_func_8C010004);fn(&c);CHECK(c.r[0]==1);
    memcpy(live,data_1,sizeof data_1);c.r[0]=0;c.r[2]=2;
    fn=phantom_learned_function(&c,0x8c010004u);CHECK(fn==pb_func_8C010004);fn(&c);CHECK(c.r[0]==5);
    c.r[0]=0;c.r[2]=2;fn=phantom_learned_function(&c,0x8c010000u);fn(&c);CHECK(c.r[0]==10);
''')

    def test_late_folded_literal_changes_identity_but_runtime_literal_does_not(self):
        blobs=[]
        for value in (3,9):
            data=bytearray(b"\x11"*164)
            data[:38]=words(0xe101,*([9]*15),0xd017,0xb,9)
            struct.pack_into("<I",data,128,value);blobs.append(bytes(data))
        variants=[program(blob,name,{BASE:{"end":BASE+38}}) for blob,name in zip(blobs,("pa","pb"))]
        self.assertEqual(variants[0]["metadata"]["owners"][0]["samples"],[[BASE,38],[BASE+128,4]])
        self.native(variants,r'''
    memcpy(live,data_0,sizeof data_0);void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8c010000u);
    CHECK(fn==pa_func_8C010000);fn(&c);CHECK(c.r[0]==3);
    memcpy(live,data_1,sizeof data_1);fn=phantom_learned_function(&c,0x8c010000u);
    CHECK(fn==pb_func_8C010000);fn(&c);CHECK(c.r[0]==9);
    live[128]=5;CHECK(!phantom_learned_function(&c,0x8c010000u));
''')
        runtime=bytearray(blobs[0])
        struct.pack_into("<I",runtime,160,BASE+128)
        variant=program(bytes(runtime),"runtime",{BASE:{"end":BASE+38}},runtime=True)
        self.assertEqual(variant["metadata"]["owners"][0]["samples"],[[BASE,38]])
        self.native([variant],r'''
    memcpy(live,data_0,sizeof data_0);uint32_t value=17;memcpy(live+128,&value,4);
    void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8c010000u);CHECK(fn==runtime_func_8C010000);fn(&c);CHECK(c.r[0]==17);
    value=23;memcpy(live+128,&value,4);CHECK(phantom_learned_function(&c,0x8c010000u)==fn);fn(&c);CHECK(c.r[0]==23);
''')

    def test_direct_native_callee_is_in_the_identity_closure(self):
        blobs=[]
        for value in (0xe007,0xe009):
            data=bytearray(b"\x11"*0x120)
            data[:8]=words(0xb07e,9,0xb,9)
            data[0x100:0x106]=words(value,0xb,9);blobs.append(bytes(data))
        functions={BASE:{"end":BASE+8},BASE+0x100:{"end":BASE+0x106}}
        variants=[program(blob,name,functions) for blob,name in zip(blobs,("pa","pb"))]
        self.assertEqual(variants[0]["registry"]["guards"]["pa:8C010000"]["dependencies"],["pa:8C010100"])
        self.native(variants,r'''
    memcpy(live,data_0,sizeof data_0);void(*fn)(SH4CPU*)=phantom_learned_function(&c,0x8c010000u);
    CHECK(fn==pa_func_8C010000);fn(&c);CHECK(c.r[0]==7);
    memcpy(live,data_1,sizeof data_1);fn=phantom_learned_function(&c,0x8c010000u);
    CHECK(fn==pb_func_8C010000);fn(&c);CHECK(c.r[0]==9);
    live[0x100]=11;CHECK(!phantom_learned_function(&c,0x8c010000u));
''')

    def test_recursive_native_components_are_checked_once_without_recursion(self):
        data=bytearray(b"\x11"*0x120)
        data[:8]=words(0xb07e,9,0xb,9)
        # BSR from +0x100 to root: (-0x104)/2 = -130, encoded 0xF7E.
        data[0x100:0x108]=words(0xbf7e,9,0xb,9)
        variant=program(bytes(data),"cycle",{BASE:{"end":BASE+8},BASE+0x100:{"end":BASE+0x108}})
        stats=self.native([variant],r'''
    memcpy(live,data_0,sizeof data_0);uint64_t before=phantom_identity_compared_bytes();
    CHECK(phantom_learned_function(&c,0x8c010000u)==cycle_func_8C010000);
    CHECK(phantom_identity_compared_bytes()-before==16);
    live[0x104]=9;CHECK(!phantom_learned_function(&c,0x8c010000u));
''')
        self.assertEqual(stats["components"],1)

    def test_three_and_four_item_legacy_entries_keep_their_contract(self):
        entries=[(BASE,"legacy_three",b"abcd"),(BASE+16,"legacy_four",b"efgh",b"\xff\xff\0\0")]
        self.native([],r'''
    memcpy(live,"abcd",4);memcpy(live+16,"efQQ",4);
    CHECK(phantom_learned_function(&c,0x8c010000u)==legacy_three);
    CHECK(phantom_learned_function(&c,0x8c010010u)==legacy_four);
    uint64_t key=123;CHECK(!phantom_learned_rejection_identity(&c,0x8c010010u,&key));CHECK(key==123);
    live[18]^=255;CHECK(phantom_learned_function(&c,0x8c010010u)==legacy_four);
    live[16]^=255;CHECK(!phantom_learned_function(&c,0x8c010010u));
    c.ram_size=0x10003;CHECK(!phantom_learned_function(&c,0x8c010000u));
''',extra_entries=entries,extra_sources="void legacy_three(SH4CPU*c){(void)c;} void legacy_four(SH4CPU*c){(void)c;}",include_mmu=False)

    def test_recorder_identity_covers_only_complete_candidate_samples(self):
        blobs=[words(0xe101,*([9]*15),value,0xb,9)+b"\x11"*64 for value in (0xe007,0xe009)]
        variants=[program(blob,name,{BASE:{"end":BASE+38}}) for blob,name in zip(blobs,("pa","pb"))]
        self.native(variants,r'''
    memcpy(live,data_0,sizeof data_0);uint64_t first=0,second=0,again=0;
    c.pc=0x01c40000u;
    CHECK(phantom_learned_rejection_identity(&c,0x8c010000u,&first));
    live[80]^=255;c.r[15]=0x8c010050u;
    CHECK(phantom_learned_rejection_identity(&c,0x8c010000u,&again));CHECK(first==again);
    live[32]=11;
    CHECK(!phantom_learned_function(&c,0x8c010000u));
    CHECK(phantom_learned_rejection_identity(&c,0x8c010000u,&second));CHECK(first!=second);
    CHECK(c.pc==0x01c40000u);
    CHECK(!phantom_learned_rejection_identity(&c,0x8c010040u,&again));
    CHECK(!phantom_learned_rejection_identity(&c,0x0c010000u,&again));
    c.ram_size=0x10020;CHECK(!phantom_learned_rejection_identity(&c,0x8c010000u,&again));
''')

    def test_removed_owner_cannot_survive_through_a_cached_dependency(self):
        data=bytearray(b"\x11"*0x120);data[:8]=words(0xb07e,9,0xb,9)
        data[0x100:0x106]=words(0xe007,0xb,9)
        variant=program(bytes(data),"pa",{BASE:{"end":BASE+8},BASE+0x100:{"end":BASE+0x106}})
        variant["entries"]=[entry for entry in variant["entries"] if entry["address"]==BASE]
        stats=self.native([variant],r'''
    memcpy(live,data_0,sizeof data_0);CHECK(!phantom_learned_function(&c,0x8c010000u));
    uint64_t key=1;CHECK(!phantom_learned_rejection_identity(&c,0x8c010000u,&key));
''')
        self.assertEqual(stats["parent_guards"],1)

    def test_large_parent_selection_cost_is_measured_without_success_cache(self):
        data=words(0xe101,*([9]*49998),0xb,9)
        mids=list(range(BASE+2,BASE+len(data)-4,50))
        variant=program(data,"large",{BASE:{"end":BASE+len(data)}},{BASE:mids})
        # These markers are never executed. This benchmark measures the actual
        # selector/table, avoiding compilation of a huge synthetic guest body.
        variant["sources"]=["\n".join("void "+entry["name"]+"(SH4CPU*c){(void)c;}" for entry in variant["entries"])]
        stats=self.native([variant],r'''
    memcpy(live,data_0,sizeof data_0);uint64_t before=phantom_identity_compared_bytes();
    clock_t start=clock();uint64_t expected=0;
    for(unsigned i=0;i<10000;i++) {
        uint32_t address=i%2001u?0x8c010002u+50u*((i%2001u)-1u):0x8c010000u;
        expected+=100002u-(address-0x8c010000u);
        CHECK(phantom_learned_function(&c,address));
    }
    CHECK(phantom_identity_compared_bytes()-before==expected);
    printf("BENCHMARK %.3f 10000\n",1000.0*(double)(clock()-start)/CLOCKS_PER_SEC);
    c.mmucr=1;c.pteh=3;c.utlb_addr[0]=0x00100103u;c.utlb_data1[0]=0x0c0000d0u;
    before=phantom_identity_compared_bytes();start=clock();
    for(unsigned i=0;i<10000;i++) {
        uint32_t address=i%2001u?0x8c010002u+50u*((i%2001u)-1u):0x8c010000u;
        c.pc=0x00110000u+address-0x8c010000u;
        CHECK(phantom_learned_function(&c,address));
    }
    CHECK(phantom_identity_compared_bytes()-before==expected);
    printf("BENCHMARK_MMU %.3f 10000\n",1000.0*(double)(clock()-start)/CLOCKS_PER_SEC);
''')
        self.assertEqual(stats["entries"],2001)

    def test_complete_boot_identity_uses_translated_and_live_keys(self):
        data=b'\x11'*0x100+words(0xe101,*([9]*15),0xe007,0xb,9)+b'\x11'*26
        original=program(data,'boot',{BASE+0x100:{'end':BASE+0x126}},guarded=True)
        self.native([],r'''
    memcpy(live,data_0,sizeof data_0);
    uint64_t before=0,after=0;CHECK(phantom_original_rejection_identity(&c,0x8c010100u,&before));
    CHECK(phantom_original_matches(&c,0x8c010100u,0x8c010100u));
    live[0x120]=9;CHECK(!phantom_original_matches(&c,0x8c010100u,0x8c010100u));
    CHECK(phantom_original_rejection_identity(&c,0x8c010100u,&after));CHECK(before!=after);
    memcpy(c.ram+0x4000,data_0+0x100,64);c.pc=0xac004000u;
    CHECK(phantom_original_matches(&c,0x8c010100u,0x8c004000u));
    CHECK(phantom_original_rejection_identity(&c,0x8c004000u,&before));
    c.ram[0x4030]^=255;CHECK(phantom_original_rejection_identity(&c,0x8c004000u,&after));CHECK(before==after);
    c.ram[0x4020]=9;CHECK(!phantom_original_matches(&c,0x8c010100u,0x8c004000u));
    CHECK(phantom_original_rejection_identity(&c,0x8c004000u,&after));CHECK(before!=after);
    CHECK(!phantom_original_rejection_identity(&c,0x8c003f00u,&after));
''',original=original)

    def test_complete_guards_follow_disjoint_mmu_pages_without_mutating_cpu(self):
        data=words(0xe101,*([9]*518),0xe007,0xb,9)
        variant=program(data,'learned',{BASE:{'end':BASE+len(data)}},guarded=True)
        original=program(data,'boot',{BASE:{'end':BASE+len(data)}},guarded=True)
        self.native([variant],r'''
    memcpy(live,data_0,1024);memcpy(c.ram+0x90000,data_0+1024,sizeof data_0-1024);
    c.pc=0x01c40000u;c.mmucr=1u|(12u<<10);c.pteh=3;c.tea=0x111;c.expevt=0x222;
    c.utlb_addr[0]=0x01c40103u;c.utlb_data1[0]=0x0c010040u;
    c.utlb_addr[1]=0x01c40503u;c.utlb_data1[1]=0x0c090040u;
    uint32_t saved_mmucr=c.mmucr;
    CHECK(phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    CHECK(phantom_learned_function(&c,0x8c010000u)==learned_func_8C010000);
    uint64_t before=0,after=0;CHECK(phantom_learned_rejection_identity(&c,0x8c010000u,&before));
    uint64_t boot_before=0,boot_after=0;CHECK(phantom_original_rejection_identity(&c,0x8c010000u,&boot_before));
    live[1040]^=255;CHECK(phantom_learned_rejection_identity(&c,0x8c010000u,&after));CHECK(after==before);
    c.ram[0x90000+16]^=255;
    CHECK(!phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    CHECK(!phantom_learned_function(&c,0x8c010000u));
    CHECK(phantom_learned_rejection_identity(&c,0x8c010000u,&after));CHECK(after!=before);
    CHECK(phantom_original_rejection_identity(&c,0x8c010000u,&boot_after));CHECK(boot_after!=boot_before);
    CHECK(c.mmucr==saved_mmucr&&c.pteh==3&&c.tea==0x111&&c.expevt==0x222&&c.pc==0x01c40000u);
    c.utlb_addr[1]&=~0x100u;CHECK(!phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    CHECK(c.mmucr==saved_mmucr);
''',original=original)

    def test_page_absent_from_tlb_is_checked_through_the_page_table_walker(self):
        # A Windows CE code page can be present in the OS page table but not
        # yet in the TLB. The weak walker is the only way to know its bytes;
        # without it, or when it names other bytes, the guard still refuses.
        data=words(0xe101,*([9]*518),0xe007,0xb,9)
        variant=program(data,'learned',{BASE:{'end':BASE+len(data)}},guarded=True)
        original=program(data,'boot',{BASE:{'end':BASE+len(data)}},guarded=True)
        walker=r"""
static uint32_t walk_physical;static unsigned walk_calls;
static int walk(SH4CPU*c,uint32_t a,uint32_t*p){
    (void)c;walk_calls++;
    if(!walk_physical||(a&~1023u)!=0x01c40400u)return 0;
    *p=walk_physical|(a&1023u);return 1;
}
int (*sh4_mmu_walk_hook)(SH4CPU*,uint32_t,uint32_t*);
"""
        self.native([variant],r"""
    memcpy(live,data_0,1024);memcpy(c.ram+0x90000,data_0+1024,sizeof data_0-1024);
    c.pc=0x01c40000u;c.mmucr=1u|(12u<<10);c.pteh=3;c.tea=0x111;c.expevt=0x222;
    c.utlb_addr[0]=0x01c40103u;c.utlb_data1[0]=0x0c010040u; /* second page absent from the TLB */
    uint32_t saved_mmucr=c.mmucr;
    CHECK(!phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    CHECK(!phantom_learned_function(&c,0x8c010000u));
    sh4_mmu_walk_hook=walk;
    CHECK(!phantom_learned_function(&c,0x8c010000u));CHECK(walk_calls);
    walk_physical=0x0c090000u;
    CHECK(phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    CHECK(phantom_learned_function(&c,0x8c010000u)==learned_func_8C010000);
    c.ram[0x90000+16]^=255; /* the page table names different code */
    CHECK(!phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    CHECK(!phantom_learned_function(&c,0x8c010000u));
    CHECK(c.mmucr==saved_mmucr&&c.pteh==3&&c.tea==0x111&&c.expevt==0x222&&c.pc==0x01c40000u);
    CHECK(!c.utlb_addr[1]&&!c.utlb_data1[1]);
""",original=original,extra_sources=walker)

    def test_gates_revalidate_changed_boot_callee_at_the_actual_call(self):
        data=bytearray(b'\x11'*0x120);data[:8]=words(0xb07e,9,0xb,9)
        data[0x100:0x106]=words(0xe007,0xb,9)
        original=program(bytes(data),'boot',{BASE:{'end':BASE+8},BASE+0x100:{'end':BASE+0x106}},guarded=True,relocatable=True)
        data[0x100:0x106]=words(0xe009,0xb,9)
        learned=program(bytes(data),'learned',{BASE+0x100:{'end':BASE+0x106}},guarded=True,relocatable=True)
        self.assertEqual(original['registry']['guards']['boot:8C010000']['dependencies'],[])
        self.native([learned],r'''
    memcpy(live,data_1,sizeof data_1);
    CHECK(phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    /* A callee changes AFTER the caller has been selected. */
    memcpy(live+0x100,data_0+0x100,6);boot_func_8C010000(&c);CHECK(c.r[0]==9);
    CHECK(!unresolved_calls);
    live[0x100]=11;c.r[0]=123;boot_func_8C010000(&c);
    CHECK(c.r[0]==123&&replaced_calls==1&&unresolved_calls==1);
''',original=original,extra_sources=self.dispatcher(original),optimization='-O0')

    def test_huge_mid_entry_tail_gate_preserves_impl_abi_at_O0(self):
        data=bytearray(b'\x11'*0x120)
        data[:8]=words(9,0xa07d,9,9) # BRA from +2 to +0x100.
        data[0x100:0x106]=words(0xe007,0xb,9)
        original=program(bytes(data),'boot',{BASE:{'end':BASE+8},BASE+0x100:{'end':BASE+0x106}},
            {BASE:[BASE+2]},guarded=True,heavy=True,relocatable=True)
        self.assertTrue(any('__attribute__((musttail)) return phantom_tail(cpu);' in s for s in original['sources']))
        self.assertTrue(any('static void boot_impl_8C010000(SH4CPU *cpu)' in s for s in original['sources']))
        self.native([],r'''
    memcpy(live,data_0,sizeof data_0);boot_func_8C010002(&c);CHECK(c.r[0]==7);
    CHECK(!unresolved_calls);
''',original=original,extra_sources=self.dispatcher(original),optimization='-O0')

    def test_scoped_setjmp_gate_keeps_the_emitted_resume_point(self):
        data=bytearray(b'\x11'*0x120);data[:10]=words(0xb07e,9,0xe207,0xb,9)
        data[0x100:0x10a]=words(0x24f2,0x002a,0x1401,0xb,0xe000)
        original=program(bytes(data),'boot',{BASE:{'end':BASE+10},BASE+0x100:{'end':BASE+0x10a}},
            guarded=True,heavy=True,relocatable=True,setjmp=True)
        self.assertIn('phantom_setjmp_slot_scoped(cpu, phantom_scope)','\n'.join(original['sources']))
        self.assertNotRegex('\n'.join(original['sources']),r'\bboot_func_[0-9A-F]{8}\(cpu\)')
        self.native([],r'''
    memcpy(live,data_0,sizeof data_0);c.r[4]=0x8c020000u;c.r[15]=0x8c0f0000u;
    boot_func_8C010000(&c);CHECK(c.r[0]==0&&c.r[2]==7);
    CHECK(scope_begun==1&&scope_ended==1&&ctx_saved==1&&slot_requested==1);
    CHECK(sh4_read32(&c,0x8c020000u)==0x8c0f0000u);
    CHECK(sh4_read32(&c,0x8c020004u)==0x8c010004u);
''',original=original,extra_sources=r'''
static unsigned scope_begun,scope_ended,ctx_saved,slot_requested;
uint64_t phantom_resume_scope_begin(void){return ++scope_begun;}
void phantom_resume_scope_end(uint64_t scope){if(scope!=1)abort();scope_ended++;}
void *phantom_setjmp_slot_scoped(SH4CPU*c,uint64_t scope){(void)c;if(scope!=1)abort();slot_requested++;return &slot_requested;}
int phantom_ctx_save(void*slot){if(slot!=&slot_requested)abort();ctx_saved++;return 0;}
'''+self.dispatcher(original),optimization='-O0')

    def test_gate_at_boundary_bsr_zero_keeps_one_rte_continuation(self):
        data=words(0xb000,9,0x002b,0xe007)
        original=program(data,'boot',{BASE:{'end':BASE+2},BASE+4:{'end':BASE+8}},
            guarded=True,heavy=True,relocatable=True)
        self.native([],r'''
    memcpy(live,data_0,sizeof data_0);c.spc=0x8c123456u;c.ssr=0x42u;
    boot_func_8C010000(&c);CHECK(c.r[0]==7&&c.pc==c.spc&&c.sr==c.ssr);
    CHECK(!unresolved_calls&&rte_completions==1);
''',original=original,extra_sources=self.dispatcher(original),optimization='-O0')

    def test_long_terminal_branch_chain_has_bounded_stack_and_restores_outer_reloc(self):
        data=bytearray(b'\x11'*0x120)
        data[:12]=words(0x4110,0x8901,0xa07c,9,0xb,9)
        data[0x100:0x10c]=words(0x4110,0x8901,0xaf7c,9,0xb,9)
        original=program(bytes(data),'boot',{BASE:{'end':BASE+12},BASE+0x100:{'end':BASE+0x10c}},
            guarded=True,relocatable=True)
        for optimization in ('-O0','-O2'):
            with self.subTest(optimization=optimization):
                self.native([],r'''
    memcpy(live,data_0,sizeof data_0);c.pc=0x8c010000u;c.pr=0x8c020000u;c.r[15]=0x8c0f0000u;c.r[1]=50000;
    sh4_reloc=0x55;sh4_call_indirect(&c);
    CHECK(c.r[1]==0&&c.pr==0x8c020000u&&c.r[15]==0x8c0f0000u&&sh4_reloc==0x55);
    CHECK(observed_stack_max-observed_stack_min<8192);
    CHECK(!unresolved_calls);
''',original=original,extra_sources=self.dispatcher(original),optimization=optimization)


    def test_bootstrap_copy_relocation_uses_mmu_virtual_origin(self):
        data=b'\x11'*0x100+words(0xc700,0xb,9)
        original=program(data,'boot',{BASE+0x100:{'end':BASE+0x106}},guarded=True,relocatable=True)
        for optimization in ('-O0','-O2'):
            with self.subTest(optimization=optimization):
                self.native([],r'''
    memcpy(c.ram+0x4000,data_0+0x100,6);
    c.mmucr=1;c.pteh=7;c.utlb_addr[0]=0x00100107u;c.utlb_data1[0]=0x0c004050u;
    c.pc=0x00100000u;c.pr=0x00100200u;sh4_reloc=0x55;sh4_call_indirect(&c);
    uint32_t normal=c.r[0],outer=sh4_reloc;
    c.pc=0x00100000u;sh4_reloc=0x55;
    void(*fn)(SH4CPU*)=phantom_checked_native_tail(&c);fn(&c);
    CHECK(normal==0x00100004u&&c.r[0]==0x00100004u&&sh4_reloc==0x740eff00u&&outer==0x55);
    CHECK(!replaced_calls&&!unresolved_calls);
''',original=original,extra_sources=self.dispatcher(original),optimization=optimization)

    def test_learned_replacement_resets_rejected_boot_copy_relocation(self):
        global BASE
        data=b'\x11'*0x100+words(0xe007,0xb,9)
        original=program(data,'boot',{BASE+0x100:{'end':BASE+0x106}},guarded=True,relocatable=True)
        original_base=BASE
        try:
            BASE=0x8c004000
            learned=program(words(0xc700,0xb,9),'learned',guarded=True,relocatable=True)
        finally:BASE=original_base
        for optimization in ('-O0','-O2'):
            with self.subTest(optimization=optimization):
                self.native([learned],r'''
    memcpy(live,data_1,sizeof data_1);memcpy(c.ram+0x4000,data_0,sizeof data_0);
    c.pc=0x8c004000u;c.pr=0x8c020000u;sh4_reloc=0x55;sh4_call_indirect(&c);
    uint32_t normal=c.r[0],outer=sh4_reloc;
    c.pc=0x8c004000u;sh4_reloc=0x55;
    void(*fn)(SH4CPU*)=phantom_checked_native_tail(&c);fn(&c);
    CHECK(normal==0x8c004004u&&c.r[0]==0x8c004004u&&sh4_reloc==0&&outer==0x55);
    CHECK(!replaced_calls&&!unresolved_calls);
''',original=original,extra_sources=self.dispatcher(original),optimization=optimization)


class SharedGuardSize(unittest.TestCase):
    def setUp(self):
        temporary=ROOT/"work/dreamcast-guard-tests";temporary.mkdir(exist_ok=True)
        self.temporary=tempfile.TemporaryDirectory(prefix="metadata-guard-",dir=temporary)
        self.folder=Path(self.temporary.name);self.addCleanup(cleanup_temporary,self.temporary)

    def test_importlib_can_load_recompiler_from_an_unrelated_directory(self):
        source=TOOLS/'static_recompile.py'
        code=('import importlib.util,sys;spec=importlib.util.spec_from_file_location("isolated_recompiler",'+
              repr(str(source))+');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);'+
              'print(sys.modules["emission_identity"].__file__)')
        env=dict(os.environ,TEMP=str(self.folder),TMP=str(self.folder),PYTHONPATH='')
        result=subprocess.run([sys.executable,'-I','-B','-c',code],cwd=self.folder,env=env,
                              capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(Path(result.stdout.strip()).resolve(),(TOOLS/'emission_identity.py').resolve())

    def test_orphaned_sidecar_is_ignored_when_stage_is_reused(self):
        game=self.folder/"src/game";game.mkdir(parents=True)
        (game/"guards-123456abcdef.json").write_text("corrupt orphan",encoding="utf-8")
        stats=identity.write_table(self.folder,[])
        self.assertEqual(stats["parent_guards"],0)
        self.assertNotIn("123456abcdef",(game/"learned_table.c").read_text(encoding="utf-8"))

    def test_real_layout_cli_exports_sidecar_and_learning_imports_its_sibling(self):
        lab=self.folder/"lab";tools=lab/"dcrecomp/tools";tools.mkdir(parents=True)
        for name in ("static_recompile.py","emission_identity.py","sh4_disasm.py"):
            (tools/name).write_bytes((TOOLS/name).read_bytes())
        for name in ("apprentissage.py","replaced_boot.py","wince_loaded_modules.py"):
            (lab/name).write_bytes((HERE/name).read_bytes())
        binary=self.folder/"synthetic.bin"
        data=bytearray(b'\x11'*0x120);data[:8]=words(0xb07e,9,0xb,9);data[0x100:0x106]=words(0xe007,0xb,9)
        binary.write_bytes(data)
        entries=self.folder/"entries.txt";entries.write_text(f"0x{BASE:08x}\n0x{BASE+0x100:08x}\n",encoding="ascii")
        env=dict(os.environ,TEMP=str(self.folder),TMP=str(self.folder),PYTHONPATH="")
        command=[sys.executable,"-B",str(tools/"static_recompile.py"),str(binary),
            str(self.folder/"out/src/game"),str(self.folder/"out/include/game"),
            "--base",hex(BASE),"--entries",str(entries),"--relocatable","--guarded-native-calls"]
        result=subprocess.run(command,cwd=self.folder,env=env,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        metadata=json.loads((self.folder/"out/src/game"/identity.FILENAME).read_text(encoding="utf-8"))
        registry=identity.registry_from_metadata(metadata,binary.read_bytes(),"L123456abcdef")
        self.assertTrue(registry["entries"])
        self.assertTrue(all(owner['gate_policy']==identity.GATE_POLICY for owner in metadata['owners']))
        output='\n'.join(path.read_text(encoding='utf-8') for path in (self.folder/'out/src/game').glob('game_code_*.c'))
        self.assertNotRegex(output,r'\bfunc_[0-9A-F]{8}\(cpu\)')
        code="import sys;from pathlib import Path;sys.path.insert(0,"+repr(str(lab))+");import apprentissage,emission_identity,replaced_boot;"+\
            "replaced_boot.write_boot_signatures(Path("+repr(str(self.folder/'out'))+"),Path("+repr(str(binary))+").read_bytes());print(emission_identity.__file__)"
        imported=subprocess.run([sys.executable,"-I","-B","-c",code],cwd=self.folder,env=env,capture_output=True,text=True,timeout=10)
        self.assertEqual(imported.returncode,0,imported.stdout+imported.stderr)
        self.assertEqual(Path(imported.stdout.strip()).resolve(),(tools/"emission_identity.py").resolve())
        calls=[]
        def recompile(binary_path,source,include,base,hints):
            calls.append(binary_path)
            command=[sys.executable,'-B',str(tools/'static_recompile.py'),str(binary_path),str(source),str(include),
                '--base',hex(base),'--entries',str(hints),'--guarded-native-calls','--relocatable']
            result=subprocess.run(command,cwd=self.folder,env=env,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        block=dict(file='bloc-123456abcdef.bin',data=bytes(data),base=BASE,targets=[BASE,BASE+0x100])
        work=self.folder/'learning';stage=self.folder/'stage'
        rows=learning.translate_block(block,work,recompile,stage,'synthetic-v2')
        self.assertTrue(rows);self.assertTrue(all(isinstance(row,dict) for row in rows))
        stats=learning.write_learned_table(stage,rows)
        self.assertFalse(stats['unproven_native_callees'])
        self.assertEqual(learning.translate_block(block,work,recompile,stage,'synthetic-v2'),rows)
        self.assertEqual(len(calls),1)
        marker=work/'blocs/123456abcdef/cibles.txt'
        marker.write_text(marker.read_text(encoding='ascii').replace(identity.FORMAT,'obsolete-v1'),encoding='ascii')
        self.assertEqual(learning.translate_block(block,work,recompile,stage,'synthetic-v2'),rows)
        self.assertEqual(len(calls),2)
        emptied=learning.write_learned_table(stage,[])
        self.assertEqual(emptied['parent_guards'],0)

    def test_large_parent_does_not_duplicate_bytes_for_thousands_of_entries(self):
        data=words(0xe101,*([9]*49998),0xb,9)
        mids=list(range(BASE+2,BASE+len(data)-4,50))
        variant=program(data,"large",{BASE:{"end":BASE+len(data)}},{BASE:mids})
        table,stats=identity.table_source(variant["entries"],variant["registry"])
        self.assertEqual(stats["parent_guards"],1)
        self.assertEqual(stats["components"],len(variant['entries']))
        self.assertEqual(stats["guarded_bytes"],len(data))
        self.assertLessEqual(stats["unique_blob_bytes"],len(data))
        self.assertGreater(stats["entries"],1900)
        self.assertLess(stats["native_table_source_bytes"],len(data)*8+stats["entries"]*100)
        REPORTS.append(dict(test=self.id().split(".")[-1],native=False,**stats))

    def test_metadata_and_cfg_size_scale_linearly_with_body_and_mid_count(self):
        rows=[]
        for count in (25000,50000):
            data=words(0xe101,*([9]*(count-2)),0xb,9)
            mids=list(range(BASE+2,BASE+len(data)-4,50));started=time.perf_counter()
            variant=program(data,'large',{BASE:{'end':BASE+len(data)}},{BASE:mids})
            table,stats=identity.table_source(variant['entries'],variant['registry'])
            metadata_bytes=len(json.dumps(variant['metadata'],separators=(',',':')).encode())
            instructions=sum(len(owner['instructions']) for owner in variant['metadata']['owners'])
            # The RTS delay word is read by its branch node, not a second
            # independently reached instruction node in this straight line.
            self.assertEqual(instructions,len(data)//2-1)
            self.assertEqual(stats['guarded_bytes'],len(data))
            self.assertLessEqual(stats['block_guards'],len(mids)+2)
            rows.append(dict(bytes=len(data),mids=len(mids),metadata_bytes=metadata_bytes,
                seconds=round(time.perf_counter()-started,3),**stats))
        self.assertLess(rows[1]['metadata_bytes'],rows[0]['metadata_bytes']*2.15)
        self.assertLess(rows[1]['native_table_source_bytes'],rows[0]['native_table_source_bytes']*2.15)
        REPORTS.append(dict(test=self.id().split('.')[-1],native=False,scaling=rows))


if __name__=="__main__":
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]))
    (ROOT/"work/dreamcast-guard-results.json").write_text(json.dumps(dict(passed=result.wasSuccessful(),
        tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),rows=REPORTS,
        game_started=False,game_compiled=False,live_engine_modified=False),indent=2),encoding="utf-8")
    raise SystemExit(0 if result.wasSuccessful() else 1)
