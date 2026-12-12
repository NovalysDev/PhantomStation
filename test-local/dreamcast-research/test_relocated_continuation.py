"""Prove direct continuations before a relocated prefix changes guest state.

Synthetic SH4 code only: three saved registers, a changed body, then the real
epilogue. Exercise the generated dispatcher and complete-identity resolver,
including rejection when the relocated body changes again.
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_complete_guards as guards
import emission_identity as identity


BASE = 0x8c010000
OTHER = 0x8c020000
VIRTUAL = 0x01b90000
OLD_LAYOUT = 0x01b20000


def compiled(data, prefix, base, split=6):
    with patch.object(guards, "BASE", base):
        return guards.program(
            data, prefix,
            {base: {"end": base + split}, base + split: {"end": base + len(data)}},
            guarded=True, heavy=True, relocatable=True,
        )


@unittest.skipUnless(guards.CLANG.is_file(), "Native clang required")
class RelocatedContinuation(unittest.TestCase):
    def native(self, original, variants, body, layouts=()):
        table_source = identity.table_source

        def table_with_layout(entries, registry=None, ignored_layouts=()):
            eligible = any(
                isinstance(entry, dict) and entry.get("virtual_block")
                for entry in entries
            )
            return table_source(entries, registry, layouts if eligible else ())

        work = guards.ROOT / "work/reprise-20261205/guard-recovery/permanent-tests"
        work.mkdir(parents=True, exist_ok=True)
        for optimization in ("-O0", "-O2"):
            with self.subTest(optimization=optimization):
                temporary = tempfile.TemporaryDirectory(prefix="continuation-", dir=work)
                self.addCleanup(guards.cleanup_temporary, temporary)
                helper = guards.CompleteNativeGuards("runTest")
                helper.folder = Path(temporary.name)
                dispatcher = helper.dispatcher(original)
                hook = "void phantom_stack_switched(SH4CPU*c,uint32_t a,uint32_t b,int d){(void)c;(void)a;(void)b;(void)d;abort();}"
                self.assertIn(hook, dispatcher)
                dispatcher = dispatcher.replace(hook,
                    "static unsigned stack_switches; "
                    "void phantom_stack_switched(SH4CPU*c,uint32_t a,uint32_t b,int d)"
                    "{(void)c;(void)a;(void)b;(void)d;stack_switches++;}")
                with patch.object(identity, "table_source", side_effect=table_with_layout):
                    helper.native(variants, body, extra_sources=dispatcher,
                                  original=original, optimization=optimization)

    def test_shared_prologue_reaches_proved_body_and_restores_stack(self):
        original_data = guards.words(
            0x2f86, 0x2f96, 0x2fa6, 0xe007,
            0x6af6, 0x69f6, 0x68f6, 0x000b, 0x0009,
        )
        learned_data = guards.words(
            0x2f86, 0x2f96, 0x2fa6, 0xe009,
            0x6af6, 0x69f6, 0x68f6, 0x000b, 0x0009,
        )
        original = compiled(original_data, "old", BASE)
        learned = compiled(learned_data, "learned", OTHER)
        for entry in learned["entries"]:
            entry["virtual_block"] = True

        # Supply a genuine previously observed layout. The live VA differs by
        # 0x70000, so the fixed-layout route alone cannot select this body.
        body = r'''
    memcpy(live,data_0,sizeof data_0);
    c.pc=0x01b90000u;c.pr=0x00123456u;c.sr=SR_MD;c.mmucr=1u;c.pteh=3u;
    c.utlb_addr[0]=0x01b90103u;c.utlb_data1[0]=0x0c010174u;
    c.r[15]=0x8c03ff00u;c.r[8]=0x11111111u;c.r[9]=0x22222222u;c.r[10]=0x33333333u;
    SH4CPU before=c;
    /* Even the shared prefix is refused if its direct continuation differs. */
    CHECK(!phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    c.pc=0x01b90006u;
    CHECK(!phantom_original_matches(&c,0x8c010006u,0x8c010006u));
    CHECK(phantom_learned_function(&c,0x8c020006u)==learned_func_8C020006);
    c.pc=before.pc;
    sh4_call_indirect(&c);
    CHECK(c.r[15]==before.r[15]);CHECK(c.r[0]==9u);
    CHECK(unresolved_calls==0u);CHECK(stack_switches==0u);
    CHECK(c.pr==before.pr);
    CHECK(c.r[8]==before.r[8]&&c.r[9]==before.r[9]&&c.r[10]==before.r[10]);

    /* A new unproved instruction must be rejected without altering state. */
    c=before;live[6]=11u;c.pc+=6u;
    uint32_t key=0x8c010006u;SH4CPU rejected=c;
    CHECK(!phantom_learned_virtual(&c,&key));
    CHECK(key==0x8c010006u);CHECK(!memcmp(&c,&rejected,sizeof c));
'''
        self.native(original, [learned], body, [(OLD_LAYOUT, OTHER, len(learned_data))])

    def test_five_push_candidate_is_rejected_before_selecting_six_push_body(self):
        # Mirrors the SR2 failure: the first five pushes match, but the wrong
        # translation has STS.L PR next, while live code saves R13 next.
        pushes = [0x2f86, 0x2f96, 0x2fa6, 0x2fb6, 0x2fc6]
        bad_data = guards.words(*pushes, 0x4f22, 0xe007, 0x4f26,
                                0x6cf6, 0x6bf6, 0x6af6, 0x69f6, 0x68f6, 0xb, 9)
        good_data = guards.words(*pushes, 0x2fd6, 0xe009,
                                 0x6df6, 0x6cf6, 0x6bf6, 0x6af6, 0x69f6, 0x68f6, 0xb, 9)
        original = compiled(bad_data, "old", BASE, 10)
        bad = compiled(bad_data, "bad", OTHER, 10)
        good = compiled(good_data, "good", 0x8c030000, 12)
        for variant in (bad, good):
            for entry in variant["entries"]:
                entry["virtual_block"] = True
        self.assertEqual(bad["metadata"]["owners"][0]["continuations"], [OTHER + 10])
        self.assertEqual(good["metadata"]["owners"][0]["continuations"], [0x8c03000c])
        body = r'''
    memcpy(live,data_1,sizeof data_1);
    c.pc=0x01b90000u;c.pr=0x00123456u;c.sr=SR_MD;c.mmucr=1u;c.pteh=3u;
    c.utlb_addr[0]=0x01b90103u;c.utlb_data1[0]=0x0c010174u;
    c.r[15]=0x8c03ff00u;
    for(unsigned i=8;i<=13;i++)c.r[i]=0x11111111u*i;
    SH4CPU before=c;
    CHECK(!phantom_original_matches(&c,0x8c010000u,0x8c010000u));
    CHECK(!phantom_learned_function(&c,0x8c020000u));
    CHECK(!memcmp(&c,&before,sizeof c));CHECK(sh4_read32(&c,before.r[15]-4u)==0u);
    uint32_t key=0x8c010000u;
    CHECK(phantom_learned_virtual(&c,&key)==good_func_8C030000);
    CHECK(key==0x8c030000u);CHECK(!memcmp(&c,&before,sizeof c));
    sh4_call_indirect(&c);
    CHECK(c.r[15]==before.r[15]&&c.r[0]==9u&&c.pr==before.pr);
    for(unsigned i=8;i<=13;i++)CHECK(c.r[i]==before.r[i]);
    CHECK(!unresolved_calls&&!stack_switches);
    c=before;live[12]=11u;key=0x8c010000u;
    CHECK(!phantom_learned_virtual(&c,&key));CHECK(key==0x8c010000u);
    CHECK(!memcmp(&c,&before,sizeof c));
'''
        self.native(original, [bad, good], body)

    def test_missing_direct_continuation_cannot_pass_a_prefix_guard(self):
        data = guards.words(0x2f86, 0x2f96, 0x2fa6)
        with patch.object(guards.sr, "CONTINUE_PAST_END", True):
            variant = guards.program(data, "missing", guarded=True, heavy=True, relocatable=True)
            original = guards.program(data, "old", guarded=True, heavy=True, relocatable=True)
        root = variant["registry"]["guards"][f"missing:{BASE:08X}"]
        self.assertEqual(root["missing"], [BASE + len(data)])
        body = r'''
    memcpy(live,data_0,sizeof data_0);c.pc=0x8c010000u;c.r[15]=0x8c03ff00u;
    SH4CPU before=c;
    CHECK(!phantom_learned_function(&c,0x8c010000u));
    CHECK(!memcmp(&c,&before,sizeof c));
'''
        self.native(original, [variant], body)

    def test_terminal_conditional_is_closed_but_real_bsr_keeps_separate_guard(self):
        for branch, terminal in ((0x8906, True), (0xb006, False)):
            with self.subTest(terminal=terminal):
                # BT at PC+0 targets PC+16; BSR does too. Return follows the
                # local arm, so any appended fall-through after RTS is dead.
                data = guards.words(branch, 9, 0xe007, 0xb, 9, 9, 9, 9,
                                    0xe109, 0xb, 9)
                variant = guards.program(data, "branch",
                    {BASE: {"end": BASE + 10}, BASE + 16: {"end": BASE + len(data)}},
                    guarded=True, heavy=True, relocatable=True)
                original = guards.program(data, "old",
                    {BASE: {"end": BASE + 10}, BASE + 16: {"end": BASE + len(data)}},
                    guarded=True, heavy=True, relocatable=True)
                owner = variant["metadata"]["owners"][0]
                self.assertEqual(owner["continuations"], [BASE + 16] if terminal else [])
                body = r'''
    memcpy(live,data_0,sizeof data_0);c.pc=0x8c010000u;c.r[15]=0x8c03ff00u;
    CHECK(phantom_learned_function(&c,0x8c010000u));
    live[16]=11u;SH4CPU before=c;
    CHECK(!phantom_learned_function(&c,0x8c010010u));
    CHECK((phantom_learned_function(&c,0x8c010000u)!=0)==EXPECT_PARENT);
    CHECK(!memcmp(&c,&before,sizeof c));
'''.replace("EXPECT_PARENT", "0" if terminal else "1")
                self.native(original, [variant], body)


if __name__ == "__main__":
    unittest.main()
