"""Original instruction identity, changed program, literals, uncached aliases."""
from pathlib import Path
import contextlib
import io
import os
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from replaced_boot import BASE, _signature, write_boot_signatures
from test_mmu import extract_function, load_tool

LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'


class ReplacedBootTest(unittest.TestCase):
    def test_replaced_boot_is_recorded_as_program_not_old_main_entry(self):
        import apprentissage as learn
        with tempfile.TemporaryDirectory(prefix='phantom-replaced-record-') as temporary:
            folder = Path(temporary)
            (folder / 'recompiler').mkdir()
            (folder / 'recompiler/sh4_cpu.h').write_text(
                '#include <stdint.h>\ntypedef struct {uint32_t pc,pr,vbr,ram_size,mmucr,r[16]; unsigned char *ram;} SH4CPU;\n'
                'typedef enum { SH4_MMU_OK } Sh4MmuResult;\n'
                'typedef enum { SH4_MMU_READ, SH4_MMU_WRITE, SH4_MMU_INSTRUCTION } Sh4MmuAccess;\n'
                'Sh4MmuResult sh4_mmu_translate(SH4CPU *, uint32_t, Sh4MmuAccess, uint32_t *);\n')
            code = '''#include <stdlib.h>
#include "recompiler/sh4_cpu.h"
void phantom_learn_set_boot(uint32_t);
void phantom_unresolved(SH4CPU *);
void phantom_replaced_boot(SH4CPU *);
/* MMU arretee ici (mmucr nul) : jamais appelee. */
Sh4MmuResult sh4_mmu_translate(SH4CPU *c, uint32_t a, Sh4MmuAccess k, uint32_t *p) {(void)c;(void)k;*p=a;return SH4_MMU_OK;}
/* No compiled tables in this recorder-classification fixture. */
int phantom_learned_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
int phantom_original_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
int main(void) {
 SH4CPU cpu={0}; cpu.ram_size=16u<<20; cpu.ram=calloc(1,cpu.ram_size);
 if(!cpu.ram)return 2; cpu.pc=0xac010000; cpu.pr=0x8cfd202e;
 phantom_learn_set_boot(0x10000);
 cpu.ram[0x10000]=0x22; cpu.ram[0x10001]=0x4f;
 cpu.ram[0x10002]=0xfc; cpu.ram[0x10003]=0x7f;
 phantom_unresolved(&cpu);
 /* The original bootstrap was replaced by a different executable start. */
 /* A valid replacement leaf: mov #7,r0; rts; nop; nop. NOPs followed
  * by zero-filled RAM are deliberately rejected by code validation. */
 const unsigned char replacement[]={7,0xe0,0x0b,0,9,0,9,0};
 for(unsigned i=0;i<sizeof replacement;i++)cpu.ram[0x10000+i]=replacement[i];
 phantom_replaced_boot(&cpu);
 phantom_unresolved(&cpu); /* same live bytes must not produce duplicates */
 free(cpu.ram); return 0;
}'''
            source, binary = folder / 'probe.c', folder / 'probe.exe'
            source.write_text(code)
            result = subprocess.run([str(CLANG), '-std=gnu11', '-Wall', '-Wextra',
                                     '-I', str(folder), str(source), str(LAB / 'pal-prototype/learn.c'),
                                     '-o', str(binary)], capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            out = folder / 'recorded'
            env = dict(os.environ, PHANTOM_DC_LEARN_DIR=str(out))
            result = subprocess.run([str(binary)], env=env, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            lines = (out / 'appels.txt').read_text().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].startswith('principal '))
            self.assertTrue(lines[1].endswith(' programme'))
            learned = learn.Learned(folder / 'profile')
            self.assertEqual(learned.merge_run(out, BASE + 0x10000), 2)
            self.assertEqual(learned.main, {BASE})
            self.assertEqual(len(learned.blocks), 1)
            self.assertIn(BASE, learned.blocks[0]['targets'])
            self.assertTrue(learned.blocks[0]['disc'])

    def test_literal_pool_is_data_and_return_bounds_signature(self):
        boot = struct.pack('<4HI', 0xd001, 0x000b, 0x0009, 0x0009, 0x12345678)
        signature, mask = _signature(boot, BASE, BASE + len(boot))
        self.assertEqual(signature, boot)
        self.assertEqual(mask, b'\xff' * 6 + b'\0' * 2 + b'\xff' * 4)
        # A pool referenced inside a longer executed prefix is masked.
        boot = struct.pack('<8H', 0xd001, 9, 9, 9, 0x1234, 0x5678, 0xb, 9)
        _, mask = _signature(boot, BASE, BASE + len(boot), {BASE + 8})
        self.assertEqual(mask[8:12], b'\0' * 4)

    def test_c_signature_selects_current_program_and_preserves_aliases(self):
        # A valid leaf returns before its mutable literal pool. Pool bytes are
        # data, rather than instructions that also happen to hold a constant.
        boot = struct.pack('<4HII', 0xd001, 0xb, 9, 9, 0x12345678, BASE + 8)
        with tempfile.TemporaryDirectory(prefix='phantom-replaced-boot-') as temporary:
            stage = Path(temporary)
            (stage / 'include/game').mkdir(parents=True)
            (stage / 'src/game').mkdir(parents=True)
            sr = load_tool('static_recompile')
            with patch.multiple(sr, RUNTIME_LITERALS=True, GUARDED_NATIVE_CALLS=True, RELOCATABLE=True):
                compiler = sr.SH4Recompiler(boot, BASE)
                compiler.functions = {BASE: {'end': BASE + 6}}
                compiler.mid_entry_addrs = set()
                with contextlib.redirect_stdout(io.StringIO()):
                    compiler.recompile_all(str(stage / 'src/game'))
                compiler.generate_header(str(stage / 'include/game/game_functions.h'))
            self.assertEqual(write_boot_signatures(stage, boot), 1)
            cpu_source = (LAB / 'dcrecomp/src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')
            mmu_parts = []
            for signature in ('static int mmu_matches(',
                              'static __attribute__((noinline)) Sh4MmuResult mmu_lookup_scalar(',
                              'static __attribute__((noinline)) uint64_t mmu_refine_candidates(',
                              'static Sh4MmuResult mmu_lookup(', 'Sh4MmuResult sh4_mmu_translate('):
                function = extract_function(cpu_source, signature)
                if 'mmu_refine_candidates(' in signature:
                    function = '#if defined(__SSE2__)\n' + function + '\n#endif'
                elif 'mmu_lookup_scalar(' in signature:
                    # The scalar fallback is compiled only when this harness
                    # selects it; keep -Werror for all functions under test.
                    function = '#if !defined(__SSE2__)\n' + function + '\n#endif'
                mmu_parts.append(function)
            mmu = '\n'.join(mmu_parts)
            code = '''#include <assert.h>
#include <string.h>
#if defined(__SSE2__)
#include <emmintrin.h>
#endif
#include "recompiler/sh4_cpu.h"
int phantom_original_matches(SH4CPU *, uint32_t, uint32_t);
/* Actual emitter metadata; a marker is sufficient for an identity-only test. */
void func_8C010000(SH4CPU *cpu){(void)cpu;}
''' + mmu + '''
int main(void) {
  static unsigned char ram[16*1024*1024]; SH4CPU cpu = {0};cpu.ram=ram;cpu.ram_size=sizeof(ram);
  const unsigned char boot[] = {''' + ','.join(map(str, boot)) + '''};
  memcpy(ram+0x10000, boot, sizeof(boot));
  assert(phantom_original_matches(&cpu, 0x8c010000, 0xac010000));
  ram[0x10008] ^= 3; /* self-updated literal is still the same function */
  assert(phantom_original_matches(&cpu, 0x8c010000, 0xac010000));
  ram[0x10000] ^= 3; /* replacement instruction: original function is wrong */
  assert(!phantom_original_matches(&cpu, 0x8c010000, 0xac010000));
  memcpy(ram+0x4000, boot, sizeof(boot));
  assert(phantom_original_matches(&cpu, 0x8c010000, 0xac004000));
  assert(!phantom_original_matches(&cpu, 0x8c010000, 0x81000000));
  return 0;
}'''
            harness, binary = stage / 'test.c', stage / 'test.exe'
            harness.write_text(code)
            result = subprocess.run([str(CLANG), '-std=c11', '-Wall', '-Wextra', '-Werror',
                                     '-I', str(LAB / 'dcrecomp/include'), '-I', str(stage / 'include'), str(harness),
                                     str(stage / 'src/game/boot_signatures.c'), '-o', str(binary)],
                                    capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_same_katana_instructions_but_different_folded_jump_is_replaced(self):
        code = struct.pack('<16H', *([9] * 6), 0xd005, 0x6102, 0xd205, 0x2129,
                           0x9204, 0x212b, 0x2012, 0xd004, 0x402b, 9)
        code += struct.pack('<4I', 0x800, 0xff00001c, 0x89af, BASE + 0x100)
        signature, mask = _signature(code, BASE, BASE + len(code))
        self.assertEqual(mask[0x2c:0x30], b'\xff' * 4)
        changed = bytearray(code)
        struct.pack_into('<I', changed, 0x2c, BASE + 0x200)
        self.assertEqual(code[:32], changed[:32])
        self.assertTrue(any((a ^ b) & m for a, b, m in zip(signature, changed, mask)))


if __name__ == '__main__':
    unittest.main()
