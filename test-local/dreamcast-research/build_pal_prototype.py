"""Translate a Dreamcast CHD using a verified or experimental native profile.

Experimental profiles can build without being playable. Inputs are read-only;
generated code and executables contain game-derived material.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
TOOLS = ROOT / 'toolchain/bin'
PROTOTYPE = LAB / 'pal-prototype'
PROFILE_SHA1 = '2756d6c828b5a3848189cd84cac62bc9cb0a94b7'
HOUSE_BOOT_SHA1 = '339382bcdb9aa9db5484e0e963b0f086bda839b6'
GRANDIA_BOOT_SHA1 = '0cb24122c167a4f199a8aa4408dad4eeb604a0f3'
GRANDIA_OVERLAYS = ((50986, 2, 0x8c300000, '744be314fd309e8845c5ecea6049122926a670d3'),
                    (51251, 30, 0x8c380000, '988329f46c0a2293282896c2b6e572729c655288'))
HOUSE_OVERLAYS = ((254523, 26, 'c68485b4db060da428a780e796d4d747f61ff436'),
                  (254270, 253, '2b6ced4dfa776550b922441ea10f89480bb71f1b'))
LIBCHDR = LAB / 'libchdr-build/libchdr.dll'
SDL_DLL = ROOT / 'n64-engine/generique/SDL2/bin/SDL2.dll'
sys.path.insert(0,str(ROOT/'outils')); sys.path.insert(0,str(LAB))
from dreamcast_probe import ChdError, DreamcastChd, LibChdr, identify_with_boot, read_extent


def select_profile(info: dict, boot: bytes) -> str:
    digest=hashlib.sha1(boot).hexdigest()
    if digest != info.get('boot_sha1'):
        raise ValueError('La vérification du programme du disque a échoué.')
    # Crazy Taxi goes through the learning compiler since 04/11/2026: it plays
    # at least as well as the hand-written profile (crazy_taxi_pal, main.c),
    # textures included, which only PHANTOM_DC_RESEARCH_CRAZY_TAXI=1 still selects.
    if digest == PROFILE_SHA1 and os.getenv('PHANTOM_DC_RESEARCH_CRAZY_TAXI') == '1': return 'crazy_taxi_pal'
    # House of the Dead 2 too since 05/11/2026: learned, it plays past the
    # opening into the game, where its hand-written profile stopped at the car.
    # These old assemblers do not merge the emitted identities of their
    # overlays. Refuse the explicit research route before building rather than
    # treating those native functions as unchecked non-code stubs.
    for expected,flag in ((HOUSE_BOOT_SHA1,'PHANTOM_DC_RESEARCH_HOUSE'),
                          (GRANDIA_BOOT_SHA1,'PHANTOM_DC_RESEARCH_GRANDIA')):
        if digest == expected and os.getenv(flag) == '1':
            raise ValueError('Ce profil de recherche avec programmes préassemblés n’est pas encore '
                             'compatible avec le moteur actuel. Désactive '+flag+
                             ' pour utiliser l’apprentissage automatique.')
    return 'generic_experimental'


def pointer_entries(payloads, start, end):
    """Find possible SH-4 code pointers in the programs belonging to a disc."""
    entries=set()
    for data in payloads:
        for i in range(0, len(data)-3, 2):
            addr=int.from_bytes(data[i:i+4], 'little') & 0x1fffffff
            if start <= addr < end and not addr & 1:
                entries.add(addr | 0x80000000)
    return entries


def save_entries(path, entries):
    path.write_text(''.join(f'0x{entry:08X}\n' for entry in sorted(entries)), encoding='ascii')


class _Descendance:
    """Job Windows qui contient une commande et tout ce qu'elle lance (cmake ->
    ninja -> clang). Le 26/11/2026, un délai dépassé n'arrêtait que cmake : un
    clang orphelin gardait la sortie ouverte et la compilation attendait sans
    fin (4 h sur Dino Crisis). arreter() termine toute la descendance."""
    def __init__(self, process):
        self.job = None
        if os.name != 'nt':
            return
        import ctypes
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.k.CreateJobObjectW.restype = ctypes.c_void_p
        self.k.CreateJobObjectW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p)
        self.k.AssignProcessToJobObject.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        self.k.TerminateJobObject.argtypes = (ctypes.c_void_p, ctypes.c_uint)
        self.k.CloseHandle.argtypes = (ctypes.c_void_p,)
        job = self.k.CreateJobObjectW(None, None)
        if job and self.k.AssignProcessToJobObject(job, int(process._handle)):
            self.job = job
        elif job:
            self.k.CloseHandle(job)
        self.process = process

    def arreter(self):
        if self.job:
            self.k.TerminateJobObject(self.job, 1)
        else:
            try: self.process.kill()
            except OSError: pass

    def fermer(self):
        if self.job:
            self.k.CloseHandle(self.job); self.job = None


def run_command(cmd, *, env, timeout=900, on_line=None):
    process=subprocess.Popen([str(x) for x in cmd],env=env,stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    famille=_Descendance(process)
    expired=threading.Event()
    def stop():
        expired.set()
        famille.arreter()
    timer=threading.Timer(timeout,stop); timer.daemon=True; timer.start()
    lines=[]
    try:
        for line in process.stdout:
            lines.append(line)
            if len(lines)>200: del lines[0]
            if on_line is not None: on_line(line.rstrip())
        status=process.wait()
    finally:
        timer.cancel();process.stdout.close();famille.fermer()
    if expired.is_set(): raise RuntimeError('Délai dépassé : '+str(cmd[0]))
    if status: raise RuntimeError('Commande échouée : '+str(cmd[0])+'\n'+''.join(lines)[-6000:])
    return ''.join(lines)


LEARNING_ROUNDS = 5
# Un essai qui trouve encore du code en appelle un autre au-delà des essais
# prévus, tant que l'apprentissage dure moins de LEARNING_EXTRA_SECONDS. Un jeu
# Windows CE découvre les services de son système un par un : chaque essai
# s'arrête au premier qui manque (Sega Rally 2, 2 décembre 2026 : 5 essais, 5
# services, apprentissage arrêté alors que chaque essai, compilation comprise,
# ne prenait que 40 s).
LEARNING_MAX_ROUNDS = 40
LEARNING_EXTRA_SECONDS = 20 * 60


def compile_jobs() -> int:
    """Compilations C en parallèle : le réglage « Cœurs du processeur » de
    Paramètres (coeurs.py, automatique par défaut, jamais tous les cœurs).
    PHANTOM_DC_JOBS le change pour un essai."""
    try:
        if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
        import coeurs
        return coeurs.nombre()
    except Exception:
        try: wanted = int(os.getenv('PHANTOM_DC_JOBS', '0'))
        except ValueError: wanted = 0
        return wanted if wanted > 0 else max(1, (os.cpu_count() or 4) * 3 // 4)


def learning_rounds() -> int:
    """How many times the game is run to teach the compiler, at least once.

    Every disc is learned, with or without a hand-written profile: a build
    that runs the game zero times only translates what was already known,
    which is exactly the case that left a new disc half translated.
    """
    try: wanted = int(os.getenv('PHANTOM_DC_LEARN_ROUNDS', LEARNING_ROUNDS))
    except ValueError: wanted = LEARNING_ROUNDS
    return max(1, wanted)


TRANSLATOR_SOURCES = (
    'dcrecomp/tools/static_recompile.py', 'dcrecomp/tools/sh4_disasm.py',
    'dcrecomp/tools/emission_identity.py',
    'build_pal_prototype.py', 'wince_boot.py', 'bootstrap_copies.py',
    'replaced_boot.py', 'bootstrap_stack.py',
)


def moteur_empreinte() -> str:
    """Empreinte du moteur Dreamcast et du traducteur. Un jeu construit avec une
    autre empreinte n'a pas les dernières corrections du compilateur : il est
    remis à jour par une version d'essai (phantom_dc_autolearn.prepare)."""
    h = hashlib.sha256()
    fichiers = sorted(p for racine in (LAB / 'dcrecomp/src', LAB / 'dcrecomp/include', PROTOTYPE)
                      for p in racine.rglob('*')
                      if p.is_file() and (p.suffix in ('.c', '.h') or p.name == 'CMakeLists.txt'))
    fichiers += [LAB / name for name in TRANSLATOR_SOURCES]
    fichiers += [LAB / 'apprentissage.py', LAB / 'wince_loaded_modules.py',
                 LAB / 'sofdec_cinema.py', LAB / 'grandia_cinema.py']
    for p in fichiers:
        h.update(p.relative_to(LAB).as_posix().encode('utf-8') + b'\0')
        h.update(p.read_bytes().replace(b'\r\n', b'\n'))
    return h.hexdigest()


def reprendre_apprentissage_des_jeux(learned, boot_sha1: str, log=print) -> int:
    """Reprend l'apprentissage rangé dans les jeux déjà compilés de ce disque
    (bibliothèque PhantomStation). Il voyage ainsi avec les jeux : sur un
    nouveau PC, une recompilation repart de ce qui avait été appris."""
    try:
        sys.path.insert(0, str(ROOT))
        from bibliotheque import registered_games
        import apprentissage as learn
        jeux = list(registered_games())
    except Exception:
        return 0
    total = 0
    for chemin in jeux:
        try: total += learn.fusionner_paquet(learned, Path(chemin), boot_sha1)
        except Exception: continue
    if total:
        log(f'{total} entrée(s) apprise(s) reprise(s) depuis les jeux déjà compilés de ce disque.')
    return total


def archive_siblings(learned, image: Path, log=print) -> int:
    """Ajoute à learned ce que le disque permet de trouver sans jouer :
    les programmes rangés dans la même archive AFS qu'un programme déjà appris
    (apprentissage.programmes_voisins), puis les fonctions qu'un programme
    désigne dans un autre (apprentissage.pointeurs_entre_programmes). Un
    disque illisible ici n'empêche jamais la compilation."""
    added=0
    try:
        with DreamcastChd(Path(image),LibChdr(LIBCHDR.resolve(strict=True))) as disc:
            added=learned.add_archive_siblings(disc)
    except (ChdError,OSError,ValueError) as exc:
        log('Archives du disque non examinées : '+str(exc))
    if added:
        log(f'{added} programme(s) rangé(s) sur le disque avec un programme déjà appris '
            '(boss, niveaux…) : traduits aussi.')
    cross=learned.add_cross_pointers()
    if cross:
        log(f'{cross} fonction(s) appelée(s) d’un programme à l’autre (du boss vers le jeu…) : traduites aussi.')
    return added+cross


def build_learned(image: Path, boot: bytes, boot_path: Path, info: dict, work: Path, env: dict, log,
                  runtime_boot_path: Path | None = None) -> Path:
    """Build a disc with no hand-written profile, learning what it loads."""
    import apprentissage as learn
    from bootstrap_stack import needs_stack_below_fill
    profile_flags = 29 | (32 if needs_stack_below_fill(boot) else 0)
    irq=learn.find_katana_irq(boot)
    log('Routine d’interruption Sega reconnue sur le disque.' if irq else
        'Routine d’interruption Sega absente : le moteur utilisera celle que le jeu installe.')
    learned=learn.Learned(learn.cache_root(info['boot_sha1']))
    played=learned.merge_sessions(0x8c010000+len(boot),boot_code=boot)
    if played: log(f'{played} point(s) d’entrée découvert(s) pendant tes parties.')
    repris=reprendre_apprentissage_des_jeux(learned,info['boot_sha1'],log)
    from bootstrap_copies import seed_copied_boot
    copies = seed_copied_boot(learned, boot)
    if copies:
        log(f'{copies} entrée(s) de démarrage recopiée(s) en mémoire basse : traduction aux adresses réelles.')
    if archive_siblings(learned,image,log) or repris or copies: learned.save()
    if learned.blocks or learned.main:
        log(f'Reprise de ce qui a été appris sur ce disque : {len(learned.blocks)} bloc(s) de code, '
            f'{len(learned.main)} entrée(s) du programme principal.')
    boot_end=0x8c010000+len(boot)
    game=work/'game'; build_dir=work/'build'; main_cache=work/'principal'
    # --stable-files : entre deux essais, seuls les fichiers C changés sont recompilés.
    options=list(LEARNING_OPTIONS)
    def recompile(binary, src, inc, base, entries, *, runtime_pc_literals=False, setjmp_externes='', jobs=1):
        # jobs : seulement pour le programme principal ; les blocs se traduisent déjà plusieurs à la fois.
        run_command([sys.executable,LAB/'dcrecomp/tools/static_recompile.py',binary,src,inc,
                     '--base',hex(base),'--entries',entries,*options,'--jobs',jobs,
                     *(['--setjmp-externes',setjmp_externes] if setjmp_externes else []),
                     *(['--runtime-pc-literals'] if runtime_pc_literals else [])],env=env)
    configured=False
    exe=build_dir/'pal_probe.exe'
    # A kept work folder must not reuse code from an older translator.
    translator=hashlib.sha1((_translator_stamp()+hashlib.sha1(boot).hexdigest()).encode()).hexdigest()
    rounds=learning_rounds()
    rythme=0   # rythme des touches de l'essai (apprentissage.RYTHMES_TOUCHES)
    # Image ROM Windows CE : les fonctions de ses modules (coredll, filesys,
    # gwes, DLL du jeu...) se lisent dans sa table, sans attendre les essais.
    from wince_boot import module_entries
    modules=module_entries(boot,learn._function_start(boot))
    if modules: log(f'Windows CE : {len(modules)} fonction(s) des modules de l’image trouvée(s) d’avance.')
    # Celles que rien ne désigne dans le programme : sans attendre qu'un essai les atteigne.
    sans_appel=learn.fonctions_apres_fin(boot)
    started=time.monotonic(); limit=rounds
    for attempt in range(max(rounds,LEARNING_MAX_ROUNDS)+1):
        import sofdec_cinema
        # Les appels déjà écrits dans le code connu n'attendent pas d'être joués.
        suivis=learned.add_known_calls(boot)
        if suivis:
            learned.save()
            log(f'{suivis} fonction(s) appelée(s) d’un programme à l’autre, ajoutée(s) d’avance.')
        entries=sorted(learned.main|({irq} if irq else set())|learn.block_pointers(learned.blocks,boot)
                       |learn.code_constants(boot)|sofdec_cinema.entrees(boot)|modules|sans_appel)
        entries_text=''.join(f'0x{e:08X}\n' for e in entries)
        setjmps=learn.setjmp_entre_blocs(learned.blocks,boot)
        main_setjmps=','.join(f'{x:08X}' for x in setjmps.get('',()))
        main_dir=main_cache/hashlib.sha1((translator+entries_text+main_setjmps).encode()).hexdigest()[:12]
        if not main_dir.exists():
            log('Traduction du programme SH-4 en code natif…')
            partial=main_dir.with_name(main_dir.name+'.part')
            if partial.exists(): shutil.rmtree(partial)
            partial.mkdir(parents=True)
            (partial/'entrees.txt').write_text(entries_text,encoding='ascii')
            recompile(boot_path,partial/'src/game',partial/'include/game',0x8c010000,partial/'entrees.txt',
                      setjmp_externes=main_setjmps,jobs=compile_jobs())
            for old in main_cache.iterdir():
                if old.is_dir() and old != partial: shutil.rmtree(old)
            partial.rename(main_dir)
        stage=work/'etape'
        if stage.exists(): shutil.rmtree(stage)
        shutil.copytree(main_dir/'src',stage/'src'); shutil.copytree(main_dir/'include',stage/'include')
        table=[]
        if learned.blocks: log(f'Traduction de {len(learned.blocks)} bloc(s) de code chargé(s) par le jeu…')
        table+=learn.translate_blocks(learned.blocks,work,recompile,stage,translator,setjmps,compile_jobs())
        if info['boot_sha1'] == GRANDIA_BOOT_SHA1:
            import grandia_cinema
            if grandia_cinema.apply(stage, info['boot_sha1']):
                log('Grandia II : passage des vidéos avec Start activé.')
        # Tout jeu qui utilise Sofdec : Start passe les films.
        sofdec_cinema.apply(stage,boot,log)
        # 1 TA buffer, 4 threads, 8 accurate P4, 16 interrupts through the
        # game's own vector (what it hangs off it only runs that way).
        from replaced_boot import write_boot_signatures
        write_boot_signatures(stage, boot)
        learn.write_learned_table(stage,table,learned.blocks); learn.patch_dispatch(stage); learn.write_profile(stage,irq,profile_flags)
        (stage/'tools').mkdir()
        shutil.copy2(LAB/'dcrecomp/tools/generate_stubs.py',stage/'tools/generate_stubs.py')
        run_command([sys.executable,stage/'tools/generate_stubs.py'],env=env)
        learn.dynamic_stubs(stage)
        learn.sync_tree(stage,game)
        if not configured:
            run_command([TOOLS/'cmake.exe','-S',PROTOTYPE,'-B',build_dir,'-G','Ninja',
                         '-DCMAKE_BUILD_TYPE=Debug','-DCMAKE_C_COMPILER='+str(TOOLS/'clang.exe'),
                         '-DCMAKE_MAKE_PROGRAM='+str(TOOLS/'ninja.exe'),
                         '-DPAL_GENERATED_DIR='+str(game),'-DPHANTOM_DC_GENERIC_TEST=ON'],env=env)
            configured=True
        log('Compilation du moteur Windows…')
        run_command([TOOLS/'cmake.exe','--build',build_dir,'--target','pal_probe','--parallel',str(compile_jobs())],
                    env=env,timeout=5400,on_line=log)
        if attempt == limit: break
        for dll in (LIBCHDR,SDL_DLL): shutil.copy2(dll,build_dir/dll.name)
        log(f'Apprentissage : essai {attempt+1} du jeu en arrière-plan (environ 1 min 30)…')
        run_dir=work/f'essai-{attempt+1}'
        learn.learning_run(exe,runtime_boot_path or boot_path,image,run_dir,rythme=rythme)
        new=learned.merge_run(run_dir,boot_end,boot_code=boot)
        if new: new+=archive_siblings(learned,image,log)
        learned.save()
        if not new:
            # Un autre rythme de touches passe par d'autres menus : on
            # l'essaie une fois avant de conclure.
            if rythme+1 < len(learn.RYTHMES_TOUCHES):
                rythme+=1
                log('Rien de nouveau à ce rythme de touches : essai suivant plus lent, pour laisser les menus se charger.')
                # Cet essai-là a toujours lieu, même s'il dépasse les essais prévus.
                if attempt+1 == limit and limit < max(rounds,LEARNING_MAX_ROUNDS): limit+=1
                continue
            log('Aucun nouveau code découvert : apprentissage terminé.'); break
        log(f'{new} nouveau(x) point(s) d’entrée découvert(s) ; nouvelle traduction.')
        if attempt+1 == limit and limit < LEARNING_MAX_ROUNDS \
                and time.monotonic()-started < LEARNING_EXTRA_SECONDS:
            limit+=1
            if limit == rounds+1: log('Le jeu révèle encore du code : essais supplémentaires, tant qu’il en trouve.')
    return exe


# --continue-past-end : la fin d'un bloc appris est celle de sa capture, pas
# celle du code ; sa dernière fonction continue par le répartiteur.
LEARNING_OPTIONS = ['--irq-on-sr','--runtime-literals','--sp-loads','--setjmp-sites','--relocatable','--stable-files',
                    '--guarded-native-calls','--continue-past-end']


def _translator_stamp() -> str:
    """Identify the translator so a kept work folder never reuses old code."""
    digest=hashlib.sha1()
    for name in TRANSLATOR_SOURCES:
        digest.update(name.encode()+b'\0')
        digest.update((LAB/name).read_bytes().replace(b'\r\n',b'\n'))
    digest.update(' '.join(LEARNING_OPTIONS).encode())
    return digest.hexdigest()


def wire_learned(learned, work, game, env, boot, log):
    """Translate what this disc taught us and hook it into a hand-written profile.

    A profile build translates the boot program and the programmes it knows the
    disc loads. Everything the game reached afterwards - during your own games,
    recorded by the launcher, or during the compiler's own trial runs - is
    translated here and reached through the dispatcher exactly as in a build
    with no hand-written profile, so no disc is left out of the learning.
    """
    import apprentissage as learn
    played = learned.merge_sessions(0x8c010000 + len(boot),boot_code=boot)
    if played:
        log(f'{played} point(s) d’entrée découvert(s) pendant tes parties.')
    if learned.blocks or learned.main:
        log(f'Reprise de ce qui a été appris sur ce disque : {len(learned.blocks)} bloc(s) de code, '
            f'{len(learned.main)} entrée(s) du programme principal.')
    translator = _translator_stamp()
    def recompile(binary, src, inc, base, entries, *, runtime_pc_literals=False, setjmp_externes=''):
        run_command([sys.executable, LAB/'dcrecomp/tools/static_recompile.py', str(binary), str(src), str(inc),
                     '--base', hex(base), '--entries', str(entries), *LEARNING_OPTIONS,
                     *(['--setjmp-externes', setjmp_externes] if setjmp_externes else []),
                     *(['--runtime-pc-literals'] if runtime_pc_literals else [])], env=env)
    table = []
    if learned.blocks:
        log(f'Traduction de {len(learned.blocks)} bloc(s) de code chargé(s) par le jeu…')
    table += learn.translate_blocks(learned.blocks, work, recompile, game, translator,
                                    learn.setjmp_entre_blocs(learned.blocks, boot), compile_jobs())
    if hashlib.sha1(boot).hexdigest() == GRANDIA_BOOT_SHA1:
        import grandia_cinema
        if grandia_cinema.apply(game, GRANDIA_BOOT_SHA1):
            log('Grandia II : passage des vidéos avec Start activé.')
    import sofdec_cinema
    sofdec_cinema.apply(game, boot, log)
    from replaced_boot import write_boot_signatures
    write_boot_signatures(game, boot)
    learn.write_learned_table(game, table, learned.blocks)
    learn.patch_dispatch(game)
    learn.dynamic_stubs(game)
    return len(table)


def _build_profile(boot,boot_path,work,game,source,headers,env,log,generic,house,grandia,overlays,learned=None):
    """Build a disc whose profile was written by hand (Crazy Taxi, House)."""
    recompile=[sys.executable,LAB/'dcrecomp/tools/static_recompile.py',boot_path,source,headers,'--guarded-native-calls']
    if house:
        files=[boot]+overlays
        main_entries=pointer_entries(files,0x0c010000,0x0c010000+len(boot))
        main_entries.update((0x8c01e310,0x8c0c41fc,0x8c01f8a8,0x8c02a850,0x8c0bbb90,0x8c0afaa4,0x8c0ad252))
        entries_path=work/'main-entries.txt'; save_entries(entries_path,main_entries)
        recompile.extend(['--entries',entries_path])
    elif grandia:
        main_entries_path=work/'main-entries.txt'
        save_entries(main_entries_path,{0x8c0f8ef0,0x8c0358f4,0x8c024fc6})
        recompile.extend(['--entries',main_entries_path])
    elif not generic: recompile.extend(['--entries',LAB/'europe-entries.txt'])
    run_command(recompile,env=env)
    if house:
        log('Traduction des programmes chargés depuis le disque…')
        overlay_entries=pointer_entries(files,0x0c42e800,0x0c42e800+len(overlays[1]))
        overlay_entries_path=work/'overlay-entries.txt'; save_entries(overlay_entries_path,overlay_entries)
        for i, data in enumerate(overlays,1):
            overlay_bin=work/f'overlay{i}.bin'; overlay_bin.write_bytes(data)
            overlay_dir=work/f'overlay{i}'
            cmd=[sys.executable,LAB/'dcrecomp/tools/static_recompile.py',overlay_bin,
                 overlay_dir/'src/game',overlay_dir/'include/game','--base','0x8c42e800','--guarded-native-calls']
            if i == 2: cmd.extend(['--entries',overlay_entries_path])
            run_command(cmd,env=env)
        profile_env=env.copy(); profile_env['PHANTOM_HOUSE_PROFILE_ROOT']=str(work)
        run_command([sys.executable,PROTOTYPE/'assemble_house_profile.py'],env=profile_env)
    if grandia:
        log('Traduction des programmes chargés depuis le disque…')
        files=[boot]+overlays
        for i, (data, (_, _, base, _)) in enumerate(zip(overlays, GRANDIA_OVERLAYS), 1):
            overlay_bin=work/f'overlay{i}.bin'; overlay_bin.write_bytes(data)
            overlay_dir=work/f'overlay{i}'
            entries=pointer_entries(files,base & 0x1fffffff,(base & 0x1fffffff)+len(data))
            entries_path=work/f'overlay{i}-entries.txt'; save_entries(entries_path,entries)
            run_command([sys.executable,LAB/'dcrecomp/tools/static_recompile.py',overlay_bin,
                         overlay_dir/'src/game',overlay_dir/'include/game',
                         '--base',hex(base),'--entries',entries_path,'--guarded-native-calls'],env=env)
        profile_env=env.copy(); profile_env['PHANTOM_DISC_PROFILE_ROOT']=str(work)
        run_command([sys.executable,PROTOTYPE/'assemble_disjoint_overlays.py'],env=profile_env)
    if not generic:
        hooks_path=PROTOTYPE/'apply_fiber_hooks.py'
        spec=importlib.util.spec_from_file_location('phantom_dc_hooks',hooks_path)
        hooks=importlib.util.module_from_spec(spec);spec.loader.exec_module(hooks)
        hooks.apply_hooks(source)
        texture_spec=importlib.util.spec_from_file_location('phantom_dc_texture_hooks',PROTOTYPE/'apply_texture_hooks.py')
        texture_hooks=importlib.util.module_from_spec(texture_spec);texture_spec.loader.exec_module(texture_hooks)
        texture_hooks.apply_hooks(source)
    if generic:
        import apprentissage as learn
        learn.write_profile(game,None,0)
        learn.write_learned_table(game,[])
    tools_dir=game/'tools'; tools_dir.mkdir()
    shutil.copy2(LAB/'dcrecomp/tools/generate_stubs.py',tools_dir/'generate_stubs.py')
    run_command([sys.executable,tools_dir/'generate_stubs.py'],env=env)
    # Même apprentissage que pour un jeu sans profil écrit à la main : ce que
    # le disque nous a appris est traduit et branché avant de compiler.
    if learned is not None: wire_learned(learned,work,game,env,boot,log)
    build_dir=work/'build'
    log('Compilation du moteur de test Windows…')
    run_command([TOOLS/'cmake.exe','-S',PROTOTYPE,'-B',build_dir,'-G','Ninja',
                 '-DCMAKE_BUILD_TYPE=Debug','-DCMAKE_C_COMPILER='+str(TOOLS/'clang.exe'),
                 '-DCMAKE_MAKE_PROGRAM='+str(TOOLS/'ninja.exe'),
                 '-DPAL_GENERATED_DIR='+str(game),'-DPHANTOM_DC_GENERIC_TEST='+('ON' if generic else 'OFF')],env=env)
    run_command([TOOLS/'cmake.exe','--build',build_dir,'--target','pal_probe','--parallel',str(compile_jobs())],env=env,on_line=log)
    exe=build_dir/'pal_probe.exe'
    return exe


def build(image: Path, destination: Path, log=print) -> Path:
    image=image.resolve(strict=True)
    destination=destination.absolute()
    if image.suffix.lower() != '.chd':
        raise ValueError('Sélectionne un CHD Dreamcast.')
    if destination.exists():
        raise FileExistsError('Le dossier de destination existe déjà ; choisis un nouveau dossier.')
    if not destination.parent.is_dir():
        raise FileNotFoundError('Le dossier parent de destination est introuvable.')
    with DreamcastChd(image,LibChdr(LIBCHDR.resolve(strict=True))) as disc:
        info,boot=identify_with_boot(disc)
        profile=select_profile(info,boot)
        overlays=[]
        if profile == 'house_pal_experimental':
            for fad, count, checksum in HOUSE_OVERLAYS:
                data=read_extent(disc,fad-150,count*2048,600000)
                if hashlib.sha1(data).hexdigest() != checksum:
                    overlays=[]; profile='generic_experimental'; break
                overlays.append(data)
        elif profile == 'grandia_pal_experimental':
            for fad, count, base, checksum in GRANDIA_OVERLAYS:
                data=read_extent(disc,fad-150,count*2048,600000)
                if hashlib.sha1(data).hexdigest() != checksum:
                    overlays=[]; profile='generic_experimental'; break
                overlays.append(data)
    generic=profile != 'crazy_taxi_pal'
    house=profile == 'house_pal_experimental'
    grandia=profile == 'grandia_pal_experimental'
    learning=profile == 'generic_experimental'
    log('Image vérifiée : ' + info['title'] + ('. Mode expérimental : le lancement du jeu n’est pas garanti.' if generic else ' — version Europe prise en charge par le prototype.'))
    log(f'Apprentissage : ce disque sera lancé jusqu’à {learning_rounds()} fois pendant la compilation, '
        'et tout le code qu’il atteint sera traduit.')
    env=os.environ.copy(); env['PATH']=str(TOOLS)+os.pathsep+env.get('PATH','')
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    # Building and publication happen on the destination volume. The exclusive
    # final rename cannot replace an existing directory on Windows.
    # PHANTOM_DC_KEEP_WORK keeps the work folder between builds (development).
    keep=os.getenv('PHANTOM_DC_KEEP_WORK')
    if keep: Path(keep).mkdir(parents=True,exist_ok=True); shutil.rmtree(Path(keep)/'result',ignore_errors=True)
    with (contextlib.nullcontext(keep) if keep else
          tempfile.TemporaryDirectory(prefix='.phantom-dreamcast-',dir=destination.parent)) as temp:
        work=Path(temp); game=work/'game'; source=game/'src/game'; headers=game/'include/game'
        boot_path=work/'1ST_READ.BIN'; boot_path.write_bytes(boot)
        from wince_boot import split_boot
        layout = split_boot(boot)
        code_path = boot_path
        if layout.is_wince:
            code_path = work / '1ST_READ-code.BIN'
            code_path.write_bytes(layout.code)
            log('Windows CE : descripteur séparé du code SH-4 ; identité du disque conservée.')
        if learning:
            exe=build_learned(image,layout.code,code_path,info,work,env,log,runtime_boot_path=boot_path)
        else:
            import apprentissage as learn
            learned=learn.Learned(learn.cache_root(info['boot_sha1']))
            exe=_build_profile(boot,boot_path,work,game,source,headers,env,log,generic,house,grandia,overlays,learned)
            # Un profil écrit à la main apprend aussi : le jeu tourne une fois
            # de plus, ce qu'il atteint est traduit, et le moteur est recompilé
            # dans la même compilation. Rien n'est laissé pour la fois suivante.
            boot_end=0x8c010000+len(boot)
            for attempt in range(learning_rounds()):
                if not exe.exists(): break
                for dll in (LIBCHDR,SDL_DLL): shutil.copy2(dll,exe.parent/dll.name)
                log(f'Apprentissage : essai {attempt+1} du jeu en arrière-plan (environ 1 min 30)…')
                run_dir=work/f'essai-{attempt+1}'
                learn.learning_run(exe,boot_path,image,run_dir)
                new=learned.merge_run(run_dir,boot_end,boot_code=layout.code)
                learned.save()
                if not new:
                    log('Aucun nouveau code découvert : apprentissage terminé.'); break
                log(f'{new} nouveau(x) point(s) d’entrée découvert(s) ; nouvelle traduction.')
                wire_learned(learned,work,game,env,boot,log)
                run_command([TOOLS/'cmake.exe','--build',work/'build','--target','pal_probe','--parallel',str(compile_jobs())],
                            env=env,on_line=log)
        output=work/'result';output.mkdir()
        shutil.copy2(exe,output/'Crazy Taxi - prototype.exe')
        shutil.copy2(boot_path,output/'1ST_READ.BIN')
        shutil.copy2(LIBCHDR,output/'libchdr.dll');shutil.copy2(SDL_DLL,output/'SDL2.dll')
        tests=('--test-runtime',) if generic else ('--test-irq','--test-tasks','--test-vmu-fibers','--test-aica-monitor','--test-texture-dma','--test-texture-reserve')
        for test in tests:
            run_command([output/'Crazy Taxi - prototype.exe',test],env=env,timeout=30)
        (output/'prototype.json').write_text(json.dumps({'console':'Dreamcast','titre':info['title'],
            'sha1_demarrage':info['boot_sha1'],'disque_original':str(image),'profil':profile,
            'boot_header_bytes':len(layout.header),'boot_code_sha1':hashlib.sha1(layout.code).hexdigest(),
            'moteur':moteur_empreinte(),
            'statut':'prototype local : visuels, son, sauvegardes et intégration restent expérimentaux'},
            ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        # Sous Windows, le jeu d'essai qui vient de se fermer (ou l'antivirus)
        # peut garder un fichier ouvert quelques instants : on réessaie 10 s.
        for essai in range(20):
            try:
                output.rename(destination)
                break
            except FileExistsError: raise FileExistsError('Le dossier de destination a été créé entre-temps.') from None
            except PermissionError:
                if essai == 19: raise
                time.sleep(0.5)
    log('Programme expérimental construit ; compatibilité du jeu non vérifiée.' if generic else 'Prototype construit et tests de base réussis.')
    return destination


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image',type=Path)
    parser.add_argument('dossier_de_test',type=Path)
    args=parser.parse_args()
    try: build(args.image,args.dossier_de_test)
    except (ChdError,OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        print('Erreur : '+str(exc),file=sys.stderr);return 1
    return 0

if __name__=='__main__': raise SystemExit(main())
