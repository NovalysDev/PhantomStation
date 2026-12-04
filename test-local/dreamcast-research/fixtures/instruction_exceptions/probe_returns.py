"""Actual emitted RTS/RTE, including an event in the RTE delay slot."""
from pathlib import Path
import importlib.util,json,os,struct,subprocess
WORK=Path(__file__).resolve().parent
LAB=Path(os.environ['PHANTOM_DC_LAB'])
LIVE=LAB.parents[1]
OUT=Path(os.environ['PHANTOM_DC_INSTRUCTION_BUILD']);ROOT=LAB
spec=importlib.util.spec_from_file_location('instruction_return_compiler',ROOT/'dcrecomp/tools/static_recompile.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
m.IRQ_ON_SR=True
def translated(base,words):
    c=m.SH4Recompiler(struct.pack('<'+'H'*len(words),*words),base)
    return c.recompile_function(base,{'end':base+2*len(words)})
service=translated(0x8c001200,[0x6043,0x305c,0x000b,0x0009])
assert 'sh4_rts_completed(cpu); return;' in service
service=service.replace('void func_8C001200(SH4CPU *cpu) {',
    'void func_8C001200(SH4CPU *cpu) {\n    ++services; /* test observation only */')
original=(OUT/'generated-dispatch-native.c').read_text(encoding='utf-8')
core=(ROOT/'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')
assert 'sh4_rte_completed' in original
rows=[]
for collision in (False,True):
    rte=translated(0x8c001600,[0x002b,0x6012 if collision else 0x0009])
    assert 'sh4_rte_completed(cpu); return;' in rte
    # Replace the raw RTE block in the synthetic kernel with the actual emitted function.
    a=original.index('    { uint32_t _old_sr',original.index('static void guest_vector')) if '    { uint32_t _old_sr' in original else -1
    old=m.SH4Recompiler(b'\x09\x00').recompile_instruction(0x002b,0x8c001100)[0]+'\n    sh4_rte_completed(cpu);'
    assert original.count(old)==1
    source=original.replace(old,'    func_8C001600(cpu);')
    source=source.replace('void func_8C001200(SH4CPU *cpu){synthetic_service_dispatch(cpu);}',service)
    source=source.replace('static void guest_vector(SH4CPU *cpu){',
        'void func_8C001600(SH4CPU *cpu);\nstatic void guest_vector(SH4CPU *cpu){')
    if collision:source=source.replace('mode==2?43u:13u','mode==2?43u:85u')
    source+='\nuint32_t sh4_read32(SH4CPU *cpu,uint32_t address){(void)address;sh4_rts_completed(cpu);return 85;}\n'+rte
    target=OUT/('emitted-returns-'+str(int(collision))+'.c');target.write_text(source,encoding='utf-8')
    for level in ('O0','O1','O2'):
        exe=target.with_name(target.stem+'-'+level+'.exe')
        built=subprocess.run([os.environ['PHANTOM_DC_CLANG'],'-std=c11','-'+level,
            '-I'+str(OUT/'include'),'-I'+str(ROOT/'dcrecomp/include'),'-I'+str(LAB/'dcrecomp/include'),
            str(target),str(OUT/'dispatch.c'),'-o',str(exe)],capture_output=True,text=True,timeout=30)
        if built.returncode:raise RuntimeError(built.stderr)
        for mode in (1,3,5,6,7):
            ran=subprocess.run([str(exe),str(mode)],capture_output=True,text=True,timeout=5)
            expected=1 if mode in (5,6,7) else 0
            row={'collision_in_delay_slot':collision,'optimization':level,'mode':mode,
                'returncode':ran.returncode,'expected':expected,'stdout':ran.stdout,'stderr':ran.stderr,
                'passed':ran.returncode==expected}
            rows.append(row);print(json.dumps(row),flush=True)
(OUT/'emitted-return-results.json').write_text(json.dumps({'passed':all(r['passed'] for r in rows),
    'rows':rows,'game_started':False,'live_source_modified':False,
    'limit':'Synthetic services with actual generated dispatcher and RTS/RTE functions; no game qualification.'},indent=2)+'\n',encoding='utf-8')
if not all(r['passed'] for r in rows):raise SystemExit(1)
