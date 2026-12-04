# Source validation — 4 December 2026

This update publishes development source and documentation. It does **not** replace the v1.0.10 portable test download. An old game package needs rebuilding to acquire changed runtime code.

| Area | Verification |
| --- | --- |
| Dreamcast engine | 451 tests, zero failures, 5 skips: user-owned disc/save fixtures not configured for this run. The engine fingerprint stayed unchanged during that run: `f87f6b28a69d8244ca43e00af0eeaeb9ae6843dde8e957976a506e41a212cb44`. |
| Interface and launch routes | 62 focused tests passed: controller settings, native PS1/PS2 selection and inventory, Nintendo routes, startup audio and Windows process closure. |
| PS1/PS2 controller selection | Synthetic SDL controllers exercise the actual adapters, PS1 with SDL2 and SDL3, and PS2's input sampling. C99/C++ shared-policy checks and PS1 installer idempotence pass. No non-Dreamcast game compatibility claim follows from these checks. |
| Optional GoldenEye input adapter | Two source-adapter tests passed, including 37 synthetic SDL checks and repeatable patch/header installation. The existing prebuilt engine is not changed by the source patch. |
| PS1 inventory cache | SHA-based reuse, invalid-cache rebuilding and concurrent first use tested; 25 additional concurrent cache trials passed. Inventory reads device identities, not buttons or axes. |
| Dependency patches | PS2, RetroRecomp and common Native Console patches apply to their documented upstream pins and reconstruct the reviewed local sources, including added headers. |

## Confirmed changes

- Original startup sounds are retained and enabled by default, with an on/off setting. Their provenance and independent rights remain explicit.
- Windows game processes join their shutdown job before execution starts, preventing an early child process from escaping. This closure test does not establish that Dino Crisis's black screen is fixed.
- Dreamcast changes cover GD-ROM completion/tray handling, SH-4/MMU and Windows CE behavior, Holly display interrupts, the normal Maple controller descriptor layout, and validation of recorded code before reuse.
- Physical controllers can be selected per player and console from Settings. Explicitly missing devices leave their ports empty, automatic allocation avoids reserved pads, and PS1 uses an SDL3 inventory matching its engine. Older runtimes need rebuilding.

Controller identities can change with USB/Bluetooth transport or Windows slot allocation. Paths such as `XInput#0` identify a current slot, rather than a permanent physical serial number; identical pads without stable identifiers may need reassignment after reconnection.

## Remaining limits

**Sega Rally 2 is still blocked in the latest test.** A targeted build ran 18 learning attempts for about 3,959 seconds and still had newly discovered targets. A subsequent focused build completed in 213 seconds, but its latest 30-second check stopped after about 2 seconds on other unresolved code variants before any picture or Start input, followed by an invalid memory access. An earlier revision rendered a car and scenery; those older images do not validate the current engine or complete gameplay.

GoldenEye uses a separate dedicated port with its own requirements and provenance. No new full-gameplay result is established here. Per-game graphics, audio, saves, controls, installation and completion still need individual testing across all six consoles. A successful build, a menu or a short observation is limited evidence.

The [new controller screenshot](screenshots/controller-ports.jpg) is a real configuration dialog. Other library illustrations retain their sample-entry captions. ROMs, saves, compiled game packages and recorded game-memory blocks are excluded from this source update.

## Français

Il s’agit d’une mise à jour des sources, pas d’un nouveau ZIP portable v1.0.10. Les sons d’origine sont conservés, actifs par défaut et désactivables. Les nouvelles affectations physiques des manettes demandent de reconstruire les anciens moteurs de jeux. Les 451 tests Dreamcast et 62 tests ciblés d’interface passent, avec 5 essais Dreamcast ignorés : disques et sauvegardes d’essai non configurés pour cette passe. Deux tests supplémentaires couvrent l’adaptateur source GoldenEye, dont 37 contrôles SDL synthétiques. Sega Rally 2 reste bloqué dans le dernier essai ; les anciennes captures 3D ne valident pas la révision actuelle. Aucune jouabilité complète de GoldenEye ou de tous les jeux n’est annoncée.
