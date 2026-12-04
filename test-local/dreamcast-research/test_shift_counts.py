"""Execute emitted SHAD/SHLD, including negative counts outside [-32,-1].

Primary reference: flyinghead/flycast core/hw/sh4/interpr/sh4_opcodes.cpp,
i0100_nnnn_mmmm_1100 and i0100_nnnn_mmmm_1101. Only the low five count
bits participate; negative multiples of 32 mean a full right shift.
Expected results are computed independently with Python arbitrary precision.
"""
from pathlib import Path
import importlib.util,os,random,subprocess,tempfile,unittest
LAB=Path(__file__).resolve().parent
CLANG=LAB.parents[1]/'toolchain/bin/clang.exe'

def reference(value,count,arithmetic):
    value &= 0xffffffff;count &= 0xffffffff
    if count < 0x80000000:return (value << (count & 31)) & 0xffffffff
    right=(-count) & 31
    if not right:return 0xffffffff if arithmetic and value & 0x80000000 else 0
    signed=value-0x100000000 if arithmetic and value & 0x80000000 else value
    return (signed >> right) & 0xffffffff

@unittest.skipUnless(CLANG.is_file(),'native clang required')
class ShiftCounts(unittest.TestCase):
    def test_all_registers_aliases_negative_counts_and_extremes(self):
        spec=importlib.util.spec_from_file_location('shift_compiler',LAB/'dcrecomp/tools/static_recompile.py')
        compiler=importlib.util.module_from_spec(spec);spec.loader.exec_module(compiler)
        translator=compiler.SH4Recompiler(b'')
        counts=[0,1,2,31,32,33,63,64,127,-1,-2,-31,-32,-33,-34,-63,-64,-65,
                0x80000000,0x80000001,0x80000002,0xfffff001]
        values=[0,1,0x40000000,0x7fffffff,0x80000000,0x80000001,0xffffffff,0x12345678]
        cases=[(v,c & 0xffffffff) for v in values for c in counts]
        rng=random.Random(0x5a4)
        cases.extend((rng.getrandbits(32),rng.getrandbits(32)) for _ in range(64))
        code=['#include <stdint.h>\n#include <stdio.h>\n#include <string.h>\n'
              'typedef struct {uint32_t r[16],sr;} SH4CPU;\n']
        functions=[]
        for arithmetic,opcode in ((True,0x400c),(False,0x400d)):
            for n in range(16):
                for m in range(16):
                    name=f'shift_{int(arithmetic)}_{n}_{m}'
                    emitted=translator.recompile_instruction(opcode|(n<<8)|(m<<4),0x8c010000)[0]
                    code.append(f'void {name}(SH4CPU*c){{SH4CPU *cpu=c;{emitted}}}\n')
                    functions.append((name,n,m,arithmetic))
        code.append('typedef struct{void(*fn)(SH4CPU*);unsigned n,m,arithmetic;} Op;\nstatic const Op ops[]={\n')
        code.extend(f'{{{name},{n},{m},{int(arithmetic)}}},\n' for name,n,m,arithmetic in functions)
        code.append('};\ntypedef struct{uint32_t value,count,ad,ld,alias_ad,alias_ld;} Case;\nstatic const Case cases[]={\n')
        for v,c in cases:
            expected=[v,c,reference(v,c,True),reference(v,c,False),reference(c,c,True),reference(c,c,False)]
            code.append('{'+','.join(f'0x{x:08x}u' for x in expected)+'},\n')
        code.append('''};
int main(void){unsigned checks=0;
for(unsigned i=0;i<sizeof(ops)/sizeof(*ops);i++)for(unsigned j=0;j<sizeof(cases)/sizeof(*cases);j++){
 const Op *o=&ops[i];const Case *t=&cases[j];SH4CPU c={0};
 for(unsigned r=0;r<16;r++)c.r[r]=0x12345678u+r*0x01010101u;
 c.sr=0xa5a50001u;c.r[o->n]=t->value;c.r[o->m]=t->count;SH4CPU before=c;
 o->fn(&c);uint32_t want=o->n==o->m?(o->arithmetic?t->alias_ad:t->alias_ld):(o->arithmetic?t->ad:t->ld);
 if(c.r[o->n]!=want){fprintf(stderr,"shift mismatch op=%u n=%u m=%u count=%08X input=%08X got=%08X want=%08X\\n",i,o->n,o->m,t->count,before.r[o->n],c.r[o->n],want);return 1;}
 for(unsigned r=0;r<16;r++)if(r!=o->n && c.r[r]!=before.r[r])return 2;
 if(c.sr!=before.sr)return 3;checks++;
}printf("PASS %u shift cases\\n",checks);return 0;}
''')
        with tempfile.TemporaryDirectory(prefix='shift-counts-') as temporary:
            folder=Path(temporary);source=folder/'shift.c';source.write_text(''.join(code),encoding='utf-8')
            for optimization in ('-O0','-O2'):
                with self.subTest(optimization=optimization):
                    exe=folder/('shift'+optimization+'.exe')
                    built=subprocess.run([str(CLANG),'-std=c11',optimization,str(source),'-o',str(exe)],capture_output=True,text=True,timeout=60)
                    self.assertEqual(built.returncode,0,built.stdout+built.stderr)
                    ran=subprocess.run([str(exe)],capture_output=True,text=True,timeout=15)
                    self.assertEqual(ran.returncode,0,ran.stdout+ran.stderr)
                    self.assertIn('PASS 122880 shift cases',ran.stdout)

if __name__=='__main__':unittest.main(verbosity=2)
