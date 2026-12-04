"""Real Windows guest fibers while an instruction-exception call is pending."""
from pathlib import Path
import importlib.util,json,os,subprocess
WORK=Path(__file__).resolve().parent
LAB=Path(os.environ['PHANTOM_DC_LAB'])
LIVE=LAB.parents[1]
OUT=Path(os.environ['PHANTOM_DC_INSTRUCTION_BUILD']);ROOT=LAB
source=(OUT/'generated-dispatch-native.c').read_text(encoding='utf-8')
threads=(LAB/'pal-prototype/threads.c').read_text(encoding='utf-8')
split=source.index('enum { VECTOR=')
extra='''
static int g_in_irq;
int sh4_irq_depth(void){return g_irq_depth;}
void sh4_set_irq_depth(int depth){g_irq_depth=depth;g_in_irq=depth>0;}
uint32_t sh4_irq_vectors(void){return g_irq_by_vector;}
void sh4_set_irq_vectors(uint32_t mask){if(g_instruction_exceptions)g_irq_by_vector=mask;}
'''
source=source[:split]+threads+'\n'+extra+source[split:]
needle='static int depth,mode,events,services;'
source=source.replace(needle,needle+'\nstatic int worker_ran;')
needle='''        ++services;
        if(mode==8)return;'''
replacement='''        ++services;
        if(mode==10){
            uint32_t keep=cpu->pr;
            cpu->r[15]=0x8c060000u;cpu->pr=0x8c001700u;cpu->pc=0x8c009000u;
            phantom_stack_switched(cpu,0x8c0ffe00u,keep,1);
            CHECK(worker_ran && g_current==&g_threads[0]);
            cpu->pr=keep;cpu->r[4]=6;cpu->r[5]=7;
        }
        if(mode==8)return;'''
assert source.count(needle)==1
source=source.replace(needle,replacement)
worker='''
void func_8C001700(SH4CPU *cpu){
    CHECK(g_current==&g_threads[1]);
    cpu->pr=0x8c001704u;cpu->pc=API2;sh4_call_indirect(cpu);
    CHECK(cpu->r[0]==42 && cpu->r[15]==0x8c060000u);worker_ran=1;
    cpu->pr=API_RETURN;cpu->r[15]=0x8c0ffe00u;cpu->pc=0x8c009000u;
    phantom_stack_switched(cpu,0x8c060000u,0x8c001708u,1);
    exit(31);
}
'''
source=source.replace('int main(int argc,char **argv){',worker+'\nint main(int argc,char **argv){')
source=source.replace('    sh4_call_indirect(&cpu);','    CHECK(fibers_ready(&cpu));phantom_threads_enable();\n    sh4_call_indirect(&cpu);')
source=source.replace('CHECK(services==(mode==2?2:1) && events==(mode==2?4:2));',
    'CHECK(services==((mode==2||mode==10)?2:1) && events==((mode==2||mode==10)?4:2));\n'
    '    CHECK(mode!=10 || (g_count==2 && worker_ran && g_current==&g_threads[0] && !g_exception_continuation_step));')
target=OUT/'real-fibers.c';target.write_text(source,encoding='utf-8')
spec=importlib.util.spec_from_file_location('instruction_fiber_compiler',ROOT/'dcrecomp/tools/static_recompile.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
c=m.SH4Recompiler(b'\x09\x00');c.functions={p:{} for p in (0x8c001100,0x8c001200,0x8c001300,0x8c001700)}
c.generate_header(str(OUT/'include/game/game_functions.h'))
dispatch=OUT/'fiber-dispatch.c';c.generate_dispatch_table(str(dispatch))
rows=[]
for level in ('O0','O1','O2'):
    exe=OUT/('real-fibers-'+level+'.exe')
    built=subprocess.run([os.environ['PHANTOM_DC_CLANG'],'-std=gnu11','-'+level,
        '-I'+str(OUT/'include'),'-I'+str(ROOT/'dcrecomp/include'),'-I'+str(LAB/'dcrecomp/include'),
        str(target),str(dispatch),'-o',str(exe)],capture_output=True,text=True,timeout=30)
    if built.returncode:raise RuntimeError(built.stderr)
    ran=subprocess.run([str(exe),'10'],capture_output=True,text=True,timeout=10)
    row={'optimization':level,'returncode':ran.returncode,'stdout':ran.stdout,'stderr':ran.stderr,
         'passed':ran.returncode==0}
    rows.append(row);print(json.dumps(row),flush=True)
(OUT/'real-fiber-results.json').write_text(json.dumps({'passed':all(r['passed'] for r in rows),
    'rows':rows,'game_started':False,'live_source_modified':False,
    'scope':'Real installed threads.c plus candidate CPU exception/RTE code and generated dispatch; synthetic kernel/services only.'},indent=2)+'\n',encoding='utf-8')
if not all(r['passed'] for r in rows):raise SystemExit(1)
