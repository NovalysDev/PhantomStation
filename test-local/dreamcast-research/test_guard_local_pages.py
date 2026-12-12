"""Native regressions for translation scratch local to one GuardMemory.

The after table always comes from the current emission_identity generator.
Only its GuardMemory/init/read fragment is replaced by a frozen uncached
oracle for the before table: metadata, byte comparisons, SCC traversal and
selector code are otherwise identical. The MMU is extracted from the current
CPU implementation; it is not mocked.

Run normally with unittest. Running this file with --benchmark additionally
prints five alternating rounds of 50000 real selector calls, without imposing
an unstable timing threshold. No guest function or game is executed.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
ENGINE = LAB / "dcrecomp"
TOOLS = ENGINE / "tools"
CLANG = ROOT / "toolchain/bin/clang.exe"
ORACLE = LAB / "fixtures/guardpages/runtime_before.c"
CASES = LAB / "tests/guard_local_pages_test.c"
ORACLE_SHA256 = "c57dbabc77f311a77fe5f112ba5f4ea0c6ae96c7917f26143ed5471579757cdf"
RUN_BENCHMARK = False

# Import the live generator. In particular, do not load a historical or
# candidate generator from a dated work directory.
sys.path[:0] = [str(TOOLS), str(LAB)]
import emission_identity as identity
import test_complete_guards as fixtures


PROBES = r'''
void *PREFIX_probe_new(SH4CPU *cpu,uint32_t translated,uint32_t live) {
    GuardMemory *memory=calloc(1,sizeof *memory);
    if(memory)guard_memory_init(memory,cpu,translated,live);
    return memory;
}
void PREFIX_probe_init(void *opaque,SH4CPU *cpu,uint32_t translated,uint32_t live) {
    guard_memory_init((GuardMemory*)opaque,cpu,translated,live);
}
int PREFIX_probe_read(void *opaque,SH4CPU *cpu,uint32_t ram,uint32_t cursor,uint32_t total,uint32_t *length,uint32_t *offset) {
    GuardSample sample={ram,0,total};
    const unsigned char *current=guard_current(cpu,(GuardMemory*)opaque,&sample,cursor,length);
    *offset=current?(uint32_t)(current-cpu->ram):UINT32_MAX;
    return current!=NULL;
}
void PREFIX_probe_shadow(void *opaque,SH4CPU *output) { *output=((GuardMemory*)opaque)->shadow; }
int PREFIX_probe_guard(void *opaque,SH4CPU *cpu) {
    return complete_guard(cpu,guard_entries[0].component,(GuardMemory*)opaque);
}
void PREFIX_probe_free(void *opaque) { free(opaque); }
int PREFIX_select(SH4CPU *cpu) { return PREFIX_phantom_learned_function(cpu,0x8c010000u)!=NULL; }
uint64_t PREFIX_compared(void) { return PREFIX_phantom_identity_compared_bytes(); }
size_t PREFIX_memory_size(void) { return sizeof(GuardMemory); }
'''


MUTATIONS = {
    "omit-init-reset": (
        "    memory->page_valid=0;\n    if(memory->virtual_map)",
        "    /* MUTANT: init reset omitted. */\n    if(memory->virtual_map)",
    ),
    "omit-walker-flush": (
        "            memory->page_valid=0;\n            int (*walk)",
        "            /* MUTANT: walker flush omitted. */\n            int (*walk)",
    ),
    "omit-urc": (
        "if((memory->shadow.mmucr&1u)&&",
        "if(0&&(memory->shadow.mmucr&1u)&&",
    ),
    "cache-walker": (
        "            if(!walk||!walk(&memory->shadow,virtual_address,&physical))return NULL;",
        "            if(!walk||!walk(&memory->shadow,virtual_address,&physical))return NULL;\n"
        "            memory->page_virtual[index]=page;memory->page_physical[index]=physical&~1023u;memory->page_valid|=bit;",
    ),
    "skip-bytes": (
        "if(memcmp(current,guard_bytes+sample->bytes+cursor,length))return 0;",
        "(void)guard_bytes; if(0) return 0; /* MUTANT: bytes unchecked. */",
    ),
    "truncate-tag": (
        "uint32_t page=virtual_address&~1023u,index=",
        "uint32_t page=(virtual_address&0x1fffffffu)&~1023u,index=",
    ),
}


def fragment_bounds(text: str) -> tuple[int, int]:
    beginning = "typedef struct {\n#if COMPLETE_GUARDS\n    SH4CPU shadow;"
    if text.count(beginning) != 1:
        raise ValueError("expected exactly one generated GuardMemory definition")
    first = text.index(beginning)
    last = text.index("static int begin_guard_walk(void)", first)
    return first, last


def extract_function(source: str, name: str, *, optional: bool = False) -> str | None:
    pattern = rf"(?m)^[ \t]*(?:static\b[^;\n]*?\b)?(?:__attribute__\s*\(\([^\n]*?\)\)\s*)?(?:int|uint64_t|Sh4MmuResult)\s+{name}\s*\("
    found = re.search(pattern, source)
    if not found:
        if optional:
            return None
        raise ValueError(f"cannot find current CPU definition {name}")
    opening = source.find("{", found.end())
    if opening < 0 or ";" in source[found.end():opening]:
        raise ValueError(f"cannot find current CPU body {name}")
    position, depth, state = opening, 0, "code"
    while position < len(source):
        char, pair = source[position], source[position:position + 2]
        if state == "line":
            if char == "\n":
                state = "code"
        elif state == "comment":
            if pair == "*/":
                state, position = "code", position + 1
        elif state in ('"', "'"):
            if char == "\\":
                position += 1
            elif char == state:
                state = "code"
        elif pair == "//":
            state, position = "line", position + 1
        elif pair == "/*":
            state, position = "comment", position + 1
        elif char in ('"', "'"):
            state = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if not depth:
                return source[found.start():position + 1]
        position += 1
    raise ValueError(f"unterminated current CPU definition {name}")


def raw_mmu_source() -> str:
    source = (ENGINE / "src/recompiler/sh4_cpu.c").read_text(encoding="utf-8-sig")
    parts = ['#include "recompiler/sh4_cpu.h"\n#include <stdint.h>\n'
             '#if defined(__SSE2__)\n#include <emmintrin.h>\n#endif\n']
    for name in ("mmu_matches", "mmu_lookup_scalar", "mmu_refine_candidates", "mmu_lookup", "sh4_mmu_translate"):
        body = extract_function(source, name, optional=name == "mmu_refine_candidates")
        if body is None:
            continue
        if name == "mmu_refine_candidates":
            body = "#if defined(__SSE2__)\n" + body + "\n#endif"
        if name == "sh4_mmu_translate":
            body = re.sub(r"\bsh4_mmu_translate(?=\s*\()", "raw_impl_mmu_translate", body, count=1)
        parts.append(body)
    # Instrument the real raw API, preserving its return and complete state
    # changes. Cache hits are intentionally absent from this call counter.
    parts.append(r'''
uint64_t raw_translate_calls;
Sh4MmuResult sh4_mmu_translate(SH4CPU *cpu,uint32_t addr,Sh4MmuAccess access,uint32_t *physical) {
    raw_translate_calls++;
    return raw_impl_mmu_translate(cpu,addr,access,physical);
}
''')
    return "\n\n".join(parts)


@unittest.skipUnless(CLANG.is_file(), "Native Windows clang required")
class GuardLocalPages(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "work/dreamcast-guard-local-page-tests"
        parent.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(prefix="guard-pages-", dir=parent)
        self.addCleanup(fixtures.cleanup_temporary, temporary)
        self.folder = Path(temporary.name)
        self.assertTrue(self.folder.resolve().is_relative_to(parent.resolve()))
        self.environment = dict(os.environ, TEMP=str(self.folder), TMP=str(self.folder),
                                PYTHONDONTWRITEBYTECODE="1")

        self.assertTrue(CASES.is_file(), f"missing permanent C fixture: {CASES}")
        oracle = ORACLE.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        self.assertEqual(hashlib.sha256(oracle.encode("utf-8")).hexdigest(), ORACLE_SHA256,
                         "the frozen uncached GuardMemory oracle changed")

        # 256 reachable (BT disp0, NOP) pairs followed by RTS,NOP. Metadata
        # comes from the actual SH4 emitter, not a handcrafted guard registry.
        data = fixtures.words(*([0x8900, 0x0009] * 256), 0x000B, 0x0009)
        self.assertEqual(len(data), 1028)
        variant = fixtures.program(data, "synthetic", guarded=True)
        self.after_text, self.generated_stats = identity.table_source(variant["entries"], variant["registry"])
        self.after_text = self.after_text.replace("\r\n", "\n")
        first, last = fragment_bounds(self.after_text)
        self.before_text = self.after_text[:first] + oracle + self.after_text[last:]
        before_first, before_last = fragment_bounds(self.before_text)
        self.assertEqual(self.before_text[:before_first], self.after_text[:first])
        self.assertEqual(self.before_text[before_last:], self.after_text[last:])
        self.assertEqual(self.before_text[before_first:before_last], oracle)

        self.before_path = self._table("before", self.before_text, "before-table.c")
        self.mmu_path = self.folder / "actual-mmu.c"
        self.mmu_path.write_text(raw_mmu_source(), encoding="utf-8", newline="\n")

        # One shared address marker satisfies the generated table's symbol.
        # Selectors compare identities and return this address; they never
        # execute a guest function. Abort if that contract is violated. The
        # emitter metadata and CPU/MMU implementation are real and unstubbed.
        marker = '#include <stdint.h>\n#include <stddef.h>\n#include <stdlib.h>\n'
        marker += '#include "recompiler/sh4_cpu.h"\n'
        marker += 'void synthetic_func_8C010000(SH4CPU *cpu){(void)cpu;abort();}\n'
        marker += 'const unsigned char code_data[]={' + ",".join(map(str, data)) + '};\n'
        marker += 'const size_t code_size=sizeof code_data;\n'
        marker += 'const uint32_t translated_base=0x8c010000u;\n'
        self.marker_path = self.folder / "synthetic-code.c"
        self.marker_path.write_text(marker, encoding="utf-8", newline="\n")

    def _table(self, prefix: str, text: str, filename: str) -> Path:
        text = re.sub(r"\bphantom_[A-Za-z0-9_]+", lambda match: prefix + "_" + match.group(), text)
        path = self.folder / filename
        path.write_text(text + PROBES.replace("PREFIX", prefix), encoding="utf-8", newline="\n")
        return path

    def _compile(self, after_text: str, name: str) -> Path:
        after_path = self._table("after", after_text, name + "-after.c")
        executable = self.folder / (name + ".exe")
        command = [str(CLANG), "-std=c11", "-O2", "-fno-strict-aliasing",
                   "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                   "-I" + str(ENGINE / "include"), str(CASES), str(self.before_path),
                   str(after_path), str(self.mmu_path), str(self.marker_path), "-o", str(executable)]
        built = subprocess.run(command, cwd=ROOT, env=self.environment,
                               capture_output=True, text=True, timeout=120)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        return executable

    def _run(self, executable: Path, arguments=(), *, cache_disabled=False) -> subprocess.CompletedProcess:
        environment = dict(self.environment)
        if cache_disabled:
            environment['PHANTOM_GUARD_LOCAL_PAGES_DISABLE'] = '1'
        else:
            environment.pop('PHANTOM_GUARD_LOCAL_PAGES_DISABLE', None)
        return subprocess.run([str(executable), *arguments], cwd=ROOT, env=environment,
                              capture_output=True, text=True, timeout=120)

    def test_current_generator_preserves_local_translation_and_fresh_byte_proofs(self):
        executable = self._compile(self.after_text, "guard-local-pages")
        arguments = ("--bench", "50000", "--rounds", "5") if RUN_BENCHMARK else ()
        run = self._run(executable, arguments)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertRegex(output, r"RESULT status=PASS cases=9 cpu_snapshot_bytes=\d+ code_bytes=1028")
        self.assertIn("METRIC phase=correctness code_bytes_mutated=1028 ", output)
        self.assertEqual(len(re.findall(r"(?m)^CASE name=\S+ status=PASS$", output)), 9, output)
        # The diagnostic control changes no machine code or stack layout.
        # The same executable must preserve every result and shadow state in
        # uncached mode, while performing the full original raw lookup count.
        disabled = self._run(executable, cache_disabled=True)
        disabled_output = disabled.stdout + disabled.stderr
        self.assertEqual(disabled.returncode, 0, disabled_output)
        self.assertRegex(disabled_output, r"RESULT status=PASS cases=9 cpu_snapshot_bytes=\d+ code_bytes=1028")
        on_size = re.search(r'DIAGNOSTIC disabled=0 guard_memory_bytes=(\d+)', output)
        off_size = re.search(r'DIAGNOSTIC disabled=1 guard_memory_bytes=(\d+)', disabled_output)
        self.assertIsNotNone(on_size, output)
        self.assertIsNotNone(off_size, disabled_output)
        self.assertEqual(on_size[1], off_size[1])
        if RUN_BENCHMARK:
            self.assertRegex(output, r"METRIC phase=bench_summary rounds=5 iterations=50000 .*compared_bytes_equal=1 real_cpu_unchanged=1")
            print(output, end="" if output.endswith("\n") else "\n")

    def test_six_cache_and_proof_mutations_are_rejected_at_runtime(self):
        for name, (old, new) in MUTATIONS.items():
            with self.subTest(mutant=name):
                self.assertEqual(self.after_text.count(old), 1,
                                 f"mutation {name} no longer matches the current generator")
                mutant = self.after_text.replace(old, new, 1)
                executable = self._compile(mutant, "mutant-" + name)
                run = self._run(executable)
                output = run.stdout + run.stderr
                self.assertNotEqual(run.returncode, 0, f"surviving mutation {name}\n{output}")
                self.assertRegex(output, r"(?m)^FAIL function=\S+ line=\d+ expression=.+", output)


if __name__ == "__main__":
    RUN_BENCHMARK = "--benchmark" in sys.argv
    unittest.main(argv=[arg for arg in sys.argv if arg != "--benchmark"], verbosity=2)
