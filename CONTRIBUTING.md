# Contribuer à PhantomStation

Les signalements reproductibles, tests, corrections de code, traductions et améliorations de documentation sont bienvenus. PhantomStation reste expérimental : un EXE créé, un démarrage ou un court parcours ne prouvent pas qu’un jeu peut être terminé.

## Signaler un problème

1. Chercher une issue existante, puis utiliser le formulaire de bug. Indiquer la version **exacte** de PhantomStation, l’archive ou le commit utilisé, Windows, la console et, pour un jeu, son titre, sa région, sa révision et son numéro de disque. Préciser si le paquet du jeu a été reconstruit après la mise à jour.
2. Donner les étapes, le résultat attendu et observé, ainsi que le dernier point qui fonctionnait. Pour une régression, préciser les deux versions comparées.
3. Depuis un jeu ouvert par la bibliothèque, **F10** permet de préparer un rapport à relire et à envoyer avec confirmation. Ce canal transmet le rapport au service prévu par l’application ; il ne crée pas automatiquement une issue GitHub. Si F10 n’est pas disponible, décrire les étapes dans l’issue.

Une issue GitHub et ses pièces jointes sont publiques. Ne pas y joindre de ROM, disque, BIOS propriétaire, EXE contenant un jeu, données extraites, blocs mémoire ou carte de sauvegarde. Relire les extraits de journaux et masquer chemins personnels, noms de compte, adresses et secrets. Une sauvegarde ou un bloc mémoire ne se transmet via le rapport privé que si cela est utile et que l’utilisateur choisit explicitement de l’inclure ; une carte partagée peut contenir d’autres jeux. Ne pas supprimer ses originaux ou sauvegardes pour reproduire un bug.

Un rapport, une entrée d’erreur connue ou une découverte de code ne déclenche pas une correction garantie.

## Proposer une modification

1. Pour une modification importante, ouvrir d’abord une proposition expliquant le besoin et le comportement souhaité.
2. Créer une branche dans son fork et limiter la PR à un changement cohérent. Décrire le problème et le comportement obtenu, puis compléter le modèle de PR.
3. Exécuter les contrôles pertinents. Indiquer les commandes, les résultats réellement obtenus et les vérifications non réalisées. Pour une modification de moteur, préciser les versions exactes des jeux et les parcours effectivement testés, sans joindre leurs données. Préférer un test synthétique ou un correctif générique à des valeurs propres à un jeu dans le moteur commun.
4. Le mainteneur relit le code, sa provenance, les tests et les effets possibles sur les autres consoles. Il peut demander des changements ou des essais supplémentaires avant de fusionner. Une PR n’est pas fusionnée automatiquement.

Les sources publiques de l’interface Windows ne constituent pas, seules, une installation complète. Suivre les versions de dépendances documentées et conserver leurs notices ; ne pas ajouter de moteur binaire, toolchain, cache ou ressource protégée pour rendre un test reproductible.

## Droits, auteurs et assistance par IA

En proposant du code original, vous affirmez pouvoir le fournir sous `GPL-2.0-or-later`, conformément à [LICENSE_SCOPE.md](LICENSE_SCOPE.md). Pour un fichier ou composant tiers, sa licence applicable reste à respecter : ne pas ajouter de dépendance ou de code incompatible, retirer des mentions d’auteur, ni importer du matériel SDK non autorisé. Donner la provenance et la licence de tout apport tiers. Les auteurs conservent leurs droits ; aucun CLA ni transfert de copyright n’est demandé.

L’assistance par IA est autorisée. La personne qui soumet la PR doit comprendre le code, vérifier sa provenance et ses licences, relire la modification et effectuer les tests annoncés. Une réponse générée ou un test non exécuté n’est pas une preuve de fonctionnement.

## English essentials

Use the issue and PR templates. Provide exact versions, region/revision and reproducible steps. F10 is a confirmed application-report flow, not automatic GitHub issue creation. Never publish game data, memory dumps, saves or unredacted personal logs. Contributions to original PhantomStation code use `GPL-2.0-or-later`; upstream licenses remain applicable. No CLA or copyright assignment is required. AI assistance is allowed with human review and truthful test results. Maintainer review is required before merge.
