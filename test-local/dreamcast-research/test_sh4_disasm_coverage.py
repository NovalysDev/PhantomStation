"""SH-4 encodings used by code learning, IRQ stubs and kernel entry points.

Reference: Renesas SH-4 Software Manual rev6, section7.3 instruction tables.
The tests assemble synthetic instructions; no game data is used.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent/'dcrecomp/tools'))
from sh4_disasm import decode_sh4
from static_recompile import SH4Recompiler
from apprentissage import plausible_entry


class SH4DisassemblyCoverage(unittest.TestCase):
    def test_direct_and_predecrement_longword_store_are_distinct(self):
        for n in range(16):
            for m in range(16):
                self.assertEqual(decode_sh4(0x2002|(n<<8)|(m<<4),0)[:2],
                                 ('mov.l',f'r{m}, @r{n}'))
                self.assertEqual(decode_sh4(0x2006|(n<<8)|(m<<4),0)[:2],
                                 ('mov.l',f'r{m}, @-r{n}'))

    def test_control_register_memory_and_bank_forms(self):
        for n in range(16):
            for index,reg in enumerate(('sr','gbr','vbr','ssr','spc')):
                self.assertEqual(decode_sh4(0x4003|(n<<8)|(index<<4),0)[:2],
                                 ('stc.l',f'{reg}, @-r{n}'))
                self.assertEqual(decode_sh4(0x4007|(n<<8)|(index<<4),0)[:2],
                                 ('ldc.l',f'@r{n}+, {reg}'))
            for bank in range(8):
                self.assertEqual(decode_sh4(0x0082|(n<<8)|(bank<<4),0)[:2],
                                 ('stc',f'r{bank}_bank, r{n}'))
                self.assertEqual(decode_sh4(0x408E|(n<<8)|(bank<<4),0)[:2],
                                 ('ldc',f'r{n}, r{bank}_bank'))

    def test_leaf_store_and_kernel_prologue_remain_learnable(self):
        for sequence in ((0xD347,0x9085,0x000B,0x2302),
                         (0x2FE6,0x4F22,0x7FF4,0x2F52),
                         (0x2F06,0x2F16,0x4F03,0x0002)):
            data=b''.join(op.to_bytes(2,'little') for op in sequence)
            self.assertTrue(plausible_entry(data,0,True))

    def test_reserved_words_still_do_not_become_code(self):
        for opcode in (0x0000,0x0100,0x863D,0xFFFF):
            self.assertEqual(decode_sh4(opcode,0)[0],'.word')

    def test_every_emitter_supported_opcode_has_a_disassembly(self):
        compiler=SH4Recompiler(b'\x09\0'*8,0x8C010000)
        missing=[]
        for opcode in range(65536):
            native=compiler._recompile_instruction(opcode,0x8C010000)[0]
            if 'UNKNOWN:' not in native and decode_sh4(opcode,0x8C010000)[0]=='.word':
                missing.append(f'{opcode:04X}')
        self.assertEqual(missing,[])


if __name__=='__main__': unittest.main()
