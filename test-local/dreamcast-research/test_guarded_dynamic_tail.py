"""Guard the actual dynamic destination without proving unrelated mid entries."""
import struct
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import test_complete_guards as guards
import test_relocated_continuation as native

B = guards.BASE
SETUP = r'''
    memcpy(live,data_0,sizeof data_0);
    c.pc=0x01b90000u;c.pr=0x00123456u;c.sr=SR_MD;c.mmucr=1u;c.pteh=3u;
    c.utlb_addr[0]=0x01b90103u;c.utlb_data1[0]=0x0c010174u;
    c.r[15]=0x8c03ff00u;c.r[8]=0x87654321u;
'''


def image(opcode):
    data = bytearray(guards.words(*([9] * 36)))
    data[:6] = guards.words(0x2f86, opcode, 0x7201)
    data[0x20:0x28] = guards.words(0x68f6, 0xe007, 0xb, 9)
    data[0x30:0x38] = guards.words(0x68f6, 0xe009, 0xb, 9)
    struct.pack_into('<I', data, 0x40, 0x01a61000)
    data[0x44:0x48] = guards.words(0xb, 9)
    return bytes(data)


def program(data, mids):
    return guards.program(data, 'boot', mids={B: [B + offset for offset in mids]},
                          guarded=True, heavy=True, relocatable=True)


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class GuardedDynamicTail(unittest.TestCase):
    def run_native(self, variant, body, mutate=False):
        helper = native.RelocatedContinuation('runTest')
        self.addCleanup(helper.doCleanups)
        original_dispatcher = guards.CompleteNativeGuards.dispatcher

        def dispatcher(case, original):
            text = original_dispatcher(case, original)
            if mutate:
                # First check selects the parent. The second runs at its
                # dynamic tail, after the parent has executed its push.
                marker = '    (void)c;char marker;uintptr_t address=(uintptr_t)&marker;'
                self.assertIn(marker, text)
                text = 'static unsigned instruction_checks;\n' + text.replace(marker,
                    '    if (++instruction_checks==2u) c->ram[0x10022]=11u;\n' + marker)
            return text

        with patch.object(guards.CompleteNativeGuards, 'dispatcher', dispatcher):
            helper.native(variant, [], body)

    def test_jmp_and_braf_ignore_unused_relocated_pool_but_check_real_arms(self):
        for opcode in (0x412b, 0x0123):
            with self.subTest(opcode=hex(opcode)):
                variant = program(image(opcode), (0x20, 0x30, 0x40))
                for owner in variant['metadata']['owners']:
                    branch = next(row for row in owner['instructions'] if row[0] == B + 2)
                    self.assertEqual(branch[2], [])
                body = SETUP + r'''
    live[0x42]=0xa5u; /* An unused pool changed with its DLL's virtual base. */
    SH4CPU before=c;
    for(unsigned arm=0;arm<2;arm++) {
        c=before;c.r[1]=TARGET;
        CHECK(phantom_original_matches(&c,0x8c010000u,0x8c010000u));
        sh4_reloc=0x55u;sh4_call_indirect(&c);
        CHECK(c.r[0]==(arm?9u:7u)&&c.r[2]==1u);
        CHECK(c.r[8]==before.r[8]&&c.r[15]==before.r[15]&&c.pr==before.pr);
        CHECK(sh4_reloc==0x55u&&!unresolved_calls&&!stack_switches);
    }
    c=before;c.pc+=0x20u;live[0x22]=11u;
    SH4CPU rejected=c;
    CHECK(!phantom_original_matches(&c,0x8c010020u,0x8c010020u));
    CHECK(!memcmp(&c,&rejected,sizeof c));
'''.replace('TARGET', '0x01b90000u+(arm?0x30u:0x20u)' if opcode == 0x412b else '(arm?0x30u:0x20u)-6u')
                self.run_native(variant, body)

    def test_destination_mutated_after_parent_selection_is_not_executed(self):
        variant = program(image(0x412b), (0x20, 0x30, 0x40))
        body = SETUP + r'''
    c.r[0]=123u;c.r[1]=0x01b90020u;SH4CPU before=c;
    CHECK(phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    sh4_reloc=0x55u;sh4_call_indirect(&c);
    CHECK(instruction_checks==2u&&live[0x22]==11u);
    CHECK(c.r[0]==123u&&c.r[8]==before.r[8]&&c.r[2]==1u);
    CHECK(c.r[15]==before.r[15]-4u&&c.pr==before.pr);
    CHECK(unresolved_calls==1u&&replaced_calls==1u&&stack_switches==1u);
    CHECK(sh4_reloc==0x55u);
'''
        self.run_native(variant, body, mutate=True)

    def test_missing_dynamic_destination_is_reported_without_running_another_arm(self):
        variant = program(image(0x412b), (0x20, 0x30, 0x40))
        body = SETUP + r'''
    c.r[0]=123u;c.r[1]=0x01b90080u;SH4CPU before=c;
    sh4_reloc=0x55u;sh4_call_indirect(&c);
    CHECK(c.r[0]==123u&&c.r[8]==before.r[8]&&c.r[2]==1u);
    CHECK(c.r[15]==before.r[15]-4u&&c.pr==before.pr);
    CHECK(unresolved_calls==1u&&replaced_calls==0u&&stack_switches==1u);
    CHECK(sh4_reloc==0x55u);
'''
        self.run_native(variant, body)

    def test_jmp_and_braf_latch_target_before_mutating_its_register_in_the_slot(self):
        for opcode in (0x412b, 0x0123):
            for across_boundary in (False, True):
                with self.subTest(opcode=hex(opcode), across_boundary=across_boundary):
                    data = bytearray(image(opcode))
                    data[4:6] = guards.words(0x7101)  # ADD #1,R1 after PC is latched.
                    if across_boundary:
                        functions = {B: {'end': B+4}, B+4: {'end': B+0x20},
                                     B+0x20: {'end': B+0x30}, B+0x30: {'end': B+len(data)}}
                        variant = guards.program(bytes(data), 'boot', functions,
                            guarded=True, heavy=True, relocatable=True)
                    else:
                        variant = program(bytes(data), (0x20, 0x30, 0x40))
                    body = SETUP + r'''
    c.r[1]=TARGET;SH4CPU before=c;sh4_reloc=0x55u;sh4_call_indirect(&c);
    CHECK(c.r[0]==7u&&c.r[1]==before.r[1]+1u);
    CHECK(c.r[8]==before.r[8]&&c.r[15]==before.r[15]&&c.pr==before.pr);
    CHECK(sh4_reloc==0x55u&&!unresolved_calls&&!stack_switches);
'''.replace('TARGET', '0x01b90020u' if opcode == 0x412b else '0x1au')
                    self.run_native(variant, body)

    def test_dynamic_musttail_retires_saved_context_scope_before_transfer(self):
        # Use the real threads/fibers fixture, replacing its terminal transfer
        # with the exact dynamic-gate statement emitted for guarded JMP/BRAF.
        import test_resume_scopes as scopes
        pre, body, post = scopes.fixture('lifetime')
        gate = ('    { void (*phantom_tail)(SH4CPU*) = phantom_checked_native_tail(cpu); '
                '__attribute__((musttail)) return phantom_tail(cpu); }')
        body = body.replace(scopes.FALLTHROUGH, gate)
        pre += ('\nvoid (*phantom_checked_native_tail(SH4CPU *cpu))(SH4CPU*) '
                '{(void)cpu;return func_8C002000;}\n')
        compiler = guards.sr.SH4Recompiler(b'', B)
        compiler.guarded_native_calls = True
        body = compiler.output_code(body, heavy=True)
        self.assertIn('phantom_resume_scope_end(phantom_scope); __attribute__((musttail)) return phantom_tail(cpu);', body)
        work = guards.ROOT / 'work/reprise-20261205/guard-recovery/dynamic-scope-tests'
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as folder:
            source = scopes.write_sources(Path(folder), body, post, pre)
            for level in ('O0', 'O2'):
                with self.subTest(optimization=level):
                    result = scopes.compile_and_run(source, level)
                    self.assertEqual(result['route'], 'restarted_fiber')
                    self.assertEqual(result['canary'], scopes.CANARY)
                    self.assertEqual(result['fibers'], 2)

    def test_dynamic_tail_loop_keeps_native_stack_bounded_and_outer_relocation(self):
        data = bytearray(guards.words(*([9] * 20)))
        data[:4] = guards.words(0x412b, 9)
        data[0x10:0x18] = guards.words(0x4410, 0x8905, 0x452b, 0x7201)
        data[0x20:0x26] = guards.words(0xe009, 0xb, 9)
        variant = program(bytes(data), (0x10, 0x20))
        body = SETUP + r'''
    c.r[1]=0x01b90010u;c.r[5]=0x01b90000u;c.r[4]=25000u;
    SH4CPU before=c;sh4_reloc=0x55u;sh4_call_indirect(&c);
    CHECK(c.r[4]==0u&&c.r[2]==24999u&&c.r[0]==9u);
    CHECK(c.r[15]==before.r[15]&&c.pr==before.pr&&sh4_reloc==0x55u);
    CHECK(!unresolved_calls&&!stack_switches);
    CHECK(observed_stack_max-observed_stack_min<8192u);
'''
        self.run_native(variant, body)

    def test_jsr_and_bsrf_still_return_to_the_following_instruction(self):
        for opcode in (0x410b, 0x0103):
            with self.subTest(opcode=hex(opcode)):
                data = bytearray(guards.words(*([9] * 20)))
                data[:10] = guards.words(opcode, 0x7201, 0x7202, 0xb, 9)
                data[0x20:0x26] = guards.words(0xe007, 0xb, 9)
                variant = program(bytes(data), (0x20,))
                body = SETUP + r'''
    c.r[1]=TARGET;SH4CPU before=c;sh4_reloc=0x55u;sh4_call_indirect(&c);
    CHECK(c.r[0]==7u&&c.r[2]==3u&&c.pr==0x01b90004u);
    CHECK(c.r[15]==before.r[15]&&sh4_reloc==0x55u);
    CHECK(!unresolved_calls&&!stack_switches);
'''.replace('TARGET', '0x01b90020u' if opcode == 0x410b else '0x1cu')
                self.run_native(variant, body)


if __name__ == '__main__':
    unittest.main(verbosity=2)
