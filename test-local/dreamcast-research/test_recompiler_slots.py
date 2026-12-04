"""Regression tests for SH-4 delayed branches whose slot is an entry point."""
import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
spec = importlib.util.spec_from_file_location('sh4_recomp', LAB / 'dcrecomp/tools/static_recompile.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
BASE = 0x8c010000


def translated(opcodes, entry=True):
    code = struct.pack('<' + 'H' * len(opcodes), *opcodes)
    compiler = module.SH4Recompiler(code, BASE)
    if entry:
        compiler.entry_hints = {BASE + 2}
        compiler.mid_entries = {BASE: [BASE + 2]}
    return compiler.recompile_function(BASE, {'end': BASE + len(code)})


def execute(code, body):
    template = '''#include <stdint.h>
typedef struct { uint32_t r[16], pr, pc, sr; } SH4CPU;
#define SR_T 1u
void sh4_set_t(SH4CPU *c, int value) { c->sr = (c->sr & ~1u) | !!value; }
void func_8C01000C(SH4CPU *c) { c->r[1]++; }
void sh4_call_indirect(SH4CPU *c) { c->r[1]++; }
void sh4_jump_indirect(SH4CPU *c) { c->r[1]++; }
/* Return-event behavior is covered by test_instruction_exceptions; this
 * fixture isolates arithmetic, delay-slot ownership and call counts. */
void sh4_rts_completed(SH4CPU *c) { (void)c; }
void func_8C010004(SH4CPU *c);
void func_8C010006(SH4CPU *c);
'''
    with tempfile.TemporaryDirectory(prefix='phantom-sh4-test-') as tmp:
        path = Path(tmp)
        (path/'test.c').write_text(template + code + '\nint main(void) {' + body + '}\n')
        env = os.environ.copy()
        env['PATH'] = str(ROOT/'toolchain/bin') + os.pathsep + env['PATH']
        subprocess.run([str(ROOT/'toolchain/bin/clang.exe'), '-std=c11', '-Werror=implicit-function-declaration',
                        str(path/'test.c'), '-o', str(path/'test.exe')], env=env, check=True, capture_output=True)
        subprocess.run([str(path/'test.exe')], env=env, check=True, capture_output=True)


class InlineBranchTableTests(unittest.TestCase):
    def test_braf_table_exposes_each_branch_entry(self):
        words = [0x0023,0x0009, 0x0009,0x0009,
                 0xa004,0x0009, 0xa003,0x0009, 0xa002,0x0009,
                 0x000b,0x0009, 0x000b,0x0009, 0x000b,0x0009]
        c = module.SH4Recompiler(struct.pack('<'+'H'*len(words), *words), BASE)
        entries = c._inline_branch_table_targets()
        self.assertEqual(entries, {BASE+4, BASE+8, BASE+12, BASE+16})
        c.functions = {BASE: {'end': BASE+len(words)*2}}
        c.entry_hints = entries
        c._resolve_mid_entries()
        self.assertTrue(entries <= c.mid_entry_addrs)
        code = c.recompile_function(BASE, c.functions[BASE])
        for address in entries:
            self.assertIn(f'void func_{address:08X}', code)

    def test_does_not_infer_table_from_single_branch(self):
        words = [0x0023,0x0009,0x0009,0x0009,0xa000,0x0009,0x000b,0x0009]
        c = module.SH4Recompiler(struct.pack('<'+'H'*len(words), *words), BASE)
        self.assertEqual(c._inline_branch_table_targets(), set())


class DelaySlotTests(unittest.TestCase):
    @staticmethod
    def split_at_delay(opcode):
        words = [opcode, 0x7001, 0x7002, 0x000b, 0x0009, 0x0009]
        compiler = module.SH4Recompiler(struct.pack('<6H', *words), BASE)
        compiler.functions = {BASE: {'end': BASE + 2}, BASE + 2: {'end': BASE + len(words) * 2}}
        compiler.entry_hints |= compiler._external_branch_targets()
        compiler._register_boundary_continuations()
        compiler._resolve_mid_entries()
        assert BASE + 4 in compiler.mid_entry_addrs
        return (compiler.recompile_function(BASE, compiler.functions[BASE], BASE + 2) + '\n' +
                compiler.recompile_function(BASE + 2, compiler.functions[BASE + 2]))

    def test_bsr_entry_executes_slot_once_and_calls_target(self):
        code = translated([0xb004, 0x7001, 0x7002, 0x000b, 0x0009, 0x0009])
        execute(code, 'SH4CPU c={0}; func_8C010000(&c); '
                      'if (c.r[0]!=3 || c.r[1]!=1 || c.pr!=0x8C010004u) return 1; '
                      'c.r[0]=c.r[1]=0; func_8C010002(&c); return c.r[0]!=3 || c.r[1]!=0;')

    def test_direct_jump_to_delay_slot_does_not_take_preceding_branch(self):
        code = translated([0x8900, 0xa001, 0x7001, 0x7002, 0x000b, 0x0009], False)
        execute(code, 'SH4CPU c={0}; c.sr=1; func_8C010000(&c); if(c.r[0]!=3) return 1; '
                      'c.r[0]=0; c.sr=0; func_8C010000(&c); return c.r[0]!=1;')

    def test_conditional_branch_taken_and_not_taken(self):
        code = translated([0x8d01, 0x7001, 0x7002, 0x000b, 0x0009])
        execute(code, 'SH4CPU c={0}; func_8C010000(&c); if(c.r[0]!=3) return 1; '
                      'c.r[0]=0; c.sr=1; func_8C010000(&c); return c.r[0]!=1;')

    def test_indirect_call_with_entry_slot(self):
        code = translated([0x420b, 0x7001, 0x7002, 0x000b, 0x0009])
        execute(code, 'SH4CPU c={0}; c.r[2]=123; func_8C010000(&c); '
                      'return c.r[0]!=3 || c.r[1]!=1 || c.pc!=123 || c.pr!=0x8C010004u;')

    def test_bsr_without_entry_slot_sets_return_address(self):
        code = translated([0xb004, 0x7001, 0x7002, 0x000b, 0x0009, 0x0009], False)
        execute(code, 'SH4CPU c={0}; func_8C010000(&c); '
                      'return c.r[0]!=3 || c.r[1]!=1 || c.pr!=0x8C010004u;')

    def test_entry_slot_that_is_itself_delayed_branch_keeps_continuation_label(self):
        code = translated([0xb004, 0xb003, 0x7001, 0x000b, 0x0009, 0x0009])
        self.assertIn('L_AFTER_SLOT_8C010000:;', code)
        self.assertIn('L_AFTER_SLOT_8C010002:;', code)
        execute(code, 'return 0;')

    def test_indirect_call_when_delay_slot_starts_next_function(self):
        code = self.split_at_delay(0x420b)
        execute(code, 'SH4CPU c={0}; c.r[2]=123; func_8C010000(&c); '
                      'return c.r[0]!=3 || c.r[1]!=1 || c.pc!=123 || c.pr!=0x8C010004u;')

    def test_direct_call_when_delay_slot_starts_next_function(self):
        code = self.split_at_delay(0xb004)
        execute(code, 'SH4CPU c={0}; func_8C010000(&c); '
                      'return c.r[0]!=3 || c.r[1]!=1 || c.pr!=0x8C010004u;')

    def test_conditional_branch_when_delay_slot_starts_next_function(self):
        code = self.split_at_delay(0x8d01)
        execute(code, 'SH4CPU c={0}; func_8C010000(&c); if(c.r[0]!=3) return 1; '
                      'c.r[0]=0; c.sr=1; func_8C010000(&c); return c.r[0]!=1;')


if __name__ == '__main__':
    unittest.main()
