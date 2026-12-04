#ifndef PHANTOM_WATCHDOG_SYMBOLS_H
#define PHANTOM_WATCHDOG_SYMBOLS_H

/* DbgHelp does not read the DWARF emitted by the MinGW toolchain. Keep a
 * bounded index of this EXE's COFF function names as a fallback. All file,
 * allocation and symbol work runs while the game thread is running. */
typedef struct WatchdogSymbol {
    uint64_t address, section_end;
    char name[128];
} WatchdogSymbol;
static WatchdogSymbol *g_watch_symbols;
static size_t g_watch_symbol_count;
static uint64_t g_watch_image_base, g_watch_image_end;

static int watchdog_symbol_order(const void *a, const void *b) {
    const WatchdogSymbol *x=a, *y=b;
    if (x->address != y->address) return x->address < y->address ? -1 : 1;
    return strcmp(x->name, y->name);
}

static void watchdog_load_coff(void) {
    HMODULE module=GetModuleHandleW(NULL);
    const IMAGE_DOS_HEADER *dos=(const IMAGE_DOS_HEADER *)module;
    const IMAGE_NT_HEADERS64 *nt=(const IMAGE_NT_HEADERS64 *)((const char *)module+dos->e_lfanew);
    const IMAGE_SECTION_HEADER *sections=IMAGE_FIRST_SECTION(nt);
    g_watch_image_base=(uint64_t)(uintptr_t)module;
    g_watch_image_end=g_watch_image_base+nt->OptionalHeader.SizeOfImage;
    uint32_t count=nt->FileHeader.NumberOfSymbols;
    uint32_t offset=nt->FileHeader.PointerToSymbolTable;
    if (!offset || !count || count>1000000 || sizeof(IMAGE_SYMBOL)!=18) return;
    wchar_t path[32768];
    DWORD length=GetModuleFileNameW(module,path,sizeof path/sizeof path[0]);
    if (!length || length>=sizeof path/sizeof path[0]) return;
    FILE *file=_wfopen(path,L"rb");
    if (!file) return;
    IMAGE_SYMBOL *symbols=NULL;
    char *strings=NULL;
    uint64_t table_end=(uint64_t)offset+(uint64_t)count*sizeof(IMAGE_SYMBOL);
    uint32_t string_size=0;
    if (_fseeki64(file,0,SEEK_END)) goto done;
    __int64 size=_ftelli64(file);
    if (size<0 || table_end+4>(uint64_t)size || _fseeki64(file,table_end,SEEK_SET)) goto done;
    if (fread(&string_size,4,1,file)!=1 || string_size<4 || string_size>64u*1024u*1024u ||
        table_end+string_size>(uint64_t)size) goto done;
    symbols=malloc((size_t)count*sizeof *symbols);
    strings=malloc(string_size);
    if (!symbols || !strings || _fseeki64(file,offset,SEEK_SET)) goto done;
    if (fread(symbols,sizeof *symbols,count,file)!=count || fread(strings,1,string_size,file)!=string_size) goto done;
    size_t functions=0;
    for (size_t i=0;i<count;) {
        const IMAGE_SYMBOL *s=&symbols[i];
        if (s->SectionNumber>0 && s->SectionNumber<=nt->FileHeader.NumberOfSections &&
            (s->Type & 0x30u)==0x20u) ++functions;
        size_t next=i+1u+s->NumberOfAuxSymbols;
        if (next>count) goto done;
        i=next;
    }
    if (!functions || functions>250000) goto done;
    WatchdogSymbol *entries=calloc(functions,sizeof *entries);
    if (!entries) goto done;
    size_t used=0;
    for (size_t i=0;i<count;) {
        const IMAGE_SYMBOL *s=&symbols[i];
        if (s->SectionNumber>0 && s->SectionNumber<=nt->FileHeader.NumberOfSections &&
            (s->Type & 0x30u)==0x20u) {
            const IMAGE_SECTION_HEADER *section=&sections[s->SectionNumber-1];
            const char *name=NULL;
            char short_name[9]={0};
            if (s->N.Name.Short) {
                memcpy(short_name,s->N.ShortName,8); name=short_name;
            } else if (s->N.Name.Long>=4 && s->N.Name.Long<string_size &&
                       memchr(strings+s->N.Name.Long,0,string_size-s->N.Name.Long)) {
                name=strings+s->N.Name.Long;
            }
            uint32_t section_size=section->Misc.VirtualSize > section->SizeOfRawData ?
                                  section->Misc.VirtualSize : section->SizeOfRawData;
            if (name && *name && (section->Characteristics & IMAGE_SCN_CNT_CODE) && s->Value<section_size) {
                entries[used].address=g_watch_image_base+section->VirtualAddress+s->Value;
                entries[used].section_end=g_watch_image_base+section->VirtualAddress+section_size;
                snprintf(entries[used].name,sizeof entries[used].name,"%s",name);
                ++used;
            }
        }
        i+=1u+s->NumberOfAuxSymbols;
    }
    qsort(entries,used,sizeof *entries,watchdog_symbol_order);
    g_watch_symbols=entries; g_watch_symbol_count=used;
done:
    free(symbols); free(strings); fclose(file);
}

static const WatchdogSymbol *watchdog_coff_symbol(uint64_t pc) {
    if (pc<g_watch_image_base || pc>=g_watch_image_end) return NULL;
    size_t lo=0,hi=g_watch_symbol_count;
    while (lo<hi) { size_t mid=lo+(hi-lo)/2;
        if (g_watch_symbols[mid].address<=pc) lo=mid+1; else hi=mid;
    }
    return lo && pc<g_watch_symbols[lo-1].section_end ? &g_watch_symbols[lo-1] : NULL;
}

static void watchdog_print_frame(HANDLE process,int index,uint64_t pc) {
    IMAGEHLP_MODULE64 module={0}; module.SizeOfStruct=sizeof module;
    DWORD64 base=SymGetModuleBase64(process,pc);
    const char *name="?";
    if (SymGetModuleInfo64(process,pc,&module)) { name=module.ModuleName; base=module.BaseOfImage; }
    else if (pc>=g_watch_image_base && pc<g_watch_image_end) { name="game"; base=g_watch_image_base; }
    fprintf(stderr,"[WATCHDOG-FRAME] #%d pc=0x%016llX module=%s base=0x%016llX rva=0x%llX",
            index,(unsigned long long)pc,name,(unsigned long long)base,(unsigned long long)(base ? pc-base : pc));
    union { SYMBOL_INFO info; char bytes[sizeof(SYMBOL_INFO)+MAX_SYM_NAME]; } symbol;
    memset(&symbol,0,sizeof symbol);
    symbol.info.SizeOfStruct=sizeof(SYMBOL_INFO); symbol.info.MaxNameLen=MAX_SYM_NAME;
    DWORD64 displacement=0;
    if (SymFromAddr(process,pc,&displacement,&symbol.info)) {
        fprintf(stderr," symbol=%s+0x%llX source=dbghelp",symbol.info.Name,(unsigned long long)displacement);
    } else {
        const WatchdogSymbol *s=watchdog_coff_symbol(pc);
        if (s) fprintf(stderr," symbol=%s+0x%llX source=coff",s->name,(unsigned long long)(pc-s->address));
    }
    IMAGEHLP_LINE64 line={0}; line.SizeOfStruct=sizeof line;
    DWORD line_offset=0;
    if (SymGetLineFromAddr64(process,pc,&line_offset,&line))
        fprintf(stderr," file=%s:%lu+0x%lX",line.FileName,(unsigned long)line.LineNumber,(unsigned long)line_offset);
    fputc('\n',stderr);
}
#endif
