"""Make bundled build tools available to PhantomStation and its children."""
import base64
import hashlib
import ctypes
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path


_UTF8_CONSOLE_RUNNER = (
    "import ctypes,subprocess,sys;"
    "k=ctypes.windll.kernel32;"
    "ok=k.SetConsoleCP(65001) and k.SetConsoleOutputCP(65001);"
    "sys.exit(subprocess.call(sys.argv[1:]) if ok else 125)"
)


def utf8_build_command(command, python):
    """Launch build steps under a private UTF-8 Windows console."""
    args = [str(item) for item in command]
    if os.name != 'nt':
        return args
    return [str(python), '-u', '-c', _UTF8_CONSOLE_RUNNER, *args]


def prepare_ps1_unicode(project):
    """Make the generated-source check read UTF-8 paths without splitting them."""
    script = Path(project) / 'psxrecomp/runtime/check_generated_sources.cmake'
    if not script.is_file():
        raise FileNotFoundError('Le contrôle des sources PS1 est introuvable.')
    original = 'file(STRINGS "${SOURCES_FILE}" _sources)'
    corrected = 'file(STRINGS "${SOURCES_FILE}" _sources ENCODING UTF-8)'
    text = script.read_text(encoding='utf-8')
    if text.count(corrected) == 1 and original not in text:
        return
    if text.count(original) != 1 or corrected in text:
        raise ValueError('Le contrôle des sources PS1 a changé ; correction UTF-8 impossible.')
    script.write_text(text.replace(original, corrected, 1), encoding='utf-8', newline='\n')


def configure_portable_tools(base):
    base = Path(base)
    git_root = base / 'outils' / 'git-portable'
    git = git_root / 'cmd' / 'git.exe'
    if git.is_file():
        # cmd/git.exe locates the rest of MinGit relative to its own directory.
        # The bash directory is also needed by the PS1 project setup script.
        paths = [str(git.parent), str(git_root / 'usr' / 'bin')]
        existing = os.environ.get('PATH', '')
        os.environ['PATH'] = os.pathsep.join(paths + ([existing] if existing else []))


@contextmanager
def safe_build_path(path):
    """Expose a shell-safe Windows path for build tools during a single build.

    Ninja may put compiler paths containing parentheses into an unquoted cmd.exe
    command. A temporary DOS device avoids changing or copying the installation.
    Only our exact mapping is removed on exit; existing drives are untouched.
    """
    path = Path(path).resolve(strict=True)
    if os.name != 'nt' or all(32 < ord(ch) < 127 and ch not in '()&|<>^%!"' for ch in str(path)):
        yield path
        return

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.QueryDosDeviceW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
    kernel.QueryDosDeviceW.restype = ctypes.c_uint32
    kernel.DefineDosDeviceW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p]
    kernel.DefineDosDeviceW.restype = ctypes.c_int
    # Local DOS devices are allocated backwards to avoid global drive names.
    device = None
    for letter in reversed('DEFGHIJKLMNOPQRSTUVWXYZ'):
        candidate = letter + ':'
        target = ctypes.create_unicode_buffer(32768)
        if kernel.QueryDosDeviceW(candidate, target, len(target)):
            continue
        if ctypes.get_last_error() != 2:  # ERROR_FILE_NOT_FOUND, not a free drive otherwise
            continue
        if kernel.DefineDosDeviceW(0x8, candidate, str(path)):  # DDD_NO_BROADCAST_SYSTEM
            device = candidate
            break
    if device is None:
        raise OSError('Impossible de préparer un chemin de compilation temporaire : aucun lecteur disponible.')
    try:
        yield Path(device + '\\')
    finally:
        flags = 0x8 | 0x2 | 0x4  # NO_BROADCAST, REMOVE_DEFINITION, EXACT_MATCH_ON_REMOVE
        if not kernel.DefineDosDeviceW(flags, device, str(path)):
            raise ctypes.WinError(ctypes.get_last_error())


def build_dreamcast_safely(module, image, destination, base, log=print):
    """Compile le moteur Dreamcast par des chemins sans parenthèses.

    L'édition des liens passe par cmd.exe, qui coupe un chemin non entouré de
    guillemets à la première parenthèse : un dossier « PhantomStation-portable-
    essai(1) » faisait échouer toute compilation (rapport du 19/12/2026). Les
    outils, les sources du moteur et le dossier de travail passent donc par
    safe_build_path. Le fichier du compilateur Dreamcast n'est pas modifié : il
    compte dans l'empreinte du moteur des jeux déjà créés.
    """
    destination = Path(destination).absolute()
    keep = os.environ.get('PHANTOM_DC_KEEP_WORK')
    with safe_build_path(base) as root, safe_build_path(destination.parent) as parent:
        saved = module.TOOLS, module.LAB, module.PROTOTYPE
        module.TOOLS = root / 'toolchain' / 'bin'
        # LAB suit PROTOTYPE : l'empreinte du moteur compare leurs chemins et
        # reste ainsi identique à celle calculée depuis le vrai dossier.
        module.LAB = root / 'test-local' / 'dreamcast-research'
        module.PROTOTYPE = module.LAB / 'pal-prototype'
        if keep and Path(keep).absolute().parent == destination.parent:
            os.environ['PHANTOM_DC_KEEP_WORK'] = str(parent / Path(keep).name)
        try:
            module.build(Path(image), parent / destination.name, log=log)
        finally:
            module.TOOLS, module.LAB, module.PROTOTYPE = saved
            if keep is not None:
                os.environ['PHANTOM_DC_KEEP_WORK'] = keep
    return destination


# Caractères qu'un nom de dossier ne doit pas contenir : cmd.exe coupe le nom
# d'un programme à la parenthèse (« PhantomStation-portable-essai(1) », 19/12/2026)
# et sépare les mots aux autres. La Dreamcast et la N64 contournent le problème
# par un lecteur temporaire ; les autres consoles ont besoin d'un vrai nom sûr.
FOLDER_UNSAFE = '()&^%!,;='


def unsafe_folder_part(base):
    """Le dossier dont le nom fait échouer des compilations (le plus proche), ou None."""
    base = Path(base).resolve()
    for part in (base, *base.parents):
        if any(ch in FOLDER_UNSAFE for ch in part.name):
            return part
    return None


def safe_folder_name(name, parent):
    """« PhantomStation-portable-essai(1) » → « PhantomStation-portable-essai-1 », sans écraser un dossier."""
    clean = re.sub('[' + re.escape(FOLDER_UNSAFE) + ']+', '-', name)
    clean = re.sub('-{2,}', '-', clean).strip(' .-') or 'PhantomStation'
    candidate, number = clean, 2
    while (Path(parent) / candidate).exists():
        candidate = f'{clean}-{number}'
        number += 1
    return candidate


def _ps(text):
    return "'" + str(text).replace("'", "''") + "'"


# Raccourcis vers PhantomStation : bureau (même déplacé dans OneDrive), menu
# Démarrer et barre des tâches, donnés par Windows lui-même.
SHORTCUT_FOLDERS = (("[Environment]::GetFolderPath('Desktop')", False),
                    ("[Environment]::GetFolderPath('Programs')", True),
                    ("(Join-Path $env:APPDATA 'Microsoft\\Internet Explorer\\Quick Launch\\User Pinned\\TaskBar')", False))


def folder_rename_script(base, new_name, wait_pid, program='PhantomStation.exe', shortcut_folders=None):
    """Script PowerShell : attend la fin de PhantomStation, renomme son dossier,
    met à jour ses raccourcis puis le relance (l'ancien dossier si le renommage échoue)."""
    base = Path(base).resolve()
    target = base.parent / new_name
    folders = SHORTCUT_FOLDERS if shortcut_folders is None else [(_ps(f), r) for f, r in shortcut_folders]
    lines = [
        "$ErrorActionPreference = 'Continue'",
        f"$ancien = {_ps(base)}",
        f"$nouveau = {_ps(target)}",
        f"try {{ Wait-Process -Id {int(wait_pid)} -Timeout 120 -ErrorAction Stop }} catch {{}}",
        "$fait = $false",
        "for ($i = 0; $i -lt 120 -and -not $fait; $i++) {",
        f"    try {{ Rename-Item -LiteralPath $ancien -NewName {_ps(new_name)} -ErrorAction Stop; $fait = $true }}",
        "    catch { Start-Sleep -Milliseconds 500 }",
        "}",
        "function Rebase([string]$chemin) {",
        "    if ($chemin -and ($chemin -eq $ancien -or $chemin.StartsWith($ancien + '\\', [StringComparison]::OrdinalIgnoreCase))) {",
        "        return $nouveau + $chemin.Substring($ancien.Length) }",
        "    return $null",
        "}",
        "if ($fait) {",
        "    $shell = New-Object -ComObject WScript.Shell",
    ]
    for folder, recurse in folders:
        lines.append(f"    Get-ChildItem -LiteralPath ({folder}) -Filter *.lnk"
                     + (" -Recurse" if recurse else "") + " -ErrorAction SilentlyContinue | ForEach-Object {")
        lines += [
            "        try {",
            "            $lien = $shell.CreateShortcut($_.FullName)",
            "            $cible = Rebase $lien.TargetPath",
            "            if ($cible) {",
            "                $lien.TargetPath = $cible",
            "                $dossier = Rebase $lien.WorkingDirectory; if ($dossier) { $lien.WorkingDirectory = $dossier }",
            "                $icone = Rebase ($lien.IconLocation -replace ',-?\\d+$', '')",
            "                if ($icone) { $lien.IconLocation = $icone + ($lien.IconLocation -replace '^.*?(,-?\\d+)?$', '$1') }",
            "                $lien.Save()",
            "            }",
            "        } catch {}",
            "    }",
        ]
    if program:
        lines += [
            f"    $programme = Join-Path $nouveau {_ps(program)}",
            "    if (Test-Path -LiteralPath $programme) { Start-Process -FilePath $programme -WorkingDirectory $nouveau }",
            "} else {",
            "    Add-Type -AssemblyName System.Windows.Forms",
            "    [void][System.Windows.Forms.MessageBox]::Show("
            + _ps("PhantomStation n'a pas pu renommer son dossier : un autre programme l'utilise peut-être encore "
                  "(fenêtre de l'explorateur, antivirus…).\n\nFerme-le, puis renomme toi-même le dossier sans "
                  "parenthèses :\n" + str(base)).replace('\n', "' + [Environment]::NewLine + '")
            + ", 'PhantomStation')",
            f"    $programme = Join-Path $ancien {_ps(program)}",
            "    if (Test-Path -LiteralPath $programme) { Start-Process -FilePath $programme -WorkingDirectory $ancien }",
            "}",
        ]
    else:
        lines.append("}")
    return '\n'.join(lines) + '\n'


def start_folder_rename(base, new_name, wait_pid, program='PhantomStation.exe', shortcut_folders=None):
    """Lance le script sans fenêtre, hors du dossier à renommer ; il survit à PhantomStation."""
    base = Path(base).resolve()
    script = folder_rename_script(base, new_name, wait_pid, program, shortcut_folders)
    command = ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
               '-WindowStyle', 'Hidden', '-EncodedCommand', base64.b64encode(script.encode('utf-16-le')).decode('ascii')]
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    breakaway = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB : le script doit survivre à la fermeture
    try:
        return subprocess.Popen(command, cwd=str(base.parent), creationflags=flags | breakaway, close_fds=True)
    except OSError:
        return subprocess.Popen(command, cwd=str(base.parent), creationflags=flags, close_fds=True)


def local_ps1_dependencies(base, environment):
    """Use bundled Git repositories for PS1 projects when all are present."""
    root = Path(base) / 'outils' / 'dependances-git'
    repositories = {name: root / (name + '.git') for name in
                    ('psxrecomp', 'recomp-ui', 'recomp-net', 'rbengine')}
    if not all((path / 'HEAD').is_file() for path in repositories.values()):
        return None

    try:
        count = int(environment.get('GIT_CONFIG_COUNT', '0'))
    except ValueError as exc:
        raise ValueError('Configuration Git invalide.') from exc
    if count < 0 or count > 1000:
        raise ValueError('Configuration Git invalide.')
    options = [('protocol.file.allow', 'always')]
    for name, upstream in (
        ('recomp-net', 'https://github.com/RetroPortingToolKit/recomp-net.git'),
        ('rbengine', 'https://github.com/RetroPortingToolKit/rbengine.git'),
    ):
        options.append(('url.' + repositories[name].resolve().as_uri() + '.insteadOf', upstream))
    for key, value in options:
        environment[f'GIT_CONFIG_KEY_{count}'] = key
        environment[f'GIT_CONFIG_VALUE_{count}'] = value
        count += 1
    environment['GIT_CONFIG_COUNT'] = str(count)
    return repositories


def stage_ps1_archives(base, project):
    """Verify and copy the pinned PS1 build archives to a generated project."""
    files = (
        ('psxrecomp/third_party/libwebp-4fa21912338357f89e4fd51cf2368325b59e9bd9.tar.gz',
         'psxrecomp/third_party/libwebp-4fa21912338357f89e4fd51cf2368325b59e9bd9.tar.gz',
         '923f3382a47a2af185c3240c954cf004428b237bd7317413a95146d01eb4b94b'),
        ('outils/archives-ps1/python-3.13.1-embed-amd64.zip',
         '.cache/overlay-toolchain/python-3.13.1-embed-amd64.zip',
         '7b7923ff0183a8b8fca90f6047184b419b108cb437f75fc1c002f9d2f8bcec16'),
        ('outils/archives-ps1/tcc-0.9.27-win64-bin.zip',
         '.cache/overlay-toolchain/tcc-0.9.27-win64-bin.zip',
         '34a721949a2583fdff725312da092fa0f5f1f284b702e6f811c6954714faabb2'),
    )
    pending = []
    for source_name, target_name, expected in files:
        source = Path(base) / source_name
        target = Path(project) / target_name
        if not source.is_file():
            raise FileNotFoundError('Archive PS1 intégrée manquante : ' + str(source))
        with source.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                raise ValueError('L’archive PS1 intégrée ne correspond pas à la version vérifiée : ' + source.name)
        if target.exists():
            with target.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                    raise ValueError('Une archive différente existe déjà dans le projet : ' + target.name)
        else:
            pending.append((source, target))
    for source, target in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
