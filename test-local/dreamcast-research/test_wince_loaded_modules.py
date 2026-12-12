"""Synthetic tests for the proposed bounded WinCE module reader (no game data)."""
from pathlib import Path
import hashlib, json, struct, unittest
import wince_loaded_modules as p

K=0x8c145800; V=0x8c012110; D=0x8c200000; PROC=0x8c210000; TH=0x8c210100
SEC=0x8c220000; BLOCK=0x8c222000; TEXT=0x8c300000; RDATA=0x8c310000; DATA=0x8c320000
VA=0x1a90000; LOADER=VA|0x2000000

def off(address):return (address&0x1fffffff)-0xc000000

def fixture():
    ram=bytearray(4<<20)
    def put(a,b):ram[off(a):off(a)+len(b)]=b
    def u(a,v):put(a,struct.pack('<I',v))
    put(V+0x400,struct.pack('<%dH'%len(p.HANDLER),*p.HANDLER));put(V+0x470,b'\xff\x01')
    u(K+0x90,PROC);u(K+0x94,TH);u(TH+12,PROC);u(TH+20,0x21);u(PROC+12,0xc000000);u(PROC+20,0x20)
    for i in [0,1,6]:u(K+0xa0+i*4,SEC)
    u(SEC+((VA>>16)&511)*4,BLOCK);u(BLOCK,0x21)
    for n,physical in [(1,TEXT),(2,TEXT+0x1000),(3,RDATA),(4,DATA)]:u(BLOCK+12+n*4,(physical&0x1fffffff)|0x159)
    u(K+0x324,D);u(D,D);u(D+4,0);u(D+8,LOADER+0x3300)
    u(D+0x50,LOADER);u(D+0x5c,VA+0x1100);u(D+0x70,0xb020003);u(D+0x74,0x10000);u(D+0x78,0x10000000);u(D+0x7c,0x5000)
    u(D+0x80,0x3100);u(D+0x84,0x100);u(D+0xb0,LOADER+0x3400)
    put(RDATA+0x300,b'TestModule.dll\0')
    sections=[(0x1800,0x1000,LOADER+0x1000,0x20,0x60000020,0x1800,0x400),(0x800,0x3000,LOADER+0x3000,2,0x40000040,0x800,0x1c00),(0x800,0x4000,LOADER+0x4000,4,0xc0000040,0x800,0x2400)]
    for i,s in enumerate(sections):put(RDATA+0x400+i*28,struct.pack('<7I',*s))
    # Four exports: code, data, forwarded function, and an empty ordinal.
    for o,x in [(20,4),(24,1),(28,0x3140),(32,0x3160),(36,0x3180)]:u(RDATA+0x100+o,x)
    put(RDATA+0x140,struct.pack('<4I',0x102c,0x4020,0x31d0,0));u(RDATA+0x160,0x3190)
    put(RDATA+0x180,struct.pack('<H',0));put(RDATA+0x190,b'DllGetClassObject\0');put(RDATA+0x1d0,b'OTHER.LibraryFunction\0')
    put(TEXT,b'\x09\x00'*0xc00)
    return ram

class Modules(unittest.TestCase):
    def setUp(self):self.ram=fixture()
    def mutate32(self,a,v):struct.pack_into('<I',self.ram,off(a),v)
    def assert_rejected(self):
        x=p.discover(self.ram);self.assertEqual(x.modules,());self.assertIsNotNone(x.error)
    def test_synthetic_exports_and_initializer_have_exact_provenance(self):
        x=p.discover(self.ram);self.assertIsNone(x.error);self.assertEqual(len(x.modules),1)
        m=x.modules[0];self.assertEqual(m['name'],'TestModule.dll')
        self.assertEqual({e['live'] for e in m['entries']},{VA+0x1100,VA+0x102c})
        ex=next(e for e in m['entries'] if e['live']==VA+0x102c)
        self.assertEqual(ex['physical'],TEXT+0x2c);self.assertEqual(ex['names'],['DllGetClassObject'])
        self.assertEqual(m['data_exports'],[0x4020]);self.assertEqual(m['forwarders'],['OTHER.LibraryFunction'])
    def test_cycle_is_rejected(self):self.mutate32(D+4,D);self.assert_rejected()
    def test_wrong_self_is_rejected(self):self.mutate32(D,D+4);self.assert_rejected()
    def test_foreign_next_pointer_is_rejected(self):self.mutate32(D+4,0x81000000);self.assert_rejected()
    def test_section_count_bound_is_enforced(self):self.mutate32(D+0x70,0xb02ffff);self.assert_rejected()
    def test_object_pointer_cannot_escape_capture(self):self.mutate32(D+0xb0,0x3a9f000);self.assert_rejected()
    def test_section_cannot_escape_image(self):self.mutate32(RDATA+0x400,0x6000);self.assert_rejected()
    def test_code_real_address_must_match_loader_base(self):self.mutate32(RDATA+0x408,LOADER+0x2000);self.assert_rejected()
    def test_data_section_does_not_become_code(self):self.mutate32(RDATA+0x410,0x40000040);self.assert_rejected()
    def test_code_flag_requires_execute_too(self):self.mutate32(RDATA+0x410,0x20);self.assert_rejected()
    def test_malformed_export_target_is_rejected(self):self.mutate32(RDATA+0x140,0x7000);self.assert_rejected()
    def test_odd_export_code_is_rejected(self):self.mutate32(RDATA+0x140,0x102d);self.assert_rejected()
    def test_export_count_bound_is_enforced(self):self.mutate32(RDATA+0x114,0xffffffff);self.assert_rejected()
    def test_named_export_ordinal_bound_is_enforced(self):struct.pack_into('<H',self.ram,off(RDATA+0x180),8);self.assert_rejected()
    def test_forwarder_requires_bounded_printable_string(self):self.ram[off(RDATA+0x1d0)]=0xff;self.assert_rejected()
    def test_forwarder_in_code_section_is_still_excluded(self):
        self.mutate32(D+0x80,0x2100)
        self.ram[off(TEXT+0x1100):off(TEXT+0x1200)]=self.ram[off(RDATA+0x100):off(RDATA+0x200)]
        for o,v in [(28,0x2140),(32,0x2160),(36,0x2180)]:self.mutate32(TEXT+0x1100+o,v)
        self.mutate32(TEXT+0x1148,0x21d0);self.mutate32(TEXT+0x1160,0x2190)
        x=p.discover(self.ram);self.assertIsNone(x.error)
        self.assertEqual({e['live'] for e in x.modules[0]['entries']},{VA+0x1100,VA+0x102c})
        self.assertEqual(x.modules[0]['forwarders'],['OTHER.LibraryFunction'])
    def test_handler_mutation_is_rejected(self):self.ram[off(V+0x400)]^=1;self.assert_rejected()
    def test_thread_access_key_is_required(self):self.mutate32(TH+20,1);self.assert_rejected()
    def test_process_alias_is_required(self):self.mutate32(K+0xa0+6*4,SEC+0x1000);self.assert_rejected()
    def test_missing_code_page_omits_all_entries_of_partial_section(self):
        self.mutate32(BLOCK+12+2*4,0)
        x=p.discover(self.ram);self.assertIsNone(x.error);self.assertEqual(x.modules[0]['entries'],[])
    def test_outside_ram_mapping_omits_all_entries(self):
        self.mutate32(BLOCK+12+2*4,0x0cf00159)
        x=p.discover(self.ram);self.assertIsNone(x.error);self.assertEqual(x.modules[0]['entries'],[])
    def test_data_and_forwarder_addresses_are_never_entries(self):
        x=p.discover(self.ram);addresses={e['live'] for e in x.modules[0]['entries']}
        self.assertNotIn(VA+0x4020,addresses);self.assertNotIn(VA+0x31d0,addresses)
    def test_name_at_page_end_does_not_require_next_page(self):
        self.mutate32(D+8,LOADER+0x4ff8);self.ram[off(DATA+0xff8):off(DATA+0x1000)]=b'End.dll\0'
        self.mutate32(BLOCK+12+5*4,0)
        x=p.discover(self.ram);self.assertIsNone(x.error);self.assertEqual(x.modules[0]['name'],'End.dll')

class Handoff(unittest.TestCase):
    def test_ram_to_small_bundle_then_replay_after_ram_is_gone(self):
        ram=fixture();expected=p.discover(ram).modules
        manifest,blobs=p.snapshot(ram);del ram
        self.assertLess(sum(map(len,blobs)),65536)
        # JSON serialization is the actual persisted representation.
        manifest=json.loads(json.dumps(manifest))
        replayed=p.replay(manifest,blobs);self.assertIsNone(replayed.error)
        self.assertEqual(replayed.modules,expected)
        self.assertEqual(replayed.reader.read(VA+0x1000,0x1800),b'\x09\x00'*0xc00)
    def test_changed_chunk_is_refused(self):
        manifest,blobs=p.snapshot(fixture());bad=list(blobs)
        bad[0]=bytes([bad[0][0]^1])+bad[0][1:]
        self.assertIsNotNone(p.replay(manifest,bad).error)
    def test_changed_code_chunk_is_refused_by_hash_before_entry_selection(self):
        manifest,blobs=p.snapshot(fixture());bad=list(blobs)
        for i,c in enumerate(manifest['chunks']):
            target=off(TEXT+0x700)
            if c['offset']<=target<c['offset']+c['length']:
                value=bytearray(bad[i]);value[target-c['offset']]^=1;bad[i]=bytes(value);break
        else:self.fail('code was not recorded')
        self.assertIsNotNone(p.replay(manifest,bad).error)
    def test_missing_chunk_is_refused(self):
        manifest,blobs=p.snapshot(fixture())
        self.assertIsNotNone(p.replay(manifest,blobs[:-1]).error)
    def test_edited_entry_manifest_is_refused(self):
        manifest,blobs=p.snapshot(fixture());manifest['modules'][0]['entries'][0]['live']+=2
        self.assertIsNotNone(p.replay(manifest,blobs).error)
    def test_absent_proof_bytes_never_become_zero(self):
        manifest,blobs=p.snapshot(fixture());manifest['chunks']=manifest['chunks'][1:];blobs=blobs[1:]
        self.assertIsNotNone(p.replay(manifest,blobs).error)
    def test_new_unknown_format_is_refused(self):
        manifest,blobs=p.snapshot(fixture());manifest['format']='future-unrecognized'
        self.assertIsNotNone(p.replay(manifest,blobs).error)
class Persistence(unittest.TestCase):
    def setUp(self):
        import tempfile,types
        self.tmp=tempfile.TemporaryDirectory(prefix='wince-provenance-')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.run=self.root/'run';self.run.mkdir()
        self.cache=self.root/'cache';self.cache.mkdir()
        self.ram=fixture();self.memory=self.run/'memory.bin';self.memory.write_bytes(self.ram)
        self.block=dict(base=TEXT,virtuel=VA+0x1000,data=bytes(self.ram[off(TEXT):off(TEXT)+0x1800]),targets=set(),file='bloc-test.bin',disc=False)
        self.state=types.SimpleNamespace(root=self.cache,blocks=[self.block],wince_proofs={})
    @staticmethod
    def name_block(base,data,virtual):return 'bloc-'+hashlib.sha1(struct.pack('<II',base,virtual)+data).hexdigest()[:12]+'.bin'
    def capture(self):self.assertEqual(p.capture_ram(self.memory,self.run),1)
    def merge(self,**kwargs):return p.merge_capture(self.state,self.run,self.name_block,4096,**kwargs)
    def test_merge_after_ram_delete_then_reload_named_proof_and_repeat(self):
        self.capture();self.memory.unlink();self.assertEqual(self.merge(),2)
        self.assertFalse(self.block['disc']);self.assertEqual(self.block['targets'],{TEXT+0x100,TEXT+0x2c})
        files={f.name:f.read_bytes() for f in self.cache.iterdir()}
        proofs=p.load_proofs(self.cache,list(self.state.wince_proofs))
        self.assertEqual(p.named_targets(self.block['data'],TEXT,VA+0x1000,proofs),self.block['targets'])
        self.assertEqual(self.merge(),0)
        self.assertEqual(files,{f.name:f.read_bytes() for f in self.cache.iterdir()})
    def test_one_changed_code_byte_removes_named_override_only(self):
        self.capture();self.merge();bad=bytearray(self.block['data']);bad[0x900]^=1
        self.assertEqual(p.named_targets(bad,TEXT,VA+0x1000,self.state.wince_proofs),set())
        self.assertFalse(self.block['disc'])
    def test_retry_merge_persist_false_changes_no_cache_file(self):
        sentinel=self.cache/'keep.txt';sentinel.write_bytes(b'preserve')
        self.capture();before={f.name:f.read_bytes() for f in self.cache.iterdir()}
        self.assertEqual(self.merge(persist=False),2)
        self.assertEqual(before,{f.name:f.read_bytes() for f in self.cache.iterdir()})
    def test_missing_proof_chunk_is_optional_and_no_target_is_trusted(self):
        self.capture();self.merge();next(self.cache.glob('wince-chunk-*.bin')).unlink()
        proofs=p.load_proofs(self.cache,list(self.state.wince_proofs));self.assertEqual(proofs,{})
        self.assertEqual(p.named_targets(self.block['data'],TEXT,VA+0x1000,proofs),set())
    def test_malformed_optional_proof_does_not_raise(self):
        bad=b'[]';digest=hashlib.sha256(bad).hexdigest();(self.cache/('wince-proof-'+digest+'.json')).write_bytes(bad)
        self.assertEqual(p.load_proofs(self.cache,[digest]),{})
        bad=json.dumps(dict(chunks=[None])).encode();digest=hashlib.sha256(bad).hexdigest();(self.cache/('wince-proof-'+digest+'.json')).write_bytes(bad)
        self.assertEqual(p.load_proofs(self.cache,[digest]),{})
    def test_absent_boot_context_promotes_known_blocks_without_cloning_unknown(self):
        self.capture();self.state.blocks=[]
        self.assertEqual(self.merge(),0);self.assertEqual(self.state.blocks,[])
        self.assertEqual(list(self.cache.iterdir()),[])
    def test_contiguous_new_code_has_named_targets_and_keeps_ram_confidence(self):
        self.capture();self.state.blocks=[]
        self.assertEqual(self.merge(boot_code=b'\0'*0x4000),2)
        self.assertEqual(len(self.state.blocks),1);self.assertFalse(self.state.blocks[0]['disc'])
        self.assertEqual(self.state.blocks[0]['base'],TEXT)
    def test_noncontiguous_new_code_is_not_given_an_invented_physical_run(self):
        struct.pack_into('<I',self.ram,off(BLOCK+12+2*4),(TEXT+0x5000)&0x1fffffff|0x159)
        self.ram[off(TEXT+0x5000):off(TEXT+0x5800)]=self.ram[off(TEXT+0x1000):off(TEXT+0x1800)]
        self.memory.write_bytes(self.ram);self.capture();self.state.blocks=[]
        self.assertEqual(self.merge(boot_code=b'\0'*0x4000),0);self.assertEqual(self.state.blocks,[])
    def test_richest_exact_owner_receives_only_new_targets(self):
        import copy
        other=copy.deepcopy(self.block);other.update(file='bloc-richer.bin',targets={TEXT+0x100,TEXT+0x200})
        self.state.blocks.append(other);self.capture()
        self.assertEqual(self.merge(),1)
        self.assertEqual(self.block['targets'],set());self.assertIn(TEXT+0x2c,other['targets'])
    def test_existing_owner_of_each_target_is_preserved(self):
        import copy
        self.block['targets']={TEXT+0x2c}
        other=copy.deepcopy(self.block);other.update(file='bloc-other.bin',targets={TEXT+0x100})
        self.state.blocks.append(other);self.capture()
        self.assertEqual(self.merge(),0);self.assertEqual(self.block['targets'],{TEXT+0x2c});self.assertEqual(other['targets'],{TEXT+0x100})
    def test_proof_files_packaging_round_trip_replays_before_install(self):
        import zipfile
        self.capture();self.merge();refs=list(self.state.wince_proofs)
        archive=self.root/'proofs.zip'
        with zipfile.ZipFile(archive,'w') as z:
            for path,name in p.proof_files(self.cache,refs):z.write(path,name)
        restored=self.root/'restored'
        with zipfile.ZipFile(archive) as z:proofs=p.zip_proofs(z,refs,restored)
        self.assertEqual(set(proofs),set(refs))
        self.assertEqual(p.named_targets(self.block['data'],TEXT,VA+0x1000,proofs),self.block['targets'])
    def test_original_rom_same_module_code_is_not_cloned(self):
        import sys,types
        from unittest import mock
        self.capture();self.state.blocks=[]
        rom=types.SimpleNamespace(name='TestModule.dll',vbase=VA,sections=[types.SimpleNamespace(code=True,virtual=VA+0x1000,size=0x1800)],physical=lambda va:0x8c011000)
        boot=bytearray(0x4000);boot[0x1000:0x2800]=self.block['data']
        fake=types.SimpleNamespace(rom_modules=lambda code:[rom])
        with mock.patch.dict(sys.modules,{'wince_boot':fake}):
            self.assertEqual(self.merge(boot_code=bytes(boot)),0)
        self.assertEqual(self.state.blocks,[])
    def test_rom_skip_requires_name_virtual_section_and_all_code_bytes(self):
        import sys,types
        from unittest import mock
        self.capture()
        for difference in ['name','virtual','section','deep_byte']:
            with self.subTest(difference=difference):
                self.state.blocks=[];self.state.wince_proofs={}
                sec=types.SimpleNamespace(code=True,virtual=VA+0x1000,size=0x1800)
                rom=types.SimpleNamespace(name='TestModule.dll',vbase=VA,sections=[sec],physical=lambda va:0x8c011000)
                boot=bytearray(0x4000);boot[0x1000:0x2800]=self.block['data']
                if difference=='name':rom.name='Other.dll'
                if difference=='virtual':rom.vbase+=0x10000
                if difference=='section':sec.virtual+=0x100
                if difference=='deep_byte':boot[0x1700]^=1
                fake=types.SimpleNamespace(rom_modules=lambda code:[rom])
                with mock.patch.dict(sys.modules,{'wince_boot':fake}):
                    self.assertEqual(self.merge(boot_code=bytes(boot)),2)
                self.assertEqual(len(self.state.blocks),1)
    def test_moving_profile_root_copies_and_revalidates_proof_bytes(self):
        self.capture();self.merge();destination=self.root/'snapshot'
        saved=p.save_proofs(destination,self.state.wince_proofs)
        self.assertEqual(set(saved),set(self.state.wince_proofs))
        loaded=p.load_proofs(destination,list(saved))
        self.assertEqual(p.named_targets(self.block['data'],TEXT,VA+0x1000,loaded),self.block['targets'])
    def test_changed_in_memory_proof_is_not_written_on_snapshot(self):
        self.capture();self.merge();digest,proof=next(iter(self.state.wince_proofs.items()))
        manifest,blobs,found=proof;manifest['modules'][0]['entries'][0]['live']+=2
        destination=self.root/'invalid-snapshot'
        self.assertEqual(p.save_proofs(destination,{digest:(manifest,blobs,found)}),{})
        self.assertFalse(destination.exists())
    def test_same_section_available_is_read_once_per_immutable_memory(self):
        from unittest import mock
        manifest,blobs=p.snapshot(self.ram);proof=p.replay(manifest,blobs)
        with mock.patch.object(proof.reader,'read',side_effect=AssertionError('unexpected reread')):
            self.assertEqual(proof.reader.available(VA+0x1000,0x1800),self.block['data'])
            self.assertEqual(proof.reader.available(VA+0x1000,0x1800),self.block['data'])
if __name__=='__main__':unittest.main(verbosity=2)
