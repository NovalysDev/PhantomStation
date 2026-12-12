"""Candidate/confirmation keeps named code without broadening RAM trust."""
import hashlib
import json
import os
import struct
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

LAB=Path(__file__).resolve().parent
sys.path[:0]=[str(LAB),str(LAB.parents[1])]
import apprentissage as learning
import phantom_dc_autolearn as candidates
import wince_loaded_modules as wince
from test_wince_loaded_modules import fixture,TEXT,VA,TH,off


class CandidateProofTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='wince-candidate-')
        self.root=Path(self.temp.name)
        self.env=patch.dict(os.environ,{'LOCALAPPDATA':str(self.root/'local')})
        self.env.start()
        self.run=self.root/'run';self.run.mkdir()
        raw=fixture()
        # A named leaf without a conventional prologue/padding boundary.
        # It returns after more than the heuristic's initial eight words.
        raw[off(TEXT)+0x1c:off(TEXT)+0x2c]=b'\x01\xe2'*8
        raw[off(TEXT)+0x2c:off(TEXT)+0x40]=b'\x03\x61'*8+b'\x0b\x00\x09\x00'
        ram=self.root/'ram.bin';ram.write_bytes(raw)
        self.assertEqual(wince.capture_ram(ram,self.run),1)
        self.learned=learning.Learned(self.root/'source')
        self.assertGreater(wince.merge_capture(self.learned,self.run,learning._nom_bloc,
            learning.MAX_BLOCK_TARGETS,boot_code=b'synthetic non-ROM'),0)
        self.learned.save()
        self.target=TEXT+0x2c
        self.assertFalse(learning.plausible_entry(self.learned.blocks[0]['data'],0x2c,False,VA+0x1000))
        self.game={'platform':'DC','id':'a'*32}
        self.boot='b'*40

    def tearDown(self):
        self.env.stop();self.temp.cleanup()

    def snapshot(self):
        destination=self.root/'snapshot'
        candidates._snapshot_profile(learning.Learned(self.learned.root),destination)
        return destination

    def test_snapshot_stage_confirmation_and_reload_keep_specific_authority(self):
        snapshot=self.snapshot();candidates._check_snapshot(snapshot)
        stage=self.root/'stage';stage.mkdir()
        candidates._copy_learning_files(snapshot,stage)
        candidates._check_snapshot(stage)
        candidates._merge_confirmed_profile(self.game,stage,self.boot)
        actual=candidates._local()/'Dreamcast-apprentissage'/self.boot
        loaded=learning.Learned(actual)
        self.assertIn(self.target,loaded.blocks[0]['targets'])
        self.assertFalse(loaded.blocks[0]['disc'])
        before=(actual/'profil.json').read_bytes()
        candidates._merge_confirmed_profile(self.game,stage,self.boot)
        self.assertEqual((actual/'profil.json').read_bytes(),before)

    def test_confirmation_preserves_later_main_discoveries_and_referenced_proof(self):
        snapshot=self.snapshot()
        candidates._merge_confirmed_profile(self.game,snapshot,self.boot)
        actual=candidates._local()/'Dreamcast-apprentissage'/self.boot
        current=learning.Learned(actual);current.main.add(0x8c010100);current.save()
        candidates._merge_confirmed_profile(self.game,snapshot,self.boot)
        after=learning.Learned(actual)
        self.assertIn(0x8c010100,after.main)
        self.assertIn(self.target,after.blocks[0]['targets'])
        self.assertEqual(set(after.wince_proofs),set(self.learned.wince_proofs))

    def test_tampered_chunk_refused_before_profile_is_published(self):
        snapshot=self.snapshot()
        chunk=next(snapshot.glob('wince-chunk-*.bin'))
        raw=bytearray(chunk.read_bytes());raw[0]^=1;chunk.write_bytes(raw)
        with self.assertRaises(ValueError):candidates._check_snapshot(snapshot)
        with self.assertRaises(ValueError):candidates._merge_confirmed_profile(self.game,snapshot,self.boot)
        self.assertFalse((candidates._local()/'Dreamcast-apprentissage'/self.boot/'profil.json').exists())

    def test_missing_proof_cannot_make_leaf_silently_disappear(self):
        snapshot=self.snapshot();next(snapshot.glob('wince-proof-*.json')).unlink()
        with self.assertRaises(ValueError):candidates._check_snapshot(snapshot)

    def test_non_object_profile_is_refused_as_invalid_input(self):
        snapshot=self.snapshot()
        for value in ([],42,None):
            with self.subTest(value=value):
                (snapshot/'profil.json').write_text(json.dumps(value))
                with self.assertRaises(ValueError):candidates._check_snapshot(snapshot)

    def test_unreferenced_or_unknown_file_refused(self):
        snapshot=self.snapshot()
        extra=snapshot/('wince-chunk-'+'f'*64+'.bin');extra.write_bytes(b'unknown')
        with self.assertRaises(ValueError):candidates._check_snapshot(snapshot)
        extra.unlink();(snapshot/'unexpected.txt').write_text('unexpected')
        with self.assertRaises(ValueError):candidates._check_snapshot(snapshot)

    def test_rejected_corrupt_snapshot_can_be_checked_for_safe_owned_cleanup(self):
        snapshot=self.snapshot();chunk=next(snapshot.glob('wince-chunk-*.bin'));chunk.write_bytes(b'broken')
        candidates._check_snapshot(snapshot,validate_proofs=False)
        with self.assertRaises(ValueError):candidates._check_snapshot(snapshot)

    def test_existing_conflicting_chunk_does_not_replace_old_profile(self):
        snapshot=self.snapshot();candidates._merge_confirmed_profile(self.game,snapshot,self.boot)
        actual=candidates._local()/'Dreamcast-apprentissage'/self.boot
        before=(actual/'profil.json').read_bytes()
        next(actual.glob('wince-chunk-*.bin')).write_bytes(b'broken')
        with self.assertRaises(ValueError):candidates._merge_confirmed_profile(self.game,snapshot,self.boot)
        self.assertEqual((actual/'profil.json').read_bytes(),before)

    def test_virtual_layout_conflict_preserves_confirmed_profile(self):
        snapshot=self.snapshot();candidates._merge_confirmed_profile(self.game,snapshot,self.boot)
        actual=candidates._local()/'Dreamcast-apprentissage'/self.boot
        before=(actual/'profil.json').read_bytes()
        path=snapshot/'profil.json';data=json.loads(path.read_text())
        data['blocs'][0]['virtuel']=hex(int(data['blocs'][0]['virtuel'],16)+0x1000)
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):candidates._merge_confirmed_profile(self.game,snapshot,self.boot)
        self.assertEqual((actual/'profil.json').read_bytes(),before)

    def test_proof_union_overflow_is_refused_before_any_file_or_profile_change(self):
        snapshot=self.snapshot();candidates._merge_confirmed_profile(self.game,snapshot,self.boot)
        actual=candidates._local()/'Dreamcast-apprentissage'/self.boot
        current=learning.Learned(actual)
        raw=bytearray((self.root/'ram.bin').read_bytes())
        for i in range(1,128):
            struct.pack_into('<I',raw,off(TH)+20,0x21|(i<<8))
            manifest,blobs=wince.snapshot(raw)
            digest=wince._save(actual,manifest,blobs)
            current.wince_proofs[digest]=(manifest,tuple(blobs),wince.replay(manifest,blobs))
        current.save();self.assertEqual(len(current.wince_proofs),128)
        struct.pack_into('<I',raw,off(TH)+20,0x21|(128<<8))
        run=self.root/'next-run';run.mkdir();ram=self.root/'next-ram.bin';ram.write_bytes(raw)
        self.assertEqual(wince.capture_ram(ram,run),1)
        incoming=learning.Learned(self.root/'next-profile')
        self.assertGreater(wince.merge_capture(incoming,run,learning._nom_bloc,
            learning.MAX_BLOCK_TARGETS,boot_code=b'synthetic non-ROM'),0)
        extra=self.root/'overflow-candidate';candidates._snapshot_profile(incoming,extra)
        before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in actual.iterdir()}
        with self.assertRaises(ValueError):candidates._merge_confirmed_profile(self.game,extra,self.boot)
        after={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in actual.iterdir()}
        self.assertEqual(after,before)
        loaded=learning.Learned(actual)
        self.assertEqual(len(loaded.wince_proofs),128)
        self.assertIn(self.target,loaded.blocks[0]['targets'])


if __name__=='__main__':unittest.main()
