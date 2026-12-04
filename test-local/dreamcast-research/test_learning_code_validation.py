"""Reject non-code disc targets without rejecting tiny SH-4 leaves."""
import unittest
import tempfile
from pathlib import Path
from apprentissage import Learned, plausible_entry

def words(*ops):
    return b''.join(op.to_bytes(2, 'little') for op in ops)

class LearningCodeValidation(unittest.TestCase):
    def test_disc_origin_does_not_make_an_invalid_instruction_code(self):
        self.assertFalse(plausible_entry(words(0xE007,0xE108,0xE209,0x0100,0x0009),0,True))

    def test_small_leaf_stops_before_its_literal_pool(self):
        self.assertTrue(plausible_entry(words(0xE007,0x000B,0x0009,0xFFFF),0,True))
        self.assertTrue(plausible_entry(words(0x000B,0x0009),0,True))

    def test_tail_jump_requires_a_valid_delay_slot(self):
        self.assertTrue(plausible_entry(words(0x412B,0x0009,0x0100,0xFFFF),0,True))
        self.assertFalse(plausible_entry(words(0x412B,0x0100,0x0009,0x0009),0,True))

    def test_prologue_and_conditional_code_remain_eligible(self):
        self.assertTrue(plausible_entry(words(0x4F22,0x2FE6,0x6EF3,0x7FF0),0,True))
        self.assertTrue(plausible_entry(words(0xE007,0x8800,0x8BFC,0x0009),0,True))

    def test_outside_or_odd_offset_is_not_an_entry(self):
        data=words(0x0009,0x0009,0x000B,0x0009)
        for offset in (-2,1,len(data),len(data)-2):
            with self.subTest(offset=offset): self.assertFalse(plausible_entry(data,offset,True))

    def test_window_still_requires_a_function_shape(self):
        self.assertFalse(plausible_entry(words(0xE007,0xE108,0xE209,0xE30A),0,False))
        self.assertTrue(plausible_entry(words(0x4F22,0x2FE6,0x6EF3,0x7FF0),0,False))

class DirectWindowProof(unittest.TestCase):
    def check_window(self, corrupt):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            run=root/'run';run.mkdir()
            learned=Learned(root/'cache')
            original=words(0xE001,0xE102,0xE203,0xE304)*8
            learned.blocks=[{'base':0x8C300000,'data':original,'file':'synthetic.bin',
                             'targets':{0x8C300000},'disc':True}]
            window=bytearray(original[32:96])
            if corrupt: window[40:42]=words(0xE405)
            (run/'bloc-000.bin').write_bytes(window)
            (run/'appels.txt').write_text(f'bloc 0x8C300020 0x8C010100 0x8C300020 0x{len(window):X} bloc-000.bin fenetre\n',encoding='ascii')
            count=learned.merge_run(run,0x8C020000)
            return count,learned.blocks[0]['targets']

    def test_direct_import_rejects_a_partial_signature_match(self):
        count,targets=self.check_window(True)
        self.assertEqual(count,0)
        self.assertNotIn(0x8C300020,targets)

    def test_direct_import_preserves_a_proven_return_without_prologue(self):
        count,targets=self.check_window(False)
        self.assertEqual(count,1)
        self.assertIn(0x8C300020,targets)

if __name__ == '__main__': unittest.main()
