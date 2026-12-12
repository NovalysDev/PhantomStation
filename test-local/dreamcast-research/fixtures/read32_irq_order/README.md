`test_read32_irq_order.py` compiles the live CPU's MMU, memory, P4/timer and IRQ functions, plus MOV/FMOV/LDS.L/RTE instructions from the live emitter. The handler rewrites an actual UTLB entry through `sh4_write32`. Two cases suspend that handler on a Windows fiber while a second fiber changes the entry.

The two legal boundaries have independent observations:

| Boundary | Destination seen by IRQ | Final destination |
| --- | --- | --- |
| IRQ before the instruction | sentinel | new page |
| IRQ after the instruction | old page, already committed | old page |

`read32_before.c` freezes only the pre-fix helper as a regression mutation. It produces sentinel/new-handler-state plus old-page load, which matches neither complete boundary. The test checks those observations and a completed RTE, rather than accepting an arbitrary failure. A second mutation delivers the noirq poll immediately and must be rejected by the FPU commit checks.

The current-source variant must pass all 28 scenarios under O0/O2, with slow and inline reads, and TMU/Holly delivery. Its 224 native runs are separate from the 224 frozen-before and 224 noirq-mutant runs. The timer checks use the actual `tmu_update` with a controlled clock; direct P4 bypasses retain their read counter, while translated Zone7 reads count and poll before resolving the access.

The RAM, handlers, device clock and Holly wires are synthetic. No game, BIOS, disc, profile, build cache or private work path is used. Generated C, objects, executables and JSON are confined to the unittest's temporary directory, controlled by TEMP/TMP. `PHANTOM_DC_LAB` and `PHANTOM_DC_CLANG` support source audits.
