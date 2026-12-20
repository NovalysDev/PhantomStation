# PhantomStation

**An experimental Windows front end for building and launching retro games from your own disc images and cartridges.**

PhantomStation brings several existing recompilation and native-port projects into one interface. It can prepare a standalone Windows game package, manage a library, open per-game settings and keep save data outside the package. Its current focus includes European/PAL releases.

> **Experimental project:** compatibility and installation are not complete. A generated executable, a boot screen or a playable opening does **not** prove that a game can be completed. The portable download is a test version, not a stable release.

> **Test release:** all supported consoles can have bugs. Dreamcast support has been added and remains especially experimental. Press **F10** to report an issue.

> **Version 1.0.17 — 20 December 2026:** a new Support panel in Settings: with a support code given by Novalys, PhantomStation sends its logs when he asks for them. Without a code, nothing is sent. [Details and checks](docs/updates/2026-12-20-release-1.0.17.md).

> **Version 1.0.16 — 19 December 2026:** builds no longer fail when PhantomStation is in a folder with parentheses, such as `PhantomStation-portable-essai(1)`. PhantomStation offers to rename its folder at start, and Dreamcast builds even without renaming. [Details and checks](docs/updates/2026-12-19-release-1.0.16.md).

> **Version 1.0.15 — 19 December 2026:** the launcher shows its version and why an update check failed. The controllers window no longer freezes PhantomStation and shows connected controllers on players 1 and 2. [Details and checks](docs/updates/2026-12-19-release-1.0.15.md).

> **Version 1.0.14:** startup sounds are available again for all six consoles, including after an automatic update from 1.0.13.

> **Version 1.0.13 — 19 December 2026:** automatic updates through GitHub, including engine updates. Install 1.0.13 by hand once: older versions cannot update themselves. [Details and checks](docs/updates/2026-12-19-release-1.0.13.md).

> **Version 1.0.12 — 19 December 2026:** two Dreamcast engine fixes. The House of the Dead 2 no longer freezes at start, and Windows CE games no longer stop when an interrupt cuts a system operation. [Changes and checks](docs/updates/2026-12-19-release-1.0.12.md).

> **Version 1.0.11 — 13 December 2026:** 39 Dreamcast builds started and checked with the final engine, each with its measured speed. Sega Rally 2 now runs at about 48 images per second over a two-minute session. [Full table, changes and limits](docs/updates/2026-12-13-release-1.0.11.md).

> **Source update — 12 December 2026:** Sega Rally 2 reaches the Desert course with restored car surfaces. Selected native course windows improve from ~10.8 to ~15.3 FPS; fluidity remains low and a ~7.9 s post-race render pause remains. [Real screenshots, measurements and tested limits](docs/updates/2026-12-12-sr2-fps.md). Included in version 1.0.11.

> **Source update — 4 December 2026:** the controller-routing and stability fixes below are included in version 1.0.11. [Validation and remaining limitations](docs/VALIDATION-2026-12-04.md).

## Interface preview

The interface is available in **French and English**. PS2 and Dreamcast can reuse observations and newly discovered code in later builds of the same disc; this does not automatically fix every error. **F10** opens the application's confirmed problem-report flow. Reproducible bug reports and code contributions are welcome through [Issues](https://github.com/NovalysDev/PhantomStation/issues) and [pull requests](CONTRIBUTING.md).

These screenshots show a local development interface. The five non-Dreamcast views use **sample library entries to illustrate the layout**; they are not newly compiled games or compatibility results. The Dreamcast view shows existing local packages.

[Detailed features and controls (English)](docs/FEATURES.en.md) · [Fonctions et commandes détaillées (français)](docs/FEATURES.fr.md)

| PlayStation | PlayStation 2 |
| --- | --- |
| ![PS1 library illustration](docs/screenshots/library-ps1.png) | ![PS2 library illustration](docs/screenshots/library-ps2.png) |
| NES | Super Nintendo |
| ![NES library illustration](docs/screenshots/library-nes.png) | ![SNES library illustration](docs/screenshots/library-snes.png) |
| Nintendo 64 | Dreamcast |
| ![N64 library illustration](docs/screenshots/library-n64.png) | ![Existing Dreamcast packages](docs/screenshots/library-dreamcast.png) |

![Actual controller and player-port settings](docs/screenshots/controller-ports.jpg)

Actual settings dialog: keyboard on PS1 port 1 and the detected Xbox controller on port 2. This is a genuine interface capture, showing configuration rather than gameplay validation.

## Which download should I choose?

**To use PhantomStation, download `PhantomStation-portable-essai.zip`** from the [test release](https://github.com/NovalysDev/PhantomStation/releases). Extract it into a folder, then open `PhantomStation.exe`. Python, Git, the compilers and the available console engines are included. The download and extracted installation require substantial disk space; building games requires additional space.

**For developers only:** `PhantomStation-sources-sans-dependances.zip` contains a smaller source snapshot. It does not include `PhantomStation.exe`, the engines, Python or the build tools and cannot run by itself. Its source, upstream version pins and local patches are also available in this repository.

An earlier portable package was tested locally and on a separate test laptop; this version has been checked locally, compatibility is not established for every game or system. Both archives are experimental; no stable release has been published. Game images and user saves are not included. The project owner reports having permission to distribute the PS2 startup sound and GoldenEye component; those permissions have not been independently verified. Other third-party components remain subject to their respective licenses; see [the publication review](docs/PUBLICATION_REVIEW.md).

The latest test build improves handling of special characters in build paths, automatic SBI lookup when matching sources agree, console artwork, and reports for launch errors. Large PS2 discs are compressed when needed. If a packaged PS2 game is still 4 GiB or larger, start it from the PhantomStation library: Windows cannot execute that oversized file directly, so the library prepares a small launcher automatically. These changes do not establish that a game will run correctly from start to finish.

## Reporting a game problem

Press **F10** during a game opened from the library, or after returning to PhantomStation. Describe the problem and choose whether to include the save and, for Dreamcast, any recorded memory blocks. After confirmation, the game closes before its final log is collected and the report is sent. Shared memory cards may contain other games' saves, and recorded blocks may contain game-memory data. The receiving address is not shown. One bounded log is kept per game and replaced at its next launch. F10 is also passed to the game, so a game that already uses F10 can react to it.

If sending fails, `%LOCALAPPDATA%\PhantomStation\Journaux\envoi-rapport.log` records the last transmission attempt without an email address.

For Dreamcast games opened from the library, the compiler can prepare newly discovered code in the background after a game closes. It checks that a trial engine starts, then uses it on a later launch. After use it is retained automatically, allowing later discoveries to be prepared in turn. The trial does not update a game during a running session; neither starting nor retaining it proves that a boss appears.

The Dreamcast engine now handles double-precision maths and byte-sized switch tables, which fixes the Re-Volt black screen. It also emulates the sound chip's effects processor (echo, reverb) and clips loud peaks as the console does, so Ryudo's scream early in Grandia II no longer crackles. A game created earlier benefits after it is rebuilt.

**New in 1.0.13:**

- **Automatic updates work again, through GitHub.** At start, PhantomStation reads a signed announcement in this repository and downloads the update attached to the GitHub release. The signature and the SHA-256 digest are checked before anything is installed. Games, saves and settings are not touched.
- **Updates can now replace the engines** (Dreamcast, PlayStation, PlayStation 2, Nintendo), not only the interface. The bundled Python and build tools still need a full download when they change.
- **Install 1.0.13 by hand once.** Versions 1.0.12 and older look for updates on the former server, whose signing key was lost: they will never offer an update.

**New in 1.0.12:**

- **The House of the Dead 2 no longer freezes at start.** Waiting loops that never touch memory let no interrupt through; the compiler now counts each turn of such a loop. Measured on the author’s PC: 0 freezes in 882 starts, against 24 in 900 before.
- **Windows CE games:** short operations that Windows CE must finish in one piece are no longer cut by an interrupt. Nightmare Creatures II no longer stops (0 stops in 120 starts, against 2 in 120 before). Sega Rally 2 and the Tomb Raider games are rebuilt with the same fix.
- Games built with an earlier version keep their old engine: rebuild them to get these fixes.

**Audio in 1.0.11 through 1.0.13:** those portable downloads require a personal WAV in Settings for startup audio.

**New in 1.0.11:**

- **Many more Dreamcast games start and reach gameplay.** On the author’s PC, 19 games that used to stop, freeze or stay black were rebuilt and seen in play: Chicken Run, Dino Crisis, F355 Challenge, Jedi Power Battles, Jet Set Radio, Rainbow Six, Shenmue, Shenmue II, Sonic Adventure 2, Soul Fighter, Tony Hawk’s Pro Skater 2, Toy Commander, Toy Story 2, Unreal Tournament (European and US discs), V-Rally 2, Vigilante 8: 2nd Offense, and the Windows CE games Nightmare Creatures II, Tomb Raider: The Last Revelation and Tomb Raider Chronicles. Short automatic sessions only: no game was played to the end.
- **Windows CE games:** memory management, system calls and graphics transfers that Windows CE needs are now handled.
- **Unknown code no longer stops a game:** it runs through a built-in interpreter, and the compiler learns it for the next build.
- **Faster builds:** generated code is written on several cores and unchanged parts are kept. Vigilante 8 went from 31 to 9 minutes, Jedi Power Battles from 28 to 9, Sonic Adventure from 40 to 17.
- **Better picture:** exact depth (intro films that stayed black are visible), multi-pass rendering, mirrors and clipped areas, the game’s own background colour, and opaque parts of sorted transparent objects now hide what is behind them (Shenmue’s faces).
- **Sound transfers:** a game that checks whether a transfer is still running now gets the right answer. 102 Dalmatians no longer freezes during its intro film.
- **Scripted scenes:** a routine that returns several calls up at once is now followed. Shenmue no longer stops just before its introduction.
- **Controller ports:** **Settings → Controllers and ports…** assigns a controller, the keyboard or nothing to each player, for every console.
- **People online:** the top of the window shows how many people have PhantomStation open. Only a random number is sent, with no name or PC information, and **Settings** can turn it off. Nothing is shown when the counter does not answer.

**Still limited:** Sonic Adventure was seen up to the Station Square introduction, Quake III Arena only in its menus, Grand Theft Auto 2 up to its parental code screen, and Sega GT in its menus and 3D demos. Games built with an earlier version keep their old engine: rebuild them. The portable ZIP contains no console startup recording and no prebuilt GoldenEye program; a personal WAV can be chosen in Settings.

**New in 1.0.10:**

- **Compile a whole folder:** the “Compile a whole folder…” button builds every game found in a folder and its subfolders, one after another. No file is skipped: every version, region and disc is built. The discs of one PS1 or Dreamcast game are grouped and built together, and archives are extracted first. Game names keep the original title, without region, language or date tags. A failed game is retried once at the end of the list.
- **Multi-disc Dreamcast games:** all discs go into one EXE. In game, **F4** changes disc; the lid opens briefly, as on the console.
- **PAL Dreamcast cheat codes:** 127 PAL games and 1,050 codes, from [bucanero.com.ar](https://www.bucanero.com.ar/dreamcast/codes/) (CDX codes, decrypted) and the CodeBreaker “all cheats” 2.8 save file. A PAL game gets its codes automatically when built, and F11 opens their menu. Codes start disabled; their effect must be checked in game. US and Japanese images do not receive PAL codes.
- **CPU and cores:** the creation screen shows the detected processor. Just below it, you choose how many cores builds use, for every console. A fifth of the threads (at least two) always stays free for Windows. PhantomStation never starts more than one C compilation per 2 GB of memory.
- **Stuck builds:** a Dreamcast function larger than 1 MB of C is compiled on its own, without optimisation, with guaranteed tail calls. A build that exceeds its time limit now stops all of its processes.
- **Dreamcast builds twice as fast:** between two learning runs of the game, only the C files touched by newly found code are rebuilt. The files are also smaller, so every core stays busy. South Park Rally: 14 min 30 instead of 28 min; each rebuild after a run takes 6 to 11 s instead of about 3 min.
- **Smoother library:** game cards are drawn once as images and cached; scrolling is more than 3 times faster and the page opens faster.
- **Intro screen:** the black line across the screen at 1920×1080 is gone (for an existing game, after it is rebuilt).

**Dreamcast games built locally (27 November 2026):** 38 games, 39 EXEs (Unreal Tournament in both its European and US versions), have been built on the author’s PC: 102 Dalmatians: Puppies to the Rescue, Alone in the Dark: The New Nightmare, Chicken Run, Crazy Taxi 2, Dead or Alive 2, Dino Crisis, F355 Challenge: Passione Rossa, Grand Theft Auto 2, Grandia II, Jet Set Radio, Mortal Kombat Gold, Nightmare Creatures II, Quake III Arena, Rayman 2: The Great Escape, Re-Volt, Ready 2 Rumble Boxing, Resident Evil Code: Veronica, Sega GT, Sega Rally 2, Shenmue, Shenmue II, Sonic Adventure, Sonic Adventure 2, Soul Fighter, South Park Rally, Star Wars Episode I: Jedi Power Battles, Star Wars Episode I: Racer, The House of the Dead 2, Tom Clancy's Rainbow Six: Rogue Spear + Mission Pack: Urban Operations, Tomb Raider: La Révélation finale, Tomb Raider : Sur les traces de Lara Croft, Tomb Raider Chronicles, Tony Hawk's Pro Skater 2, Toy Commander, Toy Story 2: Buzz l'Éclair à la rescousse !, Unreal Tournament, V-Rally 2: Expert Edition, Vigilante 8: 2nd Offense. This list only records successful builds: it does not prove that each game can be completed.

## What it does

- Select a console, provide a game image, choose a title and output folder, and start the build.
- Handle multiple PlayStation discs, with CUE files describing their BIN tracks.
- Package the runtime and game data in an executable with a game-specific launcher and artwork when available.
- Show a library organized by console, with per-game names, launch controls and save management.
- Warn before building a possible duplicate based on its title or a sampled image fingerprint. This is a warning, not a guarantee: versions, filenames and formats may differ.
- Provide controller, video, audio and cheat controls where implemented by the respective engine.
- Keep saves in the user's Documents folder, offer backups and select, import, name or rename memory cards from the library.
- Present a console-themed intro when the player starts a game.
- Retain per-disc observations from PS2 and Dreamcast builds and play sessions for subsequent builds of the same disc.

The compiler has a **French / English** selector that remembers the user's choice. Newly created PS2 and Nintendo launchers use the same setting; the PS1 launcher includes translated PhantomStation controls. Some engine messages and existing game launchers may remain in their original language. This setting does not translate the game itself: its language depends on the disc or cartridge. Features and settings are not yet identical across consoles.

## Platforms and scope

| Platform | Inputs | Current approach | Status |
| --- | --- | --- | --- |
| PlayStation | `.cue` with its BIN tracks, `.bin`, or `.iso`; multiple discs | PSXRecomp, an experimental runtime and PhantomStation integrations | Experimental. Game, disc, BIOS and peripheral compatibility vary. |
| PlayStation 2 | `.iso` | PS2 native recompilation/runtime integration | Experimental. Games may fail to build, boot or progress. |
| NES | `.nes` | RetroRecomp / NESRecomp integration | Experimental in PhantomStation; mapper, region and game support vary. |
| Super Nintendo | `.sfc`, `.smc` | RetroRecomp / SNESRecomp integration | Experimental in PhantomStation; special chips and games require individual testing. |
| Nintendo 64 | `.z64`, `.n64`, `.v64` | Native Console hybrid recompilation and interpretation; a separate GoldenEye 007 (Nintendo 64, Europe/PAL) native-port path | Experimental. A successful build or boot is not evidence of full playability. |
| Dreamcast | `.chd` | Experimental SH-4 recompilation and hardware runtime | Experimental. Graphics, audio, controls, saves and playability differ across games. |

Archives such as `.7z` must be extracted first (“Compile a whole folder…” extracts them itself). CHD input is supported by the experimental Dreamcast path; PS1 and PS2 use the formats listed above. Selecting a French/PAL image does not translate a game. Compatibility depends on the exact image and revision. GoldenEye 007 for Nintendo 64, European/PAL version, uses a dedicated adaptation rather than the generic N64 path.

### Controllers and settings

Open **Settings → Controllers and ports…**, choose a console, then assign each player **Automatic**, **Keyboard**, **No device** or a detected physical controller. USB and Bluetooth controllers appear together when Windows and the engine's SDL backend recognize them. Save the assignments and relaunch the game from the library. Without saved assignments for a console, its existing engine preferences are retained.

Explicit devices are reserved before automatic allocation and a physical pad is assigned to one port. A missing selected device leaves its port empty; it is not replaced by a different controller. Reconnecting can restore it. Windows/XInput paths can identify a current slot rather than a permanent physical serial number; switching USB/Bluetooth or reordering identical devices may require assigning them again. Identical models without a stable device path use their GUID and occurrence order, so verify their ports after reconnection. These routes require rebuilt game runtimes; the menu alone does not update an old EXE or enable multiplayer unsupported by a game. PS1 uses its own SDL3 inventory to match that engine's device identities. Button mapping and player limits remain engine-specific.

The creation interface currently allows up to four configured players for PS1/N64, five for supported Super Nintendo multitap games, and two for NES/PS2. This does not add multiplayer to a single-player game. NES and PS2 multitap support is not currently implemented in the integrated engines. GoldenEye's dedicated port uses its own multiplayer menu. The Dreamcast engine can detect up to four compatible controllers, but the current creation selector is limited to one player and multiplayer has not been verified across games. Joining with Start depends on the game and its multiplayer mode.

Generic N64 controller mappings are configurable and shared between player slots. Video, audio and cheat settings differ by runtime. Generic N64 cheats support simple 8-bit and 16-bit direct-write codes; conditional, encrypted and multi-line formats are not implemented. NES/SNES cheat menus are not implemented.

## Learning from builds and play sessions

For PS2 and Dreamcast, the compiler keeps observations for each disc locally. Exploration during a build can discover additional code; a play session can record previously missed code or execution information. A later build of the same disc can reuse the applicable discoveries. Dreamcast builds perform at least one exploration attempt. These records can contain game-derived data and stay on the local PC; they are not part of the public repository.

This is experimental: it does not automatically fix every problem or guarantee that a game runs to completion. A game already built does not change automatically when new information is recorded; it must be built again to incorporate applicable discoveries. Known-error records can identify previously encountered symptoms, but recording an error does not by itself create a repair.

## How packaging and saves work

The game package can contain the user's game image or embedded game data. On first launch, package data is extracted to `%LOCALAPPDATA%\\PhantomStation\\Jeux`; therefore the single EXE does not eliminate the storage needed by the extracted copy. Newer packages use `Documents\\PhantomStation\\Sauvegardes` for their saves and per-game settings. Older packages may use their original locations. Keep backups and test each game before removing its original images.

The library can create, import, name and rename memory cards; the label is stored separately from the card contents. Nintendo systems use per-game save profiles. PS1 and PS2 offer two selectors, while the current Dreamcast engine exposes one VMU. Older PS1 games and older PS2 games using the second slot may need to be built again to use these library selections.

Some optional features use network services: cover lookup can send the game name, optional cheat lookup requests publicly hosted catalogues, and update checks read a signed announcement in this GitHub repository and download updates from its releases. The error-report feature transmits a report only when the player selects its send action; the report can contain local file paths. Review the implementation and endpoints before deploying a release.

Startup sounds are enabled by default and can be disabled in Settings. Each console uses its supplied sound; choosing a personal WAV is optional. The shared introduction and launchers updated through PhantomStation follow this setting. An existing standalone game executable retains its embedded sound. Startup audio assets retain their separate provenance and are not relicensed by the software license.

## Source snapshot: what is and is not included

This repository contains PhantomStation's front-end and packaging source, selected project-owned artwork, references to upstream versions, and patches for locally modified upstream projects. It intentionally excludes:

- Game ROMs, ISO/BIN/CUE images, compiled game packages and generated game data.
- User saves, settings, reports, personal files, build caches and downloaded toolchains.
- The N64 logo asset, downloaded game covers, cheat databases and other omitted assets whose redistribution needs separate review.
- Compiled engines and several generated resources. The OpenBIOS-derived source is provided with its third-party license; no BIOS binary is included.

Consequently, **a clean checkout is not yet an immediately working installation**. Supplying or rebuilding the omitted assets, licensed dependencies, compilers and runtime binaries is part of the remaining work. Do not publish an installation package until those dependencies and their redistribution terms have been reviewed.

## Development layout

- `lanceur.py`, `phantom_ui.py`, `phantom_library_ui.py`: application and library.
- `detection_doublons.py`, `bibliotheque.py`: duplicate detection, metadata and saves.
- `emballer.py`, `unique_launcher.cs`: PS1 packaging and the shared package launcher.
- `phantom_ps2.py`, `phantom_ps2_*.cs`: PS2 build, package and launcher.
- `phantom_nintendo.py`, `phantom_nintendo_launcher.cs`, `phantom_n64_rom.py`: Nintendo integrations.
- `phantom_embedded_game.cs`, `phantom_compiler_game.py`: game-window integration.
- `cartes_memoire.py`, `gestion_jeux.py`: named cards, profiles and library storage.
- `phantom_dreamcast.py`, `phantom_dreamcast_*.cs`, `test-local/dreamcast-research/`: experimental Dreamcast integration, compiler and runtime source.
- `erreurs_connues.py`, `erreurs-connues.json`: local known-error records.
- `installer_*.py`: targeted changes applied to a generated PS1 project.
- `bios-personnalise/`: OpenBIOS-derived generated source and license, without a BIOS binary.
- `patches/` and `docs/upstream-revisions.json`: pinned dependency revisions and local modifications.
- `tests/`: a small selection of focused tests; these are not a full compatibility suite.

### Upstream source dependencies

The relevant dependency versions are recorded in `docs/upstream-revisions.json`. The patch files are generated against those revisions:

| Dependency | Upstream | Patch |
| --- | --- | --- |
| PSXRecomp | [RetroPortingToolKit/psxrecomp](https://github.com/RetroPortingToolKit/psxrecomp) | `patches/psxrecomp.patch` |
| PS2 native recomp | [exoteric33/ps2-native-recomp](https://github.com/exoteric33/ps2-native-recomp) | `patches/ps2-native-recomp.patch` |
| RetroRecomp | [ArthurReboulSalze/RetroRecomp](https://github.com/ArthurReboulSalze/RetroRecomp) | `patches/retrorecomp.patch` |
| Native Console | [RedReaper1515/native-console](https://github.com/RedReaper1515/native-console) | `patches/native-console.patch` |
| GoldenEye PC port | [jkdansereau/goldeneye-pc-port](https://github.com/jkdansereau/goldeneye-pc-port) | `patches/goldeneye-pc-pal.patch` and `patches/goldeneye-controller-routes.patch` |
| dcrecomp | [sp00nznet/dcrecomp](https://github.com/sp00nznet/dcrecomp) | Modified source under `test-local/dreamcast-research/dcrecomp` (GPL-2.0) |

For each dependency, clone its upstream repository into the path expected by the application, check out the revision listed in the JSON file, then inspect and apply the corresponding patch with `git apply --check` followed by `git apply`. Native Console belongs under `n64-recomp-lab/moteur-n64-commun`. These steps restore source modifications only; toolchain setup, game-independent assets and runtime builds are still needed. GoldenEye's local generated game assets and prebuilt runtime are deliberately absent. Dreamcast also needs separately obtained GLEW, libchdr, SDL2, build tools; generated game data and binaries are excluded.

The optional GoldenEye controller source adapter is separate from the PAL patch. After preparing its pinned source checkout, run `python outils/appliquer_routes_goldeneye.py --checkout <checkout> --check`, then repeat without `--check` before building with the port's own tools. This applies the input patch and copies the shared policy header; it does not build the port, provide game assets or modify a prebuilt runtime. Existing dedicated GoldenEye packages need a rebuilt engine to consume the new assignments.

The current development environment uses Windows, Python with Tkinter, Pillow and CustomTkinter, Git, CMake/Ninja and C/C++ toolchains, plus the respective engine dependencies. The Python packages used directly by the front end are listed in `requirements.txt`. Exact build instructions and a reproducible dependency installer remain to be completed.

### Focused checks

From a configured Windows development environment, examples include:

```powershell
python -m pip install -r requirements.txt
python -m py_compile lanceur.py bibliotheque.py detection_doublons.py emballer.py phantom_nintendo.py phantom_ps2.py
$env:PYTHONPATH = '.'
python tests/test_detection_doublons.py
```

Other tests in `tests/` need the corresponding engines, artwork and tooling. Tests do not establish complete game compatibility.

## Credits and licensing

PhantomStation integrates independent upstream projects; it is not a claim of authorship over their engines. Their licenses and attribution requirements apply independently. In particular, check the non-commercial terms of the integrated PS1/NES/SNES components and the licenses of bundled dependencies before redistribution. OpenBIOS-derived material retains its included MIT notice. Logos and trademarks belong to their respective owners.

Original PhantomStation source code owned by NovalysDev is licensed under **GNU GPL version 2 or later (`GPL-2.0-or-later`)**; see [LICENSE](LICENSE) and [the exact scope and third-party exclusions](LICENSE_SCOPE.md). Integrated engines, derived code, patches and assets retain their own terms. This does not relicense the entire portable bundle. See [CONTRIBUTING.md](CONTRIBUTING.md) for bug reports and pull requests.

## Project status

This is a work in progress by **NovalysDev**. Priorities include reproducible installation, accurate per-game compatibility reporting, runtime stability, complete controller support, consistent settings and broader PAL testing. The Dreamcast path is included as an experimental feature in the v1.0.5 test release.
