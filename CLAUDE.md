# Consignes pour Claude Code

Projet : outil de dérushage des vidéos drone de l'ESAM (secours animalier en montagne). Utilisateur principal : Julien, pilote drone bénévole ; l'équipe communication utilise aussi l'appli et reçoit les sorties. Utilisateurs, priorités et principes : `PRODUCT.md`. Toute l'interface, les messages et la documentation sont en français. L'appli est uniquement web : le programme du PC (`server.py`) a été retiré en v0.30 ; « PC » désigne un écran large.

**Lire d'abord `docs/ARCHITECTURE.md`** : vue d'ensemble, carte de `index.html`, modèle de données (`S`, marqueurs, `S.meta.reel`), calcul des vidéos, fichiers produits, conventions et tests. Ce fichier ne répète que les règles à appliquer à chaque changement.

## Règles à chaque changement

- **Tirets** : jamais de tiret cadratin (U+2014) ni demi-cadratin (U+2013), ni dans le code, ni dans les textes, ni dans les noms de fichiers. Tiret simple uniquement. Dans le code, les écrire en échappement (`"\u2014"`) quand il faut les détecter. Vérifier avant chaque commit :
  `python -c "import sys;[print(f, open(f,encoding='utf-8').read().count(chr(0x2014))+open(f,encoding='utf-8').read().count(chr(0x2013))) for f in sys.argv[1:]]" index.html LISEZMOI.md README.md PRODUCT.md CLAUDE.md docs/ARCHITECTURE.md tests/*.py`
- **Version** : à chaque changement livré, incrémenter `APP_VERSION` dans `index.html`, puis `version`/`date_maj` du frontmatter de `LISEZMOI.md` et une ligne dans son Changelog (succincte, orientée utilisateur).
- Les commentaires internes ESAM ne doivent jamais être incrustés dans la vidéo compilée (fichier `.srt` à part) : la vidéo doit rester publiable telle quelle. Même règle pour la sensibilité et pour toute mention de travail en cours (« à nommer », « sans nom ») : ni dans un carton, ni dans les chapitres ; elles restent dans l'outil (fiche, carte, rappel avant calcul).
- Mobile d'abord (téléphone en portrait), mais la mise en page sur ordinateur doit exploiter l'écran large. Respecter la charte ESAM existante dans `index.html` (polices Anton et Montserrat embarquées dans `vendor/`, couleurs de `:root`).
- Pas de framework, pas de build : `index.html` reste un seul fichier (ES2017, une fonction englobante). Les bibliothèques tierces vont dans `vendor/` avec leur version dans le nom de fichier.

## Points délicats déjà rencontrés

- Vidéos de téléphone en portrait : matrice de rotation à appliquer (vignettes et compilation). Heure de début prise dans `creation_time` (UTC).
- Vidéos DJI : heure de début lue dans le nom de fichier `DJI_AAAAMMJJHHMMSS_NNNN_X`, X = W (grand angle), Z (zoom), T (thermique), S (écran).
- Une compilation de plusieurs Go dans le navigateur plantait à 100 % : ne jamais accumuler la sortie en mémoire.
- La caméra compilée pour un passage est `effCam(m)` : le choix `m.cam` s'il a de l'image, sinon la première caméra disponible dans l'ordre `CAM_PRIO` (pas l'ordre d'affichage des pistes `ORDER`, où l'écran vient en premier).
- Aperçu de vignette pendant un glissement (`#scrubPrev`) : un déplacement traité après le relâchement le rouvrait et l'image restait figée ; ne l'ouvrir et le fermer que par `showPrev`, `hidePrev`, `releasePrev`.
- Les retouches d'un passage (`m.fx` : flous, formes, vitesses) valent pour toutes les vidéos tirées du passage : tout rendu passe par `fxApply`, et un changement de vitesse passe par `fxSplit`. Ne pas remettre de flou ou de vitesse propre à une seule sortie.
- Suivi automatique (`sk*`) : tout passe par la file `skPush` et sa vidéo cachée, jamais par le lecteur affiché. Le cadre qui suit un sujet garde sa trajectoire dans `it.suivi` ; `it.keys` en est déduit (`rSuiviKeys`), ne pas le retoucher directement (passer par `rCamPut`).
- Blocs noirs sur une vidéo publiée (absents des rushs) : cause supposée, la carte graphique ; non reproductible sans carte graphique. Vidéos Réseaux et vidéo compilée jusqu'au 1080p demandent un encodeur et un décodeur logiciels, avec repli si le calcul échoue (`pickEncoder`, `cmpSoft`) : ne pas revenir à l'encodeur par défaut.
- Index de rushs DJI avec une adresse fausse (image déclarée à l'octet 0, défaut vu sur deux vrais fichiers Écran) : toute nouvelle lecture des tables MP4 passe par `repareAdresses`.
- Un décodeur WebCodecs s'arrête à la première image abîmée, là où le lecteur vidéo continue. Toute lecture d'images pour une vidéo produite passe par `rDecode` (reprises, secours, images sautées signalées) ; ne pas lire au-delà de la dernière image utile.
- Extraits bruts sans retouche : images du rush données telles quelles à l'encodeur (`out.droit`). Toute nouvelle retouche dessinée sur l'image doit être vue par `fxTouche`, sinon elle manquerait dans l'extrait (un flou, par exemple) ; ne pas mêler images directes et canevas dans un fichier (niveaux différents).
- Enregistrement : une écriture différée passe par `plusTard`, et `toutEcrire` la vide quand on quitte l'intervention ou la page. `writeFiche` prend tout avant son premier `await` (revenir à l'accueil vide `S`). Entre la fiche et le navigateur, le plus récent (`maj`) gagne et l'autre reste proposé.
- `goHome` remet à zéro tout ce qui appartient à l'intervention (photos, musique, choix de compilation) : y ajouter toute nouvelle donnée de ce genre.
- `mp4Fin` (index en tête, titre, chapitres) ne charge jamais les images en mémoire et rend le fichier tel quel en cas d'imprévu.
- Un dialogue modal recouvre la page : un message doit passer par `toast()`, qui le range dans le dialogue ouvert (`toastHost`).
- Une vidéo produite par l'outil rouverte comme source (`PROD_RE`) n'a pas d'heure réelle et ne doit jamais écraser la fiche ni les marqueurs des rushs.
- Rushs bruts découpés (dernière ligne du menu Exporter, à garder discrète) : `mp4Cut` se vérifie par `test_unitaire.py`. Jamais de réencodage ni de lecture du fichier entier en mémoire (tranches du fichier source).
- Les tests de bout en bout supposent le fuseau Europe/Paris (heure des faux rushs) : `TZ=Europe/Paris python tests/test_reel.py` ailleurs.

## Tester

- `python tests/test_unitaire.py` après toute modification d'un calcul (points, cadre, couleurs, découpe, chapitres).
- `python tests/test_dossier.py` après toute modification de l'enregistrement, de la fiche, de l'accueil, des photos ou de la musique.
- `python tests/test_reel.py` après toute modification de l'étape Réseaux `#reel` ou du suivi automatique (5 minutes), avec `python tests/test_reel_navigateur.py` (calcul sans carte graphique).
- `python tests/test_images_abimees.py` après toute modification de `rDecode`, `rChunks` ou `rVideoFrames` (1 minute).
- `python tests/test_montage.py` après toute modification des retouches (flous, formes, vitesse, suivi), de la compilation ou des extraits (3 minutes).
- `python tests/test_decoupe.py` après toute modification de la découpe des rushs bruts ou du dialogue de calcul `#cmp` (1 minute).
- Captures toutes faites : `python tests/captures.py DOSSIER [tel|pc|tout] [light|dark] [etats]` (états principaux), `tests/captures_etats.py` (passage sensible, calcul, reprise) et `tests/captures_difficiles.py` (nom très long, 12 passages, tablette, téléphone couché).
- Vérifier visuellement par capture d'écran en 390x844 (téléphone) et 1400x900 (ordinateur) ; servir le dossier (`python -m http.server`), ouvrir `index.html` et charger des fichiers de `tests` avec `set_input_files('#fileIn', ...)`.

## Livraison

- Pousser sur `main` publie l'appli sur https://julok35.github.io/esam-rush/ (GitHub Pages, une à deux minutes).

