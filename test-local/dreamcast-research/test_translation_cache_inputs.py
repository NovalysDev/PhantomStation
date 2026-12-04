"""Generated-source and installed-engine identities cover their real inputs."""
from pathlib import Path
import tempfile,unittest
from unittest.mock import patch
from test_pal_build import builder

INPUTS=('dcrecomp/tools/static_recompile.py','dcrecomp/tools/sh4_disasm.py',
        'build_pal_prototype.py','apprentissage.py','sofdec_cinema.py','grandia_cinema.py',
        'wince_boot.py','bootstrap_copies.py','replaced_boot.py','bootstrap_stack.py')

class TranslationCacheInputs(unittest.TestCase):
    def check_input(self,name):
        with tempfile.TemporaryDirectory(prefix='translator-cache-input-') as folder:
            lab=Path(folder)
            for entry in set(INPUTS)|set(getattr(builder,'TRANSLATOR_SOURCES',())):
                path=lab/entry;path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(b'synthetic input '+entry.encode())
            for part in ('dcrecomp/src','dcrecomp/include','pal-prototype'):
                (lab/part).mkdir(parents=True,exist_ok=True)
            with patch.object(builder,'LAB',lab),patch.object(builder,'PROTOTYPE',lab/'pal-prototype'):
                before=(builder.moteur_empreinte(),builder._translator_stamp())
                target=lab/name;target.write_bytes(target.read_bytes()+b'\nchanged\n')
                after=(builder.moteur_empreinte(),builder._translator_stamp())
                changed=tuple(a!=b for a,b in zip(before,after))
                self.assertEqual(changed,(True,True),'engine and translation cache must both change: '+name)
                self.assertEqual(after,(builder.moteur_empreinte(),builder._translator_stamp()))

    def test_disassembler_changes_invalidate_engine_and_translation_cache(self):
        self.check_input('dcrecomp/tools/sh4_disasm.py')

    def test_builder_changes_invalidate_engine_and_translation_cache(self):
        self.check_input('build_pal_prototype.py')

if __name__=='__main__':unittest.main(verbosity=2)
