"""Named WinCE leaf authority survives learning, reload and portable packages.

Synthetic RAM only. The leaf has no ordinary prologue and must remain rejected
without the full structural export/CODE proof. No native guard is weakened.
"""
from pathlib import Path
import copy
import hashlib
import json
import os
import struct
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch
import zipfile

import apprentissage as learning
import wince_loaded_modules as wince
from test_wince_loaded_modules import fixture, off, TEXT, VA, BLOCK

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'work/reprise-20261205/wince-export-tests'
LEAF = 0x2c
OTHER = 0x22c
LEAF_CODE = bytes.fromhex('425741567636038b7836636500a009000b000900')


class ExportPersistence(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.run = self.root / 'run'
        self.run.mkdir()
        self.cache = self.root / 'cache'
        self.ram = fixture()
        for offset in (LEAF, OTHER):
            self.ram[off(TEXT)+offset-8:off(TEXT)+offset] = bytes.fromhex('01e002e103e204e3')
            self.ram[off(TEXT)+offset:off(TEXT)+offset+len(LEAF_CODE)] = LEAF_CODE
        data = bytes(self.ram[off(TEXT):off(TEXT)+0x1800])
        self.block = dict(base=TEXT, virtuel=VA+0x1000, data=data, targets={TEXT+0x100},
                          file=learning._nom_bloc(TEXT, data, VA+0x1000), disc=False)
        self.learned = learning.Learned(self.cache)
        self.learned.blocks = [copy.deepcopy(self.block)]
        self.learned.save()
        self.assertFalse(learning.plausible_entry(data, LEAF, False, VA+0x1000))
        self.assertFalse(learning.plausible_entry(data, OTHER, False, VA+0x1000))

    def capture(self, *, moved=False):
        base = TEXT
        if moved:
            base = 0x8c330000
            data = self.block['data']
            self.ram[off(base):off(base)+len(data)] = data
            for page in (1, 2):
                struct.pack_into('<I', self.ram, off(BLOCK)+12+page*4,
                                 ((base+(page-1)*0x1000)&0x1fffffff)|0x159)
        memory = self.root / 'ram.bin'
        memory.write_bytes(self.ram)
        self.assertEqual(wince.capture_ram(memory, self.run), 1)
        (self.run/'bloc-000.bin').write_bytes(self.block['data'])
        (self.run/'appels.txt').write_text(
            f'bloc 0x{base+LEAF:08X} 0x00062498 0x{base:08X} 0x00001800 bloc-000.bin fenetre 0x{VA+0x1000:08X}\n',
            encoding='ascii')
        return base

    def merge(self):
        self.capture()
        self.assertEqual(self.learned.merge_run(self.run, 0x8c020000), 1)
        self.learned.save()
        self.assertTrue(self.learned.wince_proofs)
        return learning.Learned(self.cache)

    def files(self):
        return {p.relative_to(self.cache).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.cache.rglob('*') if p.is_file()}

    def test_exact_named_leaf_persists_without_promoting_other_code_or_confidence(self):
        loaded = self.merge()
        self.assertEqual(len(loaded.blocks), 1)
        block = loaded.blocks[0]
        self.assertFalse(block['disc'])
        self.assertIn(TEXT+LEAF, block['targets'])
        block['targets'].add(TEXT+OTHER)
        loaded.save()
        again = learning.Learned(self.cache)
        self.assertIn(TEXT+LEAF, again.blocks[0]['targets'])
        self.assertNotIn(TEXT+OTHER, again.blocks[0]['targets'])
        self.assertFalse(learning.plausible_entry(block['data'], LEAF, False, block['virtuel']))

    def test_proof_missing_or_untrusted_target_metadata_cannot_bypass_filter(self):
        self.merge()
        path = self.cache/'profil.json'
        state = json.loads(path.read_bytes())
        state['wince_proofs'] = ['f'*64]
        state['exports'] = [f'0x{TEXT+LEAF:08X}']
        state['blocs'][0]['named_targets'] = [f'0x{TEXT+LEAF:08X}']
        path.write_text(json.dumps(state), encoding='utf-8')
        loaded = learning.Learned(self.cache)
        self.assertNotIn(TEXT+LEAF, loaded.blocks[0]['targets'])
        self.assertFalse(loaded.blocks[0]['disc'])

    def test_far_code_mutation_invalidates_full_section_even_with_same_leaf_prefix(self):
        self.merge()
        path = self.cache/self.block['file']
        data = bytearray(path.read_bytes())
        data[0x1000] ^= 1
        path.write_bytes(data)
        loaded = learning.Learned(self.cache)
        self.assertNotIn(TEXT+LEAF, loaded.blocks[0]['targets'])

    def test_self_hashed_manifest_cannot_invent_section_bounds_or_export_offsets(self):
        self.merge()
        state_path = self.cache/'profil.json'
        original = json.loads(state_path.read_bytes())
        digest = original['wince_proofs'][0]
        manifest = json.loads((self.cache/wince._proof_name(digest)).read_bytes())
        for mutation in ('section', 'target'):
            with self.subTest(mutation=mutation):
                bad = copy.deepcopy(manifest)
                if mutation == 'section':
                    bad['modules'][0]['sections'][0]['length'] -= 2
                else:
                    entry = next(e for e in bad['modules'][0]['entries'] if e['live']==VA+0x1000+LEAF)
                    entry['live'] = VA+0x1000+OTHER
                encoded = wince._encode(bad)
                new_digest = hashlib.sha256(encoded).hexdigest()
                (self.cache/wince._proof_name(new_digest)).write_bytes(encoded)
                state = copy.deepcopy(original)
                state['wince_proofs'] = [new_digest]
                state_path.write_text(json.dumps(state), encoding='utf-8')
                loaded = learning.Learned(self.cache)
                self.assertNotIn(TEXT+LEAF, loaded.blocks[0]['targets'])
                self.assertEqual(loaded.wince_proofs, {})

    def test_chunk_hash_mutation_removes_only_named_exception(self):
        loaded = self.merge()
        manifest = next(iter(loaded.wince_proofs.values()))[0]
        chunk = self.cache/wince._chunk_name(manifest['chunks'][0]['sha256'])
        data = bytearray(chunk.read_bytes()); data[0] ^= 1; chunk.write_bytes(data)
        loaded = learning.Learned(self.cache)
        self.assertNotIn(TEXT+LEAF, loaded.blocks[0]['targets'])
        self.assertIn(TEXT+0x100, loaded.blocks[0]['targets'])

    def test_merge_and_reload_are_idempotent(self):
        loaded = self.merge()
        before = self.files()
        self.assertEqual(loaded.merge_run(self.run, 0x8c020000), 0)
        loaded.save()
        self.assertEqual(self.files(), before)
        self.assertEqual(learning.Learned(self.cache).blocks, loaded.blocks)

    def test_physical_relocation_projects_existing_block_without_clone(self):
        moved = self.capture(moved=True)
        self.assertNotEqual(moved, TEXT)
        self.assertTrue(learning._valid_learning_records(self.run, b'', self.learned.blocks))
        self.assertEqual(self.learned.merge_run(self.run, 0x8c020000), 1)
        self.assertEqual(len(self.learned.blocks), 1)
        self.assertEqual(self.learned.blocks[0]['file'], self.block['file'])
        self.assertIn(TEXT+LEAF, self.learned.blocks[0]['targets'])
        self.assertFalse(self.learned.blocks[0]['disc'])

    def test_error_progress_replays_proof_without_writing_real_cache(self):
        self.capture()
        before = self.files()
        layout = types.SimpleNamespace(raw_sha1='a'*40, code=b'\0'*256)
        with patch('wince_boot.split_boot', return_value=layout), patch.object(learning,'cache_root',return_value=self.cache):
            self.assertEqual(learning._learning_progress_after_error(self.run, self.root/'ram.bin'), 1)
        self.assertEqual(self.files(), before)

    def test_non_object_optional_run_metadata_does_not_break_ordinary_learning(self):
        self.capture()
        listing = self.run/'appels.txt'
        listing.write_text(f'bloc 0x{TEXT+0x100:08X} 0x00062498 0x{TEXT:08X} 0x00001800 bloc-000.bin fenetre 0x{VA+0x1000:08X}\n',encoding='ascii')
        for value in ([], 42, None, 'metadata'):
            with self.subTest(value=value):
                (self.run/wince.RUN_MANIFEST).write_text(json.dumps(value),encoding='utf-8')
                self.assertTrue(learning._valid_learning_records(self.run,b'',self.learned.blocks))
                self.assertEqual(self.learned.merge_run(self.run,0x8c020000),0)
                self.assertFalse(self.learned.wince_proofs)

    def test_snapshot_to_new_root_copies_bound_proofs_before_profile(self):
        loaded = self.merge()
        destination = self.root/'moved-profile'
        loaded.root = destination
        loaded.save()
        moved = learning.Learned(destination)
        self.assertIn(TEXT+LEAF, moved.blocks[0]['targets'])
        self.assertTrue(moved.wince_proofs)

    def test_compaction_transfers_only_named_leaf_into_virtual_code(self):
        loaded = self.merge()
        virtual = copy.deepcopy(loaded.blocks[0])
        virtual['targets'] = {TEXT+0x100}
        plain = copy.deepcopy(virtual)
        del plain['virtuel']
        plain['file'] = learning._nom_bloc(TEXT, plain['data'])
        plain['targets'] = {TEXT+LEAF, TEXT+OTHER}
        loaded.blocks = [virtual, plain]
        loaded.compact_windows()
        self.assertEqual(len(loaded.blocks), 1)
        self.assertIn(TEXT+LEAF, loaded.blocks[0]['targets'])
        self.assertNotIn(TEXT+OTHER, loaded.blocks[0]['targets'])
        self.assertFalse(loaded.blocks[0]['disc'])
        loaded.save()
        self.assertIn(TEXT+LEAF, learning.Learned(self.cache).blocks[0]['targets'])

    def test_packaged_learning_replays_proofs_on_another_cache(self):
        loaded = self.merge()
        package = self.root/'compiled-game.zip'
        with patch.object(learning,'cache_root',return_value=self.cache):
            files = learning.fichiers_a_ranger('a'*40)
        self.assertTrue(any('/wince-proof-' in archive for _file,archive in files))
        with zipfile.ZipFile(package,'w') as archive:
            archive.writestr('apprentissage/disque.txt','a'*40)
            for path,name in files: archive.write(path,name)
        other = learning.Learned(self.root/'other-cache')
        self.assertEqual(learning.fusionner_paquet(other, package, 'a'*40), 2)
        other.save()
        self.assertIn(TEXT+LEAF, learning.Learned(other.root).blocks[0]['targets'])
        self.assertEqual(learning.fusionner_paquet(other, package, 'a'*40), 0)

    def test_ram_is_snapshotted_before_cleanup_on_normal_and_timeout_exit(self):
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                output = self.root/('timeout' if timeout else 'normal')
                def process(command, **kwargs):
                    Path(kwargs['env']['PHANTOM_DC_RAM']).write_bytes(self.ram)
                    if timeout: raise subprocess.TimeoutExpired(command, 1)
                    return types.SimpleNamespace(returncode=0)
                with patch.dict(os.environ,{},clear=True), patch.object(learning.subprocess,'run',side_effect=process):
                    learning.learning_run(self.root/'game.exe',self.root/'boot.bin',self.root/'disc.chd',output,seconds=1)
                self.assertFalse((output/'memoire.bin').exists())
                self.assertTrue((output/wince.RUN_MANIFEST).is_file())
                pointer = json.loads((output/wince.RUN_MANIFEST).read_bytes())
                proofs = wince.load_proofs(output,pointer['proofs'])
                self.assertIn(TEXT+LEAF,wince.named_targets(self.block['data'],TEXT,VA+0x1000,proofs))


if __name__ == '__main__':
    unittest.main()
