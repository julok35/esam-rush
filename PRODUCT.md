# Product

<!-- impeccable:product-schema 1 -->

Contexte produit durable, pour les revues et les évolutions de l'interface. Confirmé par l'utilisateur principal le 2026-12-22 : utilisateurs, situations d'usage et priorité à la qualité du montage ; le 2026-12-23 : seule l'appli web sert. Le reste est tiré du dépôt et de ses demandes. Le guide d'utilisation est dans `LISEZMOI.md`, la technique dans `docs/ARCHITECTURE.md`.

## Platform

web

## Users

- **Pilote drone bénévole de l'ESAM** (utilisateur principal) : trie les rushs d'un secours, marque les passages, prépare et monte les vidéos.
- **Équipe communication de l'ESAM** : ouvre elle aussi l'appli, et pas seulement les vidéos produites. Elle vient pour les images et la publication ; ne pas supposer qu'elle connaît les termes du drone.

Deux situations d'usage : le **téléphone au calme** (chez soi ou en déplacement, calculs dans le téléphone) et le **PC sur grand écran**, à la souris et au clavier, pour les montages soignés. L'usage sur le terrain, juste après l'intervention, n'est pas une situation principale.

## Product Purpose

Passer d'un gros volume de rushs filmés pendant un secours animalier en montagne (plusieurs caméras de drone et téléphones) à des images publiables : vidéo compilée, extraits, réel ou story, vidéo LinkedIn, photos, fiche et liste des plans. Réussir, c'est obtenir une vidéo soignée, prête à publier telle quelle.

## Positioning

D'après le dépôt : toutes les caméras d'un même secours sont alignées sur une seule timeline à l'heure réelle, et un passage marqué une fois, avec ses retouches, sert à toutes les sorties. L'outil est fait pour l'ESAM ; les vidéos restent sur l'appareil, aucun service en ligne ne les reçoit.

## Operating Context

D'après le dépôt :

- Parcours en trois étapes : Sélection, Compilation, Réseaux ; menu Exporter pour toutes les sorties.
- Une page web publiée sur GitHub Pages, sans installation : elle lit les rushs dans un dossier de l'appareil (Drive synchronisé par exemple) ou des fichiers choisis, et calcule les vidéos dans le navigateur.
- Les vidéos partent sur Instagram, Facebook et LinkedIn ; la liste des plans se colle dans une conversation avec Claude pour bâtir un storyboard.

## Capabilities and Constraints

- Interface, messages et documentation en français.
- Une vidéo produite ne contient jamais les commentaires internes : ils sortent dans un fichier à part.
- Un passage sensible (visage, plaque, animal blessé, lieu) est signalé avant de créer une vidéo ; le rappel n'empêche pas de la créer.
- Le suivi automatique repère un motif, pas un animal ni un visage : la relecture avant publication reste humaine.
- Un seul fichier `index.html`, sans framework ni étape de construction, sans serveur.
- Vocabulaire établi : intervention, rushs, piste, marqueur, passage, repère, plan, séquence (du réel), retouches, carton, habillage, gabarit.

À décider :

- Sur quel appareil l'équipe communication ouvre l'appli.
- Le travail simultané sur une même intervention. L'appli reprend la version la plus récente entre la fiche du dossier et le navigateur ; elle ne voit pas une autre personne qui travaille en même temps et ne fusionne pas.

## Brand Commitments

- Nom : ESAM, Équipe de Secours Animalier en Montagne ; logo et cartouche ESAM incrustés dans les vidéos.
- La charte ESAM en place dans `index.html` est à respecter (polices Anton et Montserrat embarquées, couleurs de `:root`).
- Tiret simple uniquement, dans l'interface comme dans les textes.

## Evidence on Hand

- `tests/fabriquer_rushs.py` fabrique de faux rushs ; aucun rush réel n'est dans le dépôt.
- Le suivi automatique a été mesuré sur des vidéos de synthèse seulement (v0.26). Aucune étude d'usage, aucun témoignage ni aucune mesure de temps gagné n'existe : ne pas en inventer.

## Product Principles

1. **La qualité du montage passe en premier.** Quand elle s'oppose à la vitesse, on garde la main sur le cadrage, les effets et l'habillage : simplifier veut dire ranger mieux et automatiser le geste, pas retirer un réglage.
2. **L'automatique propose, la personne corrige.** Tout résultat calculé se reprend à la main, sans repartir de zéro.
3. **Peu de gestes, au bon endroit.** Un réglage se fait là où l'on voit son effet, sur l'image.
4. **Compréhensible par la communication.** Un libellé ou un message se comprend sans connaître le drone ni le code.
5. **Publiable tel quel, sans fuite.** Rien d'interne ni de sensible ne sort sans avoir été signalé.

## Accessibility & Inclusion

Aucun besoin particulier signalé. Le dépôt impose déjà le téléphone en portrait, des textes d'au moins 12 px, des cibles tactiles de 44 px et l'usage au clavier sur PC : à conserver.
