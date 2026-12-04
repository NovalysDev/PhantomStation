"""Synthetic local branches must remain local when code runs at a virtual VA.

Both C writers and O0/O1/O2 are exercised without ROMs, a game, or a BIOS.
Only temporary synthetic sources/executables are created, under the lab's
work/reprise-20261202/tmp directory.
"""
from pathlib import Path
import contextlib
import importlib.util
import io
import os
import shutil
import struct
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
SOURCE = LAB / 'dcrecomp/tools/static_recompile.py'
spec = importlib.util.spec_from_file_location('relocation_branch_recompiler', SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
bundled = LAB.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(bundled) if bundled.is_file() else shutil.which('clang'))
TEMP_ROOT = LAB / 'work/reprise-20261202/tmp'
BASE = 0x8C010000
CONSTANT_BRAF = [0x9702, 0x0723, 0x0009, 0x0009, 0x000A, 0x0009,
                 0x0009, 0x0009, 0xE005, 0x000B, 0x0009]


def compiler(words, relocatable=True, mids=()):
    module.RELOCATABLE = relocatable
    data = struct.pack('<' + 'H' * len(words), *words)
    result = module.SH4Recompiler(data, BASE)
    result.functions = {BASE: {'addr': BASE, 'end': BASE + len(data), 'size': len(data),
                               'has_prologue': False, 'is_call_target': False}}
    result.mid_entries = {BASE: [BASE + offset for offset in mids]}
    result.entry_hints = {BASE + offset for offset in mids}
    return result


def two_arms(opcode):
    # The branch delay increments R2. The two arms return 5 or 9 in R0.
    return [opcode, 0x7201, 0x0009, 0x0009, 0xE005, 0x000B,
            0x0009, 0xE009, 0x000B, 0x0009]


class EmittedRelocationBranchTests(unittest.TestCase):
    def test_virtual_local_jump_compares_in_translation_coordinates(self):
        c = compiler(CONSTANT_BRAF)
        text = c.recompile_function(BASE, c.functions[BASE])
        self.assertIn('cpu->pc = 0x8C010006u + sh4_reloc + cpu->r[7]', text)
        self.assertIn('switch (cpu->pc - sh4_reloc)', text)
        self.assertIn('case 0x8C010010u: goto L_8C010010;', text)

    def test_non_relocatable_comparison_has_no_relocation_dependency(self):
        c = compiler(CONSTANT_BRAF, relocatable=False)
        text = c.recompile_function(BASE, c.functions[BASE])
        self.assertIn('switch (cpu->pc)', text)
        self.assertNotIn('sh4_reloc', text)

    def test_shared_entry_dispatch_keeps_its_physical_entry_argument(self):
        c = compiler(two_arms(0x0123), mids=(8, 14))
        text = c.recompile_function(BASE, c.functions[BASE])
        self.assertIn('switch (entry)', text)
        self.assertIn('case 0x8C010008u: goto L_8C010008;', text)


HEADER = '''#pragma once
#include <stdint.h>
typedef struct { uint32_t r[16], pc, pr, sr, mach; } SH4CPU;
extern uint32_t sh4_reloc;
void sh4_call_indirect(SH4CPU *);
void sh4_jump_indirect(SH4CPU *);
void sh4_rts_completed(SH4CPU *);
'''
HARNESS = '''#include "recompiler/sh4_cpu.h"
#include <stdio.h>
uint32_t sh4_reloc;
static unsigned calls, jumps, returns;
static uint32_t called_pc, called_pr;
void sh4_call_indirect(SH4CPU *c) {
    ++calls; called_pc=c->pc; called_pr=c->pr;
    c->r[0]=0x1234; /* An invented returning callee, not a guest API. */
}
void sh4_jump_indirect(SH4CPU *c) { ++jumps; called_pc=c->pc; }
void sh4_rts_completed(SH4CPU *c) { (void)c; ++returns; }
void func_8C010000(SH4CPU *);
#define CHECK(condition) do { if (!(condition)) { \\
    fprintf(stderr,"check line %d failed at reloc=%08X, calls=%u jumps=%u returns=%u R0=%08X\\n", \\
            __LINE__,sh4_reloc,calls,jumps,returns,c.r[0]); return 1; } } while (0)
static const uint32_t offsets[]={0u,0x75DF0000u,0xFFFF3F00u};
'''


@unittest.skipUnless(CLANG, 'Native clang unavailable')
class NativeRelocationBranchTests(unittest.TestCase):
    def execute(self, words, body, *, mids=(), relocatable=True):
        TEMP_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='relocation-branches-', dir=TEMP_ROOT) as directory:
            root = Path(directory)
            include = root / 'include'
            (include / 'recompiler').mkdir(parents=True)
            (include / 'game').mkdir()
            (include / 'recompiler/sh4_cpu.h').write_text(HEADER, encoding='utf-8')
            harness = root / 'harness.c'
            harness.write_text(HARNESS + '\nint main(void) {\n' + body + '\nreturn 0; }\n', encoding='utf-8')
            env = dict(os.environ, TEMP=str(root), TMP=str(root), PYTHONDONTWRITEBYTECODE='1')
            for writer in ('stable', 'legacy'):
                c = compiler(words, relocatable=relocatable, mids=mids)
                folder = root / writer
                with contextlib.redirect_stdout(io.StringIO()):
                    c.generate_header(str(include / 'game/game_functions.h'))
                    (c.recompile_stable if writer == 'stable' else c.recompile_all)(str(folder))
                for level in ('O0', 'O1', 'O2'):
                    with self.subTest(writer=writer, optimization=level, relocatable=relocatable):
                        exe = root / (writer + '-' + level + ('.exe' if os.name == 'nt' else ''))
                        built = subprocess.run([str(CLANG), '-std=gnu11', '-' + level,
                            '-Werror=implicit-function-declaration', '-I' + str(include),
                            *map(str, folder.glob('game_code_*.c')), str(harness), '-o', str(exe)],
                            capture_output=True, text=True, env=env, timeout=30)
                        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                        run = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=5)
                        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_constant_braf_executes_local_arm_without_dispatch(self):
        self.execute(CONSTANT_BRAF, '''
for (unsigned i=0;i<3;i++) {
    sh4_reloc=offsets[i]; calls=jumps=returns=0;
    SH4CPU c={0}; c.r[15]=0x8C008000; c.pr=0xCAFEBABE;
    func_8C010000(&c);
    CHECK(c.r[0]==5 && !calls && !jumps && returns==1);
    CHECK(c.r[15]==0x8C008000 && c.pr==0xCAFEBABE);
}''')

    def test_braf_shared_arms_and_delay_run_once(self):
        self.execute(two_arms(0x0123), '''
for (unsigned i=0;i<3;i++) for(unsigned arm=0;arm<2;arm++) {
    sh4_reloc=offsets[i]; calls=jumps=returns=0;
    SH4CPU c={0}; c.r[1]=arm ? 10 : 4; c.pr=0xCAFEBABE;
    func_8C010000(&c);
    CHECK(c.r[0]==(arm ? 9u : 5u) && c.r[2]==1);
    CHECK(!calls && !jumps && returns==1 && c.pr==0xCAFEBABE);
}''', mids=(8, 14))

    def test_jmp_shared_arms_and_delay_run_once(self):
        self.execute(two_arms(0x412B), '''
for (unsigned i=0;i<3;i++) for(unsigned arm=0;arm<2;arm++) {
    sh4_reloc=offsets[i]; calls=jumps=returns=0;
    SH4CPU c={0}; c.r[1]=0x8C010000u+sh4_reloc+(arm ? 14u : 8u);
    func_8C010000(&c);
    CHECK(c.r[0]==(arm ? 9u : 5u) && c.r[2]==1);
    CHECK(!calls && !jumps && returns==1);
}''', mids=(8, 14))

    def test_external_targets_keep_virtual_address_for_dispatch(self):
        for opcode in (0x0123, 0x412B):
            with self.subTest(branch=hex(opcode)):
                assignment = ('0x100u' if opcode == 0x0123 else '0x8C010104u+sh4_reloc')
                self.execute(two_arms(opcode), '''
for (unsigned i=0;i<3;i++) {
    sh4_reloc=offsets[i]; calls=jumps=returns=0;
    SH4CPU c={0}; c.r[1]=''' + assignment + '''; c.pr=0xCAFEBABE;
    func_8C010000(&c);
    CHECK(!calls && jumps==1 && !returns && c.r[2]==1);
    CHECK(called_pc==0x8C010104u+sh4_reloc && c.pr==0xCAFEBABE);
}''', mids=(8, 14))

    def test_bsrf_keeps_call_semantics_and_virtual_pc_pr(self):
        self.execute([0x0103, 0x7201, 0x7202, 0x000B, 0x0009], '''
for (unsigned i=0;i<3;i++) {
    sh4_reloc=offsets[i]; calls=jumps=returns=0;
    SH4CPU c={0}; c.r[1]=0x100;
    func_8C010000(&c);
    CHECK(calls==1 && !jumps && returns==1 && c.r[2]==3 && c.r[0]==0x1234);
    CHECK(called_pc==0x8C010104u+sh4_reloc && called_pr==0x8C010004u+sh4_reloc);
}''')

    def test_non_relocatable_code_ignores_global_offset(self):
        self.execute(CONSTANT_BRAF, '''
for (unsigned i=0;i<3;i++) {
    sh4_reloc=offsets[i]; calls=jumps=returns=0;
    SH4CPU c={0}; func_8C010000(&c);
    CHECK(c.r[0]==5 && !calls && !jumps && returns==1);
}''', relocatable=False)


if __name__ == '__main__':
    unittest.main(verbosity=2)
