"""Optional audio settings and GoldenEye routing, using synthetic data only."""
from pathlib import Path
import ast,hashlib,io,json,os,shutil,struct,subprocess,sys,tempfile,tomllib,types,unittest,uuid,wave,zipfile
from unittest.mock import patch
CANDIDATE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(CANDIDATE))
import phantom_startup_sound as audio

def wav(path,value=100):
    with wave.open(str(path),'wb') as sound:
        sound.setparams((1,2,22050,0,'NONE','not compressed'))
        sound.writeframes(struct.pack('<h',value)*200)
    return path

class AudioSettings(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.env=patch.dict(os.environ,{'LOCALAPPDATA':str(self.root/'local')});self.env.start();self.addCleanup(self.env.stop)
        self.assets=self.root/'assets';self.assets.mkdir()
        self.asset_patch=patch.object(audio,'ASSETS',self.assets);self.asset_patch.start();self.addCleanup(self.asset_patch.stop)
        for number,platform in enumerate(audio.PLATFORMS):wav(self.assets/audio.DEFAULT_SOUNDS[platform],number+100)
        self.personal=wav(self.root/'my-sound.wav')
    def silent(self,path):
        with wave.open(str(path),'rb') as sound:return not any(sound.readframes(sound.getnframes()))
    def test_original_sounds_are_enabled_without_choosing_personal_files(self):
        self.assertTrue(audio.enabled())
        for platform in audio.PLATFORMS:
            self.assertEqual(audio.sound_path(platform),self.assets/audio.DEFAULT_SOUNDS[platform])
            self.assertFalse(self.silent(audio.sound_path(platform)))
        self.assertFalse(audio._settings_path().exists())
    def test_explicit_disabled_choice_silences_every_console_and_can_restore_originals(self):
        audio.set_enabled(False)
        for platform in audio.PLATFORMS:self.assertTrue(self.silent(audio.sound_path(platform)))
        audio.set_enabled(True)
        for platform in audio.PLATFORMS:self.assertEqual(audio.sound_path(platform),audio.default_path(platform))
    def test_missing_original_safely_falls_back_to_silence(self):
        (self.assets/audio.DEFAULT_SOUNDS['DC']).unlink()
        self.assertTrue(self.silent(audio.sound_path('DC')))
    def test_cumulative_update_restores_all_default_sounds(self):
        update_assets=self.root/'outils'/'sons-demarrage';update_assets.mkdir(parents=True)
        for platform in audio.PLATFORMS:
            name=audio.DEFAULT_SOUNDS[platform]
            (self.assets/name).rename(update_assets/name)
            self.assertEqual(audio.sound_path(platform),update_assets/name)
            self.assertFalse(self.silent(audio.sound_path(platform)))
        selected=audio.set_file('PS2',self.personal)
        self.assertEqual(audio.sound_path('PS2'),selected)
        audio.set_enabled(False)
        for platform in audio.PLATFORMS:
            self.assertTrue(self.silent(audio.sound_path(platform)))

    def test_invalid_update_sound_falls_back_to_original(self):
        update_assets=self.root/'outils'/'sons-demarrage';update_assets.mkdir(parents=True)
        name=audio.DEFAULT_SOUNDS['PS1']
        (update_assets/name).write_bytes(b'invalid')
        self.assertEqual(audio.sound_path('PS1'),self.assets/name)

    def test_enable_disable_persist_without_touching_personal_original(self):
        before=self.personal.read_bytes()
        selected=audio.set_file('PS1',self.personal)
        self.assertTrue(audio.enabled());self.assertEqual(audio.sound_path('PS1').read_bytes(),before)
        self.assertNotEqual(selected,self.personal)
        audio.set_enabled(False);self.assertTrue(self.silent(audio.sound_path('PS1')))
        audio.set_enabled(True);self.assertFalse(self.silent(audio.sound_path('PS1')))
        self.assertEqual(self.personal.read_bytes(),before)
    def test_files_are_separate_for_each_console(self):
        for number,platform in enumerate(audio.PLATFORMS):
            audio.set_file(platform,wav(self.root/(platform+'.wav'),number+1))
        self.assertEqual(len({audio.sound_path(p) for p in audio.PLATFORMS}),6)
        for number,platform in enumerate(audio.PLATFORMS):
            with wave.open(str(audio.sound_path(platform)),'rb') as sound:
                self.assertEqual(struct.unpack('<h',sound.readframes(1))[0],number+1)
    def test_settings_preserve_existing_output_folder_and_other_keys(self):
        path=audio._settings_path();path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'dossier_jeux':'D:/My games','custom_setting':[1,2]}),encoding='utf-8')
        audio.set_file('DC',self.personal);audio.set_enabled(False)
        settings=json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(settings['dossier_jeux'],'D:/My games');self.assertEqual(settings['custom_setting'],[1,2])
    def test_invalid_audio_does_not_change_previous_choice(self):
        audio.set_file('PS2',self.personal);before=audio._settings_path().read_bytes()
        invalid=self.root/'invalid.wav';invalid.write_bytes(b'Not a WAV')
        with self.assertRaises((ValueError,EOFError,wave.Error)):audio.set_file('PS2',invalid)
        self.assertEqual(audio._settings_path().read_bytes(),before)
    def test_truncated_audio_is_rejected(self):
        truncated=self.root/'truncated.wav';truncated.write_bytes(self.personal.read_bytes()[:45])
        with self.assertRaises(ValueError):audio.set_file('PS2',truncated)
    def test_missing_personal_sound_restores_original_console_sound(self):
        selected=audio.set_file('N64',self.personal);selected.unlink()
        self.assertEqual(audio.sound_path('N64'),audio.default_path('N64'))
        self.assertFalse(self.silent(audio.sound_path('N64')))
    def test_disabled_sound_remains_silent_if_cache_was_modified(self):
        audio.set_enabled(False)
        selected=audio.sound_path('PS1');wav(selected,300)
        self.assertTrue(self.silent(audio.sound_path('PS1')))
    def test_preview_uses_matching_console_choice(self):
        selected=audio.set_file('PS2',self.personal)
        self.assertEqual(audio.preview_path(Path('assets/son-demarrage-ps2.wav')),selected)
        self.assertEqual(audio.preview_path(None),audio.default_path('PS1'))
    def test_unsupported_console_is_refused(self):
        with self.assertRaises(ValueError):audio.sound_path('PS3')

    def test_dreamcast_preview_selects_its_own_sound(self):
        audio.set_file('PS1',wav(self.root/'ps1.wav',101))
        audio.set_file('DC',wav(self.root/'dreamcast.wav',202))
        self.assertEqual(audio.preview_path(Path('assets/son-demarrage-dreamcast.wav')),audio.sound_path('DC'))

class CompatibleLauncherAudioSnapshot(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.env=patch.dict(os.environ,{'LOCALAPPDATA':str(self.root/'local')})
        self.env.start();self.addCleanup(self.env.stop)
        self.package=self.root/'synthetic.exe';self.package.write_bytes(b'MZ'+b'\0'*62)
        with zipfile.ZipFile(self.package,'a') as archive:
            archive.writestr('game.toml','[game]\nplatform="DC"\nprofile="generic_experimental"\n')
        self.personal=wav(self.root/'personal.wav',1234)
        self.platform='PS1';self.change_after_hash=False;self.changed=False;self.builds=[]
        tree=ast.parse((CANDIDATE/'phantom_ps2.py').read_text(encoding='utf-8-sig'))
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='compatible_game_launcher')
        self.values=dict(Path=Path,os=os,tempfile=tempfile,zipfile=zipfile,tomllib=tomllib,shutil=shutil,uuid=uuid,wave=wave,
            BASE=CANDIDATE,startup_audio=audio,build_stub=self.fake_build,
            _extract_windows_icon=lambda source,target:target.write_bytes(b'synthetic icon'),
            subprocess=types.SimpleNamespace(run=self.fake_resource,CREATE_NO_WINDOW=0),
            hashlib=types.SimpleNamespace(sha256=hashlib.sha256,file_digest=self.digest))
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'actual-compatible-launcher','exec'),self.values)
        modules={
            'bibliotheque':types.SimpleNamespace(game_info=lambda *args,**kwargs:{'platform':self.platform}),
            'emballer':types.SimpleNamespace(_build_stub=self.fake_build),
            'phantom_nintendo':types.SimpleNamespace(build_nintendo_stub=self.fake_build),
            'phantom_dreamcast':types.SimpleNamespace(build_stub=self.fake_build)}
        self.modules=patch.dict(sys.modules,modules);self.modules.start();self.addCleanup(self.modules.stop)

    def fake_resource(self,command,*,env,**kwargs):
        Path(env['PHANTOM_ART_OUT']).write_bytes(b'synthetic artwork')
        return types.SimpleNamespace(returncode=0)

    def fake_build(self,*args,startup_sound=None,**kwargs):
        target=args[2] if args[0] in ('NES','SNES','N64') else args[1]
        selected=Path(startup_sound) if startup_sound is not None else audio.sound_path(self.platform)
        data=selected.read_bytes();self.builds.append(data);Path(target).write_bytes(data)

    def digest(self,stream,algorithm):
        result=hashlib.file_digest(stream,algorithm)
        if self.change_after_hash and not self.changed and Path(stream.name).suffix.lower()=='.wav':
            self.changed=True
            audio.set_file(self.platform,self.personal)
        return result

    def test_silent_cached_launcher_stays_silent_when_preferences_change_after_hash(self):
        for platform in ('PS1','PS2','NES','SNES','N64','DC'):
            with self.subTest(platform=platform):
                self.platform=platform;audio.set_enabled(False)
                self.change_after_hash=True;self.changed=False;self.builds=[]
                first=self.values['compatible_game_launcher'](self.package)
                self.assertTrue(self.changed)
                audio.set_enabled(False)
                second=self.values['compatible_game_launcher'](self.package)
                self.assertEqual(first,second)
                self.assertEqual(len(self.builds),1)
                with wave.open(io.BytesIO(second.read_bytes())) as sound:
                    self.assertFalse(any(sound.readframes(sound.getnframes())),
                        'Disabled audio must not reuse a cache entry built with an audible resource')

    def test_invalid_audio_snapshot_is_refused_before_build_or_cache_publication(self):
        bad=self.root/'truncated.wav';bad.write_bytes(b'RIFF truncated data')
        with patch.object(audio,'sound_path',return_value=bad):
            with self.assertRaises((ValueError,EOFError,wave.Error)):
                self.values['compatible_game_launcher'](self.package)
        self.assertEqual(self.builds,[])
        self.assertFalse(list((self.root/'local').rglob('ps1-*.exe')))

class RuntimeSplashAudio(unittest.TestCase):
    def test_existing_runtime_receives_checkbox_choice(self):
        tree=ast.parse((CANDIDATE/'lanceur.py').read_text(encoding='utf-8-sig'))
        function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='launch_game')
        calls=[]
        values=dict(Path=Path,os=os,BASE=CANDIDATE,tomllib=tomllib,startup_audio=audio,
            subprocess=types.SimpleNamespace(Popen=lambda *args,**kwargs:calls.append(kwargs)),
            messagebox=types.SimpleNamespace(showerror=lambda *args,**kwargs:self.fail(str(args))))
        exec(compile(ast.Module(body=[function],type_ignores=[]),'actual-runtime-launch','exec'),values)
        for enabled,flag in ((False,'0'),(True,'1')):
            with self.subTest(enabled=enabled), patch.object(audio,'enabled',return_value=enabled):
                values['launch_game'](CANDIDATE/'work/nonexistent-game.exe',None)
                self.assertEqual(calls[-1]['env']['PHANTOM_STARTUP_SOUND_ENABLED'],flag)
                self.assertEqual(calls[-1]['env']['PHANTOM_SPLASH_EXE'],str(CANDIDATE/'unique_stub.exe'))

    def test_shared_splash_mutes_on_explicit_flag_but_direct_exe_keeps_sound(self):
        compiler=Path(os.environ.get('WINDIR',r'C:\Windows'))/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        if not compiler.is_file():self.skipTest('Windows .NET compiler required')
        source=(CANDIDATE/'unique_launcher.cs').read_text(encoding='utf-8-sig')
        start=source.index('static bool StartupSoundEnabled() {')
        end=source.index('\n    }',start)+6
        method=source[start:end]
        # Execute the real C# decision without opening a form or playing audio.
        body='using System; class Probe {\n'+method+'''\nstatic int Main() {
            Environment.SetEnvironmentVariable("PHANTOM_STARTUP_SOUND_ENABLED", null);
            if (!StartupSoundEnabled()) return 1;
            Environment.SetEnvironmentVariable("PHANTOM_STARTUP_SOUND_ENABLED", "0");
            if (StartupSoundEnabled()) return 2;
            Environment.SetEnvironmentVariable("PHANTOM_STARTUP_SOUND_ENABLED", "1");
            if (!StartupSoundEnabled()) return 3;
            return 0;
        }}'''
        with tempfile.TemporaryDirectory(prefix='phantom-splash-audio-') as folder:
            folder=Path(folder);file=folder/'audio.cs';exe=folder/'audio.exe'
            file.write_text(body,encoding='utf-8')
            result=subprocess.run([str(compiler),'/nologo','/target:exe','/out:'+str(exe),str(file)],
                capture_output=True,text=True,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=10,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

class GoldenEyeRouting(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.rom=self.root/'synthetic.z64';self.rom.write_bytes(b'Synthetic route marker, not a game image')
        tree=ast.parse((CANDIDATE/'phantom_nintendo.py').read_text(encoding='utf-8'))
        fn=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='build')
        self.values={'Path':Path,'N64_EXTENSIONS':{'.z64','.v64','.n64'},'GOLDENEYE_PAL_SHA1':'invented',
            'N64_ENGINE':self.root/'engine','read_n64_rom':lambda path:types.SimpleNamespace(sha1='invented'),
            'build_generic_n64':lambda *args,**kwargs:('generic',kwargs['players']),
            'build_goldeneye_pal':lambda *args,**kwargs:('dedicated',4)}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'synthetic-route','exec'),self.values)
    def test_missing_prebuilt_port_uses_existing_generic_engine(self):
        for players in (1,2,3,4):
            self.assertEqual(self.values['build']('N64',self.rom,'Synthetic',self.root,players=players),('generic',players))
    def test_optional_user_built_port_retains_dedicated_route(self):
        runtime=self.root/'engine/runtime/ge007.pal.x86_64.exe';runtime.parent.mkdir(parents=True)
        runtime.write_bytes(b'Non executable marker used only by is_file')
        self.assertEqual(self.values['build']('N64',self.rom,'Synthetic',self.root,players=4),('dedicated',4))
    def test_existing_dedicated_player_constraint_is_retained(self):
        runtime=self.root/'engine/runtime/ge007.pal.x86_64.exe';runtime.parent.mkdir(parents=True)
        runtime.write_bytes(b'Non executable marker')
        with self.assertRaises(ValueError):self.values['build']('N64',self.rom,'Synthetic',self.root,players=1)


if __name__=='__main__':unittest.main(verbosity=2)
