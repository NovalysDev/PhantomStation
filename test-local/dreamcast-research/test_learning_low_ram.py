"""Exercise the real C recorder on copied code below its former RAM bound."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import apprentissage

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
CLANG = ROOT / 'toolchain/bin/clang.exe'

HEADER = '''#include <stdint.h>
typedef struct { uint32_t pc, pr, vbr, ram_size, mmucr, r[16]; uint8_t *ram; } SH4CPU;
typedef enum { SH4_MMU_OK } Sh4MmuResult;
typedef enum { SH4_MMU_READ, SH4_MMU_WRITE, SH4_MMU_INSTRUCTION } Sh4MmuAccess;
Sh4MmuResult sh4_mmu_translate(SH4CPU *,uint32_t,Sh4MmuAccess,uint32_t *);
'''
PROBE = '''#include <stdlib.h>
#include "recompiler/sh4_cpu.h"
/* This fixture covers MMU-off low RAM. Unexpected MMU use must fail. */
Sh4MmuResult sh4_mmu_translate(SH4CPU *c,uint32_t a,Sh4MmuAccess k,uint32_t *p) {
    (void)c;(void)a;(void)k;(void)p;abort();
}
void phantom_unresolved(SH4CPU *cpu);
/* No compiled candidate tables in this unknown-code recorder fixture. */
int phantom_learned_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
int phantom_original_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
void phantom_learn_set_boot(uint32_t size);
int main(void) {
    SH4CPU cpu = {0}; cpu.ram_size = 16u << 20;
    cpu.ram = calloc(1, cpu.ram_size); if (!cpu.ram) return 2;
    phantom_learn_set_boot(0x10000);
    const uint32_t targets[] = { 0x8c004440u, 0xac004070u, 0x8c0010f0u };
    for (unsigned i = 0; i < 3; ++i) {
        uint32_t off = (targets[i] & 0x1fffffffu) - 0x0c000000u;
        /* STS.L PR,@-R15; MOV #-4,R15: a real function-start shape. */
        cpu.ram[off] = 0x22; cpu.ram[off + 1] = 0x4f;
        cpu.ram[off + 2] = 0xfc; cpu.ram[off + 3] = 0x7f;
    }
    for (unsigned i = 0; i < 3; ++i) {
        cpu.pc = targets[i]; cpu.pr = 0x8c010020;
        phantom_unresolved(&cpu);
    }
    /* A call into empty data may be recorded, but must fail the Python
     * function-entry check instead of being compiled into executable code. */
    cpu.pc = 0x8c006000; phantom_unresolved(&cpu);
    /* BIOS vector and non-RAM addresses must still never become learned code. */
    cpu.pc = 0x8c0000bc; phantom_unresolved(&cpu);
    cpu.pc = 0; phantom_unresolved(&cpu);
    cpu.pc = 0x8c004441; phantom_unresolved(&cpu);
    free(cpu.ram); return 0;
}
'''


class LowRamLearning(unittest.TestCase):
    @unittest.skipUnless(CLANG.is_file(), 'Windows C compiler unavailable')
    def test_record_and_merge_real_c_low_ram_entries(self):
        with tempfile.TemporaryDirectory(prefix='phantom-low-ram-') as temporary:
            root = Path(temporary)
            include = root / 'recompiler'
            include.mkdir()
            (include / 'sh4_cpu.h').write_text(HEADER, encoding='utf-8')
            (root / 'probe.c').write_text(PROBE, encoding='utf-8')
            exe = root / 'probe.exe'
            env = os.environ.copy()
            env['PATH'] = str(CLANG.parent) + os.pathsep + env.get('PATH', '')
            out = root / 'recorded'
            env['PHANTOM_DC_LEARN_DIR'] = str(out)
            subprocess.run([str(CLANG), '-std=gnu11', '-I', str(root),
                            str(LAB / 'pal-prototype/learn.c'), str(root / 'probe.c'), '-o', str(exe)],
                           check=True, capture_output=True, env=env)
            subprocess.run([str(exe)], check=True, capture_output=True, env=env)
            lines = (out / 'appels.txt').read_text(encoding='ascii').splitlines()
            self.assertEqual(len(lines), 4)
            self.assertTrue(all('0x8C001000' in line for line in lines))
            learned = apprentissage.Learned(root / 'profile')
            self.assertEqual(learned.merge_run(out, 0x8C020000), 3)
            self.assertEqual(set.union(*(b['targets'] for b in learned.blocks)),
                             {0x8C004440, 0x8C004070, 0x8C0010F0})


if __name__ == '__main__':
    unittest.main()
