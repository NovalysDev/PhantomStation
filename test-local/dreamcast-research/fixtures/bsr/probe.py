"""Synthetic generated-source/native proof, never a game or game build.

Runs both source writers at O0/O1/O2 with local, return-boundary,
delay-boundary and independently callable delay-slot layouts. The generated
RTE performs its actual CPU PC/SR assignment and returns normally in C;
completion hooks observe only and never jump, unwind or transfer control.
"""
from pathlib import Path
import contextlib,importlib.util,io,json,os,shutil,struct,subprocess,sys,tempfile
HERE=Path(__file__).resolve().parent
LAB=Path(os.environ['PHANTOM_DC_LAB'])
CLANG=Path(os.environ['PHANTOM_DC_CLANG'])
SOURCES={'new':Path(os.environ.get('PHANTOM_DC_RECOMPILER_SOURCE',LAB/'dcrecomp/tools/static_recompile.py'))}
HEADER=r'''#ifndef SYNTHETIC_SH4_HEADER
#define SYNTHETIC_SH4_HEADER
#include <stdint.h>
typedef struct {uint32_t r[16],pr,pc,sr,spc,ssr;} SH4CPU;
#define SR_T 1u
static unsigned rte_count,restore_count;
static uint32_t last_old_sr;
static void sh4_sr_restored(SH4CPU *cpu,uint32_t old_sr) {
    ++restore_count;last_old_sr=old_sr;
    if(cpu->sr!=cpu->ssr)__builtin_trap();
}
static void sh4_rte_completed(SH4CPU *cpu) {
    if(cpu->pc!=cpu->spc || cpu->sr!=cpu->ssr)__builtin_trap();
    ++rte_count;
}
static void sh4_rts_completed(SH4CPU *cpu){(void)cpu;}
#endif
'''

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    m.RUNTIME_LITERALS=True;m.SETJMP_SITES=True;m.IRQ_ON_SR=True
    return m

def compiler(m,base,layout,slot):
    # Read PR after the BSR, increment an observable body counter, clear PR,
    # and RTE to an unrelated saved PC. That RTE is not a synthetic handoff.
    words=[0xb000,slot,0x052a,0x7601,0xe000,0x402a,0x002b,0x7701]
    c=m.SH4Recompiler(struct.pack('<8H',*words),base)
    if layout=='return-boundary':
        c.functions={base:{'end':base+4},base+4:{'end':base+16}}
    elif layout=='delay-boundary':
        c.functions={base:{'end':base+2},base+2:{'end':base+16}}
    else:
        c.functions={base:{'end':base+16}}
    c.entry_hints={base+4}
    if layout=='delay-entry':c.entry_hints.add(base+2)
    c._register_boundary_continuations();c._resolve_mid_entries()
    return c

def write_case(m,c,folder,writer):
    folder.mkdir()
    m.STABLE_FILES=writer=='stable'
    with contextlib.redirect_stdout(io.StringIO()):c.recompile_all(str(folder))
    return '\n'.join(p.read_text(encoding='utf-8') for p in sorted(folder.glob('game_code*.c')))

rows=[]
with tempfile.TemporaryDirectory(prefix='bsr-pc-acquire-synthetic-') as temp:
    root=Path(temp);inc=root/'include';(inc/'recompiler').mkdir(parents=True);(inc/'game').mkdir()
    (inc/'recompiler/sh4_cpu.h').write_text(HEADER,encoding='utf-8')
    (inc/'game/game_functions.h').write_text('',encoding='utf-8')
    emitted={}
    for version,path in SOURCES.items():
        m=load('probe_bsr_'+version,path)
        for writer in ('legacy','stable'):
            cases=[];bodies=[];decls=[]
            for layout in ('local','return-boundary','delay-boundary','delay-entry'):
                for mode,slot in [('add',0x7401),('save-link',0x042a),('override-link',0x482a)]:
                    base=0x8c200000+len(cases)*0x100
                    c=compiler(m,base,layout,slot)
                    text=write_case(m,c,root/f'{version}-{writer}-{len(cases)}',writer)
                    emitted[version,writer,layout,mode]=text
                    bodies.append(text)
                    for address in sorted(set(c.functions)|c.mid_entry_addrs):
                        decls.append(f'void func_{address:08X}(SH4CPU *cpu);')
                    cases.append({'base':base,'layout':layout,'mode':mode})
            calls=[]
            for index,case in enumerate(cases):
                base=case['base'];mode=case['mode'];old=version=='old'
                count=2 if old else 1
                link=0x12345678 if mode=='override-link' else base+4
                r4=base+4 if mode=='save-link' else (1 if mode=='add' else 0)
                calls.append(f'''{{ SH4CPU cpu={{0}}; cpu.spc=0x8C400000;cpu.ssr=0x400000F0;cpu.sr=0x40000000;
                    cpu.pr=0x99887766;cpu.r[8]=0x12345678;rte_count=restore_count=0;last_old_sr=0;
                    func_{base:08X}(&cpu);
                    if(cpu.r[4]!={r4}u || cpu.r[5]!={(0 if old else link)}u || cpu.r[6]!={count}u || cpu.r[7]!={count}u ||
                       cpu.pr || cpu.pc!=cpu.spc || cpu.sr!=cpu.ssr || rte_count!={count}u || restore_count!={count}u)
                       {{printf("failed case{index} r4=%08X r5=%08X body=%u delayrte=%u pc=%08X pr=%08X rte=%u restores=%u\\n",
                         cpu.r[4],cpu.r[5],cpu.r[6],cpu.r[7],cpu.pc,cpu.pr,rte_count,restore_count);return {index+1};}}
                    ++passed; }}''')
                # Entering the slot independently must execute it once, with
                # the caller's PR and without taking the preceding BSR.
                if case['layout'] in ('delay-entry','delay-boundary'):
                    slot_r4=0x99887766 if mode=='save-link' else (1 if mode=='add' else 0)
                    slot_link=0x12345678 if mode=='override-link' else 0x99887766
                    calls.append(f'''{{SH4CPU cpu={{0}};cpu.spc=0x8C400000;cpu.ssr=0x400000F0;cpu.sr=0x40000000;
                        cpu.pr=0x99887766;cpu.r[8]=0x12345678;rte_count=restore_count=0;
                        func_{base+2:08X}(&cpu);
                        if(cpu.r[4]!={slot_r4}u || cpu.r[5]!={slot_link}u || cpu.r[6]!=1 || cpu.r[7]!=1 ||
                           cpu.pc!=cpu.spc || cpu.sr!=cpu.ssr || rte_count!=1 || restore_count!=1)return {index+40};
                        ++passed;}}''')
            source=root/f'{version}-{writer}.c'
            source.write_text('#include <stdio.h>\n#include "recompiler/sh4_cpu.h"\n'+
                '\n'.join(decls)+'\n'+'\n'.join(bodies)+'\nint main(void){unsigned passed=0;\n'+
                '\n'.join(calls)+'\nprintf("{\\\"passed_cases\\\":%u}\\n",passed);return 0;}\n',encoding='utf-8')
            for level in ('O0','O1','O2'):
                exe=root/f'{version}-{writer}-{level}.exe'
                built=subprocess.run([str(CLANG),'-std=gnu11','-'+level,'-Werror=implicit-function-declaration',
                    '-I'+str(inc),str(source),'-o',str(exe)],capture_output=True,text=True,timeout=30)
                if built.returncode:raise AssertionError(built.stderr)
                run=subprocess.run([str(exe)],capture_output=True,text=True,timeout=5)
                if run.returncode:raise AssertionError(f'{version}/{writer}/{level}: '+run.stdout+run.stderr)
                observed=json.loads(run.stdout)
                assert observed['passed_cases']==18
                rows.append({'version':version,'writer':writer,'level':level,**observed})
    unchanged=[]
report={'passed':True,'game_started':False,'native_game_build_started':False,'live_modified':False,
    'rows':rows,'native_cases':sum(row['passed_cases'] for row in rows),
    'old_behavior':None,
    'new_behavior':'Every BSR+0 continuation/RTE executes once; PR and both delay slots retain their actual values and effects.',
    'other_instructions':unchanged,'rte_control_flow':'Generated CPU PC=SPC/SR=SSR followed by ordinary C return; observer hooks never transfer control.',
    'limits':'Synthetic SH4 programs and mocked CPU completion/bank observers; no game compatibility claim, no IRQ/fiber scheduler qualification.'}
Path(os.environ['PHANTOM_DC_BSR_REPORT']).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(report,ensure_ascii=False,indent=2))
