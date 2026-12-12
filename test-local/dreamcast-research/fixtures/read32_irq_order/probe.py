"""Actual memory/MMU/P4/IRQ code against two legal instruction boundaries.

The live CPU supplies every tested function. A frozen pre-fix READ32 helper
and a noirq mutation show that the same observations reject both regressions.
Only the device clock, Holly wires, RAM and tiny guest handler are synthetic.
No game, BIOS, disc, profile or private work directory is needed.
"""
from pathlib import Path
import hashlib
import importlib.util
import json
import os
import subprocess

HERE = Path(__file__).resolve().parent
LAB = Path(os.environ.get('PHANTOM_DC_LAB', HERE.parents[1])).resolve()
ENGINE = LAB / 'dcrecomp'
OUT = Path(os.environ['PHANTOM_DC_READ32_BUILD']).resolve()
CLANG = os.environ['PHANTOM_DC_CLANG']
CPU_PATH = ENGINE / 'src/recompiler/sh4_cpu.c'
HEADER = ENGINE / 'include/recompiler/sh4_cpu.h'
EMITTER = ENGINE / 'tools/static_recompile.py'
CORE = CPU_PATH.read_text(encoding='utf-8-sig')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def function(source, signature):
    start = source.index(signature)
    end = source.index('{', start) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


frozen = {str(p.relative_to(LAB)): sha(p) for p in (CPU_PATH, HEADER, EMITTER)}
spec = importlib.util.spec_from_file_location('read32_irq_emitter', EMITTER)
emitter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(emitter)
emitter.IRQ_ON_SR = True
emitter.RELOCATABLE = True
compiler = emitter.SH4Recompiler(b'\x09\x00')


def instruction(opcode):
    return compiler.recompile_instruction(opcode, 0x8c019614)[0]


frame_end = CORE.index('} SH4IrqFrame;') + len('} SH4IrqFrame;')
frame_start = CORE.rfind('typedef struct {', 0, frame_end)
mmu_start = CORE.index('/* MMU primitives:')
mmu_end = CORE.index('/* End MMU primitives. */', mmu_start) + len('/* End MMU primitives. */')
SIGNATURES = [
    'static void tmu_update(', 'static int p4_access(', 'static uint32_t p4_read32(', 'static void p4_write32(',
    'static void swap_banks(', 'void sh4_take_exception(', 'static void exception_continue(',
    'void sh4_sr_restored(', 'void sh4_rte_completed(', 'void sh4_fpu_disabled(',
    'static int mmu_exception(', 'static int tmu_deliver(', 'static int irq_blocked(',
    'static int vblank_irl_level(', 'void sh4_poll_irq(',
    'static int sh4_ram_area(', 'static uint8_t *sh4_ram_pointer(',
    'static uint32_t translate_addr_cpu(', 'static bool is_hw_register(',
    'uint8_t sh4_read8(', 'uint16_t sh4_read16(', 'static uint32_t sh4_read32_impl(',
    'uint32_t sh4_read32(', 'uint32_t sh4_read32_noirq(', 'void sh4_write32(',
    'static float *fmov_pair(', 'static unsigned fmov_load_staged(',
    'void sh4_fmov_load_inc_at(', 'void sh4_fpu_load_sys_at(',
]
parts = [CORE[frame_start:frame_end], CORE[mmu_start:mmu_end]]
parts.extend(function(CORE, signature) for signature in SIGNATURES)
harness = (HERE / 'harness.c').read_text(encoding='utf-8')
current = harness.replace('$CPU_BODY', '\n\n'.join(parts))
current = current.replace('$RTE', instruction(0x002b) + '\nsh4_rte_completed(cpu);')
assert '$' not in current

read32 = function(CORE, 'static uint32_t sh4_read32_impl(')
before = function((HERE / 'read32_before.c').read_text(encoding='utf-8'), 'static uint32_t sh4_read32_impl(')
before_source = current.replace(read32, before)
noirq_read32 = read32.replace('if (poll_due) *poll_due = true;\n        else sh4_poll_irq(cpu);',
                             'sh4_poll_irq(cpu); /* deliberate noirq regression */')
assert noirq_read32 != read32, 'Noirq mutation must alter the actual live helper'
noirq_source = current.replace(read32, noirq_read32)

instructions = '#include "recompiler/sh4_cpu.h"\nvoid test_instruction(SH4CPU *cpu,int mode){switch(mode){\n'
for mode, opcode in [(2, 0x6182), (3, 0x6980), (4, 0x6981), (5, 0x6986),
                     (7, 0xf489), (19, 0x4856), (20, 0x4866)]:
    instructions += f'case {mode}:{{{instruction(opcode)}}}break;\n'
instructions += '}}\n'
(OUT / 'instructions.c').write_text(instructions, encoding='utf-8')

MODES = {0:'oracle_before',1:'oracle_after',2:'integer32',3:'integer8',4:'integer16',
         5:'integer32_postinc',6:'noirq_direct',7:'fmov_scalar',8:'fmov_pair_first_due',
         9:'fmov_pair_second_due',10:'no_irq',11:'not_due',12:'noirq_sync_mmu',
         13:'integer32_null',14:'zone7_timer',15:'mmu_register_bypass',
         16:'utlb_array_bypass',18:'masked_irq',19:'fpul_load',20:'fpscr_load',
         21:'integer32_native_suspend',22:'fmov_native_suspend',23:'p4_timer_bypass',
         24:'p4_timer_noirq_bypass',25:'mmu_off',26:'p1_direct',27:'p2_direct',28:'fmov_mmu_off'}
STALE_PA_MODES = (2,5,13,21)
NOIRQ_MODES = (6,7,8,9,12,19,20,22,28)
rows = []
env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
env['PATH'] = str(Path(CLANG).parent) + os.pathsep + env.get('PATH','')
for variant, source in [('current',current),('frozen_before',before_source),('mutant_noirq',noirq_source)]:
    target = OUT / (variant+'.c')
    target.write_text(source, encoding='utf-8')
    for opt in ('O0','O2'):
        core_obj = OUT / f'{variant}-{opt}.obj'
        common = [CLANG,'-std=c11','-'+opt,'-I'+str(ENGINE/'include')]
        build = subprocess.run(common+['-c',str(target),'-o',str(core_obj)],cwd=OUT,env=env,capture_output=True,text=True,timeout=60)
        if build.returncode:
            raise RuntimeError(build.stdout+build.stderr)
        for inline in (False,True):
            name = f'{variant}-{opt}-'+('inline' if inline else 'slow')
            exe = OUT / (name+'.exe')
            build = subprocess.run(common+(['-DSH4_FAST_RAM'] if inline else [])+
                                   [str(OUT/'instructions.c'),str(core_obj),'-o',str(exe)],
                                   cwd=OUT,env=env,capture_output=True,text=True,timeout=60)
            if build.returncode:
                raise RuntimeError(build.stdout+build.stderr)
            for mode, group in MODES.items():
                for holly in (False,True):
                    run = subprocess.run([str(exe),str(mode),str(int(holly))],cwd=OUT,env=env,capture_output=True,text=True,timeout=10)
                    observed = json.loads(run.stdout.splitlines()[-1]) if run.stdout else None
                    expected = 99 if ((variant=='frozen_before' and mode in STALE_PA_MODES) or
                                      (variant=='mutant_noirq' and mode in NOIRQ_MODES)) else 0
                    rows.append(dict(variant=variant,optimization=opt,inline=inline,group=group,mode=mode,
                                     holly=holly,returncode=run.returncode,expected_returncode=expected,
                                     passed=run.returncode==expected,observed=observed,
                                     stdout=run.stdout,stderr=run.stderr))
            print(json.dumps(dict(build=name,complete=True)),flush=True)

unchanged = all(sha(LAB / path)==value for path,value in frozen.items())
report = dict(passed=all(row['passed'] for row in rows) and unchanged,
              production_unchanged=unchanged,hashes=frozen,rows=rows,
              game_started=False,game_recompiled=False,exact_core_functions=SIGNATURES,
              real_mmu_block=True,real_irq_wrappers=['TMU','Holly'],
              real_rte_and_instructions_from_emitter=True,real_windows_fiber_suspend_resume=True,
              limits=['Synthetic RAM and guest handlers; controlled device clock and Holly wires.',
                      'The frozen-before function is only a regression mutation; the current runtime is read live.'])
(OUT/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
