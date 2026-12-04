"""SDL3 inventory cache and schema checks; no game or controller input."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import traceback
import unittest
from unittest.mock import patch

import phantom_ps1_inventory as subject


class Inventory(unittest.TestCase):
    def setUp(self):
        parent = subject.BASE / 'work/reprise-20261204/controllers-ps1-ps2/tmp'
        parent.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_device_schema_keeps_exact_path_and_guid_occurrence(self):
        guid = 'a' * 32
        data = [{'name': 'USB / Bluetooth', 'path': r'\\?\HID#ABCD', 'guid': guid, 'ordinal': 0},
                {'name': '', 'path': '', 'guid': guid, 'ordinal': 1}]
        rows = subject._decode_devices(json.dumps(data))
        self.assertEqual(rows[0]['id'], 'path:' + data[0]['path'])
        self.assertEqual(rows[1]['id'], 'guid:' + guid + ':1')
        self.assertEqual(rows[1]['name'], 'Gamepad')

    def test_bad_inventory_never_falls_back_to_another_backend(self):
        for raw in ('{}', '[null]', '[{"guid":"bad"}]', '[{"guid":"' + 'a'*32 + '","ordinal":true,"path":"","name":"pad"}]'):
            with self.subTest(raw=raw), self.assertRaises(OSError):
                subject._decode_devices(raw)
        with patch.object(subject, 'BASE', self.folder), self.assertRaisesRegex(OSError, 'SDK SDL3'):
            subject.ensure_helper()

    def _fake_build(self, command, **kwargs):
        output = Path(command[command.index('-o') + 1])
        output.write_bytes(b'fake inventory executable')
        return subprocess.CompletedProcess(command, 0, stdout=b'', stderr=b'')

    def test_same_inputs_use_one_build_and_changed_inputs_rebuild(self):
        with patch.object(subject, 'CACHE', self.folder / 'cache'), \
             patch.object(subject, '_sdk', return_value=(Path('compiler'), Path('include'), Path('lib'))), \
             patch.object(subject, '_inputs', return_value='a'*64) as fingerprint, \
             patch.object(subject.subprocess, 'run', side_effect=self._fake_build) as run:
            first = subject.ensure_helper()
            self.assertEqual(subject.ensure_helper(), first)
            self.assertEqual(run.call_count, 1)
            first.write_bytes(b'damaged executable')
            subject.ensure_helper()
            self.assertEqual(run.call_count, 2)
            fingerprint.return_value = 'b'*64
            self.assertNotEqual(subject.ensure_helper(), first)
            self.assertEqual(run.call_count, 3)
            self.assertEqual(run.call_args.kwargs['creationflags'], subject.NO_WINDOW)
            build_environment = run.call_args.kwargs['env']
            self.assertEqual(build_environment['TEMP'], build_environment['TMP'])
            self.assertTrue(Path(build_environment['TEMP']).is_relative_to(self.folder / 'cache'))

    def test_two_concurrent_requests_share_one_build(self):
        errors, results = [], []
        def fake_build(command, **kwargs):
            time.sleep(0.1)
            return self._fake_build(command, **kwargs)
        def worker():
            try: results.append(subject.ensure_helper())
            except Exception: errors.append(traceback.format_exc())
        with patch.object(subject, 'CACHE', self.folder / 'cache'), \
             patch.object(subject, '_sdk', return_value=(Path('compiler'), Path('include'), Path('lib'))), \
             patch.object(subject, '_inputs', return_value='c'*64), \
             patch.object(subject.subprocess, 'run', side_effect=fake_build) as run:
            threads = [threading.Thread(target=worker) for _ in range(2)]
            for thread in threads: thread.start()
            for thread in threads: thread.join(timeout=3)
            self.assertFalse(any(t.is_alive() for t in threads))
            self.assertEqual(errors, [])
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0], results[1])
            self.assertEqual(run.call_count, 1)

    def test_native_inventory_is_json_and_reuses_cached_helper(self):
        executable = subject.ensure_helper()
        before = executable.stat().st_mtime_ns
        rows = subject.enumerate_devices()
        self.assertIsInstance(rows, list) # zero connected pads is valid
        self.assertEqual(subject.ensure_helper(), executable)
        self.assertEqual(executable.stat().st_mtime_ns, before)
        for row in rows:
            self.assertIn('id', row)
            self.assertIn('guid', row)


if __name__ == '__main__':
    unittest.main(verbosity=2)
