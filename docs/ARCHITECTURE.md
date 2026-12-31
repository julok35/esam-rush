# Architecture du dérushage drone ESAM

Document pour un développeur qui découvre le projet. Le guide d'utilisation est `LISEZMOI.md` ; les consignes données à l'assistant de code sont dans `CLAUDE.md` et renvoient ici.

## 1. Vue d'ensemble

L'outil annote les rushs d'un secours animalier (drone DJI M30T sur plusieurs caméras, téléphones) et prépare les images pour la communication, en trois étapes après l'import (Sélection, Compilation, Réseaux) et un menu Exporter dans l'en-tête : fiche de dérushage, liste des plans pour un storyboard, vidéo compilée, extraits bruts, réel ou story verticale, vidéo LinkedIn (4:5 ou carrée), avec les retouches de chaque passage (flous suivis, flèches, cercles, vitesse, couleurs).

Tout le code tient dans une page, sans étape de construction ni serveur : la page est publiée par GitHub Pages, les vidéos restent sur l'appareil.

| Fichier | Rôle | Taille |
|---|---|---|
| `index.html` | Toute l'appli : HTML, CSS et JavaScript (ES2017, une seule fonction englobante). Mobile d'abord, mise en page large à partir de 1100 px. | environ 8 600 lignes |
| `vendor/` | mp4box 0.5.3 (lecture des en-têtes MP4), mp4-muxer 5.2.1 (écriture MP4), polices Anton et Montserrat. Servis avec la page, repli sur jsDelivr si un fichier manque. | 290 Ko |
| `tests/` | Fabrique de faux rushs, tests de bout en bout (Playwright), tests unitaires. | |

```
téléphone ou ordinateur ──► index.html ──► dossier des rushs (Chrome, Edge) ou fichiers choisis
                                             décodage WebCodecs, rendu canvas, encodage H.264,
                                             MP4 écrit par morceaux dans l'OPFS (ou en Blob)
```

Jusqu'à la v0.29, un programme Python (`server.py`) offrait aussi un « mode PC » (calculs par ffmpeg sur un PC Windows). Il n'a jamais servi et a été retiré en v0.30 ; dans ce document, « PC » désigne un écran large. Il reste consultable dans l'historique (`git show df971dd:server.py`).

## 2. Carte de `index.html`

Le CSS vient en premier (variables de la charte dans `:root`, mode sombre par `prefers-color-scheme` ou par le réglage de thème, qui pose `data-theme` sur `<html>`), puis le HTML (une `<section role="tabpanel">` par étape dans `<main>` : `#view` Sélection, `#sum` Compilation, `#reel` Réseaux ; l'import est l'accueil `#empty` ; le menu Exporter `#xMenu` est dans l'en-tête ; cinq `<dialog>` (fiche de marqueur `#sheet`, fiche à copier `#fallback`, aide `#help`, retouches `#fx`, calcul `#cmp`)), puis le script. Le CSS se termine par un bloc « fondations » : variables transversales (`--ctl`, `--ring`, `--tap`, `--stage`...), anneau de focus, désactivé, appui, cibles tactiles, et les règles transversales qui visent un composant d'une autre partie. Chaque section du script porte un commentaire d'en-tête `/* ---------- nom ---------- */` ; voici l'index.

| Section | Rôle | Fonctions d'entrée |
|---|---|---|
| utils | Formats d'heure, durée, slug, échappement, toast | `clockAbs`, `len`, `esc`, `toast`, `outName` |
| storage, fiche | localStorage, fiche Markdown enregistrée automatiquement, écritures différées et vidées d'un coup (voir 3.5) | `persist`, `storeEtat`, `plusTard`, `toutEcrire`, `writeFiche`, `ecrireFiche`, `restore`, `reprendreFiche` |
| loading | Lecture des fichiers choisis, timeline commune | `addFiles`, `parseName`, `rebuild` |
| media | En-têtes MP4 (mp4box), lecture d'échantillons, vignettes WebCodecs | `parseMedia`, `Reader`, `genThumbs`, `canDecode` |
| playback | Lecture du clip de la piste active ; `seek` recharge le fichier après une erreur de lecture. En fin de fichier, la lecture passe au fichier suivant de la piste ; si plus aucune piste n'a d'image à cet instant et qu'une autre piste reprend avant, elle passe sur cette piste | `seek`, `togglePlay`, `setTrack` |
| échelle de la timeline | Conversion unique entre secondes de timeline et position dans `#inner` : `tlX(t)` et `tlT(x)`, sur les segments de `tlLayout()` (image à `p` px par seconde, ou coupure). Temps morts repliés (`TLC`, localStorage `esam-tl-echelle`) : une période sans image sur aucune piste de plus de `CUT_MIN` (20 s, `tlGaps`) devient une coupure hachurée de `CUT_W` px (52) quel que soit le zoom, plus étroite seulement si la période l'est à l'échelle ou si les coupures prendraient plus de la moitié de la largeur au zoom 1. Au zoom 1, `p1` (`tlBase`) est choisi pour que tout tienne dans la largeur. Quand il y a des coupures, chaque segment d'image porte en gras sur la règle son heure de début en heures et minutes (`.tick.rs`), ou, s'il est trop étroit, la coupure qui le précède la porte ; la coupure ne montre sinon que ses hachures. `tlSpan` mesure une durée d'image (coupures exclues) pour les zooms automatiques ; `seekBy` fait sauter -5 s, +5 s et les flèches au bord d'une coupure ; `setCompact` bascule (bouton `#tlCut` sous les noms de pistes, affiché seulement s'il y a des temps morts) | `tlLayout`, `tlX`, `tlT`, `tlShow`, `seekBy`, `setCompact` |
| drawing | Timeline, pistes, marqueurs, en-tête, bande des durées (`renderComp` : plans et leur durée `plansDur`, vidéo compilée estimée par `buildPlan`, montage réseaux `reelTotal`), cartes de l'étape Compilation (en grille sur PC). Miniatures des cartes (`renderMinis`, `drawMini`) : le carton par `drawCard` à la taille de sortie (`outDims`) puis réduit, le plan (`planFor`, la caméra d'`effCam`) fait des vignettes déjà chargées (`drawThumb`, jamais de décodage) avec `fxApply` ; image qui suit la souris (`miniScrub`, temps de sortie converti par `miniTime`, vitesses comprises : la vignette la plus proche tout de suite, puis l'image exacte lue par un seul lecteur caché `MV`, une recherche à la fois, la dernière demandée relancée à `seeked`) ou début, milieu, fin côte à côte au doigt ; dessin à la demande (IntersectionObserver), seulement si la signature a changé, par une file de 12 ms par image (`miniQueue`). Taille de l'image : `fitStage` donne au cadre la forme de la vidéo affichée (`--ar`, portrait compris) et la hauteur qui reste sous l'en-tête, la mission, les commandes, la règle et deux pistes (téléphone) ou quatre (PC) (`--stmax`) ; en paysage, la hauteur sous la mission. Pas de rangée de titre au-dessus des pistes : Toute position passe par `tlX` / `tlT` (règle et graduations par segment, heure de début de chaque segment, bandes de vignettes, pastilles, poignées, défilement qui suit la lecture). `-` et `+` occupent le coin au-dessus des noms de pistes, à la hauteur de la règle (`--rh`, 44 px). Pastilles numérotées espacées d'au moins `MH_GAP` (44 px, leur zone tactile) : `mhLayout` regroupe les plus proches (`.mh.grp`, « 3-6 »), `openGroup` zoome pour montrer le groupe puis le séparer, ou ouvre la liste `#mhPop` quand le zoom maximal (`zMax`, 30 px par seconde sur un long vol) ne suffit pas. `pickMarker` vise un marqueur (`TL.sel`), zoome sur un passage trop étroit pour ses bords, ouvre la fiche. `egLayout` n'affiche que des poignées de bord dont les zones (44 px, surtout hors du passage) ne se touchent pas, celles du marqueur visé d'abord. `zoomTo` garde le zoom d'avant (`TL.back`), que `-` rétablit d'un toucher | `renderTimeline`, `drawStrips`, `renderMarkers`, `mhLayout`, `egLayout`, `openGroup`, `pickMarker`, `zoomTo`, `renderComp`, `renderSummary`, `fitStage` |
| markers | Création et édition des marqueurs (dialogue `#sheet` : sensibilité, caméra et intérêt dépliés, moment, nom (noms courants `PRESET_MAIN`, autres noms `PRESET_MORE`), ce qu'on voit (`desc`) et thèmes, carton, commentaire repliés avec leur état en résumé (`sheetSums`) ; la fiche édite une copie `draft` que toute fermeture enregistre (`commitSheet` : Terminé `#shSave`, Échap, appui à côté), sauf Supprimer (`closeSheet`), avec Annuler dans le message) ; suppression annulable, qui rétablit aussi l'élément du réel ; bandeau `#inWin` à hauteur fixe (passage en cours, marqueur que l'on vient de poser et ses noms courants à toucher (`S.fresh`), passage ou repère sous la tête de lecture) ; son bouton « Ce qu'on voit » remplace les boutons par un champ (`IWD`, `descEnd`) sans arrêter la lecture ; la colonne Marqueurs (PC) a le même champ sous le nom (`renderSideList` garde le focus en redessinant) ; toutes ces saisies écrivent `m.desc` par un seul écouteur `[data-desc]` | `addMarker`, `markStart`, `markEnd`, `openSheet`, `commitSheet`, `renderInWin`, `freshMarker`, `nameMarker`, `descEnd` |
| export / import | Fiche Markdown et sa reprise (une fiche ancienne avec sa section « Chronologie RETEX » se reprend : seul le bloc `derushage-data` est lu) ; téléchargement d'un texte (`downloadText`, repli `copyDialog`) | `buildMarkdown`, `parseFiche`, `applyFiche`, `downloadText` |
| liste des plans | Markdown pour bâtir un storyboard avec Claude : en-tête, un bloc par plan (heure, durée, caméra `effCam`, nom, thèmes, intérêt, sensibilité, `desc`, carton), ordre du montage réseaux ; commentaires internes seulement sur demande. `saveText` l'écrit aussi dans le dossier ouvert (`ecrireFiche`) | `buildPlans`, `plansName`, `saveText` |
| menu Exporter | Bouton `#xBtn` de l'en-tête et panneau `#xMenu` (motif « disclosure » : `aria-expanded`, Échap, appui à côté, focus qui sort, flèches haut et bas) ; une ligne par sortie avec durée et état ; les boutons appellent les fonctions des étapes (`cmpShow(hab)` ouvre le dialogue de calcul avec l'habillage voulu, `xSoc` passe à Réseaux et y touche « Créer », `buildPlans`, la fiche `#exp`, seul bouton de la fiche) | `xToggle`, `renderExport`, `cmpShow`, `xSoc` |
| dossier de travail | Import récursif d'un dossier (sauf `proxies` et dossiers cachés) et reprise de sa fiche ; écriture et reprise d'un clic (IndexedDB) avec `showDirectoryPicker` (Chrome, Edge sur ordinateur), lecture seule avec `<input webkitdirectory>` ailleurs (téléphone) | `openDir`, `walkDir`, `importFolder` |
| events | Transport, zoom et pincement, glissement sur la règle et des bords (positions converties par `tlT`, aperçu de vignette `#scrubPrev`, ouvert et fermé par `showPrev`, `hidePrev`, `releasePrev` seulement), raccourcis clavier, étapes (`STEPS` : panneau et onglet de chacune ; l'appli rouvre sur Compilation si on l'avait quittée, ou si on était sur l'ancienne étape Export), retour à l'accueil (`#home`), qui enregistre tout de suite et remet à zéro montage, photos, musique et choix de compilation | `setZoom`, `setTab`, `keydown`, `goHome` |
| clavier, onglets, thème | Garde commune des raccourcis (champs, listes, boutons atteints au clavier), boutons de choix de fichier, onglets au clavier (flèches, Début, Fin), hauteur du lecteur collant pour le focus, réglage du thème | `keyTaken`, `syncTabs`, `applyTheme` |
| photo | Capture pleine résolution, dans `Photos/` du dossier ouvert (et ajoutée aux photos du montage) ou en téléchargement | `captureAt`, `decodeFrameAt` |
| retouches | Flous suivis, flèches et cercles, vitesses, couleurs d'un passage (`m.fx`) : dessin, découpe par vitesse, couleurs de l'image source | `fxGet`, `fxMake`, `fxApply`, `fxSplit`, `fxVitAt`, `fxVitSet`, `drawFxShape`, `fxColor`, `fxColParams`, `fxColSet`, `fxColLevels` |
| compilation | Plan de la vidéo compilée ou des extraits bruts (`cmpHab`), rendu, chapitres et fichiers à part (`cmpAnnexes` : `.srt` des commentaires, `_chapitres.txt`) | `buildPlan`, `planFor`, `effCam`, `runCompile`, `compileWith`, `cmpSoft`, `pickEncoder`, `drawCard`, `drawFrame`, `chapTxt` |
| fin d'une vidéo produite | Index (`moov`) placé avant les images, titre, chapitres (piste de texte QuickTime et liste `chpl`) : `mp4FinTete` réécrit l'index écrit par mp4-muxer, `mp4Fin` rend un Blob de tranches du fichier sans le charger ; en cas d'imprévu, le fichier est rendu tel quel | `mp4Fin`, `mp4FinTete`, `titreVideo` |
| découpe des rushs bruts | Export discret (dernière ligne du menu Exporter, `#xCut`, vue Cut du dialogue de calcul) : les rushs d'origine sur des périodes (`cutSpans`) : les passages cochés (`CUT.mode` `pass`, recouvrements réunis, un sous-dossier par piste) ou autour d'un instant (`cutWindow` : tête de lecture ou marqueur, minutes avant et après), sur les pistes cochées (`cutOff`, `cutFiles`) et leur télémétrie `.SRT` (`SRTS`, `srtAdd`), sans réencodage. Tailles exactes avant l'écriture (`cutRefresh`, anti-rebond de 350 ms, puis `cutPlan`). `mp4Cut` réécrit l'index d'un MP4 ou d'un MOV (boîtes `moov`) et rend les tranches du fichier source à recopier ; `cutBlob` en fait un Blob sans rien charger en mémoire | `cutShow`, `cutRefresh`, `cutRender`, `mp4Head`, `mp4Cut`, `cutBlob`, `srtCut`, `cutName`, `cutFolder` |
| dialogue de calcul | Vues Setup / Cut / Run / Done du `<dialog id="cmp">`, partagées par la compilation, la découpe des rushs et le réel | `jobRun`, `jobProgress`, `jobDone`, `jobError`, `jobCancel` |
| accueil et aide | Rappel du travail gardé dans le navigateur ; aide par onglet (`<dialog id="help">`, bouton Aide ou badge de version) | `renderResume`, `openHelp` |
| réel et story | Montage court au format `RFMTS` (9:16, LinkedIn 4:5 ou 1:1 ; `RW` x `RH` posés par `reelData`) : plan, calques, aperçu, rendu ; flou d'une zone (`softBlur`). Cadre libre (`rCam`, `rCamPut`, `rCrop`, fond « image entière » `rBackdrop`), plan dupliqué (`rDuplicate`), gabarit par format (`rGab`, `rGabGo`, localStorage `esam-gabarit`), grille et aimantation de l'aperçu (`rDrawGrid`, `rSnap`, `RSAFE`, guides jamais rendus dans la vidéo). Un seul écran à la hauteur de la fenêtre (`body.onreel`) : image, bande des séquences (`rStripUi`), lecture avec Début et Fin (`#rTrans`, `rTrimGo`), puis six outils (`RTOOLS`, `#rTools`, choix dans `REEL.tool`, `null` = panneau fermé, téléphone seulement ; `rWide` : 700 px, deux colonnes et panneau toujours ouvert). `#rPaneSeq` et `#rPaneHab` sont dans la page, les quatre autres outils sont redessinés dans `#rEdit` par `renderReelEdit` pour la séquence `REEL.sel` (`rCadreCtl`, `rElemsCtl`, `rVitCtl` ou `rDurCtl`, `rColCtl`). Une seule image (`rDraw`), toujours au format de sortie : le rendu final, sur lequel on cadre (l'image suit le doigt, `rViewOf` ; la source entière en transparence autour pendant le geste, `rGhost`), on vise un sujet (`rAim`, `rAimAt`, deux touchers : `rFollowCam`) et on règle l'élément choisi `REEL.lsel` : `fx:ID` retouche du passage, `pf:ID` flou de photo (`rFxOf`), `titre`, `logo`, `txt:ID`, `el:ID` calque du réel (`rBoxOf`). `rFxToEl` et `rElToFx` font passer une flèche ou un cercle de « suit le sujet » à « fixe à l'écran ». Base de temps interne `REEL.mode`, jamais choisie par l'utilisateur : `cadrage` (à l'arrêt, `REEL.t` dans la séquence, barre `rRange` avec 10 s de marge) ou `apercu` (lecture du réel ou carton de fin, `REEL.o` ; la séquence suit la lecture, `rStop` revient à `cadrage` par `rToSeq`) ; `rOutAt` et `rSeekOut` passent de l'une à l'autre | `reelData`, `reelPlan`, `rLayers`, `drawLayers`, `rDraw`, `rRender`, `runReel`, `renderReel`, `renderReelEdit`, `rTool`, `rSelect`, `rPlace`, `rPlay`, `rToSeq` |
| éditeur de retouches | Dialogue `#fx` : image du passage, éléments à glisser, réglages, vitesses, bloc « Couleurs » (curseurs, Automatique, Neige / contre-jour, Appliquer à tous les passages) ; les réglages d'un élément (`fxHead`, `fxFlouCtl`, `fxFormeCtl`, `fxCtlClick`, `fxCtlInput`) et la visée (`aimDown`, `aimMove`, `aimEnd`, `aimDraw`) sont communs avec le réel | `fxOpen`, `fxDraw`, `fxPanel`, `fxSeek`, `fxColCtl`, `fxColAuto`, `fxAim`, `fxPose`, `fxMoveTo` |
| suivi automatique | File de calculs d'arrière-plan dans une vidéo cachée, communs à l'éditeur et au réel (voir 3.3) | `skPush`, `skBusy`, `skStop`, `skDrop`, `skReset`, `skRunJob`, `skRun`, `skCam`, `skSnap`, `skFollow` (élément), `rFollowCam` (cadre), `rExtend` |

Conventions du script :

- Tout le rendu passe par `innerHTML` et des gabarits `\`...\``, avec `esc()` sur toute valeur venant des données. Les gestionnaires d'événements sont posés une fois sur les conteneurs et lisent des attributs `data-*`.
- Les fonctions sont déclarées (`function f(){}`), donc utilisables avant leur définition ; les constantes et l'état sont en `const` et `let`.
- `$("id")` est le seul accès au DOM ; les identifiants HTML sont en camelCase (`rStage`, `cmpInfo`).
- Les messages sont en français ; une alerte dans un texte est entre crochets (`[Fiche non enregistrée : ...]`) et stylée par la classe `miss`.
- Couleurs : toujours une variable. `--line` pour les séparateurs décoratifs, `--ctl` pour le bord d'un contrôle (3:1), `--onblue` pour l'encre fixe sur bleu ou jaune, `--stage` et `--onstage` pour la scène vidéo ; les couleurs dessinées dans les vidéos produites restent en dur dans le script.
- Clavier : tout nouveau raccourci passe par `keyTaken(e)` ; un champ fichier reste invisible (`tabindex="-1"`) et s'ouvre par un `label.btn`, rendu focalisable par le script.
- Un dialogue modal recouvre la page : `toast()` range le message dans le dialogue ouvert du dessus (`toastHost`), sinon il serait invisible. Une erreur passe par `toastErr()` : elle reste jusqu'à « OK » et son texte donne la cause puis la sortie.

## 3. Modèle de données

### 3.1 État de l'appli (`S`)

```js
S = {
  clips: [],        // un par fichier : {id, name, size, url, lens, start (heure absolue ou null), dur, ok,
                    //   media (en-têtes MP4), thumbs, s, e (place sur la timeline)}
  tracks: [],       // une par caméra : {lens, name, clips}, triées par ORDER (S, W, Z, T, V, N, autres) ; caméra par défaut : CAM_PRIO
  active: 0,        // piste affichée
  t: 0,             // instant courant, en secondes depuis S.base
  base: 0,          // heure absolue (secondes Unix) du début de la timeline ; 0 si aucun fichier n'est daté
  dur: 0,           // durée de la timeline
  real: true,       // true : les heures affichées sont des heures réelles ; false : relatives (00:00:00)
  markers: [],      // voir 3.2
  meta: {intervention, version, log, auteur, reel, pistes},   // version et log : changelog de la fiche ; pistes : 2 une fois les pistes d'avant la v0.19 migrées
  offsets: {},      // décalage manuel par caméra, en secondes (calage des pistes)
  fresh: null,      // {id, t, named} : marqueur que l'on vient de poser, à nommer depuis le bandeau (20 s) ; jamais enregistré
  key: null,        // empreinte des fichiers chargés : clé localStorage
  dirHandle: null   // dossier des rushs ouvert par showDirectoryPicker
}
```

Caméras (`LENS`) : lettre finale du nom DJI `DJI_AAAAMMJJHHMMSS_NNNN_X` : W grand angle, Z zoom, T thermique, S écran ; V et N réservés ; `?` pour tout autre fichier (téléphone). Deux ordres distincts : `ORDER` pour l'affichage des pistes (écran en premier), `CAM_PRIO` pour la caméra prise quand le choix d'un passage n'a pas d'image (`tracksByCam`, utilisé par `camsFor`, `planFor`, `rTrack`). L'heure de début vient du nom DJI (heure locale) ou, à défaut, de `creation_time` du conteneur (UTC, converti). Sans nom DJI (téléphone, ou galerie Android qui renomme en `1000012345.mp4`), `autoLens()` devine la piste : image 5:4 = thermique ; appareil connu = une piste par appareil (`@<slug>`, nommée par `devName` : « iPhone 15 Pro », « Google Pixel 7 », d'après la marque et le modèle lus dans le fichier par `mp4Device` ; ignoré pour DJI) ; sinon `?` (« Autre caméra », vidéo repassée par une messagerie). Deux fichiers qui se chevauchent vont sur des pistes distinctes (`?2`, `@Pixel_7_2`...). Une vidéo produite par l'outil (`PROD_RE`) garde la piste `?` pour elle seule (« Vidéo montée »). Les fiches d'avant la v0.19 (`S.meta.pistes` absent) nommaient ces pistes `?`, `?2`... : `migrateCams` et `migrateOffsets` reportent une fois caméras des passages, retouches, réel et calage sur les nouvelles pistes.

### 3.2 Marqueur

```js
{id, at, to,          // heures absolues ; to = null pour un repère
 preset, title,       // nom choisi dans PRESETS (numéroté pour Décollage, Atterrissage, Fausse piste, Bonne piste) ou titre libre
 themes: [],          // THEMES, plusieurs possibles
 interest: 0,         // 0 à 3 (INTEREST)
 sens: ["Aucune"],    // SENS : sensibilités avant diffusion
 note: "",            // texte du carton, visible dans la vidéo compilée
 desc: "",            // « ce qu'on voit » : description courte du plan, pour la liste des plans (facultatif, absent des anciennes fiches)
 comment: "",         // commentaire interne, jamais incrusté : fichier .srt à part
 cam: "W",            // caméra souhaitée pour la compilation ; effCam(m) rend la caméra réellement utilisée
 fx: {flous, formes, vits, couleurs}}   // retouches du passage, absentes tant qu'il n'y en a pas : voir 3.3
```

### 3.3 Retouches d'un passage (`m.fx`)

Les retouches appartiennent au passage, pas à une vidéo produite : la vidéo compilée, les extraits, le réel et la story les reçoivent toutes. Les temps sont en secondes de timeline (comme `S.t`), les positions en fraction de l'image source d'une caméra.

```js
{flous: [{id, cam,                   // caméra (lens) sur laquelle la zone est posée ; appliquée seulement à cette caméra
          forme: "ellipse"|"rect",   // visage ou plaque
          mode: "doux"|"pixel",      // flou gaussien ou mosaïque, bords fondus dans les deux cas
          s, ar,                     // hauteur en fraction de la hauteur d'image, largeur = hauteur x ar
          keys: [{t, x, y}]}],       // centre suivi, lissé par rKeyAt (un seul point : zone fixe) ; l: 1, tronçon droit après ce point
 formes: [{id, cam, kind: "fleche"|"cercle",
           s, rot, c, ar,            // taille, orientation en degrés, couleur de RCOLS, largeur du cercle
           a, z,                     // plage d'affichage (absents : tout le passage)
           keys: [{t, x, y}]}],      // point visé par la pointe de la flèche, centre du cercle
 vits: [{t, v}],                    // changements de vitesse : v (0.25 à 8) à partir de t, jusqu'au changement suivant
 couleurs: [{cam, lum, con, sat, temp}],   // une entrée par caméra, réglages entiers de -100 à 100 ; absente = image inchangée
 t0}                                 // heure absolue de l'origine de la timeline (S.base) quand ces temps ont été écrits
```

- `fxGet` et `fxMake` passent par `fxNorm` : si `S.base` a changé depuis l'écriture (fichier plus ancien ajouté, fiche reprise sur d'autres fichiers), tous les temps sont recalés une fois. Un flou ne doit jamais glisser dans le temps.

- `fxApply(ctx, m, lens, t, g)` applique les couleurs puis dessine flous et formes sur un canevas où l'image source occupe `g = {x0, y0, k, sw, sh}` : aperçus, rendu de la compilation (`drawFrame`) et du réel (`drawCropped`).
- Couleurs (`fxColor`) : un modèle par canal, sur des valeurs de 0 à 1, chaque étape bornée à 0..1 : gains de température (`gr`, `gg`, `gb`, au plus 1 : le chaud baisse le bleu, le froid le rouge, un peu le vert dans les deux cas), luminosité `b` (multiplication, 0,5 à 1,5), contraste `c` (autour de 0,5, de 0,5 à 1,5), puis saturation `s` (0 à 2, matrice de `saturate()` en CSS). `fxColParams` convertit les réglages en paramètres. `fxColor` applique ce modèle sur place à la zone de l'image source, avant les flous : composition `multiply` pour les gains, puis le canevas redessiné sur lui-même avec `ctx.filter = "brightness() contrast() saturate()"` ; sans `ctx.filter` (Safari avant la version 18, vérifié une fois par `fxHasFilter`), pixel par pixel (`fxColPix`). « Automatique » (`fxColAuto`) lit cinq images du passage dans la vidéo de l'éditeur, prend les luminances à 1 % et 99 % et les amène à 4 % et 96 % par la luminosité et le contraste.
- `fxSplit(m, morceaux, mult)` recoupe les morceaux d'un passage (un par fichier) aux changements de vitesse ; chaque morceau porte `vit`. La compilation (`planFor`) et le réel (`reelPlan`, où `mult` est l'accéléré du réel) rendent donc un morceau à vitesse constante. Un changement posé au début du passage vaut aussi pour la marge qui le précède (`fxVitAt`).
- Trait « au crayon » commun aux formes des retouches (`drawFxShape`) et aux flèches, cercles et cadres libres du réel (`drawShape`, étirés par `sx`, `sy` sans épaissir le trait) : `sketchShape` trace la forme, `fxPencil` un trait. Une seule couleur, sans contour : ruban rempli d'un seul tenant (`sketchPass`) dont l'épaisseur suit une pression (fine aux extrémités), tremblé lent et graine tirée de l'id de la forme (même dessin à chaque image), second passage plus fin et décalé ; une ombre douce (claire sous un trait noir) le détache du fond.
- Suivi automatique (`skFollow` pour un élément, `rFollowCam` pour le cadre du réel) : lancé par le point touché ou la zone entourée. Une tâche (`skPush`) lit les images du passage dans une vidéo cachée, réduites, en arrière puis en avant de l'instant touché. `skSnap` recentre d'abord sur ce qui bouge par rapport au terrain ; puis, à chaque image, `skCam` estime le mouvement de la caméra (échelle et décalage) et `skRun` cherche le motif là où le terrain et l'élan du sujet le placent. Motif masqué : la position continue sur le terrain un court moment, puis le sujet est déclaré perdu (`lostF`, `lostB`). La trajectoire est lissée (`skSmooth`) puis réduite (`skKeys`) à des points à tronçons droits (`l: 1`), sans arrêt à chaque point. Un élément suivi porte `suit: true` ; perdu de vue, une forme disparaît là (`az` : bornes `a`, `z` posées par le suivi et non à la main). `ESAM_TEST.etat().fx.suivi` dit si un calcul est en cours.
- Les flous d'une photo du réel restent sur l'élément du réel (`it.flous`, même format sans `cam`). Les réels d'avant la v0.17 rangeaient aussi là les flous des passages vidéo : `reelData()` les déplace dans `m.fx`.

### 3.4 Réglages du réel (`S.meta.reel`)

```js
{fmt,                // format de sortie : "reel" (9:16, réel ou story), "li" (4:5) ou "carre" (1:1), voir RFMTS
 items: [            // montage, dans l'ordre
   {id,              // identifiant de l'élément ("r..." ; "ph..." pour une photo ; id du marqueur pour un élément d'avant la v0.22)
    mk,              // id du marqueur (passage) ; un passage peut figurer plusieurs fois (plans dupliqués, rDuplicate)
    a, z,            // plage en secondes de timeline (passage)
    cam, vit,        // caméra, accéléré du réel 1 à 8 (multiplie les vitesses des retouches du passage)
    keys: [{t, x, y, z}],  // cadrage par instant, lissé (rKeyAt, rCam) : place du cadre dans sa course (x, y de 0 à 1)
                     //   et zoom z (1 : le plus grand cadre au format dans l'image ; jusqu'à 4 ; moins de 1 : le cadre déborde,
                     //   jusqu'à « image entière », le reste du format reçoit l'image floutée). {t, x} seuls (réels plus anciens) : y 0,5, z 1
    suivi: {k: [{t, x, y, l}], z, dx, dy, ar, lens, lo, hi},   // cadre qui suit un sujet : sa trajectoire dans l'image de la caméra lens, zoom,
                     //   décalage du sujet dans le cadre ; keys en est déduit (rSuiviKeys), à refaire si le zoom, le format ou le décalage change
    photo, dur, x, y, z, zoom,   // photo : chemin relatif, durée, cadrage (comme une clé), zoom lent
    texte, tDur,     // texte du passage, sa durée (0 = tout le passage)
    tPropre, tBox: {x, y, s, c, fond},   // place propre à ce passage ; sinon le texte prend r.texteBox
    flous: [{id, s, keys: [{t, x, y}]}]}],   // photo seulement : zones de flou, en fraction de l'image (passage vidéo : m.fx)
 titre, titreDur, titreBox: {x, y, s, c, haut},   // haut : y est le bord haut du titre (sinon son centre, réels plus anciens)
 texteBox: {x, y, s, c, fond},                    // place commune des textes de passage
 elems: [{id, kind: "texte"|"fleche"|"cercle"|"cadre", a, d, x, y, s, sx, sy, rot, c, texte, fond}],  // temps du réel ; sx, sy :
                     //   étirement en largeur et en hauteur d'une forme (absents : 1 ; longueur et pointe d'une flèche)
 logo: {mode: "cartouche"|"logo"|"non", x, y, s},
 fin: {on, texte, sous},
 musique: {nom, fichier}, musDebut}
```

Les positions `x`, `y` sont des fractions de l'image (0 à 1), `s` un facteur de taille, `c` une couleur de `RCOLS`. `reelData()` complète les champs manquants, ce qui permet d'ajouter un réglage sans migration. Elle reprend aussi les réels plus anciens : `mk` pris dans `id`, `texteBox` prise du premier texte (les textes placés ailleurs gardent leur place, `tPropre`), clés de cadrage complétées (`y` 0,5, `z` 1).

Les places par défaut (`rBoxDef`) sont celles du gabarit du format quand il existe : localStorage `esam-gabarit` = `{reel|li|carre: {titre, logo: {mode, x, y, s}, texte}}`, appliqué d'office à un nouveau réel et par « Appliquer le gabarit ».

### 3.5 Persistance

| Où | Quoi | Quand |
|---|---|---|
| localStorage `esam-derush:<clé>` | `{markers, meta, offsets, maj}` (`maj` : heure de la dernière vraie modification) | à chaque `persist()` |
| localStorage `esam-auteur` | auteur des commentaires | à la saisie |
| localStorage `esam-theme` | thème choisi (`light` ou `dark`, absent : automatique) | au réglage (Plus d'options) |
| localStorage `esam-tl-echelle` | `reelle` : timeline à l'échelle réelle ; absent : temps morts repliés | au toucher de « Replier les temps morts » |
| localStorage `esam-gabarit` | gabarit du réel par format (places, tailles, couleurs du titre, du logo, des textes) | « Enregistrer » du groupe Gabarit |
| localStorage `esam-grille` | grille de l'image du réel affichée (`1`) ou non | bouton « Grille » |
| localStorage `esam-decoupe` | découpe des rushs bruts : `{avant, apres, meta, mode, pistes}` (minutes avant et après, métadonnées gardées, `pass` ou `inst`, pistes écartées par passages) | à chaque réglage de la vue de découpe |
| localStorage `esam-calcul` | calcul de la vidéo compilée : `processeur` ou `carte` ; absent : automatique | « Calcul des images par » (Réglages) |
| IndexedDB (`idb`, magasin `kv`) | dernier dossier ouvert ; cinq dernières musiques (`musiques`, `mus:<nom>`) | à l'ouverture, au choix d'une musique (`rMusicKeep`) |
| `ESAM_Derushage_<date>_<mission>.md` | fiche lisible + bloc `<!-- derushage-data {...} -->` | 1,5 s après la dernière modification et en quittant l'intervention (dossier ouvert) |
| `ESAM_Plans_<date>_<mission>.md` | liste des plans (menu Exporter) | à la demande, « Télécharger .md » (dossier ouvert, en plus du téléchargement) |

**Ne rien perdre.** Une saisie en cours attend dans `plusTard(clé, ms, fn)` ; `toutEcrire()` vide ces délais, garde l'état et lance l'écriture de la fiche quand on quitte l'intervention (`goHome`), quand la page est cachée ou fermée (`pagehide`). `writeFiche` prend nom, contenu et dossier au moment de l'appel : `goHome` peut ensuite vider `S`. Les écritures de la fiche passent l'une après l'autre (`ficheQ`) et `openDir` attend la dernière avant de relire. Page fermée d'un coup : localStorage a la version récente, la fiche est en retard. À l'ouverture d'un dossier, `reprendreFiche` compare `maj` des deux côtés : la version la plus récente est prise, l'autre est proposée dans le toast. Navigateur plein : `storeEtat` prévient.

Pas de détection d'un second appareil sur le même dossier : chacun son tour (`LISEZMOI.md`).

Reprendre une fiche remplace les marqueurs (pas de fusion) ; l'opération est annulable par le toast. Le bloc `derushage-data` contient `{app, v, maj, base, real, meta, offsets, markers, files}`.

## 4. Calcul des vidéos

- **Vidéo compilée et extraits** (`runCompile`) : décodage des rushs par `Reader` (WebCodecs), image dessinée sur un canevas (`drawFrame`, retouches par `fxApply`), encodage H.264, écriture par mp4-muxer dans `makeSink` (OPFS, sinon Blob par morceaux), un fichier ou un par passage. Taille de sortie : `outDims` (taille des rushs, recadrée en 9:16 en vertical).
- **Images directes** : pour des extraits bruts, un fichier dont aucun passage n'a de flou, de forme ou de couleurs (`fxTouche`) ni de rotation reçoit les images décodées sans passer par le canevas (`imageDirecte` : taille de sortie, I420 ou NV12, bt709), environ 1,5 fois plus vite en 1080p. Le choix (`out.droit`) vaut pour tout le fichier : le canevas est codé en niveaux 0 à 255, le rush en 16 à 235, un mélange changerait la teinte. Une image de secours y est convertie par `image709`.
- **Réel, story, LinkedIn** (`runReel`, `rRender` par morceaux de story) : même chaîne, avec la musique.
- **Carte graphique ou processeur** : de petits blocs noirs, absents des rushs, ont été vus sur une vidéo publiée ; la cause supposée est l'encodage ou la relecture d'images par la carte graphique (non reproductible sans carte graphique, donc non prouvée). `pickEncoder(..., soft)` demande d'abord un encodeur logiciel (`hardwareAcceleration: "prefer-software"`), `Reader` un décodeur logiciel, et l'image finale est tenue en mémoire (`willReadFrequently`). D'office pour les vidéos Réseaux ; pour la vidéo compilée, `cmpSoft` le fait jusqu'au 1080p, pas en 4K (trop lent), sauf choix de l'utilisateur (`#cmpSoft`). Si ce calcul échoue, il est refait avec les réglages normaux du navigateur. Mesuré sur 4 cœurs sans carte graphique : encodage de 82 images par seconde en 1080p, 21 en 4K.
- **Adresses fausses** : l'index de certains rushs du M30T (piste Écran) place une image intacte à l'octet 0. `repareAdresses` la remet après la précédente, dans les deux lectures de l'index (`parseMedia` et `mp4Track`).
- **Images abîmées** : `rDecode` (compilation, extraits, Réseaux) ne lit rien au-delà de la dernière image utile. Si le décodeur s'arrête, la lecture reprend après la dernière image rendue : autre décodeur (`rChunks`), puis lecteur vidéo caché, image par image (`rVideoFrames`, lent), puis image clé suivante. La durée sautée va dans `CMP.perdu`, dite dans le résultat par `perduTxt` ; la cause technique est dans la console (`rTrace`). Rien de lisible dans le passage : erreur avec le fichier et l'endroit.
- **Rushs découpés** : `cutPlan` (`mp4Head`, `mp4Cut`, `srtCut` ; rien n'est écrit) puis `cutRun`, qui écrit par tranches de 16 Mo dans le sous-dossier du dossier ouvert (`cutWrite`) ou, sans accès à un dossier, propose un seul téléchargement (`cutSaveAll`) : le fichier, ou une archive `.zip` sans compression s'il y en a plusieurs (`zipBlob`, Zip64 au-delà de 4 Go, rien en mémoire). Pas de téléchargements en série : le navigateur ne demande l'emplacement que du premier.
- Pendant un calcul (`localBusy`) : avertissement `beforeunload` et écran maintenu allumé (`navigator.wakeLock`), relâchés à la fin, à l'annulation ou en erreur.

Habillage : `cmpHab()` dit si la vidéo porte cartons, heure incrustée et logo. Sans habillage (choix de l'utilisateur, ou d'office quand tous les fichiers chargés sont des productions de l'outil, `prodSource()`), les passages sortent bruts sous le nom `ESAM_Extraits_...`, en une vidéo ou un fichier par passage (`CMP.sep`). Une production rouverte comme source n'a pas d'heure réelle (timeline relative).

Dialogue de calcul : `jobRun(message, W, H, titre)` ouvre la vue de progression (titre : « Vidéo compilée », « Réel » ou « Story ») et rend le canvas d'aperçu ; `jobProgress(fraction, texte)` ; `jobDone({info, url, files: [{name, href}], where, title, saveLabel, onSave, onBack})` ou `jobError(message, onBack)` affichent le résultat. Les messages d'erreur passent par `errMsg()` (jamais de nom d'exception à l'écran). Les boutons « Enregistrer » et « Recommencer » exécutent les fonctions passées, ce qui évite tout drapeau global sur ce qui est affiché.

## 5. Fichiers produits

Dans le dossier ouvert, sinon en téléchargement (contenu de chacun : tableau de `LISEZMOI.md`).

| Élément | Produit par |
|---|---|
| `ESAM_Derushage_<date>_<mission>.md` | `writeFiche` ; un seul par dossier, l'ancien nom est retiré quand la mission change |
| `ESAM_Plans_<date>_<mission>.md` | `saveText`, depuis le menu Exporter |
| `Photos/ESAM_<date>_<heure>_<caméra>.jpg` | `captureAt` |
| `ESAM_Compilation_<date>_<mission>[_vertical].mp4`, `.commentaires-ESAM.srt`, `_chapitres.txt` | `runCompile`, `saveToDir` |
| `ESAM_Extraits_<date>_<mission>[_vertical].mp4`, ou `..._<NN>_<passage>.mp4` par passage | `runCompile` sans habillage |
| `ESAM_Reel_<date>_<mission>.mp4`, `ESAM_Story_<date>_<mission>[_NsurM].mp4`, `ESAM_LinkedIn_<date>_<mission>[_carre].mp4` | `runReel` |
| `ESAM_Rushs_<date>_<mission>_<HHMMSS>-<HHMMSS>/` : un fichier par rush découpé (nom donné par `cutName`) et sa télémétrie `.SRT` | `cutRun` ; ce sous-dossier n'est jamais relu comme source (`skipDir`) |
| `ESAM_Rushs_passages_<date>_<mission>_<HHMMSS>-<HHMMSS>/<piste>/` : les mêmes fichiers, pour les passages cochés | `cutRun` (`spec.pistes`) |

Le nom de base est construit par `outName()` (`ESAM_<préfixe>_<date du vol>[_<slug de la mission>]`).

## 6. Conventions du projet

- Interface, messages, commentaires et documentation en français. Tiret simple uniquement (jamais U+2013 ni U+2014), y compris dans les noms de fichiers ; vérifier avant chaque commit :
  `python -c "import sys;[print(f, open(f,encoding='utf-8').read().count(chr(0x2014))+open(f,encoding='utf-8').read().count(chr(0x2013))) for f in sys.argv[1:]]" index.html LISEZMOI.md README.md PRODUCT.md CLAUDE.md docs/ARCHITECTURE.md tests/*.py`
- Version : `APP_VERSION` (`index.html`) et le frontmatter de `LISEZMOI.md` évoluent ensemble, avec une ligne de changelog orientée utilisateur.
- Les commentaires internes ne sont jamais incrustés dans une vidéo : elle doit rester publiable telle quelle.
- Mobile d'abord (téléphone en portrait, 390 px), mise en page large à partir de 1100 px. Charte : Anton pour les titres, Montserrat pour le texte, couleurs de `:root`.
- Échelle visuelle : texte de 12 px au minimum, champs de saisie à 16 px sur écran tactile ; titres Anton en 22, 28 ou 40 px ; rayons de 6, 10 ou 16 px (plus les pastilles rondes) ; cible tactile de 44 px (`--tap`) ; bord de contrôle `--ctl`, anneau de focus `--ring`. Un état sélectionné ne repose jamais sur le seul bleu pâle (bord à l'encre), ni la sensibilité sur la seule couleur (pastille jaune et texte).
- Mise en forme : séparer par l'espace d'abord, puis un titre de groupe, un filet, un fond teinté ; le cadre en dernier, et jamais de boîte dans une boîte ni de barre colorée sur un seul côté (les listes n'ont que des filets horizontaux). Les boutons d'un groupe ont la même largeur et la même hauteur (`.sheetbtns`, `.actions`, colonnes `1fr`), un seul bouton bleu `.primary` par vue. Un champ porte son nom au-dessus (`.ilbl`), pas dans son texte indicatif. Pas de couleur en dur dans une règle : jetons de `:root` (`--veil`, `--veiledge` pour ce qui est posé sur l'image, `--lift` pour les ombres).
- Vocabulaire de l'interface : « intervention » (le dossier chargé), « passage » (début et fin), « repère » (un instant). Le message de sauvegarde de l'en-tête passe par `setSave(détail, erreur, court)`.
- Jamais de sortie vidéo accumulée en mémoire : écriture par morceaux (OPFS ou Blob).
- Livraison : pousser sur `main` publie l'appli sur GitHub Pages, une à deux minutes après.

## 7. Tester

| Commande | Ce qu'elle fait | Durée |
|---|---|---|
| `python tests/test_unitaire.py` | calculs de l'appli par `window.ESAM_TEST` : lissage des points, cadre au format (portrait, zoom, image entière), couleurs (canevas et calcul pixel par pixel contre un modèle écrit à part), coupe des stories, reprise d'une fiche ancienne, découpe sans réencodage (paquets identiques à la source, métadonnées gardées ou retirées, MP4 fragmenté refusé), noms et télémétrie, archive `.zip` (Zip64 compris), chapitres et index en tête relus par ffprobe | 20 s |
| `python tests/test_dossier.py` | dossier ouvert : pistes, timeline compacte (coupure entre les deux vols, `tlX` / `tlT` réciproques), fiche écrite, quitter ou fermer aussitôt après une modification, fiche plus récente ou plus ancienne que le navigateur, photo dans `Photos`, musique retrouvée, rien ne passe dans l'intervention suivante | 1 min |
| `python tests/test_reel.py` | étape Réseaux (`#reel`) de bout en bout : outils, accéléré, couleurs, flèche allongée, ordre à la poignée, flou et cercle visés sur l'image, cadrage et suivi du doigt pendant la lecture, carton de fin, réel, story puis vidéo LinkedIn 4:5, plan de téléphone en portrait, plan dupliqué, contrôle des fichiers (taille, son, titre, index en tête, 60 s au plus par story) | 5 min |
| `python tests/test_reel_navigateur.py` | calcul sans carte graphique : encodeur et décodeur logiciels demandés, repli quand ils échouent, aucun bloc noir dans la vidéo produite | 1 min |
| `python tests/test_images_abimees.py` | rush H.264 avec une image abîmée après ou dans le passage, décodeur en panne remplacé par le lecteur vidéo (images comparées une à une à la source, portrait compris), message quand rien n'est lisible | 1 min |
| `python tests/test_montage.py` | retouches et extraits : suivi automatique mesuré sur un motif mobile, « ce qu'on voit » écrit pendant la lecture, vitesses, couleurs (luminance de sortie mesurée), miniatures, bande des durées, liste des plans, vidéo compilée (chapitres, titre, index en tête, commentaires internes absents de la vidéo), extraits en un fichier par passage, reprise de la vidéo compilée comme source | 2 min |
| `python tests/test_decoupe.py` | rushs bruts découpés de bout en bout : tailles annoncées égales aux fichiers écrits, paquets identiques à la source, nom DJI avancé, `.SRT` recalé, sans métadonnées, piste décochée, archive `.zip` ou fichier seul sans dossier, découpe par passages (recouvrement, deux vols, sous-dossier par piste) | 1 min |
| `python tests/fabriquer_rushs.py DOSSIER [--vp9] [--espaces]` | faux rushs seuls (avec une télémétrie `.SRT` par vidéo du drone) ; `--vp9` : lus par tous les Chromium ; `--espaces` ajoute une intervention sans drone (vidéos de deux téléphones espacées de 20 à 60 min) et un vol DJI continu en plusieurs fichiers, pour la timeline compacte | |

`tests/outils.py` sert l'appli et remplace le sélecteur de dossier, qui ne se pilote pas, par un dossier du stockage privé du navigateur (OPFS) rempli avec les faux rushs : l'appli y lit et y écrit comme dans un vrai dossier, et les fichiers produits en sont recopiés pour ffprobe.

Prérequis : ffmpeg, `pip install playwright` et `playwright install chromium`. L'heure des faux rushs est locale : hors du fuseau Europe/Paris, lancer avec `TZ=Europe/Paris`. Ce qu'aucun test ne couvre : une vraie carte graphique, les rushs H.265 du M30T, Safari.

Vérification visuelle : captures en 390 x 844 (téléphone) et 1400 x 900 (écran large) ; servir le dossier (`python -m http.server`), ouvrir `index.html` et charger des fichiers de test avec `set_input_files('#fileIn', ...)`.

## 8. Limites connues et idées

- Chapitres du MP4 lus par VLC et QuickTime, pas par l'aperçu de Google Drive.
- Pas de son dans la vidéo compilée.
- Le calcul s'arrête si l'onglet est fermé ; un onglet en arrière-plan est ralenti par le navigateur.
- Suivi automatique : comparaison de motifs, sans reconnaissance d'animal ni de visage ; il décroche sur un sujet longtemps masqué ou une zone uniforme. Un ralenti répète les images (pas d'interpolation).
- Les formes suivies n'ont pas de fondu d'apparition ; les éléments libres du réel (`elems`) restent fixes à l'écran.
- Étape Réseaux : à l'arrêt, l'image montre sans fondu ce qui est affiché à l'instant (`drawLayers(..., nofade)`) ; les fondus ne se voient qu'en lecture. La lecture dans la marge d'une séquence (hors plage retenue) s'arrête à la fin de la séquence, sans passer à la suivante.
- Rushs bruts découpés : la coupe part de l'image clé qui précède (pas de coupe à l'image près sans réencodage) ; un MP4 fragmenté (`moof`) est refusé ; l'index (`moov`) est lu en entier en mémoire (512 Mo au plus, quelques Mo en pratique).
- Idée : télémétrie des `.SRT` du M30T (GPS, altitudes, focale) pour afficher altitude, vitesse et distance, avec incrustation optionnelle.
- Question ouverte : durée d'affichage des commentaires internes dans le `.srt` (tout le passage ou quelques secondes).
