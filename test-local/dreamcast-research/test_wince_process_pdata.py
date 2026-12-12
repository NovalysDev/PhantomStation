"""Synthetic CE 2.11 PROCESS image proofs; no game data or disc required."""
from pathlib import Path
import json,struct,tempfile,types,unittest,zipfile
import wince_loaded_modules as p
import test_wince_loaded_modules as f

MAIN_BASE=0x10000
MAIN_BLOCK=0x8c224000
TEXT=0x8c340000
PDATA=0x8c350000
DATA=0x8c360000


def fixture():
    ram=f.fixture()
    def put(a,b):ram[f.off(a):f.off(a)+len(b)]=b
    def u(a,v):put(a,struct.pack('<I',v))
    u(f.PROC,5);u(f.PROC+0x18,MAIN_BASE);u(f.PROC+0x20,0x14300)
    put(f.PROC+0x58,struct.pack('<HBBIII',3,2,11,0x10000,MAIN_BASE,0x5000))
    u(f.PROC+0x80,0x3000);u(f.PROC+0x84,24);u(f.PROC+0x98,0x14400)
    put(DATA+0x300,b'Main.exe\0')
    u(f.SEC+((MAIN_BASE>>16)&511)*4,MAIN_BLOCK);u(MAIN_BLOCK,0x21)
    for n,physical in [(1,TEXT),(2,TEXT+0x1000),(3,PDATA),(4,DATA)]:
        u(MAIN_BLOCK+12+n*4,(physical&0x1fffffff)|0x159)
    sections=[(0x1800,0x1000,0x11000,0x20,0x60000020,0x1800,0x400),
              (0x800,0x3000,0x13000,2,0x40000040,0x800,0x1c00),
              (0x800,0x4000,0x14000,4,0xc0000040,0x800,0x2400)]
    for i,sec in enumerate(sections):put(DATA+0x400+i*28,struct.pack('<7I',*sec))
    put(TEXT,b'\x09\x00'*0xc00)
    for i,(start,length)in enumerate([(0x11000,8),(0x11020,12),(0x11200,16)]):
        put(PDATA+i*8,struct.pack('<II',start,(length//2)<<8))
    return ram


class ProcessPdata(unittest.TestCase):
    def setUp(self):self.ram=fixture()
    def u(self,a,v):struct.pack_into('<I',self.ram,f.off(a),v)
    def main(self):
        found=p.discover(self.ram);self.assertIsNone(found.error)
        return next((m for m in found.modules if m.get('source')=='process'),None)
    def omitted(self):
        self.assertIsNone(self.main())
        self.assertEqual(len(p.discover(self.ram).modules),1)
        self.assertEqual(len(p.discover(self.ram).modules[0]['entries']),2)
    def test_exact_typed_main_entries_without_prologues(self):
        main=self.main();self.assertEqual(main['name'],'Main.exe')
        self.assertEqual([e['live']for e in main['entries']],[0x11000,0x11020,0x11200])
        self.assertEqual(main['entries'][1]['physical'],TEXT+0x20)
        self.assertEqual(main['entries'][1]['kinds'],['process-pdata'])
        self.assertEqual(main['initializer'],0)
    def test_unknown_ce_version_omits_main_only(self):self.ram[f.off(f.PROC+0x5b)]=12;self.omitted()
    def test_process_number_must_agree_with_slot(self):self.u(f.PROC,4);self.omitted()
    def test_process_base_must_agree_with_header(self):self.u(f.PROC+0x18,0x20000);self.omitted()
    def test_image_cannot_cross_process_slot(self):self.u(f.PROC+0x60,0x1ff0000);self.omitted()
    def test_image_size_and_object_count_bounds(self):
        for at,value in [(0x58,0xb02ffff),(0x64,0x200001),(0x5c,0)]:
            with self.subTest(at=at):self.ram=fixture();self.u(f.PROC+at,value);self.omitted()
    def test_unknown_name_or_pointer_omits_main_only(self):self.u(f.PROC+0x20,0x7ffff000);self.omitted()
    def test_main_name_must_be_executable(self):self.ram[f.off(DATA+0x300):f.off(DATA+0x309)]=b'Main.dll\0';self.omitted()
    def test_overlapping_sections_omit_main_only(self):self.u(DATA+0x400+28+4,0x2000);self.omitted()
    def test_section_loader_address_must_match(self):self.u(DATA+0x400+8,0x12000);self.omitted()
    def test_writable_pdata_is_rejected(self):self.u(DATA+0x400+28+16,0xc0000040);self.omitted()
    def test_pdata_body_cannot_escape_code(self):self.u(PDATA+16,0x127fc);self.omitted()
    def test_pdata_nonincreasing_or_overlapping_is_rejected(self):self.u(PDATA+8,0x11004);self.omitted()
    def test_pdata_must_have_integral_records(self):self.u(f.PROC+0x84,23);self.omitted()
    def test_malformed_optional_main_does_not_remove_dll_pdata(self):
        self.u(f.PROC+0x80,0x9000);self.omitted()
    def test_missing_code_page_grants_no_main_entries(self):
        self.u(MAIN_BLOCK+12+2*4,0)
        self.assertEqual(self.main()['entries'],[])
    def test_legacy_exports_and_previous_pdata_features_never_read_main(self):
        for features in [(),('sh4-pdata-v1',)]:
            with self.subTest(features=features):
                manifest,blobs=p.snapshot(self.ram,features=features)
                self.assertEqual(len(manifest['modules']),1)
                self.assertFalse(any(c['offset']<=f.off(PDATA)<c['offset']+c['length']for c in manifest['chunks']))
                found=p.replay(manifest,blobs);self.assertIsNone(found.error)
                self.assertEqual(len(found.modules),1)
    def test_new_bundle_replays_main_after_full_ram_deletion(self):
        manifest,blobs=p.snapshot(self.ram);self.ram=None
        self.assertEqual(manifest['features'],list(p.FEATURES))
        found=p.replay(json.loads(json.dumps(manifest)),blobs)
        self.assertIsNone(found.error);self.assertEqual(len(found.modules),2)
        self.assertEqual(found.reader.read(0x11000,0x1800),b'\x09\x00'*0xc00)
    def test_feature_downgrade_cannot_keep_main_authority(self):
        manifest,blobs=p.snapshot(self.ram);manifest['features']=['sh4-pdata-v1']
        self.assertIsNotNone(p.replay(manifest,blobs).error)
    def test_unknown_new_feature_fails_shut(self):
        manifest,blobs=p.snapshot(self.ram);manifest['features'].append('future-process')
        self.assertIsNotNone(p.replay(manifest,blobs).error)
    def test_edited_main_entry_is_rejected(self):
        manifest,blobs=p.snapshot(self.ram);manifest['modules'][-1]['entries'][0]['live']+=2
        self.assertIsNotNone(p.replay(manifest,blobs).error)


class PartialOwners(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='wince-process-');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.run=self.root/'run';self.run.mkdir()
        self.cache=self.root/'cache';self.ram=fixture()
        self.memory=self.run/'memory.bin';self.memory.write_bytes(self.ram)
        self.assertEqual(p.capture_ram(self.memory,self.run),2)
        self.dll=dict(base=f.TEXT,virtuel=f.VA+0x1000,data=bytes(self.ram[f.off(f.TEXT):f.off(f.TEXT)+0x1800]),
                      targets={f.TEXT+0x2c,f.TEXT+0x100},file='bloc-dll.bin',disc=False)
        self.code=bytes(self.ram[f.off(TEXT):f.off(TEXT)+0x1800])
    def state(self,blocks):return types.SimpleNamespace(root=self.cache,blocks=[self.dll,*blocks],wince_proofs={})
    def block(self,start,size,name):
        return dict(base=TEXT+start,virtuel=0x11000+start,data=self.code[start:start+size],
                    targets=set(),file='bloc-'+name+'.bin',disc=False)
    def merge(self,state):return p.merge_capture(state,self.run,lambda b,d,v:'bloc-new.bin',4096)
    def test_prefix_owner_promotes_only_captured_targets_without_cloning_section(self):
        prefix=self.block(0,0x100,'prefix');prefix['targets']={TEXT+0x40}
        state=self.state([prefix]);self.assertEqual(self.merge(state),2)
        self.assertEqual(prefix['targets'],{TEXT,TEXT+0x20,TEXT+0x40})
        self.assertEqual(len(state.blocks),2);self.assertFalse(prefix['disc'])
        self.assertEqual(self.merge(state),0)
    def test_suffix_owner_retains_its_own_address_and_trust(self):
        suffix=self.block(0x200,0x1600,'suffix');state=self.state([suffix])
        self.assertEqual(self.merge(state),1);self.assertEqual(suffix['targets'],{TEXT+0x200})
        self.assertEqual(len(state.blocks),2);self.assertFalse(suffix['disc'])
    def test_multiple_partial_owners_preserve_existing_target_ownership(self):
        prefix=self.block(0,0x100,'prefix');suffix=self.block(0x200,0x1600,'suffix')
        prefix['targets']={TEXT};state=self.state([prefix,suffix])
        self.assertEqual(self.merge(state),2)
        self.assertEqual(prefix['targets'],{TEXT,TEXT+0x20});self.assertEqual(suffix['targets'],{TEXT+0x200})
        self.assertEqual(len(state.blocks),3);self.assertEqual(self.merge(state),0)
    def test_changed_block_byte_grants_no_main_override(self):
        prefix=self.block(0,0x100,'prefix');prefix['data']=b'\0'+prefix['data'][1:]
        state=self.state([prefix]);self.assertEqual(self.merge(state),0)
        self.assertEqual(prefix['targets'],set());self.assertEqual(len(state.blocks),2)
    def test_cold_main_imports_whole_code_without_disc_trust(self):
        state=self.state([])
        self.assertEqual(p.merge_capture(state,self.run,lambda b,d,v:'bloc-new.bin',4096,
                                         boot_code=b'\0'*0x4000),3)
        self.assertEqual(len(state.blocks),2)
        main=state.blocks[-1]
        self.assertEqual(main['data'],self.code);self.assertEqual(main['base'],TEXT)
        self.assertEqual(main['virtuel'],0x11000);self.assertFalse(main['disc'])
        self.assertEqual(main['targets'],{TEXT,TEXT+0x20,TEXT+0x200})
        self.assertEqual(self.merge(state),0)
    def test_cold_noncontiguous_code_is_not_cloned(self):
        # A complete CODE copy can be read through the page table, but it is
        # not a single physical run that may be assigned a fabricated base.
        struct.pack_into('<I',self.ram,f.off(MAIN_BLOCK+12+2*4),((TEXT+0x9000)&0x1fffffff)|0x159)
        self.ram[f.off(TEXT+0x9000):f.off(TEXT+0x9800)]=self.ram[f.off(TEXT+0x1000):f.off(TEXT+0x1800)]
        self.memory.write_bytes(self.ram);self.assertEqual(p.capture_ram(self.memory,self.run),2)
        state=self.state([])
        self.assertEqual(p.merge_capture(state,self.run,lambda b,d,v:'bloc-new.bin',4096,
                                         boot_code=b'\0'*0x4000),0)
        self.assertEqual(state.blocks,[self.dll])
    def test_partial_proof_survives_reload_and_zip_without_full_ram(self):
        prefix=self.block(0,0x100,'prefix');state=self.state([prefix]);self.assertEqual(self.merge(state),2)
        self.memory.unlink();proofs=p.load_proofs(self.cache,list(state.wince_proofs))
        self.assertEqual(p.named_targets(prefix['data'],prefix['base'],prefix['virtuel'],proofs),{TEXT,TEXT+0x20})
        archive=self.root/'proofs.zip'
        with zipfile.ZipFile(archive,'w')as z:
            for path,name in p.proof_files(self.cache,list(proofs)):z.write(path,name)
        with zipfile.ZipFile(archive)as z:restored=p.zip_proofs(z,list(proofs),self.root/'restored')
        self.assertEqual(p.named_targets(prefix['data'],prefix['base'],prefix['virtuel'],restored),{TEXT,TEXT+0x20})
        self.assertEqual(set(p.save_proofs(self.root/'resaved',restored)),set(restored))


if __name__=='__main__':unittest.main()
