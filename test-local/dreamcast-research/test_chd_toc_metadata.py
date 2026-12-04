"""Native checks of the real CHD track getters; no disc or game is loaded."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

LAB=Path(__file__).resolve().parent
if LAB.name == 'work':
    LAB=Path(r'C:\Users\Novalys\Desktop\Dossier IA\PS1-Recomp-VF\test-local\dreamcast-research')
CLANG=LAB.parents[1]/'toolchain/bin/clang.exe'
SOURCE=LAB/'pal-prototype/pal_chd.c'
INCLUDE=LAB/'libchdr-6cde5348eb118da3baf94f75a69577a005a484fd/include'

def function(text,signature):
    start=text.index(signature);brace=text.index('{',start);end=brace+1;depth=1
    while depth:
        depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[start:end]

@unittest.skipUnless(CLANG.is_file() and SOURCE.is_file(),'local native toolchain required')
class ChdTocMetadata(unittest.TestCase):
    def test_actual_getters_report_fad_bounds_and_control(self):
        text=SOURCE.read_text(encoding='utf-8')
        declaration=re.search(r'typedef struct \{[^\n]+\} Track;',text).group()
        body='\n'.join(function(text,s) for s in ('unsigned pal_chd_track_count(void)', 'int pal_chd_track_info('))
        main=r'''
int main(void) {
    uint32_t first=123,end=456; unsigned control=7;
    assert(pal_chd_track_count()==0);
    assert(pal_chd_track_info(1,&first,&end,&control)==-1);
    assert(first==123 && end==456 && control==7);
    ntracks=4;
    tracks[0]=(Track){0,300,0,1,4};tracks[1]=(Track){300,1000,300,0,0};
    tracks[2]=(Track){45000,50000,1000,1,4};tracks[3]=(Track){50000,51000,6000,0,0};
    assert(pal_chd_track_count()==4);
    assert(pal_chd_track_info(0,0,0,0)==-1 && pal_chd_track_info(5,0,0,0)==-1);
    assert(!pal_chd_track_info(3,&first,&end,&control));
    assert(first==45150 && end==50150 && control==4);
    assert(!pal_chd_track_info(4,&first,&end,&control));
    assert(first==50150 && end==51150 && control==0);
    assert(!pal_chd_track_info(1,0,0,0));
    tracks[0].end=tracks[0].start;
    assert(pal_chd_track_info(1,&first,&end,&control)==-1);
    tracks[0].end=0xffffff;
    assert(pal_chd_track_info(1,&first,&end,&control)==-1);
    return 0;
}
'''
        code='#include <stdint.h>\n#include <assert.h>\n'+declaration+'\nstatic Track tracks[99];\nstatic unsigned ntracks;\n'+body+main
        with tempfile.TemporaryDirectory(prefix='phantom-chd-metadata-') as temp:
            folder=Path(temp).resolve()
            self.assertTrue(folder.is_relative_to(Path(tempfile.gettempdir()).resolve()))
            cpp=folder/'metadata.c';cpp.write_text(code,encoding='utf-8')
            exe=folder/'metadata.exe'
            result=subprocess.run([str(CLANG),'-std=c11','-O1',str(cpp),'-o',str(exe)],capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_complete_reader_still_compiles(self):
        result=subprocess.run([str(CLANG),'-std=c11','-fsyntax-only','-I',str(INCLUDE),str(SOURCE)],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)

if __name__=='__main__':unittest.main()
