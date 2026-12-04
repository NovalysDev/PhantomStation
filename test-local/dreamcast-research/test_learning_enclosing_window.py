"""Trust a complete known program inside a larger RAM window, not surrounding bytes."""
from pathlib import Path
import tempfile,unittest
import apprentissage as module

def words(*ops):return b''.join(op.to_bytes(2,'little') for op in ops)

class EnclosingWindowProof(unittest.TestCase):
    def case(self,*,corrupt=False,outside=False,known_disc=True,truncated=False,near_end=False):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);run=root/'capture';run.mkdir()
            # A leaf without a conventional stack prologue: valid on disc,
            # deliberately rejected for an unproven arbitrary RAM window.
            code=words(*(0xE000+(index<<8)+index+1 for index in range(12)),0x000B,0x0009)
            if near_end:code=words(0x0009,0x0009,0x0009,0x0009)
            known={'base':0x8C004000,'data':code,'file':'synthetic-program.bin',
                   'targets':set(),'disc':known_disc}
            window=bytearray(b'\xff'*32+code+b'\xff'*32)
            if corrupt:window[32+len(code)-1]^=1
            if truncated:window=window[:-34]
            target=0x8C004000 if not outside else 0x8C003FE0
            if near_end:
                target=0x8C004004
                window[32+len(code):]=words(*([0x0009]*16))
            if outside:window[:8]=words(0xE001,0xE102,0xE203,0xE304)
            (run/'capture.bin').write_bytes(window)
            (run/'appels.txt').write_text(f'bloc {target:#x} 0x8C010000 0x8C003FE0 {len(window):#x} capture.bin fenetre\n',encoding='ascii')
            learned=module.Learned(root/'profile');learned.blocks=[known]
            added=learned.merge_run(run,0x8C020000)
            return added,known,learned.blocks,code
    def test_whole_known_program_inside_larger_window_retains_only_known_bytes(self):
        count,owner,blocks,code=self.case()
        self.assertEqual(count,1);self.assertEqual(owner['targets'],{0x8C004000})
        self.assertEqual(len(blocks),1);self.assertIs(blocks[0],owner)
        self.assertEqual(owner['data'],code);self.assertEqual(owner['base'],0x8C004000)
    def test_same_entry_prefix_but_other_program_byte_changed_is_rejected(self):
        self.assertEqual(self.case(corrupt=True)[0],0)
    def test_target_outside_known_program_does_not_inherit_disc_proof(self):
        self.assertEqual(self.case(outside=True)[0],0)
    def test_unproven_window_does_not_become_a_disc_program(self):
        self.assertEqual(self.case(known_disc=False)[0],0)
    def test_partial_known_program_is_not_sufficient_proof(self):
        self.assertEqual(self.case(truncated=True)[0],0)
    def test_entry_near_end_cannot_borrow_instructions_from_outside_program(self):
        self.assertEqual(self.case(near_end=True)[0],0)

if __name__=='__main__':unittest.main(verbosity=2)
