import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

LAB=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('pal_build',LAB/'build_pal_prototype.py')
builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)

class BuildValidation(unittest.TestCase):
    def test_unknown_boot_uses_experimental_profile(self):
        data=b'other'; info={'boot_sha1':hashlib.sha1(data).hexdigest()}
        self.assertEqual(builder.select_profile(info,data),'generic_experimental')
    def test_known_boot_uses_learning_unless_research_profile_requested(self):
        data=b'verified profile'; digest=hashlib.sha1(data).hexdigest()
        with patch.object(builder,'PROFILE_SHA1',digest), patch.dict('os.environ',{},clear=True):
            self.assertEqual(builder.select_profile({'boot_sha1':digest},data),'generic_experimental')
            with patch.dict('os.environ',{'PHANTOM_DC_RESEARCH_CRAZY_TAXI':'1'}):
                self.assertEqual(builder.select_profile({'boot_sha1':digest},data),'crazy_taxi_pal')
    def test_house_boot_selects_only_its_own_profile(self):
        data=b'verified house boot'; digest=hashlib.sha1(data).hexdigest()
        with patch.object(builder,'HOUSE_BOOT_SHA1',digest), patch.dict('os.environ',{},clear=True):
            self.assertEqual(builder.select_profile({'boot_sha1':digest},data),'generic_experimental')
            with patch.dict('os.environ',{'PHANTOM_DC_RESEARCH_HOUSE':'1'}):
                with self.assertRaisesRegex(ValueError,'PHANTOM_DC_RESEARCH_HOUSE'):
                    builder.select_profile({'boot_sha1':digest},data)
    def test_grandia_research_profile_is_never_enabled_by_default(self):
        data=b'grandia research'; digest=hashlib.sha1(data).hexdigest()
        with patch.object(builder,'GRANDIA_BOOT_SHA1',digest), patch.dict('os.environ',{},clear=True):
            self.assertEqual(builder.select_profile({'boot_sha1':digest},data),'generic_experimental')
            with patch.dict('os.environ',{'PHANTOM_DC_RESEARCH_GRANDIA':'1'}):
                with self.assertRaisesRegex(ValueError,'PHANTOM_DC_RESEARCH_GRANDIA'):
                    builder.select_profile({'boot_sha1':digest},data)
    def test_cross_program_pointer_scan_uses_valid_aligned_addresses(self):
        words=[0x0c010010,0x8c010010,0x0c010011,0x0c020000]
        payload=b''.join(x.to_bytes(4,'little') for x in words)
        self.assertEqual(builder.pointer_entries([payload],0x0c010000,0x0c020000),{0x8c010010})
    def test_inconsistent_metadata_is_rejected(self):
        with self.assertRaises(ValueError): builder.select_profile({'boot_sha1':builder.PROFILE_SHA1},b'changed')
    def test_existing_destination_is_not_touched(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); image=root/'disc.chd';image.write_bytes(b'disc');out=root/'output';out.mkdir()
            sentinel=out/'user.txt';sentinel.write_text('keep')
            with self.assertRaises(FileExistsError): builder.build(image,out,log=lambda _:None)
            self.assertEqual(sentinel.read_text(),'keep');self.assertEqual(image.read_bytes(),b'disc')
    def test_non_chd_is_rejected_without_creating_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); image=root/'disc.iso';image.write_bytes(b'disc');out=root/'output'
            with self.assertRaises(ValueError): builder.build(image,out,log=lambda _:None)
            self.assertFalse(out.exists())

if __name__=='__main__': unittest.main()
