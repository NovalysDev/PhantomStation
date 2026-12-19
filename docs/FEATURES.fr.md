# PhantomStation — guide des fonctions

[English](FEATURES.en.md) · [Installation et versions d’essai](../README.md) · [Contribuer](../CONTRIBUTING.md)

Ce guide décrit les sources du **19 décembre 2026**. PhantomStation réunit plusieurs moteurs de recompilation et portages dans une interface Windows français/anglais : **PlayStation, PlayStation 2, NES, Super Nintendo, Nintendo 64 et Dreamcast**. Vous fournissez vos propres images de jeux.

Le projet reste expérimental. Une compilation réussie, un écran de démarrage ou une courte partie ne prouvent pas qu’un jeu est jouable jusqu’à la fin. Les fonctions dépendent du moteur, du jeu et de sa révision. **Un ancien EXE conserve les fonctions et raccourcis de son moteur jusqu’à sa reconstruction** ; mettre à jour la bibliothèque ne reconstruit pas tous vos jeux.

## Préparer un premier jeu

1. Installer la version d’essai suivant le [README](../README.md), puis ouvrir PhantomStation. Un simple téléchargement des sources ne remplace pas les moteurs et outils nécessaires.
2. Choisir **FR** ou **EN** dans la barre latérale. Ce choix est mémorisé pour l’interface et les nouveaux lanceurs ; il ne traduit pas le jeu.
3. Dans **Compilation**, sélectionner la console et ajouter l’image. Pour un jeu PS1 ou Dreamcast sur plusieurs disques, ajouter ses disques dans l’ordre. Les pistes BIN d’un même CUE ne sont pas des disques séparés.
4. Vérifier le titre, le nombre de joueurs et le dossier de sortie. Les choix de création ne sont pas identiques pour les six consoles.
5. Facultativement, choisir une jaquette et un fond de lanceur. Régler **Cœurs pour compiler**, puis lancer la création du programme.
6. Lire le résultat et les éventuels avertissements, notamment SBI sur PS1. Après création, retrouver le jeu dans **Jeux**, ou utiliser les commandes pour ouvrir le projet, le dossier de sortie ou lancer le programme.
7. Ouvrir les réglages du jeu, vérifier la manette et les sauvegardes, puis sélectionner **JOUER**. La création unitaire peut proposer un raccourci sur le Bureau et, séparément, de mettre des images d’origine dans la Corbeille après vérification du paquet. Conserver ces images et des copies des sauvegardes pendant les vérifications en jeu.

### Formats et joueurs à la création

| Console | Images acceptées par ce parcours | Joueurs proposés | Particularités |
| --- | --- | --- | --- |
| PS1 | `.cue` avec toutes ses pistes `.bin`, `.bin`, `.iso` | 1 à 4 | Plusieurs CD du même jeu ; options PS1 de résolution et BIOS expérimental. |
| PS2 | Une `.iso` | 1 ou 2 | Pas de CUE/BIN ou CHD dans ce parcours ; pas de multitap PS2 implémenté. |
| NES | `.nes` | 1 ou 2 | Compatibilité dépendante du mapper et de la cartouche. |
| SNES | `.sfc`, `.smc` | 1 à 5 | Multitap et matériel spécial uniquement selon les capacités du moteur et du jeu. |
| N64 | `.z64`, `.n64`, `.v64` | 1 à 4 | Moteur commun hybride ; GoldenEye Europe/PAL suit un parcours dédié. |
| Dreamcast | `.chd`, de 1 à 8 disques du même jeu | 1 actuellement | Le backend possède davantage de ports, mais le parcours de création ne certifie pas quatre joueurs. |

Un BIN/ISO PS1 sans CUE reçoit un descripteur simple ; cela ne reconstitue pas une description multi-piste manquante. Les ensembles multi-CD doivent être compatibles avec le programme compilé : choisir plusieurs jeux ou révisions différentes ne crée pas un ensemble valide. Le parcours Dreamcast exige notamment un programme de démarrage identique entre les disques.

### Cœurs, progression et espace disque

**Cœurs pour compiler** règle le parallélisme de la construction, pas le nombre de cœurs utilisés par le jeu ni ses FPS. **Automatique** tient compte du processeur, laisse une réserve pour Windows et limite les travaux selon la mémoire. Réduire ce nombre peut aider si le PC manque de mémoire ou devient difficile à utiliser. La progression indique des étapes de travail, pas une heure de fin garantie.

Le paquet créé peut contenir l’image et les données du jeu. Au premier lancement, il extrait aussi des fichiers dans le cache local : un EXE unique ne signifie donc pas une seule copie occupant de l’espace. Pour un paquet PS2 atteignant **4 Gio**, lancer depuis la bibliothèque permet d’utiliser un petit lanceur compatible avec la limite Windows, après la tentative de compression prévue.

### Compiler un dossier entier

**Compiler tout un dossier…** analyse le dossier choisi et deux niveaux de sous-dossiers. Une liste récapitulative demande confirmation avant le début. Les titres sont nettoyés des mentions de région, langue et numéro de disque ; les disques PS1/Dreamcast reconnus comme appartenant au même jeu sont regroupés. Les pistes citées par un CUE ne deviennent pas autant de jeux. Les ISO PS1/PS2 identifiées sont dirigées vers leur parcours respectif.

Les jeux sont construits **l’un après l’autre**. Les doublons reconnus dans la bibliothèque sont signalés et évités ; cette détection par titre et empreinte partielle reste une aide, pas une preuve que deux éditions sont identiques. Un premier échec est retenté une fois en fin de liste. Le bilan distingue programmes créés, échecs et SBI manquants.

Dans ce parcours de dossier, les archives **ZIP, 7z et RAR** peuvent être extraites temporairement avant analyse ; 7z/RAR nécessitent l’outil 7-Zip disponible. Une archive contenant une autre archive est refusée. Pour une sélection manuelle d’image, extraire d’abord son archive. Les originaux sont conservés pendant le lot ; le bilan de construction n’est pas un test de compatibilité en jeu.

## Bibliothèque, personnalisation et sauvegardes

Les pages **Compilation**, **Jeux**, **Paramètres** et **Mode d’emploi** servent respectivement à préparer les programmes, les retrouver, choisir le dossier de bibliothèque et consulter l’aide. **Ajouter un jeu** et **Actualiser** permettent de retrouver des paquets existants. Le nom affiché peut être changé ; la suppression passe par la Corbeille après confirmation.

La jaquette choisie à la création est prioritaire. Si elle manque, une recherche automatique peut proposer une image selon la console et la référence du jeu ; elle dépend du réseau et peut ne rien trouver. Le fond personnalise le lanceur, pas les graphismes du jeu. Une intro thématique peut apparaître après **JOUER**. Les choix ne sont pas tous conservés lors d’un lot : ce parcours utilise les jaquettes automatiques plutôt qu’une jaquette unique pour tous les jeux.

Le dossier par défaut des programmes est `Documents\PhantomStation\Jeux`, organisé par console. **Paramètres → Changer le dossier des jeux** permet de choisir un autre emplacement et peut proposer de déplacer les jeux existants. Les nouveaux paquets gardent généralement sauvegardes et réglages dans `Documents\PhantomStation\Sauvegardes`, séparément du cache du moteur ; les anciens paquets peuvent utiliser leurs emplacements historiques.

| Type | Gestion disponible |
| --- | --- |
| PS1 et PS2 | Deux sélecteurs de cartes partagées, avec création/importation et renommage. Une carte est propre à sa console et peut contenir plusieurs jeux. |
| Dreamcast | Une VMU sélectionnable dans la bibliothèque. |
| NES, SNES et N64 commun | Profils de sauvegarde par jeu ; pas des cartes PS1/PS2 interchangeables. |
| Copies de secours | Ouvrir le dossier, créer une copie et restaurer une copie, jeu fermé. Les cartes partagées ont leurs propres copies ; une sauvegarde avant lancement est créée lorsque les fichiers ont changé. |
| Débogage | Importer un rapport pour tester avec une copie de sauvegarde séparée, puis supprimer cette sauvegarde de débogage. Vérifier le jeu et sa version. |

Sur PS1, **Changer de page 1 à 16** concerne une banque de la carte par défaut : ce ne sont pas les douze emplacements de sauvegarde d’état. Les sauvegardes normales sur carte, les états rapides et l’historique Rewind sont trois fonctions différentes. D’anciens paquets peuvent demander une reconstruction pour accepter les cartes sélectionnées dans la bibliothèque.

Depuis la bibliothèque, **Retour au compilateur** conserve la session ; **Retour au jeu** la réaffiche. **Quitter le jeu/Fermer le lanceur** demande une fermeture puis peut arrêter le groupe de programmes si la demande n’aboutit pas. Avec le frontend actuel, les fenêtres **Dreamcast restent séparées de Tk**, afin qu’un moteur figé ne partage pas sa file d’entrée avec l’interface. Cela ne corrige pas à lui seul un écran noir du jeu.

## Manettes physiques et sons de démarrage

Ouvre **Paramètres → Manettes et ports…**, sélectionne la console et affecte chaque joueur à **Automatique**, **Clavier**, **Aucun périphérique** ou une manette détectée. Les périphériques USB et Bluetooth sont listés ensemble lorsqu’ils sont reconnus par Windows et SDL. **Actualiser les manettes** relit la liste ; **Enregistrer** conserve un choix indépendant pour chaque console. Il s’applique au prochain lancement depuis la bibliothèque. Sans affectation enregistrée, les anciennes préférences du moteur restent utilisées.

Les choix explicites sont réservés en premier. Le mode automatique utilise les manettes restantes sans attribuer le même périphérique à deux ports. Une manette explicitement choisie mais absente laisse son port vide ; elle ne se transforme pas en choix automatique. Un rebranchement peut rétablir l’affectation. Un changement USB/Bluetooth, de slot Windows ou d’ordre entre manettes identiques peut demander de refaire le choix. Un chemin comme `XInput#0` désigne un slot Windows et ne garantit pas une identité physique permanente. Deux modèles identiques sans chemin stable sont distingués par leur ordre parmi les mêmes GUID : contrôle les ports après leur reconnexion.

La PS1 utilise un inventaire **SDL3**, distinct de l’inventaire SDL2 des autres parcours. Une détection PS1 indisponible est signalée ; elle ne sélectionne pas une manette provenant du mauvais inventaire. **Les jeux anciens doivent être reconstruits** pour intégrer ces routes natives. Ce choix n’ajoute pas de joueur, de multitap ou de multijoueur à un moteur ou à un jeu qui ne les prend pas en charge ; les affectations de touches restent propres au moteur.

Les sons de démarrage d’origine sont **actifs par défaut**. La case dans les paramètres permet d’activer ou de désactiver leur lecture sans retirer les fichiers. Les anciens EXE autonomes conservent leur son intégré. Les fichiers audio gardent leurs conditions et leur provenance propres.

Ces fonctions sont incluses dans la version 1.0.13. [État des vérifications et blocages connus](VALIDATION-2026-12-04.md).

## PlayStation (PS1)

### Disques et fichiers SBI

Le SBI fournit des informations de sous-canal nécessaires à certaines éditions protégées. La création identifie le numéro de série de chaque CD et cherche les fichiers associés près des images, dans le cache puis, si prévu par le catalogue, sur PSX Data Center en HTTPS. Plusieurs variantes téléchargées ne sont acceptées automatiquement que si leurs octets concordent ; en cas d’ambiguïté, fournir le bon fichier manuellement.

Dans le lanceur, consulter le statut **Présent**, **Vérifié**, **Manquant** ou **Non renseigné**. **Ajouter le fichier SBI** permet de compléter un fichier manquant ; les contrôles vérifient format, numéro et empreinte lorsque celle-ci est connue. Un SBI présent ou bien formé n’est pas automatiquement certifié pour toute révision. Une édition qualifiée dans le registre peut bloquer la création si son SBI exact manque ; d’autres cas donnent un avertissement. Le SBI est conservé par CD avec le paquet sans modifier l’image d’origine.

Choisir le CD de départ dans le panneau du jeu. Pendant la partie, **F4** passe au disque suivant, ou utiliser **Disque → Disque à insérer → Insérer le disque et reprendre** lorsque le jeu le demande. **Ctrl+C** réinsère le même disque ; ce n’est pas le changement au CD suivant.

### Réglages et manettes

Les réglages simplifiés proposent résolution interne **1× à 8×**, lissage, filtrage des textures, PGXP pour réduire certains tremblements/déformations, VSync et affichage des FPS. Les réglages avancés dépendent du renderer : format d’image, interpolation, cible de présentation, threads de rendu/présentation, plein écran sans bord ou exclusif, volume et langue du lanceur. Certaines modifications demandent une relance. **Smooth motion** ajoute des images de présentation ; il ne change pas automatiquement la vitesse du jeu.

Le panneau système permet de choisir un BIOS externe ou OpenBIOS lorsque disponible. L’option **BIOS PhantomStation** de la création est une adaptation expérimentale PS1 ; elle ne s’applique pas à la PS2. Un bouton d’optimisation FMV n’apparaît que si le moteur fournit le traitement correspondant.

Pour chaque joueur, choisir clavier ou manette détectée, puis **Configurer** : boutons, sticks, liaisons alternatives, **Map All Bindings**, retour aux défauts et zone morte. Les profils de manette peuvent être enregistrés et renommés ; supprimer un profil ne désinstalle pas le matériel. Les modes Analog/D-Pad et éventuellement Hybrid dépendent du profil et du jeu. La création propose jusqu’à quatre joueurs ; le nombre réellement utilisable et le multitap dépendent du titre. Affecter les sources puis utiliser le Start prévu par le jeu ; il n’existe pas de commande universelle pour rejoindre une partie locale. Les paquets de ce parcours sont préparés sans netplay.

### Codes, recherche et modules

La page **Codes** permet de cocher des codes, d’ajouter un nom et des lignes Action Replay/GameShark, ou d’en supprimer. Les catalogues sont filtrés par référence du disque ; les codes restent désactivés par défaut. Les choix sont chargés au prochain lancement. **F11** active/désactive globalement leur réapplication en cours de partie, sans annuler les modifications déjà inscrites en mémoire ou dans une sauvegarde.

L’interpréteur prend en charge des écritures 8/16/32 bits, certaines conditions, répétitions et recherches/remplacements ; cela ne signifie pas que tous les formats chiffrés ou tous les codes trouvés en ligne fonctionnent. Les effets doivent être vérifiés sur la bonne édition.

Dans le menu en jeu, **Recherche de codes** permet de suivre vie, munitions, carte ou arme équipée : commencer une recherche, reprendre le jeu, modifier la valeur, puis comparer **diminué/augmenté/changé/identique**. Après réduction des résultats, proposer les pistes restantes. Elles sont enregistrées désactivées ; les accepter et les activer ensuite dans **Codes**. Le scanner observe la mémoire et ne déverrouille pas automatiquement du contenu.

Lorsque le provider **Mods** est disponible, les modules suivants exposent leurs options :

| Module | Fonction et limite principale |
| --- | --- |
| Internal Resolution | Échelle avancée jusqu’à 32× et cibles d’affichage, dans les limites GPU/mémoire. |
| Image Filtering | Image nette/douce, filtrage des textures et des FMV selon le backend. |
| CRT Filter | Modèles CRT, scanlines et intensité. |
| Enhanced Audio | Traitement audio amélioré avec repli ; résultat dépendant des sons et du jeu. |
| PGXP Precision | Précision géométrique et options avancées ; couverture dépendante du code compilé. |
| Rewind | Historique en RAM, taille et intervalle des captures ; désactivé par défaut. |
| Fast Loading | Accélération des chargements compatibles ; la détection générique n’est pas une garantie. |
| CD Speed | Vitesse/budget de lecture CD ; modifier le timing peut perturber un titre. |
| HD Texture Packs | Chargement de packs compatibles et extraction de textures, avec conditions de backend. |
| Bezel Artwork | Image dans les marges du format choisi, distincte du fond du lanceur. |
| 8 MB Main RAM | Mémoire étendue pour les adaptations qui l’exigent ; change la compatibilité des états. |

### Touches PS1

Les raccourcis hôte sont modifiables dans **Hotkeys**, avec jusqu’à quatre liaisons par action ; les valeurs ci-dessous sont les défauts et les modificateurs doivent correspondre à la liaison. Les commandes de jeu acceptent des liaisons alternatives. Le clavier de jeu utilise des scancodes physiques : les noms QWERTY ne se convertissent pas automatiquement en lettres AZERTY.

| Action | Touche ou commande |
| --- | --- |
| Directions et stick gauche simulé | Flèches ; stick droit non lié par défaut. |
| Croix / Rond / Carré / Triangle | `X` / `S` / `Z` / `A`. |
| L1 / R1 / L2 / R2 | `Q` / `W` / `E` / `R`. |
| L3 / R3 ; Start / Select | `T` / `Y` ; Entrée / Maj droite. |
| Scanlines | **F6**. |
| Navigateur de douze états | **F7**, ou Select+R1. |
| Rewind, si activé et historique disponible | **F8**, ou Select+R3. Ce n’est pas « charger le dernier état ». |
| Avance rapide tenue / verrouillée | Tab maintenu ou Select+L1 / **F9**. |
| Menu en jeu | **F10**, Ctrl+L ou Select+L3. |
| Disque suivant | **F4** ; Maj+F4 est aussi accepté par le handler courant, sans Ctrl/Alt/Windows. |
| Réinsérer le même CD | Ctrl+C, lorsque le mode l’autorise. |
| Codes ON/OFF | **F11 seul**. |
| Plein écran | **F12 seul**, Alt+Entrée ou Ctrl+F par défaut. |
| Télémétrie FPS/vitesse | `F` seul ; ne débloque pas la vitesse. |
| Volume | `+` / `−` du pavé numérique. |
| F1, F2, F3, F5 | Pas d’action globale fixe dans le handler audité ; ne pas reprendre les fonctions PS2. |

Dans le menu : flèches ou ZQSD/WASD pour naviguer, Entrée/Espace/Entrée du pavé pour valider, Échap/Retour arrière pour revenir. À la manette : directions, Croix et Rond. **Return to launcher** ferme la partie puis rouvre son lanceur après confirmation ; **Retour au compilateur** de la bibliothèque ne ferme pas la partie.

Dans **F7** : `1` à `9` choisissent les slots 1–9, `0` le 10, `−` le 11 et `=` le 12. **S**, Maj+Entrée/Maj+Espace ou Carré sauvegardent ; **L**, Entrée/Espace ou Croix chargent. Échap/Retour arrière/F7/Rond annulent. Dans **Rewind**, gauche/droite parcourent l’historique, Entrée/Espace/Croix reprennent à l’instant choisi et Échap/Retour arrière/Rond annulent. Ces fonctions peuvent être refusées par certains modes ou contenus.

Dans l’éditeur de commandes, Échap annule la capture et Retour arrière/Suppr effacent ou passent une liaison selon le mode. Échap seul n’est pas une commande universelle pour quitter le jeu : utiliser le menu ou la fermeture de fenêtre.

Les builds avec outils de débogage et options correspondantes activés possèdent aussi les commandes suivantes. Elles ne sont pas les raccourcis usuels de tous les paquets et sont distinctes de la sélection des slots F7 :

| Commande de débogage PS1 | Effet |
| --- | --- |
| Ctrl+M | Figer les anneaux d’une capture technique locale ; pas de vidéo ou d’envoi. |
| Maj+F11 / Maj+F12 | Coutures PGXP / mode CPU PGXP. |
| F10 ou Maj+F10, fallback seulement | Couleurs PGXP ; le provider/menu peut consommer la touche avant ce traitement. |
| `1` / `2` / `3` | Échelle interne / résolution dynamique / large ou 4:3. |
| `4` / `5` / `6` | Génération d’images (avec render thread) / filtrage / miroir large. |
| `7` / `8` / `9` / `0` | Géométrie / perspective des textures / profondeur PGXP / résumé. |

## PlayStation 2 (PS2)

Le parcours PS2 utilise une ISO et son programme de démarrage. Son lanceur propose **Vidéo**, **Manettes et clavier**, **Audio** et **Sauvegardes**. Aucun sélecteur de BIOS PS2, fichier SBI ou changement multi-CD n’est exposé dans ce parcours.

En vidéo : résolution interne 1×/2×, six styles de lissage/netteté, renderer automatique/DirectX 12/Vulkan, format large 16:9, VSync, désentrelacement et FPS dans le titre selon le moteur. Les options dépendent du GPU et du jeu. L’audio propose l’adaptation du son aux ralentissements, distincte d’un simple volume.

Les manettes compatibles SDL sont affectées automatiquement au premier port libre ; le choix de création limite la session à un ou deux joueurs. Clavier et souris complètent le port 1. Le branchement/débranchement et les vibrations dépendent du matériel et du titre. Le clavier est configurable dans les réglages ; les options avancées de souris se trouvent dans `keys.ini` : stick contrôlé, vitesse, inversion et zone morte.

**Codes PS2** permet de sélectionner, ajouter ou retirer des écritures directes simples. Seuls les types directs 0/1/2 reconnus sont acceptés, avec contrôles d’adresse/alignement ; les formats chiffrés et conditionnels ne sont pas généralement pris en charge. La recherche automatique de PNACH filtre les codes ; elle ne valide pas leurs effets. Aucun scanner de valeurs comparable à la recherche PS1 n’est exposé ici. **F11** bascule les patches périodiques chargés, sans défaire les écritures déjà faites ni les patches de démarrage.

### Touches PS2

Ces raccourcis correspondent aux sources synchronisées actuelles. **D’anciens paquets utilisent encore F11 pour le plein écran**, avant reconstruction.

| Action | Touche ou commande |
| --- | --- |
| Aide, boutons de sauvegarde/chargement, accès à `keys.ini` | **F1**, ou `H` par défaut. |
| Parcourir les six styles d’image | **F2**. |
| Sauvegarder un état rapide horodaté | **F5**. |
| Charger l’état rapide le plus récent | **F8**. |
| Créer un rapport moteur local | **F9** ; différent du signalement F10 de la bibliothèque. |
| Codes ON/OFF / Plein écran | **F11** / **F12**. |
| F3, F4, F6, F7 | Pas d’action moteur fixe ; F4 ne change pas de disque PS2. |
| Croix directionnelle / stick gauche / stick droit | Flèches / `W A S D` / `I J K L`, scancodes physiques QWERTY. |
| Croix / Rond / Carré / Triangle | Espace ou Entrée / `E` ou clic molette / clic gauche / clic droit. |
| L1 / R1 / L2 / R2 | Maj gauche ou bouton souris X2 / `F` / `Q` / `R`. |
| L3 / R3 | `X` / `C`. |
| Start / Select | Échap / Tab ou Retour arrière. Échap est Start, pas « quitter ». |
| Action Roll / action Rage | Ctrl gauche ou souris X1 / `V` (L3+R3) ; effets selon le jeu. |
| Quitter | Fermeture de fenêtre ou Alt+F4 Windows. |

Les variantes Maj/Ctrl des touches de fonction ne choisissent pas d’autres slots. F1/F2/F5/F8/F9/F11/F12 sont réservées par le gestionnaire courant et ne peuvent pas être réaffectées à un bouton du jeu. F5 conserve un historique limité aux vingt états les plus récents ; F8 recharge le plus récent compatible, sans remplacer la carte actuelle par son ancienne copie. Une carte mémoire, un état rapide et le rapport F9 sont des éléments distincts. Le rapport F9 peut inclure RAM/état, image, carte et entrées : relire son contenu avant partage.

## NES et Super Nintendo (SNES)

Ces deux parcours utilisent RetroRecomp et leurs moteurs respectifs. La création prépare une exploration initiale, puis un paquet par cartouche. Les mappers NES, coprocesseurs SNES, révisions et jeux restent à vérifier individuellement. NES propose un ou deux joueurs ; SNES peut proposer jusqu’à cinq joueurs avec multitap du port 2 et titre compatible.

Le lanceur donne accès aux réglages/commandes et aux profils de sauvegarde du jeu. Les états rapides F8/F9 utilisent un fichier par jeu et profil dans les nouvelles compilations, pas une liste de slots PS1. Les états rapides NES et les indices locaux NES/SNES suivent maintenant la racine de données choisie, comme les réglages et les états SNES. Les menus de codes NES/SNES ne sont pas implémentés dans cette intégration.

**Transition des anciennes versions :** les anciens moteurs NES conservaient leurs états dans le cache `datas/states`, partagés entre profils ; leurs indices locaux étaient dans `datas/fallbacks`. Il faut reconstruire le runtime du jeu pour changer ces chemins : remplacer seulement le lanceur ne suffit pas. Le nouveau lanceur copie les anciens fichiers du cache vers le dossier par défaut de Documents uniquement lorsqu’ils y manquent ; il conserve les sources, ne remplace aucun fichier existant et ne remplit pas automatiquement un profil sélectionné. Les copies suivantes sont donc sans écrasement, et les dossiers imbriqués/liens sont refusés. Sans racine utilisateur transmise au moteur, son emplacement historique reste utilisé.

| Action | NES / SNES |
| --- | --- |
| Aide / redémarrage immédiat | **F1** / **Maj+F1**. |
| Réglages et commandes | **F2**. |
| Parcourir les filtres | **F3** : sharp, xBR, Scale2x, scanlines selon moteur. |
| Modes d’affichage | **F4 ou F12** : fenêtre, plein écran pixels, plein écran ajusté. |
| Réduire le scintillement des sprites | **F5, NES seulement**. |
| Autofire / langue de l’interface moteur | **F6** / **F7**. |
| État rapide : sauvegarder / charger | **F8** / **F9**. |
| Collecte locale d’indices de fallback | **Maj+F12** active/désactive ; ce n’est pas une capture d’écran. |
| Avance rapide / vitesse maximale verrouillée | Tab maintenu, 2,5× / touche accent grave (backquote), 5×. |
| Muet | `M`. |
| À la manette : accélération | Gâchette droite maintenue / gâchette gauche pour basculer le maximum. |
| Redémarrer / quitter à la manette | Start+Select maintenus une seconde / L3+R3 maintenus une seconde ; combinaisons réglables. |
| Échap | Ferme le menu ; hors menu, quitte le jeu. |

Les raccourcis clavier peuvent être neutralisés lorsqu’une touche est affectée au joueur ou pendant la capture d’un remappage. Utiliser F1/F2 pour consulter les affectations de la version construite et modifier les commandes. La collecte Maj+F12 produit des indices locaux dans `datas/fallbacks` sous la racine de données du profil avec les nouveaux moteurs (dans le cache avec les anciens) ; le parcours PhantomStation actuel ne réinjecte pas automatiquement ces sessions dans une nouvelle construction.

Dans **F2**, gauche/droite, Tab/Maj+Tab ou LB/RB changent de page selon le contexte ; haut/bas choisissent une ligne, Entrée/A valident, `+`/`−` parcourent les choix et B ferme la page. Sur une commande, Entrée commence l’affectation, puis appuyer sur la touche ou le bouton voulu ; Échap annule. Sur le choix du périphérique, Suppr/Retour arrière rétablissent l’attribution automatique. L’audio expose volume 0–200 %, muet, sortie et filtre Off/Light/Soft. Le son est coupé pendant les vitesses différentes de 100 %.

| Clavier par défaut | NES | SNES |
| --- | --- | --- |
| Joueur 1 : directions | Flèches | Flèches |
| Joueur 1 : boutons | `W`=A, `X`=B | `W`=A, `X`=B, `A`=X, `S`=Y, `Q`=L, `E`=R |
| Joueur 1 : Select / Start | Maj / Entrée | Maj / Entrée |
| Joueur 2 : directions | Pavé 5/2/1/3 = haut/bas/gauche/droite | Identique |
| Joueur 2 : boutons | Pavé 8=A, 9=B | Pavé 8=A, 9=B, 0=X, point=Y, division=L, multiplication=R |
| Joueur 2 : Select / Start | Pavé 4 / 7 | Pavé 4 / 7 |

Les lettres NES/SNES suivent la disposition du clavier. Les joueurs SNES 3–5 nécessitent une manette affectée. Lorsqu’une intégration prévoit un pistolet, la souris peut viser et tirer, avec une page dédiée : Zapper sur NES, Super Scope/Justifier selon le jeu SNES. Cela ne certifie pas tous les jeux de pistolet. F5 n’a pas de fonction SNES fixe et F11 n’ouvre pas de menu de codes NES/SNES.

## Nintendo 64 (N64)

Le moteur commun Native Console combine recompilation et interprétation. La cartouche est identifiée et normalisée ; la création comprend un profil initial et un contrôle court de démarrage. Ces étapes ne constituent pas une vérification de la partie entière.

Le parcours commun propose un à quatre joueurs. Les affectations configurées sont communes aux slots ; elles ne créent pas un mode multijoueur dans un jeu solo. Les sauvegardes utilisent le profil du jeu. Les codes génériques reconnus sont des écritures directes 8/16 bits ; les formats conditionnels, chiffrés ou multi-lignes ne sont pas généralement implémentés.

| Action, moteur N64 commun actuel | Touche |
| --- | --- |
| Informations | **F1**. |
| Menu de réglages | **F2** ou Échap ; bouton Guide ou L3 de la manette. |
| Afficher les FPS | **F9**. |
| Codes ON/OFF | **F11**. |
| Plein écran / capture BMP | **F12** / **Maj+F12**. |
| Avance rapide / muet | Tab / `M`. |

Dans le menu du moteur commun, utiliser souris/clavier/manette et **Resume/Quit**. Les options vidéo couvrent fenêtre/plein écran, pixels/ajusté/rempli/étiré, nearest/linear, filtres console, résolution interne 1×/2×/4× lorsque disponible et taille de fenêtre. Les options runtime proposent infos, FPS, vitesse 10–500 % et retour à 100 % ; le son est coupé hors vitesse normale. L’audio expose muet, volume et état du périphérique. Les commandes disposent de deux affectations par action, effacement et restauration des défauts. F10/F11/F12 sont réservées ; F11/F12 exigent l’absence de Maj/Ctrl/Alt/Windows, sauf Maj+F12 pour la capture.

| Commandes de jeu N64 commun | Clavier par défaut |
| --- | --- |
| Stick | Flèches |
| A / B / Z ; Start | `X` / `C` / `Z` ; Entrée |
| L / R | `A` / `S` |
| Boutons C | `I J K L` |
| Croix directionnelle | `T F G H` |

Les autres joueurs utilisent les manettes affectées. Le lanceur propose **Configurer les manettes**, **Vidéo et son** et **Codes**. Les codes automatiques sont recherchés par empreinte d’une cartouche connue et proposés désactivés. F11 arrête/rétablit l’application des codes chargés sans restaurer les anciennes valeurs déjà écrites. Ce moteur sauvegarde EEPROM/SRAM/Flash et Controller Paks, mais ne propose pas de slots d’états rapides. Le profil dirige les sauvegardes ; toutes les préférences du moteur ne sont pas pour autant séparées entre profils. Le profilage initial n’est pas une boucle d’apprentissage automatique de toutes les parties suivantes.

**GoldenEye 007 Europe/PAL** identifié par son empreinte utilise un **portage dédié**, pas le moteur commun. La création impose quatre joueurs pour ce profil ; le mode et le nombre effectif se choisissent dans le jeu. Ses menus, options, sauvegardes et raccourcis suivent ce portage : ne pas lui appliquer automatiquement la table N64 commune.

Ce parcours intègre un moteur dédié précompilé. Reconstruire son paquet de jeu ne signifie pas recompiler ce moteur ; consulter aussi l’aide de la version intégrée. Les commandes ci-dessous sont celles du portage référencé dans les sources.

| Action, GoldenEye dédié | Touche ou commande |
| --- | --- |
| Options PC | **F10**, ou bouton Back de la manette. |
| Catégories | Video, Audio, Mouse, Controller (par joueur), Game, Keybindings ; option All unlocked disponible. |
| Capture d’écran | **F12**. |
| Plein écran | Alt+Entrée. |
| Revenir/fermer les options ou libérer la souris | Échap selon le contexte ; pas un raccourci global pour quitter. |
| Quitter | Alt+F4 Windows. |

F11 « codes » et F2 « menu du moteur commun » ne sont pas des commandes générales de ce portage.

Ses réglages comprennent notamment fenêtre/plein écran, format, résolution, antialiasing, VSync/FPS et filtres vidéo, volumes et sortie audio, visée/sensibilité/inversion de souris, manettes par joueur et associations de touches. Certains choix demandent un redémarrage. Par défaut : WASD/flèches pour se déplacer, souris pour viser, clic gauche pour tirer, clic droit/Maj pour viser, `Q` arme suivante, `E` utiliser, `R` recharger, Ctrl s’accroupir, Entrée/Tab Start. Les sauvegardes et préférences du portage suivent son propre profil utilisateur, distinct de celui du moteur N64 commun.

## Dreamcast

La création Dreamcast utilise un parcours SH-4 expérimental. Choisir une échelle 1× à 4× dans le lanceur, le plein écran et l’activation du son expérimental. Le lanceur permet aussi d’ouvrir les sauvegardes. La détection automatique des manettes et une VMU sont disponibles ; le remappage n’est pas exposé par ce lanceur. Le nombre de joueurs de création reste limité à un.

| Action | Touche ou commande |
| --- | --- |
| CD suivant, si le paquet comporte plusieurs disques | **F4**. |
| Ouvrir/fermer le menu de codes | **F11**, et non une bascule globale comme PS1/PS2/N64. |
| Dans le menu de codes | Haut/Bas, Entrée pour sélectionner, Échap pour fermer ; manette : directions, A sélectionner, B revenir. |
| Plein écran / capture de diagnostic PPM | **F12** / **Maj+F12**, menu de codes fermé. |
| Croix directionnelle | Flèches. |
| A / B / X / Y | `Z` / `X` / `A` / `S`. |
| Start / gâchettes L et R | Entrée / `Q` et `W`. |
| Quitter | Fermer la fenêtre ou utiliser Quitter le jeu dans la bibliothèque. |

La capture de diagnostic produit un fichier `capture-NNN.ppm` ; ce n’est pas un enregistrement vidéo. Les fichiers de codes sélectionnés sont préparés avec le paquet ; la présence du menu ne valide pas chaque code. Aucun ensemble de raccourcis F1–F9 PS1/PS2 ne doit être supposé ici.

## Apprentissage, problèmes et mises à jour

### Personnes en ligne

Le haut de la fenêtre, à droite, affiche combien de personnes ont PhantomStation ouvert et combien d’installations ont été comptées. Le logiciel envoie seulement un numéro tiré au hasard, environ toutes les 45 secondes quand il est ouvert : ni nom, ni information sur le PC, ni liste de jeux. Décoche **Paramètres → Me compter parmi les personnes en ligne** pour ne rien envoyer ; le nombre reste visible. Rien ne s’affiche quand le compteur ne répond pas. Le fichier du serveur est [serveur/phantomstation-en-ligne.php](../serveur/phantomstation-en-ligne.php).

### Ce que les sessions peuvent apprendre

Pour **PS2 et Dreamcast**, des observations de compilation et de jeu peuvent être conservées pour le même programme/disque : adresses ou code manquant, programmes VU sur PS2, blocs de code rencontrés en RAM sur Dreamcast. Une construction suivante peut reprendre ces découvertes. Elles ne réparent pas à elles seules une erreur de logique, une fonction matérielle absente ou tous les défauts graphiques.

Après une partie Dreamcast ouverte depuis la bibliothèque, un candidat peut être préparé en arrière-plan, contrôlé au démarrage et essayé à une session ultérieure. Sa conservation après utilisation ne signifie pas qu’un niveau, un boss ou le jeu complet a été vérifié. Les observations peuvent voyager avec un paquet ; elles peuvent contenir des données issues du jeu et ne sont pas destinées aux pièces jointes publiques ordinaires.

La base **d’erreurs connues** conserve des symptômes et des signatures ; elle ne modifie pas automatiquement le code de chaque console. Les limites des moteurs et l’apprentissage PS2/DC sont donc des sujets distincts.

### Signaler un problème avec F10

Pendant un jeu **ouvert depuis la bibliothèque**, avec PhantomStation encore actif, **F10** prépare le signalement pour la fenêtre du jeu suivie. Dans le compilateur, F10 peut aussi retrouver le dernier journal reconnu. Ce raccourci de bibliothèque ne couvre pas automatiquement un EXE lancé seul.

1. Décrire le problème et l’étape où il survient.
2. Choisir explicitement si les sauvegardes/cartes doivent être jointes ; une carte partagée peut contenir d’autres jeux. Pour Dreamcast, décider séparément de joindre les blocs mémoire.
3. Confirmer l’envoi. Si le jeu tourne, il se ferme avant la collecte finale du journal.
4. Le rapport est envoyé au service de diagnostic prévu par l’application ; il ne crée pas automatiquement une issue GitHub et ne garantit pas une correction.

**F10 continue aussi vers le moteur. Sur PS1, il peut donc ouvrir le menu en jeu en même temps ; dans le GoldenEye dédié, il peut ouvrir les options PC.** Le N64 commun actuel utilise F2 pour son menu ; d’anciens paquets N64 utilisaient F10. Si le raccourci de signalement est indisponible, fermer le jeu puis signaler depuis PhantomStation. Pour une issue publique, suivre [les consignes de contribution](../CONTRIBUTING.md) et relire les données avant de les joindre.

### Mises à jour et compatibilité

Depuis la 1.0.13, la vérification de mise à jour lit un manifeste signé dans ce dépôt GitHub, télécharge l’archive jointe à la version et contrôle taille et SHA-256 des fichiers autorisés. Les moteurs sont mis à jour aussi ; le Python et la toolchain fournis ne le sont pas, et les paquets de jeux existants ne sont pas reconstruits. Consulter le [README](../README.md) et les [versions d’essai](https://github.com/NovalysDev/PhantomStation/releases), puis reconstruire les jeux concernés par une modification du moteur.

Les retours les plus utiles donnent console, édition/région/révision du jeu, version de PhantomStation, reconstruction effectuée ou non, dernière étape qui fonctionnait et résultat attendu. Les progrès d’un jeu ne s’appliquent pas automatiquement à un autre titre ou à une autre révision.

Le code original PhantomStation est sous GPL-2.0-or-later. Les moteurs, portions dérivées et ressources conservent leurs conditions propres ; consulter le [périmètre des licences](../LICENSE_SCOPE.md). Les tests, corrections, traductions et améliorations de documentation sont bienvenus.
