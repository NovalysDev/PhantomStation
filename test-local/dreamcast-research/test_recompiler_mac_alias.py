"""Compile actual generated MAC.L/W instructions against synthetic memory."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'

PREFIX = r'''
#include "recompiler/sh4_cpu.h"
#include <assert.h>
#include <stdio.h>
static int32_t first,second;
static uint32_t addresses[2];static unsigned reads;
uint32_t sh4_read32(SH4CPU *c,uint32_t a){
 (void)c;assert(reads<2);addresses[reads++]=a;return (uint32_t)(a==0x1000?first:second);
}
uint16_t sh4_read16(SH4CPU *c,uint32_t a){
 (void)c;assert(reads<2);addresses[reads++]=a;return (uint16_t)(a==0x1000?first:second);
}
'''

CHECK = r'''
static void check(unsigned width,unsigned same,int32_t a,int32_t b,unsigned saturation,
                  uint32_t high,uint32_t low,uint32_t expected_high,uint32_t expected_low){
 SH4CPU c={0};c.r[1]=0x1000;c.r[2]=0x2000;c.sr=saturation?SR_S:0;
 c.mach=high;c.macl=low;first=a;second=b;reads=0;
 if(width==4){if(same)l_same(&c);else l_diff(&c);}
 else {if(same)w_same(&c);else w_diff(&c);}
 assert(reads==2 && addresses[0]==0x1000 && addresses[1]==(same?0x1000+width:0x2000));
 assert(c.r[1]==0x1000+width*(same?2:1) && c.r[2]==0x2000+(same?0:width));
 assert(c.mach==expected_high && c.macl==expected_low);
}
'''


@unittest.skipUnless(CLANG.is_file(), 'native Windows compiler required')
class MacAliasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = LAB / 'dcrecomp/tools/static_recompile.py'
        spec = importlib.util.spec_from_file_location('phantom_mac_alias', path)
        generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generator)
        compiler = generator.SH4Recompiler(b'\x0b\x00\x09\x00')
        cls.functions = ''
        for name, opcode in (('l_same', 0x011F), ('w_same', 0x411F),
                             ('l_diff', 0x012F), ('w_diff', 0x412F)):
            code = compiler.recompile_instruction(opcode, 0x8C010000)[0]
            cls.functions += 'void ' + name + '(SH4CPU *cpu){' + code + '}\n'

    def native(self, width):
        top = 0x00007FFFFFFFFFFF if width == 4 else 0x7FFFFFFF
        bottom = -0x0000800000000000 if width == 4 else -0x80000000
        cases = ((2, 3, 0, 0, 6), (-2, 3, 0, 0, -6),
                 (-7, -3, 0, 0, 21), (2, 3, 1, top - 5, top),
                 (-2, 3, 1, bottom + 5, bottom))
        main = 'int main(void){\n'
        for same in (0, 1):
            for a, b, saturation, initial, expected in cases:
                high = (initial >> 32) & 0xFFFFFFFF
                expected_high = (expected >> 32) & 0xFFFFFFFF
                if width == 2 and saturation:
                    high = expected_high = 0x12345678  # MAC.W/S preserves MACH.
                main += (f'check({width},{same},{a},{b},{saturation},'
                         f'0x{high:08X}u,0x{initial & 0xFFFFFFFF:08X}u,'
                         f'0x{expected_high:08X}u,0x{expected & 0xFFFFFFFF:08X}u);\n')
        main += 'puts("PASS: MAC alias, distinct registers, signed values, saturation and exact read addresses");return 0;}\n'
        with tempfile.TemporaryDirectory(prefix='phantom-mac-alias-') as temporary:
            root = Path(temporary)
            source = root / 'probe.c'
            source.write_text(PREFIX + self.functions + CHECK + main, encoding='utf-8')
            env = os.environ.copy()
            env['PATH'] = str(CLANG.parent) + os.pathsep + env.get('PATH', '')
            executable = root / 'probe.exe'
            build = subprocess.run([str(CLANG), '-std=c11', '-O1', '-I', str(LAB / 'dcrecomp/include'),
                                    str(source), '-o', str(executable)],
                                   capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS: MAC alias', result.stdout)

    def test_mac_long_reads_successive_words_when_registers_match(self):
        self.native(4)

    def test_mac_word_reads_successive_words_when_registers_match(self):
        self.native(2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
