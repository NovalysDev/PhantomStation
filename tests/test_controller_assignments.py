"""Persistent port choices and the actual process environment, without games."""
import json
import os
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import phantom_controllers as subject


class Assignments(unittest.TestCase):
    def setUp(self):
        parent = subject.BASE/'work/controller-assignment-tests'
        parent.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, LOCALAPPDATA=self.temp.name)
        env.start(); self.addCleanup(env.stop)

    def test_ps1_inventory_uses_the_runtime_sdl3_identities(self):
        devices = [dict(id='path:SDL3-device',name='Pad',guid='a'*32,ordinal=0)]
        with patch.dict(sys.modules,phantom_ps1_inventory=SimpleNamespace(enumerate_devices=lambda:devices)):
            self.assertIs(subject.enumerate_devices('PS1'), devices)

    def test_no_preference_keeps_engine_preferences_and_clears_stale_ports(self):
        incoming = {'PHANTOM_CONTROLLER_P1':'none', 'PHANTOM_CONTROLLER_P5':'keyboard', 'OTHER':'keep'}
        result = subject.apply_launch_environment(incoming, 'DC')
        self.assertEqual(result, {'OTHER':'keep'})
        self.assertEqual(incoming['PHANTOM_CONTROLLER_P1'], 'none')

    def test_saved_ports_are_exact_and_other_console_is_independent(self):
        dc = ['path:USB-pad-A', 'keyboard', 'none', 'auto']
        subject.save_choices('DC', dc)
        subject.save_choices('PS2', ['none', 'path:Bluetooth-pad-B'])
        self.assertEqual(subject.choices('DC'), dc)
        self.assertEqual(subject.choices('PS2'), ['none', 'path:Bluetooth-pad-B'])
        self.assertEqual(subject.apply_launch_environment({'PHANTOM_CONTROLLER_P5':'none'}, 'DC'),
                         {f'PHANTOM_CONTROLLER_P{i+1}':v for i,v in enumerate(dc)})

    def test_duplicate_pad_or_keyboard_rejected_before_settings_change(self):
        subject.save_choices('DC', ['auto']*4)
        before = subject.settings_path().read_bytes()
        for value in ('keyboard', 'path:identical-pad'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                subject.save_choices('DC', [value, value, 'none', 'none'])
            self.assertEqual(subject.settings_path().read_bytes(), before)

    def test_two_identical_guid_devices_can_use_distinct_occurrences(self):
        guid = 'guid:'+'a'*32+':'
        subject.save_choices('NES', [guid+'0', guid+'1'])
        self.assertEqual(subject.choices('NES'), [guid+'0', guid+'1'])

    def test_absent_selected_device_remains_selected_for_reconnection(self):
        selected = ['path:temporarily-disconnected', 'none']
        subject.save_choices('PS2', selected)
        self.assertEqual(subject.choices('PS2'), selected)
        self.assertEqual(subject.launch_environment('PS2')['PHANTOM_CONTROLLER_P1'], selected[0])

    def test_invalid_and_duplicate_persisted_values_are_safely_normalized(self):
        target = subject.settings_path(); target.parent.mkdir(parents=True)
        target.write_text(json.dumps({'DC':['keyboard','keyboard', 'path:\u0000bad', 42]}))
        self.assertEqual(subject.choices('DC'), ['keyboard', 'none', 'auto', 'auto'])

    def test_corrupt_settings_and_wrong_shape_use_defaults(self):
        target = subject.settings_path(); target.parent.mkdir(parents=True)
        for data in ('{broken', '[]', '{"DC":null}'):
            with self.subTest(data=data):
                target.write_text(data)
                self.assertEqual(subject.choices('DC'), ['auto']*4)

    def test_failed_replace_preserves_previous_preferences_and_cleans_temp(self):
        subject.save_choices('PS2', ['keyboard','none'])
        target = subject.settings_path(); before = target.read_bytes()
        with patch.object(subject.os, 'replace', side_effect=OSError('synthetic disk error')):
            with self.assertRaises(OSError): subject.save_choices('PS2', ['none','keyboard'])
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(list(target.parent.iterdir()), [target])

    def test_port_limits_and_invalid_ids_are_refused(self):
        for platform, values in [('PS2',['auto']*3), ('FAKE',['auto']),
                                 ('NES',['path:', 'none']), ('NES',['guid:bad:0', 'none']),
                                 ('NES',['path:bad\nvalue','none'])]:
            with self.subTest(platform=platform, values=values), self.assertRaises(ValueError):
                subject.save_choices(platform, values)


if __name__ == '__main__': unittest.main(verbosity=2)
