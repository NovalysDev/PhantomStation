"""Opt-in first-unknown termination uses real recorder and RAM atexit hook.

Synthetic RAM only. Generate the production dispatcher, link the actual
learn.c recorder, and reuse generic_main.c's actual dump hook. No game runs.
"""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

import apprentissage as learning
import test_complete_guards as helpers


LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
CLANG = ROOT / "toolchain/bin/clang.exe"

HARNESS = r'''
#include "recompiler/sh4_cpu.h"
#include "hal/dc_hardware.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
uint32_t sh4_reloc, sh4_sp_loads, sh4_unresolved_count,sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
void sh4_rts_completed(SH4CPU*c){(void)c;}
int (*sh4_mmu_walk_hook)(SH4CPU *,uint32_t,uint32_t *);
bool sh4_bios_syscall(SH4CPU *c){(void)c;return false;}
bool sh4_stubbed_function(uint32_t a,uint32_t *v){(void)a;(void)v;return false;}
int sh4_handle_instruction_exception(SH4CPU *c){(void)c;return 0;}
Sh4MmuResult sh4_mmu_translate(SH4CPU *c,uint32_t a,Sh4MmuAccess k,uint32_t *p){
    (void)c;(void)k;*p=a&0x1fffffffu;return SH4_MMU_OK;
}
int sh4_code_address(SH4CPU*c,uint32_t a,uint32_t*p){
    return sh4_mmu_translate(c,a,SH4_MMU_INSTRUCTION,p)==SH4_MMU_OK;
}
void (*phantom_learned_function(SH4CPU*c,uint32_t a))(SH4CPU*){(void)c;(void)a;return NULL;}
void (*phantom_learned_virtual(SH4CPU*c,uint32_t*a))(SH4CPU*){(void)c;(void)a;return NULL;}
int phantom_original_matches(SH4CPU*c,uint32_t a,uint32_t b){(void)c;(void)a;(void)b;return 1;}
int phantom_learned_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
int phantom_original_rejection_identity(SH4CPU*c,uint32_t a,uint64_t*k){(void)c;(void)a;(void)k;return 0;}
void phantom_stack_switched(SH4CPU*c,uint32_t a,uint32_t b,int k){(void)c;(void)a;(void)b;(void)k;abort();}
void phantom_learn_set_boot(uint32_t);
void phantom_learn_note_gd(uint32_t,uint32_t);
void sh4_call_indirect(SH4CPU*);
void (*phantom_checked_native_tail(SH4CPU*))(SH4CPU*);
'''

MAIN = r'''
static unsigned char ram[0x50000];
int main(int argc,char **argv){
    if(argc!=2)return 2;
    static SH4CPU c;
    c.ram=ram;c.ram_size=sizeof ram;c.ram_mask=sizeof ram-1;
    c.sr=SR_MD;c.pc=0x8c040000u;c.pr=0x8c012346u;c.r[15]=0x8c030000u;
    const unsigned char code[]={0x86,0x2f,0x22,0x4f,9,0,9,0,9,0,0x0b,0,9,0,9,0};
    memcpy(ram+0x40000,code,sizeof code);
    phantom_learn_set_boot(0x10000);
    phantom_learn_note_gd(0x8c040000u,sizeof code);
    g_cpu_sortie=&c;
    if(atexit(garder_memoire_son))return 3;
    /* Deliberately buffered: opt-in termination must also flush host output. */
    printf("BEFORE_UNKNOWN\n");
    if(!strcmp(argv[1],"tail")){
        void (*fn)(SH4CPU*)=phantom_checked_native_tail(&c);
        fn(&c);
    }else sh4_call_indirect(&c);
    /* This mutation and marker must never happen after an opt-in unknown. */
    ram[0x40000]=0xee;
    FILE *after=fopen(getenv("TEST_AFTER_UNKNOWN"),"wb");
    if(!after)return 4;
    if(fputs("GUEST_RESUMED",after)<0 || fclose(after))return 5;
    return 0;
}
'''


@unittest.skipUnless(CLANG.is_file(), "Native clang required")
class StopOnUnresolved(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = ROOT / "work/reprise-20261205/stop-on-unresolved-tests"
        work.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="native-", dir=work)
        cls.addClassCleanup(helpers.cleanup_temporary, cls.temporary)
        cls.folder = Path(cls.temporary.name)
        cls.stage = cls.folder / "dispatcher"
        source = cls.stage / "src/game/dispatch_table.c"
        source.parent.mkdir(parents=True)
        headers = cls.stage / "include/game"
        headers.mkdir(parents=True)
        compiler = helpers.sr.SH4Recompiler(b"\x09\x00" * 4, 0x8C010000)
        compiler.generate_header(str(headers / "game_functions.h"))
        compiler.generate_dispatch_table(str(source))
        learning.patch_dispatch(cls.stage)
        cls.generated = source.read_text(encoding="utf-8")
        learning.patch_dispatch(cls.stage)
        assert cls.generated == source.read_text(encoding="utf-8"), "Patch must be idempotent"
        assert cls.generated.count("        phantom_test_stop_on_unresolved(cpu);\n") == 2
        # Production hook, not a surrogate assertion that merely returns.
        main_source = (LAB / "pal-prototype/generic_main.c").read_text(encoding="utf-8")
        first = main_source.index("static const SH4CPU *g_cpu_sortie;")
        last = main_source.index("\nint main(", first)
        fixture = cls.folder / "fixture.c"
        fixture.write_text(HARNESS + main_source[first:last] + MAIN, encoding="utf-8")
        cls.executables = {}
        for optimization in ("-O0", "-O2"):
            exe = cls.folder / ("stop" + optimization + ".exe")
            built = subprocess.run([str(CLANG), "-std=c11", optimization,
                "-I" + str(cls.stage / "include"), "-I" + str(LAB / "dcrecomp/include"),
                str(fixture), str(source), str(LAB / "pal-prototype/learn.c"),
                "-o", str(exe)], capture_output=True, text=True, timeout=60,
                cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if built.returncode:
                raise AssertionError(built.stdout + built.stderr)
            cls.executables[optimization] = exe

    def run_case(self, optimization, route, flag):
        label = "absent" if flag is None else flag
        folder = self.folder / (optimization + "-" + route + "-" + label)
        folder.mkdir()
        recorded = folder / "recorded"
        after = folder / "after.bin"
        memory = folder / "atexit-ram.bin"
        env = os.environ.copy()
        env.pop("DCRECOMP_TEST_STOP_ON_UNRESOLVED", None)
        env.pop("PHANTOM_DC_AICA_RAM", None)
        if flag is not None:
            env["DCRECOMP_TEST_STOP_ON_UNRESOLVED"] = flag
        env.update(PHANTOM_DC_LEARN_DIR=str(recorded), PHANTOM_DC_RAM=str(memory),
                   TEST_AFTER_UNKNOWN=str(after))
        result = subprocess.run([str(self.executables[optimization]), route], cwd=ROOT,
            env=env, capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertIn("BEFORE_UNKNOWN", result.stdout)
        listing = (recorded / "appels.txt").read_text(encoding="ascii")
        self.assertTrue(listing.endswith("\n"))
        self.assertEqual(len(listing.splitlines()), 1)
        self.assertIn("bloc 0x8C040000 0x8C012346 0x8C040000 0x00000010", listing)
        snapshot = (recorded / "bloc-000.bin").read_bytes()
        self.assertEqual(snapshot, bytes.fromhex("862f224f0900090009000b0009000900"))
        self.assertEqual(memory.stat().st_size, 0x50000)
        if flag == "1":
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("[test stop]", result.stderr)
            self.assertFalse(after.exists(), "Guest caller resumed after unknown")
            self.assertEqual(memory.read_bytes()[0x40000:0x40010], snapshot)
        else:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("[test stop]", result.stderr)
            self.assertEqual(after.read_bytes(), b"GUEST_RESUMED")
            self.assertEqual(memory.read_bytes()[0x40000], 0xEE)

    def test_explicit_stop_preserves_capture_and_runs_real_atexit_ram_hook(self):
        for optimization in ("-O0", "-O2"):
            for route in ("call", "tail"):
                with self.subTest(optimization=optimization, route=route):
                    self.run_case(optimization, route, "1")

    def test_default_and_other_values_keep_existing_behavior(self):
        for route in ("call", "tail"):
            for flag in (None, "0", "true", "10"):
                with self.subTest(route=route, flag=flag):
                    self.run_case("-O2", route, flag)


if __name__ == "__main__":
    unittest.main()
