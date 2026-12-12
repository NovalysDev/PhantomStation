"""Synthetic emitted RTS checks. Actual SH4 header/exception entry, no game.

All output remains beneath the caller-provided private build directory.
PHANTOM_DC_RTS_EXPECT_FIXED=0 records the pre-fix failure without treating
that expected control observation as a successful architectural contract.
"""
from pathlib import Path
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import struct
import subprocess
import sys

LAB = Path(os.environ.get("PHANTOM_DC_LAB", Path(__file__).resolve().parents[2]))
SOURCE = Path(os.environ.get("PHANTOM_DC_RECOMPILER_SOURCE", LAB / "dcrecomp/tools/static_recompile.py"))
OUT = Path(os.environ["PHANTOM_DC_RTS_BUILD"]).resolve()
CLANG = Path(os.environ.get("PHANTOM_DC_CLANG", LAB.parents[1] / "toolchain/bin/clang.exe"))
FIXED = os.environ.get("PHANTOM_DC_RTS_EXPECT_FIXED", "1") == "1"
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "include/game").mkdir(parents=True, exist_ok=True)
(OUT / "include/game/game_functions.h").write_text("", encoding="utf-8")
sys.path.insert(0, str(LAB / "dcrecomp/tools"))
spec = importlib.util.spec_from_file_location("rts_pc_compiler_under_test", SOURCE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.IRQ_ON_SR = True
m.RUNTIME_LITERALS = True
m.SETJMP_SITES = True

CORE = (LAB / "dcrecomp/src/recompiler/sh4_cpu.c").read_text(encoding="utf-8")


def function(signature):
    begin = CORE.index(signature)
    end = CORE.index("{", begin) + 1
    depth = 1
    while depth:
        depth += (CORE[end] == "{") - (CORE[end] == "}")
        end += 1
    return CORE[begin:end]


PRE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "recompiler/sh4_cpu.h"
static int g_accurate_p4, g_instruction_exceptions=1, g_guest_return_kind;
enum {GUEST_RETURN_NONE,GUEST_RETURN_RTS,GUEST_RETURN_RTE};
static int g_irq_depth,g_exception_redirected;
static uint32_t g_irq_by_vector,g_intevt;
void (*sh4_on_exception)(SH4CPU *cpu);
uint32_t sh4_sp_loads,sh4_reloc;
static uint64_t p4_now_ns(void){return 0;}
static unsigned invalid_stores, stores, checks, irq_entries, replayed_epilogues, caller_resumes;
static int slot_event;
static uint32_t saved_spc, event_vector=0x8c700000u;
static struct {uint32_t address,value;} memory[32];
static unsigned memory_count;
static void check(int value,int line){if(!value){fprintf(stderr,"check failed line %d\n",line);exit(2);}++checks;}
#define CHECK(x) check(!!(x),__LINE__)
static void put(uint32_t address,uint32_t value){
    for(unsigned i=0;i<memory_count;i++)if(memory[i].address==address){memory[i].value=value;return;}
    CHECK(memory_count<32);memory[memory_count].address=address;memory[memory_count++].value=value;
}
void sh4_call_indirect(SH4CPU *cpu){
    CHECK(cpu->pc==event_vector);++irq_entries;saved_spc=cpu->spc;
    cpu->pc=cpu->spc;cpu->sr=cpu->ssr;
}
uint32_t sh4_read32(SH4CPU *cpu,uint32_t address){
    if(slot_event){
        slot_event=0;
        SH4CPU saved=*cpu;
        sh4_take_exception(cpu,event_vector);
        /* Restartable event restores architectural state before the access. */
        *cpu=saved;
    }
    for(unsigned i=0;i<memory_count;i++)if(memory[i].address==address)return memory[i].value;
    return 0;
}
void sh4_write32(SH4CPU *cpu,uint32_t address,uint32_t value){
    (void)cpu;++stores;if(address==20u)++invalid_stores;put(address,value);
}
'''


def compiler(base, layout, slot, relocatable):
    data = struct.pack("<5H", 0x000B, slot, 0x7501, 0x000B, 0x0009)
    c = m.SH4Recompiler(data, base)
    c.relocatable_code = relocatable
    if layout == "delay-boundary":
        c.functions = {base: {"end": base + 2}, base + 2: {"end": base + 10}}
    elif layout == "return-boundary":
        c.functions = {base: {"end": base + 4}, base + 4: {"end": base + 10}}
    else:
        c.functions = {base: {"end": base + 10}}
    c.entry_hints = {base + 2} if layout == "delay-entry" else set()
    c._register_boundary_continuations()
    with contextlib.redirect_stdout(io.StringIO()):
        c._resolve_mid_entries()
    return c


def emitted(c, folder, stable):
    folder.mkdir(exist_ok=True)
    m.STABLE_FILES = stable
    with contextlib.redirect_stdout(io.StringIO()):
        c.recompile_all(str(folder))
    text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(folder.glob("game_code*.c")))
    decls = "\n".join(f"void func_{a:08X}(SH4CPU *cpu);"
                       for a in sorted(set(c.functions) | c.mid_entry_addrs))
    return decls, text


runtime = "\n".join(function(s) for s in (
    "static void swap_banks(", "void sh4_rts_completed(", "void sh4_take_exception("))
rows = []
for stable in (False, True):
    writer = "stable" if stable else "legacy"
    bodies, declarations, tests, cases = [], [], [], []
    for relocatable in (False, True):
        for layout in ("local", "return-boundary", "delay-boundary", "delay-entry"):
            for mode, slot in (("nop", 9), ("lds-register-pr", 0x422A),
                               ("lds-pop-pr", 0x4226), ("pop-r15-r8", 0x68F6),
                               ("slot-public-side-effect", 0x7401),
                               ("restartable-slot-event", 0x4226)):
                base = 0x8C300000 + len(cases) * 0x100
                c = compiler(base, layout, slot, relocatable)
                decl, body = emitted(c, OUT / f"{writer}-case-{len(cases)}", stable)
                declarations.append(decl)
                bodies.append(body)
                cases.append({"base": f"{base:08X}", "layout": layout, "mode": mode, "relocatable": relocatable})
                for independent in (False, True) if layout in ("delay-boundary", "delay-entry") else (False,):
                    address = base + (2 if independent else 0)
                    old_pr = 0x8C600100
                    next_pr = 0x8C600200 if mode in ("lds-register-pr", "lds-pop-pr", "restartable-slot-event") else old_pr
                    expected_pc = next_pr if independent else old_pr
                    # The relocation coordinate belongs to code, not to the runtime PR.
                    actual_pc = expected_pc if FIXED else address
                    tests.append(f'''{{SH4CPU cpu={{0}};memory_count=0;slot_event={int(mode == 'restartable-slot-event')};
                        cpu.pc=0x{address:08X}u;cpu.pr=0x{old_pr:08X}u;cpu.r[2]=0x8C600200u;
                        cpu.r[15]=0x8C600300u;cpu.r[8]=0x77777777u;sh4_reloc={0x100000 if relocatable else 0}u;
                        put(0x8C600200u,0x8C600200u);put(0x8C600300u,0x12345678u);
                        g_guest_return_kind=GUEST_RETURN_NONE;
                        func_{address:08X}(&cpu);
                        CHECK(cpu.pc==0x{actual_pc:08X}u);CHECK(cpu.pr==0x{next_pr:08X}u);
                        CHECK(cpu.r[2]==0x{(0x8C600204 if mode in ('lds-pop-pr','restartable-slot-event') else 0x8C600200):08X}u);
                        CHECK(cpu.r[15]==0x{(0x8C600304 if mode=='pop-r15-r8' else 0x8C600300):08X}u);
                        CHECK(cpu.r[8]==0x{(0x12345678 if mode=='pop-r15-r8' else 0x77777777):08X}u);
                        CHECK(cpu.r[4]=={int(mode=='slot-public-side-effect')}u);
                        CHECK(cpu.r[5]=={int(independent)}u);CHECK(g_guest_return_kind==GUEST_RETURN_RTS);
                        ++passed;pc_contracts+=(cpu.pc==0x{expected_pc:08X}u);}}''')

    # Exact SR2 epilogue shape, with synthetic stack and two distinguishable
    # pointer conventions. No RAM/ROM is copied into this fixture.
    epilogue_base = 0x8C019614
    c = m.SH4Recompiler(struct.pack("<10H", 0x6182, 0x60A3, 0x1195, 0x7F10,
                                   0x4F26, 0x6BF6, 0x6AF6, 0x69F6, 0x000B, 0x68F6), epilogue_base)
    c.functions = {epilogue_base: {"end": epilogue_base + 20}}
    with contextlib.redirect_stdout(io.StringIO()):
        c._resolve_mid_entries()
    decl, body = emitted(c, OUT / f"{writer}-epilogue", stable)
    declarations.append(decl)
    bodies.append(body)
    tests.append(f'''{{SH4CPU cpu={{0}};memory_count=0;stores=invalid_stores=0;slot_event=0;
        cpu.pc=0x8C019614u;cpu.pr=0xDEADBEEFu;cpu.r[8]=0x8C145894u;cpu.r[9]=0xFFFFFFFFu;cpu.r[10]=1;
        cpu.r[15]=0x8C1457BCu;put(0x8C145894u,0x8CEE8ED8u);put(0x0C1BFC18u,0u);
        put(0x8C1457CCu,0x8C0127D4u);put(0x8C1457D0u,0x8C145894u);put(0x8C1457D4u,1u);
        put(0x8C1457D8u,0xFFFFFFFFu);put(0x8C1457DCu,0x0C1BFC18u);
        func_8C019614(&cpu);
        CHECK(cpu.r[8]==0x0C1BFC18u && cpu.r[11]==0x8C145894u && cpu.r[15]==0x8C1457E0u);
        CHECK(cpu.pr==0x8C0127D4u && stores==1u && !invalid_stores);
        /* KCall restores the outer caller PR before unmasking an IRQ. */
        cpu.pr=0x8C01AE06u;sh4_take_exception(&cpu,event_vector);
        CHECK(saved_spc==0x{(0x8C0127D4 if FIXED else 0x8C019614):08X}u);
        if(saved_spc==0x8C019614u){{++replayed_epilogues;func_8C019614(&cpu);}}
        else if(saved_spc==0x8C0127D4u){{++caller_resumes;}}
        else CHECK(0);
        CHECK(replayed_epilogues=={int(not FIXED)}u && invalid_stores=={int(not FIXED)}u && caller_resumes=={int(FIXED)}u);
        ++passed;pc_contracts+=(saved_spc==0x8C0127D4u);}}''')
    source = OUT / f"rts-{writer}.c"
    source.write_text(PRE + runtime + "\n" + "\n".join(declarations + bodies) +
        "\nint main(void){unsigned passed=0,pc_contracts=0;\n" + "\n".join(tests) +
        '\nprintf("{\\"passed_cases\\":%u,\\"architectural_pc_contracts\\":%u,\\"invalid_stores\\":%u,\\"replayed_epilogues\\":%u,\\"caller_resumes\\":%u,\\"checks\\":%u}\\n",'
        'passed,pc_contracts,invalid_stores,replayed_epilogues,caller_resumes,checks);return 0;}\n', encoding="utf-8")
    for level in ("O0", "O2"):
        exe = OUT / f"rts-{writer}-{level}.exe"
        built = subprocess.run([str(CLANG), "-std=gnu11", "-" + level,
            "-Werror=implicit-function-declaration", "-Werror=uninitialized",
            "-I" + str(OUT / "include"), "-I" + str(LAB / "dcrecomp/include"),
            str(source), "-o", str(exe)],
            capture_output=True, text=True, timeout=60)
        if built.returncode:
            raise RuntimeError(built.stdout + built.stderr)
        ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
        if ran.returncode:
            raise RuntimeError(f"{writer}/{level}: " + ran.stdout + ran.stderr)
        observed = json.loads(ran.stdout)
        assert observed["passed_cases"] == 73, observed
        assert observed["architectural_pc_contracts"] == (73 if FIXED else 0), observed
        rows.append({"writer": writer, "optimization": level, **observed})

report = {"passed": True, "game_started": False, "native_game_build_started": False,
          "expected_fixed": FIXED, "architectural_pc_contract_passed": FIXED,
          "source": str(SOURCE), "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
          "rows": rows, "native_cases": sum(row["passed_cases"] for row in rows),
          "generated_case_matrix": cases,
          "runtime_used": "Actual SH4CPU header, unmodified sh4_rts_completed and sh4_take_exception source; synthetic memory and vector handler.",
          "limits": "Synthetic emitted code and IRQ entry, no game/ROM/fibre scheduler qualification; restartable slot event is a bounded fixture, not a full MMU/FPU integration test."}
(OUT / "result.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
print(json.dumps({k: v for k, v in report.items() if k != "generated_case_matrix"}, indent=2))
