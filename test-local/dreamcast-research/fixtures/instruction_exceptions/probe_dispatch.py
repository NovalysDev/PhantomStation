"""Use the generated dispatcher with real MMU/exception primitives and synthetic services."""
from pathlib import Path
import importlib.util,json,os,subprocess
WORK=Path(__file__).resolve().parent
LAB=Path(os.environ['PHANTOM_DC_LAB'])
LIVE=LAB.parents[1]
OUT=Path(os.environ['PHANTOM_DC_INSTRUCTION_BUILD'])
ROOT=LAB
spec=importlib.util.spec_from_file_location('instruction_dispatch_compiler',ROOT/'dcrecomp/tools/static_recompile.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
compiler=m.SH4Recompiler(b'\x09\x00')
compiler.functions={0x8c001100:{},0x8c001200:{},0x8c001300:{}}
game=OUT/'include/game';game.mkdir(parents=True,exist_ok=True)
compiler.generate_header(str(game/'game_functions.h'))
dispatch=OUT/'dispatch.c';compiler.generate_dispatch_table(str(dispatch))
core=(ROOT/'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8')
mmu=core[core.index('/* MMU primitives:'):core.index('/* End MMU primitives. */')]
source=(OUT/'native.c').read_text(encoding='utf-8')
source=source.replace('void sh4_call_indirect(SH4CPU *cpu){\n    if(sh4_handle_instruction_exception(cpu))return;',
    'void synthetic_service_dispatch(SH4CPU *cpu){')
extra='''
uint32_t sh4_reloc;
bool sh4_bios_syscall(SH4CPU *cpu){(void)cpu;return false;}
bool sh4_stubbed_function(uint32_t addr,uint32_t *value){(void)addr;(void)value;return false;}
void func_8C001100(SH4CPU *cpu){synthetic_service_dispatch(cpu);}
void func_8C001200(SH4CPU *cpu){synthetic_service_dispatch(cpu);}
void func_8C001300(SH4CPU *cpu){synthetic_service_dispatch(cpu);}
'''
target=OUT/'generated-dispatch-native.c'
target.write_text(source+'\n'+mmu+'\n'+extra,encoding='utf-8')
rows=[]
for level in ('O0','O1','O2'):
    exe=OUT/('generated-'+level+'.exe')
    built=subprocess.run([os.environ['PHANTOM_DC_CLANG'],'-std=c11','-'+level,
        '-I'+str(OUT/'include'),'-I'+str(ROOT/'dcrecomp/include'),'-I'+str(LAB/'dcrecomp/include'),
        str(target),str(dispatch),'-o',str(exe)],capture_output=True,text=True,timeout=30)
    if built.returncode:raise RuntimeError(built.stderr)
    for mode in (1,2,3,5,6,7,8):
        ran=subprocess.run([str(exe),str(mode)],capture_output=True,text=True,timeout=5)
        expected=1 if mode in (5,6,7,8) else 0
        passed=ran.returncode==expected
        if expected==0:
            # The generated dispatcher writes diagnostic traces to stdout too.
            payload=json.loads(next(line for line in ran.stdout.splitlines() if line.startswith('{')))
            passed=passed and payload['r0']==(43 if mode==2 else 13)
        row={'optimization':level,'mode':mode,'returncode':ran.returncode,'expected':expected,
            'stdout':ran.stdout,'stderr':ran.stderr,'passed':passed}
        rows.append(row);print(json.dumps(row),flush=True)
report={'passed':all(r['passed'] for r in rows),'real_generated_dispatcher':True,
    'game_started':False,'live_source_modified':False,'rows':rows,
    'limits':['Synthetic kernel/services; instruction return markers still need generated-RTS and real-fiber tests.']}
(OUT/'generated-dispatch-results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
if not report['passed']:raise SystemExit(1)
