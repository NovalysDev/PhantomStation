"""Proof unions must never erase existing named-code authority at the bound."""
from pathlib import Path
import hashlib
import json
import os
import struct
import tempfile
import types
import unittest
from unittest.mock import patch
import zipfile
import apprentissage as learning
import wince_loaded_modules as wince
from test_wince_loaded_modules import fixture, off, TEXT, VA, RDATA

ROOT=Path(os.environ.get('PHANTOM_PROOF_LIMIT_ROOT',Path(__file__).resolve().parents[2]))
WORK=ROOT/'work/reprise-20261205/proof-limit-tests'
CODE=bytes.fromhex('425741567636038b7836636500a009000b000900')
FIRST,SECOND,THIRD=0x2c,0x22c,0x42c


def sha(data):return hashlib.sha256(data).hexdigest()


class ProofLimits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw=fixture()
        for offset in (FIRST,SECOND,THIRD):
            raw[off(TEXT)+offset-8:off(TEXT)+offset]=bytes.fromhex('01e002e103e204e3')
            raw[off(TEXT)+offset:off(TEXT)+offset+len(CODE)]=CODE
        cls.code=bytes(raw[off(TEXT):off(TEXT)+0x1800])
        def proof(counter,target=FIRST):
            raw[:4]=counter.to_bytes(4,'little')
            struct.pack_into('<I',raw,off(RDATA)+0x140,0x1000+target)
            manifest,blobs=wince.snapshot(raw)
            found=wince.replay(manifest,blobs)
            assert found.error is None
            digest=sha(wince._encode(manifest))
            return digest,(manifest,blobs,found)
        cls.old=dict(proof(i) for i in range(1,129))
        cls.incoming=dict([proof(129,SECOND),proof(130,THIRD)])
        cls.no_op=dict([proof(0)])

    def setUp(self):
        WORK.mkdir(parents=True,exist_ok=True)
        self.temporary=tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name);self.cache=self.root/'cache';self.run=self.root/'run';self.run.mkdir()
        self.state=learning.Learned(self.cache)
        self.block=dict(base=TEXT,virtuel=VA+0x1000,data=self.code,
                        file=learning._nom_bloc(TEXT,self.code,VA+0x1000),disc=False,
                        targets={TEXT+FIRST,TEXT+0x100})
        self.state.blocks=[self.block]
        self.state.wince_proofs=dict(self.old)
        self.state.save()
        self.assertIn(TEXT+FIRST,learning.Learned(self.cache).blocks[0]['targets'])

    def files(self):
        return {p.relative_to(self.cache).as_posix():sha(p.read_bytes())
                for p in self.cache.rglob('*') if p.is_file()}

    def pointer(self,proofs):
        for digest,(manifest,blobs,_found) in proofs.items():
            self.assertEqual(wince._save(self.run,manifest,blobs),digest)
        (self.run/wince.RUN_MANIFEST).write_bytes(wince._encode(dict(
            format='phantom-wince-module-run-v1',proofs=list(proofs))))

    def merge(self):
        return wince.merge_capture(self.state,self.run,learning._nom_bloc,learning.MAX_BLOCK_TARGETS)

    def reduce(self,count):
        self.state.wince_proofs=dict(list(self.old.items())[:count]);self.state.save()

    def test_128_existing_plus_new_proof_rejects_before_targets_or_files(self):
        self.pointer(dict(list(self.incoming.items())[:1]));before=self.files()
        with self.assertRaises(wince.InvalidLayout):self.merge()
        self.assertEqual(self.files(),before)
        self.assertEqual(len(self.state.wince_proofs),128)
        self.assertNotIn(TEXT+SECOND,self.block['targets'])
        self.assertIn(TEXT+FIRST,learning.Learned(self.cache).blocks[0]['targets'])

    def test_127_plus_two_needed_proofs_rejects_whole_merge(self):
        self.reduce(127);self.pointer(self.incoming);before=self.files()
        with self.assertRaises(wince.InvalidLayout):self.merge()
        self.assertEqual(self.files(),before)
        self.assertEqual(self.block['targets'],{TEXT+FIRST,TEXT+0x100})
        self.assertEqual(len(self.state.wince_proofs),127)

    def test_new_code_block_is_not_published_when_its_proof_overflows(self):
        raw=fixture();raw[off(TEXT):off(TEXT)+len(self.code)]=self.code
        raw[off(TEXT)+0x1000]^=1
        manifest,blobs=wince.snapshot(raw);found=wince.replay(manifest,blobs)
        self.assertIsNone(found.error)
        digest=sha(wince._encode(manifest))
        self.pointer({digest:(manifest,blobs,found)});before=self.files()
        with self.assertRaises(wince.InvalidLayout):
            wince.merge_capture(self.state,self.run,learning._nom_bloc,learning.MAX_BLOCK_TARGETS,boot_code=b'synthetic non-ROM')
        self.assertEqual(self.files(),before)
        self.assertEqual(len(self.state.blocks),1)
        self.assertEqual(self.state.blocks[0],self.block)

    def test_127_plus_one_reaches_exact_limit_and_survives_reload(self):
        self.reduce(127);self.pointer(dict(list(self.incoming.items())[:1]))
        self.assertEqual(self.merge(),1)
        self.assertEqual(len(self.state.wince_proofs),128)
        self.assertIn(TEXT+SECOND,self.block['targets'])
        self.state.save();loaded=learning.Learned(self.cache)
        self.assertEqual(len(loaded.wince_proofs),128)
        self.assertTrue({TEXT+FIRST,TEXT+SECOND}<=loaded.blocks[0]['targets'])

    def test_redundant_snapshot_at_full_limit_is_still_idempotent(self):
        self.pointer(self.no_op);before=self.files()
        self.assertEqual(self.merge(),0)
        self.assertEqual(self.files(),before)
        self.assertEqual(len(self.state.wince_proofs),128)

    def test_internal_save_overflow_raises_without_erasing_old_profile(self):
        before=self.files();self.state.wince_proofs.update(dict(list(self.incoming.items())[:1]))
        with self.assertRaises(wince.InvalidLayout):self.state.save()
        self.assertEqual(self.files(),before)
        self.assertEqual(len(self.state.wince_proofs),129)
        loaded=learning.Learned(self.cache)
        self.assertEqual(len(loaded.wince_proofs),128)
        self.assertIn(TEXT+FIRST,loaded.blocks[0]['targets'])

    def package(self):
        incoming=dict(list(self.incoming.items())[:1]);self.pointer(incoming)
        metadata=dict(principal=['0x8C010100'],wince_proofs=list(incoming),blocs=[dict(
            base=hex(TEXT),virtuel=hex(VA+0x1000),taille=len(self.code),fichier=self.block['file'],
            source='fenetre',cibles=[hex(TEXT+SECOND),hex(TEXT+0x100)])])
        path=self.root/'game.zip'
        with zipfile.ZipFile(path,'w') as archive:
            archive.writestr('apprentissage/disque.txt','a'*40)
            archive.writestr('apprentissage/profil.json',json.dumps(metadata))
            archive.writestr('apprentissage/'+self.block['file'],self.code)
            for source,name in wince.proof_files(self.run,list(incoming)):archive.write(source,name)
        return path,incoming

    def test_zip_overflow_rejects_before_main_targets_or_proof_writes(self):
        package,_incoming=self.package();before=self.files()
        with self.assertRaises(wince.InvalidLayout):learning.fusionner_paquet(self.state,package,'a'*40)
        self.assertEqual(self.files(),before)
        self.assertEqual(self.state.main,set())
        self.assertEqual(self.block['targets'],{TEXT+FIRST,TEXT+0x100})
        self.assertEqual(len(self.state.wince_proofs),128)

    def test_zip_dry_replay_does_not_create_destination(self):
        package,incoming=self.package();destination=self.root/'not-created'
        with zipfile.ZipFile(package) as archive:
            proofs=wince.zip_proofs(archive,list(incoming),destination,persist=False)
        self.assertEqual(set(proofs),set(incoming))
        self.assertFalse(destination.exists())

    def test_retry_overflow_is_not_progress_and_changes_no_cache_file(self):
        self.pointer(dict(list(self.incoming.items())[:1]));before=self.files()
        (self.run/'bloc-000.bin').write_bytes(self.code)
        (self.run/'appels.txt').write_text(
            f'bloc 0x{TEXT+SECOND:08X} 0x00062498 0x{TEXT:08X} 0x00001800 bloc-000.bin fenetre 0x{VA+0x1000:08X}\n',encoding='ascii')
        boot=self.root/'boot.bin';boot.write_bytes(b'boot')
        layout=types.SimpleNamespace(raw_sha1='a'*40,code=b'\0'*256)
        with patch('wince_boot.split_boot',return_value=layout),patch.object(learning,'cache_root',return_value=self.cache):
            self.assertEqual(learning._learning_progress_after_error(self.run,boot),0)
        self.assertEqual(self.files(),before)


if __name__=='__main__':unittest.main()
