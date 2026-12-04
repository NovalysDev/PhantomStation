"""Exercise bounded diagnostics through the real unresolved-call handler."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'

HARNESS = r'''
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "recompiler/sh4_cpu.h"
/* MMU-off diagnostics: translating an address here is a fixture failure. */
Sh4MmuResult sh4_mmu_translate(SH4CPU *c,uint32_t a,Sh4MmuAccess k,uint32_t *p) {
    (void)c;(void)a;(void)k;(void)p;abort();
}
void phantom_unresolved(SH4CPU *cpu);
/* Diagnostics fixture has no translated candidate tables. */
int phantom_learned_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
int phantom_original_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
int main(void) {
    SH4CPU c={0}; c.ram_size=16u<<20; c.ram=calloc(1,c.ram_size); assert(c.ram);
    const char message[]="E2012 mwPlyCreate:can't create SFD";
    memcpy(c.ram+100,message,sizeof message);
    c.pr=0x8c08316c; c.r[5]=0x8c000064; phantom_unresolved(&c);
    c.pc=0x30392e31; c.pr=0x8c02ee66; c.r[5]=0; c.r[9]=8; c.r[10]=0x8c001000;
    memcpy(c.ram+0x1008,"1.90",4); c.ram[0x100c]=27; phantom_unresolved(&c);
    c.pc=0; c.r[5]=0x8cfffffe; c.r[10]=0x8cfffffe; c.r[9]=0;
    c.ram[c.ram_size-2]='A'; c.ram[c.ram_size-1]='B'; phantom_unresolved(&c);
    c.r[5]=0x8d000000; phantom_unresolved(&c);
    c.r[5]=0xffffffff; phantom_unresolved(&c);
    memset(c.ram+1024,'Z',1024); c.r[5]=0xac000400; phantom_unresolved(&c);
    c.pc=1; c.r[5]=0x8c000064; c.r[10]=0xfffffffc; c.r[9]=8; phantom_unresolved(&c);
    /* Ordinary unknown RAM code is learned through the normal path and does
       not use the invalid-call diagnostic. No learning directory is set. */
    c.pc=0x8c010000; phantom_unresolved(&c);
    free(c.ram); return 0;
}
'''


class CallbackDiagnosticTest(unittest.TestCase):
    @unittest.skipUnless(CLANG.is_file(), 'Windows C compiler unavailable')
    def test_real_handler_bounds_r5_and_reports_nonzero_invalid_target(self):
        with tempfile.TemporaryDirectory(prefix='phantom-callback-diag-') as directory:
            root = Path(directory)
            source = root / 'probe.c'
            source.write_text(HARNESS, encoding='utf-8')
            env = os.environ.copy()
            env['PATH'] = str(CLANG.parent) + os.pathsep + env.get('PATH', '')
            env['PHANTOM_DC_NULL_DIAG'] = '1'
            env.pop('PHANTOM_DC_LEARN_DIR', None)
            build = subprocess.run([str(CLANG), '-std=c11', '-O1', '-Wall', '-Wextra',
                                    '-I', str(LAB / 'dcrecomp/include'), str(source),
                                    str(LAB / 'pal-prototype/learn.c'), '-o', str(root / 'probe.exe')],
                                   capture_output=True, text=True, env=env)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(root / 'probe.exe')], capture_output=True, text=True, env=env, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stderr.splitlines()
            self.assertEqual(len(lines), 7)
            self.assertIn('[NULL] pr=8C08316C', lines[0])
            self.assertIn('R5@8C000064="E2012 mwPlyCreate:can\'t create SFD"', lines[0])
            self.assertIn('[INVALIDCALL] target=30392E31 pr=8C02EE66', lines[1])
            self.assertIn('callback[8C001008]=30392E31', lines[1])
            self.assertIn('R5@00000000=<outside RAM>', lines[1])
            self.assertNotIn(chr(27), result.stderr)
            self.assertIn('R5@8CFFFFFE="AB"<truncated>', lines[2])
            self.assertIn('table_bytes[2]=4142', lines[2])
            self.assertIn('R5@8D000000=<outside RAM>', lines[3])
            self.assertIn('R5@FFFFFFFF=<outside RAM>', lines[4])
            self.assertIn('"' + 'Z' * 512 + '"<truncated>', lines[5])
            self.assertNotIn('Z' * 513, lines[5])
            self.assertIn('callback=<outside RAM or overflow>', lines[6])


if __name__ == '__main__':
    unittest.main()
