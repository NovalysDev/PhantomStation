"""Only a new, validated learning entry may soften strict runtime exit 1.

Synthetic SH-4 bytes and recorder files exercise the real cache merge. Runtime
processes are mocked: no game, disc extraction, compiler or engine is launched.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import apprentissage as learn
from wince_boot import CODE_ADDRESS, HEADER_SIZE


CODE = b'\x09\0' * 64
RAM_CODE = bytes.fromhex('224f09000b000900') * 8
ENTRY = CODE_ADDRESS + 0x10
RAM_BASE = 0x8C004000


def ce_boot(code=CODE):
    header = bytearray(HEADER_SIZE)
    struct.pack_into('<I', header, 0, 0x1AD6)
    struct.pack_into('<IIII', header, 0x14, CODE_ADDRESS & 0x1FFFFFFF,
                     HEADER_SIZE, len(code), CODE_ADDRESS & 0x1FFFFFFF)
    return bytes(header) + code


def files_under(root):
    return {str(p.relative_to(root)): p.read_bytes()
            for p in root.rglob('*') if p.is_file()}


class LearningErrorProgress(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='phantom-error-progress-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.local = self.root / 'local'
        self.env = patch.dict(os.environ, {
            'LOCALAPPDATA': str(self.local), 'PHANTOM_DC_STRICT_LEARN': '1',
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.boot = self.root / '1ST_READ.BIN'
        self.boot.write_bytes(CODE)
        self.out = self.root / 'run'

    def cache(self, raw=None):
        return learn.cache_root(hashlib.sha1(CODE if raw is None else raw).hexdigest())

    def records(self, lines, dumps=None):
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / 'appels.txt').write_text(lines, encoding='ascii')
        for filename, data in (dumps or {}).items():
            (self.out / filename).write_bytes(data)

    def seed_main(self, *entries, raw=None):
        learned = learn.Learned(self.cache(raw))
        learned.main.update(entries)
        learned.save()

    def seed_disc_program(self, disc=True):
        data = RAM_CODE[:8] + b'\x09\0' * 128
        line = f'bloc 0x{RAM_BASE:08X} 0x8C012000 0x{RAM_BASE:08X} 0x{len(data):08X} bloc-000.bin ' + ('programme' if disc else 'fenetre') + '\n'
        self.records(line, {'bloc-000.bin': data})
        learned = learn.Learned(self.cache())
        self.assertEqual(learned.merge_run(self.out, CODE_ADDRESS + len(CODE)), 1)
        learned.save()
        return data

    def runtime(self, result=1, lines=None, dumps=None):
        """Write as the recorder would, after learning_run recreated its folder."""
        if lines is None:
            lines = f'principal 0x{ENTRY:08X} 0x8C012000\n'

        def run(command, **kwargs):
            self.assertEqual(Path(kwargs['env']['PHANTOM_DC_LEARN_DIR']), self.out)
            self.records(lines, dumps)
            return subprocess.CompletedProcess(command, result)

        return patch.object(learn.subprocess, 'run', side_effect=run)

    def invoke(self):
        learn.learning_run(Path(sys.executable), self.boot, self.root / 'fake.chd', self.out, seconds=1)

    def test_synthetic_keyboard_is_independent_of_inherited_player_ports(self):
        captured = {}
        def run(command, **kwargs):
            captured.update(kwargs['env'])
            return subprocess.CompletedProcess(command, 0)
        with patch.dict(os.environ, PHANTOM_CONTROLLER_P1='path:personal-pad',
                        PHANTOM_CONTROLLER_P5='keyboard'), patch.object(learn.subprocess,'run',side_effect=run):
            self.invoke()
            self.assertEqual(os.environ['PHANTOM_CONTROLLER_P1'], 'path:personal-pad')
        self.assertEqual(captured['PHANTOM_CONTROLLER_P1'], 'keyboard')
        self.assertTrue(all(captured[f'PHANTOM_CONTROLLER_P{i}']=='none' for i in range(2,5)))
        self.assertNotIn('PHANTOM_CONTROLLER_P5', captured)
        self.assertEqual(captured['DCRECOMP_TEST_NO_CONTROLLERS'], '1')

    def test_new_main_entry_is_real_progress_without_saving(self):
        self.records(f'principal 0x{ENTRY:08X} 0x8C012000\n')
        before = files_under(self.local)
        with patch.object(learn.Learned, 'save', side_effect=AssertionError('validation must not save')):
            self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 1)
        self.assertEqual(files_under(self.local), before)
        self.assertFalse(self.cache().exists())

    def test_existing_main_duplicate_is_not_progress(self):
        self.seed_main(ENTRY)
        self.records(f'principal 0x{ENTRY:08X}\n')
        before = files_under(self.local)
        self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)
        self.assertEqual(files_under(self.local), before)

    def test_mixed_known_and_new_main_counts_only_new(self):
        self.seed_main(ENTRY)
        self.records(f'principal 0x{ENTRY:08X}\nprincipal 0x{ENTRY + 2:08X}\n')
        before = files_under(self.local)
        self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 1)
        self.assertEqual(files_under(self.local), before)

    def test_partial_last_record_preserves_complete_entries_on_import(self):
        valid = f'principal 0x{ENTRY:08X} 0x8C012000\n'
        for tail in ('principal 0x', f'principal 0x{ENTRY + 2:08X}',
                     f'bloc 0x{RAM_BASE:08X} 0x1 0x'):
            with self.subTest(tail=tail):
                self.records(valid + tail)
                learned = learn.Learned(self.root / 'not-saved')
                self.assertEqual(learned.merge_run(self.out, CODE_ADDRESS + len(CODE)), 1)
                self.assertEqual(learned.main, {ENTRY})
                self.assertEqual(learned.blocks, [])

    def test_partial_last_record_preserves_valid_progress_after_exit_one(self):
        lines = f'principal 0x{ENTRY:08X} 0x8C012000\nprincipal 0x'
        with self.runtime(lines=lines):
            self.invoke()
        self.assertIn('1 new valid entries; rebuild required.', (self.out / 'journal.log').read_text('ascii'))
        self.assertFalse(self.cache().exists())

    def test_partial_record_alone_cannot_soften_a_runtime_failure(self):
        for tail in ('principal 0x', f'principal 0x{ENTRY:08X}', 'bloc 0x8C004000'):
            with self.subTest(tail=tail), self.runtime(lines=tail), \
                    self.assertRaisesRegex(RuntimeError, 'code 1'):
                self.invoke()

    def test_short_or_missing_dump_is_ignored_on_direct_import(self):
        valid = f'principal 0x{ENTRY:08X} 0x8C012000\n'
        block = f'bloc 0x{RAM_BASE:08X} 0x1 0x{RAM_BASE:08X} 0x{len(RAM_CODE):08X} bloc-000.bin programme\n'
        for data in (None, RAM_CODE[:-2]):
            with self.subTest(data=data):
                self.records(valid + block, {'bloc-000.bin': data} if data is not None else {})
                dump = self.out / 'bloc-000.bin'
                if data is None: dump.unlink(missing_ok=True)
                learned = learn.Learned(self.root / 'not-saved')
                self.assertEqual(learned.merge_run(self.out, CODE_ADDRESS + len(CODE)), 1)
                self.assertEqual(learned.main, {ENTRY})
                self.assertEqual(learned.blocks, [])
                # Strict retry still requires the complete valid record set.
                self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)

    def test_invalid_complete_records_are_skipped_only_on_direct_import(self):
        valid = f'principal 0x{ENTRY:08X} 0x8C012000\n'
        outside = self.root / 'outside.bin'
        outside.write_bytes(RAM_CODE)
        invalid = [
            'principal 0x\n', f'principal 0x{ENTRY + 1:08X}\n',
            f'principal 0x{CODE_ADDRESS + len(CODE):08X}\n',
            f'principal 0x{ENTRY + 2:08X} 0x100000000\n',
            f'bloc 0x{RAM_BASE:08X} 0x1 0x{RAM_BASE:08X} 0x40 ../outside.bin programme\n',
            f'bloc 0x{RAM_BASE:08X} 0x1 0x{RAM_BASE:08X} 0x40 bloc-000.bin programme 0x01C42002\n',
            'bloc 0x8D000000 0x1 0x8D000000 0x40 bloc-000.bin programme\n',
        ]
        original_read = Path.read_bytes
        def guarded_read(path):
            self.assertNotEqual(path.resolve(), outside.resolve(), 'outside dump must not be opened')
            return original_read(path)
        for line in invalid:
            with self.subTest(record=line):
                self.records(valid + line, {'bloc-000.bin': RAM_CODE})
                learned = learn.Learned(self.root / 'not-saved')
                with patch.object(Path, 'read_bytes', guarded_read):
                    self.assertEqual(learned.merge_run(self.out, CODE_ADDRESS + len(CODE)), 1)
                self.assertEqual(learned.main, {ENTRY})
                self.assertEqual(learned.blocks, [])
                self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)

    def test_new_ram_block_is_progress_and_is_never_persisted_by_validation(self):
        line = f'bloc 0x{RAM_BASE:08X} 0x8C012000 0x{RAM_BASE:08X} 0x{len(RAM_CODE):08X} bloc-000.bin fenetre\n'
        self.records(line, {'bloc-000.bin': RAM_CODE})
        self.assertTrue(learn._valid_learning_records(self.out, CODE))
        self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 1)
        self.assertFalse(self.cache().exists())

    def test_duplicate_ram_block_target_is_not_progress(self):
        line = f'bloc 0x{RAM_BASE:08X} 0x8C012000 0x{RAM_BASE:08X} 0x{len(RAM_CODE):08X} bloc-000.bin fenetre\n'
        self.records(line, {'bloc-000.bin': RAM_CODE})
        learned = learn.Learned(self.cache())
        self.assertEqual(learned.merge_run(self.out, CODE_ADDRESS + len(CODE)), 1)
        learned.save()
        before = files_under(self.local)
        self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)
        self.assertEqual(files_under(self.local), before)

    def test_known_disc_window_allows_a_new_return_without_a_prologue(self):
        program = self.seed_disc_program()
        target = RAM_BASE + 0x20
        window = program[0x20:0x60]
        self.assertFalse(learn.plausible_entry(window, 0, False))
        self.assertTrue(learn.plausible_entry(window, 0, True))
        line = f'bloc 0x{target:08X} 0x8C012000 0x{target:08X} 0x{len(window):08X} bloc-000.bin fenetre\n'
        before = files_under(self.local)
        with self.runtime(lines=line, dumps={'bloc-000.bin': window}):
            self.invoke()
        self.assertIn('1 new valid entries; rebuild required.', (self.out / 'journal.log').read_text('ascii'))
        self.assertEqual(files_under(self.local), before)

    def test_known_window_does_not_gain_disc_trust_without_disc_provenance(self):
        program = self.seed_disc_program(disc=False)
        target, window = RAM_BASE + 0x20, program[0x20:0x60]
        line = f'bloc 0x{target:08X} 0x8C012000 0x{target:08X} 0x{len(window):08X} bloc-000.bin fenetre\n'
        with self.runtime(lines=line, dumps={'bloc-000.bin': window}), self.assertRaisesRegex(RuntimeError, 'code 1'):
            self.invoke()

    def test_partial_signature_match_does_not_grant_disc_trust(self):
        program = self.seed_disc_program()
        target = RAM_BASE + 0x20
        window = program[0x20:0x60]
        changed = window[:-1] + bytes((window[-1] ^ 0x80,))
        self.assertEqual(window[:learn.SIGNATURE_BYTES], changed[:learn.SIGNATURE_BYTES])
        line = f'bloc 0x{target:08X} 0x8C012000 0x{target:08X} 0x{len(window):08X} bloc-000.bin fenetre\n'
        with self.runtime(lines=line, dumps={'bloc-000.bin': changed}), self.assertRaisesRegex(RuntimeError, 'code 1'):
            self.invoke()

    def test_strict_exit_one_with_new_entry_requests_rebuild(self):
        with self.runtime(), patch.object(learn.Learned, 'save', side_effect=AssertionError('must not save')):
            self.invoke()
        log = (self.out / 'journal.log').read_text(encoding='ascii')
        self.assertIn('1 new valid entries; rebuild required.', log)
        self.assertFalse(self.cache().exists())

    def test_strict_exit_one_with_only_duplicate_still_fails(self):
        self.seed_main(ENTRY)
        before = files_under(self.local)
        with self.runtime(), self.assertRaisesRegex(RuntimeError, 'code 1'):
            self.invoke()
        self.assertEqual(files_under(self.local), before)

    def test_other_nonzero_codes_never_become_success_even_with_new_records(self):
        for code in (2, 3, -1, 0xC0000005):
            with self.subTest(code=code), self.runtime(result=code), \
                    patch.object(learn, '_learning_progress_after_error', side_effect=AssertionError('must not inspect')), \
                    self.assertRaisesRegex(RuntimeError, 'code ' + str(code)):
                self.invoke()

    def test_strict_success_does_not_need_learning_progress(self):
        with self.runtime(result=0, lines=''), \
                patch.object(learn, '_learning_progress_after_error', side_effect=AssertionError('must not inspect')):
            self.invoke()

    def test_strict_timeout_remains_a_failure(self):
        with patch.object(learn.subprocess, 'run', side_effect=subprocess.TimeoutExpired('synthetic', 1)), \
                self.assertRaisesRegex(RuntimeError, 'délai'):
            self.invoke()

    def test_invalid_or_incomplete_records_do_not_allow_exit_one(self):
        valid = f'principal 0x{ENTRY:08X}\n'
        bad = [
            '', '\n', 'unknown 0x8C010010\n', 'principal nope\n',
            'principal 0x8C010011\n', 'principal 0x8C00FFFF\n',
            f'principal 0x{CODE_ADDRESS + len(CODE):08X}\n',
            f'principal 0x{ENTRY:08X} 0x100000000\n',
            f'principal 0x{ENTRY:08X} 0x1 extra\n',
            valid + 'corrupt\n',
            f'bloc 0x{RAM_BASE:08X} 0x1 0x{RAM_BASE:08X} 0x40 missing.bin fenetre\n',
            f'bloc 0x{RAM_BASE:08X} 0x1 0x{RAM_BASE:08X} 0x40 ../outside.bin fenetre\n',
            f'bloc 0x{RAM_BASE:08X} 0x1 0x{RAM_BASE:08X} 0x40 bloc-000.bin bogus\n',
            'bloc 0x8C000100 0x1 0x8C000100 0x40 bloc-000.bin programme\n',
            'bloc 0x8CFFFFFF 0x1 0x8CFFFFFE 0x40 bloc-000.bin programme\n',
            f'bloc 0x{RAM_BASE:08X} 0x100000000 0x{RAM_BASE:08X} 0x40 bloc-000.bin fenetre\n',
            f'bloc 0x{RAM_BASE + 1:08X} 0x1 0x{RAM_BASE:08X} 0x40 bloc-000.bin fenetre\n',
            f'bloc 0x{RAM_BASE + 0x40:08X} 0x1 0x{RAM_BASE:08X} 0x40 bloc-000.bin fenetre\n',
            f'bloc 0x{RAM_BASE:08X} 0x1 0x{RAM_BASE:08X} 0x42 bloc-000.bin fenetre\n',
        ]
        for line in bad:
            with self.subTest(record=line), self.runtime(lines=line, dumps={'bloc-000.bin': RAM_CODE}), \
                    self.assertRaisesRegex(RuntimeError, 'code 1'):
                self.invoke()

    def test_zero_and_data_targets_are_rejected(self):
        self.boot.write_bytes(b'\0' * len(CODE))
        with self.runtime(), self.assertRaisesRegex(RuntimeError, 'code 1'):
            self.invoke()
        self.boot.write_bytes(CODE)
        line = f'bloc 0x{RAM_BASE:08X} 0x1 0x{RAM_BASE:08X} 0x40 bloc-000.bin fenetre\n'
        with self.runtime(lines=line, dumps={'bloc-000.bin': b'\0' * 0x40}), \
                self.assertRaisesRegex(RuntimeError, 'code 1'):
            self.invoke()

    def test_missing_listing_dump_or_corrupt_cache_is_not_progress(self):
        self.out.mkdir()
        self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)
        self.records(f'bloc 0x{RAM_BASE:08X} 0x1 0x{RAM_BASE:08X} 0x40 bloc-000.bin programme\n')
        self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)
        self.records(f'principal 0x{ENTRY:08X}\n')
        self.cache().mkdir(parents=True)
        (self.cache() / 'profil.json').write_text('{broken', encoding='ascii')
        self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)

    def test_cache_with_invalid_structure_cannot_soften_a_failure(self):
        self.records(f'principal 0x{ENTRY:08X}\n')
        self.cache().mkdir(parents=True)
        for profile in ([], None, 'string', {'blocs': None}, {'principal': None}, {'blocs': [None]}):
            with self.subTest(profile=profile):
                (self.cache() / 'profil.json').write_text(json.dumps(profile), encoding='ascii')
                self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)

    def test_unsafe_cache_block_path_is_rejected_before_loading_it(self):
        self.records(f'principal 0x{ENTRY:08X}\n')
        self.cache().mkdir(parents=True)
        outside = self.cache().parent / 'outside.bin'
        outside.write_bytes(RAM_CODE)
        profile = {'principal': [], 'blocs': [{
            'fichier': '../outside.bin', 'base': f'0x{RAM_BASE:08X}',
            'source': 'disque', 'cibles': [f'0x{RAM_BASE:08X}'],
        }]}
        (self.cache() / 'profil.json').write_text(json.dumps(profile), encoding='ascii')
        with patch.object(learn, 'Learned', side_effect=AssertionError('unsafe cache must not be loaded')):
            self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)
        self.assertEqual(outside.read_bytes(), RAM_CODE)

    def test_cache_block_resolving_outside_is_rejected_before_loading_it(self):
        self.records(f'principal 0x{ENTRY:08X}\n')
        self.seed_main()
        name = 'bloc-0123456789ab.bin'
        profile = {'principal': [], 'blocs': [{
            'fichier': name, 'base': f'0x{RAM_BASE:08X}',
            'source': 'disque', 'cibles': [f'0x{RAM_BASE:08X}'],
        }]}
        (self.cache() / 'profil.json').write_text(json.dumps(profile), encoding='ascii')
        original_resolve = Path.resolve
        target = self.cache() / name
        outside = self.root / 'outside.bin'
        def resolve(path, *args, **kwargs):
            return outside if path == target else original_resolve(path, *args, **kwargs)
        with patch.object(Path, 'resolve', resolve), \
                patch.object(learn, 'Learned', side_effect=AssertionError('unsafe cache must not be loaded')):
            self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)

    def test_wince_uses_original_raw_sha_and_normalized_code_bounds(self):
        raw = ce_boot()
        self.boot.write_bytes(raw)
        # The raw identity, rather than the normalized code hash, owns the profile.
        self.seed_main(ENTRY, raw=raw)
        self.records(f'principal 0x{ENTRY:08X}\n')
        before = files_under(self.local)
        self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)
        self.records(f'principal 0x{ENTRY + 2:08X}\n')
        with patch.object(learn, 'cache_root', wraps=learn.cache_root) as root_lookup:
            self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 1)
        root_lookup.assert_called_once_with(hashlib.sha1(raw).hexdigest())
        self.assertEqual(files_under(self.local), before)
        self.assertFalse(self.cache(CODE).exists())
        # An address valid only within the descriptor-shifted raw length is not code.
        self.records(f'principal 0x{CODE_ADDRESS + len(CODE) + 2:08X}\n')
        self.assertEqual(learn._learning_progress_after_error(self.out, self.boot), 0)


if __name__ == '__main__':
    unittest.main()
