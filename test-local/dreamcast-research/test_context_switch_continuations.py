"""Byte-pattern and static-call tests; no engine or C build is started."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / 'dcrecomp/tools'))
import static_recompile as sr
from static_recompile import (_CALLBACK_CONTEXT, callback_context_ranges,
                              callback_context_continuations)


class CallbackContextTests(unittest.TestCase):
    base = 0x8C010000

    def fixture(self):
        data = bytearray(b'\x09\x00' * 0x200)

        def word(off, value):
            struct.pack_into('<H', data, off, value)

        def literal_load(off, register, pool, value):
            disp = (pool - ((off + 4) & ~3)) // 4
            word(off, 0xD000 | register << 8 | disp)
            struct.pack_into('<I', data, pool, value)

        def call(off, pool, target, register=1):
            literal_load(off, register, pool, self.base + target)
            word(off + 2, 0x400B | register << 8)
            word(off + 8, 0x000B)

        for i, op in enumerate(_CALLBACK_CONTEXT):
            word(0x100 + i * 2, op or 0xD100)
        literal_load(0x100 + 14 * 2, 1, 0x200, 0x0C2C19B4)
        literal_load(0x100 + 21 * 2, 2, 0x204, 0x0C2C19BC)
        literal_load(0x100 + 27 * 2, 1, 0x208, 0x0C2C19B4)
        call(0x10, 0x300, 0x100)  # direct coroutine caller, return 0x16
        call(0x30, 0x304, 0x10)   # caller's caller, return 0x36
        word(0x50, 0xA000 | (((0x10 - 0x50 - 4) // 2) & 0xFFF))  # tail wrapper
        call(0x70, 0x308, 0x50)   # caller of tail wrapper, return 0x76
        call(0x90, 0x30C, 0xC0)   # unrelated call, return 0x96
        word(0xC0, 0x000B)
        # An unreachable apparent call after RTS must not be followed.
        call(0xA0, 0x310, 0x100)
        compiler = sr.SH4Recompiler(bytes(data), self.base)
        compiler.functions = {self.base + lo: {'end': self.base + hi}
                              for lo, hi in ((0x10, 0x1C), (0x30, 0x3C), (0x50, 0x54),
                                  (0x70, 0x7C), (0x90, 0xAC), (0xC0, 0xC4),
                                  (0x100, 0x11A), (0x11A, 0x15A))}
        return data, compiler

    def test_full_abi_with_two_relocated_copies_of_saved_stack_literal(self):
        data, _ = self.fixture()
        self.assertEqual(callback_context_ranges(bytes(data), self.base),
                         [(self.base + 0x100, self.base + 0x15A)])
        self.assertEqual(callback_context_ranges(bytes(data), 0x8C050000),
                         [(0x8C050100, 0x8C05015A)])

    def test_every_fixed_instruction_is_required(self):
        original, _ = self.fixture()
        for index, expected in enumerate(_CALLBACK_CONTEXT):
            if expected is None:
                continue
            data = original.copy()
            struct.pack_into('<H', data, 0x100 + index * 2, expected ^ 1)
            with self.subTest(index=index):
                self.assertEqual(callback_context_ranges(bytes(data), self.base), [])

    def test_restore_must_use_same_ram_slot_and_load_registers_must_match(self):
        original, _ = self.fixture()
        for off, value, fmt in ((0x208, 0x0C2C19C0, '<I'), (0x200, 0xFFFFFFFF, '<I'),
                                (0x100 + 14 * 2, 0xD200, '<H')):
            data = original.copy()
            struct.pack_into(fmt, data, off, value)
            with self.subTest(off=off):
                self.assertEqual(callback_context_ranges(bytes(data), self.base), [])

    def test_direct_and_transitive_callers_without_tail_or_dead_code_returns(self):
        _, compiler = self.fixture()
        self.assertEqual(callback_context_continuations(compiler),
                         {self.base + 0x16, self.base + 0x36, self.base + 0x76})
        self.assertFalse(compiler._setjmp_like(self.base + 0x100))

    def test_unrecognized_context_does_not_expose_any_returns(self):
        data, compiler = self.fixture()
        struct.pack_into('<H', data, 0x100 + 16 * 2, 0x5F42)  # wrong context stack offset
        compiler.data = bytes(data)
        self.assertEqual(callback_context_continuations(compiler), set())

    def test_direct_bsr_callers_are_propagated(self):
        data, compiler = self.fixture()
        disp = ((0x10 - 0x30 - 4) // 2) & 0xFFF
        struct.pack_into('<HH', data, 0x30, 0xB000 | disp, 0x0009)
        compiler.data = bytes(data)
        self.assertEqual(callback_context_continuations(compiler),
                         {self.base + 0x16, self.base + 0x34, self.base + 0x76})


if __name__ == '__main__':
    unittest.main(verbosity=2)
