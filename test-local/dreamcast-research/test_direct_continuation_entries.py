"""Direct emitted tails have callable shared entries before full proof export."""
import unittest
import tempfile
from unittest.mock import patch

import test_complete_guards as guards
import test_relocated_continuation as native

B = guards.BASE


def image():
    # Caller saves R8, then BT/S reaches another owner's internal epilogue.
    # The slot computes the result; the target restores the saved register.
    return guards.words(0xe007,9,0x68f6,0xb,9,9,9,9,
                        0x2f86,0x8df7,0xe009,0x68f6,0xb,9)


def promoted(data):
    functions={B:{'end':B+12},B+16:{'end':B+len(data)}}
    with patch.object(guards.sr,'GUARDED_NATIVE_CALLS',True), \
         patch.object(guards.sr,'RELOCATABLE',True):
        compiler=guards.sr.SH4Recompiler(data,B)
        compiler.functions=functions
        compiler.entry_hints=set()
        compiler.mid_entries={}
        compiler.mid_entry_addrs=set()
        compiler._promote_direct_continuation_entries()
    return compiler,functions


class DirectContinuationEntries(unittest.TestCase):
    def test_promotes_only_emitted_terminal_target_without_splitting(self):
        compiler,functions=promoted(image())
        self.assertEqual(compiler.functions,functions)
        self.assertIn(B+4,compiler.mid_entry_addrs)
        self.assertIn(B+4,compiler.mid_entries[B])
        self.assertEqual(compiler.emission_identities,{})
        before=set(compiler.mid_entry_addrs)
        compiler._promote_direct_continuation_entries()
        self.assertEqual(compiler.mid_entry_addrs,before)

    def test_promoted_slot_exposes_another_direct_target_until_fixed_point(self):
        # A table-like sequence initially consumes PC+2 as the slot at PC+0.
        # The other owner explicitly jumps to PC+2. Its new shared entry then
        # exposes a second terminal branch, into that other owner's PC+12.
        data=guards.words(0x8d06,0x8d03,9,0xb,0xaffb,9,0xe001,0xb,0xb,9,9,9)
        with patch.object(guards.sr,'GUARDED_NATIVE_CALLS',True):
            compiler=guards.sr.SH4Recompiler(data,B)
            compiler.functions={B:{'end':B+8},B+8:{'end':B+16},B+16:{'end':B+len(data)}}
            compiler.entry_hints=set();compiler.mid_entries={};compiler.mid_entry_addrs=set()
            compiler._promote_direct_continuation_entries()
        self.assertTrue({B+2,B+12}<=compiler.mid_entry_addrs)

    def test_local_label_exposes_tail_not_seen_by_the_initial_slot_walk(self):
        # PC+0 names its own slot PC+2 as a local label. The emitter therefore
        # also emits that word separately, including its tail into owner+8.
        # A scan using only global entry_hints would skip this real C branch.
        data=guards.words(0x8dff,0x8d03,9,0xb,9,9,0xe001,0xb,9)
        with patch.object(guards.sr,'GUARDED_NATIVE_CALLS',True):
            compiler=guards.sr.SH4Recompiler(data,B)
            compiler.functions={B:{'end':B+8},B+8:{'end':B+len(data)}}
            compiler.entry_hints=set();compiler.mid_entries={};compiler.mid_entry_addrs=set()
            compiler._promote_direct_continuation_entries()
        self.assertIn(B+12,compiler.mid_entry_addrs)

    def test_newly_emitted_branch_can_name_a_missing_entry_in_its_own_owner(self):
        # The same late-emitted slot can target an unlabelled word in this
        # owner. Until it has a label the actual C uses an external tail too.
        data=guards.words(0x8dff,0x8d03,9,0xb,9,9,0xe001,0xb,9)
        with patch.object(guards.sr,'GUARDED_NATIVE_CALLS',True):
            compiler=guards.sr.SH4Recompiler(data,B)
            compiler.functions={B:{'end':B+len(data)}}
            compiler.entry_hints=set();compiler.mid_entries={};compiler.mid_entry_addrs=set()
            compiler._promote_direct_continuation_entries()
        self.assertIn(B+12,compiler.mid_entry_addrs)

    def test_constant_braf_old_local_destination_gets_public_checked_entry(self):
        data=guards.words(0xe008,0x0023,9,0xe000,0xb,9,9,0xe009,0xb,9)
        functions={B:{'end':B+len(data)}}
        with patch.object(guards.sr,'GUARDED_NATIVE_CALLS',True):
            compiler=guards.sr.SH4Recompiler(data,B)
            compiler.functions=functions
            compiler.entry_hints=set();compiler.mid_entries={};compiler.mid_entry_addrs=set()
            compiler._promote_direct_continuation_entries()
        self.assertIn(B+14,compiler.mid_entry_addrs)
        variant=guards.program(data,'braf_checked',functions,mids=compiler.mid_entries,
                               guarded=True,heavy=True,relocatable=True)
        self.assertIn(B+14,{row['address'] for row in variant['entries']})
        branch=next(row for owner in variant['metadata']['owners'] for row in owner['instructions'] if row[0]==B+2)
        self.assertEqual(branch[2],[])
        self.assertIn('phantom_checked_native_tail(cpu)','\n'.join(variant['sources']))

    def test_dead_direct_tail_is_not_promoted(self):
        # A BRA after the reachable RTS is emitted as text, but cannot execute.
        data=guards.words(0xb,9,0xa002,9,0xe007,9,0xb,9)
        with patch.object(guards.sr,'GUARDED_NATIVE_CALLS',True):
            compiler=guards.sr.SH4Recompiler(data,B)
            compiler.functions={B:{'end':B+8},B+8:{'end':B+len(data)}}
            compiler.entry_hints=set();compiler.mid_entries={};compiler.mid_entry_addrs=set()
            compiler._promote_direct_continuation_entries()
        self.assertNotIn(B+12,compiler.mid_entry_addrs)

    @unittest.skipUnless(guards.CLANG.is_file(),'Native clang required')
    def test_generated_dispatcher_proves_internal_bt_s_target_and_restores_stack(self):
        data=image();compiler,functions=promoted(data)
        original=guards.program(data,'old',functions,mids=compiler.mid_entries,
                                guarded=True,heavy=True,relocatable=True)
        learned=guards.program(data,'promoted',functions,mids=compiler.mid_entries,
                               guarded=True,heavy=True,relocatable=True)
        self.assertIn(B+4,{row['address'] for row in learned['entries']})
        root=learned['registry']['guards'][f'promoted:{B+16:08X}']
        self.assertIn(f'promoted:{B+4:08X}',root['dependencies'])
        body=r'''
    memcpy(live,data_0,sizeof data_0);c.pc=0x8c010010u;c.pr=0x12345678u;c.sr=SR_MD|SR_T;
    c.r[15]=0x8c03ff00u;c.r[8]=0x87654321u;
    SH4CPU before=c;
    CHECK(phantom_original_matches(&c,0x8c010010u,0x8c010010u));
    sh4_call_indirect(&c);
    CHECK(c.r[15]==before.r[15]&&c.r[8]==before.r[8]&&c.r[0]==9u&&c.pr==before.pr);
    CHECK(!unresolved_calls&&!stack_switches);
    c=before;live[4]=0u;live[5]=0xe0u;SH4CPU rejected=c;
    CHECK(!phantom_original_matches(&c,0x8c010010u,0x8c010010u));
    CHECK(!memcmp(&c,&rejected,sizeof c));
'''
        helper=native.RelocatedContinuation('runTest')
        self.addCleanup(helper.doCleanups)
        helper.native(original,[learned],body)

    def test_export_rejects_an_emitted_internal_tail_without_public_entry(self):
        data=image();functions={B:{'end':B+12},B+16:{'end':B+len(data)}}
        variant=guards.program(data,'unpromoted',functions,
                               guarded=True,heavy=True,relocatable=True)
        folder=guards.ROOT/'work/reprise-20261205/continuation-export-tests'
        folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            with self.assertRaisesRegex(ValueError,'no public entry.*8C010004'):
                variant['compiler'].write_emission_identity(temporary)


if __name__=='__main__':unittest.main(verbosity=2)
