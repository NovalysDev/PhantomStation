"""A different DLL virtual base must still prove every emitted effect.

Synthetic SH-4 programs, actual MMU and generated guards/dispatcher. No game,
disc, BIOS or saved state. Prefix collisions are deliberately not sufficient.
"""
from pathlib import Path
import os
import struct
import tempfile
import unittest
from unittest.mock import patch

import test_complete_guards as native
import emission_identity as identity

BASE=native.BASE
OLD=0x01B20000
LIVE=0x01B90000

PREPARE=r'''
    memcpy(c.ram+0x90000,data_0,sizeof data_0);
    c.pc=0x01b90000u;c.pr=0x01b99999u;c.sr=SR_MD;c.mmucr=1u|(12u<<10);
    c.pteh=3;c.tea=0x111;c.expevt=0x222;
    c.utlb_addr[0]=0x01b90103u;c.utlb_data1[0]=0x0c090040u;
    uint32_t key=0x8c090000u;
    SH4CPU before=c;
'''


@unittest.skipUnless(native.CLANG.is_file(),'native Clang required')
class RelocatedVirtualGuards(unittest.TestCase):
    def setUp(self):
        parent=native.ROOT/'work/dreamcast-guard-tests'
        parent.mkdir(exist_ok=True)
        temporary=tempfile.TemporaryDirectory(prefix='relocated-virtual-',dir=parent)
        self.addCleanup(native.cleanup_temporary,temporary)
        self.folder=Path(temporary.name)

    def run_program(self, variant, body, optimization='-O2'):
        original=native.program(native.words(0xE009,0x000B,0x0009),'boot',guarded=True)
        case=native.CompleteNativeGuards('runTest');case.folder=self.folder
        generate=identity.table_source
        def table(entries,registry=None,layouts=()):
            if any(isinstance(entry,dict) and entry.get('virtual_block') for entry in entries):
                layouts=[(OLD,BASE,len(variant['data']))]
            return generate(entries,registry,layouts)
        with patch.object(identity,'table_source',side_effect=table):
            return case.native([variant],PREPARE+body,original=original,
                extra_sources=case.dispatcher(original),optimization=optimization)

    def variant(self,data,functions=None,virtual=True,relocatable=True,guarded=True):
        result=native.program(data,'learned',functions,guarded=guarded,relocatable=relocatable)
        if virtual:
            for entry in result['entries']:entry['virtual_block']=True
        return result

    def test_new_virtual_base_executes_and_rechecks_late_bytes_without_cpu_side_effects(self):
        data=native.words(0xE101,*([9]*20),0xE007,0x000B,0x0009)
        for optimization in ('-O0','-O2'):
            with self.subTest(optimization=optimization):
                variant=self.variant(data)
                stats=self.run_program(variant,r'''
    CHECK(!phantom_learned_function(&c,key));
    CHECK(phantom_learned_virtual(&c,&key)==learned_func_8C010000&&key==0x8c010000u);
    CHECK(!memcmp(&c,&before,sizeof c));
    sh4_call_indirect(&c);CHECK(c.r[0]==7u&&c.r[1]==1u&&!unresolved_calls);
    c=before;key=0x8c090000u;c.ram[0x90000+40]^=255u;
    CHECK(!phantom_learned_virtual(&c,&key)&&key==0x8c090000u);
    CHECK(!memcmp(&c,&before,sizeof c));
    c.ram[0x90000+40]^=255u;
    CHECK(phantom_learned_virtual(&c,&key)==learned_func_8C010000);
''',optimization)
                self.assertGreater(stats['relocated_entries'],0)

    def test_unchanged_prefix_does_not_ignore_a_folded_literal(self):
        data=bytearray(native.words(0xD003,0x000B,0x0009,*([9]*5))+struct.pack('<I',0x12345678))
        variant=self.variant(bytes(data),{BASE:{'end':BASE+6}})
        self.run_program(variant,r'''
    CHECK(phantom_learned_virtual(&c,&key)==learned_func_8C010000);
    c.ram[0x90000+16]^=1u;key=0x8c090000u;
    CHECK(!phantom_learned_virtual(&c,&key)&&key==0x8c090000u);
    CHECK(!memcmp(&c,&before,sizeof c));
''')

    def test_direct_native_callee_is_still_in_the_complete_proof(self):
        data=bytearray(native.words(0xB01E,0x0009,0x000B,0x0009)+b'\x11'*56+
                       native.words(0xE007,0x000B,0x0009))
        variant=self.variant(bytes(data),{BASE:{'end':BASE+8},BASE+64:{'end':BASE+70}},guarded=False)
        self.run_program(variant,r'''
    CHECK(phantom_learned_virtual(&c,&key)==learned_func_8C010000);
    c.ram[0x90000+64]^=1u;key=0x8c090000u;
    CHECK(!phantom_learned_virtual(&c,&key)&&key==0x8c090000u);
    CHECK(!memcmp(&c,&before,sizeof c));
''')

    def test_alignment_mmu_asid_and_unmapped_contexts_cannot_reuse_code(self):
        variant=self.variant(native.words(0xE007,0x000B,0x0009))
        self.run_program(variant,r'''
    memmove(c.ram+0x90002,c.ram+0x90000,sizeof data_0);
    c.pc=0x01b90002u;SH4CPU aligned=c;
    CHECK(!phantom_learned_virtual(&c,&key)&&key==0x8c090000u);
    CHECK(!memcmp(&c,&aligned,sizeof c));
    memcpy(c.ram+0x90000,data_0,sizeof data_0);c=before;c.pteh=4u;SH4CPU asid=c;
    CHECK(!phantom_learned_virtual(&c,&key));CHECK(!memcmp(&c,&asid,sizeof c));
    c=before;c.mmucr=0;SH4CPU disabled=c;
    CHECK(!phantom_learned_virtual(&c,&key));CHECK(!memcmp(&c,&disabled,sizeof c));
    c=before;c.utlb_addr[0]=0;SH4CPU absent=c;
    CHECK(!phantom_learned_virtual(&c,&key));CHECK(!memcmp(&c,&absent,sizeof c));
    c=before;c.pc=0x8c090000u;SH4CPU physical=c;
    CHECK(!phantom_learned_virtual(&c,&key));CHECK(!memcmp(&c,&physical,sizeof c));
''')

    def test_nonvirtual_or_nonrelocatable_entries_do_not_opt_in(self):
        for virtual,relocatable in ((False,True),(True,False)):
            with self.subTest(virtual=virtual,relocatable=relocatable):
                variant=self.variant(native.words(0xE007,0x000B,0x0009),virtual=virtual,relocatable=relocatable)
                stats=self.run_program(variant,r'''
    CHECK(!phantom_learned_virtual(&c,&key)&&key==0x8c090000u);
    CHECK(!memcmp(&c,&before,sizeof c));
''')
                self.assertEqual(stats['relocated_entries'],0)


class Generation(unittest.TestCase):
    def test_legacy_signatures_cannot_claim_virtual_complete_proof(self):
        entries=[dict(address=BASE,name='legacy',guard='g',virtual_block=True)]
        guard=identity._legacy_guard(BASE,b'\x07\xe0\x0b\x00',b'\xff'*4)
        guard['relocatable']=True
        _,stats=identity.table_source(entries,dict(guards={'g':guard}),[(OLD,BASE,4)])
        self.assertEqual(stats['relocated_entries'],0)


if __name__=='__main__':unittest.main(verbosity=2)
