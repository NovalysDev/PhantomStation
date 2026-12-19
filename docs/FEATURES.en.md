# PhantomStation — feature guide

[Français](FEATURES.fr.md) · [Installation and test releases](../README.md) · [Contributing](../CONTRIBUTING.md)

This guide describes the source as of **19 December 2026**. PhantomStation brings several recompilation engines and ports into one French/English Windows interface: **PlayStation, PlayStation 2, NES, Super Nintendo, Nintendo 64 and Dreamcast**. You supply your own game images.

The project remains experimental. A successful build, boot screen or short play session does not establish that a game can be completed. Features depend on the engine, game and revision. **An existing game EXE keeps its engine features and shortcuts until rebuilt**; updating the library does not rebuild every game.

## Prepare your first game

1. Install the test package following the [README](../README.md), then open PhantomStation. Downloading the source alone does not supply all required engines and tools.
2. Choose **FR** or **EN** in the sidebar. The interface and new launchers remember this choice; it does not translate the game.
3. Under **Build**, select the console and add the image. For a multi-disc PS1 or Dreamcast game, add its discs in order. BIN tracks listed in one CUE are not separate discs.
4. Check the title, player count and output folder. The six platforms expose different creation options.
5. Optionally choose cover art and a launcher background. Set **Cores for building**, then start creating the program.
6. Read the result and any warnings, including PS1 SBI requirements. Find the completed package under **Games**, or use the commands to open the project, output folder or program.
7. Open the game's settings, check the controller and saves, then select **PLAY**. Keep the original images and save backups while testing.

### Image formats and player counts

| Console | Images accepted by this creation path | Players offered | Details |
| --- | --- | --- | --- |
| PS1 | `.cue` with all its `.bin` tracks, `.bin`, `.iso` | 1–4 | Multiple discs of the same game; PS1 resolution and experimental BIOS options. |
| PS2 | One `.iso` | 1 or 2 | No CUE/BIN or CHD input in this path; PS2 multitap is not implemented. |
| NES | `.nes` | 1 or 2 | Compatibility depends on the mapper and cartridge. |
| SNES | `.sfc`, `.smc` | 1–5 | Multitap and special cartridge hardware depend on engine and game support. |
| N64 | `.z64`, `.n64`, `.v64` | 1–4 | A common hybrid engine; GoldenEye Europe/PAL has a dedicated path. |
| Dreamcast | `.chd`, 1–8 discs of the same game | Currently 1 | The backend has more controller ports, but creation does not establish four-player compatibility. |

A PS1 BIN/ISO without a CUE receives a simple descriptor; this cannot reconstruct a missing multi-track layout. Multi-disc sets must match the compiled program: selecting unrelated games or revisions does not create a valid set. The Dreamcast path specifically requires the same boot program across the discs.

### CPU cores, progress and disk space

**Cores for building** controls build parallelism, not the number of cores used by the game or its frame rate. **Automatic** accounts for the processor, reserves capacity for Windows and limits work according to available memory. Lowering the setting can help when memory is tight or the PC becomes difficult to use. Progress describes work stages, rather than a guaranteed completion time.

The generated package can contain the game image and data. On first launch it also extracts files into the local cache, so a single EXE does not mean only one copy takes up disk space. For a PS2 package reaching **4 GiB**, launch it from the library: after the supported compression attempt, the library can prepare a small launcher that works around Windows' executable size limit.

### Build an entire folder

**Build a folder…** scans the selected folder and two levels of subfolders. A summary asks for confirmation before work begins. Titles are cleaned of region, language and disc-number annotations; recognized discs of the same PS1/Dreamcast game are grouped together. Tracks referenced by a CUE are not treated as individual games. Identified PS1/PS2 ISOs are routed to the appropriate platform path.

Games are built **one after another**. Recognized library duplicates are reported and skipped; title and partial-fingerprint checks are useful hints, rather than proof that two editions are identical. A first failure is retried once at the end of the queue. The final summary distinguishes created programs, failures and missing SBI files.

In this folder workflow, **ZIP, 7z and RAR** archives can be extracted temporarily before scanning; 7z/RAR extraction requires an available 7-Zip tool. Nested archives are refused. Extract an archive first when selecting an image manually. The batch preserves original files; its build summary is not an in-game compatibility test.

## Library, appearance and saves

The **Build**, **Games**, **Settings** and **Help** pages prepare programs, organize the library, select its folder and explain operation. **Add a game** and **Refresh** find existing packages. You can change a game's display name; confirmed deletion sends its package to the Recycle Bin.

Cover art selected during creation takes priority. Otherwise, automatic lookup may find an image using the platform and game reference; it requires network access and may return nothing. The background changes the launcher, not the game's graphics. A themed intro can appear after **PLAY**. A folder batch uses automatic covers rather than applying one chosen cover to every game.

The default program folder is `Documents\PhantomStation\Jeux`, organized by console. **Settings → Change game folder** chooses another location and can offer to move existing games. Newer packages generally keep saves and settings under `Documents\PhantomStation\Sauvegardes`, separately from the engine cache; older packages can retain historical locations. The transition from older Nintendo save locations is described below.

| Type | Available management |
| --- | --- |
| PS1 and PS2 | Two shared memory-card selectors, with creation/import and renaming. Cards belong to their console and can contain several games. |
| Dreamcast | One VMU selected from the library. |
| NES, SNES and common N64 | Per-game save profiles, rather than interchangeable PS1/PS2 cards. Rebuilt NES/SNES runtimes use the selected data root; older executables retain historical paths. |
| Backups | Open the folder, create a backup or restore one while the game is closed. Shared cards have their own backups; changed files can be backed up before launch. |
| Debugging | Import a report to test using a separate save copy, then remove that debugging save. Check the game and revision. |

On PS1, **Change page 1–16** selects a bank of the default card, not one of the twelve save-state slots. Normal memory-card saves, quick states and Rewind history are different functions. Older packages may require rebuilding before they can use cards selected in the library.

From the library, **Return to compiler** keeps the session running; **Return to game** shows it again. **Quit game/Close launcher** requests closure and can stop the game process group if that request does not complete. In the current frontend, **Dreamcast windows stay separate from Tk**, so a stuck engine does not share the interface's input queue. This change alone does not repair a game's black screen.

## Physical controllers and startup sounds

Open **Settings → Controllers and ports…**, select the console and assign each player **Automatic**, **Keyboard**, **No device** or a detected pad. USB and Bluetooth devices appear together when Windows and SDL recognize them. **Refresh controllers** reads the device list again; **Save** stores an independent choice for each console. Assignments apply on the next launch from the library. With no saved assignments, the engine's existing preferences remain in use.

Explicit choices are reserved first. Automatic allocation uses the remaining pads without assigning the same physical device to two ports. A missing explicitly selected pad leaves its port empty and does not become an automatic choice. Reconnecting can restore the assignment. Switching USB/Bluetooth, changing a Windows slot or reordering identical pads can require assigning them again. A path such as `XInput#0` identifies a Windows slot and does not guarantee permanent physical identity. Identical models without a stable path are distinguished by their occurrence among matching GUIDs; check their ports after reconnecting them.

PS1 uses a separate **SDL3** inventory, matching its engine rather than the SDL2 inventory used elsewhere. An unavailable PS1 inventory is reported instead of choosing a device from the wrong backend. **Older game runtimes must be rebuilt** to include these native routes. This choice does not add players, multitap or multiplayer unsupported by an engine or game; button mappings remain engine-specific.

The original startup sounds are **enabled by default**. The Settings checkbox disables or enables playback while retaining the files. Older standalone executables keep their embedded sound. Audio assets retain their separate provenance and licensing terms.

These features are included in version 1.0.13. [Validation status and known blockers](VALIDATION-2026-12-04.md).

## PlayStation (PS1)

### Discs and SBI files

SBI supplies subchannel information needed by some protected editions. Creation identifies each disc's serial and looks for associated files beside the images, in the cache and, where listed by the catalogue, on PSX Data Center over HTTPS. Multiple downloaded variants are accepted automatically only when their bytes agree; supply the correct file manually when the result is ambiguous.

The launcher displays **Present**, **Verified**, **Missing** or **Not specified**. **Add SBI file** completes a missing file; checks cover format, serial and fingerprint when one is known. A present or correctly formatted SBI is not automatically verified for every revision. An edition qualified in the registry can block creation when its exact SBI is missing; other cases issue a warning. Each disc's SBI travels with the package without modifying the original image.

Choose the starting disc in the game panel. During play, **F4** selects the next disc, or use **Disc → Disc to insert → Insert disc and resume** when the game requests it. **Ctrl+C** reinserts the same disc; it does not select the next one.

### Settings and controllers

Simplified settings offer **1×–8×** internal resolution, smoothing, texture filtering, PGXP to reduce some geometry wobble/distortion, VSync and FPS display. Advanced settings depend on the renderer: aspect ratio, interpolation, presentation target, render/present threads, borderless or exclusive fullscreen, volume and launcher language. Some changes require restarting. **Smooth motion** adds presentation frames; it does not automatically change the game's speed.

The system panel can select an external BIOS or OpenBIOS where available. The creation screen's **PhantomStation BIOS** is an experimental PS1 adaptation; it is not a PS2 BIOS option. FMV optimization appears only when the engine provides that operation.

For each player, choose the keyboard or a detected controller, then **Configure** its buttons, sticks, alternative bindings, **Map All Bindings**, defaults and deadzone. Controller profiles can be saved and renamed; deleting a profile does not uninstall the hardware. Analog/D-Pad and, where provided, Hybrid modes depend on the profile and game. Creation offers up to four players; the usable count and multitap support depend on the title. Assign input devices, then use the game's own Start/join procedure. There is no universal local join command. This creation path prepares packages without netplay.

### Codes, memory search and modules

The **Codes** page selects codes, adds a name and Action Replay/GameShark lines, or removes entries. Catalogues are filtered by disc reference; codes are disabled by default. Selections load on the next launch. **F11** toggles their global reapplication during play, without undoing changes already written to memory or saves.

The interpreter supports 8/16/32-bit writes, some conditions, repeats and search/replace operations. This does not imply support for every encrypted format or every online code. Check effects against the correct edition.

The in-game **Code search** can track health, ammunition, map or equipped weapon: start a search, resume play, change the value, then compare **decreased/increased/changed/unchanged**. Once the results are narrowed, propose the remaining candidates. They are saved disabled; accept and enable them later under **Codes**. The scanner observes memory rather than automatically unlocking content.

When the **Mods** provider is available, these modules expose their options:

| Module | Main function and limit |
| --- | --- |
| Internal Resolution | Advanced scales up to 32× and display targets, within GPU/memory limits. |
| Image Filtering | Sharp/smooth output, texture filtering and FMV filtering, depending on the backend. |
| CRT Filter | CRT models, scanlines and strength. |
| Enhanced Audio | Improved audio processing with fallback; results depend on the sounds and game. |
| PGXP Precision | Geometry precision and advanced options, with coverage dependent on the compiled code. |
| Rewind | RAM history, capture count and interval; disabled by default. |
| Fast Loading | Faster compatible loading paths; generic detection is not a compatibility guarantee. |
| CD Speed | CD speed/sector budget; timing changes can disrupt a title. |
| HD Texture Packs | Loading compatible replacement packs and dumping textures, with backend requirements. |
| Bezel Artwork | Artwork in the selected aspect ratio's margins, separate from the launcher background. |
| 8 MB Main RAM | Expanded memory for adaptations that require it; changes state compatibility. |

### PS1 controls

Host shortcuts can be changed under **Hotkeys**; these are the defaults. In-game keyboard mappings use physical scancodes: QWERTY names do not automatically become equivalent printed AZERTY letters.

| Action | Key or command |
| --- | --- |
| D-pad and simulated left stick | Arrow keys; the right stick has no default binding. |
| Cross / Circle / Square / Triangle | `X` / `S` / `Z` / `A`. |
| L1 / R1 / L2 / R2 | `Q` / `W` / `E` / `R`. |
| L3 / R3; Start / Select | `T` / `Y`; Enter / right Shift. |
| Scanlines | **F6**. |
| Twelve-slot state browser | **F7**, or Select+R1. |
| Rewind, when enabled and history exists | **F8**, or Select+R3. This is not “load newest state.” |
| Held / latched fast-forward | Hold Tab or Select+L1 / **F9**. |
| In-game menu | **F10**, Ctrl+L or Select+L3. |
| Next disc | **F4**; the current handler also accepts Shift+F4 without Ctrl/Alt/Windows. |
| Reinsert the same disc | Ctrl+C, where permitted by the mode. |
| Codes ON/OFF | **F11 alone**. |
| Fullscreen | **F12 alone**, Alt+Enter or Ctrl+F by default. |
| FPS/speed telemetry | `F` alone; this does not unlock the frame rate. |
| Volume | Numpad `+` / `−`. |
| F1, F2, F3, F5 | No fixed global action in the inspected handler; do not substitute PS2 shortcuts. |

In menus, navigate with arrows or ZQSD/WASD, confirm with Enter/Space/numpad Enter and go back with Escape/Backspace. On a controller, use directions, Cross and Circle. **Return to launcher** closes play and reopens that game's launcher after confirmation; the library's **Return to compiler** leaves the session running.

Inside **F7**, `1`–`9` select slots 1–9, `0` selects 10, `−` selects 11 and `=` selects 12. **S**, Shift+Enter/Shift+Space or Square saves; **L**, Enter/Space or Cross loads. Escape/Backspace/F7/Circle cancels. In **Rewind**, left/right browse history, Enter/Space/Cross resumes at the selected point and Escape/Backspace/Circle cancels. Some modes or content can refuse these operations.

In the binding editor, Escape cancels capture; Backspace/Delete clears or skips a binding according to the editor mode. Escape alone is not a universal quit command: use the menu or close the window.

Builds with debug tools and the corresponding options enabled also have these commands. They are separate from F7 slot selection and are not normal shortcuts in every package:

| PS1 debug command | Effect |
| --- | --- |
| Ctrl+M | Freeze local technical capture rings; not video or an upload. |
| Shift+F11 / Shift+F12 | PGXP seams / PGXP CPU mode. |
| F10 or Shift+F10, fallback only | PGXP colors; the menu/provider may consume the event first. |
| `1` / `2` / `3` | Internal scale / dynamic resolution / widescreen or 4:3. |
| `4` / `5` / `6` | Frame generation, requiring the render thread / filtering / wide mirror. |
| `7` / `8` / `9` / `0` | Geometry / texture perspective / PGXP depth / summary. |

## PlayStation 2 (PS2)

The PS2 path uses one ISO and its boot program. Its launcher offers **Video**, **Controllers and keyboard**, **Audio** and **Saves**. This path exposes no PS2 BIOS selector, SBI support or multi-disc switching.

Video options include 1×/2× internal resolution, six smoothing/sharpness styles, automatic/DirectX 12/Vulkan rendering, 16:9 widescreen, VSync, deinterlacing and title-bar FPS, according to engine support. Options depend on the GPU and game. Audio can adapt sound during slowdowns, rather than merely adjusting volume.

SDL-compatible controllers are assigned to the first free port; the creation choice limits the session to one or two players. Keyboard and mouse supplement port 1. Hotplug and rumble depend on hardware and game support. Keyboard bindings are configurable in settings; advanced mouse options in `keys.ini` choose the controlled stick, speed, inversion and deadzone.

**PS2 Codes** selects, adds or removes simple direct writes. Only recognized direct types 0/1/2 are accepted, with address/alignment checks; encrypted and conditional formats are not generally supported. Automatic PNACH lookup filters codes, but does not verify their effects. There is no exposed value scanner equivalent to PS1 Code search. **F11** toggles loaded periodic patches, without undoing earlier writes or boot patches.

### PS2 controls

These shortcuts describe the currently synchronized source. **Older packages still use F11 for fullscreen** until rebuilt.

| Action | Key or command |
| --- | --- |
| Help, quick-save/load buttons, access to `keys.ini` | **F1**, or `H` by default. |
| Cycle the six image styles | **F2**. |
| Write a timestamped quick state | **F5**. |
| Load the newest quick state | **F8**. |
| Create a local engine report | **F9**; separate from the library's F10 reporting. |
| Codes ON/OFF / fullscreen | **F11** / **F12**. |
| F3, F4, F6, F7 | No fixed engine action; F4 does not switch PS2 discs. |
| D-pad / left stick / right stick | Arrows / `W A S D` / `I J K L`, physical QWERTY scancodes. |
| Cross / Circle / Square / Triangle | Space or Enter / `E` or middle mouse / left mouse / right mouse. |
| L1 / R1 / L2 / R2 | Left Shift or mouse X2 / `F` / `Q` / `R`. |
| L3 / R3 | `X` / `C`. |
| Start / Select | Escape / Tab or Backspace. Escape is Start, rather than quit. |
| Roll action / Rage action | Left Ctrl or mouse X1 / `V` (L3+R3); effects depend on the game. |
| Quit | Close the window or use Windows Alt+F4. |

Shift/Ctrl variants of the function keys do not select other state slots. F5 keeps up to twenty recent states; F8 loads the newest compatible one without replacing the current card with its old copy. A memory card, a quick state and an F9 report are different items. The F9 report can include RAM/state, an image, card and input data: review it before sharing.

## NES and Super Nintendo (SNES)

These paths use RetroRecomp and the respective console engines. Creation prepares an initial exploration, then a package for each cartridge. NES mappers, SNES coprocessors, revisions and games still require individual checks. NES offers one or two players; SNES can offer up to five with port-2 multitap and a compatible title.

The launcher provides settings/controls and game save profiles. In rebuilt runtimes, F8/F9 quick states use one file per game and profile rather than a PS1-style slot browser. NES/SNES code menus are not implemented in this integration.

| Action | NES / SNES |
| --- | --- |
| Help / immediate reset | **F1** / **Shift+F1**. |
| Settings and controls | **F2**. |
| Cycle filters | **F3**: sharp, xBR, Scale2x and scanlines, according to engine support. |
| Display modes | **F4 or F12**: windowed, pixel fullscreen, fitted fullscreen. |
| Reduce sprite flicker | **F5, NES only**. |
| Autofire / engine interface language | **F6** / **F7**. |
| Save / load quick state | **F8** / **F9**. |
| Local fallback-hint collection | **Shift+F12** enables/disables it; this is not a screenshot shortcut. |
| Fast-forward / latched maximum speed | Hold Tab for 2.5× / backquote for 5×. |
| Mute | `M`. |
| Controller fast-forward | Hold the right trigger / use the left trigger to toggle maximum speed. |
| Controller reset / quit | Hold Start+Select for one second / hold L3+R3 for one second; combinations are configurable. |
| Escape | Closes the menu; outside the menu it quits the game. |

Keyboard host shortcuts can be suppressed when the key is assigned to a player or while capturing a new binding. Use F1/F2 to inspect and edit the bindings in your built version.

Inside **F2**, Left/Right, Tab/Shift+Tab or LB/RB change pages according to context. Up/Down selects a row, Enter/A confirms, `+`/`−` cycles choices and B closes the page. On a binding, press Enter and then the desired key/button; Escape cancels capture. On the device row, Delete/Backspace restores automatic assignment. Audio options include 0–200% volume, mute, output device and Off/Light/Soft filtering. Audio is muted at speeds other than 100%.

| Default keyboard controls | NES | SNES |
| --- | --- | --- |
| Player 1 directions | Arrow keys | Arrow keys |
| Player 1 buttons | `W`=A, `X`=B | `W`=A, `X`=B, `A`=X, `S`=Y, `Q`=L, `E`=R |
| Player 1 Select / Start | Shift / Enter | Shift / Enter |
| Player 2 directions | Numpad 5/2/1/3 = up/down/left/right | Same |
| Player 2 buttons | Numpad 8=A, 9=B | Numpad 8=A, 9=B, 0=X, decimal=Y, divide=L, multiply=R |
| Player 2 Select / Start | Numpad 4 / 7 | Numpad 4 / 7 |

NES/SNES letters follow the keyboard layout. SNES players 3–5 require assigned controllers. Where a game's integration configures a light gun, the mouse can aim/fire and a dedicated settings page is available: NES Zapper or SNES Super Scope/Justifier, according to the game. This does not establish compatibility with every light-gun title. F5 has no fixed SNES action, and F11 does not open an NES/SNES code menu.

**Save-location update and older packages:** rebuilt NES runtimes now direct quick states through the selected user-data root, and rebuilt NES/SNES runtimes do the same for local fallback hints, matching the redirected settings/SNES states. Common N64 already receives an explicit save directory. Older NES engines used cache `datas/states`, shared across profiles, and older fallback collectors used cache `datas/fallbacks`. Rebuild the game's runtime to change those paths; updating its wrapper alone does not update the engine. The new wrapper copies missing legacy cache files into the default Documents save directory, preserving sources and existing destination files. A selected profile is not automatically populated from the old cache. Repeated copies never overwrite existing files; nested directories and links are refused. Without a supplied user-data root, the runtime keeps its historical location. No automatic reuse of fallback session files by PhantomStation's next build is established.

## Nintendo 64 (N64)

The common Native Console engine combines recompilation and interpretation. The cartridge is identified and normalized; creation includes initial profiling and a short boot check. These steps do not verify a complete playthrough.

The common path offers one to four players. Configured bindings are shared across player slots; selecting more players does not add multiplayer to a single-player game. Saves use the game's profile. Generic codes cover simple direct 8/16-bit writes; conditional, encrypted and multi-line formats are not generally implemented.

| Action in the current common N64 engine | Key |
| --- | --- |
| Information | **F1**. |
| Settings menu | **F2** or Escape; controller Guide or L3. |
| Display FPS | **F9**. |
| Codes ON/OFF | **F11**. |
| Fullscreen / BMP screenshot | **F12** / **Shift+F12**. |
| Fast-forward / mute | Tab / `M`. |

The common engine menu accepts mouse, keyboard and controller input, with **Resume/Quit**. Video covers windowed/fullscreen, pixel-perfect/fitted/filled/stretched modes, nearest/linear filtering, console video filters, 1×/2×/4× internal resolution where available and window size. Runtime options include information, FPS, 10–500% speed and restoring 100%; audio is muted outside normal speed. Audio options provide mute, volume and device status. Controls support two bindings per action, clearing and restoring defaults. F10/F11/F12 are reserved; F11/F12 require no Shift/Ctrl/Alt/Windows modifier, except Shift+F12 for screenshots.

| Common N64 game controls | Default keyboard |
| --- | --- |
| Stick | Arrow keys |
| A / B / Z; Start | `X` / `C` / `Z`; Enter |
| L / R | `A` / `S` |
| C buttons | `I J K L` |
| D-pad | `T F G H` |

Additional players use assigned controllers. The launcher offers **Configure controllers**, **Video and audio** and **Codes**. Automatic codes are looked up by a known cartridge fingerprint and proposed disabled. F11 stops/resumes applying loaded codes without restoring previously written values. The engine saves cartridge EEPROM/SRAM/Flash and Controller Paks, but exposes no quick-state slots. The selected profile directs saves; it does not isolate all engine preferences between profiles. Initial profiling is not an automatic learning loop over every later session.

### Dedicated GoldenEye Europe/PAL path

**GoldenEye 007 Europe/PAL**, identified by fingerprint, uses a **dedicated port**, rather than the common N64 engine. Creation requires four configured players for this profile; the actual mode and player count are selected in the game. Its own menus and controls apply:

| Action in the dedicated GoldenEye port | Key or command |
| --- | --- |
| PC options | **F10**, or controller Back. |
| Fullscreen | **Alt+Enter**. |
| Screenshot | **F12**. |
| Back, close an options category or release the mouse | **Escape**, according to context; not a universal quit key. |
| Quit | **Alt+F4**. |

PC options include **Video**, **Audio**, **Mouse**, player **Controller** settings, **Game** and **Keybindings**, including the port's **All unlocked** option. Do not apply the common engine's F2 menu or F11 code toggle to this dedicated port.

Settings include window/fullscreen mode, aspect ratio, resolution, anti-aliasing, VSync/FPS, video filters, audio volumes/output, mouse aiming/sensitivity/inversion, per-player controllers and keybindings. Some changes require restarting. Default play controls use WASD/arrows for movement, the mouse to aim, left click to fire, right click/Shift to aim, `Q` for the next weapon, `E` to use, `R` to reload, Ctrl to crouch and Enter/Tab for Start. The port's saves and preferences use its own user profile, separate from the common N64 engine.

## Dreamcast

Dreamcast creation uses an experimental SH-4 path. The launcher selects render scale from 1× to 4×, fullscreen and experimental audio. It can also open the saves folder. Automatic controller detection and one VMU are available; this launcher exposes no control remapping. The creation player count remains limited to one.

| Action | Key or command |
| --- | --- |
| Next disc, when the package contains several | **F4**. |
| Open/close the code menu | **F11**, rather than a global toggle as on PS1/PS2/common N64. |
| Inside the code menu | Up/Down, Enter to select, Escape to close; controller directions, A to select, B to go back. |
| Fullscreen / diagnostic PPM screenshot | **F12** / **Shift+F12**, with the code menu closed. |
| D-pad | Arrow keys. |
| A / B / X / Y | `Z` / `X` / `A` / `S`. |
| Start / L and R triggers | Enter / `Q` and `W`. |
| Quit | Close the window or use Quit game in the library. |

A diagnostic screenshot produces `capture-NNN.ppm`; it is not video recording. Selected code files are prepared with the package; having a menu does not establish that every code works. Do not assume PS1/PS2 F1–F9 shortcuts apply here.

## Learning, reporting and updates

### People online

The top right of the window shows how many people have PhantomStation open, and how many installations have been counted. The program sends only a random number, about every 45 seconds while it is open: no name, no PC information, no game list. Untick **Settings → Count me among the people online** to send nothing; the number stays visible. Nothing is shown when the counter does not answer. The server file is [serveur/phantomstation-en-ligne.php](../serveur/phantomstation-en-ligne.php).

### What sessions can learn

For **PS2 and Dreamcast**, build and play observations can be retained for the same program/disc: missing addresses or code, PS2 VU programs and Dreamcast code blocks encountered in RAM. A later build can reuse these discoveries. They do not by themselves repair a logic error, implement missing hardware or fix every graphics problem.

After a Dreamcast session opened from the library, a candidate can be prepared in the background, checked at startup and tried in a later session. Retaining it after use does not establish that a level, boss or the full game has been verified. Observations can travel with a package; they can contain game-derived data and are not suitable for ordinary public attachments.

The **known-error** database keeps symptoms and signatures; it does not automatically rewrite every console's code. Engine limitations and PS2/Dreamcast code learning are separate subjects.

### Report a problem with F10

During a game **opened from the library**, while PhantomStation remains active, **F10** prepares a report for the tracked game window. In the compiler, F10 can also find the most recent recognized log. This library shortcut does not automatically cover an EXE launched on its own.

1. Describe the problem and the point where it happens.
2. Explicitly choose whether to attach saves/cards; a shared card can contain other games. For Dreamcast, separately choose whether to include memory blocks.
3. Confirm sending. If the game is running, it closes before the final log is collected.
4. The report goes to the application's configured diagnostic service. It does not automatically create a GitHub issue or guarantee a fix.

**F10 also continues to the engine. On PS1 it can therefore open the in-game menu at the same time; in the dedicated GoldenEye port it can open PC options.** The current common N64 engine uses F2 for its menu, while older N64 packages used F10. If reporting hotkeys are unavailable, close the game and report from PhantomStation. Follow the [contribution guide](../CONTRIBUTING.md) for public issues and review attachments before sharing them.

### Updates and compatibility

Since 1.0.13, update checks read a signed manifest in this GitHub repository, download the archive attached to the release, and verify allowed files' sizes and SHA-256 digests. Engines are updated too; the bundled Python and toolchain are not, and existing game packages are not rebuilt. Consult the [README](../README.md) and [test releases](https://github.com/NovalysDev/PhantomStation/releases), then rebuild games affected by engine changes.

Useful reports identify the console, game edition/region/revision, PhantomStation version, whether the package was rebuilt, the last working point and the expected result. Progress on one game does not automatically establish compatibility for another title or revision.

Original PhantomStation code is GPL-2.0-or-later. Engines, derived portions and resources retain their own conditions; see the [license scope](../LICENSE_SCOPE.md). Testing, fixes, translations and documentation improvements are welcome.
