# Publier les mises à jour de PhantomStation

Depuis la 1.0.13, les mises à jour passent par GitHub. Au lancement, le programme lit le manifeste signé
`mises-a-jour/manifest.json` sur la branche `main` du dépôt NovalysDev/PhantomStation. Si la version annoncée
est plus récente, il télécharge l'archive `PhantomStation-<version>.zip` jointe à la version GitHub `v<version>`.
Il vérifie la signature et l'empreinte avant d'installer. Les jeux, projets, sauvegardes, réglages et images
personnelles ne sont jamais touchés.

Les versions 1.0.12 et plus anciennes cherchent sur l'ancien serveur, avec une clé perdue : elles doivent
installer la 1.0.13 à la main une dernière fois.

Préparer une mise à jour, une fois le paquet portable construit et extrait :

```
python outils/creer_mise_a_jour.py 1.0.14 --paquet CHEMIN_DU_PAQUET_EXTRAIT --reference test-local/release-1.0.13/PhantomStation-portable-essai.zip --dossier CHEMIN_VIDE
```

L'archive contient les fichiers du programme changés depuis la 1.0.13. Elle convient donc à toute version
installée depuis la 1.0.13. `runtime-python/` et `toolchain/` ne sont jamais mis à jour ainsi : un changement
de ces dossiers demande un nouveau téléchargement complet. Ensuite :

1. joindre `PhantomStation-<version>.zip` à la version GitHub `v<version>` ;
2. poser `manifest.json` dans `mises-a-jour/` sur `main`, seulement quand l'archive est en ligne.

La clé privée est `%LOCALAPPDATA%\PhantomStation-signature\cle-privee.json`, ou le fichier désigné par la
variable `PHANTOM_CLE_SIGNATURE`. Elle est créée par `outils/signature_rsa.py --creer` et ne demande aucun module à
installer. Elle ne doit jamais aller dans le dépôt, une archive ou un site. **Sans une copie de secours, plus
aucune mise à jour automatique n'est possible** : l'ancienne clé est restée sur l'ancien PC, ce qui a obligé à
changer de canal.

### Sons de démarrage

Le paquet portable doit contenir les sept WAV d'origine dans `assets/`, ainsi qu'un
`unique_stub.exe` reconstruit avec son ressource audio PS1. L'outil
`tools/preparer_distribution_essai.py` vérifie les WAV et reconstruit ce lanceur.
Le générateur d'archives signées place les WAV dans `outils/sons-demarrage/`,
un dossier de ressources du programme déjà accepté par la 1.0.13. En effet, cette
version refuse les WAV d'origine directement dans `assets/`. Les nouvelles versions
les recherchent dans ce dossier puis dans `assets/`. Ne pas modifier le manifeste
public avant d'avoir testé et publié l'archive signée. Ne publier que les ressources
dont la redistribution est autorisée.

Les jeux déjà créés sont indépendants : mettre à jour le compilateur ne modifie pas leurs exécutables.
