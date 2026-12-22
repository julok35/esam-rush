# esam-rush : dérushage drone ESAM

Appli pour traiter rapidement un gros volume de rushs multipistes (drone).

Outil de l'ESAM (Equipe de Secours Animalier en Montagne) pour annoter les rushs filmés pendant un secours et préparer les images pour l'équipe communication : une piste par caméra (grand angle, zoom, thermique, téléphones) alignée sur une timeline commune, marqueurs de plages et de points en trois étapes (Sélection, Compilation, Réseaux) avec les durées toujours visibles et un menu Exporter, liste des plans pour un storyboard, photos, vidéo compilée en résolution d'origine avec cartons, chapitres et logo, extraits bruts (sans habillage, y compris en repartant d'une vidéo compilée), retouches de chaque passage (flous qui suivent un visage ou une plaque, flèches et cercles qui suivent l'animal, ralenti et accéléré), réel ou story verticale pour les réseaux sociaux, et découpe des rushs bruts autour d'un instant, sans réencodage, avec la taille connue avant.

- **Mode navigateur** : https://julok35.github.io/esam-rush/ (vidéos choisies dans l'appareil, calculs faits par le navigateur, Chrome ou Edge recommandés).
- **Mode PC** : `server.py` tourne sur un PC Windows qui voit le Drive des rushs, fabrique les proxies et monte la vidéo avec ffmpeg ; le téléphone y accède par Tailscale. Installation et utilisation : [LISEZMOI.md](LISEZMOI.md).

## Contenu

| Fichier | Rôle |
|---|---|
| `index.html` | L'appli (un seul fichier, sans étape de construction) |
| `server.py` | Serveur du PC (Python, bibliothèque standard + ffmpeg) |
| `vendor/` | mp4box, mp4-muxer et polices embarqués (pas d'accès Internet nécessaire) |
| `docs/ARCHITECTURE.md` | Documentation technique pour développeur : modèle de données, API, conventions, tests |
| `PRODUCT.md` | Contexte produit : utilisateurs, priorités, principes |
| `config.exemple.json` | Modèle des réglages du PC |
| `installer.ps1`, `mettre-a-jour.ps1` | Installation et mise à jour sur Windows |
| `tests/` | Faux rushs, tests unitaires et tests de bout en bout |
| `CLAUDE.md` | Consignes pour Claude Code |

Licence MIT, voir `LICENSE`.
