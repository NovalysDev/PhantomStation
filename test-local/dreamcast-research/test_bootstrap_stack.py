"""The startup clear must not destroy the caller's saved PR."""
import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from bootstrap_stack import needs_stack_below_fill, LOW_STACK, BIOS_STACK, STACK_BELOW_FILL

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
CLANG = ROOT / 'toolchain/bin/clang.exe'


def startup(with_stack_store=False):
    # STS.L PR,@-R15, then the exact SEGA fill of the Katana Lib Handle startup.
    words = [0x4F22, 0xD60F, 0xD50F, 0xD410]
    if with_stack_store:
        words.append(0x2F32)
    words += [0x2462, 0x7404, 0x3452, 0x8BFB, 0x4F26, 0x000B, 0x0009]
    result = bytearray(0x80)
    struct.pack_into('<' + 'H' * len(words), result, 0, *words)
    struct.pack_into('<III', result, 0x40, 0x41474553, 0x8C00F400, 0x8C00C000)
    return bytes(result)


class StartupStack(unittest.TestCase):
    def test_real_fill_shapes(self):
        self.assertTrue(needs_stack_below_fill(startup()))
        self.assertTrue(needs_stack_below_fill(startup(with_stack_store=True)))

    def test_wrong_marker_bound_or_loop_does_not_change_stack(self):
        for at, value in [(0x40, 0), (0x44, 0x8C00F000), (0x48, 0x8C00F800),
                          (0x48, 0x8C00D000), (14, 0x8BFA)]:
            with self.subTest(offset=at):
                data = bytearray(startup())
                struct.pack_into('<I' if at >= 0x40 else '<H', data, at, value)
                self.assertFalse(needs_stack_below_fill(bytes(data)))

    @unittest.skipUnless(CLANG.is_file(), 'Windows C compiler unavailable')
    def test_translated_guest_startup_damages_low_stack_but_preserves_bios_stack(self):
        spec = importlib.util.spec_from_file_location('stack_recompiler', LAB / 'dcrecomp/tools/static_recompile.py')
        compiler = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(compiler)
        code = startup()
        translator = compiler.SH4Recompiler(code)
        native = translator.recompile_function(0x8C010000, {'end': 0x8C010000 + 24})
        harness = '''#include <stdint.h>
#include <string.h>
typedef struct { uint32_t r[16], pc, pr, sr; } SH4CPU;
#define SR_T 1u
void sh4_rts_completed(SH4CPU *c) { (void)c; }
static uint8_t ram[0x10000];
uint32_t sh4_read32(SH4CPU *c,uint32_t address) { uint32_t v; memcpy(&v,ram+(address&0xffff),4); return v; }
void sh4_write32(SH4CPU *c,uint32_t address,uint32_t v) { memcpy(ram+(address&0xffff),&v,4); }
void sh4_set_t(SH4CPU *c,int value) { c->sr=(c->sr&~1u)|!!value; }
'''
        main = f'''int main(void) {{
    SH4CPU cpu = {{0}}; cpu.pr=0x12345678; cpu.r[15]=0x{LOW_STACK:08X};
    func_8C010000(&cpu); if (cpu.pr!=0x41474553) return 1;
    memset(ram,0,sizeof ram); memset(&cpu,0,sizeof cpu);
    cpu.pr=0x12345678; cpu.r[15]=0x{BIOS_STACK:08X};
    func_8C010000(&cpu); if(cpu.pr!=0x12345678) return 2;
    memset(ram,0,sizeof ram); memset(&cpu,0,sizeof cpu);
    cpu.pr=0x12345678; cpu.r[15]=0x{STACK_BELOW_FILL:08X};
    func_8C010000(&cpu); return cpu.pr==0x12345678 ? 0 : 3;
}}'''
        with tempfile.TemporaryDirectory(prefix='phantom-boot-stack-') as temporary:
            root = Path(temporary)
            source = root / 'probe.c'
            source.write_text(harness + native + main, encoding='utf-8')
            env = os.environ.copy()
            env['PATH'] = str(CLANG.parent) + os.pathsep + env.get('PATH', '')
            build = subprocess.run([str(CLANG), '-std=c11', str(source), '-o', str(root / 'probe.exe')],
                                   capture_output=True, text=True, env=env)
            self.assertEqual(build.returncode, 0, build.stderr)
            subprocess.run([str(root / 'probe.exe')], check=True, capture_output=True, env=env)


if __name__ == '__main__':
    unittest.main()
