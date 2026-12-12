"""Differential MMU scan checks, using actual CPU functions and a frozen scan.

No disc, game, BIOS, saved state or translation cache is used. The complete
CPU state, result and physical output must equal the original scan, even
after direct UTLB mutations. Optional timings: python test_mmu_prefilter.py
--benchmark. Timings are evidence, not a pass/fail performance threshold.
"""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
ENGINE = LAB / 'dcrecomp'
CLANG = ROOT / 'toolchain/bin/clang.exe'
FIXTURE = LAB / 'fixtures/mmu/mmu_prefilter.c'
CHECKS = 435200


def extract_function(source, signature):
    start = source.index(signature)
    end = source.index('{', start) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


@unittest.skipUnless(sys.platform == 'win32' and CLANG.is_file(), 'native Windows compiler required')
class MmuPrefilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parent = ROOT / 'work/dreamcast-mmu-prefilter-tests'
        parent.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix='differential-', dir=parent)
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.folder = Path(cls.temporary.name).resolve()
        assert cls.folder.is_relative_to(parent.resolve())
        cls.env = dict(os.environ, TEMP=str(cls.folder), TMP=str(cls.folder))
        cls.env['PATH'] = str(CLANG.parent) + os.pathsep + cls.env.get('PATH', '')
        core = (ENGINE / 'src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')
        matches = extract_function(core, 'static int mmu_matches(')
        scalar = extract_function(core, 'static __attribute__((noinline)) Sh4MmuResult mmu_lookup_scalar(')
        cls.candidate = extract_function(core, 'static Sh4MmuResult mmu_lookup(')
        cls.candidate = cls.candidate.replace('static Sh4MmuResult mmu_lookup(',
            'static __attribute__((noinline)) Sh4MmuResult candidate_lookup(', 1)
        # Test-only selection compiles the installed non-SSE2 fallback too.
        cls.candidate = cls.candidate.replace('#if defined(__SSE2__)',
            '#if defined(__SSE2__) && !defined(PROBE_SCALAR)', 1)
        refine = extract_function(core,
            'static __attribute__((noinline)) uint64_t mmu_refine_candidates(')
        # Include the actual helper in the candidate and mutation corpus. The
        # scalar probe still selects the lookup's installed fallback above.
        cls.candidate = '#if defined(__SSE2__)\n' + refine + '\n#endif\n' + cls.candidate
        cls.prefix = '''#include "recompiler/sh4_cpu.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#if defined(__SSE2__)
#include <emmintrin.h>
#endif
''' + matches + '\n' + scalar + '\n'

    def build(self, name, candidate=None, optimization='-O2', scalar=False):
        source = self.folder / (name + '.c')
        source.write_text(self.prefix + (self.candidate if candidate is None else candidate)
                          + '\n' + FIXTURE.read_text(encoding='utf-8'), encoding='utf-8')
        executable = self.folder / (name + '.exe')
        args = [str(CLANG), '-std=c11', optimization, '-Wall', '-Wextra',
                '-I', str(ENGINE / 'include'), str(source), '-o', str(executable)]
        if scalar:
            args.append('-DPROBE_SCALAR')
        built = subprocess.run(args, capture_output=True, text=True, env=self.env,
                               cwd=ROOT, timeout=60)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        return executable

    def run_native(self, executable, *arguments):
        return subprocess.run([str(executable), *arguments], capture_output=True,
                              text=True, env=self.env, cwd=ROOT, timeout=30)

    def test_equivalent_at_O0_O2_and_without_SSE2(self):
        for optimization, scalar in [('-O0', False), ('-O2', False), ('-O2', True)]:
            with self.subTest(optimization=optimization, scalar=scalar):
                name = 'scan' + optimization + ('-scalar' if scalar else '-sse2')
                ran = self.run_native(self.build(name, optimization=optimization, scalar=scalar))
                self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
                report = json.loads(ran.stdout)
                self.assertEqual(report['checks'], CHECKS)
                self.assertTrue(report['passed'])
                self.assertTrue(all(report['result_counts'][:5]), report)

    def test_corpus_rejects_strict_filter_early_exit_and_lost_urc(self):
        mutants = {
            'coarse-too-strict': self.candidate.replace('0xFFF00100u', '0xFFFFF100u', 1),
            'refine-large-pages': self.candidate.replace(
                '__m128i small = _mm_cmpeq_epi32(_mm_and_si128(data, big_bit), zero);',
                '__m128i small = _mm_cmpeq_epi32(zero, zero);', 1),
            'stop-first-hit': self.candidate.replace('        page_mask = mask;\n',
                                                    '        page_mask = mask;\n        break;\n', 1),
            'omit-urc': self.candidate.replace(
                '    cpu->mmucr = (cpu->mmucr & ~0xFC00u) | (urc << 10);',
                '    /* MUTANT: URC update omitted. */', 1),
        }
        for name, mutant in mutants.items():
            with self.subTest(mutant=name):
                self.assertNotEqual(mutant, self.candidate)
                ran = self.run_native(self.build(name, candidate=mutant))
                self.assertEqual(ran.returncode, 1, ran.stdout + ran.stderr)
                self.assertIn('MISMATCH check=', ran.stderr)


if __name__ == '__main__':
    if sys.argv[1:] == ['--benchmark']:
        MmuPrefilterTests.setUpClass()
        try:
            case = MmuPrefilterTests()
            result = case.run_native(case.build('benchmark'), 'bench')
            print(result.stdout, end='')
            print(result.stderr, end='', file=sys.stderr)
            raise SystemExit(result.returncode)
        finally:
            MmuPrefilterTests.doClassCleanups()
    unittest.main(verbosity=2)
