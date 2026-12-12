"""Bounded SH-4 WinCE 2.x RAM module/entry discovery with replayable provenance.

Pure reader. No profile mutation, target heuristics, executable decoding, or mask.
The caller must still prove each native function's complete guard before using it.
Only the observed SH-4 kernel handler/layout is supported; other kernels fail shut.
"""
from dataclasses import dataclass
import struct

HANDLER = (0x5173,0x5072,0x4111,0x8B23,0x4119,0x6213,0x4129,0x4101,0x4108,0x001E,0x6123,0x932B,0x4119,0x2139,0x4108,0x011E,0x5345,0x4111,0x8D31,0x6023,0x5210,0x710C,0x2328,0x892C,0x4009,0xC93C,0x001E,0xC801,0x8927,0x6103,0x70FF,0xE3E3,0x413D,0x171D,0x1701,0x0038)
MAX_MODULES, MAX_OBJECTS, MAX_EXPORTS, MAX_IMAGE = 128, 31, 65535, 2 << 20
MAX_PROOFS = 128
FEATURES = ('sh4-pdata-v1', 'sh4-process-pdata-v1')

class InvalidLayout(ValueError):
    pass

def require(value, message):
    if not value:
        raise InvalidLayout(message)

@dataclass(frozen=True)
class Discovery:
    modules: tuple
    error: str | None = None
    reader: object | None = None

class Memory:
    def __init__(self, ram, kdata, vbr):
        self.ram = memoryview(ram)
        self._available_cache = {}
        self.kdata, self.ttb = kdata, kdata + 0xa0
        require(self.kernel(vbr+0x400, len(HANDLER)*2) == struct.pack('<%dH' % len(HANDLER), *HANDLER), 'unsupported kernel handler')
        require(self.kernel(vbr+0x470, 2) == b'\xff\x01', 'unsupported kernel section mask')
        self.process = self.kword(kdata+0x90)
        self.thread = self.kword(kdata+0x94)
        require(self.kword(self.thread+12) == self.process, 'thread/process mismatch')
        self.key = self.kword(self.thread+20)
        process_key = self.kword(self.process+20)
        slot = self.kword(self.process+12)
        require(process_key and self.key & process_key, 'invalid process access key')
        require(slot < 0x40000000 and not slot & 0x1ffffff, 'invalid process slot')
        require(self.kword(self.ttb) == self.kword(self.ttb+(slot>>25)*4), 'current section alias mismatch')

    def physical(self, address, length):
        offset = (address & 0x1fffffff) - 0xc000000
        require(0 <= length <= MAX_IMAGE and 0 <= offset <= len(self.ram)-length, 'physical memory outside capture')
        return self.ram[offset:offset+length].tobytes()

    def kernel(self, address, length):
        require(isinstance(address,int) and 0 <= address <= 0xffffffff and address & 0xc0000000 == 0x80000000, 'non-kernel structure pointer')
        return self.physical(address,length)

    def kword(self, address):
        require(not address & 3, 'unaligned structure pointer')
        return int.from_bytes(self.kernel(address,4),'little')

    def mapping(self, address):
        require(isinstance(address,int) and 0 <= address < 0x80000000, 'non-user virtual code address')
        section = self.kword(self.ttb+(address>>25)*4)
        block = self.kword(section+((address>>16)&511)*4)
        require(self.kword(block) & self.key, 'inaccessible virtual block')
        entry = self.kword(block+12+((address>>12)&15)*4)
        require(entry & 1 and (entry-1) & 0x100, 'unmapped virtual page')
        ptel = entry-1
        size = (1024,4096,65536,1048576)[((ptel>>6)&2)|((ptel>>4)&1)]
        physical = (ptel & 0x1ffffc00 & ~(size-1)) | (address & (size-1))
        self.physical(physical,1)
        return physical

    def read(self, address, length):
        require(0 <= length <= MAX_IMAGE and 0 <= address <= 0x80000000-length, 'virtual read outside bounds')
        out = bytearray()
        while length:
            count = min(length,1024-(address&1023))
            out.extend(self.physical(self.mapping(address),count))
            length -= count; address += count
        return bytes(out)

    def string(self, address, limit=128):
        # Read only through the terminator, so a valid name at the end of a page
        # does not require the following page to be present.
        out=bytearray()
        for i in range(limit):
            value=self.read(address+i,1)[0]
            if value==0:
                require(out, 'empty name')
                return out.decode('ascii')
            require(32 <= value < 127, 'non-ASCII name')
            out.append(value)
        raise InvalidLayout('unterminated name')

    def available(self,address,length):
        key=(address,length)
        if key not in self._available_cache:
            try:self._available_cache[key]=self.read(address,length)
            except InvalidLayout:self._available_cache[key]=None
        return self._available_cache[key]

def _pdata_entries(mem, raw, vbase, image_size, sections, directory_offset=0x98):
    """Typed IMAGE_CE_RUNTIME_FUNCTION_ENTRY records, never raw pointer runs.

    The loader's exception directory is e32_lite directory 3 (+0x98/+0x9c).
    Microsoft PE Format, "The .pdata Section", defines the SH3/SH4 CE pair:
    function VA; prolog instructions8, function instructions22, width1, EH1.
    https://learn.microsoft.com/en-us/windows/win32/debug/pe-format#the-pdata-section
    Validate the whole table before admitting any entry from this optional source.
    """
    rva, size = struct.unpack_from('<II', raw, directory_offset)
    require(bool(rva) == bool(size), 'inconsistent exception directory')
    if not size:return ()
    require(not rva & 3 and not size & 7 and 0 < size <= MAX_EXPORTS * 8
            and rva <= image_size - size, 'invalid exception directory bounds')
    # A writable/executable section is not the supported read-only table layout.
    owner = next((s for s in sections if s['rva'] <= rva
                  and rva + size <= s['rva'] + s['length']), None)
    require(owner is not None and owner['flags'] & 0x40000040 == 0x40000040
            and not owner['flags'] & 0xa0000000
            and owner['real'] != 0, 'exception table outside read-only data')
    table = mem.read(vbase + rva, size)
    records = []; previous_end = vbase
    for live, packed in struct.iter_unpack('<II', table):
        # SH4 instructions are 16 bits. Do not reinterpret a different width.
        require(not packed & 0x40000000, 'unsupported exception instruction width')
        length = ((packed >> 8) & 0x3fffff) * 2
        prolog = (packed & 255) * 2
        require(not live & 1 and length > 0 and prolog <= length
                and previous_end <= live < vbase + image_size
                and live + length <= vbase + image_size, 'invalid exception function interval')
        sec = next((s for s in sections if s['code'] and vbase + s['rva'] <= live
                    and live + length <= vbase + s['rva'] + s['length']), None)
        require(sec is not None, 'exception function outside one executable section')
        # EH is a presence flag, not an extra pointer or part of the length.
        records.append(live)
        previous_end = live + length
    return tuple(records)


def _process_image(mem):
    """Optional main image for the supported CE 2.11 PROCESS/e32_lite layout.

    Unlike a MODULE, PROCESS stores e32_lite at +0x58 and its o32 pointer at
    +0x98. The compact header is objcnt16, CE major/minor8, stackmax32,
    vbase32, vsize32, then six directory pairs. The layout was corroborated
    against the original PE: image base/size, CE version, stack reserve, all
    six directories, all section descriptors and complete CODE/.pdata bytes.
    This is not a search for plausible pointers in arbitrary process memory.
    """
    raw=mem.kernel(mem.process,0x9c)
    word=lambda off:int.from_bytes(raw[off:off+4],'little')
    slot=word(12)
    require(raw[0]<31 and slot==(raw[0]+1)<<25,'unsupported PROCESS slot layout')
    count,major,minor=struct.unpack_from('<HBB',raw,0x58)
    require((major,minor)==(2,11),'unsupported PROCESS executable header')
    stackmax,vbase,size=struct.unpack_from('<III',raw,0x5c)
    require(0<count<=MAX_OBJECTS and 0<stackmax<=MAX_IMAGE and not stackmax&0xfff,
            'invalid PROCESS image dimensions')
    require(0x10000<=vbase<0x2000000 and not vbase&0xffff and word(0x18)==vbase
            and 0<size<=MAX_IMAGE and vbase+size<=0x2000000,'invalid PROCESS image base')
    name=mem.string(word(0x20),256)
    require(name.lower().endswith('.exe') and '/' not in name and '\\' not in name,
            'unsupported PROCESS executable name')
    table=word(0x98)
    sections=[]
    for i in range(count):
        length,rva,real,access,flags,psize,file_offset=struct.unpack('<7I',mem.read(table+i*28,28))
        require(length and rva<size and length<=size-rva,'PROCESS section outside image')
        require(real in (0,vbase+rva),'invalid PROCESS section loader address')
        code=bool(flags&0x20 and flags&0x20000000)
        require(not code or real==vbase+rva,'discarded PROCESS executable section')
        sections.append(dict(index=i,rva=rva,length=length,real=real,access=access,
                             flags=flags,psize=psize,file_offset=file_offset,code=code))
    require(any(s['code']for s in sections),'no PROCESS executable section')
    intervals=sorted((s['rva'],s['rva']+s['length'])for s in sections)
    require(all(a[1]<=b[0]for a,b in zip(intervals,intervals[1:])),'overlapping PROCESS sections')
    starts=_pdata_entries(mem,raw,vbase,size,sections,0x80)
    entries=[]
    for live in starts:
        sec=next(s for s in sections if s['code'] and vbase+s['rva']<=live<vbase+s['rva']+s['length'])
        if mem.available(vbase+sec['rva'],sec['length']) is None:continue
        entries.append(dict(live=live,physical=mem.mapping(live)|0x80000000,
                            kinds=['process-pdata'],names=[]))
    return dict(name=name,descriptor=mem.process,loadbase=vbase,virtual_base=vbase,
                image_size=size,initializer=0,sections=sections,entries=entries,
                data_exports=[],forwarders=[],source='process')


def _discover(ram, kdata, vbr, reader_type=Memory, *, features=FEATURES):
    require(isinstance(features, (list, tuple)) and len(features) <= len(FEATURES)
            and all(f in FEATURES for f in features) and len(set(features)) == len(features),
            'unsupported provenance features')
    mem=reader_type(ram,kdata,vbr)
    modules=[]; seen=set(); descriptor=mem.kword(kdata+0x324)
    while descriptor:
        require(len(modules)<MAX_MODULES and descriptor not in seen, 'module list cycle or excessive count')
        seen.add(descriptor)
        require(mem.kword(descriptor)==descriptor, 'invalid module self pointer')
        raw=mem.kernel(descriptor,0xb8)
        word=lambda off: int.from_bytes(raw[off:off+4],'little')
        name=mem.string(word(8))
        require(name.lower().endswith(('.dll','.exe')), 'unsupported module name')
        loadbase,init=word(0x50),word(0x5c)
        vbase=loadbase&0x1ffffff
        count=word(0x70)&0xffff
        size,table=word(0x7c),word(0xb0)
        require(loadbase>>25==1 and not loadbase&0xffff, 'invalid loader module base')
        require(0 < count <= MAX_OBJECTS and 0 < size <= MAX_IMAGE, 'invalid image dimensions')
        require(vbase+size <= 0x2000000, 'module image crosses process slot')
        sections=[]
        for i in range(count):
            fields=struct.unpack('<7I',mem.read(table+i*28,28))
            length,rva,real,access,flags,psize,file_offset=fields
            require(length and rva < size and length <= size-rva, 'section outside image')
            require(real in (0,loadbase+rva), 'invalid section loader address')
            code=bool(flags&0x20 and flags&0x20000000)
            require(not code or real==loadbase+rva, 'discarded executable section')
            sections.append(dict(index=i,rva=rva,length=length,real=real,access=access,flags=flags,psize=psize,file_offset=file_offset,code=code))
        require(any(s['code'] for s in sections), 'no executable section')
        # Overlapping sections make code-vs-data classification ambiguous.
        intervals=sorted((s['rva'],s['rva']+s['length']) for s in sections)
        require(all(a[1]<=b[0] for a,b in zip(intervals,intervals[1:])), 'overlapping image sections')
        def code_section(rva):
            return next((s for s in sections if s['code'] and s['rva']<=rva<s['rva']+s['length']),None)
        entries={}; data_exports=[];forwarders=[]
        def entry(rva,kind,names=()):
            require(not rva&1 and code_section(rva) is not None, 'entry outside executable section')
            live=vbase+rva;sec=code_section(rva)
            # Native translation may inspect the entire section. Never pretend
            # an inaccessible piece was captured or replace it with zeroes.
            if mem.available(vbase+sec['rva'],sec['length']) is None:return
            d=entries.setdefault(live,dict(live=live,physical=mem.mapping(live)|0x80000000,kinds=[],names=[]))
            d['kinds'].append(kind);d['names'].extend(names)
        if init:
            require(init<0x2000000 and vbase<=init<vbase+size, 'initializer outside image')
            entry(init-vbase,'initializer')
        erva,esz=word(0x80),word(0x84)
        require(bool(erva)==bool(esz), 'inconsistent export directory')
        if esz:
            require(40<=esz<=size and erva<=size-esz, 'export directory outside image')
            directory=mem.read(loadbase+erva,40)
            total,names_count,functions,names,ordinals=struct.unpack_from('<5I',directory,20)
            require(total<=MAX_EXPORTS and names_count<=total, 'excessive export dimensions')
            require(functions<=size-total*4 and names<=size-names_count*4 and ordinals<=size-names_count*2, 'export arrays outside image')
            fns=struct.unpack('<%dI'%total,mem.read(loadbase+functions,total*4))
            nrs=struct.unpack('<%dI'%names_count,mem.read(loadbase+names,names_count*4))
            ors=struct.unpack('<%dH'%names_count,mem.read(loadbase+ordinals,names_count*2))
            labels={}
            for nr,ordinal in zip(nrs,ors):
                require(ordinal<total and nr<size, 'invalid named export')
                labels.setdefault(ordinal,[]).append(mem.string(loadbase+nr, min(256,size-nr)))
            for ordinal,rva in enumerate(fns):
                if not rva:continue
                if erva<=rva<erva+esz:
                    forwarders.append(mem.string(loadbase+rva,min(256,erva+esz-rva)))
                elif code_section(rva) is not None:
                    entry(rva,'export',labels.get(ordinal,()))
                elif any(s['rva']<=rva<s['rva']+s['length'] for s in sections):
                    data_exports.append(rva)
                else:
                    raise InvalidLayout('export outside image sections')
        if 'sh4-pdata-v1' in features:
            try: pdata = _pdata_entries(mem, raw, vbase, size, sections)
            except InvalidLayout: pdata = ()
            for live in pdata:entry(live-vbase, 'pdata')
        modules.append(dict(name=name,descriptor=descriptor,loadbase=loadbase,virtual_base=vbase,image_size=size,initializer=init,sections=sections,entries=list(entries.values()),data_exports=data_exports,forwarders=forwarders))
        descriptor=word(4)
    require(modules, 'empty module list')
    if 'sh4-process-pdata-v1' in features and len(modules)<MAX_MODULES:
        try:main=_process_image(mem)
        except InvalidLayout:main=None
        if main is not None:modules.append(main)
    return Discovery(tuple(modules))

def discover(ram, *, kdata=0x8c145800, vbr=0x8c012110, features=FEATURES):
    """All-or-nothing structural proof. Unknown/unmapped optional code is omitted.

    Returns entry provenance only; it never declares code guard equivalence.
    Caller can reconstitute code through Memory.read and compare full native
    guard closure before committing any target to a learned profile.
    """
    try:
        return _discover(ram,kdata,vbr,features=features)
    except InvalidLayout as error:
        return Discovery((),str(error))

# learning_run -> merge_run handoff. The recorder keeps only bytes the
# structural proof actually read (code plus page tables/descriptors/exports).
# merge_run replays every read from these chunks; absent bytes cannot become 0.
def snapshot(ram, *, kdata=0x8c145800, vbr=0x8c012110, features=FEATURES):
    import hashlib
    ranges=[]
    class TraceMemory(Memory):
        def physical(self,address,length):
            value=super().physical(address,length)
            start=(address&0x1fffffff)-0xc000000
            if length:ranges.append((start,start+length))
            return value
    found=_discover(ram,kdata,vbr,TraceMemory,features=features)
    merged=[]
    for start,end in sorted(ranges):
        if merged and start<=merged[-1][1]:merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
        else:merged.append((start,end))
    blobs=tuple(bytes(ram[start:end]) for start,end in merged)
    chunks=[dict(offset=start,length=end-start,sha256=hashlib.sha256(blob).hexdigest()) for (start,end),blob in zip(merged,blobs)]
    manifest=dict(format='phantom-wince-module-provenance-v1',features=list(features),ram_size=len(ram),ram_sha256=hashlib.sha256(ram).hexdigest(),kdata=kdata,vbr=vbr,chunks=chunks,modules=list(found.modules))
    return manifest,blobs

def replay(manifest,blobs):
    """Revalidate a small captured proof after full-RAM deletion. No zero filling."""
    import bisect,hashlib
    try:
        require(isinstance(manifest,dict) and manifest.get('format')=='phantom-wince-module-provenance-v1','unsupported manifest')
        # Absence means an original exports/initializer-only sparse bundle.
        # Replaying it must never demand newly introduced optional table bytes.
        features=manifest.get('features',[])
        require(isinstance(features,list),'invalid provenance features')
        size=manifest.get('ram_size')
        require(type(size) is int and 0<size<=32<<20,'invalid captured RAM size')
        chunks=manifest.get('chunks')
        require(isinstance(chunks,list) and len(chunks)<=8192 and len(chunks)==len(blobs),'invalid provenance chunk count')
        starts=[];ends=[];values=[];previous=-1
        for chunk,blob in zip(chunks,blobs):
            start,length=chunk.get('offset'),chunk.get('length')
            require(type(start) is int and type(length) is int and length>0 and 0<=start<=size-length and start>previous,'invalid provenance chunk interval')
            require(isinstance(blob,(bytes,bytearray)) and len(blob)==length and hashlib.sha256(blob).hexdigest()==chunk.get('sha256'),'provenance chunk hash mismatch')
            starts.append(start);ends.append(start+length);values.append(bytes(blob));previous=start+length-1
        readers=[]
        class SparseMemory(Memory):
            def __init__(self,*args):
                super().__init__(*args);readers.append(self)
            def physical(self,address,length):
                offset=(address&0x1fffffff)-0xc000000
                require(0<=length<=MAX_IMAGE and 0<=offset<=size-length,'physical memory outside capture')
                if not length:return b''
                i=bisect.bisect_right(starts,offset)-1
                require(i>=0 and offset+length<=ends[i],'unrecorded provenance memory read')
                return values[i][offset-starts[i]:offset-starts[i]+length]
        found=_discover(b'',manifest.get('kdata'),manifest.get('vbr'),SparseMemory,features=features)
        require(list(found.modules)==manifest.get('modules'),'replayed entries differ from manifest')
        return Discovery(found.modules,reader=readers[0])
    except (InvalidLayout,TypeError,AttributeError) as error:
        return Discovery((),str(error))

# Persistence/learning adapter. File names are hashes; a malformed
# optional proof is ignored without changing ordinary learning/confidence.
RUN_MANIFEST='wince-modules.json'
def _proof_name(digest):
    import re
    require(isinstance(digest,str) and re.fullmatch('[0-9a-f]{64}',digest) is not None,'invalid proof name')
    return 'wince-proof-'+digest+'.json'
def _chunk_name(digest):
    _proof_name(digest)
    return 'wince-chunk-'+digest+'.bin'
def _encode(value):
    import json
    return json.dumps(value,sort_keys=True,separators=(',',':')).encode('utf-8')
def _put(directory,name,data):
    path=directory/name
    directory.mkdir(parents=True,exist_ok=True)
    if path.exists():
        require(path.stat().st_size==len(data) and path.read_bytes()==data,'existing provenance content changed')
        return
    temporary=path.with_name(path.name+'.tmp')
    temporary.write_bytes(data);temporary.replace(path)
def _save(directory,manifest,blobs):
    import hashlib
    encoded=_encode(manifest);digest=hashlib.sha256(encoded).hexdigest()
    for c,b in zip(manifest['chunks'],blobs):_put(directory,_chunk_name(c['sha256']),b)
    _put(directory,_proof_name(digest),encoded)
    return digest

def load_proof(directory,digest):
    import hashlib,json
    path=directory/_proof_name(digest)
    require(path.stat().st_size<=4<<20,'oversized proof manifest')
    data=path.read_bytes()
    require(len(data)<=4<<20 and hashlib.sha256(data).hexdigest()==digest,'proof manifest hash mismatch')
    manifest=json.loads(data);require(isinstance(manifest,dict),'invalid proof manifest')
    chunks=manifest.get('chunks')
    require(isinstance(chunks,list) and len(chunks)<=8192,'invalid chunk list')
    blobs=[];total=0
    for c in chunks:
        require(isinstance(c,dict),'invalid chunk record')
        length=c.get('length');require(type(length) is int and 0<length<=32<<20,'invalid chunk size')
        total+=length;require(total<=32<<20,'provenance exceeds RAM size bound')
        path=directory/_chunk_name(c.get('sha256'))
        require(path.stat().st_size==length,'provenance chunk length mismatch')
        blobs.append(path.read_bytes())
    found=replay(manifest,blobs);require(found.error is None,found.error or 'invalid proof')
    return manifest,tuple(blobs),found

def combine_proofs(existing,incoming):
    """Check the complete resulting authority set before any mutation or I/O."""
    require(isinstance(existing,dict) and isinstance(incoming,dict),'invalid proof sets')
    combined=dict(existing);combined.update(incoming)
    require(len(combined)<=MAX_PROOFS,'too many WinCE provenance proofs')
    return combined

def load_proofs(directory,digests):
    proofs={}
    if not isinstance(digests,list) or len(digests)>MAX_PROOFS:return proofs
    for digest in digests:
        try:proofs[digest]=load_proof(directory,digest)
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
    return proofs

def capture_ram(memory_path,out):
    """Called BEFORE garder_mots_memoire may remove the full RAM file."""
    import json
    try:
        manifest,blobs=snapshot(memory_path.read_bytes())
        digest=_save(out,manifest,blobs)
        (out/RUN_MANIFEST).write_bytes(_encode(dict(format='phantom-wince-module-run-v1',proofs=[digest])))
        return len(manifest['modules'])
    except (OSError,ValueError,TypeError,KeyError):
        return 0

def named_targets(data,base,virtuel,proofs):
    """Only typed sources whose complete captured CODE span equals this block.

    This grants no disc flag and changes no generic code-start heuristic.
    Existing native complete guards continue to validate executable selection.
    """
    result=set()
    if virtuel is None:return result
    vbase=virtuel&0x1ffffff
    for _manifest,_blobs,found in proofs.values():
        for module in found.modules:
            for sec in module['sections']:
                if not sec['code']:continue
                start=module['virtual_base']+sec['rva'];length=sec['length']
                value=found.reader.available(start,length)
                if value is None:continue
                soff=(start-vbase)&0x1ffffff;boff=(vbase-start)&0x1ffffff
                equal=(soff+length<=len(data) and data[soff:soff+length]==value)
                equal|=(boff+len(data)<=length and value[boff:boff+len(data)]==data)
                if not equal:continue
                for entry in module['entries']:
                    live=entry['live'];offset=(live-vbase)&0x1ffffff
                    if start<=live<start+length and offset+2<=len(data):result.add(base+offset)
    return result

def merge_capture(learned,run_dir,name_block,max_targets, *, persist=True, boot_code=None):
    """Plan the whole named merge, bound proofs, then persist and commit it.

    A fresh snapshot with no new targets does not need another proof. When
    multiple snapshots add targets, their union must fit before the first
    target, block or proof is changed in the caller's state.
    """
    from types import SimpleNamespace
    combine_proofs(learned.wince_proofs,{})
    draft=SimpleNamespace(root=learned.root,
        blocks=[dict(block,targets=set(block['targets'])) for block in learned.blocks],
        wince_proofs=dict(learned.wince_proofs))
    new=_merge_capture(draft,run_dir,name_block,max_targets,persist=False,boot_code=boot_code)
    combined=combine_proofs(learned.wince_proofs,draft.wince_proofs)
    if persist:
        for digest in combined.keys()-learned.wince_proofs.keys():
            manifest,blobs,_found=combined[digest]
            _save(learned.root,manifest,blobs)
    original_count=len(learned.blocks)
    for original,planned in zip(learned.blocks,draft.blocks[:original_count]):
        original['targets'].update(planned['targets'])
    learned.blocks.extend(draft.blocks[original_count:])
    learned.wince_proofs=combined
    return new

def _merge_capture(learned,run_dir,name_block,max_targets, *, persist=True, boot_code=None):
    """Merge real exports, initializers and typed .pdata. No address scanning."""
    import json
    try:
        pointer=json.loads((run_dir/RUN_MANIFEST).read_bytes())
        if not isinstance(pointer,dict) or pointer.get('format')!='phantom-wince-module-run-v1':return 0
        incoming=load_proofs(run_dir,pointer.get('proofs'))
    except (OSError,ValueError,TypeError):return 0
    new=0;original_modules=None
    for digest,proof in incoming.items():
        manifest,blobs,found=proof
        added=False
        for module in found.modules:
            for sec in module['sections']:
                if not sec['code']:continue
                virtual=module['virtual_base']+sec['rva'];length=sec['length']
                data=found.reader.available(virtual,length)
                if data is None:continue
                entries=[e for e in module['entries'] if virtual<=e['live']<virtual+length]
                if not entries:continue
                owners=[]
                for block in learned.blocks:
                    if block.get('virtuel') is None:continue
                    offset=(virtual-block['virtuel'])&0x1ffffff
                    inside=(block['virtuel']-virtual)&0x1ffffff
                    equal=(offset+length<=len(block['data'])
                           and block['data'][offset:offset+length]==data)
                    equal|=(inside+len(block['data'])<=length
                            and data[inside:inside+len(block['data'])]==block['data'])
                    if equal:owners.append(block)
                if not owners:
                    # Without original BOOT bytes, promote known blocks only.
                    # Otherwise XIP OS sections would be cloned into learning.
                    if boot_code is None:continue
                    from wince_boot import rom_modules
                    if original_modules is None:original_modules=rom_modules(boot_code)
                    rom=next((x for x in original_modules if x.name.lower()==module['name'].lower() and x.vbase==module['virtual_base']),None)
                    rom_section=next((x for x in rom.sections if x.code and x.virtual==virtual and length<=x.size),None) if rom else None
                    original=rom.physical(virtual) if rom_section else -1
                    offset=original-0x8c010000
                    if original>=0 and 0<=offset<=len(boot_code)-length and boot_code[offset:offset+length]==data:continue
                    # No invented physical layout: new blocks require actual
                    # contiguity for every minimum-size SH-4 page.
                    physical=found.reader.mapping(virtual)|0x80000000
                    contiguous=all((found.reader.mapping(a)|0x80000000)==physical+a-virtual for a in range(virtual,virtual+length,1024))
                    contiguous &= (found.reader.mapping(virtual+length-1)|0x80000000)==physical+length-1
                    if not contiguous:continue
                    block=dict(base=physical,virtuel=virtual,data=data,file=name_block(physical,data,virtual),targets=set(),disc=False)
                    learned.blocks.append(block);owners=[block]
                owners.sort(key=lambda b:(-len(b['targets']),-len(b['data']),b['file']))
                for entry in entries:
                    eligible=[b for b in owners if ((entry['live']-b['virtuel'])&0x1ffffff)+2<=len(b['data'])]
                    # A partial exact owner grants no authority outside its
                    # captured bytes. Never clone the entire section merely
                    # to fill a gap: a cross-boundary function needs explicit
                    # continuation/guard proof before another fragment is used.
                    if not eligible:continue
                    existing=next((b for b in eligible if b['base']+((entry['live']-b['virtuel'])&0x1ffffff) in b['targets']),None)
                    block=existing or eligible[0]
                    target=block['base']+((entry['live']-block['virtuel'])&0x1ffffff)
                    if target not in block['targets'] and len(block['targets'])<max_targets:
                        block['targets'].add(target);new+=1;added=True
        if added:
            if persist:_save(learned.root,manifest,blobs)
            learned.wince_proofs[digest]=proof
    return new

def proof_files(directory,digests):
    files={}
    for digest,(manifest,_blobs,_found) in load_proofs(directory,digests).items():
        name=_proof_name(digest);files[name]=(directory/name,'apprentissage/'+name)
        for c in manifest['chunks']:
            name=_chunk_name(c['sha256']);files[name]=(directory/name,'apprentissage/'+name)
    return list(files.values())

def zip_proofs(archive,digests,directory, *, persist=True):
    """Replay packaged proofs before installing them alongside learned blocks."""
    import hashlib,json
    proofs={}
    if not isinstance(digests,list) or len(digests)>MAX_PROOFS:return proofs
    for digest in digests:
        try:
            name='apprentissage/'+_proof_name(digest)
            require(archive.getinfo(name).file_size<=4<<20,'oversized proof manifest')
            encoded=archive.read(name);require(hashlib.sha256(encoded).hexdigest()==digest,'packaged proof hash mismatch')
            manifest=json.loads(encoded);chunks=manifest['chunks'];require(isinstance(chunks,list) and len(chunks)<=8192,'invalid packaged chunk list')
            blobs=[];total=0
            for c in chunks:
                name='apprentissage/'+_chunk_name(c['sha256']);length=c['length'];total+=length
                require(type(length) is int and 0<length and total<=32<<20 and archive.getinfo(name).file_size==length,'oversized packaged proof')
                blobs.append(archive.read(name))
            found=replay(manifest,blobs);require(found.error is None,found.error or 'invalid packaged proof')
            require(hashlib.sha256(_encode(manifest)).hexdigest()==digest,'noncanonical packaged proof')
            if persist:_save(directory,manifest,blobs)
            proofs[digest]=(manifest,tuple(blobs),found)
        except (OSError,ValueError,KeyError,TypeError):continue
    return proofs

def save_proofs(directory,proofs):
    """Revalidate and copy proof bytes when a Learned snapshot changes root."""
    import hashlib
    saved={}
    if not isinstance(proofs,dict):return saved
    require(len(proofs)<=MAX_PROOFS,'too many WinCE provenance proofs')
    for digest,proof in proofs.items():
        try:
            _proof_name(digest)
            manifest,blobs,_old_found=proof
            require(hashlib.sha256(_encode(manifest)).hexdigest()==digest,'noncanonical proof identity')
            found=replay(manifest,blobs);require(found.error is None,found.error or 'invalid proof')
            require(_save(directory,manifest,blobs)==digest,'changed proof identity')
            saved[digest]=(manifest,tuple(bytes(b) for b in blobs),found)
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
    return saved
