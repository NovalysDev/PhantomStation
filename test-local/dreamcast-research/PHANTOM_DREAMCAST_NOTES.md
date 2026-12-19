# PhantomStation — Dreamcast research prototype

This is local research, **not a shipped or generally compatible Dreamcast compiler**.
It reads the user's Crazy Taxi Europe CHD and translates that game's SH-4 boot executable to C. `generated-pal*` and `europe-boot.bin` contain material derived from the user's game: do not publish or distribute them. No emulator executable is being passed off as a native recompile. The current HAL contains substantial device simulation and diagnostic shortcuts.

## Current evidence

- Local boot reaches the title screen, menus and rendered 3D. Visual accuracy is incomplete.
- SH-4 branch-delay, indirect branch-table and IRQ program-counter bugs have targeted regression tests.
- PVR texture decoder supports initial RGB1555, RGB565, ARGB4444, paletted 4/8-bit, VQ and top-level mipmaps; other modes and precise rendering remain incomplete.
- The SDL backend auto-maps attached game controllers; a virtual-controller regression passed with an additional physical controller connected.
- A VMU works with the PAL prototype fiber adapters: the game created a 23-block CRAZYTAXI_DC file and, in a second process, read every block in its FAT chain. The local launcher saves it in Documents and the library can back it up; full gameplay save reliability is still unverified.
- Opt-in experimental PCM16/PCM8/ordinary ADPCM mixing passes synthetic tests; the PCM path produces nonzero samples from the game. Music/effects quality, streaming ADPCM, envelopes and DSP are unverified or absent. The host still fakes a sound-ready handshake and manually schedules ADX routines; these diagnostic shortcuts must be removed or replaced before release.
- The game save server was not running under the current BIOS shim. An opt-in host-fiber adapter now bridges this title’s VMU fibers and has passed synthetic and game-specific tests. `DCRECOMP_TEST_SAVE_SCHEDULER` remains diagnostic; a general guest-fiber implementation and normal BIOS scheduling are still needed.
- The native prototype is specific to this Crazy Taxi European image. Its entry and callback addresses, incomplete BIOS/device handling, configuration and visual quality do not yet provide general Dreamcast compatibility.

## Verify

Run from `the repository root` with the local toolchain in PATH:

```
python -m unittest discover -s test-local/dreamcast-research -p test_recompiler_slots.py -v
.\test-local\dreamcast-research\pal-build\pal_texture_test.exe
.\test-local\dreamcast-research\pal-build\pal_probe.exe --test-irq
.\test-local\dreamcast-research\pal-build\pal_probe.exe --test-tasks
.\test-local\dreamcast-research\pal-build\pal_aica_pcm_test.exe
.\test-local\dreamcast-research\pal-build\pal_probe.exe --test-controller
```

`pal_vmu_test.exe` and `pal_probe.exe --test-vmu` each require a **new temporary path**, not an existing save. Their tests write data to the supplied path. CHD execution requires both the extracted local boot binary and the user's CHD. `DCRECOMP_TEST_VMU` opts in to a diagnostic card; no card is added by default. Controller input injection and screenshot options are debug-only.

The upstream dcrecomp checkout is GPL-2.0; GLEW and libchdr have their own licenses. Review all dependencies, artwork, game-derived data and redistribution terms before any release.

## Reproducible local build

`python test-local/dreamcast-research/build_pal_prototype.py <Crazy-Taxi-Europe.chd> <new-output-directory>` identifies the disc read-only, checks the boot fingerprint, translates it, applies the guarded VMU fiber hooks and builds/tests a diagnostic runtime. It currently produces a folder and still requires the original CHD. This command is not a release or a general Dreamcast compiler.

## Intégration locale expérimentale (3 novembre 2026)

Le compilateur local propose maintenant DC pour le seul profil Crazy Taxi Europe vérifié, depuis une image CHD. `phantom_dreamcast.py` produit un EXE utilisateur contenant le programme traduit et les données de son disque ; il extrait un cache local au premier lancement. Ne publier ni cet EXE ni ses données dérivées du jeu. Le moteur local dépend encore des outils de recherche dans `test-local/dreamcast-research` et n'est pas présent dans les distributions GitHub existantes.

La bibliothèque classe le jeu en DC et inclut les fichiers VMU dans les copies/restaurations. Le lanceur propose l'échelle interne 1x–4x, plein écran, audio expérimental et manettes SDL détectées automatiquement. Les réglages sont mémorisés dans Documents. Test réel : compilation depuis l'interface, jaquette détectée, ouverture du jeu dans la fenêtre du compilateur et retour au menu. Test d'arrêt forcé : rapport écrit dans Documents/PhantomStation/Rapports avec bouton d'envoi ; aucun rapport n'a été envoyé. Une carte VMU temporaire a été écrite et relue au redémarrage ; copie et restauration de VMU vérifiées isolément.

Les graphismes présentent encore des erreurs. L'audio du jeu reste expérimental et les raccourcis audio/BIOS ne sont pas supprimés. Les appuis brefs de clavier et une manette virtuelle ont été testés dans le moteur ; la commande au clavier pendant le test de fenêtre réel n'a pas pu être confirmée. Une partie complète, la configuration des commandes, les codes, et tous les autres jeux Dreamcast restent à réaliser. L'animation utilise le logo PAL et un enregistrement du son de démarrage Dreamcast (8,77 s), intégré dans le jeu existant et les futures générations locales. Sources : https://commons.wikimedia.org/wiki/File:Dreamcast_logo_PAL.svg et https://archive.org/details/Boot_Sounds_Compilation/Sega+Dreamcast+-+Boot.wav ; le logo a été éclairci pour le fond sombre. Les droits de redistribution du son ne sont pas établis : ne pas le publier tel quel. Il ne faut pas annoncer cette version comme une prise en charge générale ni la publier telle quelle.

## Correctifs audiovisuels locaux (3 novembre 2026)

- La couleur de face des polygones en mode réutilisation est conservée ; le format de sommets flottants à UV 16 bits est lu. Tests ciblés `pal_ta_test`.
- Le moteur applique une correction de perspective aux textures, une profondeur logarithmique et le test alpha des objets punch-through. Une capture locale du menu personnage affiche les portraits et le titre qui manquaient ; aucune validation complète du rendu 3D n'est encore possible.
- Le canal AICA sélectionné expose sa position au logiciel Dreamcast et le format ADPCM de flux est décodé en conservant l'historique lors du rebouclage. Tests `pal_aica_pcm_test` et `pal_probe --test-aica-monitor` ; le résultat sonore réel n'a pas encore été validé à l'écoute. La temporisation et les autres parties de l'AICA restent expérimentales.

## Tri de transparence du menu (3 novembre 2026)

Les rectangles noirs et l'absence de « A1 » étaient provoqués par le traitement des polygones translucides : des pixels transparents inscrivaient la profondeur avant les boutons et les caractères. Les triangles translucides sont désormais classés par profondeur puis mélangés sans modifier le tampon de profondeur. Une comparaison visuelle sur le disque personnel Crazy Taxi Europe montre le menu lisible, le texte « A1 » et les portraits de personnages. Il s'agit d'une approximation du tri matériel, pas d'une garantie pour tous les jeux ou toutes les scènes. Test de non-régression opt-in : `PHANTOM_TEST_DC_CHD` puis `python -m unittest discover -s test-local/dreamcast-research -p test_pal_transparency.py -v`.

## Ce que le compilateur sait faire seul (5 novembre 2026)

Tout ce qui suit est général : aucune adresse propre à un jeu, appliqué d'office à chaque disque compilé. Trouvé sur Grandia II, House of the Dead 2, Crazy Taxi et Dead or Alive 2 (Europe).

**Apprentissage (`apprentissage.py`)**
- `table_pointers` : un programme lu sur le disque range souvent ses étapes dans ses propres tables d'adresses (« étape n -> fonction »). Une suite d'au moins deux mots pointant dans le programme, dont la moitié au moins tombe sur un début de fonction, est une table ; toutes ses cases sont traduites. Sans ça, l'étape « relire une sauvegarde » de House n'était jamais traduite : écran noir dès qu'une sauvegarde existait.
- `merge_run` : une fenêtre de mémoire notée pendant une partie, dont les octets sont ceux d'un programme du disque, reçoit la même confiance que ce programme (point de retour de Grandia II après son premier combat).
- `code_constants` et `block_pointers` (déjà là) : fonctions nommées par une constante, pointeurs des blocs vers le programme principal.

**Console imitée**
- Langue : le BIOS recopie les réglages système en 0x8C000078, et les jeux lisent la langue en 0x8C00007D. Le moteur y met la langue de PhantomStation (`PHANTOM_DC_LANGUE` pour l'imposer). La flash a la vraie carte des partitions, avec le bloc 5 « réglages système » (somme CCITT) en partition 2.
- Interruptions sans routine reconnue sur le disque : elles passent par le chemin complet (INTEVT, IMASK, banques, imbrication). Le raccourci ne posait pas INTEVT et la première interruption de Dead or Alive 2 ne finissait jamais.
- Puce son : enveloppes, LFO, volumes en décibels, MVOL, état relu en 0x2810. Une voie finie remet KYONB à 0 ; sans ça, chaque nouvelle note relançait les bruitages finis.
- Carte graphique : faces cachées selon le mode du mot ISP (2 = aire négative, 3 = aire positive). Les voitures de Crazy Taxi sont deux moitiés en miroir.

**Tâches des jeux (`pal-prototype/threads.c`)**
- Un « RTE » n'est reconnu que s'il a vraiment été exécuté (`sh4_rte_count`), vers ce PC et sur cette pile. Avant, une fin de fonction ordinaire passait pour un RTE et créait une fausse tâche (Grandia II).
- Un contexte restauré qui ne revient pas là où une tâche s'était arrêtée (`park_ret`) est un nouveau départ, pas une reprise. L'ancienne tâche de cette pile est abandonnée (Dead or Alive 2 relance ses tâches sur la même pile).
- Les tâches ont des piles hôtes de 256 Mo, seulement réservées : une tâche de Dead or Alive 2 dépassait 32 Mo.
- À NE PAS refaire : élargir `KEY_SLACK` au-delà de 0x40 a cassé Grandia II, dont la pile du gestionnaire d'interruption est partagée.

**Surveillance (`dcrecomp/src/hal/dc_ralentis.c`)**
- Dans chaque jeu compilé, elle écrit `ralentis-<date>.txt` dans le cache du disque, à côté des parties notées. Elle relève les images de plus de 40 ms découpées par cause (disque, textures, dessin, affichage, son, ARM7, jeu), fait un bilan par minute, et note les gels (5 s sans image, ou aucune image après 20 s) avec l'endroit où était le jeu.
- Atelier : `PHANTOM_DC_GEL_RAM=fichier` garde la mémoire du jeu au moment d'un gel.

## L'apprentissage ne se refuse plus (6 novembre 2026)

Aucun disque n'est compilé sans être appris, quel que soit le chemin :
- `learning_rounds()` (`build_pal_prototype.py`) impose **au moins un essai**, même si `PHANTOM_DC_LEARN_ROUNDS=0` est demandé. Un jeu neuf n'est plus traduit seulement d'après ce qu'on savait déjà.
- Les profils écrits à la main (Crazy Taxi, House, Grandia, via `PHANTOM_DC_RESEARCH_*`) passent par `wire_learned` : traduction des blocs appris, `learned_table.c`, `patch_dispatch`, `dynamic_stubs`, puis les mêmes tours d'essai que les jeux sans profil. `_build_profile` reçoit l'état appris du disque.
- `pal-prototype/main.c` annonce la taille du programme de démarrage à `learn.c` (`phantom_learn_set_boot`) : un appel qui tombe dans ce programme est noté comme entrée du programme principal, pas comme du code chargé.
- Le lanceur (`phantom_dreamcast_launcher.cs`) note les parties de **tous** les jeux Dreamcast : `PHANTOM_DC_LEARN_DIR` n'est plus réservé aux compilations génériques.
- Le journal de compilation annonce l'apprentissage (« Apprentissage : ce disque sera lancé jusqu'à N fois… ») et chaque essai (« Apprentissage : essai 1 du jeu en arrière-plan… »).

Vérifié : compilations complètes de Crazy Taxi et de Soulcalibur (jamais traduit auparavant) jusqu'au dossier final, avec l'essai d'apprentissage qui tourne et se termine ; `patch_dispatch` appliqué deux fois sur une table vierge sans doublon ni erreur ; lanceur compilé avec et sans `PHANTOM_DC_GENERIC`. Non vérifié en entier : un build de profil de recherche (`PHANTOM_DC_RESEARCH_*`), qui n'est pas le chemin de production.

## Boss de House of the Dead 2 : programmes voisins d'une archive AFS (24 novembre 2026)

**Symptôme :** les boss de House of the Dead 2 qui marchaient sur l'ancien PC ne marchaient plus après le passage au nouveau PC (jeu recompilé le 23/11). Journal du jeu : `[DISPATCH] unresolved call to 0x0C4ACA20`.

**Cause :** le jeu range ses six programmes de boss dans `BOSS.AFS` et les charge tous en `0x8C4ACA20`. Une partie n'en charge qu'un à la fois, donc l'apprentissage ne les traduisait qu'un par un, une fois atteints en jouant. Ce qui avait été appris est gardé dans `%LOCALAPPDATA%\PhantomStation\Dreamcast-apprentissage\<sha1 du 1ST_READ.BIN>` : ni dans le projet, ni dans l'EXE du jeu. Sur le nouveau PC, tout était à réapprendre ; seul le boss vu pendant la démonstration de la compilation (entrée 0 de `BOSS.AFS`) était traduit. Les correctifs du moteur (`threads.c`, `sh4_cpu.c`) étaient bien toujours là.

**Correction (générale, sans adresse propre au jeu) :** `apprentissage.programmes_voisins`. Quand un bloc appris lu sur le disque commence à son point d'entrée et correspond exactement à une entrée d'une archive AFS, chaque voisine qui commence comme une fonction est ajoutée à la même adresse, avec le même point d'entrée. Le contenu est relu en secteurs entiers, tel que le jeu le met en mémoire, et la signature en RAM choisit le bon programme à l'exécution. Ce mécanisme est appelé par `build_learned` (au début et après chaque essai) et par `phantom_dc_autolearn.prepare`. Archives limitées à 64 entrées de 4 Mo au plus.

**Vérifié :**
- sur le disque européen, les 5 autres programmes de `BOSS.AFS` sont trouvés ;
- celui que le jeu avait chargé le 23/11 est retrouvé à l'identique (`bloc-36d36546b1b9`) ;
- tests : `python -m unittest discover -s test-local/dreamcast-research -p test_programmes_voisins.py`.

**Non vérifié :** chaque combat de boss en jouant.

**À NE PAS oublier en changeant de PC :** copier aussi `%LOCALAPPDATA%\PhantomStation\Dreamcast-apprentissage`.

### Boss sans viseur ni tirs : fonctions du jeu appelées par les boss (24 novembre 2026)

**Symptôme :** les boss apparaissent, mais sans viseur ni tirs. Journal : `[DISPATCH] unresolved call to 0x0C43A564 (pr=0x8C4ACB66)`. Le boss appelle, à son démarrage, une fonction du programme de jeu qui n'est pas traduite.

**Cause :** les programmes de boss désignent des fonctions du programme de jeu (`0x8C42E800`, `PRG.AFS` n° 0) par des adresses rangées dans leurs données. Rien dans le programme de jeu ne mène à ces fonctions. L'apprentissage ne les découvrait donc qu'une par une, à chaque partie qui les atteignait.

**Correction (générale) :** `apprentissage.pointeurs_entre_programmes`, appelée via `Learned.add_cross_pointers` dans `build_pal_prototype.archive_siblings`, donc à la compilation comme dans la préparation automatique.
- Un mot d'un programme du disque qui tombe dans un autre programme devient une entrée de ce dernier.
- Ce mot doit être hors de la zone du programme qui le contient, et pas dans un programme chargé à la même adresse (qui le remplace).
- Il doit tomber sur un vrai début de fonction : `_function_start`, plus une sauvegarde de registre, de PR ou un agrandissement de pile dans les 4 premières instructions (`_prologue`).
- Une adresse au milieu d'une fonction n'est jamais retenue. Exemple : `0x8C43324C` du programme de sauvegarde, une fin de fonction, est refusée.

**Vérifié :**
- sur le disque européen, 16 entrées sont trouvées, dont `0x8C42FE58` (utilisée par les 6 boss) et `0x8C43A564` ;
- tests : `python -m unittest discover -s test-local/dreamcast-research -p test_pointeurs_entre_programmes.py`.

**Non vérifié :** chaque combat de boss en jouant.

### Traits sombres aux jointures des images (24 novembre 2026)

**Symptôme :** de fins traits sombres en grille sur l'écran titre de House of the Dead 2.

**Cause :** le moteur lissait toujours les textures (`GL_LINEAR`, toujours répétées), alors que le jeu demande l'affichage point par point. C'est indiqué par le mot TSP, bits 14-13 = 0, pour presque tout l'écran titre, dont le logo dessiné en 5 bandes de 128x512. Au bord de chaque bande, le lissage mêlait la colonne opposée de la texture : un trait à chaque jointure.

**Correction :** `pvr2_render.c` applique le filtre demandé par chaque polygone : 0 = `GL_NEAREST`, 1 à 3 = `GL_LINEAR`. Pour revenir à l'ancien lissage : `PHANTOM_DC_TEXTURES_LISSEES=1`.

**Mesuré sur l'écran titre :**
- trace `DCRECOMP_TRACE_GEOM_FROM/TO` ;
- 95 groupes texturés ;
- le logo en `liste=2 filtre=0 taille=128x512 type=5`.

**Condition :** les traits n'apparaissent qu'avec une taille de rendu ×2 ou plus (`PHANTOM_DC_SCALE`). En ×1, les images 2D tombent pile sur les texels et le rendu est identique au pixel près, qu'on lisse ou non.

**Mesuré sur le menu de nuit en ×2, image 2040 :**
- ancien lissage : 3 traits horizontaux et 5 verticaux dans le ciel, aux mêmes endroits que sur la photo du joueur ;
- filtre du jeu : aucun.

### Viseur caché derrière les ennemis et le décor (24 novembre 2026)

**Symptôme :** dans House of the Dead 2, le viseur rouge passe parfois derrière un zombie ou une tour.

**Cause :**
- Le viseur est un sprite de la liste transparente, envoyé en premier, avec la profondeur la plus proche (1/w = 2,5 ; image 3120, polygone n° 358, `pcw=A2000009 tsp=949004D2`).
- Les ennemis et une partie du décor de ce jeu sont eux aussi dans la liste transparente, envoyés après le viseur.
- Depuis le 10/11, le moteur dessinait toujours les transparents dans l'ordre d'envoi : c'est ce que V-Rally 2 attend pour son panneau de choix de voiture.
- La PowerVR2 a pourtant deux modes, choisis par le jeu dans `ISP_FEED_CFG` (0x005F8098), bit 0 : 1 = pré-trié (ordre du jeu), 0 = tri automatique par profondeur.

**Correction :** `pvr2_render.c` trie la liste transparente (`sort_translucent`, du plus loin au plus proche) seulement en tri automatique, et garde l'ordre du jeu en pré-trié. Une ligne de journal indique le mode choisi : `[PVR2] transparents : …`.

**Vérifié :** House of the Dead 2 choisit `ISP_FEED_CFG=00800408` (tri automatique). Avec la correction, le viseur est complet (172 pixels) sur toutes les images testées ; avant, on en voyait 14 à 139 pixels. **Non vérifié :** V-Rally 2.

### Traits clairs autour des halos : bords des textures (24 novembre 2026)

**Symptôme :** dans Rayman 2, de fines lignes en croix et en carré autour de certains halos (les Lums bleus de la cellule de Globox).

**Cause :** le miroir (TSP 17-18) et le blocage (TSP 15-16) étaient appliqués à la coordonnée de texture, puis la carte lissait une texture « répétée ». Au bord et à la jointure du miroir, le lissage mêlait le côté opposé de l'image : le bord sombre d'un quart de halo récupérait le centre lumineux. Les textures bloquées avaient de même un liseré à gauche et en haut.

**Correction :** le nuanceur lit lui-même les 4 texels voisins (`lire_texture`, `texelFetch`) et applique à chacun la règle de la carte : répéter, refléter ou bloquer. La règle de Crazy Taxi est gardée : en mode bloqué, une coordonnée négative reste répétée. Le filtre (point par point ou bilinéaire) passe par l'uniforme `uFiltre`.

**Vérifié :** Rayman 2, partie automatique jusqu'à la scène des Lums (image 6150). Ancien moteur : croix et carrés autour de chaque Lum ; nouveau moteur : halos propres.

### L'apprentissage voyage avec le jeu, les jeux compilés suivent le moteur (24 novembre 2026)

- **Apprentissage dans le jeu :** `phantom_dreamcast.build` range dans le jeu compilé l'apprentissage du disque (`apprentissage/profil.json`, `bloc-*.bin`, `disque.txt`) et l'empreinte du moteur (`moteur.txt`, `build_pal_prototype.moteur_empreinte` : sources `dcrecomp`, `pal-prototype`, traducteur, `apprentissage.py`).
- **Reprise à la compilation :** `build_learned` reprend l'apprentissage rangé dans les jeux de la bibliothèque pour ce disque (`reprendre_apprentissage_des_jeux`, `apprentissage.fusionner_paquet`). Rien n'est retiré, et les blocs sont vérifiés par leur nom, qui est leur empreinte.
- **Après chaque partie :** `phantom_dc_autolearn.prepare` remet en place l'apprentissage du jeu s'il manque sur ce PC. Il prépare aussi une version d'essai quand le moteur du jeu (`dreamcast-correction.moteur`, sinon `moteur.txt`) n'est pas celui du compilateur : les corrections du moteur arrivent ainsi dans les jeux déjà compilés.
- **Registre :** chaque correction de ce jour est inscrite dans `erreurs-connues.json`, avec un contrôle relu à chaque compilation.
- **Tests :** `test_apprentissage_voyage.py`, `test_programmes_voisins.py`, `test_pointeurs_entre_programmes.py`.

### Soir du 24 novembre 2026 : Grandia II, tri par objet, films Sofdec, jeu figé

- **Combats de Grandia II :**
  - Symptôme : `[DISPATCH] unresolved call to 0x8C300000 (pr=0x8C3CF064)`. Le programme de combat (380 Ko, chargé en 0x8C300000) n'était pas encore appris sur ce PC.
  - Il a été noté pendant la partie (`partie-20261124-194840`), mais le jeu figé a été tué : la préparation de fin de partie n'a jamais eu lieu.
  - Version d'essai préparée à la main ; le programme de combat y est traduit.
  - **Non vérifié en jouant :** apparition des personnages, choix des attaques, boss.
- **Tri par objet :** `sort_translucent` trie des objets (triangles consécutifs aux mêmes réglages, `meme_objet`) et garde l'ordre des triangles dans chaque objet. Le tri triangle par triangle donnait des bandes dans le cône du point de sauvegarde de Grandia II, qui choisit lui aussi le tri automatique (`ISP_FEED_CFG=00800408`).
- **Films Sofdec :** `sofdec_cinema.py` retrouve mwSfdGetStat par son message (« mwSfdGetStat: handle is NULL ») et enveloppe sa traduction : Start pendant un film = fin normale du film (état 3).
  - Trouvé dans Grandia II (0x8C0279A6, Sofdec 1.31) et dans V-Rally 2 (0x8C207F92, Sofdec 1.21).
  - Absent, comme prévu, de Crazy Taxi 2, Soulcalibur, Dead or Alive 2 et House of the Dead 2.
  - Vérifié sur V-Rally 2 : Start à 12 s termine le film d'intro, et le jeu enchaîne comme à la fin normale du film (vers 103 s). Il recharge son pilote son, puis se bloque dans les deux cas : c'est un autre problème, propre à V-Rally 2.
- **V-Rally 2 choisit lui aussi le tri automatique** (`ISP_FEED_CFG=00800408`). Son ancien problème d'écran de choix de voiture venait du tri triangle par triangle, pas du mode de tri. Écran de choix de voiture non revérifié avec le tri par objet.
- **Tri par objet vérifié sur House of the Dead 2 :** viseur complet (172 pixels) sur les 10 images testées.
- **Commande 40 du lecteur (version) :** `dc_bios.c` répond comme le BIOS, en écrivant seulement dans la mémoire principale. Re-Volt la demande, Grandia II aussi. Ce n'était pas la cause de l'écran noir de Re-Volt.
- **Re-Volt, écran noir : calcul en double précision traduit en simple.**
  - Ce qu'on voyait : le jeu tourne à 60 images/s et dessine deux carrés. Le premier est le logo Acclaim (`INIT/INTRO1.PVR`, bien chargé). Le second est un fondu noir opaque (couleur 0,0,0, alpha 1) qui ne s'efface jamais. Les fausses pistes (tâches à l'arrêt, `threads.c`, tampons d'image occupés) n'étaient que l'attente normale entre deux images.
  - La boucle de l'intro (0x8C0B69E0) avance un minuteur de « temps écoulé » (0x8C136F28), qui restait à 0.
  - Ce temps vient de 0x8C0BA160. Celle-ci lit la minuterie 2 du SH-4 (781 250 Hz, qui avance bien) puis plafonne l'intervalle à fréquence / 10, calculé par la division 64 bits de GCC (0x8C0FAB00).
  - Cette division passe par `__udivsi3_i4` (0x8C0FB088) : `lds.l @r0+, fpscr` met FPSCR.PR à 1, puis `float`, `fadd`, `fdiv` et `ftrc` travaillent en double sur des paires DRn.
  - Le traducteur ne produisait que du simple : 781 250 / 10 donnait 0, chaque image durait 0 et l'intro ne progressait plus.
  - **Correctif :** `static_recompile.py` traduit FADD, FSUB, FMUL, FDIV, FCMP/EQ, FCMP/GT, FLOAT, FTRC, FNEG, FABS et FSQRT avec un test de FPSCR.PR à l'exécution (`SH4_PR`, `sh4_dr`, `sh4_set_dr`, `sh4_ftrc_d` dans `recompiler/sh4_cpu.h`).
  - Il ajoute aussi FCNVSD et FCNVDS, qui étaient ignorées sans bruit.
  - En simple précision, le code produit fait exactement la même chose qu'avant ; seul un test du bit est ajouté.
  - Test : `test_double_precision.py` traduit `__udivsi3_i4` (écrite à la main), la compile et vérifie 781 250 / 10 = 78 125, 0xFFFFFFFF / 3, et la remise de FPSCR.
  - Tout jeu qui fait une division entière avec cette bibliothèque de GCC, ou des calculs en `double`, en profite.
  - Reste connu : `lds ..., fpscr` qui change FPSCR.FR n'échange pas les bancs FR/XF (seul `frchg` le fait). Aucun jeu ne l'a demandé jusqu'ici.
- **Re-Volt, ensuite : branches de `switch` jamais traduites.**
  - Avec la double précision corrigée, l'intro joue (logos Acclaim puis Acclaim Studios). Vers 8 s : `unresolved call to 0x8C0473A0`, puis un appel en 0 et le jeu se fige.
  - Chaque essai d'apprentissage n'en rattrapait qu'une (5 essais, 7 fonctions, et il en restait).
  - Cause : GCC compile ces `switch` en `mova table ; mov.b @(r0,r2),r1 ; extu.b r1,r1 ; braf r1`. Les écarts de la table sont des octets **non doublés**, comptés depuis braf + 4.
  - `_jump_table_targets` doublait toujours les octets : les cibles tombaient à côté. Elle lisait aussi au-delà de la table, dans le code qui la suit.
  - **Correctif :** `_byte_jump_table_targets` lit exactement cette forme :
    - un vrai `braf`, avec le chargement juste après la `mova` ;
    - un octet signé, sauf s'il y a `extu.b` ;
    - la table s'arrête à la première branche qui la suit.
  - Il ne fait qu'ajouter des cibles. `_jump_table_targets` reste inchangée, parce que les jeux qui marchent ont été traduits avec. Ses « tables » lues sur de faux sauts (`bsrf r12`, jusqu'à 111 cibles inventées pour House of the Dead 2) restent donc là.
  - Mesuré sur les programmes de démarrage :
    - 0 cible en plus ou en moins pour Crazy Taxi 2, Dead or Alive 2, Grandia II, House of the Dead 2, Soulcalibur et V-Rally 2 ;
    - 55 branches en plus pour Re-Volt, dont 6 des 10 fonctions qu'il avait apprises une par une.
  - Les 4 autres (0x8C076088, 0x8C08D2C8, 0x8C08E5DE, 0x8C088ABE) viennent d'adresses calculées pendant le jeu ; l'apprentissage les rattrape.
  - Test : `test_tables_switch.py`.
- **Re-Volt installé (25 novembre, avec les deux corrections) :**
  - Construction et remplacement par `install_learned_fix.py` ; l'original est gardé dans `correction-apprentissage/Re-Volt -Europe- -En-Fr-De-Es-It-/avant-correction.exe`.
  - 5 essais d'apprentissage ; le 5ᵉ ne trouve plus rien.
  - Vérifié 90 s, avec Start toutes les 3 s : logos, écran titre en français, puis une course jusqu'au bout du temps.
    - Chronomètre qui tourne, adversaires qui roulent, jusqu'à 9 800 paquets par image.
    - Aucun « unresolved call ».
  - Environ 31 images/s, dès l'écran titre. Cela ressemble à une limite à 30 voulue par le jeu (non comparé à une console).
  - Non vérifié : conduite avec la manette, son, sauvegarde.
- **Contrôle sur House of the Dead 2 :** ancien et nouveau traducteur, mêmes 60 s (Start toutes les 3 s).
  - Images : 2 356 contre 2 353 en une minute.
  - Même nombre d'images lentes (14) et même pire image (3 040 ms, au chargement).
  - Temps du jeu : 59 237 contre 59 242 ms. Aucun « unresolved call ».
  - Même écran titre. Le test de FPSCR.PR (770 dans un seul fichier traduit) ne coûte rien de mesurable.
- **Jeu figé :** `phantom_compiler_game.py` arrête de force le groupe de programmes du jeu 6 s après « Quitter le jeu ». Le groupe se ferme aussi avec PhantomStation (KILL_ON_JOB_CLOSE), si bien que plus aucun son ne reste en fond.
- **Son de Grandia qui sature :** voir « Matin du 25 novembre » ci-dessous.

### Matin du 25 novembre 2026 : son de Grandia II, processeur d'effets (DSP)

- **Moment signalé :** juste après l'intro d'une nouvelle partie, quand Sky lâche Ryudo dans le vide et qu'il crie.
- **Reproduction sans manette :** carte mémoire vide, Start une fois à l'écran titre (vers 33 s), puis rien.
  - Le film va de 40 à 150 s.
  - Ryudo pend sous Sky (« Don't let me go ») à 216,8 s, tombe à 220,7 s, arrive chez les lézards à 224,5 s ; le combat commence vers 239 s.
  - La chronologie est la même d'un essai à l'autre, image pour image : `planche.py` (atelier) met les captures en vignettes avec leur heure.
- **Effet mesuré du DSP sur ce passage (211-232 s) :** niveau −4 à −5 dB, part d'aigus durs (« hf » de l'analyse du son) de 0,20 à 0,04-0,07. Certains bus de Grandia n'ont aucun son direct dans son programme, seulement de la réverbération ; l'ancien rendu les jouait secs et pleins.
- **Écoute :** extraits avant/après dans `ecoute-grandia/`.
  - Pilotage pas à pas possible avec `DCRECOMP_TEST_INPUT_FILE` (un caractère S/A/B/U/D/L/R par appui) et des captures.
- **Ce qui n'est pas en cause (mesuré) :**
  - La sortie finale : pic −1,5 dBFS, 0 échantillon écrêté, 0 trou de sortie.
  - Le décodeur ADPCM. Avec `PHANTOM_DC_ADPCM_TRACE=dossier`, chaque son qui touche ±32767 est copié et redécodé à part : même état exact.
  - Avec la limite 16 bits, l'onde reste centrée ; sans elle, elle dérive (jusqu'à +12 542 de moyenne). Les sommets plats du cri sont donc dans le disque (registre : `dc-adpcm-sature-donnees`).
- **Ce qui manquait : le DSP de la puce son.**
  - Grandia envoie ses bruitages et ses cris au DSP seulement (DISDL 0, IMXL 15), sur les bus 0 à 15.
  - Son programme (128 pas, copié avec `PHANTOM_DC_DSP_REGS`, lu avec un désassembleur d'atelier) fait trois choses :
    - les bus 0-7 vont à des réverbérations et à un mélange gauche/droite ;
    - les bus 8-15 ressortent tels quels, chacun à sa place ;
    - les bus 11, 12 et 13 ressortent en phase inversée.
  - Le moteur rendait tout cela au centre, sec.
  - **Sur l'AICA, le coefficient d'un pas est COEF[numéro du pas]** (pas un champ de l'instruction, comme sur la SCSP).
- **Correctif :** `aica_pcm.c` imite le DSP d'après l'interpréteur de Flycast (`reference-flycast/core/hw/aica/dsp_interp.cpp`) :
  - envoi des voix sur 20 bits (`MIXS`) ;
  - pas avec un retard d'un pas à la sortie de l'additionneur ;
  - anneau en mémoire son. Format 16 bits : **un mot à 0 vaut +0,5**, le zéro s'écrit 0x6000 ;
  - sorties `EFREG` avec EFSDL et EFPAN ;
  - garde-fous : un jeu sans programme DSP garde l'ancien rendu, et `PHANTOM_DC_DSP=0` le force.
- **Constaté sur Grandia :**
  - Pendant le film, le jeu envoie aussi le son stéréo au bus 0. Les sorties 0 et 1 du DSP saturent alors, mais le jeu les coupe lui-même (EFSDL 0 sur les sorties 0-7) : rien ne s'entend.
  - Le jeu change ses coefficients selon la scène.
  - Composante continue au plus 115/32768 ; niveaux du même ordre qu'avant.
- **Contrôles :**
  - `test_aica_dsp.py` : un son passé par le DSP sort au même niveau qu'en direct (4 881 contre 4 882) ; un écho arrive à 100 échantillons au même niveau ; le format de l'anneau est vérifié.
  - Le test du mélangeur, qui attendait encore les valeurs d'avant la marge de mixage, est remis à jour.
  - House of the Dead 2 ne charge pas de programme DSP : identique avec ou sans.
- **Non vérifié :** l'écoute (rien ne remplace l'oreille), Re-Volt et Rayman 2 avec le DSP.

### Son de sélection « glitch » : course au démarrage du pilote son (25 novembre 2026)

- **Signalé après le DSP :** « c'est pire, le son de sélection est glitch ». Journal de la partie : Start a joué `sa=004070`, le bip carré à 262 Hz du pilote son, envoyé aussi au DSP (IMXL 15).
- **Les vrais sons du menu** sont ADPCM : Start `0x019ABA`, curseur `0x018CF8` (IMXL 0, ils ne passent pas par le DSP).
  - Le jeu ne retombe sur `0x4070` et `0x3FAC` (le « bourdon » coupé le 8 novembre) que si sa **table des banques** est vide.
  - Cette table est en `0x14080` de la mémoire son : 0x18000, 0x28000, 0x40000, 0x60000, 0xA0000, 0x80000, 0x120000, 0x20000.
  - Comparé avec `PHANTOM_DC_AICA_RAM` : remplie dans un lancement, à zéro dans l'autre, ainsi que le réglage d'anneau du DSP (0x4344 en 0x13F10).
- **Mécanisme** (sonde `PHANTOM_DC_AICA_WATCH=0x14080`, qui note SH4 avec pc/pr, ARM7 ou G2-DMA) :
  1. le SH-4 remplit la zone de « SEGA » ;
  2. il lance le pilote ;
  3. le pilote efface sa zone (après 3 513 puis 15 812 instructions) ;
  4. le SH-4 écrit la table (routine de copie 0x8C07DC00, appelée vers 0x8C07DC32).
  - Le SH-4 compilé est plus rapide que sur la console, l'ARM7 avance à 2,8 M instr/s d'horloge réelle. Quand la table arrive avant le second effacement (vu à 9 101 instructions), elle est perdue.
  - Le hasard du chronométrage décide : même le coût du DSP suffisait à faire basculer.
- **Correctif :** avance de 65 536 instructions au lancement du pilote (`PHANTOM_DC_ARM7_DEPART`, 0 = aucune).
  - Reproduit puis corrigé en ralentissant l'ARM7 quatre fois (`DCRECOMP_ARM7_HZ=700000`) : sans avance, bips de secours ; avec, la table est écrite après 66 237 instructions et les vrais bruitages jouent.
  - House of the Dead 2 identique ; le pilote de Re-Volt démarre et tourne pareil.
- La coupure de `0x3FAC` (`PHANTOM_DC_MUTE_ALARM`) reste en filet de sécurité.

### « Ça grésille quand il lâche Ryudo » : FTRC sans saturation (25 novembre 2026)

- **Le moment exact :** le joueur a quitté juste après le cri ; le dernier son démarré est le bruitage `0x0C196A`. Le cri lui-même passe par un **flux** : voie 50, anneau `0x1F3F40`, 8192 échantillons, au centre, TL 0, DISDL 15.
  - Sans passer le film d'intro, il arrive à 281-282 s ; c'est après le premier combat contre les lézards, pas à 217 s comme supposé d'abord.
- **`PHANTOM_DC_MIX_TRACE=40000`** détaille le mélange quand il dépasse le seuil. Au cri, il reçoit la voie 50 à −32 768, plus la musique en flux stéréo (voies 48/49, gauche et droite).
- **L'anneau de la voie 50 n'est pas lisse :** écart médian de 4 803 entre voisins, contre 370 pour la musique. Il contient des **−32 768 au milieu des crêtes positives**, 103 sur 8 192 échantillons.
- **Code fautif** (`PHANTOM_DC_WATCH_ZONE=0x0C1B3000:0x5000:0x8000`, tampon de décodage en `0x8C1B3840`) : `0x8C10D660`, un décodeur en virgule flottante (`fmac`).
  - Il convertit chaque échantillon en 16.16 par `ftrc`, puis garde les 16 bits du haut (`shlr16`, `mov.w`).
  - Le SH-4 sature `ftrc` (0x7FFFFFFF, soit +32767). La conversion C du traducteur rendait 0x80000000 sur PC, soit −32 768.
- **Correctif :** `sh4_ftrc_s` dans `recompiler/sh4_cpu.h`, émis par le traducteur pour FTRC en simple précision.
  - Au passage, MAC.W et MAC.L respectent SR.S (saturation 32 et 48 bits). Ce n'était pas en cause ici : SR.S était éteint au moment des écritures.
  - Test : `test_saturations_sh4.py`. Registre : `dc-ftrc-sature`.
- **Fausse piste notée :** chercher `sets` (0x0058) près de `mac.w` dans le binaire ne trouve que du texte (« %X »).
- **Vérifié à l'oreille** par le joueur sur le jeu installé : « c'est réglé ».

### Contrôles de fin de journée (25 novembre 2026)

- **Re-Volt** a été recompilé avec toutes les corrections du jour : DSP, avance du pilote son, `ftrc` saturé, MAC saturés.
  - Aucun nouveau code à apprendre. 90 s de jeu : aucun « unresolved call », 72 sons, 34,5 images/s, 0 trou de son.
  - Le DSP est actif, mais ses sorties restent faibles (±3 500).
  - Le léger débordement de l'écran titre (36-38 s, voie directe `0x10723C` à pleine échelle avec d'autres) existait déjà avant les corrections du son (limiteur : 137 échantillons avant, 105 après).
  - Les secondes « suspectes » de l'analyse sont le « zap » PCM 8 bits du menu (`0x121E14`) : un son bruité par nature.
  - Textes en français : saisie du nom, menu de pause.
- **Grandia II n'existe pas en français sur Dreamcast :** la version européenne, y compris T-17715D-09 vendue en France, a ses textes et voix en anglais. Le moteur annonce déjà le français à la console (`dc_bios_console_language`, français par défaut). Le français n'existe que dans la réédition HD de 2019.

## Codes de triche des versions PAL (26 novembre 2026)

- **Demande du créateur :** uniquement des codes PAL ; aucun de ses jeux n'est en version USA.
- **Sources :**
  - les pages « CDX Cheat Codes » de bucanero.com.ar, avec 118 jeux PAL. Leurs codes sont chiffrés au format CodeBreaker / Xploder DC ;
  - « CodeBreaker all cheats save file 2.8 » (archive fournie par le créateur, venant du forum Dreamcast-Talk) : 36 jeux en version Europe, déjà déchiffrés.
- **Outils :**
  - `codes_cdx.py` déchiffre. Seize graines, deux rotations sur 28 bits selon un état, puis un ou exclusif. L'algorithme suit la description de RetroSven (dépôt `dreamcast-codebreaker-decrypt`, sans licence : réécrit, pas copié).
  - `importer_codes_pal.py` écrit un `.cht` par jeu dans `codes-pal/` : 127 jeux, 1 050 codes, 656 Ko.
- **Règles vérifiées :**
  - L'état repart de 6 **à chaque ligne** d'un code. En le reportant, la 2e ligne de « Infinite Health » de Grandia II tombait faux.
  - Le mot clair vaut `0Taaaaaa` : T = 0, 1 ou 2 pour une écriture de 8, 16 ou 32 bits à `0x8C000000 + aaaaaa`. Les autres types (conditions, copies, code d'activation « (M) ») sont écartés, avec tout le code.
  - Les codes GameShark à valeur chiffrée ont des valeurs en `0x1456xxxx` (par exemple dans Crazy Taxi PAL) : ils sont écartés.
- **Contrôles :**
  - L'exemple publié `154C1517` donne `01162472`.
  - 15 jeux USA comparés au fichier CodeBreaker déchiffré : 101 codes identiques, 5 autres valeurs à la même adresse, 7 absents de la référence mais plausibles, aucun faux trouvé.
  - Grandia II PAL : mêmes adresses que `cheats/grandia_ii_europe.cht`, fait à la main d'après gamehacking.org (argent `14867684`, vie de Ryudo `14869372`).
- **Moteur :**
  - Les lignes consécutives de même nom forment un seul code dans le menu F11, activé en entier (test : `test_codes_pal.py`).
  - Le compilateur cherche d'abord `codes-pal/` (`codes_pal`). « II » vaut « 2 » ; « The » en tête et un pluriel final ne bloquent plus la comparaison approchée.
- **Limites :**
  - Les codes à condition (bouton, valeur) ne sont pas pris en charge.
  - Pour Grandia II, le site ne nomme pas les personnages : leurs variantes sont numérotées (« Max Str 2 »…).
  - Les droits de redistribution des deux sources ne sont pas établis : `codes-pal/` reste local, et rien n'est publié sans l'accord du créateur.
- **Lanceur :** jusqu'ici, un jeu déjà installé puis recompilé ne recevait que son nouveau `dreamcast.exe` dans le dossier de travail (`%LOCALAPPDATA%\PhantomStation\Jeux\<id>`). Son `phantom-cheats.cht` du dossier de travail n'était jamais remplacé. `unique_launcher.cs` le rafraîchit maintenant comme l'intro (`RefreshCachedFile`, comparaison SHA-256).
- **Compilation :** `build_pal_prototype.py` réessaie pendant 10 s le renommage final `result` -> `native`. Sous Windows, il échouait parfois (« Accès refusé ») juste après l'essai d'apprentissage en arrière-plan.
- **26 novembre 2026 :** les 4 jeux de la bibliothèque ont été recompilés avec leurs codes PAL (`install_learned_fix.py`). Le dossier de travail est aligné et l'ancienne version est gardée.
  - Grandia II : 48 codes.
  - House of the Dead 2 : 35.
  - Rayman 2 : 4.
  - Re-Volt : 2.
  - Essai automatique de Grandia II : le menu F11 s'ouvre (« 1/48 »). « Infinite Cash » écrit 99 999 999 en `0xE2DCE4`. L'effet en jeu reste à vérifier par le joueur.

## Jeux sur plusieurs disques (26 novembre 2026)

- **Demande du créateur :** les disques d'un même jeu sont compilés ensemble, en un seul jeu, sans rien écarter.
- **Disques vérifiés :** sur ses 4 jeux à plusieurs disques (Alone in the Dark TNN, Code Veronica, Shenmue, Shenmue II), tous les disques ont le même `1ST_READ.BIN`.
  - `phantom_dreamcast.build(..., autres_disques=[...])` vérifie que le programme est identique, compile celui du disque 1 et range `disque-2.chd`… `disque-8.chd` dans le jeu.
  - La limite de 4 Gio du fichier unique reste vérifiée. Shenmue II avec 4 disques fait environ 2,5 Go.
- **Moteur :**
  - `hal/dc_disques.c` : F4, ou la lettre « C » dans `DCRECOMP_TEST_INPUT_FILE`, passe au disque suivant. Le BIOS répond « plateau ouvert » (6) à GetDrvStat pendant 1,5 s, puis le disque suivant est en place (`pal_chd_switch_stream`). L'ancien disque reste si le nouveau est illisible.
  - `generic_main.c` prend `boot.bin disque.chd [disque-2.chd …]`.
  - Le lanceur passe tous les disques. `unique_launcher.cs` extrait les disques manquants dans un dossier de travail déjà prêt.
- **Contrôles :**
  - `test_multi_disques.py` : états du plateau, et lecture réelle de l'IP.BIN qui passe de « 1/2 » à « 2/2 » puis revient.
  - Alone in the Dark compilé avec ses 2 disques en 351 s.
- **Essai en jeu :**
  - Sans F4, 60 s normales.
  - Avec F4 pendant l'intro, le changement a lieu, puis le jeu se fige 6 s plus tard : il ne s'attendait pas au plateau ouvert (une vraie console reviendrait au menu).
  - F4 est donc à utiliser seulement quand le jeu demande le disque suivant. Ce moment-là n'a pas pu être atteint en essai : il n'est pas vérifié.
- **PS2 :** toujours un disque par jeu, les autres sont signalés dans le mode dossier.

## Compilation figée : fonction géante et programme orphelin (26 novembre 2026)

- **Symptôme :** le lot (mode dossier) est resté bloqué plus de 4 h sur Dino Crisis (France), sans message. Un `clang.exe` orphelin restait à 0 % de processeur, impossible à fermer ; Windows avait signalé RADAR_PRE_LEAK_64 pour clang-22.exe à 12 h 45.
- **Cause 1, la compilation :** `impl_8C0FE494`, une fonction à 5 622 entrées, fait 9 Mo de C (`game_code_011.c`, 15 Mo).
  - `-O1` : plus de 10 min mesurées. La passe d'inlining bloquait (relevé avec `-mllvm -opt-bisect-limit=-1`), puis `memcpyopt` même avec `-fno-inline`.
  - `-O0` : 14 s, 2,9 Go.
- **Correctif 1 :** `static_recompile.py` range toute fonction de plus de 1 Mo seule dans `game_code_NNN_lourd_ADR.c` (listée dans `compilation-legere.txt`), compilée en `-O0 -g0` (`pal-prototype/CMakeLists.txt`).
  - Ses sauts terminaux deviennent des `musttail`, de vrais sauts même en `-O0`.
  - `musttail` exige la même signature : les `impl_` y prennent donc leur entrée dans `phantom_entree_lourde`, et les portes d'entrée sautent aussi.
  - Vérifié sur le fichier réel : 6 100 `musttail`, 5 883 `jmp` ; aucun saut terminal n'est resté un `call` (716 vrais appels dans la source, 559 `call` vers des cibles extérieures).
- **Cause 2, le blocage :** au délai dépassé, `run_command` n'arrêtait que cmake. Le clang orphelin gardait la sortie ouverte, et la lecture attendait sans fin.
- **Correctif 2 :** job Windows `_Descendance` : toute la descendance est arrêtée et l'erreur remonte.
  - Le mode dossier retente un jeu en échec une fois, en fin de liste.
  - Compilation C sur le nombre de cœurs choisi sur l'écran de création (`coeurs.py`, `compile_jobs`).
- **Suivi :** tests dans `test_compilation_lourde.py`. Registre : `dc-fonction-geante-clang` et `dc-commande-orpheline`.

## Compilation deux fois plus rapide : fichiers stables (27 novembre 2026)

- **Constat :** dans le lot du 26/11, South Park Rally a pris 28 min, avec 6 compilations complètes du C (une avant les essais, puis une après chacun des 5 essais).
  - Une fonction découverte décalait tous les paquets de 500 fonctions suivants.
  - Tous les fichiers incluaient `game_functions.h`, qui change à chaque fonction ajoutée.
  - `sync_tree` ne copiait pourtant que les fichiers changés : presque tous l'étaient.
- **Correctif :** `--stable-files` (`static_recompile.recompile_stable`), utilisé par l'apprentissage (`build_learned`, `LEARNING_OPTIONS`).
  - Un fichier se termine après une fonction dont l'adresse mélangée tombe sur 1 sur 128 (`stable_boundary`), au plus 512 fonctions.
  - Il porte le nom de sa dernière fonction (`game_code_8C0123A0.c`, le dernier `game_code_fin.c`).
  - Chaque fichier déclare seulement les fonctions qu'il nomme (`own_declarations`), sans `game_functions.h`.
  - Les blocs appris gardent le nom de leur fichier (`game_code_L<clé>_<nom>.c`). Leurs fonctions géantes sont ajoutées à `compilation-legere.txt`, que CMake relit (`CMAKE_CONFIGURE_DEPENDS`).
  - Les profils écrits à la main (Crazy Taxi, House of the Dead 2, Grandia II) gardent l'ancien découpage pour leur programme principal.
- **Mesure :** South Park Rally, première compilation (apprentissage vide, 15 cœurs) : 14 min 30 au lieu de 28 min.
  - Compilation complète : 2 min 46.
  - Recompilations après les essais : 6 à 11 s chacune (au lieu d'environ 3 min).
  - Les 5 essais du jeu, environ 1 min 40 chacun, font maintenant plus de la moitié du temps.
- **Suivi :** tests dans `test_fichiers_stables.py`.

## Jeux recompilés qui plantent au bout de 4 s : point de reprise périmé (1er décembre 2026)

- **Constat :** 102 Dalmatiens, recompilé avec le moteur du 01/12, s'arrête au bout de 3 à 4 s, sans image.
  - Journal : `new thread 10 entry 8C050DA2 stack 8C436B78`, puis `unresolved call to 0x00000001` et `[FATAL] guest thread 8C0245FC cannot continue`.
  - La version installée (compilée le 27/11) marche : menu, niveau, son.
- **Recherche :** une copie du moteur (`test-local/dc-moteur-essai`, effaçable) avec des interrupteurs `ESSAI_*` pour retirer un à un les changements du 30/11 et du 01/12.
  - `threads.c` du 27/11 avec le traducteur actuel : le démarrage repasse.
  - Retirer seulement l'expiration des portées, le nouveau retour de tâche ou le redémarrage adopté : toujours le plantage.
  - `PHANTOM_DC_THREAD_TRACE` montre la cause.
- **Cause :** le gestionnaire de tâches de 102 sauvegarde son contexte, toujours depuis la pile 0x8C436B78 et pour reprendre en 0x8C050DA2, dans le tampon de chaque tâche (tâche + 4).
  - Il le fait depuis la fibre principale, puis depuis la tâche 9, née d'une interruption.
  - Depuis le 30/11, `phantom_setjmp_slot` garde un point par (tampon, pile, retour, fibre), pour le tampon partagé du planificateur de Capcom.
  - `resume_point` rendait le premier point de la table pour cette pile et ce retour : celui de la fibre principale, périmé, que `phantom_stack_switched` écartait.
  - La reprise devenait une fausse tâche, qui remontait ses retours jusqu'à l'adresse 1.
- **Correctif :** `threads.c` numérote chaque sauvegarde (champ `saved`) ; `resume_point` rend la plus récente.
  - Les autres changements (portées, retours suivis, redémarrage adopté, points de reprise après chaque appel) restent.
  - Test : `test_setjmp_scratch.py`, cas `newest`. Les 43 tests des tâches et reprises passent.
- **Vérification :** 102 recompilé avec le moteur complet : intro, menu, Nouvelle partie, niveau, son, sans gel.
  - Les mélanges partiels (ancien `threads.c` avec le nouveau traducteur, ou l'inverse) se figent au chargement du niveau. Garder les deux ensemble.
- **Entrée :** `dc-reprise-plus-recente` dans `erreurs-connues.json`.

## Recompilation des jeux en échec, VMU et fenêtres apprises (1er décembre 2026)

- **Test des 40 jeux installés :** chaque jeu est lancé caché, 70 s, avec Start et A de temps en temps (`tester_menus.py` dans le scratchpad).
  - Résultat : 19 au menu ou en jeu avec le son, 5 au menu avec un défaut, 16 sans démarrage.
  - Presque tous les échecs avaient été compilés le 26/11, avant la prise en charge de leur démarrage (Windows CE, copies de démarrage, programme remplacé, vecteur BIOS 0x8C0000C0).
- **Recompilés avec le moteur corrigé (`install_learned_fix.py`, ancien fichier gardé) :**
  - Démarrent maintenant : Dino Crisis, F355, Chicken Run, Shenmue, Shenmue II, GTA2 (s'arrête sur le code parental de la notice) et South Park Rally (son retrouvé).
  - Démarre, mais à 6 images/s : Sega GT.
  - Encore en échec :
    - Jet Set Radio : le code appris en 0x8C0B18xx ne correspond plus à la mémoire au moment de l'appel ;
    - Toy Commander : pointeur corrompu, écritures dans la zone UTLB ;
    - Tony Hawk 2 : appels à 0 ;
    - Quake III : MMU ;
    - les 5 jeux Windows CE : Sega Rally 2, Nightmare Creatures II, les 3 Tomb Raider. Ils démarrent, mais il faut la MMU et le système Windows CE.
- **VMU :** le descripteur annonce mémoire, écran et horloge.
  - L'écran (BWRITE fonction 4) n'était accepté qu'avec `DCRECOMP_TEST_FULL_VMU`, et le bip (SETCOND fonction 8) jamais.
  - Shenmue écartait alors la carte : « Commencer un jeu sans VM ? ».
  - `dc_hardware.c` accepte maintenant les deux ; GETCOND horloge rend les boutons relâchés.
- **Fenêtres apprises en double :** voir `dc-fenetres-apprises-doublons`.
  - `Learned.compact_windows` fusionne les blocs de même confiance dont la partie commune est identique : fenêtres ordinaires entre elles, fenêtres « programme » (autour d'un programme rechargé) entre elles.
  - La pile change d'une capture à l'autre : jusqu'à 0,5 % d'octets différents sont tolérés, jamais dans les 256 octets qui suivent une cible (`_meme_memoire`).
  - Rainbow Six passe de 77 à 6 blocs (de 28,6 à 2,3 Mo) ; sa compilation produisait un exécutable invalide (table de 288 Mo de C).
  - Unreal Tournament (2) passe de 62 à 5 blocs, Jet Set Radio de 68 à 6.
  - Des programmes différents à la même adresse (boss) gardent leurs blocs séparés.

## Apprentissage à deux rythmes, outils d'atelier, Tony Hawk 2 (2 décembre 2026)

- **Deux rythmes de touches :** `apprentissage.RYTHMES_TOUCHES`. Quand un essai au rythme rapide ne trouve rien, `build_learned` fait un essai au rythme lent avant de conclure. Voir `dc-apprentissage-un-seul-rythme`.
- **`install_learned_fix.py` :**
  - retire le jeu laissé par une correction précédente (déjà dans la bibliothèque) ;
  - efface le nouveau une fois installé ;
  - raccourcit le dossier des titres longs.
  - Avant, un « ... (2).exe » dépassait la limite des chemins (CS2021).
- **Ateliers :**
  - `PHANTOM_DC_APPEL_NUL=1` (répartiteur) : lors d'un appel à une adresse < 0x1000, affiche les registres et ce qu'ils désignent (table virtuelle et ses 8 entrées).
  - `DCRECOMP_WATCH_APRES_MS` : ne note les écritures de `DCRECOMP_WATCH` qu'après ce délai.
  - Les lignes `[WATCH]` donnent aussi pc et pr.
- **Tony Hawk 2 (pas encore corrigé) :**
  - L'objet 0x8C339F58 (48 octets, en BSS) est effacé (0x8C040D4E puis memset 0x8C163D38) et reconstruit (vtable 0x8C0590EC, 0x8C040CEC) à chaque changement de mode.
  - Une autre tâche (pile 0x8C334AB8) s'en sert pendant ce temps : 0x8C027978 → 0x8C027906 appelle sa table virtuelle nulle. Puis memcpy 0x8C034B18 copie jusqu'à 0x19000 octets à une adresse fausse, ce qui écrase la pile et mène à des appels en 0x8C00FA00.
  - C'est l'ordre des tâches qui est en cause, pas la traduction.
- **Fausse piste notée :** `[ABI] ... clobbered r12 ... -> 0000B06E` (bibliothèque du système de fichiers du disque) apparaît dans tous les jeux, y compris ceux qui marchent.
- **Toy Commander (pas encore corrigé) :**
  - Ses écritures « UTLB » (0xF66E310D…, adresses impaires) ne règlent pas la MMU : 0x8C014A9A remplit des structures dont l'adresse vient d'une table de décalages lue en 0x8C01A560.
  - Le jeu ne lit sur le disque que le descripteur (FAD 45166), la racine (45170) et la table des chemins (45168), plusieurs fois, jamais un fichier.
  - La recherche de fichier de sa bibliothèque disque échoue, et la suite travaille sur des données vides.
  - Le disque est sain : la racine tient sur 1 secteur (20 fichiers, dont MENU.GHQ, GUTH.LST, AUDIO64.DRV).
  - Les adresses perdues 0x8C0BE408 et 0x8C0C408C sont l'entrée de son gestionnaire d'exceptions.
- **Shenmue II :** avec le second rythme, le code 0x8C348000 est appris ; le jeu passe le titre et joue son introduction en 3D.
- Les relevés `[UTLB]` donnent aussi l'adresse écrite, pc et pr.
  - Test : `test_fusion_fenetres.py`.

## MMU et Windows CE : défauts de page, appels système, modules de l'image (2 décembre 2026)

- **Point de départ :** les 5 jeux Windows CE (Sega Rally 2, Nightmare Creatures II, les 3 Tomb Raider) s'arrêtaient au premier défaut de TLB (`[MMU] miss ... exception/retry unavailable`).
  - Quake III n'est pas concerné : son chargeur ne fait que vider la TLB ; il échoue parce que le code traduit du chargeur sert encore après le rechargement du programme en 0xAC010000 (appels à 0x60000000, 0xFFFFFF0F depuis 0x8C02489E).
- **Le système de Sega Rally 2 :** noyau « Windows CE Kernel for Hitachi SH » du 13/08/1998, VBR 0x8C012110.
  - Défaut de TLB en 0x8C012510 : lit TEA, parcourt la table des sections, écrit PTEL et PTEA, LDTLB, RTE. Il travaille dans le banc 1 (r7 = 0xFF000000, r4 = KData 0x8C144000).
  - Chemin général en 0x8C012210 : appels système (adresses impaires 0xFFFFxxxx), puis 0x8C0122F8 pour les autres exceptions.
  - Interruptions en 0x8C012710 : lit INTEVT par `mov.l @(40,r7)`.
  - Page noyau virtuelle 0x5800 -> physique 0x0C145800 (1 Ko), avec les routines Interlocked en 0x5B80-0x5BFF.
- **Correctifs dans le moteur (`sh4_cpu.c`) :**
  - `mmu_exception` (branché par `sh4_mmu_exception_hook`, hors du bloc des primitives que `test_mmu.py` extrait) : TEA, PTEH.VPN et EXPEVT posés, gestionnaire du jeu appelé (VBR+0x400, ou VBR+0x100), puis la traduction est refaite. 4 essais au plus ; refusé si SR.BL est levé ou sans modèle P4 exact. Relevé : `PHANTOM_DC_MMU_TRACE=1`.
  - Exceptions imbriquées acceptées quand SR.BL est à 0 hors interruption : le noyau traite ses appels système dans son gestionnaire (SR remis à 0x40008000), et ses services font d'autres appels et des défauts de page.
  - Retour d'appel système par saut : pour un appelant en mode noyau, le noyau appelle le service dans son gestionnaire (`jsr @r0` en 0x8C012292) puis saute à l'adresse de retour (`jmp @r0` en 0x8C0122B0), sans RTE. Les appels en cours sont notés (`g_api`) ; le saut au répartiteur les termine sans rien exécuter.
  - Un service inconnu atteint par la reprise d'un appel est passé comme tout appel inconnu (`sh4_unresolved_count`, incrémenté par le répartiteur généré).
  - Exceptions ouvertes gardées par tâche sous Windows CE (`sh4_irq_vectors`, `threads.c`) : la première tâche démarre par un RTE au milieu d'une exception, et la fibre de départ y reste.
  - Relevé d'atelier : `PHANTOM_DC_EXC_TRACE=n` (entrées et sorties d'exception, profondeur, exceptions ouvertes).
- **Interruptions :** `generic_main.exception_irq` ne prenait le chemin complet (INTEVT, banc 1) que pour un vecteur appris. Pour Windows CE, un vecteur traduit avec le programme compte aussi (`sh4_is_translated`, dans la table de répartition générée). Sans cela, le gestionnaire lisait INTEVT en 0x29 ou 0x2C.
- **Apprentissage :** `learn.c` traduit la cible par la TLB quand la MMU est active. Avant, 0x5B90 était pris pour une adresse physique en mémoire basse, et rien n'était appris.
  - Conséquence observée avant le correctif : l'allocateur du noyau (0x8C026DE8) recevait son propre r0 au lieu d'un bloc, écrivait dans son code, et passait ensuite pour un « programme remplacé ».
- **Modules de l'image (`wince_boot.module_entries`) :** l'image ROM a un en-tête ROMHDR (en 0x8C141E38 pour Sega Rally 2, sans signature « ECEC ») et 24 modules XIP.
  - Pour chacun : point d'entrée, exports, littéraux du code et mots des sections de données en clair qui désignent son code. Cela donne 5129 entrées pour Sega Rally 2.
  - Les sections marquées 0x2000 sont compressées (.data, .pdata) : non lues. Les tables de services de filesys et gwes y sont, et l'apprentissage les trouve une à une.
  - Test : `test_wince_modules.py`.
- **Adresses de code constantes sous `--relocatable` :** PR d'un bsr/jsr/bsrf, base de braf/bsrf et relais de `dynamic_stubs` reçoivent `+ sh4_reloc`. Le code des modules est traduit à sa place physique, et une tâche en mode utilisateur ne peut pas sauter à une adresse P1.
- **Boucle d'apprentissage :** au-delà des 5 essais, `build_learned` en refait tant qu'un essai trouve du code (40 essais et 20 minutes au plus). Un essai d'un jeu Windows CE prend environ 40 s, compilation comprise.
- **Tests :** `test_mmu_exceptions.py` (9 cas), `test_wince_modules.py` (5) ; harnais de Codex complétés (`probe_fibers.py`, `fixtures/scopes/*.c`, `fixtures/mmu/mmu_dispatch.c`, `fixtures/learned_signatures/dispatch.c`, `test_replaced_boot.py`).
- **Résultat sur Sega Rally 2** (18 essais d'apprentissage, environ 12 min) :
  - avant : arrêt en 6 s au premier défaut de TLB ;
  - maintenant : 16 tâches sur plusieurs processus, lecture du disque par le pilote GD-ROM de Windows CE (LBA 45166, puis 546700), pilote son lancé dans l'ARM.
  - Toujours aucune image : le pilote GD-ROM envoie les commandes BIOS 38 et 39 (DMAREAD_STREAM_EX et PIOREAD_STREAM_EX, lectures en flux), que `dc_bios.c` ne connaît pas encore (« unhandled command »).
  - C'est la prochaine étape pour les jeux Windows CE.

## Windows CE : lectures GD-ROM en flux, retours d'appel système, piles réutilisées (2 décembre 2026, suite)

- **Lectures en flux (`pal-prototype/dc_bios.c`) :** le pilote GD-ROM de Windows CE (wsegacd.dll, code en 0x8C098000 chez Sega Rally 2) lit en flux dès que son tampon n'est pas d'un seul tenant.
  - Commandes 38 (DMAREAD_STREAM_EX) et 39 (PIOREAD_STREAM_EX), paramètres { FAD, secteurs, 0 }.
  - Le pilote appelle l'entrée GD2 (0x8C0010F0) directement, et attend que GetCmdStat rende 3 (STREAMING).
  - DMA : REQ_DMA (6 : r4 = requête, r5 -> { destination physique, octets }), puis sa tâche attend la fin de DMA G1, demande CHECK_DMA (7) et lance le morceau suivant.
  - PIO : SET_PIO_CALLBACK (11), puis CHECK_PIO (13) et REQ_PIO (12) dans 0x01DB1878 ; son rappel 0x01DB55F0 rappelle la même fonction après chaque morceau.
  - Le BIOS appelle ce rappel en boucle, pas en récursion. GetCmdStat rend 2 quand tout est transféré.
  - Relevé : `PHANTOM_DC_GD_TRACE=1`. Test : `test_gdrom_flux.py`, qui reprend le harnais de `test_bios_gd2.py`.
  - Résultat : Sega Rally 2 charge son exécutable (FAD 546700, 284 secteurs en PIO, vers 0x0C011000).
- **Retours d'appel système entre tâches :** une marque de retour par saut restait en suspens quand les répartiteurs traversés changeaient de fibre. `phantom_stack_switched` ne cherche plus de changement de tâche pendant la remontée (`sh4_api_return_pending`).
  - Relevé : `PHANTOM_DC_API_TRACE=1`.
- **Retour imbriqué :** un service appelé directement par le noyau fait un appel système (0xFFFFFE01) dont le retour saute chez l'appelant de l'appel extérieur. La suite du gestionnaire ne doit pas s'exécuter.
  - Chaque appel garde un contexte natif (`api_ctx_save` / `api_ctx_jump`, les mêmes que threads.c), et un retour vers un appel plus extérieur de la même fibre y remonte d'un coup.
  - L'état est rétabli à l'arrivée ; threads.c périme ses points de reprise plus bas (`sh4_native_unwind_hook`).
  - Test : `test_api_retour_imbrique.py`.
  - Symptôme d'avant : ServerCallReturn (0x8C015B70) trouvait la tâche sans cadre et levait 0xC0000005 en boucle.
- **Piles réutilisées :** Windows CE réutilise la pile d'une tâche terminée (tâches 6, 8, 9, 12, 19, 21 sur 0x0205FEF0). Sous Windows CE, threads.c reprend la tâche garée le plus récemment sur une pile et abandonne les autres (`sh4_wince_threads`).
  - Avant, une fibre morte était reprise ; elle finissait par « n'avoir plus rien à exécuter » et s'endormait pour toujours, ce qui figeait toutes les fibres.
- **Relevés ajoutés :**
  - `PHANTOM_DC_MMU_TRACE=n` (nombre réglable) ;
  - registres au moment d'un défaut que le gestionnaire ne rend pas ;
  - derniers appels avant un arrêt MMU (`sh4_mmu_fatal_hook`, dans generic_main.c).
- **Où en est Sega Rally 2 :** le moteur ne s'arrête plus et ne se fige plus. Il crée 21 tâches, charge l'exécutable du jeu, et son pilote CD interroge l'état du lecteur chaque seconde (commande 36).
  - Mais le processus du jeu (emplacement 0x0C) ne démarre pas son fil principal. Le fil principal du processus 0x0A (tâche 20) attend dans un appel de platutil.dll (retour 0x01DE24FE) et n'est jamais réveillé.
  - Toujours aucune image. Prochaine piste : quel événement attend la tâche 20 (interruption non transmise, minuterie, fin de commande GD).

## Windows CE : le processus du jeu démarre (2 décembre 2026, soir)

- **Lire l'état du système :** `PHANTOM_DC_RAM=fichier` garde la mémoire principale en fin de partie. C'est aussi vrai à la fermeture forcée d'un essai, par `platform_fermeture_forcee_hook`, car `_Exit` saute les fonctions `atexit`.
  - `scratchpad/wince_ram.py` traduit les adresses virtuelles par la table des sections (KData 0x8C145800, sections en +0xA0, blocs de 64 Ko, pages en +12).
  - Table des processus de Sega Rally 2 en 0x8C14B6C0 (éléments de 0x9C octets) : 0 NK.EXE, 1 filesys.exe, 2 gwes.exe, 3 wdevice.exe, 4 lanceur (emplacement 0x0A), 5 jeu (0x0C).
  - Tâche : processus en +0x0C, dernière erreur en +0x38.
- **Fausse piste :** la tâche « bloquée dans platutil.dll » était dans ExitThread (exports de coredll, lisibles dans l'image) : c'est la fin normale du lanceur.
- **Cause réelle :** la tâche principale du processus du jeu portait l'erreur 1117 (ERROR_IO_DEVICE).
  - Le pilote (wsegacd.dll, 0x8C09C2xx) traduit l'état 0xC0000185 en 1117. Il pose cet état quand GetCmdStat répond 0 pour une requête qu'il attend.
  - Il demande deux fois l'état d'un flux fini. Correctif : un flux fini répond COMPLETED jusqu'à la commande suivante (`dc-gdrom-flux-termine-une-fois`).
  - Le rappel PIO ne doit pas arriver pendant le REQ_PIO lancé par le pilote lui-même (`dc-gdrom-rappel-pio-trop-tot`).
- **Résultat :** le processus du jeu démarre (tâche 22, pile 0x0C15FEB4) et charge ses DLL par d'autres lectures en flux (PIO et DMA).
  - Le jeu tourne en mode utilisateur (SR = 0x00008000).
  - Son code (exécutable vers 0x0CE6xxxx, DLL vers 0x0CD4xxxx en physique) est appris à sa place physique.
- **Code appris atteint par la MMU :** le répartiteur calculait `sh4_reloc` avant de chercher dans le code appris, et le laissait à 0. Ce code tournait alors avec ses adresses P1 (lecture de littéral en 0x8CE0480C refusée en mode utilisateur). `apprentissage.patch_dispatch` le calcule aussi pour le code appris.
- **Point ouvert :** les pages du code chargé du disque ne sont peut-être pas dans l'ordre en mémoire physique (0x01C52554 → 0x0CD52554, mais 0x01C44EDC → 0x0CD4CEDC). Une traduction linéaire de la mémoire physique se tromperait alors au passage d'une page. Relevé : `PHANTOM_DC_LDTLB_TRACE=1` (chaque page chargée dans la TLB).

## Reprise après Claude : audit avant publication (2 décembre 2026)

Travail réalisé dans le projet du **Bureau / Dossier IA**. Aucune copie de jeu ou
de projet n'a été créée dans Documents. Aucune nouvelle publication GitHub ou
réponse à Recompendium pendant cet audit. Les changements de Claude restent la
base utilisée ; aucun ancien moteur n'a été réinstallé.

### Défauts reproduits puis corrigés

- **Sauts locaux relocalisés :** BRAF/JMP calculaient un PC virtuel puis le
  comparaient aux labels physiques. Comparaison dans les coordonnées de la
  traduction, sans modifier le PC invité. Deux writers, O0/O1/O2, bras locaux,
  délais, sorties externes et BSRF/PR contrôlés dans `test_relocation_branches.py`.
- **SHAD/SHLD :** les comptes négatifs inférieurs à -32 étaient traités comme un
  décalage complet. Le SH-4 utilise les cinq bits bas ; les multiples négatifs
  de 32 sont un cas séparé. `test_shift_counts.py` : **122 880 cas par niveau
  O0/O2**, tous couples de registres, alias et extrêmes inclus.
- **STS.L/STC.L pré-décrémentés :** le registre de pile était modifié avant
  l'écriture et donc avant une faute mémoire. Calcul de l'adresse, écriture,
  puis validation du registre. `test_control_predecrement.py` : **1 280 cas par
  niveau O0/O2**, registres système/contrôle et banques compris.
- **Flux GD-ROM :** InitSystem annule aussi le flux et son rappel ; les tailles
  non représentables sont refusées ; une erreur de lecture reste visible avec
  le nombre exact d'octets copiés et sans fausse fin DMA ni rejeu partiel.
- **Recyclage de requêtes :** la fin ou l'erreur d'un vieux flux ne modifie plus
  le slot d'une nouvelle commande après 64 requêtes intermédiaires.
- **Annulation de rappel :** ABORT_COMMAND et SET_PIO_CALLBACK(0) sont traités
  avant la livraison d'un rappel différé. Celui qui est retiré ne continue plus
  une lecture abandonnée. Les routes GD2, flux et statuts totalisent **26 tests
  synthétiques réussis** après ces changements.
- **Interface hors DC :** les appels Win32 mutateurs d'hébergement/redimensionnement
  sont exécutés par un worker unique. Le thread Tk continue à traiter Quitter ;
  les résultats d'une ancienne session sont ignorés. **12 tests** de fermeture
  passent, dont fenêtre simulée bloquée et isolation native du job. Le couplage
  natif créé par SetParent subsiste : ces tests ne prouvent pas tous les scénarios
  réels de gel Windows. Le chemin Dreamcast séparé reste conservé.
- **Lanceur compatible PS2 :** l'import Dreamcast masquait `build_stub` et faisait
  échouer la branche PS2 avec UnboundLocalError. Import aliasé.
- **Son optionnel (mis à jour le 03/12) :** les six sons d'origine sont conservés
  et actifs par défaut, avec la case activer/désactiver. La sélection personnelle
  reste facultative. Le cache hache et intègre le même instantané
  WAV, même si les préférences changent pendant la préparation. L'aperçu Dreamcast
  choisit sa propre console. **20 tests** audio/cache/routage passent, dont une
  course reproduite sur les six consoles. Un EXE lancé directement garde sa
  ressource sonore ; les lanceurs régénérés dans PhantomStation suivent le réglage.
  Le modèle partagé des aperçus respecte aussi le choix via l'environnement.
  `unique_stub.exe` a été reconstruit avec le son PS1 d'origine ; son vrai code
  a été contrôlé par réflexion sans fenêtre ni lecture audio (absent/0/1).

Référence primaire pour les instructions de décalage et l'ordre de validation
des stores : [code SH-4 de Flycast](https://github.com/flyinghead/flycast/blob/master/core/hw/sh4/interpr/sh4_opcodes.cpp).
Le registre `erreurs-connues.json` conserve les 43 entrées antérieures et ajoute
22 défauts avec leur contrôle. Les vérifications synthétiques ne sont pas des
certifications de jouabilité.

### Vérifications et état de Sega Rally 2

- Suite Dreamcast : **290 tests, aucun échec ni erreur, 5 ignorés**, puis contrôle
  GD-ROM complété avec les deux régressions d'annulation ci-dessus.
- Suite `tests/` : **41 tests réussis**. Les deux copies du test de fermeture sont
  synchronisées. Les anciens harnais incompatibles avec les nouvelles interfaces
  ont été adaptés, sans annuler les choix de moteur de Claude.
- La dernière compilation de Claude était terminée après 17 essais. Un nouvel
  essai de ce binaire avant les corrections ci-dessus n'a pas donné d'image.
  Il atteint encore des callbacks virtuels à d'autres physiques (01C52554 →
  8CD49554 et 01C44EDC → 8CD43EDC). Les clés exactes du tableau appris peuvent
  empêcher sa réutilisation si les pages changent de place. Aucun choix arbitraire
  d'une fonction par courte signature n'a été ajouté.
- **Une seule reconstruction ciblée de Sega Rally 2 s'est terminée**, après
  10 essais d'apprentissage et 1 280,6 s, dans `work/reprise-20261202`, sans
  installer ni remplacer le jeu personnel. Les autres jeux ne sont pas recompilés.
  L'essai du résultat s'arrête encore sur une faute MMU à 01BD7FB0 et des appels
  manquants. **La jouabilité de Sega Rally 2 n'est pas corrigée ni validée.**
  Résultats : `sr2-construction-etat.json` et `sr2-verification-corrigee.json`.

### Audit complémentaire : provenance disque et identité du code

- Les six callbacks rejetés à chaque essai SR2 sont acceptables comme code
  disque, mais classés `fenetre`. Les copies PIO des lectures en flux ne
  déclaraient pas leur provenance. Le writer la déclare maintenant pour les
  seuls octets écrits, avec leur physique réel après traduction MMU.
- Le chemin PIO classique pouvait aussi copier à une mauvaise adresse physique
  quand sa VA ressemblait à de la RAM. Il partage maintenant le même writer,
  en distinguant PIO virtuel et DMA physique. Deux échecs ont été reproduits
  avant correction : provenance perdue et copie incorrecte.
- Des centaines de petits morceaux chassaient le début du code de l'historique
  de 256 lectures. Les morceaux adjacents sont regroupés (4 Mo maximum par
  enregistrement), sans joindre de trou. Les octets copiés avant une faute
  restent enregistrés avant l'écriture suivante qui peut dérouler la pile C.
- `test_pio_learning_origin.py` : **13 tests natifs réussis**, BIOS, primitives
  MMU et enregistreur d'apprentissage réels, secteurs synthétiques. Le dernier
  contrôle PIO/GD-ROM/CDDA/apprentissage totalisait **44 tests réussis**, puis
  le cas supplémentaire de plage FAD d'un flux a également été vérifié.
- L'enregistreur ne marque plus une observation « déjà vue » avant la réussite
  des écritures. Deux régressions ont échoué avant la correction puis réussi :
  dossier de listing indisponible, puis dump indisponible, devenant disponibles
  au second essai. Les écritures partielles ne créent plus de dump importable.
- Les lectures classiques refusent une taille en octets débordante et une plage
  FAD 32 bits débordante avant toute E/S. Les flux refusent également de dépasser
  leur plage FAD 24 bits. Les tests exigent un état erreur et aucun appel au
  lecteur. Ces corrections ne sont pas encore intégrées à une reconstruction SR2.
- Un autre défaut est confirmé : les gardes de 32 octets peuvent accepter une
  ancienne fonction si son début est identique et sa suite a changé. La preuve
  native choisit MOV#7 pour un second programme MOV#9 et accepte un troisième
  inconnu MOV#11. Un prototype isolé de gardes complètes par corps traduit et
  dépendances d'appels a été développé isolément dans
  `work/reprise-20261202/guard-prototype`. La V1 refusait les appels vers BOOT :
  elle n'a pas été intégrée. La V2 couvre BOOT/MMU et les gates natives et a
  passé 20 régressions avant son intégration, décrite plus bas. Le recorder
  utilise aussi les seuls octets émis pour distinguer les versions connues.
  Aucune déduplication sur la fenêtre RAM entière ni aucun repli global par
  courte signature n'a été appliqué.

### Derniers contrôles de cette reprise

- Suite complète après les 17 premiers correctifs : **305 tests, aucun échec ni
  erreur, 5 ignorés**, durée 479,438 s. Les anciens scripts GUI manuels ne sont
  pas importés par le runner. Rapport sous `work/reprise-20261202/verification-dreamcast.json`.
- **18e correctif :** sous MMU, `lookup - sh4_reloc` ne désigne pas la clé du
  BOOT compilé. Le contrôle passait alors comme s'il s'agissait d'un stub.
  `patch_dispatch` conserve maintenant `translated_lookup` séparé du physique
  de lecture et met cette clé à jour pour la copie du bootstrap seulement.
  `test_boot_identity_dispatch.py` reproduit le défaut avant correction à O0/O2.
  Après correction, ce test et les contrôles d'identité/replaced_boot passent :
  **6 tests**, 44,503 s. Cette correction ne résout pas la garde courte après32.
- L'outil interne `outils/preparer_distribution_essai.py` n'inclut plus GoldenEye
  par défaut. Les enregistrements de démarrage et d'erreur restent locaux ; les
  formats disque et VMU Dreamcast sont exclus des copies automatiques. Filtres
  vérifiés avec des fichiers synthétiques ; aucun dossier portable complet n'a
  été construit par ce contrôle. Un modèle `unique_stub.exe` ancien ou sonore
  dans un staging reste à remplacer par le modèle silencieux vérifié avant
  de produire une future archive publique.
- Toujours aucune nouvelle publication de cette reprise.
- **19e correctif :** le désassembleur et le constructeur étaient absents des
  empreintes du moteur et de traduction. Modifier l'un d'eux pouvait garder une
  ancienne traduction. `TRANSLATOR_SOURCES` centralise les dépendances ; les
  deux parcours utilisent les mêmes options et la même clé, complétée par
  l'identité du BOOT pour le cache principal. Deux échecs reproduits avant,
  puis **10 tests réussis** (entrées cache et constructeur), sans compiler de jeu.

### Intégration des gardes complètes V2

- Snapshot revu et empreintes vérifiées : `guard-prototype/milestone-v2`. Les
  fichiers du vrai moteur ont reçu la V2 après comparaison au baseline. Les
  autres fonctions et la classe d'apprentissage sont préservées ; seules
  `translate_block`, `write_learned_table` et `patch_dispatch` changent dans ce module.
- Le vrai émetteur produit `emission-identity-v2.json` avec les instructions
  atteignables et les constantes effectivement pliées. Un corps et ses milliers
  de portes partagent les Samples. Données après un retour et variables lues
  au runtime restent hors preuve. Les tables comparent à chaque sélection,
  refusent une identité ambiguë et ne mettent pas les succès en cache.
- Les appels normaux passent par le dispatcher. Une sortie terminale résout sa
  cible validée puis fait un vrai musttail, sans garder une frame dispatcher
  par saut. La première variante du prototype accumulait des frames : elle a
  été écartée. La régression de 50 000 BRA à O0/O2 exige une pile bornée à 8 Ko
  et PR/SP/outer_reloc inchangés.
- BOOT utilise sa clé compilée séparée de son adresse live. Sous MMU, les
  segments sont traduits sur une copie SH4CPU, sans effet sur URC/TEA/EXPEVT ni
  hypothèse de pages physiques contiguës. Les flags gardés sont activés pour
  toutes les traductions du constructeur, BOOT, programmes appris et overlays.
- Le recorder combine les clés pures BOOT/learned des Samples courants. Le hash64
  sert seulement à dédupliquer, jamais à autoriser l'exécution. Sans candidat
  connu complet, le repli historique de 32 octets reste borné à la session.
  `test_recorder_identity.py` vérifie les quatre routes, trois variantes après32
  retenues malgré 120 changements de données hors code, avec le vrai recorder
  et les vraies tables produites par l'émetteur.
- Vérifications d'intégration : **46 tests réussis**, puis **4 recorder réussis**.
  Les quatre anciennes fixtures concernées par le nouveau format ont aussi
  leurs **25 cas validés**, sans abaisser les flags stricts de compilation.
  Une nouvelle passe complète est en cours ; son rapport surveille l'empreinte
  moteur du début à la fin. Aucun jeu n'a été reconstruit avec cette V2 à ce stade.
- Limites : la réutilisation à une autre adresse physique n'est pas ajoutée.
  L'automodification suivie d'un goto local ou d'une continuation déjà native
  exige une invalidation mémoire et reste hors garantie. Aucune jouabilité de
  Sega Rally 2 ou Dino Crisis n'est affirmée par ces preuves synthétiques.

### Ajustements après la première passe complète V2

- La passe complète V2 avait **332 tests, 6 échecs et 2 erreurs, 5 ignorés**, avec
  empreinte moteur stable. Les six échecs venaient de l'import du recompiler par
  `importlib` dans un processus isolé : son helper voisin n'était pas trouvé.
  L'import frère explicite et un test avec Python `-I` corrigent cette intégration.
  Les deux erreurs concernaient des harnais d'écrivains C créés avec `__new__`
  sans initialisation ; ils utilisent désormais le constructeur réel en mode
  legacy, sans fabriquer de preuve d'instructions pour les corps C fournis.
- **22e correctif :** une copie BOOT sous MMU gardait -C100 au lieu de VA moins
  sa clé compilée. Si une copie BOOT rejetée était remplacée par une fonction
  apprise, le -C100 persistait aussi. Deux preuves natives utilisant MOVA
  échouent à O0/O2 avant, puis réussissent dans le dispatcher normal et le
  resolver terminal après. La clé compilée est maintenant émise avant le
  choix de fonction et le déplacement est recalculé pour la fonction retenue.
- Les anciens assembleurs de recherche House/Grandia ne fusionnent pas les
  preuves d'overlays. Ces deux demandes explicites par variable d'environnement
  sont refusées avant construction, avec indication d'utiliser l'apprentissage
  automatique. Le chemin générique par défaut reste celui des deux jeux. Aucun
  retour permissif « stub » ne masque une traduction d'overlay sans preuve.

### Gardes par entrée (V3) en service ; pages absentes du TLB (02/12/2026, soir)

- **V3 intégrée** (prototype de Codex, `work/reprise-20261202/entry-guards-prototype`) :
  chaque entrée a sa propre garde, le code qu'elle peut atteindre découpé en
  blocs de base partagés, au lieu de l'union de toutes les plages du parent.
  Les six petites fonctions KData de Windows CE (0x5B90..0x5BF0, 12 à 20
  octets) passent sur les **6 captures réelles** ; l'ancienne union échouait sur
  5 des 6 (données variables comme 0x8C145770 dans ses plages). Le C des corps
  est identique : la reconstruction de Sega Rally 2 n'a recompilé que les deux
  tables (`learned_table.c`, `boot_signatures.c`), pas les 525 objets du jeu.
  Un ancien test (`test_call_return_continuations`) exigeait la même garde que
  le parent ; il vérifie maintenant que la continuation a sa propre preuve dans
  le même parent et que celle du parent couvre exactement tous les octets.
- **Page présente dans la table, absente du TLB.** Avec V3, Sega Rally 2 allait
  plus loin puis s'arrêtait : en 0x01E12B12 (coredll, formateur de texte
  0x01E12B04), la garde de la fonction suivante couvrait deux pages ; la
  seconde (0x01E13000) était valide dans la table des pages du processus
  (même page physique 0x0C044000 que le code compilé, lue dans la RAM finale)
  mais pas encore dans le TLB. La garde refusait, il ne restait rien à
  exécuter : sept registres empilés, sortie comme un RTS, pile fausse jusqu'au
  saut dans la pile (0x0402FEFC), essai refusé par le validateur strict.
- **Correctif :** `sh4_mmu_walk_hook` (sh4_cpu.c), appelé par les seules gardes
  générées (référence faible dans `emission_identity.py`, aucun changement
  d'en-tête) quand le TLB ne connaît pas la page. `pal-prototype/generic_main.c`
  y branche la lecture Windows CE, sans effet de bord, du même chemin que le
  gestionnaire de défaut de TLB du noyau (VBR+0x400) : TTB (table des sections,
  entrée 0 = processus courant), bloc `(adresse>>16)&0x1FF` (adresse noyau),
  clé d'accès du thread courant (r4 du banc 1, +20) contre le verrou du bloc,
  entrée de page `(adresse>>12)&15` (bit 0 présente, PTEL = entrée − 1, V et
  taille de page lus). Elle n'est faite que si le gestionnaire installé est
  exactement celui-ci (36 instructions et le masque 0x01FF) et avec le modèle
  P4 exact ; sinon la page reste inconnue et la garde refuse, comme avant.
  Les accès du jeu ne l'utilisent jamais : leurs défauts restent pris par le
  gestionnaire du jeu.
- Tests : `test_wince_pages.py` (lecture extraite telle quelle, bons cas, banc 1
  actif, autre emplacement, page de 64 Ko, et neuf refus) et, dans
  `test_complete_guards.py`, une garde dont la seconde page est hors TLB :
  refusée sans lecture, refusée si la lecture ne sait rien, acceptée avec la
  bonne page, refusée si la page désignée contient d'autres octets, sans rien
  changer au CPU. Suite complète : **340 tests, aucun échec, 5 ignorés** (disques
  d'essai absents).
- **Sega Rally 2, construction de validation bornée à un essai** : construite
  (`sr2-validation-construction.json`, `built: true`), 18 nouvelles entrées à
  l'essai, 16 threads, trois processus, lectures GD-ROM, pilote son lancé, DLL
  du disque chargées. L'observation de 60 s exécute le programme du jeu
  lui-même (0x0001xxxx–0x0008xxxx) puis s'arrête : 52 appels non résolus vers
  des fonctions du jeu pas encore apprises (un seul essai), piles
  déséquilibrées, adresses du noyau dans r5/r11, puis écriture protégée en
  0x00087150 dont le gestionnaire part ailleurs (0x8C012990). Ce dernier défaut
  est très probablement une conséquence des appels non résolus ; à revoir
  après une construction avec tous les essais d'apprentissage. Aucune image
  affichée, aucune jouabilité affirmée.

### Code d'un processus Windows CE : capture par pages virtuelles, suite après un bloc (02/12/2026, nuit)

- **Construction complète de Sega Rally 2 (tous les essais).** Les entrées
  progressent à chaque essai dans le programme du jeu (bloc 0x8CDF2000, code
  en 0x0001xxxx–0x0008xxxx), mais six entrées d'une DLL du disque
  (0x01C4xxxx, physique 0x8CD444E4, 0x8CD44328…) reviennent à **chaque** essai :
  leur traduction est toujours refusée.
- **Cause 1, l'enregistreur (`learn.c`).** Il capturait une plage linéaire de
  mémoire physique (lecture GD-ROM ou fenêtre). Windows CE pose une DLL
  relocalisée en pages copiées par processus, ailleurs : les pages virtuelles
  0x01C46000 et 0x01C47000 sont en 0x0CD3F000 et 0x0CD3E000, pas à la suite de
  0x0CD45000. La traduction lisait à leur place le contenu d'autres pages
  (476 octets différents dans la fermeture de l'entrée) ; la garde, qui lit
  les octets par l'adresse virtuelle, refusait avec raison, et l'appel restait
  sans code.
- **Cause 2, le traducteur.** Une fonction qui atteint la fin du binaire
  traduit sans RTS finissait comme sur un RTS. Pour un bloc appris, la fin est
  celle de la capture, pas celle du code.
- **Correctifs.**
  - `learn.c` : pour une cible atteinte par une adresse virtuelle, la capture
    ne garde que les pages (pas de 1 Ko) où virtuel et physique avancent
    ensemble, lues sur une copie du CPU (le compteur URC du jeu n'avance pas)
    par le TLB puis, à défaut, par la table des pages Windows CE
    (`sh4_mmu_walk_hook`, référence faible). L'adresse virtuelle du début est
    notée en 8e champ du relevé.
  - `static_recompile.py --continue-past-end` (dans `LEARNING_OPTIONS`) : la
    dernière fonction continue par le relais de l'adresse qui suit, donc par
    le répartiteur, qui trouve la page suivante là où elle est vraiment (ou
    l'apprend). Hors apprentissage, rien ne change.
  - `apprentissage.py` : un bloc « virtuel » ne se range et ne se fusionne
    qu'avec un bloc de même disposition (écart virtuel − physique, à
    l'emplacement de processus de 32 Mo près) ; son nom de fichier inclut son
    adresse virtuelle ; profil, paquet d'un jeu compilé et validateur strict
    la vérifient. Une seule traduction par mémoire : la région d'un bloc
    virtuel est retirée des fenêtres et programmes vus en ligne aux mêmes
    octets, qui gardent leurs morceaux de part et d'autre avec leurs entrées
    (sinon deux gardes valides aux contrats différents et
    `phantom_learned_function` n'en choisissait aucune).
- Tests : `test_suite_apres_bloc.py` (8, dont deux exécutions natives : la
  suite est appelée après le travail du bloc, rien ne suit un RTS),
  `test_pages_virtuelles.py` (6 : vraie
  MMU de `sh4_cpu.c`, pages de la DLL reproduites, table des pages, état MMU du
  jeu inchangé, rangement, découpe, profil, paquet, validateur) ;
  `test_pio_learning_origin.py` lit l'origine dans son champ et vérifie
  l'adresse virtuelle notée. Suite complète : 354 tests, 0 échec, 5 ignorés.
- **Résultat (construction du 03/12, 22 essais, 3830 s).** Les six entrées
  de la DLL et 0x0006058E / 0x00099A8C sont apprises au premier essai et ne
  reviennent plus. Le jeu va plus loin à chaque essai : six autres modules
  Windows CE (0x01BB1000, 0x01BD1000, 0x01BF1000, 0x01C01000, 0x01C21000,
  0x01C31000) et le programme du jeu jusqu'en 0x0008xxxx. Observation de
  60 s : 4 appels non résolus au lieu de 17, toujours aucune image. Les arrêts
  « protection 0C0 » des essais sont des conséquences d'appels encore inconnus
  (le répartiteur les saute ; l'appelant écrit ensuite avec r0 qui vaut encore
  l'adresse de la fonction).

### Windows CE : fonctions feuilles après une réserve de constantes, code appris dans une autre disposition (03/12/2026)

- **Fonctions feuilles écartées.** 0x01C311F4 (essais 6 à 11 et observation)
  et 0x01BF18C0 étaient relevées à chaque essai, jamais apprises. Ce sont de
  petites fonctions de modules qui ne sauvegardent rien, placées juste après la
  réserve de constantes de la fonction précédente (adresses du même module,
  parfois une constante de 16 bits et un nop d'alignement). `plausible_entry`
  n'acceptait une telle fonction qu'après un RTS ou un bourrage. Correctif :
  `_apres_reserve`, seulement quand l'adresse virtuelle de la capture est
  connue (alignement sur 4, deux mots longs juste avant qui désignent le même
  module à 256 Ko près, premier mot long qui n'en désigne pas, huit premiers
  mots tous des instructions) ; transmis au relevé, au rechargement, à la
  découpe et au validateur strict.
- **Disposition physique variable.** Windows CE alloue les pages physiques
  dans l'ordre des défauts de page, qui change d'un lancement à l'autre :
  0x00099A8C était en 0x8CE7CA8C à l'essai 1, en 0x8CE7AA8C à l'essai 9. Le
  répartiteur ne cherchait le code appris qu'à la place physique actuelle.
  Correctif : la table apprise porte la disposition (adresse virtuelle, place,
  taille) de chaque bloc virtuel, et `phantom_learned_virtual` essaie la même
  adresse virtuelle dans chacune, après la place physique ; la garde complète,
  qui relit les octets par l'adresse virtuelle relativement à `cpu->pc`, reste
  seule juge, et `sh4_reloc` vaut pc moins la place traduite choisie. Le
  répartiteur est relié neuf ou déjà relié (`_virtual_lookup`), y compris dans
  la copie du résolveur terminal ; la copie « originale » de la table garde la
  fonction privée.
- Tests : `test_fonction_feuille.py` (5 de plus), `test_dispositions_virtuelles.py`
  (4, dont une exécution native : vraie MMU, pages posées ailleurs, choix par
  le répartiteur, octet changé refusé, emplacement de processus, hors
  disposition, P1, MMU coupée ; vérifié par mutation : sans disposition, le
  test échoue) ; `test_boot_identity_dispatch.py` reçoit la fonction factice
  correspondante.
- **Résultat (construction du 03/12 avec ces deux correctifs, 25 essais,
  3809 s).** Plus aucune récurrence d'une entrée apprise dans une autre
  disposition. Le jeu charge successivement les modules 0x01B61000 à
  0x01C51000 et le programme 0x00011000. Observation de 60 s : 2 appels non
  résolus (0x01B61324 et 0x01B61360), arrêt MMU 040 ensuite, toujours aucune
  image.

### Windows CE : fonctions d'un module désignées par leur adresse virtuelle (03/12/2026)

- **Constat.** L'apprentissage n'avance que d'une à quinze entrées par essai :
  chaque essai s'arrête au premier appel inconnu. Les deux derniers appels
  inconnus sont dans le module 0x01B61000, qui est bien capturé et traduit
  (bloc 0x8CBEE000, 8 Ko) ; le traducteur y fait commencer les fonctions en
  0x…326 et 0x…362 (leur `sts.l pr,@-r15`), deux octets après les vraies
  entrées 0x01B61324 et 0x01B61360 (`mov.l r8,@-r15`).
- **Cause.** Le module appelle 0x01B61360 lui-même : `mov.l @(0x01B612D0),r0`
  (= 0x01B61360) puis `jsr @r0` en 0x01B6120E. Le traducteur (recherche
  MOV.L/JSR de `find_functions`) et `code_constants` comparent ces constantes à
  la place physique du bloc (0x8CBEE000) ; le code d'un module Windows CE
  désigne ses fonctions par leur adresse virtuelle, donc aucune n'était
  reconnue d'avance.
- **Correctif.** `apprentissage.fonctions_du_module`, appelée par
  `translate_block` pour tout bloc capturé par les pages d'un processus : la
  constante chargée avant un JSR/JMP @Rn (même lecture que le traducteur) et
  toute constante chargée qui tombe sur un début de fonction
  (`_function_start`), comparées à l'adresse virtuelle au même emplacement de
  processus de 32 Mo près (adresses de processus seulement, en dessous de
  0x42000000), deviennent des entrées à leur place traduite. Pas les tables de
  mots : dans un module, les réserves de constantes alignent souvent plusieurs
  adresses du module, code et données mêlés, et une entrée dans les données
  couperait une fonction.
- **Mesure sur le profil réel (21 blocs virtuels).** Environ 2 800 entrées de
  plus ; elles recouvrent la plupart de celles apprises une à une (85 des 121
  du programme 0x00011000, 29 des 30 du module 0x01C41000).
- **Reste à apprendre.** 0x01B61324 est appelée par une table virtuelle C++
  (`mov.l @r6,r3 ; mov.l @(20,r3),r3 ; jsr @r3`) rangée en 0x01B63020, dans une
  page de données qui n'est pas capturée : aucun mot du bloc ne la désigne.
- Tests : `test_fonctions_module.py` (7 : appel et rappel trouvés, rien sans
  adresse virtuelle, autre emplacement de processus, appel sans début de
  fonction reconnaissable, adresses hors module ou impossibles ; vrai
  traducteur avec les options de l'apprentissage : entrées traduites, gardes
  qui prouvent les octets depuis l'entrée, table apprise avec sa disposition ;
  vérifié par mutation : sans la recherche, le test échoue).
- **Résultat (construction du 03/12 avec ce correctif, 7 essais, 1140 s au
  lieu de 3809).** Les deux derniers essais ne trouvent plus rien de nouveau.
  Observation de 60 s : aucun appel non résolu (2 la veille, 17 au départ) ;
  arrêt sur une écriture en 0xE3000200 (voir ci-dessous). Toujours aucune
  image.

### SH-4 : files d'écriture (store queues) en mode utilisateur sous MMU (03/12/2026)

- **Constat.** Aux essais 5 à 7 et à l'observation, le même arrêt :
  `[MMU] bad-address address=E3000200 access=1 event=100 pc=01B377C4`, en
  mode utilisateur (SR.MD = 0), dans la bibliothèque graphique du jeu
  (module 0x01B31000, 385 instructions PREF) : la géométrie part vers la
  carte graphique par les files d'écriture, depuis le processus du jeu.
- **Cause.** Le moteur refusait en mode utilisateur, MMU en service, tout
  accès au-dessus de 0x7FFFFFFF (six accès en lecture et en écriture). Le SH-4
  y permet la zone des files (0xE0000000-0xE3FFFFFF) tant que MMUCR.SQMD
  (bit 9) vaut 0. Second écart, sur l'envoi : MMU en service, PREF prend la
  destination dans l'UTLB (l'adresse de la file traduite comme une écriture
  dans une page ordinaire : VPN, taille, ASID, droits, bit D ; bits sous la
  page venus de l'adresse d'origine, bits 4:0 nuls), pas dans QACR0/1.
- **Correctif (`sh4_cpu.c`, bloc des primitives MMU).** `sh4_mmu_user_refused`
  remplace le refus dans les six accès ; `sh4_sq_destination` donne la
  destination de `sh4_sq_prefetch` (QACR MMU coupée, comme avant ; UTLB MMU en
  service, un défaut est pris par le gestionnaire du jeu puis la traduction
  est refaite, comme pour un accès). MMU coupée, rien ne change pour les
  autres jeux.
- **Non établi.** Comment Windows CE fournit l'entrée du TLB de la zone des
  files à la bibliothèque graphique : l'adresse lui arrive en paramètre.
  L'observation suivante le montrera (envoi traduit, ou défaut pris par le
  gestionnaire de Windows CE, ou arrêt explicite « miss address=E3… »).
- Tests : `test_files_ecriture.py` (3 : vraies fonctions MMU extraites ; règle
  du mode utilisateur avec et sans SQMD ; QACR MMU coupée ; destination par
  l'UTLB pour des pages de 1 et 4 Ko ; défauts d'absence, de droits, de
  première écriture et d'ASID pris par le gestionnaire ; arrêts explicites ;
  les six accès et l'envoi suivent la règle ; vérifié par mutation : avec
  l'ancienne règle ou QACR toujours, le test échoue).
- **Résultat (construction du 03/12 avec ce correctif, 2 essais, 493 s).**
  Le jeu écrit dans sa file d'écriture et l'envoie (`[SQ] prefetch
  addr=0xE3000200`) : Windows CE a bien posé une entrée du TLB pour la zone
  des files, vers 0x11000000. Nouvel arrêt : « miss address=11000200 », le
  gestionnaire de Windows CE (8C012510) ne revient pas à l'accès.

### SH-4 : envoi d'une file d'écriture vers le chemin des textures (03/12/2026)

- **Cause.** `sh4_sq_prefetch` ne connaissait que les listes de l'adaptateur
  (0x10000000-0x107FFFFF) et la mémoire vidéo vue par le processeur
  (0x04000000). Le chemin direct des textures (0x11000000-0x11FFFFFF, et son
  reflet 0x13000000-0x13FFFFFF), où le DMA du moteur allait déjà, finissait
  réécrit par `sh4_write32` comme une adresse ordinaire. MMU en service, cette
  adresse physique était retraduite par le TLB : défaut d'absence que Windows
  CE ne sait pas satisfaire pour une adresse qui n'est pas celle du processus.
  MMU coupée, l'envoi d'un jeu à 0x13000000 (QACR à 0x10 et file 0xE3…) était
  perdu.
- **Correctif (`sh4_cpu.c`).** `sq_texture_path` : la mémoire vidéo (8 Mo
  répétés) par le bus 64 bits, ou par le bus 32 bits aux bancs entrelacés
  (`dc_vram32`) quand SB_LMMODE0 (0x005F6884), ou SB_LMMODE1 (0x005F6888)
  pour le reflet, vaut 1. Pour les autres destinations, MMU en service,
  l'envoi écrit l'adresse physique par P2, en mode privilégié le temps de
  l'envoi (`sh4_write32` ne prend aucune interruption ; le TLB a déjà vérifié
  les droits) ; MMU coupée, le repli est inchangé.
- Tests : `test_files_ecriture.py` (un de plus : vrais `sq_texture_path` et
  `sh4_sq_prefetch` extraits ; bus 64 et 32 bits, reflet avec SB_LMMODE1,
  listes de l'adaptateur, mémoire centrale par P2 en mode privilégié puis mode
  utilisateur rendu, MMU coupée inchangée ; vérifié par mutation : sans le
  chemin des textures, sans SB_LMMODE ou sans P2, le test échoue).
- **Résultat (construction du 03/12 avec ce correctif, 25 essais, 3766 s :
  la limite d'une heure d'essais est atteinte).** Le jeu va plus loin : à
  l'observation, il appelle 14 fonctions encore inconnues des modules
  0x01B01000 et 0x01BA1000, toutes par des tables virtuelles, puis s'arrête
  sur « miss address=00000000 » (pc=01E118B2) ; le gestionnaire de Windows CE
  ne revient pas à l'accès. Aucune image.

### Windows CE : méthodes rangées dans les tables virtuelles d'un module (03/12/2026)

- **Symptôme.** Avec l'envoi des files d'écriture corrigé, Sega Rally 2 va
  plus loin, mais l'observation compte 14 appels non résolus, dont 9 vers sa
  bibliothèque graphique (module 0x01B01000 : 0x01B0364C, 0x01B03658,
  0x01B04C10...). Chaque essai s'arrête au premier ; l'observation finit sur
  « miss address=00000000 ».
- **Cause.** Une bibliothèque C++ ou COM appelle ses méthodes par ses tables
  virtuelles : des suites de mots alignés, adresses virtuelles de ses
  fonctions, que rien ne charge par MOV.L @(disp,PC). `fonctions_du_module`
  ne lisait que les constantes chargées. Les 9 cibles sont toutes rangées
  dans les tables du module (0x01B012E8, 0x01B01608, 0x01B018C0...), et
  22 des 39 fonctions de ce module que le jeu avait déjà appelées y sont
  aussi, aucune dans ses constantes.
- **Correctif (`apprentissage.py`).** `fonctions_du_module` lit aussi les
  suites d'au moins deux mots alignés qui désignent tous le module (au même
  emplacement de processus près), quand la moitié au moins tombent sur un
  début de fonction (`_function_start`) ; seuls ces débuts-là sont pris. Les
  autres cases de ces suites sont des données, des milieux de fonctions ou de
  petites fonctions sans fin visible : sur les 23 blocs de Sega Rally 2,
  3 sur 411 seulement avaient été appelées. Elles restent à apprendre.
- Tests : `test_tables_module.py` (8 : table virtuelle, autre emplacement,
  moins de la moitié de débuts, mot seul, table d'un autre module, adresses
  du noyau ou impaires ; vrai traducteur ; vérifié par mutation : sans la
  lecture des tables, sans l'exigence de la moitié, en prenant toutes les
  cases, ou avec un mot seul, le test échoue).
- Reste : 0x01BA43D0, 0x01BA4410, 0x01BA49B4, 0x01BA4B70, 0x01BA4C88 (module
  0x01BA1000) ne sont désignées par aucun mot des pages capturées.

### Windows CE : tables des modules lues dans la mémoire du jeu (03/12/2026)

- **Symptôme.** Les méthodes 0x01BA43D0, 0x01BA4410, 0x01BA49B4, 0x01BA4B70
  et 0x01BA4C88 du module 0x01BA1000 de Sega Rally 2 restent sans code ;
  chaque essai d'apprentissage n'en apprend qu'une.
- **Cause.** Le jeu les appelle par des tables virtuelles
  (`mov.l @(r0,r2),r2 ; jsr @r2`), rangées dans les pages de données du
  module. L'apprentissage ne capture que les pages de code atteintes, et
  aucun mot du code ne les désigne. La mémoire du jeu les contient pourtant
  (0x8CC0C2E0, 0x8CC0F42C..., sous le code du module en mémoire physique).
- **Correctif (`apprentissage.py`).**
  - `learning_run` garde la mémoire du jeu à la fin de l'essai
    (`PHANTOM_DC_RAM`, déjà écrite par le moteur à la sortie). Il la réduit
    tout de suite à ses suites d'au moins deux mots alignés qui peuvent
    désigner du code d'un processus (`garder_mots_memoire`,
    `mots-memoire.bin`, environ 700 Ko au lieu de 16 Mo), puis l'efface. Une
    mémoire demandée par l'appelant (atelier, observation) reste à sa place.
  - `merge_run` y cherche les tables de chaque module appris
    (`tables_en_memoire`, même règle que les tables du code : au moins deux
    mots qui désignent le module, la moitié au moins sur des débuts de
    fonction). Les débuts que le profil garde (`plausible_entry`) sont
    appris d'un coup. Chaque bloc est jugé sur ses propres octets : une
    adresse virtuelle peut avoir porté un autre module.
  - Sur la mémoire d'un essai de Sega Rally 2 : 4 893 entrées en 5 s, dont
    les 5 méthodes. Ces tables désignaient d'avance presque toutes les
    fonctions apprises une à une (17 sur 19 pour 0x01C01000, 15 sur 18 pour
    0x01B81000, 36 sur 38 pour le programme du jeu). Une seconde fusion
    n'ajoute rien.
- Tests : `test_tables_memoire.py` (14 : réduction de la mémoire, tables,
  autre emplacement, moitié, mot seul, autre module, blocs de même adresse
  aux octets différents, fichier tronqué, fusion stable et profil relu,
  essai simulé avec et sans délai, mémoire demandée par l'appelant gardée).
  Vérifié par mutation : sans la fusion, sans l'exigence de la moitié, en
  prenant toutes les cases, sans la réduction (fin normale ou délai), en
  effaçant toujours, sans le masque d'emplacement, avec un mot seul : le
  test échoue.


### Reprise du 3 décembre : quatre défauts reproduits avant publication

Travail dans le projet du Bureau, `Dossier IA/PS1-Recomp-VF` uniquement.
La reprise conserve les gardes V3, la capture des pages Windows CE,
les corrections de piles du noyau et de second RTE, ainsi que `flux_fini`.
Les recherches et preuves de cette reprise sont dans `work/reprise-20261203`.

- **F4 / changement de disque.** Une lecture classique pouvait réussir avec
  le plateau ouvert. Un flux ne consultait pas le plateau et pouvait continuer
  sur un autre disque. Le BIOS vérifie maintenant le lecteur avant commandes
  et rappels ; le flux interrompu reste en erreur, avec ses octets déjà copiés,
  sans fausse fin de DMA. Un flux achevé garde son résultat pour les clients
  du pilote. Tests avec le vrai `dc_disques.c`, deux disques synthétiques,
  PIO/DMA/audio/SEEK, ouverture vue ou changement entre deux appels, O0/O2.
- **Taille d'un morceau DMA/PIO.** Le BIOS tronquait une demande trop grande
  tout en annonçant sa réussite. Il refuse maintenant ce cas et le DMA vide
  avant toute copie ou interruption ; une nouvelle demande valide réussit.
  Trois cas de régression et trois mutations de validation de taille.
  Les deux corrections GD passent 63 tests ciblés (un autre test, avec deux
  vrais disques non fournis, est ignoré) ; six mutations sont détectées.
  Référence d'ABI : [Flycast, gdrom_hle.cpp](https://github.com/flyinghead/flycast/blob/master/core/reios/gdrom_hle.cpp),
  `GDROM_REQ_DMA_TRANS` / `GDROM_REQ_PIO_TRANS`. REQSTAT conserve la conversion
  standby vers pause ; ce comportement n'est pas le défaut recherché.
- **Tables mémoire sans appels inconnus.** Le recorder ne crée `appels.txt`
  qu'au premier appel inconnu. Son absence faisait ignorer les tables mémoire
  et pouvait faire terminer l'apprentissage trop tôt. L'essai traite maintenant
  ces tables même sans relevé. Test de sauvegarde/relecture du profil et de
  fusion idempotente ; deux mutations de retour prématuré détectées.
- **Relevé interrompu.** Après un arrêt forcé, une dernière ligne inachevée
  ou un snapshot absent/tronqué pouvait arrêter la compilation ou être importé
  à tort. Les seules lignes terminées sont lues ; les captures et leurs bornes,
  tailles et chemins sont vérifiés avant import. Les bonnes découvertes sont
  conservées. Le mode strict continue de refuser un relevé corrompu complet ;
  un fragment seul ne transforme jamais un échec en progrès. Cinq nouveaux
  tests et cinq mutations ; 133 tests ciblés réussis avec cette correction.

**Sega Rally 2 : blocage encore ouvert.** Les derniers essais de Claude
`sr2-diagnostic-scif-1` et `sr2-diagnostic-sortie-appels-*` demandent explicitement
ResetToFirmware (01DE1808, retour 01DE181E), après l'échec d'un ReadFile.
La pile contient l'erreur 1117 et le chemin `corolla.mpb`. Les journaux concernés
ne montrent plus GetCmdStat à 0/-1 ni de secteur indisponible : ne pas annuler
`flux_fini` ni présenter le jeu comme fonctionnel. Un répartiteur instrumenté
privé est lié aux objets existants pour remonter cette erreur ; ni installation
du jeu, ni remplacement de sauvegardes, ni publication à ce stade.

**Sega Rally 2 : cause de l'erreur 1117 trouvée et corrigée (03/12/2026).**
Le fil de contrôle du support de `wsegacd.dll` (fil 16, device.exe) envoie
toutes les quelques secondes une demande d'état (commande 36, IOCTL 0x2D4800).
Pendant qu'elle était occupée, GetCmdStat écrivait stat[3]=0 : l'attente du
pilote (0x01DB19AC) patientait 5 ms et redemandait sur ce même fil au lieu de
rendre PENDING. La lecture que le jeu demandait pendant ce temps était mise en
file ; le fil de contrôle achevait ensuite lui-même la demande d'état
(0x01DB1BB8) et wdmlib démarrait sur lui la lecture du jeu. Sans les droits du
jeu, elle échouait avant d'atteindre le lecteur : ReadFile rendait 1117
(0xC0000185), puis le jeu appelait ResetToFirmware.
- Correctif (`pal-prototype/dc_bios.c`, ReqCmd) : une demande d'état réussie
  note `attente_irq`, comme une lecture DMA ; GetCmdStat écrit stat[3]=1 tant
  qu'elle est occupée, et la tâche d'interruption du pilote (fil 14, mode
  noyau, 0x01DB1760) l'achève. Ses valeurs vont dans des variables du pilote,
  prévues pour une fin différée.
- Une première étape étendait l'attente à toutes les commandes du lecteur : la
  table des pistes (18/19), écrite sur la pile du demandeur et servie par le
  BIOS sans le lecteur, n'arrivait plus. Trois demandes de table, puis plus
  aucune lecture (`sr2-diagnostic-etat-1` à 4). Restreint à la lecture DMA et
  à la demande d'état.
- Tests : `test_gdrom_terminal_status.py`, cas 9 complété et cas 10 nouveau
  (logique d'attente du pilote décrite, pas copiée), trois niveaux
  d'optimisation ; 53 tests GD-ROM ; l'original et six mutations échouent
  (`work/reprise-20261203/claude-etat-lecteur/`). Suite complète : 430 tests,
  aucun échec, 5 ignorés (disques d'essai absents). Registre :
  `dc-gdrom-attente-interruption-demande-etat`.
- Essais `sr2-diagnostic-etat2-1` à 4 (moteur reconstruit rapidement, 40 s) :
  plus aucune sortie vers le BIOS. Trois vont au bout : 231 commandes GD-ROM
  au lieu de 133, 141 lectures, 87 demandes d'état toutes achevées par le
  fil 14. Dernière lecture vers 3,2 s, puis le jeu tourne sans image jusqu'à
  la fermeture forcée. Le quatrième s'arrête sur un appel de module pas encore
  appris (0x01B82F00, pr=0x01B81D06). Sega Rally 2 n'est toujours pas jouable.

**Sega Rally 2 : registres du SH-4 projetés par la zone 7 (03/12/2026).**
Une fois l'erreur 1117 corrigée, le jeu envoyait deux listes au TA par
CH2-DMA depuis l'adresse 0 (« src=0x00000000 »), sans aucun polygone. La
bibliothèque graphique (module 0x01B31000, mode utilisateur) projette
l'adresse physique 0x1FA00000 (contrôleur DMA) par une fonction importée de
forme MmMapIoSpace (appel en 0x01B3597E), puis programme SAR2 par cette page.
Sur le SH-4, les registres du P4 (0xFF000000-0xFFFFFFFF) sont aussi
accessibles par la zone 7 (0x1F000000-0x1FFFFFFF) lors d'un accès traduit
par le TLB. Le moteur ignorait ces accès : SAR2 restait à 0.
- Correctif (`dcrecomp/src/recompiler/sh4_cpu.c`) : `zone7_p4` (bloc des
  primitives MMU) rend l'adresse du P4 pour un accès de P0/U0 ou P3 traduit
  vers la zone 7, MMU en service. Les six accès (8, 16, 32 bits, lecture et
  écriture) l'envoient aux registres après la traduction. Les anciens blocs
  P4 de `sh4_read32`/`sh4_write32` deviennent `p4_read32`/`p4_write32`,
  inchangés, et l'accès direct les appelle aussi. MMU coupée, P1 et P2 : rien
  ne change. Trace : `PHANTOM_DC_ZONE7_TRACE`.
- Test `test_zone7_registres.py` : entrées du TLB réelles (mode utilisateur
  et privilégié, P3, page ordinaire, P1/P2, MMU coupée, bornes), SAR2,
  DMATCR2 et CHCR2 écrits puis relus par la zone 7, mode précis, trois
  niveaux d'optimisation ; câblage vérifié dans les six accès. Mutations
  (`work/reprise-20261203/claude-zone7/muter_zone7.py`) : l'original et neuf
  mutants échouent. Suite complète : 433 tests, aucun échec, 5 ignorés.
  Registre : `dc-mmu-zone7-registres-p4`.
- Trace des interruptions (`PHANTOM_DC_P4_TRACE`, `pal-prototype/
  generic_main.c`) : elle relisait les masques de Holly par `sh4_read32` sur
  P2 et arrêtait le jeu sous Windows CE (« bad-address address=A05F6930 »).
  Elle les lit maintenant dans le matériel émulé.
- Essais `sr2-diagnostic-zone7-1` à 4 : SAR2 correct (0x0CF13000 et
  0x0CF33000), deux envois de 64 octets (listes vides), puis plus rien, et
  aucun STARTRENDER. Toujours aucune image.
- Lecture de la mémoire de fin d'essai (noyau 13/08/1998) :
  - routine du niveau 11 en 0x8C02E0AC : ISTNRM & IML4NRM, octet bas →
    SYSINTR 16, masque 0x80FFF retiré d'IML4NRM ;
  - entrée d'interruption en 0x8C012710 : PendEvents en 0x8C145B40,
    journal circulaire en 0x8C145AA8 ;
  - le journal ne contient que des SYSINTR 16, et PendEvents vaut 0 : la tâche
    d'interruption graphique est bien réveillée et rend la main
    (InterruptDone).
- Cause du blocage, dans la bibliothèque graphique (objet 0x01B4B7C8) :
  - la bascule d'image (0x01B3862A) écrit FB_R_SOF1/2, met l'état +0x125C à 3
    et attend qu'il revienne à 1 ;
  - la tâche d'interruption (0x01B386F8) passe de 3 à 4 sur un H-Blank
    (bit 5 d'ISTNRM), puis de 4 à 1 sur un VBlank-in (bit 3) ;
  - le moteur ne lève jamais le H-Blank (bit 5), ni le VBlank-out (bit 4) :
    l'état reste à 3 et le compteur d'images 0x01B4A148 à 1.
  Prochain correctif : interruptions de balayage de Holly.


### Validation de la reprise du 4 décembre : affichage 3D de Sega Rally 2

- La dernière version Claude est conservée : empreinte moteur
  `c88e457fdf09be284242941cc85e11853acf4d313e7acd13c4405990a8db893a`.
  Sa suite complète enregistrée passe 437 tests (0 échec, 5 ignorés), et les
  18 tests balayage/zone 7/état GD ont été revérifiés indépendamment.
- Les quatre derniers essais de Claude ont apporté 351 entrées supplémentaires
  après une passe complémentaire des tables mémoire. Les anciens blocs et leurs
  cibles sont conservés ; la fusion des quatre essais est ensuite idempotente.
- Reprise de SR2 seul, sans copier le disque ni installer un jeu : 15 essais,
  3 694,4 s, cache C existant réutilisé. Le dernier essai ne découvre plus de
  code. Résultat privé : `work/reprise-20261203/sr2-moteur-reprise`.
- Vérification visuelle de 60 s puis 100 s, avec Start/A après chargement :
  aucun appel non résolu, défaut fatal ou retour au BIOS dans ces deux journaux ;
  fermeture demandée et propre (SDL shutdown). Une voiture et le décor sont
  réellement visibles, notamment la Subaru en gros plan. Cela ne valide pas
  encore les menus, les commandes de course, les performances ou le jeu entier.
- Attention au protocole : `learning_run` pose `DCRECOMP_NO_PRESENT`, ce qui
  supprime le balayage direct du framebuffer. L'observation visuelle retire
  cette clé dans l'environnement du processus ; la valeur « 0 » ne suffit pas,
  car le moteur teste sa présence. Les captures périodiques sont prises dans
  le chemin STARTRENDER ; un fond bleu de cette ancienne configuration seule
  ne prouve pas l'absence d'une image présentée par une autre voie.
- Preuves : `sr2-reprise-construction.json`, `sr2-observation-reprise.json`,
  `sr2-observation-commandes.json` et captures sous `work/reprise-20261203`.
  Le champ `gameplay_verified` reste faux. Les EXE temporaires de diagnostic
  devenus inutiles ont été supprimés ; leurs journaux et captures sont gardés.
- Sons de démarrage : les six sons d'origine sont actifs, avec interrupteur.
  20 tests audio/cache passent ; le vrai modèle C# reconstruit a été contrôlé
  par réflexion (absent/1 actif, 0 muet), sans ouvrir de fenêtre ni jouer de son.
- Sources GitHub préparées localement, avec sons conservés et documentation
  corrigée ; aucune publication, mise à jour de release ou réponse externe
  n'a encore été effectuée dans cette reprise.


### Validation finale du 4 décembre : commandes et nouvelle variante SR2

- Suite native : 450 tests, aucun échec ni erreur, cinq tests ignorés ;
  empreinte moteur stable `ee5dc79ef5d3f7ba2cf5e89a0329a35bfa2e8f547bad05c3455c02960df4f6c5`.
  Rapport `work/reprise-20261204/validation-finale/verification-dreamcast.json`.
- Le DMA Maple sur VBlank transmet maintenant DeviceInfo/GetCondition sous
  Windows CE. Les modes logiciels, MDEN et le réarmement MSYS/MSHTCL sont testés.
- Le filtre MMU conserve tous les contrôles de l'ancien scan ; 435200 cas
  différentiels passent à O0/O2/sans SSE2. Le gain mesuré est synthétique,
  et ne constitue pas un résultat de performances de SR2.
- Une feuille suivant une fonction qui renvoie un unique littéral PC-relatif
  était refusée. La nouvelle frontière exige le chargement exact vers R0,
  RTS/NOP, alignement, puis huit instructions valides. Import strict initial :
  44 nouvelles entrées, anciens blocs/cibles préservés, seconde passe zéro.
- Les affectations de manettes sont mémorisées par console et transmises aux
  moteurs. L'inventaire PS1 emploie SDL3, dont les identifiants diffèrent de SDL2.
  62 tests interface/audio/fermeture/inventaire/routage Nintendo passent. Le menu
  a été vérifié avec une vraie manette affectée au joueur 2 dans un profil privé.
  Les anciens jeux nécessitent un moteur reconstruit ; aucun EXE personnel n'a
  été remplacé et aucun jeu non-Dreamcast n'a été testé en partie.
- Les essais d'apprentissage utilisent explicitement leur clavier synthétique,
  indépendamment des affectations héritées. Les réglages du joueur restent intacts.
- Reconstruction de SR2 seul avec cache : 18 essais et 3959,623 s. La limite
  d'une heure a été atteinte alors que l'essai 18 trouvait encore 41 entrées.
  Cela ne prouve donc pas la fin de l'apprentissage. Le dernier lien ne change
  que neuf objets de jeu/table, puis le programme ; aucun autre jeu n'est construit.
- Le dernier essai visuel s'arrête encore au chargement : appels non résolus
  01BA1032/01BA311C, puis bad-address 8CEEE5F4. La nouvelle capture d'une variante
  de code doit être étudiée ; ne pas retirer les gardes ni annoncer SR2 jouable.
  L'affichage 3D observé antérieurement concernait l'empreinte C88 et ne certifie
  pas la jouabilité de cette nouvelle étape avec les commandes Maple actives.


### Descripteur Maple normal : dernier défaut corrigé avant publication

Le DeviceInfo normal utilisait des offsets erronés et écrivait `resp[29]`,
après les 28 mots annoncés. Le layout correct ne s'activait qu'avec un drapeau
d'essai. Il est désormais unique et normal : payload de 112 octets, trois
function_data, nom/licence/courants aux offsets ABI. L'ancien drapeau ne change
plus la réponse et n'est plus posé par l'apprentissage. Le défaut de sentinelle
est reproduit avant correction ; 594 contrôles natifs passent ensuite à O0/O2
et huit mutations sont détectées. La source primaire est Flycast maple_devs.cpp.

Après la première reconstruction longue, une seule fusion stricte et un seul
lien ciblé SR2 ont été faits : 151 entrées, 82 vers 83 blocs, seconde passe zéro,
anciens acquis conservés. Le lien a pris 213,35 s pour neuf objets et le programme.
Le dernier essai s'arrête encore sur d'autres variantes 01B91032/01B915E8 avant
toute image et touche Start. Aucune corruption Maple ni erreur de traduction
MMU supplémentaire n'est établie. Les cycles sont arrêtés pour publier le lot
de correctifs validés avec cette limite explicite ; aucun jeu personnel remplacé.
Trois anciens EXE privés ont été supprimés (1,70 Go) après contrôle des chemins
et processus ; journaux, captures, profils et cache de compilation actif gardés.


### Reprise du 5 décembre : corriger SR2 avant toute nouvelle publication

La publication des sources du 4 décembre ne validait pas la jouabilité de SR2.
Le propriétaire demande de poursuivre sa correction ; toute nouvelle publication
est suspendue pendant cette reprise. Les travaux restent dans le dossier IA du
Bureau, avec le cache SR2 existant, sans remplacer les jeux ou sauvegardes personnels.

- Les nouvelles captures ne révélaient pas toujours de nouveaux modules : le même
  code Windows CE était chargé à différentes adresses virtuelles. Les littéraux
  PC-relatifs de ces blocs sont maintenant lus à l'exécution, y compris les
  pointeurs virtuels de DLL. L'option explicite `--runtime-pc-literals` reste
  réservée aux blocs virtuels ; les autres blocs gardent leur fonctionnement.
- Le nouveau choix de DLL à une autre adresse utilise un préfixe comme index,
  puis revérifie toute la preuve V3, la traduction MMU et l'alignement. Le préfixe
  seul n'autorise jamais l'exécution et aucun succès de garde n'est mémorisé.
- La suite de cette première correction passe 462 tests, sans échec, avec cinq
  tests ignorés faute de fichiers de jeu configurés. Empreinte `b938924c3f9be810befb029579d61c02b5ba5f56acd92e359cedc8968aaac244`.
  Un essai réel échoue néanmoins après 17,356 s à `01AC23EE`, avant toute image
  ou commande : ces tests ne prouvent donc pas que le jeu est jouable.
- Cette nouvelle erreur est un mauvais choix de prologue : cinq sauvegardes
  identiques ont été exécutées avant une continuation différente. Le vrai corps
  est déjà appris dans `bloc-81f266645931.bin`, à `8CA853E4`. Il ne manque pas
  d'apprentissage pour ce passage. La preuve réelle couvre 347 instructions,
  73 gardes et 766 octets, sans divergence.
- La politique `checked-continuation-and-dispatch-call-v2` ferme désormais les
  continuations directes avant de sélectionner un préfixe. Les vrais appels
  BSR/JSR gardent leur contrôle séparé. Les anciennes métadonnées sont invalidées,
  y compris dans le cache des blocs appris. Quatre régressions natives à O0/O2
  prouvent le rejet sans modifier la pile, l'exécution du bon épilogue et le
  refus d'un corps modifié ; sept formes de branches ont aussi été revues.
- Reconstruction de l'empreinte `f0d2d8e04e447dc04110d3628f5c8b377128be4b87391b07237b9122384ebbe6`
  terminée en 538,511 s, avec seulement quatre cibles natives modifiées, sans
  boucle d'apprentissage ni copie supplémentaire du gros EXE. Les 83 blocs
  et toutes leurs anciennes cibles sont préservés.
- La suite complète de cette étape exécute 466 tests : deux échecs de sous-tests
  dans la même ancienne assertion qui attendait une liste de dépendances vide,
  aucune erreur et cinq tests ignorés. Cette attente a été corrigée pour vérifier
  explicitement la dépendance vers la feuille suivante ; les sept tests du module
  repassent ensuite. Le rapport complet échoué reste conservé et ne doit pas être
  présenté comme une suite complète réussie.
- Le nouvel essai visible échoue après 2,134 s, sans menu ni commande : premier
  appel `0001FEB0`, puis `01BD102C`, enfin un défaut MMU secondaire. Pour le premier,
  le BOOT est identique sur 225 gardes / 1 254 octets mais manque trois wrappers
  `8C063E42`, `8C063E52`, `8C063F96`. Les tables et les nouvelles entrées modifient
  le parcours des delay slots après le scan initial des branches. La correction
  en cours expose les continuations directes du C réellement émis par un point
  fixe, sans redécouper les fonctions ni assouplir les gardes. L'export refuse
  désormais une continuation vers une instruction déjà émise sans entrée publique.
- Pour `01BD102C`, la capture entière de 12 Kio est identique au bloc déjà connu
  `ffdf4d347f54`. Une seule cible `8CC3002C` lui est ajoutée : 83 blocs inchangés,
  13 960 anciennes cibles préservées, 13 961 au total. La preuve couvre 190 octets
  jusqu'au vrai RTS ; réimport sans ajout et trois entrées altérées refusées.
  Aucun doublon du module n'a été ajouté. Profil privé uniquement.
- Empreinte suivante `058822f74c106451f2ee6b06a6c86e67a45bedc684a964933d367e1422b01ef6` :
  suite complète réussie (473 tests, zéro échec/erreur, cinq ignorés), reconstruction
  SR2 en 685,885 s pour 47 cibles natives modifiées. L'essai visible dure 196,639 s :
  animation 3D réelle, deux voitures, Start reçu par le jeu (FFF7), gâchette droite
  à 255, sortie audio non nulle. Fermeture par la croix, code 0 et SDL shutdown,
  sans arrêt forcé ni changement des fichiers protégés. Cela reste une intro,
  sans validation des menus ou d'une course.
- Après Start, `01A51424` et `01A515BC` sont refusés. Les corps sont déjà compilés,
  mais leurs JMP/BRAF proposent tous les points intermédiaires comme bras locaux,
  y compris des pools de pointeurs déplacés. La garde et le C sont donc modifiés
  ensemble : relais terminal contrôlé vers la seule destination runtime, puis
  preuve propre à cette destination. Les continuations directes restent fermées,
  le mode non gardé et les vrais appels JSR/BSRF sont conservés. Les deux modules
  réels passent ensuite leurs preuves (118 et 36 octets) ; les douze bras utiles
  sont publics. Aucun nouvel import de code n'est nécessaire. Sept tests C natifs
  O0/O2 couvrent aussi les slots, contextes, mutations et une pile bornée ; huit
  tests d'entrées et des mutations privées complètent le contrôle.
- Option d'essai `DCRECOMP_TEST_STOP_ON_UNRESOLVED=1` : capture du premier défaut,
  puis exit(1) sans faux retour invité ; captures fermées et mémoire conservée par
  atexit. Douze processus natifs et 34 régressions ciblées passent. Le protocole
  d'observation active désormais cette option et exige un manifeste liant les
  hashes des sources, de l'EXE et du profil, pour refuser une ancienne construction.
- Nouvelle validation/reconstruction en cours sur
  `314aa1ee06e2d969e2e3d27f079c2cb83040c8daae2779be5b4e96f9e83c17ea`.
  Sources DC figées pendant ces opérations. Un ancien EXE privé b938 de
  691 556 352 octets a été supprimé après contrôle exact de son chemin, SHA et
  absence de processus ; journaux/captures et cache actif conservés.
- Lanceur : anciens correctifs/candidats facultatifs invalides ne bloquent plus
  le moteur intégré préparé et vérifié par SHA lié à son chemin exact. Corrections
  valides conservées, marqueurs du joueur inchangés. Six tests C# / vingt cas natifs
  passent, avec revue et relance indépendantes ; trois sous-cas de liens ignorés
  faute de privilège Windows. Le vrai WAV explicite reste embarqué avec son
  interrupteur. Aucun jeu personnel ou cache réel AppData/Documents n'est modifié.
- Preuves : `work/reprise-20261205/candidat-manuel.json`,
  `closure-real-proof/result.json`, `continuation-contract-review.json`,
  `construction-fermetures.json` et `validation-continuations/verification-dreamcast.json`.
  État détaillé de reprise : `work/reprise-20261205/etat-reprise.json`.
  Il faut encore observer les menus, une vraie course et la réponse aux commandes
  avant d'annoncer SR2 corrigé. `gameplay_verified` reste faux.

### Reprise du 5 décembre : textures BUMP et validation après Start

- Suite CPU/traducteur de la source `314aa1ee` : 483 tests, aucun échec ni
  erreur, 5 ignorés. Le profil passe ensuite à 85 blocs et 14 913 cibles :
  imports stricts de callbacks/modules observés, anciennes connaissances
  intégralement conservées. Voir `callbacks-batch/applied.json` et
  `callbacks-module-01979300/applied.json` sous `work/reprise-20261205`.
- Cause graphique confirmée sur le vrai essai SR2 : les polygones du logo
  utilisent le format PowerVR BUMP (TCW `2008A010`/`2008E010`). Le décodeur
  refusait ce format et le TA perdait les coefficients de luminosité offset.
  Le décodeur conserve maintenant les 16 bits des angles, le TA transmet les
  coefficients, et le shader calcule la luminosité. L'alpha des autres formats
  garde son comportement précédent. Les coefficients BUMP sont ceux du dernier
  sommet du triangle, même si les couleurs de base sont interpolées.
  Référence : [System Architecture, §3.4.7.3, p.118](https://segaretro.org/images/7/78/DreamcastDevBoxSystemArchitecture.pdf#page=118).
- Test de pixels sur le vrai pipeline TA/décodeur/OpenGL : huit échecs avant
  correction. Une revue trouve aussi l'interpolation erronée des coefficients
  (11 obtenu au lieu de 51). Après correction, 14 cas passent : angles, Q,
  saturation, ignore-alpha, UV32/UV16, couleurs flottantes, dernier sommet,
  sprite et témoins ARGB4444/RGB565. Le test du décodeur vérifie les 65 536
  valeurs, les dispositions twiddled/VQ et l'invalidation du cache. L'ancien
  test TA passe aussi. Rapports `pvr2-bump-*.log` et `guard-recovery/bump-review.json`.
- Construction SR2 uniquement : 24 cibles natives, puis mise à jour du seul
  rendu (4 cibles, sans retraduction du jeu). Source finale
  `e9720aad76715354bfcaf70625805fe1bfb66ea1fd24b1144aaf0edd954f1b59`,
  EXE `eed16bf8fe7b3303aeda2509c26bfdef1b36cb04997fbac191994bb0e64ea18d`.
  La sonde de disponibilité `--test-runtime` passe (ce n'est pas une validation
  de compatibilité du jeu). Aucun disque recopié.
- Essai réel `course-bump.json` : Start et A reçus par le jeu, logo en relief
  visible à la place du noir. L'ancien callback `01979300` est franchi, puis
  premier arrêt sur `01AA102C` : variante de module de 8 Kio dont deux octets
  d'instructions diffèrent des candidats déjà connus. Les gardes refusent
  correctement ces candidats ; import strict en préparation. Menus et vraie
  course toujours **non validés**. Aucun paquet personnel modifié et aucune
  nouvelle publication autorisée par cet état d'essai.

### Reprise du 6 au 10 décembre : menus visibles, attente sonore isolée

- Cause de l'absence des voitures et des textes : les Store Queues écrivaient
  correctement vers les miroirs RAM `0EF13000` / `0EF33000`, mais les accès
  mémoire du moteur ne reconnaissaient que `0Cxxxxxx`. Les six accès 8/16/32
  acceptent maintenant toute Area3 et appliquent le masque de RAM réel avec
  contrôle des bornes. MMU et QACR sont conservés. Référence Sega :
  [System Architecture, p.17](https://segaretro.org/images/7/78/DreamcastDevBoxSystemArchitecture.pdf#page=17).
  Seize cas / 2 112 assertions et les régressions MMU passent. Les vrais écrans
  SELECT GAME, SELECT CAR, SELECT TRANSMISSION et NAME ENTRY sont visibles.
- C2DMA : SAR2 progresse, DMATCR2 revient à zéro et CHCR2.TE est levé après le
  transfert. C2DSTAT conserve son traitement propre aux chemins TA/YUV et
  texture directe. Le test permanent couvre 266 assertions, dont la chaîne
  TLB → PREF → miroir RAM → paquet TA non nul et identique.
- Le callback mselect `0197B2F8` puis 212 autres débuts de fonction autorisés
  par sa vraie table `.pdata` ont été prouvés et ajoutés au profil privé.
  Le seul jeu reconstruit est SR2 ; profil 90 blocs / 15 785 cibles / 148
  entrées principales, EXE `da1ae7324f0c4223c890eaa65e4f47ce5ff013fff3aa5165bb5166cc3c832189`.
  Essais : `course-pdata-20261206`, `gel-nom-20261206`, `gel-son-20261206`.
- Nouvel arrêt après validation du nom : le jeu attend la fin d'un arrêt de
  buffer DSOUND. Les callbacks et les tâches sonores continuent à s'exécuter ;
  aucune preuve ne justifie de modifier EventModify ou de fabriquer une IRQ.
  Les deux voix de streaming ont été arrêtées à 735 échantillons, et l'anneau
  des notifications de progression est vide. Voir
  `work/reprise-20261205/confirmation-stop-20261210.json`.
- Cause sonore reproduite avec la véritable routine ARM du pilote : ses deux
  attentes utilisent 16 tours, beaucoup plus courts qu'un bloc de mixage de
  735 échantillons. Sans progression du mixer pendant l'exécution ARM : voix
  coupée et statut zéro. Avec progression synchronisée : trois échantillons
  réels produits, position 100 → 103, aucune coupure. Correction de l'horloge
  et de la réserve PCM en préparation ; cette reproduction seule ne valide
  pas encore une course.
- Correctif de fermeture sans nouvelle image : service limité à SDL_QUIT sur
  le fil Windows propriétaire de la fenêtre, avant la garde audio. Les autres
  événements restent en file ; fermeture VMU/SDL et atexit RAM conservés.
  Onze tests natifs passent et cinq mutations sont détectées. La croix doit
  encore être vérifiée sur l'essai réel après reconstruction.
- Collecte `.pdata` intégrée avec la feature explicite `sh4-pdata-v1` ; les
  anciennes preuves compactes restent rejouées en mode exports/init. Tables
  invalides refusées sans perdre ces anciennes sources ; gardes et confiance
  disque inchangées. Revue indépendante : 125 tests réussis, anciennes et
  nouvelles preuves réelles de 30 modules rejouées. Le lot complémentaire
  proposé (+493 cibles / un bloc de 1 700 octets) exige encore la preuve de
  toutes ses gardes natives avant application.
- Aucune nouvelle publication, aucun paquet personnel ou sauvegarde modifié.
  `gameplay_verified` reste faux jusqu'à une vraie course et ses commandes.

### Reprise du 11 décembre : programme principal et contexte FPU

- L'horloge AICA synchronisée et la réserve PCM sont intégrées. Les essais
  réels `course-horloge-20261211` et `course-programme-complet-20261211`
  franchissent l'ancienne attente DSOUND après NAME ENTRY. Ce passage ne
  constitue pas une validation de course.
- Le programme principal chargé est identifié par le vrai PROCESS WinCE et
  sa table `.pdata` (feature `sh4-process-pdata-v1`). Les 2 366 fonctions
  typées sont comparées au CODE du véritable RALLY2.EXE lu dans le disque.
  Le bloc principal auparavant tronqué est complété par 6 640 octets
  identiques au disque ; anciennes données et cibles restent conservées.
  Preuves privées : `main-pdata-20261211` et `course-callbacks-20261211`.
- Le dernier arrêt normal est une destination interne de switch, `0004725C`,
  et non un nouveau début de fonction. Huit tables indexées ont été bornées
  par leurs véritables comparaisons et comparées à la RAM et au disque. Dix
  destinations natives manquantes sont ajoutées, avec leurs gardes complètes.
  Profil privé : 91 blocs, 17 032 cibles, 164 entrées principales ; aucune
  baisse des gardes ou de l'autorité disque. Voir `main-switches-20261211`.
- La voiture présente encore des surfaces noires. Le shader omettait la
  couleur offset ordinaire et ignorait le choix flat/Gouraud du polygone.
  Onze nouveaux cas de pixels couvrent ces deux comportements ; neuf
  échouaient auparavant. Après correction, les 25 cas du pipeline réel
  TA/décodeur/OpenGL passent, dont les 14 témoins BUMP/alpha précédents.
  Le lien avec chaque surface noire de SR2 reste à vérifier en jeu.
- Des essais plus lents s'arrêtent aussi sur une lecture nulle pendant la
  sélection de voiture. Le noyau conserve un FPSCR scalaire pour la tâche,
  mais son propriétaire FPU reste nul. Le traducteur ne testait jamais SR.FD,
  donc les exceptions lazy-FPU du noyau n'étaient pas exécutées. Le contrôle
  est ajouté avant toute instruction FPU et avant LDS/STS FPUL/FPSCR :
  EXPEVT 800 hors slot, 820 dans un slot, VBR+100, reprise exacte contrôlée.
  Le noyau conserve la responsabilité de restaurer les registres ; aucun
  FPSCR n'est forcé dans le moteur. Référence :
  [Renesas SH-4 Software Manual, §5.6.2(11–12)](https://www.renesas.com/en/document/mas/sh-4-software-manual?language=en#page=131).
  Les 48 cas natifs synthétiques O0/O2 et huit cas TMU/Holly passent. En
  mode WinCE, les interruptions conservent l'état FPU et le FD laissés par
  le noyau ; les témoins du mode historique restent inchangés.
- Deux défauts associés sont aussi reproduits puis corrigés avant la
  reconstruction finale : un poll matériel au milieu d'un FMOV pouvait
  modifier son propriétaire FPU avant la validation des registres, et LDS
  FPSCR ne changeait pas la banque FR/XF. Les nouveaux transferts mémoires
  préparent leurs valeurs dans le cadre local, recontrôlent FD après les
  défauts MMU, valident FR et l'adresse, puis livrent l'interruption différée.
  Aucun verrou global ne reste levé pendant une suspension de fibre. Un
  helper commun applique le changement de banque lors de LDS(.L) et FRCHG.
  Trente-deux cas natifs O0/O2 couvrent aussi un vrai changement de fibre
  Windows dans le gestionnaire MMU. La lecture RAM réelle est contrôlée
  séparément pour sa livraison normale ou différée d'interruption.
  La première préparation de reconstruction a été arrêtée avant compilation
  native pour regrouper ces correctifs. La course et la voiture restent à
  qualifier sur le programme finalement construit.
- Aucun nouveau paquet, push GitHub ou message public à ce stade. Les sons
  de démarrage et leur interrupteur sont conservés. Travail sous Dossier IA,
  sans copie du disque et sans modification des jeux/sauvegardes personnels.

### Vérification native du 11 décembre : carrosserie rétablie

- La cause restante des trous noirs est reproduite avec les vrais triangles
  et la mémoire vidéo du jeu : le tri par matériau laisse les faces opaques
  éloignées recouvrir celles de devant dans la liste des transparents.
  Une prépasse de profondeur limitée aux triangles réellement opaques
  (RGB565, modulation RGBA, mélange alpha standard, trois alphas à 1,
  aucun volume/ombre/accumulateur) corrige le recouvrement. Le tri existant
  des vrais transparents est conservé. Neuf contrôles pixels supplémentaires
  passent, ainsi que les 25 témoins BUMP, alpha, offset et Gouraud.
- Le programme `0c5aec25e338efedf1352f83cffb222197d6f16ebd45f7a11d64d8a2335b277d`
  a été observé en sélection et en transmission : carrosserie et autocollants
  de la Peugeot 206 visibles sous plusieurs angles. La preuve native est
  `work/reprise-20261205/course-voiture-mmu-20261211/voiture-selection-corrigee.png`.
  Les deux essais n'ont ni erreur fatale ni cible native manquante. La course
  atteint 171 km/h ; fermeture manuelle par la croix pendant la course,
  sortie 0 et arrêt SDL propre, sans arrêt forcé.
- Les FPS restent en cours de correction. Le premier raffinement SIMD des
  pages 4 Kio passe les tests fonctionnels, mais sa seconde boucle ralentit
  les appels mémoire réellement relevés. Il ne faut pas présenter son
  benchmark synthétique favorable comme un gain de FPS. Les variantes sont
  comparées avec 196 contextes MMU du jeu, puis devront être revérifiées dans
  le programme reconstruit. Les gardes natives complètes restent conservées.
- Le raffinement retenu est ensuite séparé du chemin simple et déroule ses
  seize groupes à indices constants ; les groupes à un seul candidat sont
  également filtrés. Aucun résultat de traduction n'est mis en cache et
  chaque survivant passe encore les vérifications complètes de taille,
  ASID, partage, droits et double correspondance. Les 435 200 comparaisons
  différentielles O0/O2/scalaires et les témoins de mutation passent. Les
  32 tests MMU/FPU/mémoire et les 36 tests des gardes passent après mise à
  jour de leurs extractions du helper réel et d'une dépendance de fixture.
- Construction incrémentale `96908c9c2f83a9d349c9c37bb2420e4d268c71656120cb10c543e85b97baa2ee`,
  programme `cc5c3b8f06c6e2e056616ef612a1f07675d4a924b07a69e1ff72c8baf83c13f7` :
  quatre minutes natives, sortie 0, aucune erreur fatale ni cible manquante,
  sources/profil/disque inchangés. Sur une phase de course proche, le débit
  passe de 8,30 à 9,67 images rendues/s (+16,5 %), et la médiane des images
  lentes de 119 à 99 ms. Les trajectoires et les instants HUD diffèrent
  légèrement : le gain est indicatif, la fluidité reste basse. Voir
  `performance-20261211/comparaison-native-fps.json`. Les variantes privées
  supplémentaires n'apportent pas de gain global établi ; elles ne sont pas
  intégrées. Aucun autre jeu recompilé, aucune nouvelle publication.


### Reprise du 12 décembre : FPS et reprise après interruption

- La vérification complète du code conserve toutes les comparaisons d’octets.
  Un cache de traduction de pages de 1 Kio est limité à une seule vérification,
  dans un instantané du CPU. Les résultats du walker et les échecs ne sont pas
  mémorisés ; un appel au walker invalide les traductions locales. Le compteur
  URC du CPU temporaire conserve les mêmes avances que les recherches originales.
- Les essais plus rapides ont révélé un plantage noyau : retour sur un ancien
  PC d’épilogue, puis écriture à `0x14`. RTS mémorise désormais PR avant son
  instruction de délai, puis publie cette destination dans PC après le délai.
  Les instructions qui changent PR dans le délai restent correctement gérées.
- READ32 pouvait traduire l’adresse, livrer une interruption qui change l’UTLB,
  puis lire l’ancienne adresse physique. La traduction suit maintenant le point
  de livraison de l’interruption, comme les lectures de 8 et 16 bits. Les accès
  flottants différés et les accès P4 conservent leurs règles propres.
- Validation ciblée : 65 tests de gardes/MMU/FPU/RTS, 86 tests de continuations
  et 8 tests d’ordre READ32 réussis. Les preuves natives comprennent les slots
  qui modifient PR et 672 exécutions READ32/interruption/UTLB à O0/O2.
- Moteur `3dc30d...`, exécutable `40514c8d...` : deux essais de 240 s avec son et
  rendu réels terminent avec code 0 et arrêt SDL propre, cache local activé puis
  désactivé dans le même exécutable. Aucun défaut fatal, appel inconnu ou erreur
  de continuation. Sources, profil privé, disque original et sauvegardes protégés.
- Sur une portion comparable du même circuit (HUD ~26–40 s), environ 15,0 FPS
  avec le cache contre 10,2 sans, soit +46,8 %. Le décalage entre les fenêtres
  est de 0,25 seconde de jeu ; une deuxième fenêtre donne +47,6 %. Comparaison
  avec l’ancien moteur stable : ~10,8 vers ~15,0 FPS. Les moyennes cumulées des
  menus ne servent pas à ces mesures. La fluidité reste basse.
- Une pause de rendu de 7,9 s apparaît après la fin de course ; CPU, IRQ et ARM7
  continuent et le rendu reprend. Ce n’est pas le plantage précédent. Sa cause
  précise reste à étudier avant de la déclarer corrigée.
- O2 est retenu uniquement pour les deux tables d’identité. Deux commandes C
  sur 592 changées ; les routines traduites et les 654 sources/en-têtes générés
  conservent leurs octets. Moteur final `f70e7ed6...`. Deux essais de 240 s de ce
  moteur terminent proprement. Le petit gain isolé O2 reste indicatif (~2,6 %).
- Deux variantes supplémentaires (retour sur clé absente et comparaison courte
  2/4/8) ont passé 38 tests puis un essai natif propre, mais leurs FPS ne gagnent
  pas nettement. Elles sont retirées : les 654 empreintes générées retrouvent
  exactement l’état pré-essai. Les preuves de l’essai rejeté sont conservées.
- Dernier exécutable réellement testé puis empaqueté : `186b21e7...`, essai
  `fps-final-retenu-20261212.json`, 241,394 s, retour 0, arrêt SDL propre,
  empreintes protégées inchangées. Course ~26–41 s : 15,284 FPS ; ancienne
  référence ~24–39 s : 10,807 FPS (+41,4 %). Fenêtre voisine : 14,709 FPS.
- Un seul livrable local est créé : `outputs/Sega Rally 2 - corrige.exe`,
  768451507 octets, SHA256 `0105e8aab94ec86f8d74148a61a582094369532f58b269e25993ce49c4cd219f`.
  Archive relue/CRC/SHA vérifiés ; profil 91 blocs/17032 cibles/164 entrées/3
  preuves WinCE. Le paquet source avait changé depuis le plan : son ID actuel
  `b43ae30e8569465dbb133787e14ef9ca` est préservé. Disque et BOOT identiques aux
  entrées natives testées. Ancien paquet et sauvegardes non modifiés.
  Le WAV réel de démarrage et son choix ON/OFF sont conservés. Aucune publication.
- Rapports : `work/reprise-20261205/performance-20261212/`,
  `construction-fps-rts-irq-20261212.json`, `construction-tables-o2-20261212.json`.
  Aucune installation ni publication réalisée pendant ces corrections.

### 12 décembre après-midi : course à 62 images/s (traductions et gardes mémorisées)

- Mesure de départ en course : 4,6 % du processeur pour le code du jeu, environ
  65 % pour les gardes et la traduction d'adresses.
- Raccourci de traduction (`sh4_cpu.c`, bloc MMU) : 256 cases par page de 4 Ko,
  clé VPN + ASID + SR.MD + MMUCR.SV. Remplie seulement après une recherche
  complète réussie, par la seule entrée qui puisse répondre ; pages de 1 Ko
  exclues. Entrée UTLB relue à chaque usage, URC avance comme avant. Réservé au
  processeur du jeu, jamais à ses copies. Vidé à la reprise d'un état.
- Gardes mémorisées (`sh4_guard_memo.h`, `emission_identity.py`,
  `apprentissage._guard_memo`) : une preuve réussie note ses pages (12 au plus),
  leur version et leur traduction. Ces pages passent en lecture seule ; une
  écriture déclenche une exception qui change la version. Les traductions sont
  revérifiées à chaque reprise. Une page écrite 8 fois en 1 s n'est pas gardée
  pendant 4 s. Les gardes restent toutes en place.
- `g_api` : masque des places occupées et adresses de retour côte à côte.
- Interrupteurs : `PHANTOM_DC_TLB_DISABLE`, `PHANTOM_GUARD_MEMO_DISABLE`,
  `PHANTOM_GUARD_MEMO_CHECK` (refait la preuve complète et signale `ECART`),
  `PHANTOM_GUARD_MEMO_STATS`.
- Contrôle : même course avec `CHECK`, 121 362 474 reprises, 0 écart.
- Sega Rally 2, course Desert, même scénario : 12-15 → 62-63 images/s. Essai de
  240 s avec son et direction, deux courses : surtout 62, avec des passages à
  31-41 dans la première. Saisie du nom 15-21 → 31-37, creux à 17. La voiture
  suit la gauche et la droite. Pause sans image après la course : environ 6 s.
- Crazy Taxi 2 reconstruit à part, même lieu en ville : 31 → 60-62 images/s.
- Suite : 670 tests, 7 erreurs. Les mêmes 7 échouent avec l'ancien moteur : ces
  essais n'ont pas suivi des changements plus anciens (RTS, journal PVR,
  `wince_loaded_modules.py`).
- Moteur `7d2c7b3a…`, exécutable `a10da2c3…`. Livrable local à côté de celui de
  Codex : `outputs/Sega Rally 2 - rapide.exe`, SHA256 `bdb66cb4a8bc8ab1…`, relu
  entièrement mais pas lancé depuis ce fichier. Aucune publication.

### 12 décembre au soir : jeux en panne, un par un (retours d'appel, apprentissage)

- **Retours par saut** (`recompiler/sh4_call_frame.h`, `apprentissage._call_frames`,
  `threads.c`) : un appel du jeu est un appel natif, mais une routine SH-4 peut
  rendre la main par `jmp @r2` (PR sauvé dans un registre) ou finir par un `rts`
  vers une autre adresse. Chaque appel du répartiteur garde son adresse de retour
  et sa pile. Saut vers les deux : retour. RTS ailleurs : le jeu continue là-bas,
  puis l'appel se termine. Non suivis : RTE, changement de tâche, retour chez un
  appelant plus lointain, Windows CE (déjà fait par `sh4_cpu.c`).
  `PHANTOM_CALL_FRAMES_DISABLE=1` rend l'ancien comportement.
- **Points opaques de la liste transparente** (`objet_a_points_opaques`, pvr2_render.c) :
  en tri automatique, la console trie point par point ; nous classons des objets
  entiers. Shenmue envoie ses personnages dans cette liste : les yeux et la bouche de
  Ryo, posés derrière la peau, étaient dessinés après elle. Avant les couleurs, les
  objets au mélange ordinaire inscrivent la profondeur de leurs points opaques. Elle
  est posée un rien plus loin (0,9999995) : deux plans confondus mais découpés
  autrement diffèrent aux derniers bits. Test : `test_points_opaques.py`.
  `PHANTOM_DC_SANS_POINTS_OPAQUES=1` rend l'ancien dessin.
- **Retour plusieurs appels plus haut** (`far_return`, threads.c) : les scènes de
  Shenmue sont des scripts compilés qui ont leur propre pile (r13). Leur pause
  (0x8C3C696C) dépile les registres de l'appelant du script et part chez lui : deux
  appels natifs, ou plus, sont à abandonner. Quand l'adresse et la pile sont celles
  d'un appel en cours plus lointain, la pile native est relue avec les tables de
  déroulement de Windows (`RtlVirtualUnwind`) et le répartiteur de cet appel reprend
  comme si sa fonction venait de revenir. Rien de plus à chaque appel. Pas à travers
  une exception ; pas sous Windows CE. Test : `test_retour_lointain.py`.
  Symptôme d'avant : appel à l'adresse 0, puis arrêt avant l'introduction.
- Piège : le répartiteur a deux variantes. Les jeux livrés sont construits avec
  `DCRECOMP_ABI_CHECK` ; un correctif posé sur l'autre branche passe les tests
  sans rien changer aux jeux. `test_retours_par_saut` couvre les deux.
- **Adresses impaires** : une constante impaire devant un appel n'est plus une
  fonction (Jet Set Radio ne se construisait pas).
- **Fonctions feuilles** (`_dans_du_code`, `cible_appelee`) : une cible vraiment
  appelée est acceptée si le code se lit d'un bout à l'autre. La capture peut
  commencer au milieu d'un mot long : `base` donne l'alignement.
- **Tables d'adresses de JMP** (`_address_jump_table_targets`) : copie mémoire
  déroulée de la bibliothèque Hitachi, 17 entrées d'un coup.
- **Appels d'un bloc à l'autre** (`appels_par_constante`, `add_known_calls`) :
  suivis avant chaque traduction au lieu d'attendre un essai par étape.
- Toy Commander : 0 → 4260 images en 90 s, menus puis mission.
- **setjmp rangé dans un autre bloc** (`setjmp_entre_blocs`, option
  `--setjmp-externes` du traducteur) : Jet Set Radio garde son setjmp
  (0x8C013A68) dans un programme et l'appelle d'un autre. Non reconnu, chaque
  changement de tâche créait une tâche neuve ; la 65e n'avait plus de place et
  le jeu sautait dans un texte. La table pleine est maintenant dite dans le
  journal (`[THREAD] table pleine`).
- **Flottants lus par `mova`** : comptés comme constantes par `_dans_du_code`.
- Jet Set Radio : 0 → 2940 images en 90 s, jusque dans la partie (34 images/s).
- **Vitesse** (`translate_blocks`, `_registre`) : blocs traduits ensemble
  (11 blocs : 3 min 30 → 40 s, 1 Go de mémoire), registres d'identité gardés
  entre deux essais (6,4 s → 1,1 s par bloc inchangé). Un tour complet de Jet
  Set Radio, traduction et compilation, hors essai : 3 min → 2 min.
- **Blocs décalés** (`test_blocs_decales.py`) : une image de code relue en mémoire
  à une autre adresse garde ses fonctions. Quake III : 1260 → 3420 images.
- **« Tops dus »** (`dc_jeu_dessine`, `test_tops_dus.py`) : les VBlank manqués ne
  sont rattrapés que si le jeu n'a lancé aucun rendu depuis 100 ms. Chicken Run
  recevait des rafales de VBlank et passait son film. `PHANTOM_DC_TOPS_DUS=0`.
- **Fichiers pathologiques** (`longest_straight_accesses`) : des données prises
  pour du code donnent une fonction sans étiquette. Au-dessus de 512 accès
  mémoire de suite, le fichier est compilé en `-O0`. Temps de clang -O1 mesuré :
  50 accès 0,2 s, 200 → 1,1 s, 400 → 4,3 s, 3310 → environ 20 min.
  Vigilante 8 entier : 1890 → 541 s.
- **Constantes prises pour des BSR** (`_literal_words`) : un mot chargé par
  `mov.l/mov.w @(PC)` n'est pas un appel. F355 en avait plus de 2000 sur 7300,
  qui coupaient ses fonctions. Ils restent des entrées internes possibles.
- **Switch dans une fonction qui a fait un setjmp** (`_switch_arms`,
  `_saves_context`) : les bras connus du `braf/jmp` restent dans la fonction
  traduite. La quitter, même par un saut gardé, périme le point de reprise ; le
  longjmp suivant ouvrait une fibre neuve (ordonnanceur de F355, 0x8C0F44CE).
- **Places des tâches mortes** (`place_morte`, `oublier_perimees`, `threads.c`) :
  F355 garde une cinquantaine de tâches en attente, et chaque tâche finie ou
  annulée laissait en plus sa fibre garée. Table de 256 places ; pleine, elle
  reprend celles dont le contexte, sur leur pile, a été écrasé ou remplacé
  (`temoin` : où l'adresse de retour est empilée). Sans preuve, la tâche reste.
- **Tables de switch loin du saut** (`_far_table`, `_masked_table_arms`) : la
  table est donnée par `mov.l @(PC)` (Vigilante 8, 0x8C06A872), par une `mova`
  jusqu'à 40 instructions plus haut (Jedi Power Battles, 0x8C0BD364), ou bornée
  par un `and #masque` et placée n'importe où (copies de Windows CE, Shenmue).
  Sur les 40 jeux : aucune branche perdue, 3 à 191 en plus dans 15 d'entre eux
  (GTA 2 : 191). Ces branches étaient découvertes une par essai.
- **Découpe par carreaux** (User Tile Clip, `PVR2_ZONE`, `poser_zone`) : elle
  était ignorée. F355 dessine son rétroviseur plein écran, gardé dans un petit
  cadre : il couvrait la route. Utilisée aussi par Alone in the Dark, Sonic
  Adventure 2, South Park Rally, Tony Hawk 2, Quake III, Vigilante 8.
- **Passes d'une image** (`lire_regions`, `pass_start`, `TA_LIST_CONT`) : le
  tableau des régions demande une ou plusieurs passes par carreau, chacune avec
  son bit de tri (29) et de profondeur gardée (30). Entrées de six mots si
  FPU_PARAM_CFG bit 21 (tous les jeux Kamui) : c'est là qu'est le mode de tri,
  et non dans ISP_FEED_CFG. V-Rally 2 met son tableau de bord dans une seconde
  passe pré-triée : il était caché par le décor, menu pause compris. En mode
  pré-trié, la comparaison et l'écriture de profondeur du polygone comptent.
  Le journal écrit « [PVR2] image n : x passe(s) sur y demandée(s) ».
- **FSRRA(0) = infini** (`sh4_fsrra`, `test_racine_inverse.py`) : Vigilante 8
  calcule racine(x) par 1 / FSRRA(x) (0x8C0A4740). Rendre 0 donnait une vitesse
  infinie à un véhicule arrêté, puis NaN dans la caméra, écran noir. Trouvé en
  suivant le premier infini avec `PHANTOM_DC_WATCH_ZONE` (valeur sur 32 bits).
- **Tâche relancée sur sa pile** (`threads.c`, `remplacer_relancee` et
  `relancee_ici`, `test_tache_relancee.py`) : le noyau du jeu arrête une tâche
  et la relance par RTE, à la même entrée et sur la même pile. L'ancienne fibre
  était reprise à la place de la nouvelle. Signe au journal : « new thread »
  deux fois avec la même entrée et la même pile, puis « left the stack
  unbalanced » de quelques mots. Soul Fighter (lecteur de films, 0x8C066354) et
  Tony Hawk 2 (tâche principale, 0x8C03C55C). Ne pas élargir aux contextes
  rétablis : chez F355, l'ancienne fibre du lanceur porte une tâche vivante.
- **Parcours rapide** (`static_recompile.py`, `_flow` ; `emission_identity.py`,
  `Node`, `test_parcours_rapide.py`) : recherche des fonctions de Toy Story 2
  331 s → 37 s, mémoire 9,5 → 6,1 Go, code produit identique.
- **Saut vers une autre tâche** (`_popped_jump`, `sh4_jump_to_task`,
  `sh4_jump_switched`, `test_saut_vers_une_tache.py`) : la bibliothèque de tâches
  de Sonic Adventure (0x8C099990) finit par `mov.l @r15+,r0 ; jmp @r0` après
  avoir chargé la pile de la tâche suivante. C'est un retour chez elle, pas un
  saut. Au premier départ d'une tâche, PC est son entrée et PR l'adresse de fin :
  threads.c prend PC. Trace : « switch … saut ». Seul jeu des 40 dans ce cas.
- **Table des points de reprise pleine** : le message FATAL groupe maintenant ce
  qui la remplit (pile, retour, tâche). Un point caché par un plus récent (même
  pile, même retour) ne peut plus être choisi : il cède sa place.
- **Fonctions que rien ne désigne** (`fonctions_apres_fin`,
  `test_fonctions_apres_fin.py`) : code placé juste après la fin d'une autre
  fonction, ajouté d'avance aux entrées du programme et des blocs du disque.
  Couvre 94 à 98 % de ce que les essais découvraient une partie après l'autre.
- **Écriture en parallèle** (`--jobs`, `test_ecriture_parallele.py`) : fichiers C
  du programme principal partagés entre processus, sortie identique.
- **Région de la console** (`dc_bios.c`, `disc_region`, `test_region_console.py`) :
  la console annoncée suit l'en-tête du disque (JUE). Unreal Tournament (2) est le
  disque américain (T15125N) : annoncé « Europe, français », il cherchait
  ENTRY_FRT.DAT, absent, puis prenait un reste de sa pile pour une taille. Les 39
  autres disques de la bibliothèque sont européens et ne changent pas.
- **Interpréteur SH-4** (`interprete.c`, `test_interprete.py`) : filet pour le code
  inconnu, choisi par le répartiteur quand rien d'autre ne convient. Il note le code
  pour l'apprentissage. `PHANTOM_DC_INTERPRETE=0` le coupe,
  `PHANTOM_DC_INTERPRETE_STATS=1` affiche ses compteurs, journal `[INTERPRETE]`.
- **Copies de mémoire partagées** (`learn.c`, `test_copies_partagees.py`) : 48 copies
  par essai, mais un point dont le code est identique dans une copie déjà prise la
  réutilise. Sous MMU, seulement si les pages sont toujours contiguës.
- **TST.B/AND.B/XOR.B/OR.B #imm,@(R0,GBR)** (0xCC à 0xCF) : traduites.
- **Retour caché par une tâche** (`apprentissage.py`, `test_retours_par_saut.py`) :
  `sh4_stack_switches` est lu après la fonction, pas avant. Lu avant, un changement
  de tâche aller-retour pendant l'appel faisait oublier un retour par PR
  (Shenmue II, 0x8C039B40 → 0x8C039CAC) et abîmait les registres.
- **GD-ROM : une seule place de commande** (`dc_bios.c`, `gdc_occupe`) : ReqCmd rend
  0 tant que le résultat précédent n'a pas été relevé (2 ou -1 par GetCmdStat),
  sauf InitSystem, ABORT du même numéro, RESET, ou 3 s sans question. Les flux
  (38, 39) ont leur propre suivi. Shenmue II envoyait la commande 34 pendant une
  lecture ; acceptée, elle faisait oublier la lecture et l'écran restait noir.
- **Fin de liste sans en-tête** (`pvr2_ta.c`, `test_fin_de_liste.py`) : le type vient
  alors du marqueur lui-même. Sega GT : 3 → 33 images/s.
- **Plan de fond** (`pvr2_render.c`, `lire_fond`, `test_plan_de_fond.py`) :
  ISP_BACKGND_T/_D, trois sommets lus par le bus 32 bits à PARAM_BASE (arrondi au
  méga-octet) + étiquette ; attributs prolongés par le plan des trois sommets. Il
  écrit la profondeur : ce qui est plus loin que lui est caché. Avant : bleu fixe
  (0, 0, 25) dans tous les jeux. Description illisible : noir.
- **Largeur de l'image** (`g_largeur`) : 640, 320 si VO_CONTROL bit 8, double si
  SCALER_CTL bit 16. Films de Dino Crisis. Les images de 240 lignes ne sont pas
  traitées (aucun jeu rencontré).
- **Chercher une panne sans erreur** : `work/a1212/tmp/poser_zone.py` (toute une zone
  par l'interpréteur : même panne = pas la traduction), `poser_arbre.py` (arbre des
  appels et mémoire à un instant), `poser_etats.py` (chaque changement de mots
  choisis, avec l'heure et la fonction), sur la copie `garde/<jeu>`.
- **`-g0`** sur le code traduit : environ 25 % de compilation en moins.
- **Niveaux compressés (PRS) de Sonic Adventure 1 et 2** : le code des niveaux est
  décompressé en 0x8C500000 (SA2), 0x8C900000 et 0x8CB80000 (SA1) ; l'apprentissage
  ne prend que ceux que l'essai atteint.
- **Instruction impossible sous Windows CE** (`sh4_illegal_instruction`) : un appel vers
  un endroit sans aucune instruction lève EXPEVT 180 (VBR+100) dans le noyau du jeu,
  qui ferme le programme fautif. Nightmare Creatures II contient encore l'outil de mise
  au point « Windows CE Shell », qui appelle 0xAC008000 sans fin. Seulement si le noyau
  peut la prendre (VBR posé, BL à 0, pas d'interruption en cours).
- **SB_RBSPLT** (0x005F68A0) : seul le bit 31 existe sur la console du commerce ; le
  noyau de Windows CE y écrit FFFFFFFF et relit, pour savoir où il tourne.
- **Sort-DMA** (`sort_dma`, dc_hardware.c) : table SB_SDSTAW (mots de 16 ou 32 bits selon
  SB_SDWLT), base SB_SDBAAW, adresses par 32 octets si SB_SDLAS. Chaque morceau porte sa
  taille au mot 6 (0 = 256 paquets) et le suivant au mot 7 (1 = fin de chaîne, 2 = fin).
  Les jeux Windows CE envoient ainsi tout ce qui est transparent ou trié.
- **Voies G2** (`g2_depart`, `g2_lire_depart`, dc_hardware.c) : le registre de départ vaut
  1 pendant le transfert **et jusqu'à l'accusé de réception de l'interruption de fin** si
  le jeu l'a demandée (64 lectures au plus, pour une attente interruptions coupées) ; un
  second départ est ignoré. Il se lisait toujours 0 : 102 Dalmatiens
  relançait le même transfert, recevait une fin de trop et perdait la demande suivante
  (film figé). Le défaut existait depuis le début ; un nouveau rythme l'a montré.
- **Tâche relancée après un appel système de Windows CE** (`sh4_ended_by_rte`,
  threads.c) : le programme reprend au PC du RTE, pas à PR, resté dans le noyau.
- **Profondeur** : `gl_FragDepth = z × 2^-40` dans un tampon de flottants 32 bits. Rien
  n'est arrondi : deux valeurs voisines restent rangées. Avant : minimum de 1e-6, puis
  logarithme sur 24 bits, et les films des Tomb Raider restaient noirs.
- **Film noir avec le son** : `PHANTOM_DC_YUV_TRACE=1` (images reçues ; une image plus
  petite que la texture n'est jamais comptée « complète »), puis
  `DCRECOMP_TRACE_GEOM_FRAME=<image>` (profondeur et comparaison de chaque dessin).
- `work/a1212/copie.sh [patch.py…]` : copie du moteur et de ses tests dans
  `work/a1212-copie`, pour tester pendant qu'un jeu se construit.
- Sonic Adventure (3e19) : 1800 → 3420 images, introduction à Station Square.
- Toy Story 2 (887c) : 3420 → 4320 images, en jeu. Tony Hawk 2 : 1080 → 4800, en
  partie. Soul Fighter : 1380 → 5280, en combat.
- V-Rally 2 (062b) : 2160 → 5400 images, en course, 59 images/s.
- Jedi Power Battles (293a) : 1260 → 5520 images, en combat ; construction 1672 s → 544 s.
- F355 (moteur 062b) : 0 → 5280 images en 90 s, en course, 59 images/s.
- Vigilante 8 (fc28) : 1560 → 4140 images, en partie, sans erreur.
- Sonic Adventure 2 (ffcf), Unreal Tournament (d317) et (2) (d317 puis c82b) : en jeu,
  5100 images et 56 images/s pour les deux Unreal.
- Shenmue II (c82b puis moteur relié) : 5580 images, 29,7 images/s, du bateau aux rues
  de Hong Kong. Sega GT : 3120 images en 100 s, démonstrations en 3D. Dino Crisis
  (5ae6) : partie commencée, l'héroïne se déplace, 32 images/s. Rainbow Six (5ae6) :
  en mission, 60 images/s dans les menus.
- Windows CE (moteur a9f1 puis relié) : Nightmare Creatures II 0 → 9480 images en 150 s,
  en jeu (cellule, pause) ; Tomb Raider La Révélation Finale, Chronicles et Sur les
  Traces de Lara Croft : films, titre, en jeu, inventaire, 32 à 41 images/s.
- Outils et journaux : `work/a1212/`.

### 16 décembre : interruptions pendant les boucles d'attente (House of the Dead 2)

- **Symptôme** : House of the Dead 2 se figeait environ 3 démarrages sur 100, vers 20 s
  (écran fixe, boucle en 8C462FA2, pointeur de scénario 0C27B698 nul). Ancienne version
  aussi (22 sur 600 démarrages).
- **Cause** : le moteur ne regarde les interruptions qu'aux accès à la mémoire (un sur
  256). La temporisation « dt r4 / bf » du jeu (8C0AD474, 50 000 tours entre deux
  questions au lecteur) n'en fait aucun. L'interruption d'image tombait donc toujours
  dans le code d'après, dont le serveur bas niveau de la bibliothèque de fichiers CRI
  (8C0BF9F6, appelé sans verrou). Entre « morceau du tampon pris » (GetChunk, retour en
  8C0BF986) et « lecture envoyée », l'interruption relançait ce serveur sur la même
  demande : longueur 0 écrite dans la demande (0C51DE14 + 0x28), morceau de 0x800 octets
  perdu, lecture du répertoire 0x3DD96 jamais envoyée, mauvais fichiers chargés.
- **Correctif** (traducteur, avec `--irq-on-sr`) : le saut arrière d'une boucle de
  256 octets au plus, sans lecture, écriture ni appel, appelle `sh4_tour_sans_memoire`
  (sh4_cpu.h) : chaque tour compte comme un accès. Le texte ne change pas pour les
  autres boucles ni sans `--irq-on-sr`. House of the Dead 2 : 136 boucles concernées.
- **Preuves** : `test_boucle_sans_memoire` (14 cas, 14 défauts volontaires vus par
  `work/a1212/mutations_boucle.py`). House of the Dead 2 : 0 lecture perdue sur 882
  démarrages (avant : 24 sur 900).
- **Outils** : `work/a1212/court_hotd2.py` (démarrages de 2,5 s, cinq à la fois),
  `vue_ram.py` (désassemble une photo de la mémoire), traces `PHANTOM_DC_GD_TRACE`,
  `PHANTOM_DC_EXC_TRACE`, `DCRECOMP_TEST_POLL_WATCH`, `PHANTOM_DC_RAM_A`.

### 16 décembre (soir) : opérations indivisibles de Windows CE (Nightmare Creatures II)

- **Symptôme** : Nightmare Creatures II s'arrêtait environ 1,5 fois sur 100 essais d'une
  minute, vers 40 s, sur « instruction exception returned to its fault: 00000000 ».
  L'appel système FFFFEFEB de la tâche principale (appel vers un autre programme, retour
  attendu 01D95420) revenait à 01E18EDC, l'adresse de retour d'une attente faite par une
  autre tâche, puis à 0.
- **Cause** : le noyau range le retour de chaque appel dans un bloc pris dans une
  réserve (pCurThd+0x18 → bloc, retour à +4). Le même bloc avait été donné à deux appels
  en cours. La prise et la remise d'un bloc sont des opérations indivisibles de Windows
  CE, rangées entre 0x5B80 et 0x5C00 (une par tranche de 8 octets, appelées par exemple
  depuis 8C015556 et 8C015986). Le gestionnaire d'interruption (8C01274A) et le changement
  de tâche (8C01231A) ramènent le point de reprise au début de la tranche quand une
  interruption tombe dedans : l'opération est recommencée. Le moteur, lui, reprenait le
  code natif au milieu de l'opération. Si le noyau avait changé de tâche pendant
  l'interruption, l'autre tâche prenait le même bloc.
- **Correctif** (sh4_cpu.c, `zone_indivisible`) : sous Windows CE, `sh4_poll_irq` ne livre
  aucune interruption tant que cpu->pc est entre 0x5B80 et 0x5C00 (cpu->pc reste sur
  l'entrée de la fonction appelée jusqu'à son RTS). L'interruption arrive quelques
  instructions plus tard, ce qui revient au même pour le jeu. Les horloges (son,
  balayage) avancent toujours ; toutes les livraisons passent par `sh4_poll_irq`.
- **Pas dû au moteur f6a1** (boucles sans mémoire) : l'ancienne version s'arrête aussi
  (2 sur 120) ; ses 0 arrêt sur 29 du premier essai étaient de la chance.
- **Preuves** : `test_zone_indivisible` (4 essais, 12 défauts volontaires vus par
  `work/a1212/mutations_zone.py`). Essais d'une minute, dix à la fois, avec les appuis
  du testeur : moteur corrigé (775f) 0 arrêt sur 120 ; ancienne version (2c9f) 2 arrêts
  sur 120, dont le même retour à 0 ; avant la correction, 5 retours à 0 sur environ 360.
  Copie de diagnostic corrigée : 0 retour à 0 sur 240, mais 1 lecture à une adresse
  invalide (00E56789, code du jeu 0008B224) au second chargement d'une partie, après un
  retour au menu par les appuis automatiques ; non revue sur le moteur corrigé.
- **Autres jeux Windows CE** (recompilés le soir même, moteur 775f) : Sega Rally 2 et les
  trois Tomb Raider. Sega Rally 2 avait la même faute au démarrage : le gestionnaire de
  défaut MMU 8C012510 ne revenait pas à l'accès, pile finissant en 00005B90. Démarrages
  courts : ancienne version 4 arrêts sur 280, moteur corrigé 1 sur environ 295 (même
  message, vu une fois, au premier essai après la construction). Point encore ouvert :
  une coupure qui ne passe pas par `sh4_poll_irq`, ou un défaut MMU à l'intérieur de la zone.
- **Outils** : `work/a1212/repete.py` (essais d'une minute en parallèle, avec les appuis
  du testeur, garde les journaux des arrêts). Les relevés de diagnostic (anneau
  d'événements, contrôle fibre/tâche du noyau KData+0x94, blocs d'appel) ont servi dans
  une copie du moteur et ne sont pas dans le vrai.
