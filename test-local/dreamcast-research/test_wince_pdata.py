"""Typed SH4 CE function starts survive sparse proof and portable-profile replay.

Synthetic modules only: no game addresses, disc, or private learned code needed.
"""
from pathlib import Path
import copy
import hashlib
import json
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import apprentissage as learning
import wince_loaded_modules as p
from test_wince_loaded_modules import fixture, off, D, VA, TEXT, RDATA, BLOCK

PDATA_RVA = 0x3600
PDATA_PHYS = RDATA + 0x600
LEAF = 0x22c
LEAF_CODE = bytes.fromhex('425741567636038b7836636500a009000b000900')
WORK = Path(__file__).resolve().parents[2] / 'work/reprise-20261205/wince-pdata-tests'


def u32(ram, address, value):
    struct.pack_into('<I', ram, off(address), value)


def records():
    return [(VA+0x102c, 10 << 8), (VA+0x1100, 4 << 8),
            (VA+0x122c, 10 << 8), (VA+0x27f0, 8 << 8)]


def put_records(ram, rows):
    data = b''.join(struct.pack('<II', *r) for r in rows)
    u32(ram, D+0x98, PDATA_RVA)
    u32(ram, D+0x9c, len(data))
    ram[off(PDATA_PHYS):off(PDATA_PHYS)+len(data)] = data


def pdata_fixture():
    ram = fixture()
    put_records(ram, records())
    ram[off(TEXT)+LEAF-8:off(TEXT)+LEAF] = bytes.fromhex('01e002e103e204e3')
    ram[off(TEXT)+LEAF:off(TEXT)+LEAF+len(LEAF_CODE)] = LEAF_CODE
    return ram


class PdataDiscovery(unittest.TestCase):
    def setUp(self):self.ram = pdata_fixture()

    def module(self):
        found = p.discover(self.ram)
        self.assertIsNone(found.error)
        self.assertEqual(len(found.modules), 1)
        return found.modules[0]

    def assert_optional_rejected(self):
        self.assertEqual(self.module(), p.discover(self.ram, features=()).modules[0])

    def test_typed_starts_include_singleton_leaf_without_pointer_run(self):
        mod = self.module()
        self.assertEqual({e['live'] for e in mod['entries']}, {r[0] for r in records()})
        ex = next(e for e in mod['entries'] if e['live'] == VA+0x102c)
        self.assertEqual(ex['kinds'], ['export', 'pdata'])
        self.assertEqual(ex['names'], ['DllGetClassObject'])
        leaf = next(e for e in mod['entries'] if e['live'] == VA+0x122c)
        self.assertEqual(leaf['kinds'], ['pdata'])
        self.assertEqual(leaf['physical'], TEXT+LEAF)
        self.assertFalse(learning.plausible_entry(bytes(self.ram[off(TEXT):off(TEXT)+0x1800]), LEAF, False, VA+0x1000))

    def test_no_exception_directory_keeps_original_entries(self):
        u32(self.ram, D+0x98, 0);u32(self.ram, D+0x9c, 0)
        self.assert_optional_rejected()

    def test_inconsistent_directory_keeps_original_entries(self):
        u32(self.ram, D+0x98, 0);self.assert_optional_rejected()

    def test_unaligned_directory_is_not_interpreted(self):
        u32(self.ram, D+0x98, PDATA_RVA+2);self.assert_optional_rejected()

    def test_partial_record_is_not_interpreted(self):
        u32(self.ram, D+0x9c, 31);self.assert_optional_rejected()

    def test_directory_cannot_escape_image(self):
        u32(self.ram, D+0x98, 0x4ff8);self.assert_optional_rejected()

    def test_directory_cannot_cross_section_boundary(self):
        u32(self.ram, D+0x98, 0x37f8);self.assert_optional_rejected()

    def test_directory_cannot_point_to_code(self):
        u32(self.ram, D+0x98, 0x1600);self.assert_optional_rejected()

    def test_directory_cannot_use_writable_data(self):
        u32(self.ram, D+0x98, 0x4600);self.assert_optional_rejected()

    def test_valid_table_in_writable_section_is_not_an_authority(self):
        u32(self.ram, RDATA+0x400+28+16, 0xc0000040)
        self.assert_optional_rejected()

    def test_valid_table_in_executable_data_is_not_an_authority(self):
        u32(self.ram, RDATA+0x400+28+16, 0x60000040)
        self.assert_optional_rejected()

    def test_directory_requires_initialized_readable_data(self):
        # The second section remains data for exports, but lacks initialization.
        u32(self.ram, RDATA+0x400+28+16, 0x40000000)
        self.assert_optional_rejected()

    def test_discarded_directory_section_is_optional(self):
        u32(self.ram, RDATA+0x400+28+8, 0);self.assert_optional_rejected()

    def test_excessive_count_is_bounded_before_read(self):
        u32(self.ram, D+0x9c, (p.MAX_EXPORTS+1)*8);self.assert_optional_rejected()

    def test_bad_last_record_does_not_partly_admit_earlier_starts(self):
        rows = records();rows[-1] = (VA+0x27f0, 0);put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_odd_function_start_is_rejected(self):
        rows = records();rows[2] = (rows[2][0]+1, rows[2][1]);put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_function_va_is_not_treated_as_rva(self):
        rows = records();rows[0] = (0x102c, rows[0][1]);put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_function_cannot_point_to_noncode(self):
        rows = records();rows[-1] = (VA+0x302c, rows[-1][1]);put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_function_must_fit_one_code_section(self):
        rows = records();rows[-1] = (VA+0x27f0, 9 << 8);put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_function_length_cannot_escape_image(self):
        rows = records();rows[-1] = (rows[-1][0], 0x3fffff00);put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_prolog_is_counted_in_instructions_and_bounded_by_function(self):
        rows = records();rows[2] = (rows[2][0], (2 << 8) | 3);put_records(self.ram, rows)
        self.assert_optional_rejected()
        rows[2] = (rows[2][0], (3 << 8) | 3);put_records(self.ram, rows)
        self.assertIn(VA+0x122c, {e['live'] for e in self.module()['entries']})

    def test_overlapping_records_are_rejected(self):
        rows = records();rows[2] = (VA+0x1102, rows[2][1]);put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_duplicate_records_are_rejected(self):
        rows = records();rows[2] = rows[1];put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_unsorted_records_are_rejected(self):
        rows = records();rows[1], rows[2] = rows[2], rows[1];put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_32_bit_instruction_flag_is_not_misread_as_sh4(self):
        rows = records();rows[2] = (rows[2][0], rows[2][1] | 0x40000000);put_records(self.ram, rows)
        self.assert_optional_rejected()

    def test_exception_presence_flag_does_not_change_table_stride_or_length(self):
        rows = records();rows[2] = (rows[2][0], rows[2][1] | 0x80000000);put_records(self.ram, rows)
        self.assertEqual({e['live'] for e in self.module()['entries']}, {r[0] for r in rows})

    def test_partial_code_section_never_grants_start_authority(self):
        u32(self.ram, BLOCK+12+2*4, 0)
        self.assertEqual(self.module()['entries'], [])


class PdataProof(unittest.TestCase):
    def setUp(self):self.ram = pdata_fixture()

    def test_new_bundle_records_feature_and_replays_typed_entries(self):
        manifest, blobs = p.snapshot(self.ram)
        self.assertEqual(manifest['features'], list(p.FEATURES))
        found = p.replay(json.loads(json.dumps(manifest)), blobs)
        self.assertIsNone(found.error)
        self.assertEqual(found.modules, p.discover(self.ram).modules)

    def test_legacy_sparse_bundle_does_not_demand_pdata_bytes(self):
        manifest, blobs = p.snapshot(self.ram, features=())
        manifest.pop('features')
        self.assertFalse(any(c['offset'] <= off(PDATA_PHYS) < c['offset']+c['length'] for c in manifest['chunks']))
        found = p.replay(manifest, blobs)
        self.assertIsNone(found.error)
        self.assertEqual(found.modules, p.discover(self.ram, features=()).modules)
        self.assertEqual(len(found.modules[0]['entries']), 2)

    def test_legacy_bundle_never_invokes_new_optional_table_reader(self):
        manifest, blobs = p.snapshot(self.ram, features=())
        manifest.pop('features')
        with patch.object(p, '_pdata_entries', side_effect=AssertionError('legacy table read')):
            found = p.replay(manifest, blobs)
        self.assertIsNone(found.error)

    def test_unknown_duplicate_or_wrongly_typed_features_fail_shut(self):
        manifest, blobs = p.snapshot(self.ram)
        for features in [['future-pdata'], ['sh4-pdata-v1', 'sh4-pdata-v1'], 'sh4-pdata-v1', None, [None]]:
            with self.subTest(features=features):
                bad = dict(manifest, features=features)
                self.assertIsNotNone(p.replay(bad, blobs).error)

    def test_missing_pdata_chunk_cannot_keep_typed_authority(self):
        manifest, blobs = p.snapshot(self.ram)
        keep = [i for i,c in enumerate(manifest['chunks']) if not c['offset'] <= off(PDATA_PHYS) < c['offset']+c['length']]
        self.assertEqual(len(keep), len(blobs)-1)
        manifest['chunks'] = [manifest['chunks'][i] for i in keep]
        blobs = tuple(blobs[i] for i in keep)
        self.assertIsNotNone(p.replay(manifest, blobs).error)
        # With no claimed typed entries, that optional unavailable directory
        # may be omitted while the independently captured exports still replay.
        manifest['modules'] = list(p.discover(self.ram, features=()).modules)
        found = p.replay(manifest, blobs)
        self.assertIsNone(found.error)
        self.assertEqual(len(found.modules[0]['entries']), 2)

    def test_tampered_pdata_bytes_are_hashed_and_structurally_replayed(self):
        manifest, blobs = p.snapshot(self.ram);blobs = list(blobs)
        for i,c in enumerate(manifest['chunks']):
            if c['offset'] <= off(PDATA_PHYS) < c['offset']+c['length']:
                changed = bytearray(blobs[i]);changed[off(PDATA_PHYS)-c['offset']+16] ^= 2
                blobs[i] = bytes(changed)
                self.assertIsNotNone(p.replay(manifest, blobs).error)
                # Even a recomputed chunk checksum cannot retain the old starts.
                c['sha256'] = hashlib.sha256(blobs[i]).hexdigest()
                self.assertIsNotNone(p.replay(manifest, blobs).error)
                break
        else:self.fail('typed table was not captured')


class PdataPersistence(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK);self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name);self.run = self.root/'run';self.run.mkdir()
        self.cache = self.root/'cache'
        self.ram = pdata_fixture()
        self.data = bytes(self.ram[off(TEXT):off(TEXT)+0x1800])
        self.learned = learning.Learned(self.cache)
        self.learned.blocks = [dict(base=TEXT, virtuel=VA+0x1000, data=self.data,
            file=learning._nom_bloc(TEXT, self.data, VA+0x1000), targets={TEXT+0x100}, disc=False)]
        self.learned.save()

    def capture_merge(self):
        ram = self.run/'ram.bin';ram.write_bytes(self.ram)
        self.assertEqual(p.capture_ram(ram, self.run), 1)
        ram.unlink()
        self.assertEqual(p.merge_capture(self.learned, self.run, learning._nom_bloc,
                                        learning.MAX_BLOCK_TARGETS), 3)
        self.learned.save()

    def test_leaf_survives_reload_without_changing_disc_confidence(self):
        self.capture_merge()
        loaded = learning.Learned(self.cache)
        self.assertEqual(len(loaded.blocks), 1)
        self.assertFalse(loaded.blocks[0]['disc'])
        self.assertIn(TEXT+LEAF, loaded.blocks[0]['targets'])
        self.assertIn(TEXT+LEAF, p.named_targets(self.data, TEXT, VA+0x1000, loaded.wince_proofs))
        self.assertEqual(p.merge_capture(loaded, self.run, learning._nom_bloc, learning.MAX_BLOCK_TARGETS), 0)

    def test_any_code_mutation_removes_authority(self):
        self.capture_merge();data = bytearray(self.data);data[0x700] ^= 1
        self.assertEqual(p.named_targets(bytes(data), TEXT, VA+0x1000, self.learned.wince_proofs), set())

    def test_portable_proof_round_trip_keeps_leaf_after_ram_delete(self):
        self.capture_merge();refs = list(self.learned.wince_proofs)
        archive = self.root/'proofs.zip'
        with zipfile.ZipFile(archive, 'w') as stream:
            for path,name in p.proof_files(self.cache, refs):stream.write(path, name)
        restored = self.root/'restored'
        with zipfile.ZipFile(archive) as stream:proofs = p.zip_proofs(stream, refs, restored)
        self.assertEqual(set(proofs), set(refs))
        self.assertIn(TEXT+LEAF, p.named_targets(self.data, TEXT, VA+0x1000, proofs))
        self.assertEqual(set(p.load_proofs(restored, refs)), set(refs))


if __name__ == '__main__':unittest.main()
