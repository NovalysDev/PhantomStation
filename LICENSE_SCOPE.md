# Licence et périmètre / License scope

Copyright (C) 2026 NovalysDev.

Le **code source original de PhantomStation** dont NovalysDev détient les droits est proposé sous la **GNU General Public License, version 2 ou toute version ultérieure**, au choix du destinataire (`GPL-2.0-or-later`). Les contributions à ce code sont acceptées sous les mêmes termes. Une contribution antérieure appartenant à un tiers ne change pas de licence sans son autorisation.

Le texte intégral de la GPL version 2 est fourni, sans modification, dans [LICENSE](LICENSE). Ce logiciel est fourni sans garantie, selon les conditions de cette licence.

Cette déclaration concerne notamment le code original de l’interface Windows, de la bibliothèque, de l’empaquetage et des intégrations PhantomStation. Elle ne réattribue pas à PhantomStation les moteurs intégrés ou les portions adaptées d’autres projets. Une notice spécifique applicable à un fichier ou composant reste à respecter.

## Composants distincts

| Éléments | Conditions à conserver |
| --- | --- |
| `test-local/dreamcast-research/dcrecomp`, code dérivé de dcrecomp/Flycast | GPL version 2 et notices upstream. Aucune autorisation générale de passer ce composant en GPLv3 n’est établie ici. |
| PSXRecomp, NESRecomp, SNESRecomp | PolyForm Noncommercial 1.0.0, selon leurs notices. La licence du code original PhantomStation ne supprime pas ces restrictions. |
| RetroRecomp, PS2 Native Recomp, Native Console, OpenBIOS et autres dépendances | Leurs licences et attributions propres, dont MIT pour les éléments identifiés comme tels. Vérifier aussi leurs dépendances embarquées. |
| Patches et portions modifiées de projets tiers | La licence applicable au projet ou au fichier d’origine et les éventuelles notices spécifiques ; la présente déclaration ne les relicencie pas globalement. |
| Composant GoldenEye et éléments hérités de décompilation | Leurs notices et droits propres ; la licence d’une partie du portage ne couvre pas automatiquement tous les éléments hérités. |
| Images, logos, marques, musiques, enregistrements, bases de données et autres ressources | Leurs conditions propres. Ils ne sont pas inclus dans la présente licence du code original. |
| ROM, images de disques, BIOS propriétaires, données extraites, code généré à partir d’un jeu et sauvegardes | Aucun droit sur ces éléments n’est accordé par cette licence. Ne pas les ajouter au dépôt. |

Le dépôt de sources et une archive portable sont deux ensembles à examiner séparément. La présence de plusieurs composants dans une archive ne leur donne pas une licence unique. Pour une œuvre combinée avec un composant GPLv2 sans permission de version ultérieure, conserver la compatibilité GPLv2 ; les composants PolyForm non commerciaux demandent leur propre examen de compatibilité et de distribution. La licence racine ne constitue pas une approbation de redistribution du paquet complet.

Les textes et références disponibles figurent dans `licenses/`, les notices des dépendances et, dans le dépôt public, `docs/upstream-revisions.json` et `docs/PUBLICATION_REVIEW.md`. Les versions réellement distribuées et leurs dépendances doivent être vérifiées.

## English essentials

The original PhantomStation source code covered by this notice is free software: you may redistribute it and/or modify it under the GNU General Public License as published by the Free Software Foundation, either version 2 of the License, or, at your option, any later version (`GPL-2.0-or-later`). It is distributed without warranty; see [LICENSE](LICENSE).

Third-party code, derived portions, upstream patches, assets and game-derived data retain their applicable terms. This notice does not relicense the entire repository or portable bundle. In particular, do not assume that a combined work containing the GPLv2 dcrecomp component may be distributed under GPLv3.

Official references: [GNU GPLv2](https://www.gnu.org/licenses/old-licenses/gpl-2.0.html), [GNU compatibility guidance](https://www.gnu.org/licenses/gpl-faq.html#AllCompatibility), [upstream dcrecomp notice](https://github.com/sp00nznet/dcrecomp/blob/main/NOTICE).
