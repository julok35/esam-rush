# esam-rush : dérushage drone ESAM

Appli pour traiter rapidement un gros volume de rushs multipistes (drone).

Outil de l'ESAM (Equipe de Secours Animalier en Montagne) pour annoter les rushs filmés pendant un secours et préparer les images pour l'équipe communication : une piste par caméra (grand angle, zoom, thermique, téléphones) alignée sur une timeline commune, marqueurs de plages et de points en trois étapes (Sélection, Compilation, Réseaux) avec les durées toujours visibles et un menu Exporter, liste des plans pour un storyboard, photos, vidéo compilée en résolution d'origine avec cartons, chapitres et logo, extraits bruts (sans habillage, y compris en repartant d'une vidéo compilée), retouches de chaque passage (flous qui suivent un visage ou une plaque, flèches et cercles qui suivent l'animal, ralenti et accéléré), réel ou story verticale pour les réseaux sociaux, et découpe des rushs bruts autour d'un instant, sans réencodage, avec la taille connue avant.

L'appli s'ouvre à l'adresse https://julok35.github.io/esam-rush/, sans installation. Les vidéos restent sur l'appareil et les calculs se font dans le navigateur (Chrome ou Edge sur ordinateur recommandés). Guide d'utilisation : [LISEZMOI.md](LISEZMOI.md).

## Contenu

| Fichier | Rôle |
|---|---|
| `index.html` | L'appli (un seul fichier, sans étape de construction) |
| `vendor/` | mp4box, mp4-muxer et polices embarqués (servis avec la page) |
| `docs/ARCHITECTURE.md` | Documentation technique pour développeur : modèle de données, calcul des vidéos, conventions, tests |
| `PRODUCT.md` | Contexte produit : utilisateurs, priorités, principes |
| `tests/` | Faux rushs, tests unitaires et tests de bout en bout |
| `CLAUDE.md` | Consignes pour Claude Code |

Licence MIT, voir `LICENSE`.
