"""Synthetic startup loops: identify copied code without executing a game."""
import struct
import unittest

from bootstrap_copies import copied_bootstraps, seed_copied_boot


def word_copy(source_end=True):
    data = bytearray(0x200)
    # Three literal loads: src r0, dst r2, upper bound r1. Different RAM aliases
    # are intentional, as on real cached/uncached bootstrap copies.
    words = [0xD00F, 0xD210, 0xD110, 0x6302, 0x2232, 0x7004, 0x7204,
             0x3100 if source_end else 0x3127, 0x8BF9 if source_end else 0x89F9,
             0xD013, 0x402B, 0x0009]
    struct.pack_into('<' + 'H' * len(words), data, 0, *words)
    struct.pack_into('<III', data, 0x40, 0xAC010100, 0x8C004000,
                     0x8C010140 if source_end else 0x8C004040)
    struct.pack_into('<I', data, 0x60, 0xAC004010)
    # The copied code is exactly these bytes, including an entry beyond base.
    struct.pack_into('<4H', data, 0x100, 0xE003, 0x000B, 0x0009, 0x0009)
    struct.pack_into('<4H', data, 0x110, 0xE007, 0x000B, 0x0009, 0x0009)
    return data


class BootCopies(unittest.TestCase):
    def test_source_bound_copy_and_uncached_jump(self):
        data = word_copy()
        copies = copied_bootstraps(bytes(data))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].source, 0x8C010100)
        self.assertEqual(copies[0].destination, 0x8C004000)
        self.assertEqual(copies[0].data, bytes(data[0x100:0x140]))
        self.assertEqual(copies[0].entries, {0x8C004000, 0x8C004010})

    def test_destination_upper_bound_copy(self):
        copies = copied_bootstraps(bytes(word_copy(source_end=False)))
        self.assertEqual(len(copies), 1)
        self.assertEqual(len(copies[0].data), 0x40)

    def test_mova_displacement_jump_uses_the_copied_address(self):
        data = word_copy()
        # Like Shenmue: MOV.L displacement,R2; MOVA,R0; MOV.L P2,R3;
        # ADD R0,R2; MOV R2,R1; OR R3,R1; JMP @R1, NOP.
        struct.pack_into('<8H', data, 0x100, 0xD20B, 0xC700, 0xD30B,
                         0x320C, 0x6123, 0x213B, 0x412B, 0x0009)
        struct.pack_into('<II', data, 0x130, 0x1C, 0xA0000000)
        copy = copied_bootstraps(bytes(data))[0]
        self.assertIn(0x8C004020, copy.entries)

    def test_unproved_or_out_of_bounds_copy_rejected(self):
        for offset, value in [(16, 0x8BF8), (8, 0x2242), (0x44, 0x8C000000),
                              (0x48, 0x8C020000)]:
            with self.subTest(offset=offset):
                data = word_copy()
                struct.pack_into('<I' if offset >= 0x40 else '<H', data, offset, value)
                self.assertEqual(copied_bootstraps(bytes(data)), [])

    def test_profile_merge_is_stable_and_preserves_existing_entries(self):
        class Profile:
            blocks = []
        profile = Profile()
        data = bytes(word_copy())
        self.assertEqual(seed_copied_boot(profile, data), 2)
        owner = profile.blocks[0]
        owner['targets'].add(0x8C004020)
        self.assertEqual(seed_copied_boot(profile, data), 0)
        self.assertEqual(len(profile.blocks), 1)
        self.assertEqual(owner['targets'], {0x8C004000, 0x8C004010, 0x8C004020})
        self.assertTrue(owner['disc'])
        self.assertRegex(owner['file'], r'^bloc-[0-9a-f]{12}\.bin$')


if __name__ == '__main__':
    unittest.main()
