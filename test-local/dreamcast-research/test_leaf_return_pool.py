"""Synthetic callable leaf after a proved PC-relative constant return."""
from pathlib import Path
import struct
import unittest
import apprentissage as learning

BASE = 0x01A11000
CANDIDATE = (0x6052, 0x882C, 0x8902, 0xD010, 0xA01C, 0x0009, 0xE203, 0x1521)


def sample(prefix=(0xD001, 0x000B, 0x0009, 0x0000), candidate=CANDIDATE):
    return struct.pack('<4HI8H', *prefix, 0x80004005, *candidate)


class LeafReturnPool(unittest.TestCase):
    def test_exact_pc_literal_proves_the_next_aligned_leaf(self):
        self.assertTrue(learning.plausible_entry(sample(), 12, False, BASE))

    def test_virtual_address_is_required_for_the_pc_relative_proof(self):
        self.assertFalse(learning.plausible_entry(sample(), 12, False))

    def test_wrong_literal_reference_cannot_make_data_executable(self):
        for opcode in (0xD000, 0xD002, 0xD101, 0x9001):
            with self.subTest(opcode=opcode):
                self.assertFalse(learning.plausible_entry(sample((opcode,0xB,9,0)),12,False,BASE))

    def test_return_delay_and_alignment_padding_are_required(self):
        for prefix in ((0xD001,9,9,0), (0xD001,0xB,0xA001,0), (0xD001,0xB,9,0x1234)):
            with self.subTest(prefix=prefix):
                self.assertFalse(learning.plausible_entry(sample(prefix),12,False,BASE))

    def test_candidate_invalid_words_truncation_and_bad_alignment_are_rejected(self):
        for opcode in (0,0xFFFF,0xF7FF):
            with self.subTest(opcode=opcode):
                self.assertFalse(learning.plausible_entry(sample(candidate=(opcode,)+CANDIDATE[1:]),12,False,BASE))
        self.assertFalse(learning.plausible_entry(sample()[:-2],12,False,BASE))
        self.assertFalse(learning.plausible_entry(sample(),12,False,BASE+2))

    def test_nonliteral_preceding_a_leaf_is_not_sufficient(self):
        self.assertFalse(learning.plausible_entry(b'\x11\x11'*6+struct.pack('<8H',*CANDIDATE),12,False,BASE))


if __name__ == '__main__': unittest.main(verbosity=2)
