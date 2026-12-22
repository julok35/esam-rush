#!/usr/bin/env python3
"""ESAM - Serveur local de dérushage drone.

Tourne sur le PC Windows qui synchronise le Drive ESAM (Google Drive pour ordinateur).
Sert l'appli de dérushage et exécute les traitements vidéo avec ffmpeg :
proxies 540p + vignettes, photos pleine résolution, vidéo compilée en résolution d'origine.

Dépendances : Python 3.10+ (bibliothèque standard uniquement) et ffmpeg/ffprobe dans le PATH.
Écoute uniquement sur 127.0.0.1 : l'accès depuis le téléphone passe par « tailscale serve ».
"""
import base64, hashlib, json, math, os, re, shutil, struct, subprocess, tempfile, threading, time, traceback, unicodedata, urllib.parse
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

VERSION = "0.28"
HERE = Path(__file__).resolve().parent
CFG_PATH = Path(os.environ.get("ESAM_CONFIG") or HERE / "config.json")  # ESAM_CONFIG : tests
if not CFG_PATH.exists() and (HERE / "config.exemple.json").exists():
    shutil.copyfile(HERE / "config.exemple.json", CFG_PATH)
CFG = json.loads(CFG_PATH.read_text(encoding="utf-8"))
ROOT = Path(CFG["dossier_rushs"]).expanduser()
PORT = int(CFG.get("port", 8765))
HOST = CFG.get("ecoute", "127.0.0.1")
IDLE_MIN = float(CFG.get("veille_apres_minutes", 20))
IDLE_MODE = CFG.get("mode_inactivite", "veille")      # veille | arret | aucun
PROXY_H = int(CFG.get("proxy_hauteur", 540))
THUMB_EVERY = float(CFG.get("vignette_toutes_secondes", 3))
FINAL_CODEC = CFG.get("codec_video_finale", "h264")    # h264 | h265
# Des petits blocs noirs, alignés sur la grille de compression, ont été vus sur une vidéo publiée (absents du rush) : les vidéos
# courtes, destinées à la publication, passent donc par le processeur. La vidéo compilée, longue, garde la carte par défaut.
GPU_COMPIL = CFG.get("carte_graphique_compilation", True) is not False
GPU_REEL = CFG.get("carte_graphique_reseaux", False) is True
WORK_ROOT = Path(CFG.get("dossier_travail") or tempfile.gettempdir())
JOBS_FILE = HERE / "travaux.json"
VIDEO_EXT = {".mp4", ".mov", ".m4v"}
PROXY_DIR = "proxies"
WORK_DIR = ".derushage"
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"
WIN = os.name == "nt"
NOWIN = subprocess.CREATE_NO_WINDOW if WIN else 0

LOG = HERE / "derushage.log"
def log(*a):
    """Écrit une ligne horodatée dans derushage.log et sur la sortie standard."""
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a)
    try:
        with open(LOG, "a", encoding="utf-8") as f: f.write(line + "\n")
    except Exception: pass
    print(line, flush=True)

def clean(s):  # règle typographique ESAM : pas de tiret long
    """Remplace les tirets longs par un tiret simple (règle typographique ESAM)."""
    return str(s).replace("\u2014", "-").replace("\u2013", "-")

def slug(s):
    """Nom de fichier sûr : sans accent, lettres, chiffres et tirets bas seulement, 40 caractères au plus."""
    s = unicodedata.normalize("NFD", clean(s))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:40]

# ---------------------------------------------------------------- ffmpeg
def run(cmd, total=None, progress=None, job=None):
    """Lance ffmpeg ; appelle progress(fraction) ; annulable via job['cancel']."""
    cmd = [cmd[0], "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", "-loglevel", "error"] + cmd[1:]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN)
    if job is not None: job["_proc"] = p
    err = []
    t = threading.Thread(target=lambda: err.extend(p.stderr.readlines()), daemon=True); t.start()
    for line in p.stdout:
        if job is not None and job.get("cancel"):
            p.kill(); break
        if progress and total and line.startswith("out_time_us="):
            try: progress(min(1.0, int(line.split("=")[1]) / 1e6 / total))
            except ValueError: pass
    p.wait(); t.join(2)
    if job is not None: job.pop("_proc", None)
    if job is not None and job.get("cancel"): raise Cancelled()
    if p.returncode != 0:
        log("ffmpeg a échoué (code %s) : %s\n%s" % (p.returncode, " ".join(cmd), "".join(err[-30:])))
        raise RuntimeError("ffmpeg (code %s) : %s" % (p.returncode, "".join(err[-4:]).strip()[:400] or "pas de message"))

class Cancelled(Exception): pass

def probe(path):
    """Métadonnées d'une vidéo par ffprobe : largeur et hauteur après rotation, durée, codec, heure de création (UTC) ; None sans piste vidéo."""
    out = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN)
    d = json.loads(out.stdout or "{}")
    vs = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
    if not vs: return None
    rot = 0
    for sd in vs.get("side_data_list", []) or []:
        if "rotation" in sd: rot = int(float(sd["rotation"]))
    if not rot and "rotate" in (vs.get("tags") or {}): rot = int(vs["tags"]["rotate"])
    w, h = int(vs.get("width", 0)), int(vs.get("height", 0))
    if abs(rot) % 180 == 90: w, h = h, w
    dur = float(d.get("format", {}).get("duration") or vs.get("duration") or 0)
    ct = (d.get("format", {}).get("tags") or {}).get("creation_time") or (vs.get("tags") or {}).get("creation_time")
    created = None
    if ct:
        try:
            created = datetime.fromisoformat(ct.replace("Z", "+00:00")).timestamp()
            if created < 1.2e9: created = None
        except ValueError: pass
    return {"w": w, "h": h, "dur": dur, "codec": vs.get("codec_name"), "created": created, "appareil": device(d, vs),
            "matrice": vs.get("color_space"), "plage": vs.get("color_range")}

def device(d, vs):
    """Marque et modèle de l'appareil (iPhone, Android, ©mak/©mod) ; None si le fichier n'en dit rien (vidéo repassée par une messagerie).
    Même lecture que mp4Device dans l'appli (mode navigateur) ; le nom affiché est fait par devName dans l'appli."""
    t = {}
    for tags in ((vs.get("tags") or {}), (d.get("format", {}).get("tags") or {})):
        t.update({k.lower(): str(v).strip() for k, v in tags.items()})
    marque = t.get("com.apple.quicktime.make") or t.get("com.android.manufacturer") or t.get("make") or ""
    modele = t.get("com.apple.quicktime.model") or t.get("com.android.model") or t.get("model") or ""
    return {"marque": marque, "modele": modele} if marque or modele else None

ENC = {}
def detect_encoders():
    """Choisit les encodeurs ffmpeg (NVENC si la carte NVIDIA répond, sinon logiciel) pour les proxies et la vidéo finale."""
    def ok(enc):
        r = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=320x240:d=0.2",
                            "-c:v", enc, "-f", "null", "-"], capture_output=True, creationflags=NOWIN)
        return r.returncode == 0
    nv264, nv265 = ok("h264_nvenc"), ok("hevc_nvenc")
    ENC["proxy"] = (["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "28"] if nv264
                    else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "28"])
    if CFG.get("_test_vp9"): ENC["proxy"] = ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "600k"]  # tests internes
    def final(gpu):
        if FINAL_CODEC == "h265":
            return (["-c:v", "hevc_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", "22", "-tag:v", "hvc1"] if gpu and nv265
                    else ["-c:v", "libx265", "-preset", "medium", "-crf", "22", "-tag:v", "hvc1"])
        return (["-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", "20"] if gpu and nv264
                else ["-c:v", "libx264", "-preset", "medium", "-crf", "19"])
    ENC["final"], ENC["reel"] = final(GPU_COMPIL), final(GPU_REEL)
    ENC["gpu"] = nv264
    qui = lambda e: "carte NVIDIA" if "nvenc" in e[1] else "processeur"
    log("Encodage : copies légères par %s, vidéo compilée par %s, réseaux par %s" % (qui(ENC["proxy"]), qui(ENC["final"]), qui(ENC["reel"])))

FC_OPT = [None]
def detect_filter_file():
    """Option ffmpeg qui lit un filtre dans un fichier (son nom a changé avec ffmpeg 7) : un passage aux retouches suivies
    donne un filtre trop long pour une ligne de commande Windows (32 767 caractères)."""
    tmp = Path(tempfile.mkdtemp(prefix="esam_fc_"))
    try:
        f = tmp / "f.txt"; f.write_text("[0:v]null[v]", encoding="utf-8")
        for opt in ("-/filter_complex", "-filter_complex_script"):
            r = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=64x64:d=0.1",
                                opt, str(f), "-map", "[v]", "-f", "null", "-"], capture_output=True, creationflags=NOWIN)
            if r.returncode == 0: FC_OPT[0] = opt; break
    except OSError: pass
    finally: shutil.rmtree(tmp, ignore_errors=True)
    if not FC_OPT[0]: log("ATTENTION : ce ffmpeg ne lit pas de filtre dans un fichier, les longs suivis peuvent échouer")

def fc_args(work, k, graph):
    """Arguments du filtre complexe : en ligne s'il est court, sinon dans un fichier du dossier de travail."""
    if len(graph) < 4000 or not FC_OPT[0]: return ["-filter_complex", graph]
    f = work / ("filtre%03d.txt" % k); f.write_text(graph, encoding="utf-8")
    return [FC_OPT[0], str(f)]

# ---------------------------------------------------------------- dossiers
def folder(name):
    """Dossier d'intervention à partir de son nom, en refusant tout chemin (séparateurs, point initial, '..')."""
    name = clean(name or "")
    if not name or "/" in name or "\\" in name or name.startswith(".") or ".." in name:
        raise ValueError("dossier invalide")
    p = ROOT / name
    if not p.is_dir(): raise ValueError("dossier introuvable : " + name)
    return p

PROD = ("ESAM_Compilation", "ESAM_Extraits", "ESAM_Reel", "ESAM_Story", "ESAM_LinkedIn")     # vidéos produites par l'outil : jamais des rushs
COMPIL = ("ESAM_Compilation", "ESAM_Extraits")                             # celles dont on peut tirer des extraits (source « compil »)

def is_source(name, src=None):
    """Vrai si le fichier fait partie de la source demandée : les rushs (par défaut) ou les vidéos compilées (src = "compil")."""
    if Path(name).suffix.lower() not in VIDEO_EXT or name.startswith("."): return False
    return name.startswith(COMPIL) if src == "compil" else not name.startswith(PROD)

def videos(d, src=None):
    """Vidéos de la source : rushs du dossier (hors productions ESAM et fichiers cachés), ou vidéos compilées si src = "compil"."""
    return sorted(f for f in d.iterdir() if f.is_file() and is_source(f.name, src))

def etat_file(d, src=None):
    """Fichier d'état du dérushage : un par source, pour ne pas mêler les marqueurs des rushs et ceux d'une vidéo compilée."""
    return d / WORK_DIR / ("etat-compil.json" if src == "compil" else "etat.json")

# Travail à plusieurs sur une intervention : chaque page ouverte a un identifiant (`page`) et connaît la révision de l'état
# qu'elle a lue (`base`). L'état garde la page qui l'a écrit : une page peut toujours réécrire par-dessus elle-même (réponse
# perdue, nouvel essai), jamais par-dessus une autre sans l'avoir lue ou sans le demander (`remplacer`).
ETAT_LOCK = threading.Lock()
PRESENCE, PRESENCE_S = {}, 60      # {(dossier, source): {page: dernier signe de vie}} ; une page donne signe toutes les 20 s

class Conflit(ValueError):
    """L'intervention a été modifiée par une autre page depuis sa lecture (réponse 409)."""

def etat_lu(d, src=None):
    """(octets de l'état, révision) ; la révision est une empreinte du contenu, vide si l'état n'existe pas."""
    p = etat_file(d, src)
    raw = p.read_bytes() if p.exists() else b""
    return raw, hashlib.sha1(raw).hexdigest()[:16] if raw else ""

def etat_page(raw):
    """Page qui a écrit cet état, ou None (état écrit par une version plus ancienne, ou illisible)."""
    try: return json.loads(raw.decode("utf-8")).get("page")
    except (ValueError, AttributeError): return None

def etat_verifie(d, b, raw, rev):
    """Lève Conflit si une autre page a écrit l'état depuis la révision `base`. Sans `base` (ancienne page) : rien à comparer."""
    if b.get("base") is None or not raw or b["base"] == rev or (b.get("page") and etat_page(raw) == b["page"]): return
    raise Conflit("intervention modifiée sur un autre appareil depuis son ouverture ici")

def etat_ecarte(d, src, raw):
    """Garde une version écartée lors d'un conflit : rien n'est perdu, même après un mauvais choix."""
    base = etat_file(d, src).stem + "-ecarte-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    p = d / WORK_DIR / (base + ".json"); n = 2
    while p.exists(): p = d / WORK_DIR / ("%s-%d.json" % (base, n)); n += 1
    p.write_bytes(raw)
    log("Conflit sur %s : version écartée gardée dans %s" % (d.name, p.name))

def etat_ecrit(d, b):
    """Enregistre l'état envoyé par une page et rend sa révision. `ecarter` : le garder à part sans toucher à l'état."""
    src = b.get("src"); w = d / WORK_DIR; w.mkdir(exist_ok=True)
    etat = dict(b.get("etat") or {})
    if b.get("page"): etat["page"] = str(b["page"])[:40]
    new = json.dumps(etat, ensure_ascii=False).encode("utf-8")
    with ETAT_LOCK:      # comparer puis écrire d'un seul tenant : deux pages peuvent enregistrer au même instant
        raw, rev = etat_lu(d, src)
        if b.get("ecarter"): etat_ecarte(d, src, new); return rev
        if b.get("remplacer"):
            if raw and etat_page(raw) != etat.get("page"): etat_ecarte(d, src, raw)
        else: etat_verifie(d, b, raw, rev)
        tmp = w / "etat.tmp"; tmp.write_bytes(new)
        os.replace(tmp, etat_file(d, src))
        return hashlib.sha1(new).hexdigest()[:16]

def presence(d, b):
    """Signe de vie d'une page : combien d'autres pages ont l'intervention ouverte, et où en est l'état enregistré."""
    now = time.time(); page = str(b.get("page") or "")[:40]
    raw, rev = etat_lu(d, b.get("src"))
    with ETAT_LOCK:
        vus = PRESENCE.setdefault((d.name, b.get("src") or ""), {})
        for k in [k for k, t in vus.items() if now - t > PRESENCE_S]: del vus[k]
        if b.get("quitte"): vus.pop(page, None)
        elif page: vus[page] = now
        autres = sum(1 for k in vus if k != page)
    return {"autres": autres, "rev": rev, "a_moi": bool(page) and etat_page(raw) == page}

def proxy_of(f): return f.parent / PROXY_DIR / (f.stem + ".mp4")

IMG_EXT = {".jpg", ".jpeg"}

def photos(d):
    """Photos JPEG de l'intervention (dossier des rushs et sous-dossier Photos), en chemins relatifs."""
    out = []
    for sub in (d, d / "Photos"):
        if not sub.is_dir(): continue
        for f in sub.iterdir():
            if f.is_file() and f.suffix.lower() in IMG_EXT and not f.name.startswith("."):
                out.append({"nom": f.relative_to(d).as_posix(), "heure": f.stat().st_mtime})
    out.sort(key=lambda x: x["nom"].lower())
    return out

def photo_file(d, nom):
    """Chemin d'une photo de l'intervention à partir de son nom relatif, vérifié dans la liste de photos()."""
    nom = clean(nom or "")
    if not any(x["nom"] == nom for x in photos(d)): raise ValueError("photo introuvable : " + nom)
    return d / nom

def jpeg_orientation(p):
    """Orientation EXIF d'un JPEG (1 à 8), 1 si absente ou illisible."""
    try:
        with open(p, "rb") as f:
            if f.read(2) != b"\xff\xd8": return 1
            while True:
                m = f.read(4)
                if len(m) < 4 or m[0] != 0xFF or m[1] == 0xDA: return 1
                ln = int.from_bytes(m[2:4], "big")
                if m[1] != 0xE1: f.seek(ln - 2, 1); continue
                seg = f.read(ln - 2)
                if seg[:6] != b"Exif\0\0": continue
                t = seg[6:]; e = "<" if t[:2] == b"II" else ">"
                off = struct.unpack(e + "I", t[4:8])[0]
                for i in range(struct.unpack(e + "H", t[off:off + 2])[0]):
                    en = t[off + 2 + i * 12: off + 14 + i * 12]
                    if struct.unpack(e + "H", en[:2])[0] == 0x0112: return struct.unpack(e + "H", en[8:10])[0]
                return 1
    except (OSError, struct.error, IndexError): return 1

ORIENT = {2: "hflip", 3: "hflip,vflip", 4: "vflip", 5: "transpose=0", 6: "transpose=1", 7: "transpose=3", 8: "transpose=2"}
PHOTO_SIZES = {"petite": 360, "moyenne": 3200}

def photo_copy(d, nom, taille):
    """Copie redressée et réduite d'une photo (vignette ou version de travail), gardée en cache dans proxies/photos."""
    src = photo_file(d, nom); side = PHOTO_SIZES.get(taille, 360)
    out = d / PROXY_DIR / "photos" / ("%s_%s_%s.jpg" % (re.sub(r"[^A-Za-z0-9]+", "_", nom)[:80], taille, int(src.stat().st_mtime)))
    if out.exists(): return out
    out.parent.mkdir(parents=True, exist_ok=True)
    info = probe(src) or {}
    o = jpeg_orientation(src); w, h = info.get("w") or side, info.get("h") or side
    if o >= 5: w, h = h, w
    k = min(1.0, side / max(w, h, 1))
    vf = ([ORIENT[o]] if o in ORIENT else []) + ["scale=%d:%d" % (max(2, int(w * k) // 2 * 2), max(2, int(h * k) // 2 * 2))]
    tmp = out.with_suffix(".tmp.jpg")
    run([FFMPEG, "-noautorotate", "-i", str(src), "-vf", ",".join(vf), "-frames:v", "1", "-q:v", "3", str(tmp)])
    os.replace(tmp, out)
    return out

def list_interventions():
    """Sous-dossiers du dossier des rushs, du plus récent au plus ancien, avec l'avancement des proxies.
    Un seul parcours par dossier : sur un Drive en mode flux, chaque listage coûte un aller-retour."""
    out = []
    if not ROOT.is_dir(): return out
    for d in ROOT.iterdir():
        if not d.is_dir() or d.name.startswith((".", "_")): continue
        try:
            names = [x.name for x in d.iterdir()]
            vids = [n for n in names if is_source(n)]
            comp = [n for n in names if is_source(n, "compil")]
            ready = lambda n: (d / PROXY_DIR / (Path(n).stem + ".json")).exists()
            out.append({"nom": d.name, "videos": len(vids), "proxies": sum(1 for n in vids if ready(n)),
                        "fiche": any(n.startswith("ESAM_Derushage") for n in names),
                        "compilation": any(n.startswith("ESAM_Compilation") for n in names),
                        "compil": len(comp), "compil_proxies": sum(1 for n in comp if ready(n)),
                        "maj": d.stat().st_mtime})
        except OSError as e:
            log("Lecture impossible", d, e)
    out.sort(key=lambda x: -x["maj"])
    return out

def manifest(d, src=None):
    """Ce que l'appli charge à l'ouverture : métadonnées de chaque proxy (avec les URL des planches) et photos."""
    clips = []
    for f in videos(d, src):
        meta_p = d / PROXY_DIR / (f.stem + ".json")
        if not meta_p.exists(): continue
        m = json.loads(meta_p.read_text(encoding="utf-8"))
        if "appareil" not in m and not f.name.startswith("DJI_"):        # préparé avant la v0.19 : appareil lu une fois et gardé
            try:
                m["appareil"] = (probe(f) or {}).get("appareil")
                meta_p.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
            except Exception as e: log("Appareil illisible", f.name, e)
        rel = lambda p: "files/" + urllib.parse.quote(d.name) + "/" + urllib.parse.quote(PROXY_DIR) + "/" + urllib.parse.quote(p)
        m["proxy"] = rel(f.stem + ".mp4")
        m["thumbs"]["sheets"] = [rel(s) for s in m["thumbs"]["sheets"]]
        clips.append(m)
    return {"dossier": d.name, "source": "compil" if src == "compil" else "rushs", "clips": clips, "photos": photos(d)}

# ---------------------------------------------------------------- travaux
JOBS, JLOCK, QUEUE = [], threading.Lock(), []
QCOND = threading.Condition(JLOCK)
LAST_ACTIVITY = [time.time()]

def new_job(kind, d, payload=None):
    """Crée un calcul (proxies, video, reel ou decoupe), le met en file et le persiste ; 30 calculs gardés dans l'historique."""
    job = {"id": "%x" % int(time.time() * 1000), "type": kind, "dossier": d.name, "etat": "attente",
           "avance": 0.0, "libelle": "En attente", "erreur": None, "resultat": None, "debut": time.time(), "_payload": payload}
    if kind == "proxies": job["source"] = "compil" if (payload or {}).get("src") == "compil" else "rushs"
    with QCOND:
        JOBS.append(job); del JOBS[:-30]
        QUEUE.append(job); QCOND.notify()
    save_jobs()
    return job

def public(job): return {k: v for k, v in job.items() if not k.startswith("_") and k != "cancel"}

SAVE_LOCK = threading.Lock()
def save_jobs():
    """Écrit travaux.json de façon atomique ; un seul écrivain à la fois."""
    try:
        with JLOCK: data = [public(j) for j in JOBS]
        with SAVE_LOCK:  # deux threads ne doivent pas ecrire le meme fichier temporaire
            tmp = JOBS_FILE.with_suffix(".tmp"); tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, JOBS_FILE)
    except Exception as e: log("Sauvegarde des travaux impossible :", e)

def load_jobs():
    """Relit travaux.json au démarrage ; un calcul resté en cours est marqué « interrompu »."""
    if not JOBS_FILE.exists(): return
    try: data = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
    except Exception: return
    for j in data:
        if j.get("etat") in ("attente", "en_cours"):
            j["etat"] = "interrompu"
            j["erreur"] = "Le programme du PC s'est arrêté pendant le calcul (veille, redémarrage ou arrêt). Relancez le calcul."
        JOBS.append(j)
    del JOBS[:-30]

def worker():
    """Fil unique qui exécute les calculs de la file dans l'ordre et tient le PC éveillé pendant ce temps."""
    while True:
        with QCOND:
            while not QUEUE: QCOND.wait()
            job = QUEUE.pop(0)
        job["etat"] = "en_cours"
        save_jobs()
        log("Début", job["type"], job["dossier"])
        keep_awake(True)
        try:
            if job["type"] == "proxies": do_proxies(job)
            elif job["type"] == "video": do_video(job)
            elif job["type"] == "reel": do_reel(job)
            elif job["type"] == "decoupe": do_decoupe(job)
            job["etat"], job["avance"] = "termine", 1.0
        except Cancelled:
            job["etat"], job["libelle"] = "annule", "Annulé"
        except Exception as e:
            job["etat"], job["erreur"] = "erreur", clean(str(e))[:500]
            log("ERREUR", job["type"], job["dossier"], traceback.format_exc())
        finally:
            job.pop("_payload", None)
            log("Fin", job["type"], job["dossier"], job["etat"], job.get("erreur") or "")
            save_jobs()
            with JLOCK: busy = bool(QUEUE)
            if not busy: keep_awake(False)
            LAST_ACTIVITY[0] = time.time()

def do_proxies(job):
    """Calcul « proxies » : pour chaque rush sans .json, proxy 540p et planches de vignettes 10 x 10 en une passe ffmpeg, puis métadonnées."""
    d = folder(job["dossier"]); pdir = d / PROXY_DIR; pdir.mkdir(exist_ok=True)
    todo = [f for f in videos(d, (job.get("_payload") or {}).get("src")) if not (pdir / (f.stem + ".json")).exists()]
    infos = [(f, probe(f)) for f in todo]
    total = sum(i["dur"] for _, i in infos if i) or 1
    acc = 0.0
    for k, (f, info) in enumerate(infos):
        if not info: log("Pas de piste vidéo :", f); continue
        job["libelle"] = "Proxy %d sur %d : %s" % (k + 1, len(infos), f.name)
        tw = max(2, int(round(90 * info["w"] / max(1, info["h"]) / 2)) * 2)
        tmp_proxy = pdir / (f.stem + ".tmp.mp4")
        thumb_pat = pdir / (f.stem + ".thumbs_%03d.jpg")
        for old in pdir.glob(f.stem + ".thumbs_*.jpg"): old.unlink()
        fc = ("[0:v]split=2[a][b];[a]scale=-2:'min(%d,ih)',format=yuv420p[p];"
              "[b]fps=1/%g,scale=%d:90,tile=10x10[t]") % (PROXY_H, THUMB_EVERY, tw)
        cmd = [FFMPEG, "-hwaccel", "auto", "-i", str(f), "-filter_complex", fc,
               "-map", "[p]"] + ENC["proxy"] + ["-g", "30", "-an", "-map_metadata", "0", "-movflags", "+faststart", "-f", "mp4", str(tmp_proxy),
               "-map", "[t]", "-q:v", "6", str(thumb_pat)]
        base = acc
        run(cmd, info["dur"], lambda x: job.__setitem__("avance", (base + x * info["dur"]) / total), job)
        os.replace(tmp_proxy, pdir / (f.stem + ".mp4"))
        sheets = sorted(p.name for p in pdir.glob(f.stem + ".thumbs_*.jpg"))
        meta = {"nom": f.name, "dur": info["dur"], "w": info["w"], "h": info["h"], "codec": info["codec"], "cree": info["created"], "appareil": info["appareil"],
                "thumbs": {"sheets": sheets, "tw": tw, "th": 90, "cols": 10, "rows": 10, "every": THUMB_EVERY,
                           "count": int(math.ceil(info["dur"] / THUMB_EVERY))}}
        (pdir / (f.stem + ".json")).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        acc += info["dur"]
    job["libelle"] = "Proxies prêts"
    job["resultat"] = {"fichiers": len(infos)}

def speed_of(pc, default=1.0):
    """Vitesse d'un morceau, de 0,1 à 16 : 1 = normale, moins = ralenti, plus = accéléré."""
    try: v = float(pc.get("vitesse") or default)
    except (TypeError, ValueError): v = float(default)
    return min(16.0, max(0.1, v))

def to_drive(src, d, name):
    """Copie un fichier produit dans le dossier de l'intervention (Drive) : par un fichier partiel, vérifié, puis renommé."""
    part = d / (name + ".partiel")
    try:
        shutil.copyfile(str(src), str(part))      # contenu seul : le disque Drive refuse parfois les attributs
        if part.stat().st_size != src.stat().st_size: raise RuntimeError("copie incomplète")
        os.replace(str(part), str(d / name))
    except Exception as e:
        try: part.unlink()
        except OSError: pass
        keep = WORK_ROOT / name
        shutil.copyfile(str(src), str(keep))
        raise RuntimeError("copie dans le Drive impossible (%s). La vidéo est gardée sur le PC : %s" % (e, keep))

def do_video(job):
    """Calcul « video » : extraits à la résolution d'origine, avec leurs retouches (flous, formes, vitesse), concaténés avec chapitres.
    Avec l'habillage : cartons (PNG envoyés par l'appli) et logo ; sans : extraits bruts, en une vidéo ou un fichier par passage.
    Les commentaires internes vont dans un fichier de sous-titres à part."""
    d = folder(job["dossier"]); pl = job["_payload"]
    fmt = pl.get("format", "h")
    hab = pl.get("habillage", True) is not False
    apart = bool(pl.get("separes")) and not hab
    items = pl["passages"]
    srcs = {}
    for it in items:
        for pc in it["morceaux"]:
            name = pc["fichier"]
            if name not in srcs:
                f = d / name
                if not f.is_file() or f.parent != d: raise ValueError("rush introuvable : " + name)
                srcs[name] = probe(f)
                if not srcs[name]: raise ValueError("rush illisible : " + name)
    if not srcs: raise ValueError("aucun passage")
    W = max(i["w"] for i in srcs.values()); H = max(i["h"] for i in srcs.values())
    H += H % 2
    if fmt == "v": W = int(round(H * 9 / 16))
    W += W % 2
    if fmt == "v":
        vclip = "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d" % (W, H, W, H)
    else:
        vclip = "scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2:black" % (W, H, W, H)
    vcard = "scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2:black" % (W, H, W, H)
    tail = ",fps=30,setsar=1,format=yuv420p"
    segs = []
    if hab and pl.get("ouverture"):
        segs.append({"carte": pl["ouverture"]["image"], "dur": float(pl["ouverture"]["duree"]), "chap": "Ouverture", "idx": None})
    for n, it in enumerate(items):
        chap = clean(it.get("titre") or "Passage %d" % (n + 1))
        if hab and it.get("image"):
            segs.append({"carte": it["image"], "dur": float(it["duree"]), "chap": chap, "idx": None}); chap = None
        for pc in it["morceaux"]:
            vit = speed_of(pc)
            segs.append({"pc": pc, "vit": vit, "dur": max(0.05, float(pc["fin"]) - float(pc["debut"])) / vit, "chap": chap, "idx": n}); chap = None
    total = sum(s["dur"] for s in segs) or 1
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    need = total * (W * H / (3840 * 2160)) * 8e6 * 2.5      # estimation large : segments + assemblage
    free = shutil.disk_usage(WORK_ROOT).free
    log("Vidéo %s : %dx%d, %d segments, %.0f s, habillage : %s, %.1f Go libres dans %s" % (pl.get("nom"), W, H, len(segs), total, "oui" if hab else "non", free / 1e9, WORK_ROOT))
    if free < need:
        raise RuntimeError("Espace disque insuffisant dans %s : %.1f Go libres, environ %.1f Go nécessaires" % (WORK_ROOT, free / 1e9, need / 1e9))
    work = Path(tempfile.mkdtemp(prefix="esam_video_", dir=str(WORK_ROOT)))
    try:
        files, acc, chapters, pos, spans = [], 0.0, [], 0.0, {}
        sprites = load_sprites(pl, work)
        logo = None
        if hab and pl.get("logo"):
            logo = work / "logo.png"
            logo.write_bytes(base64.b64decode(pl["logo"].split(",", 1)[-1]))
        m = min(W, H); LH = int(round(m * 0.09)) // 2 * 2; MG = int(round(m * 0.03))
        for k, sg in enumerate(segs):
            out = work / ("s%03d.mp4" % k); dur = sg["dur"]
            if "carte" in sg:
                png = work / ("c%03d.png" % k)
                png.write_bytes(base64.b64decode(sg["carte"].split(",", 1)[-1]))
                job["libelle"] = "Carton %d" % (k + 1)
                cmd = [FFMPEG, "-loop", "1", "-framerate", "30", "-i", str(png), "-t", "%.3f" % dur, "-vf", vcard + tail]
            else:
                pc = sg["pc"]; src = pc["fichier"]; info = srcs[src]; vit = sg["vit"]
                job["libelle"] = "Extrait %d sur %d : %s" % (k + 1, len(segs), src)
                # retouches : couleurs puis flous sur l'image source, puis mise au format, puis formes (nettes à la taille de sortie), puis vitesse
                bargs, graph = blur_chain(pc.get("flous"), info["w"], info["h"], work, 1, pc.get("couleur"), info)
                nin = 1 + len(bargs) // 4
                kk = (max if fmt == "v" else min)(W / info["w"], H / info["h"])
                ox, oy = (W - info["w"] * kk) / 2, (H - info["h"] * kk) / 2
                sargs, sfc = shape_chain(pc.get("formes"), sprites, nin,
                                         lambda e: "(%s)*%.2f+(%.2f)" % (e, info["w"] * kk, ox), lambda e: "(%s)*%.2f+(%.2f)" % (e, info["h"] * kk, oy), info["h"] * kk)
                nin += len(sargs) // 2
                graph += vclip + ",setsar=1" + sfc + (",setpts=(PTS-STARTPTS)/%g" % vit if abs(vit - 1) > 0.001 else "") + ",fps=30,format=yuv420p"
                largs = []
                if logo:      # petit logo ESAM en bas à droite de toutes les images
                    largs = ["-i", str(logo)]
                    graph += ("[b];[%d:v]scale=%d:%d,format=rgba,colorchannelmixer=aa=0.9[l];[b][l]overlay=W-w-%d:H-h-%d:eof_action=repeat,format=yuv420p"
                              % (nin, LH, LH, MG, MG))
                cmd = ([FFMPEG, "-hwaccel", "auto", "-ss", "%.3f" % float(pc["debut"]), "-t", "%.3f" % (dur * vit), "-i", str(d / src)]
                       + bargs + sargs + largs + fc_args(work, k, graph) + ["-t", "%.3f" % dur])
            cmd += ENC["final"] + ["-g", "60", "-an", "-r", "30", str(out)]
            base = acc
            run(cmd, dur, lambda x: job.__setitem__("avance", 0.97 * (base + x * dur) / total), job)
            if not out.exists() or out.stat().st_size < 1000:
                raise RuntimeError("segment %d vide (%s)" % (k + 1, sg["pc"]["fichier"] if "pc" in sg else "carton"))
            real = (probe(out) or {}).get("dur") or dur       # durée réelle, pour des chapitres exacts
            if sg["chap"]: chapters.append([pos, sg["chap"]])
            if sg["idx"] is not None:
                sp = spans.setdefault(sg["idx"], [pos, pos]); sp[1] = pos + real
            pos += real
            files.append((out, sg["idx"])); acc += dur
        name = clean(pl.get("nom") or "ESAM_Compilation.mp4")
        name = re.sub(r'[\\/:*?"<>|]', "_", name)
        if not name.lower().endswith(".mp4"): name += ".mp4"
        title = clean(pl.get("titre") or name[:-4])
        def concat(parts, dest, extra):
            lst = work / (dest.stem + ".txt")
            lst.write_text("".join("file '%s'\n" % f.as_posix() for f in parts), encoding="utf-8")
            run([FFMPEG, "-f", "concat", "-safe", "0", "-i", str(lst)] + extra + ["-movflags", "+faststart", str(dest)], None, None, job)
            info = probe(dest)
            if not info or info["dur"] < 0.2: raise RuntimeError("la vidéo assemblée est illisible")
            return info
        if apart:
            # un fichier par passage : chaque extrait garde le nom de son passage
            job["libelle"] = "Assemblage"
            names, size = [], 0
            for n, it in enumerate(items):
                parts = [f for f, idx in files if idx == n]
                if not parts: continue
                one = "%s_%02d%s.mp4" % (name[:-4], n + 1, ("_" + slug(it.get("nom_passage") or "")) if slug(it.get("nom_passage") or "") else "")
                tmp = work / ("extrait%03d.mp4" % n)
                concat(parts, tmp, ["-c", "copy", "-metadata", "title=" + title])
                job["libelle"] = "Copie dans le Drive : " + one
                to_drive(tmp, d, one)
                names.append(one); size += (d / one).stat().st_size
            job["resultat"] = {"fichiers": names, "largeur": W, "hauteur": H, "duree": round(total, 1), "extraits": True,
                               "taille_mo": round(size / 1048576, 1)}
            job["libelle"] = "Extraits enregistrés : %d fichiers" % len(names)
            return
        job["libelle"] = "Assemblage"
        tmp = work / "final.mp4"
        meta = work / "chapitres.txt"
        def esc_meta(t): return re.sub(r"([=;#\\\n])", r"\\\1", t)
        lines = [";FFMETADATA1", "title=" + esc_meta(title)]
        for i, (a, t) in enumerate(chapters):
            b = chapters[i + 1][0] if i + 1 < len(chapters) else pos
            lines += ["[CHAPTER]", "TIMEBASE=1/1000", "START=%d" % round(a * 1000), "END=%d" % round(b * 1000), "title=" + esc_meta(t)]
        meta.write_text("\n".join(lines) + "\n", encoding="utf-8")
        concat([f for f, _ in files], tmp, ["-i", str(meta), "-map", "0", "-map_metadata", "1", "-map_chapters", "1", "-c", "copy"])
        job["libelle"] = "Copie dans le Drive"
        to_drive(tmp, d, name)
        def ts(x):
            x = int(x); h, m, sec = x // 3600, x % 3600 // 60, x % 60
            return ("%d:%02d:%02d" % (h, m, sec)) if h else ("%d:%02d" % (m, sec))
        chap_name = None
        if hab:      # liste des chapitres à coller dans une description : sans objet pour des extraits bruts
            chap_txt = "\n".join("%s %s" % (ts(a), t) for a, t in chapters) + "\n"
            chap_name = name[:-4] + "_chapitres.txt"
            try: (d / chap_name).write_text(clean(chap_txt), encoding="utf-8")
            except OSError as e: log("Fichier de chapitres non écrit :", e); chap_name = None
        # commentaires internes : fichier de sous-titres à part, jamais incrusté dans la vidéo (miroir de buildSrt dans index.html)
        def st(x):
            ms_ = int(round(max(0, x) * 1000))
            return "%02d:%02d:%02d,%03d" % (ms_ // 3600000, ms_ % 3600000 // 60000, ms_ % 60000 // 1000, ms_ % 1000)
        who = clean(pl.get("auteur") or "").strip()
        srt, nb = [], 0
        for n, it in enumerate(items):
            com = clean(it.get("commentaire") or "").strip()
            if not com or n not in spans: continue
            a, b = spans[n]; nb += 1
            srt += [str(nb), "%s --> %s" % (st(a), st(max(b, a + 2))), "Passage %d, %s :" % (n + 1, clean(it.get("nom_passage") or "")),
                    com + (" (%s)" % who if who else ""), ""]
        srt_name = None
        if nb:
            srt_name = name[:-4] + ".commentaires-ESAM.srt"
            try: (d / srt_name).write_text("\n".join(srt), encoding="utf-8")
            except OSError as e: log("Sous-titres non écrits :", e); srt_name = None
        job["resultat"] = {"fichier": name, "largeur": W, "hauteur": H, "duree": round(total, 1), "habillage": hab,
                           "commentaires": nb, "fichier_commentaires": srt_name,
                           "taille_mo": round((d / name).stat().st_size / 1048576, 1),
                           "chapitres": len(chapters) if hab else 0, "fichier_chapitres": chap_name}
        job["libelle"] = "Vidéo enregistrée : " + name
    finally:
        shutil.rmtree(work, ignore_errors=True)

# ---------------------------------------------------------------- réel et story (1080 x 1920), vidéo LinkedIn (4:5 ou carré)
RW, RH = 1080, 1920
# formats de sortie de l'onglet Réel : largeur, hauteur (miroir de RFMTS dans index.html) ; la story n'existe qu'en 9:16
REEL_FMTS = {"reel": (1080, 1920), "li": (1080, 1350), "carre": (1080, 1080)}
PHOTO_ZOOM = 0.08      # zoom lent sur les photos : +8 % sur la durée de la photo
MUSIC_EXT = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac"}

REEL_ZMAX = 4.0        # zoom maximal du cadre (miroir de RZMAX dans index.html)
# fond « image entière » : image réduite au 1/BG_DIV du format, flou de BG_SIG px à cette taille, luminosité x BG_DARK
# (miroir de RBGDIV, RBGSIG, RBGDARK et de rBackdrop dans index.html)
BG_DIV, BG_SIG, BG_DARK = 8, 3, 0.55

def crop_base(w, h, rw, rh):
    """Cadre au format rw:rh le plus grand possible dans l'image w x h (zoom 1), en pixels non arrondis, et zoom « image
    entière » (le plus petit, pour lequel toute l'image tient dans le cadre)."""
    if w * rh > h * rw: ch0 = float(h); cw0 = h * rw / float(rh)
    else: cw0 = float(w); ch0 = w * rh / float(rw)
    return cw0, ch0, min(cw0 / w, ch0 / h)

def crop_box(w, h, rw=9, rh=16, z=1.0):
    """Cadre au format rw:rh (9:16 par défaut) dans l'image source w x h, au zoom z : 1 = le plus grand cadre tenant dans
    l'image ; plus de 1 = cadre plus petit (REEL_ZMAX au plus) ; moins de 1 = cadre plus grand que l'image, jusqu'à
    « image entière ». Rend (largeur, hauteur, course horizontale, course verticale) en pixels pairs ; une course négative :
    le cadre déborde de l'image dans ce sens (le reste est rempli par l'image floutée). Miroir de rCrop dans index.html."""
    cw0, ch0, zf = crop_base(w, h, rw, rh)
    z = min(REEL_ZMAX, max(zf, float(z if z is not None else 1)))
    cw = int(round(cw0 / z / 2)) * 2; ch = int(round(ch0 / z / 2)) * 2
    return cw, ch, w - cw, h - ch

def key_at(keys, t, f, default=0.5):
    """Valeur du champ f à l'instant t, lissée en S entre les points, en ligne droite après un point marqué « l »
    (miroir de rKeyAt dans index.html et de key_expr)."""
    ks = sorted(keys or [], key=lambda k: float(k["t"]))
    if not ks: return default
    v = lambda k: float(k.get(f, default))
    if t <= float(ks[0]["t"]): return v(ks[0])
    if t >= float(ks[-1]["t"]): return v(ks[-1])
    for a, b in zip(ks, ks[1:]):
        if t < float(b["t"]):
            s = (t - float(a["t"])) / max(0.001, float(b["t"]) - float(a["t"]))
            if not a.get("l"): s = s * s * (3 - 2 * s)
            return v(a) + (v(b) - v(a)) * s
    return default

def key_expr(keys, f, default=0.5, var="t", lo=0.0, hi=1.0):
    """Valeur du champ f (entre lo et hi, 0 à 1 par défaut) en fonction de var (secondes depuis le début du morceau), lissée
    entre les points (expression ffmpeg entre parenthèses ; miroir de rKeyAt dans index.html : même lissage en S, ligne
    droite après un point marqué « l », posé par le suivi automatique).
    Un point sans ce champ (cadrage d'avant le cadre libre) prend la valeur par défaut.
    Somme à plat, un terme par intervalle : un suivi de plusieurs centaines de points ne s'emboîte pas."""
    ks = sorted(({"t": float(k["t"]), "v": min(hi, max(lo, float(k.get(f, default)))), "l": bool(k.get("l"))} for k in (keys or [])), key=lambda k: k["t"])
    if not ks: return "(%.4f)" % default
    e = "%.4f" % ks[0]["v"]
    for a, b in zip(ks, ks[1:]):
        if abs(b["v"] - a["v"]) < 0.00005: continue
        sm = "clip((%s-(%.3f))/%.3f,0,1)" % (var, a["t"], max(0.001, b["t"] - a["t"]))
        e += "+(%.4f)*%s" % (b["v"] - a["v"], sm) + ("" if a["l"] else "*%s*(3-2*%s)" % (sm, sm))
    return "(" + e + ")"

def reel_backdrop(rw, rh):
    """Fond « image entière » au format rw x rh : l'image qui couvre le format, réduite, floutée et assombrie, comme le font
    les réseaux (miroir de rBackdrop dans index.html). Suite de filtre sans étiquette."""
    bw, bh = max(2, int(round(rw / BG_DIV / 2)) * 2), max(2, int(round(rh / BG_DIV / 2)) * 2)
    return ("scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,gblur=sigma=%g,"
            "colorchannelmixer=rr=%g:gg=%g:bb=%g,scale=%d:%d:flags=bilinear,setsar=1") % (bw, bh, bw, bh, BG_SIG, BG_DARK, BG_DARK, BG_DARK, rw, rh)

def frame_chain(w, h, cles, rw, rh, dur):
    """Mise au format rw x rh d'un morceau de w x h pixels selon son cadrage (points {t, x, y, z}, voir rCam dans index.html) :
    (suite de filtre de l'image source, déjà floutée, vers l'image au format, sans étiquette de fin ; fx, fy : expression de
    la position en pixels de sortie d'une position en fraction de l'image source ; hauteur de l'image source à l'écran en
    pixels de sortie, pour la taille des formes).
    - zoom constant, cadre dans l'image : crop qui suit x et y, puis mise à l'échelle (le cas d'avant le cadre libre) ;
    - zoom constant, cadre qui déborde : image réduite posée sur le fond flouté (overlay qui suit x et y) ;
    - zoom qui varie : zoompan sur une toile au format qui contient tous les cadres du morceau (image posée sur fond
      transparent), puis posée sur le fond flouté. La taille des formes suivies reste celle du début du morceau."""
    cw0, ch0, zf = crop_base(w, h, rw, rh)
    ks = cles or []
    zs = [min(REEL_ZMAX, max(zf, float(k.get("z", 1)))) for k in ks] or [1.0]
    if max(zs) - min(zs) < 0.002:
        cw, ch, cx, cy = crop_box(w, h, rw, rh, zs[0])
        k = rw / float(cw)
        xe = "%s*(%d)" % (key_expr(ks, "x"), cx) if cx else "0"
        ye = "%s*(%d)" % (key_expr(ks, "y"), cy) if cy else "0"
        fx = lambda e: "(%s*%d-(%s))*%.5f" % (e, w, xe, k)
        fy = lambda e: "(%s*%d-(%s))*%.5f" % (e, h, ye, k)
        if cx >= 0 and cy >= 0:
            return "crop=w=%d:h=%d:x='%s':y='%s',scale=%d:%d:flags=lanczos,setsar=1" % (cw, ch, xe, ye, rw, rh), fx, fy, h * k
        sw2, sh2 = max(2, int(round(w * k / 2)) * 2), max(2, int(round(h * k / 2)) * 2)
        return ("split[ra][rb];[ra]%s[rg];[rb]scale=%d:%d:flags=lanczos,setsar=1[rf];[rg][rf]overlay=x='-(%s)*%.5f':y='-(%s)*%.5f'"
                % (reel_backdrop(rw, rh), sw2, sh2, xe, k, ye, k)), fx, fy, h * k
    # zoom variable : région de la source qui contient tous les cadres du morceau, élargie au format
    ts = sorted(set([0.0, float(dur)] + [float(q["t"]) for q in ks]))
    samples = []
    for a, b in zip(ts, ts[1:]):
        samples += [a + (b - a) * i / 16.0 for i in range(16)]
    samples.append(ts[-1])
    rects = []
    for t in samples:
        z = min(REEL_ZMAX, max(zf, key_at(ks, t, "z", 1)))
        cw, ch = cw0 / z, ch0 / z
        x, y = min(1, max(0, key_at(ks, t, "x"))), min(1, max(0, key_at(ks, t, "y")))
        rects.append(((w - cw) * x, (h - ch) * y, cw, ch))
    x0 = min(r[0] for r in rects); y0 = min(r[1] for r in rects)
    x1 = max(r[0] + r[2] for r in rects); y1 = max(r[1] + r[3] for r in rects)
    ar = rw / float(rh); Rw, Rh = x1 - x0, y1 - y0
    if Rw / Rh < ar: x0 -= (Rh * ar - Rw) / 2; Rw = Rh * ar
    else: y0 -= (Rw / ar - Rh) / 2; Rh = Rw / ar
    mincw = min(r[2] for r in rects)
    f = min(1.0, rw / mincw, 4.0 * rw / Rw)                         # toile au plus de 4 fois la largeur de sortie
    Cw = max(2, int(round(Rw * f / 2)) * 2); Ch = max(2, int(round(Cw * rh / float(rw) / 2)) * 2)
    # partie de la source dans la région, réduite de f et posée sur la toile transparente
    ix0, iy0 = max(0, int(x0)), max(0, int(y0))
    ix1, iy1 = min(w, int(x0 + Rw + 0.999)), min(h, int(y0 + Rh + 0.999))
    iw, ih = max(2, (ix1 - ix0) // 2 * 2), max(2, (iy1 - iy0) // 2 * 2)
    siw, sih = max(2, min(Cw, int(round(iw * f / 2)) * 2)), max(2, min(Ch, int(round(ih * f / 2)) * 2))
    px, py = min(Cw - siw, max(0, int(round((ix0 - x0) * f)))), min(Ch - sih, max(0, int(round((iy0 - y0) * f))))
    def cam(var):
        Z = "clip(%s,%.5f,%g)" % (key_expr(ks, "z", 1, var, 0.0, REEL_ZMAX), zf, REEL_ZMAX)
        X, Y = key_expr(ks, "x", 0.5, var), key_expr(ks, "y", 0.5, var)
        sx = "(%d-%.3f/%s)*%s" % (w, cw0, Z, X); sy = "(%d-%.3f/%s)*%s" % (h, ch0, Z, Y)
        return Z, sx, sy
    Z, sx, sy = cam("it")
    zp = "zoompan=z='min(10,%.5f*%s)':x='(%s-(%.3f))*%.5f':y='(%s-(%.3f))*%.5f':d=1:s=%dx%d:fps=30" % (Rw / cw0, Z, sx, x0, f, sy, y0, f, rw, rh)
    if Rw / mincw > 10: log("Réel : zoom trop fort pour une seule toile (%.1f), limité à 10" % (Rw / mincw))
    chain = ("fps=30,split[ra][rb];[ra]%s[rg];[rb]crop=%d:%d:%d:%d,scale=%d:%d:flags=lanczos,format=yuva420p,pad=%d:%d:%d:%d:color=black@0,%s,setsar=1[rf];"
             "[rg][rf]overlay=0:0:shortest=1") % (reel_backdrop(rw, rh), iw, ih, ix0, iy0, siw, sih, Cw, Ch, px, py, zp)
    Zt, sxt, syt = cam("t")
    kt = "(%.5f*%s)" % (rw / cw0, Zt)
    fx = lambda e: "(%s*%d-(%s))*%s" % (e, w, sxt, kt)
    fy = lambda e: "(%s*%d-(%s))*%s" % (e, h, syt, kt)
    z0 = min(REEL_ZMAX, max(zf, key_at(ks, 0, "z", 1)))
    return chain, fx, fy, h * rw / (cw0 / z0)

# flous (comme softBlur dans index.html) : écart type du flou doux en fraction du petit côté de la zone, largeur du fondu de bord
# (ovale au flou doux, puis rectangle ou mosaïque), nombre de carreaux de la mosaïque sur le petit côté
BLUR, FEATHER, FEATHER2, PIX = 0.1, 0.4, 0.15, 8

def zone_box(z, w, h):
    """Taille en pixels (paire) d'une zone de flou : hauteur = s x hauteur de l'image, largeur = hauteur x ar (miroir de fxZone dans index.html)."""
    zh = max(8, int(float(z.get("s") or 0.2) * h) // 2 * 2)
    zw = max(8, int(zh * float(z.get("ar") or 1)) // 2 * 2)
    return min(zw, w // 2 * 2), min(zh, h // 2 * 2)

def blur_mask(work, zw, zh, rect, feather):
    """Masque aux bords fondus (niveaux de gris) d'une zone de zw x zh pixels, ovale ou rectangle, fait une fois par taille."""
    out = work / ("masque_%s_%d_%d_%d.png" % ("r" if rect else "o", zw, zh, round(feather * 100)))
    if not out.exists():
        if rect:
            r = max(1.0, feather * min(zw, zh) / 2)
            a = "255*clip(min(X,W-1-X)/%g,0,1)*clip(min(Y,H-1-Y)/%g,0,1)" % (r, r)
        else:
            a = "255*clip((1-hypot((X-W/2)/(W/2),(Y-H/2)/(H/2)))/%g,0,1)" % feather
        run([FFMPEG, "-f", "lavfi", "-i", "color=c=black:s=%dx%d,format=gray" % (zw, zh), "-vf", "geq=lum='%s'" % a, "-frames:v", "1", str(out)])
    return out

def color_params(c):
    """Réglages de couleur d'un morceau ({lum, con, sat, temp}, de -100 à 100) vers les paramètres du modèle :
    gains de température gr, gg, gb, luminosité b (multiplication), contraste c (autour de 0,5), saturation s.
    Miroir de fxColParams dans index.html (mêmes formules, mêmes arrondis)."""
    def v(k):
        try: x = float((c or {}).get(k) or 0)
        except (TypeError, ValueError): x = 0.0
        return min(100, max(-100, int(math.floor(x + 0.5))))
    t = v("temp") / 100; a = abs(t)
    r3 = lambda x: math.floor(x * 1000 + 0.5) / 1000
    return {"b": r3(1 + v("lum") / 200), "c": r3(1 + v("con") / 200), "s": r3(1 + v("sat") / 100),
            "gr": r3(1 - 0.2 * a if t < 0 else 1), "gg": r3(1 - 0.06 * a), "gb": r3(1 - 0.2 * a if t > 0 else 1)}

def color_chain(c):
    """Filtre ffmpeg des couleurs (vide si le réglage est neutre), à appliquer à l'image source avant les flous.
    Miroir de fxColor et fxColPix dans index.html : par canal, gain de température, luminosité, contraste, chaque étape bornée
    (lutrgb), puis saturation par la matrice de saturate() en CSS (colorchannelmixer, bornée aussi)."""
    p = color_params(c)
    if all(abs(p[k] - 1) < 1e-9 for k in ("b", "c", "s", "gr", "gg", "gb")): return ""
    lut = lambda g: "clip((clip(val*%.4f,0,255)-127.5)*%.4f+127.5,0,255)" % (g * p["b"], p["c"])
    f = "format=gbrp,lutrgb=r='%s':g='%s':b='%s'" % (lut(p["gr"]), lut(p["gg"]), lut(p["gb"]))
    s = p["s"]
    if abs(s - 1) > 1e-9:
        m = [[0.213 + 0.787 * s, 0.715 - 0.715 * s, 0.072 - 0.072 * s],
             [0.213 - 0.213 * s, 0.715 + 0.285 * s, 0.072 - 0.072 * s],
             [0.213 - 0.213 * s, 0.715 - 0.715 * s, 0.072 + 0.928 * s]]
        f += ",colorchannelmixer=" + ":".join("%s%s=%.5f" % (a, b, m[i][j]) for i, a in enumerate("rgb") for j, b in enumerate("rgb"))
    return f

# matrice YUV de la source (color_space de ffprobe) vers le nom attendu par scale ; une source sans indication est lue en BT.601
YUV_MATRIX = {"bt709": "bt709", "smpte170m": "smpte170m", "bt470bg": "bt470", "smpte240m": "smpte240m", "bt2020nc": "bt2020", "bt2020c": "bt2020", "fcc": "fcc"}

def blur_chain(flous, w, h, work, first, couleur=None, info=None):
    """Couleurs du passage puis zones de flou suivies (ovale ou rectangle, flou doux ou mosaïque), appliquées à l'image
    source avant le cadrage : (entrées ffmpeg des masques, filtre de [0:v] vers la suite). info : métadonnées de la
    source (probe), pour revenir au YUV avec la matrice de la source après les couleurs (sinon BT.601 : teintes faussées)."""
    fc, last, args = "", "[0:v]", []
    cc = color_chain(couleur)
    if cc:
        info = info or {}
        fc, last = "[0:v]%s,scale=out_color_matrix=%s:out_range=%s,format=yuv420p[cc];" % (
            cc, YUV_MATRIX.get(info.get("matrice"), "bt601"), "pc" if info.get("plage") in ("pc", "jpeg") else "tv"), "[cc]"
    for j, z in enumerate(flous or []):
        zw, zh = zone_box(z, w, h)
        rect, pixel = z.get("forme") == "rect", z.get("mode") == "pixel"
        ex = "clip(%s*%d-%d,0,%d)" % (key_expr(z.get("cles"), "x"), w, zw // 2, w - zw)
        ey = "clip(%s*%d-%d,0,%d)" % (key_expr(z.get("cles"), "y"), h, zh // 2, h - zh)
        if pixel:
            b = max(2, int(round(min(zw, zh) / PIX)))
            eff = "scale=%d:%d:flags=area,scale=%d:%d:flags=neighbor" % (max(1, int(round(zw / b))), max(1, int(round(zh / b))), zw, zh)
        else:
            eff = "gblur=sigma=%.1f" % (min(zw, zh) * BLUR)
        args += ["-loop", "1", "-i", str(blur_mask(work, zw, zh, rect, FEATHER2 if rect or pixel else FEATHER))]
        fc += ("%ssplit[fa%d][fb%d];[fb%d]crop=%d:%d:x='%s':y='%s',%s,format=yuva420p[fc%d];[%d:v]format=gray[fm%d];"
               "[fc%d][fm%d]alphamerge[fz%d];[fa%d][fz%d]overlay=x='%s':y='%s':shortest=1[fo%d];") % (
               last, j, j, j, zw, zh, ex, ey, eff, j, first + j, j, j, j, j, j, j, ex, ey, j)
        last = "[fo%d]" % j
    return args, fc + last

def load_sprites(pl, work):
    """Écrit les dessins de formes envoyés par l'appli (PNG transparents, un par flèche ou cercle) : {identifiant: fichier}."""
    out = {}
    for i, (k, data) in enumerate((pl.get("sprites") or {}).items()):
        out[str(k)] = png_from(data, work / ("forme%03d.png" % i))
    return out

def shape_chain(formes, sprites, first, fx, fy, hsrc):
    """Formes suivies (flèches, cercles) posées sur l'image déjà mise au format, donc nettes à la taille de sortie.
    fx, fy : expression de la position en pixels de sortie à partir de la position en fraction de l'image source ;
    hsrc : hauteur de l'image source à l'écran, en pixels de sortie (le dessin est fait pour une hauteur « ref »).
    Rend (entrées ffmpeg, suite de filtre à accoler au filtre précédent, sans étiquette de fin)."""
    args, fc = [], ""
    for f in formes or []:
        png = sprites.get(str(f.get("image")))
        if not png: continue
        k = len(args) // 2
        F = hsrc / max(1.0, float(f.get("ref") or 2160))
        a = max(0.0, float(f.get("debut") or 0)); b = float(f["fin"]) if f.get("fin") is not None else 1e6
        args += ["-i", str(png)]
        fc += ("[sa%d];[%d:v]scale=w='max(2,iw*%.5f)':h='max(2,ih*%.5f)',format=rgba[sb%d];"
               "[sa%d][sb%d]overlay=x='%s-(%.2f)':y='%s-(%.2f)':eof_action=repeat:enable='between(t,%.3f,%.3f)'") % (
               k, first + k, F, F, k, k, k, fx(key_expr(f.get("cles"), "x")), float(f.get("ax") or 0) * F,
               fy(key_expr(f.get("cles"), "y")), float(f.get("ay") or 0) * F, a, b)
    return args, fc

def story_cuts(total, bounds, limit):
    """Instants de coupe d'une story : morceaux de `limit` secondes au plus, coupés de préférence à une limite de passage (miroir de storyCuts dans index.html)."""
    cuts, last = [0.0], 0.0
    while total - last > limit + 0.01:
        cand = [b for b in bounds if last + 10 < b <= last + limit]
        last = cand[-1] if cand else last + limit - 2
        cuts.append(last)
    cuts.append(total)
    return cuts

def png_from(data, path):
    """Écrit une image envoyée en base64 (data URL) dans un fichier."""
    path.write_bytes(base64.b64decode(data.split(",", 1)[-1]))
    return path

def do_reel(job):
    """Calcul « reel » : passages recadrés au format choisi (1080 x 1920, ou 1080 x 1350 et 1080 x 1080 pour LinkedIn) avec
    flous et cadrage animés, photos, calques PNG, carton de fin, musique ; story (9:16 seulement) découpée sans réencodage."""
    d = folder(job["dossier"]); pl = job["_payload"]
    fmt = pl.get("format") or "reel"
    if fmt not in REEL_FMTS: raise ValueError("format inconnu : " + clean(str(fmt)))
    RW, RH = REEL_FMTS[fmt]
    story = pl.get("mode") == "story" and fmt == "reel"
    segs_in = pl.get("segments") or []
    if not segs_in: raise ValueError("aucun passage")
    srcs = {}
    for sg in segs_in:
        for pc in sg.get("morceaux") or []:
            name = pc["fichier"]
            if name not in srcs:
                f = d / name
                if not f.is_file() or f.parent != d: raise ValueError("rush introuvable : " + name)
                srcs[name] = probe(f)
                if not srcs[name]: raise ValueError("rush illisible : " + name)
    music = None
    if pl.get("musique"):
        mname = clean(pl["musique"].get("fichier") or "")
        if not re.fullmatch(r"musique\.[a-z0-9]{2,4}", mname): raise ValueError("musique invalide")
        music = d / WORK_DIR / mname
        if not music.is_file(): raise ValueError("musique introuvable sur le PC, choisissez-la à nouveau")
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="esam_reel_", dir=str(WORK_ROOT)))
    try:
        # calques dessinés par le navigateur (logo, titre, textes, accéléré) : image plein cadre, plage de temps, fondus
        sprites = load_sprites(pl, work)
        layers = []
        for i, c in enumerate(pl.get("calques") or []):
            layers.append((png_from(c["image"], work / ("c%03d.png" % i)), float(c["debut"]), float(c["fin"]),
                           float(c.get("fi") or 0), float(c.get("fo") or 0)))
        plan, pos = [], 0.0
        for i, sg in enumerate(segs_in):
            if sg.get("type") == "photo":
                img = png_from(sg["image"], work / ("p%03d.jpg" % i))
                dur = max(0.5, float(sg.get("duree") or 3))
                plan.append(("photo", sg, img, 1.0, pos, dur, i)); pos += dur
                continue
            for pc in sg["morceaux"]:
                vit = speed_of(pc, sg.get("vitesse") or 1)      # vitesse par morceau ; celle du passage pour une appli plus ancienne
                src_d = max(0.05, float(pc["fin"]) - float(pc["debut"]))
                plan.append(("clip", pc, None, vit, pos, src_d / vit, i))
                pos += src_d / vit
        clips_end = pos
        if pl.get("fin"):
            fin = png_from(pl["fin"]["image"], work / "fin.png")
            plan.append(("fin", None, fin, 1.0, pos, float(pl["fin"].get("duree") or 3), None))
            pos += float(pl["fin"].get("duree") or 3)
        total = pos
        free = shutil.disk_usage(WORK_ROOT).free
        if free < total * 3e6 + 2e8:
            raise RuntimeError("Espace disque insuffisant dans %s" % WORK_ROOT)
        log("Réel %s : %d segments, %d calques, %.1f s, musique : %s" % (pl.get("nom"), len(plan), len(layers), total, music.name if music else "non"))

        def over(at, dur, first):
            """Calques visibles entre at et at + dur, posés sur [b] : entrées ffmpeg et suite du filtre."""
            args, fc, last, k = [], "", "[b]", 0
            for png, a, b, fi, fo in layers:
                if b <= at + 0.001 or a >= at + dur - 0.001: continue
                s0, e0 = a - at, b - at
                f = "format=rgba"
                if fi and s0 >= 0: f += ",fade=t=in:st=%.3f:d=%.3f:alpha=1" % (s0, fi)
                if fo and e0 - fo >= 0: f += ",fade=t=out:st=%.3f:d=%.3f:alpha=1" % (e0 - fo, fo)
                args += ["-loop", "1", "-framerate", "30", "-i", str(png)]
                fc += ";[%d:v]%s[l%d];%s[l%d]overlay=0:0:shortest=1:enable='gte(t,%.3f)*lt(t,%.3f)'[m%d]" % (first + k, f, k, last, k, max(0.0, s0), e0, k)
                last = "[m%d]" % k; k += 1
            return args, fc + ";%sformat=yuv420p[v]" % last

        files, acc, seg_bounds = [], 0.0, []
        for k, (kind, pc, img, vit, at, dur, idx) in enumerate(plan):
            out = work / ("s%03d.mp4" % k)
            if kind == "fin":
                job["libelle"] = "Carton de fin"
                cmd = [FFMPEG, "-loop", "1", "-framerate", "30", "-i", str(img), "-t", "%.3f" % dur,
                       "-vf", "scale=%d:%d,setsar=1,fps=30,format=yuv420p" % (RW, RH)]
            else:
                if not seg_bounds or seg_bounds[-1][1] != idx: seg_bounds.append((at, idx))
                job["libelle"] = "%s %d sur %d : %s" % ("Photo" if kind == "photo" else "Passage", idx + 1, len(segs_in),
                                                        clean(segs_in[idx].get("nom") or (pc or {}).get("fichier") or ""))
                nextra = 0
                if kind == "photo":
                    if pc.get("zoom"):
                        n = max(1, int(round(dur * 30)))
                        # agrandie 4 fois avant le zoom lent pour éviter les saccades d'arrondi de zoompan
                        cmd = [FFMPEG, "-i", str(img)]
                        fc = ("[0:v]scale=%d:%d,zoompan=z='1+%.4f*on/%d':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=%d:s=%dx%d:fps=30,setsar=1[b]"
                              % (RW * 4, RH * 4, PHOTO_ZOOM, n, n, RW, RH))
                    else:
                        cmd = [FFMPEG, "-loop", "1", "-framerate", "30", "-i", str(img)]
                        fc = "[0:v]scale=%d:%d,setsar=1,fps=30[b]" % (RW, RH)
                else:
                    info = srcs[pc["fichier"]]
                    bargs, bfc = blur_chain(pc.get("flous"), info["w"], info["h"], work, 1, pc.get("couleur"), info)
                    # cadre au format (place, taille, zoom pendant le morceau), puis formes suivies ramenées au cadre
                    mise, fx, fy, hsrc = frame_chain(info["w"], info["h"], pc.get("cles"), RW, RH, dur * vit)
                    sargs, sfc = shape_chain(pc.get("formes"), sprites, 1 + len(bargs) // 4, fx, fy, hsrc)
                    fc = bfc + mise + sfc + ",setpts=(PTS-STARTPTS)/%g,fps=30[b]" % vit
                    cmd = [FFMPEG, "-hwaccel", "auto", "-ss", "%.3f" % float(pc["debut"]), "-t", "%.3f" % (dur * vit), "-i", str(d / pc["fichier"])] + bargs + sargs
                    nextra = len(bargs) // 4 + len(sargs) // 2
                oargs, ofc = over(at, dur, 1 + nextra)
                cmd += oargs + fc_args(work, k, fc + ofc) + ["-map", "[v]", "-t", "%.3f" % dur]
            cmd += ENC["reel"] + ["-g", "60", "-an", "-r", "30", str(out)]
            base = acc
            run(cmd, dur, lambda x: job.__setitem__("avance", 0.9 * (base + x * dur) / total), job)
            if not out.exists() or out.stat().st_size < 1000:
                raise RuntimeError("segment %d vide" % (k + 1))
            files.append(out); acc += dur
        job["libelle"] = "Assemblage"
        lst = work / "liste.txt"
        lst.write_text("".join("file '%s'\n" % f.as_posix() for f in files), encoding="utf-8")
        joined = work / "assemble.mp4"
        run([FFMPEG, "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)], None, None, job)
        real = (probe(joined) or {}).get("dur") or total
        final = work / "final.mp4"
        meta_t = ["-metadata", "title=" + clean(pl.get("titre_video") or "ESAM")]
        if music:
            job["libelle"] = "Musique"
            fo = min(2.0, real / 3)
            run([FFMPEG, "-i", str(joined), "-ss", "%.3f" % float(pl["musique"].get("debut") or 0), "-i", str(music),
                 "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                 "-af", "afade=t=in:st=0:d=0.5,afade=t=out:st=%.3f:d=%.3f" % (max(0, real - fo), fo),
                 "-t", "%.3f" % real] + meta_t + ["-movflags", "+faststart", str(final)], real, None, job)
        else:
            run([FFMPEG, "-i", str(joined), "-c", "copy"] + meta_t + ["-movflags", "+faststart", str(final)], None, None, job)
        base_name = re.sub(r'[\\/:*?"<>|]', "_", clean(pl.get("nom") or ("ESAM_Story" if story else "ESAM_Reel")))
        outs = []
        if story:
            bounds = [b for b, _ in seg_bounds] + [clips_end]
            cuts = story_cuts(real, bounds, float(pl.get("story_max") or 60))
            n = len(cuts) - 1
            for i in range(n):
                a, b = cuts[i], cuts[i + 1]
                job["libelle"] = "Story %d sur %d" % (i + 1, n)
                part = work / ("story%02d.mp4" % i)
                # coupe sans réencodage : les coupures tombent au début d'un passage, donc sur une image clé
                run([FFMPEG, "-ss", "%.3f" % a, "-i", str(final), "-t", "%.3f" % (b - a), "-map", "0", "-c", "copy",
                     "-avoid_negative_ts", "make_zero"] + meta_t + ["-movflags", "+faststart", str(part)], None, None, job)
                job["avance"] = 0.9 + 0.08 * (i + 1) / n
                outs.append((part, base_name + ("_%dsur%d.mp4" % (i + 1, n) if n > 1 else ".mp4")))
        else:
            outs.append((final, base_name + ".mp4"))
        job["libelle"] = "Copie dans le Drive"
        names, size = [], 0
        for src, name in outs:
            part = d / (name + ".partiel")
            try:
                shutil.copyfile(str(src), str(part))
                if part.stat().st_size != src.stat().st_size: raise RuntimeError("copie incomplète")
                os.replace(str(part), str(d / name))
            except Exception as e:
                try: part.unlink()
                except OSError: pass
                keep = WORK_ROOT / name
                shutil.copyfile(str(src), str(keep))
                raise RuntimeError("copie dans le Drive impossible (%s). La vidéo est gardée sur le PC : %s" % (e, keep))
            names.append(name); size += (d / name).stat().st_size
        job["resultat"] = {"fichiers": names, "largeur": RW, "hauteur": RH, "duree": round(real, 1),
                           "taille_mo": round(size / 1048576, 1), "musique": bool(music)}
        job["libelle"] = "Enregistré : " + ", ".join(names)
    finally:
        shutil.rmtree(work, ignore_errors=True)

def photo(d, name, t):
    """Extrait une image pleine résolution d'un rush à l'instant t, dans le sous-dossier Photos."""
    f = d / name
    if not f.is_file() or f.parent != d: raise ValueError("rush introuvable")
    out_dir = d / "Photos"; out_dir.mkdir(exist_ok=True)
    stem = "ESAM_" + slug(Path(name).stem) + "_" + ("%07.1f" % t).replace(".", "s")
    out = out_dir / (stem + ".jpg")
    run([FFMPEG, "-ss", "%.3f" % t, "-i", str(f), "-frames:v", "1", "-q:v", "2", str(out)])
    return out

# ---------------------------------------------------------------- découpe des rushs bruts (sans réencodage)
# Un MP4 ou un MOV est une suite de boîtes (taille, type, contenu) : « mdat » porte les images, « moov » l'index des
# pistes (durée, taille et place de chaque échantillon). La découpe recopie tels quels les octets des échantillons de la
# période et ne réécrit que l'index : aucune image n'est réencodée, et toutes les pistes sont gardées (vidéo, son,
# données DJI, timecode). Sans les métadonnées : seules les pistes d'image et de son restent, sans date, appareil ni GPS.
# Miroir de mp4Cut, srtCut et cutName dans index.html : les deux côtés produisent les mêmes octets.
MP4_MAX_MOOV = 512 << 20

def _u32(b, o): return struct.unpack_from(">I", b, o)[0]
def _i32(b, o): return struct.unpack_from(">i", b, o)[0]
def _u64(b, o): return struct.unpack_from(">Q", b, o)[0]
def _box(t, payload): return struct.pack(">I4s", 8 + len(payload), t) + payload
def _half(x): return int(math.floor(x + 0.5))

def mp4_kids(b, a, z):
    """Boîtes rangées entre les positions a et z : (type, début, début du contenu, fin)."""
    out = []
    while a + 8 <= z:
        n = _u32(b, a); t = bytes(b[a + 4:a + 8]); h = 8
        if n == 1:
            if a + 16 > z: break
            n = _u64(b, a + 8); h = 16
        elif n == 0: n = z - a
        if n < h or a + n > z: break
        out.append((t, a, a + h, a + n)); a += n
    return out

def mp4_head(path):
    """Boîtes ftyp et moov d'un fichier (octets entiers, en-tête compris), lues sans charger les images."""
    size = os.path.getsize(path); ftyp = moov = b""; pos = 0
    with open(path, "rb") as f:
        while pos + 8 <= size:
            f.seek(pos); h = f.read(16)
            if len(h) < 8: break
            n = _u32(h, 0); t = h[4:8]; hl = 8
            if n == 1:
                if len(h) < 16: break
                n = _u64(h, 8); hl = 16
            elif n == 0: n = size - pos
            if n < hl: break
            if t == b"moof": raise ValueError("MP4 fragmenté")
            if t in (b"ftyp", b"moov") and pos + n <= size:
                if n > MP4_MAX_MOOV: raise ValueError("index du fichier trop gros")
                f.seek(pos); data = f.read(n)
                if t == b"ftyp": ftyp = ftyp or data
                else: moov = moov or data
            pos += n
    if not moov: raise ValueError("fichier sans index (moov)")
    return ftyp, moov

def _runs(vals):
    """Valeurs successives regroupées : [(nombre, valeur)]."""
    out = []
    for v in vals:
        if out and out[-1][1] == v: out[-1][0] += 1
        else: out.append([1, v])
    return out

def mp4_track(b, trak):
    """Tables d'une piste : identifiant, type, échelle de temps, et par échantillon durée, date de décodage, décalage
    d'affichage, taille, place dans le fichier, image clé."""
    tr = {"box": trak, "hdlr": b"", "ts": 1, "n": 0, "shift": 0.0, "edts": False}
    st = {}
    for t, a, c, z in mp4_kids(b, trak[2], trak[3]):
        if t == b"edts":
            tr["edts"] = True
            for t2, a2, c2, z2 in mp4_kids(b, c, z):
                if t2 == b"elst": tr["elst"] = (c2, z2)
        if t != b"mdia": continue
        for t2, a2, c2, z2 in mp4_kids(b, c, z):
            if t2 == b"mdhd": tr["ts"] = _u32(b, c2 + (20 if b[c2] == 1 else 12)) or 1
            elif t2 == b"hdlr": tr["hdlr"] = bytes(b[c2 + 8:c2 + 12])
            elif t2 == b"minf":
                for t3, a3, c3, z3 in mp4_kids(b, c2, z2):
                    if t3 == b"stbl":
                        for t4, a4, c4, z4 in mp4_kids(b, c3, z3): st.setdefault(t4, (c4, z4))
    if b"stsz" not in st or b"stts" not in st or b"stsc" not in st or (b"stco" not in st and b"co64" not in st):
        if b"stz2" in st: raise ValueError("table de tailles compacte (stz2) non prise en charge")
        return tr
    c = st[b"stsz"][0]; uni = _u32(b, c + 4); n = _u32(b, c + 8)
    size = [uni] * n if uni else list(struct.unpack_from(">%dI" % n, b, c + 12))
    tr["uni"] = uni
    c = st[b"stts"][0]; dur = []
    for i in range(_u32(b, c + 4)):
        k, d = struct.unpack_from(">II", b, c + 8 + i * 8); dur.extend([d] * min(k, n - len(dur)))
        if len(dur) >= n: break
    dur.extend([dur[-1] if dur else 0] * (n - len(dur)))
    cto = None
    if b"ctts" in st:
        c = st[b"ctts"][0]; cto = []; tr["ctts"] = bytes(b[c:c + 4])
        for i in range(_u32(b, c + 4)):
            k, d = struct.unpack_from(">Ii", b, c + 8 + i * 8); cto.extend([d] * min(k, n - len(cto)))
            if len(cto) >= n: break
        cto.extend([0] * (n - len(cto)))
    for key in (b"stss", b"stps"):
        if key in st:
            c = st[key][0]; tr[key] = set(struct.unpack_from(">%dI" % _u32(b, c + 4), b, c + 8))
    if b"co64" in st: c = st[b"co64"][0]; co = struct.unpack_from(">%dQ" % _u32(b, c + 4), b, c + 8)
    else: c = st[b"stco"][0]; co = struct.unpack_from(">%dI" % _u32(b, c + 4), b, c + 8)
    c = st[b"stsc"][0]; ent = [struct.unpack_from(">III", b, c + 8 + i * 12) for i in range(_u32(b, c + 4))]
    off = [0] * n; sdi = [1] * n; j = e = 0
    for ci in range(len(co)):
        if not ent or j >= n: break
        while e + 1 < len(ent) and ent[e + 1][0] <= ci + 1: e += 1
        o = co[ci]
        for _ in range(ent[e][1]):
            if j >= n: break
            off[j] = o; sdi[j] = ent[e][2]; o += size[j]; j += 1
    n = j
    dts = [0] * n; t = 0
    for i in range(n): dts[i] = t; t += dur[i]
    # décalage d'affichage de la piste (liste de montage) : retard initial, puis début pris dans le média
    if "elst" in tr:
        c, z = tr["elst"]; v1 = b[c] == 1; delay = 0.0; mt = 0; p = c + 8
        for i in range(_u32(b, c + 4)):
            if p + (20 if v1 else 12) > z: break
            sd, m = (_u64(b, p), struct.unpack_from(">q", b, p + 8)[0]) if v1 else (_u32(b, p), _i32(b, p + 4))
            p += 20 if v1 else 12
            if m < 0: delay += sd; continue
            mt = m; break
        tr["delay"], tr["mt"] = delay, mt
    tr.update(n=n, size=size, dur=dur, dts=dts, cto=cto, off=off, sdi=sdi, st=st)
    return tr

def mp4_cut(ftyp, moov, a, b, meta=True):
    """Découpe sans réencodage entre a et b (secondes d'affichage). La coupe commence à l'image clé qui précède a.
    Rend {tete : octets à écrire d'abord (ftyp, moov réécrit, en-tête de mdat), plages : [(début, fin)] des octets du
    fichier source à recopier ensuite, taille, debut et fin réels en secondes de la source}.
    meta False : seules les pistes d'image et de son restent, sans date, appareil, GPS ni piste de données.
    Miroir de mp4Cut dans index.html."""
    top = mp4_kids(moov, 0, len(moov))
    if not top or top[0][0] != b"moov": raise ValueError("fichier sans index (moov)")
    kids = mp4_kids(moov, top[0][2], top[0][3])
    if any(k[0] == b"mvex" for k in kids): raise ValueError("MP4 fragmenté")
    mv = next((k for k in kids if k[0] == b"mvhd"), None)
    if not mv: raise ValueError("fichier sans en-tête de film (mvhd)")
    mts = _u32(moov, mv[2] + (20 if moov[mv[2]] == 1 else 12)) or 1
    tracks = [mp4_track(moov, k) for k in kids if k[0] == b"trak"]
    for tr in tracks:
        tr["shift"] = tr.get("delay", 0.0) / mts - tr.get("mt", 0) / tr["ts"]
    ref = None
    for tr in tracks:
        if tr["hdlr"] == b"vide" and tr["n"] and (ref is None or tr["n"] > ref["n"]): ref = tr
    if ref is None: raise ValueError("aucune image dans ce fichier")
    def pres(tr, j): return (tr["dts"][j] + (tr["cto"][j] if tr["cto"] else 0)) / tr["ts"] + tr["shift"]
    EPS = 0.0005
    # piste d'image : de la dernière image clé affichée au plus tard à a, à la dernière image affichée avant b
    sync = ref.get(b"stss"); i0 = 0; i1 = 0
    for j in range(ref["n"]):
        p = pres(ref, j)
        if p <= a + EPS and (sync is None or j + 1 in sync): i0 = j
        if p < b - EPS: i1 = j + 1
    if i1 <= i0: raise ValueError("aucune image sur cette période")
    P0 = pres(ref, i0)
    ref["j0"], ref["j1"] = i0, i1
    whole = i1 >= ref["n"]
    for tr in tracks:
        if tr is ref or not tr["n"]: continue
        if not meta and tr["hdlr"] not in (b"vide", b"soun"): continue
        sy = tr.get(b"stss"); j0 = None; j1 = 0; k = 0
        for j in range(tr["n"]):
            p = tr["dts"][j] / tr["ts"] + tr["shift"]
            if sy is None or j + 1 in sy: k = j
            if j0 is None and p + tr["dur"][j] / tr["ts"] > P0 + EPS: j0 = k
            if p < b - EPS: j1 = j + 1
        if whole: j1 = tr["n"]
        if j0 is not None and j1 > j0: tr["j0"], tr["j1"] = j0, j1
    kept = [tr for tr in tracks if "j0" in tr]
    drop = len(kept) < len(tracks)
    # morceaux contigus de chaque piste, puis plages d'octets à recopier, dans l'ordre du fichier
    spans = []
    for tr in kept:
        ch = []; off, size, sdi = tr["off"], tr["size"], tr["sdi"]
        for j in range(tr["j0"], tr["j1"]):
            if ch and ch[-1][2] == sdi[j] and ch[-1][3] + ch[-1][4] == off[j]: ch[-1][1] += 1; ch[-1][4] += size[j]
            else: ch.append([j, 1, sdi[j], off[j], size[j]])
        tr["ch"] = ch
        spans.extend((c[3], c[3] + c[4]) for c in ch if c[4] > 0)
    spans.sort()
    rs, re_, base = [], [], []; total = 0
    for s, e in spans:
        if rs and s <= re_[-1]:
            if e > re_[-1]: total += e - re_[-1]; re_[-1] = e
        else: rs.append(s); re_.append(e); base.append(total); total += e - s
    def moved(o):
        lo, hi = 0, len(rs) - 1; i = 0
        while lo <= hi:
            mid = (lo + hi) // 2
            if rs[mid] <= o: i = mid; lo = mid + 1
            else: hi = mid - 1
        return base[i] + min(o, re_[i]) - rs[i] if rs else 0
    # durées et liste de montage de chaque piste : l'image clé de départ s'affiche à zéro, les autres pistes restent calées
    shiftsec = _half(P0)
    for tr in [ref] + [x for x in kept if x is not ref]:
        j0, j1, ts = tr["j0"], tr["j1"], tr["ts"]; D0 = tr["dts"][j0]
        tr["media"] = tr["dts"][j1 - 1] + tr["dur"][j1 - 1] - D0
        end = 0
        for j in range(j0, j1):
            x = tr["dts"][j] - D0 + (tr["cto"][j] if tr["cto"] else 0) + tr["dur"][j]
            if x > end: end = x
        mt = max(0, tr["cto"][j0] if tr["cto"] else 0) if tr is ref else _half((P0 - tr["shift"]) * ts - D0)
        wait = 0
        if mt < 0: wait = _half(-mt / ts * mts); mt = 0
        seg = max(0, _half((end - mt) / ts * mts))
        if tr is not ref: seg = min(seg, max(0, ref["tdur"] - wait))      # une piste ne dure pas plus que l'image
        tr["edit"] = (wait, seg, mt) if (tr["edts"] or wait or mt) else None
        tr["tdur"] = wait + seg
    fin = P0 + (ref["tdur"] / mts)
    mdur = max(tr["tdur"] for tr in kept)
    def stamp(buf, n, dur):
        """Champ version (1 : dates et durée sur 8 octets) : date de création décalée du début de la coupe, ou effacée ; durée."""
        o = bytearray(buf); w = 8 if o[0] == 1 else 4; f = ">Q" if w == 8 else ">I"
        for k in range(2):
            p = 4 + k * w; v = struct.unpack_from(f, o, p)[0]
            v = 0 if not meta else (v + shiftsec) & ((1 << (8 * w)) - 1) if v and k == 0 else v
            struct.pack_into(f, o, p, v)
        struct.pack_into(f, o, 4 + 2 * w + n, min(dur, (1 << (8 * w)) - 1))
        return bytes(o)
    def stbl(tr, c, z, start):
        out = b""; j0, j1 = tr["j0"], tr["j1"]; n = j1 - j0
        for t, a_, c_, z_ in mp4_kids(moov, c, z):
            if t in (b"stsd", b"sgpd", b"cslg"): out += moov[a_:z_]
            elif t == b"stts":
                r = _runs(tr["dur"][j0:j1]); out += _box(t, struct.pack(">II", 0, len(r)) + b"".join(struct.pack(">II", k, v) for k, v in r))
            elif t == b"ctts":
                r = _runs(tr["cto"][j0:j1]); out += _box(t, tr["ctts"] + struct.pack(">I", len(r)) + b"".join(struct.pack(">Ii", k, v) for k, v in r))
            elif t in (b"stss", b"stps"):
                r = [j - j0 + 1 for j in range(j0, j1) if j + 1 in tr[t]]; out += _box(t, struct.pack(">II", 0, len(r)) + struct.pack(">%dI" % len(r), *r))
            elif t == b"stsz":
                out += _box(t, struct.pack(">III", 0, tr["uni"], n) + (b"" if tr["uni"] else struct.pack(">%dI" % n, *tr["size"][j0:j1])))
            elif t == b"stsc":
                r = []
                for k, ch in enumerate(tr["ch"]):
                    if not r or r[-1][1] != ch[1] or r[-1][2] != ch[2]: r.append((k + 1, ch[1], ch[2]))
                out += _box(t, struct.pack(">II", 0, len(r)) + b"".join(struct.pack(">III", *x) for x in r))
            elif t in (b"stco", b"co64"):
                r = [start + moved(ch[3]) for ch in tr["ch"]]; out += _box(b"co64", struct.pack(">II", 0, len(r)) + struct.pack(">%dQ" % len(r), *r))
            elif t == b"sdtp" and z_ - c_ >= 4 + tr["n"]:
                out += _box(t, moov[c_:c_ + 4] + moov[c_ + 4 + j0:c_ + 4 + j1])
            elif t == b"sbgp":
                h = 12 if moov[c_] == 1 else 8; r = []; pos = 0
                for i in range(_u32(moov, c_ + h)):
                    k, g = struct.unpack_from(">II", moov, c_ + h + 4 + i * 8)
                    lo, hi = max(pos, j0), min(pos + k, j1); pos += k
                    if hi > lo: r.append((hi - lo, g))
                out += _box(t, moov[c_:c_ + h] + struct.pack(">I", len(r)) + b"".join(struct.pack(">II", *x) for x in r))
        return out
    def nest(tr, c, z, path, start):
        """Réécrit le contenu d'une boîte de la piste ; path : mdia, minf."""
        out = b""
        for t, a_, c_, z_ in mp4_kids(moov, c, z):
            if path == b"mdia" and t == b"mdhd": out += _box(t, stamp(moov[c_:z_], 4, tr["media"]))
            elif path == b"mdia" and t == b"minf": out += _box(t, nest(tr, c_, z_, t, start))
            elif path == b"minf" and t == b"stbl": out += _box(t, stbl(tr, c_, z_, start))
            else: out += moov[a_:z_]
        return out
    def edts(tr):
        if not tr["edit"]: return b""
        wait, seg, mt = tr["edit"]; ent = ([(wait, -1)] if wait else []) + [(seg, mt)]
        v1 = any(x[0] > 0xFFFFFFFF or x[1] > 0x7FFFFFFF for x in ent)
        body = struct.pack(">II", (1 << 24) if v1 else 0, len(ent)) + b"".join(struct.pack(">QqI" if v1 else ">IiI", x[0], x[1], 0x10000) for x in ent)
        return _box(b"edts", _box(b"elst", body))
    def trak(tr, start):
        out = b""; done = False
        for t, a_, c_, z_ in mp4_kids(moov, tr["box"][2], tr["box"][3]):
            if t == b"tkhd":
                out += _box(t, stamp(moov[c_:z_], 8, tr["tdur"]))
                if not tr["edts"]: out += edts(tr)
            elif t == b"edts":
                if not done: out += edts(tr); done = True
            elif t == b"mdia": out += _box(t, nest(tr, c_, z_, t, start))
            elif t == b"tref" and (drop or not meta): pass
            elif t in (b"udta", b"meta", b"uuid") and not meta: pass
            else: out += moov[a_:z_]
        return out
    def build(start):
        out = b""
        for k in kids:
            t, a_, c_, z_ = k
            if t == b"mvhd": out += _box(t, stamp(moov[c_:z_], 4, mdur))
            elif t == b"trak":
                tr = next(x for x in tracks if x["box"] == k)
                if "j0" in tr: out += _box(t, trak(tr, start))
            elif t in (b"udta", b"meta", b"uuid") and not meta: pass
            else: out += moov[a_:z_]
        return _box(b"moov", out)
    start = len(ftyp) + len(build(0)) + 16
    tete = ftyp + build(start) + struct.pack(">I4sQ", 1, b"mdat", 16 + total)
    return {"tete": tete, "plages": list(zip(rs, re_)), "taille": len(tete) + total, "debut": P0, "fin": fin, "pistes": len(kept)}

SRT_T = re.compile(r"([0-9]+):([0-9][0-9]):([0-9][0-9])[,.]([0-9][0-9][0-9])[ \t]*-->[ \t]*([0-9]+):([0-9][0-9]):([0-9][0-9])[,.]([0-9][0-9][0-9])")

def srt_cut(txt, a, b):
    """Sous-titres (télémétrie DJI .SRT) de la période a à b, en secondes : blocs gardés, renumérotés, temps ramenés au
    début de la coupe ; le texte de chaque bloc est gardé tel quel. Miroir de srtCut dans index.html."""
    a_ms, b_ms = _half(a * 1000), _half(b * 1000)
    def st(x): return "%02d:%02d:%02d,%03d" % (x // 3600000, x % 3600000 // 60000, x % 60000 // 1000, x % 1000)
    out = []; n = 0
    txt = txt.replace("\r\n", "\n").replace("\r", "\n")
    if txt.startswith("﻿"): txt = txt[1:]
    for bloc in re.split(r"\n[ \t]*\n", txt):
        lines = bloc.strip("\n").split("\n")
        k = 0 if "-->" in lines[0] else 1 if len(lines) > 1 and "-->" in lines[1] else -1
        m = SRT_T.search(lines[k]) if k >= 0 else None
        if not m: continue
        g = [int(x) for x in m.groups()]
        s = ((g[0] * 60 + g[1]) * 60 + g[2]) * 1000 + g[3]; e = ((g[4] * 60 + g[5]) * 60 + g[6]) * 1000 + g[7]
        if e <= a_ms or s >= b_ms: continue
        n += 1
        out.append("%d\n%s --> %s\n%s\n\n" % (n, st(max(0, s - a_ms)), st(min(e, b_ms) - a_ms), "\n".join(lines[k + 1:])))
    return "".join(out)

DJI_NOM = re.compile(r"^(.*?DJI_)([0-9]{4})([0-9]{2})([0-9]{2})([0-9]{2})([0-9]{2})([0-9]{2})(_[0-9]{3,4}_[A-Za-z].*)$", re.S)

def cut_name(name, debut):
    """Nom d'un rush découpé à partir de debut secondes. Nom DJI : l'heure du nom avance d'autant, pour que le fichier
    reste calé sur l'heure réelle quand il est rouvert ; autre nom : suffixe _extrait_HHMMSS (place dans le fichier
    d'origine). Miroir de cutName dans index.html."""
    sec = max(0, _half(debut)); m = DJI_NOM.match(name)
    if m:
        try: t = datetime(*[int(x) for x in m.groups()[1:7]]) + timedelta(seconds=sec)
        except (ValueError, OverflowError): t = None
        if t: return m.group(1) + t.strftime("%Y%m%d%H%M%S") + m.group(8)
    if not sec: return name
    i = name.rfind("."); stem, ext = (name[:i], name[i:]) if i > 0 else (name, "")
    return "%s_extrait_%02d%02d%02d%s" % (stem, sec // 3600, sec % 3600 // 60, sec % 60, ext)

def cut_plan(d, pl):
    """Découpe demandée par l'appli, fichier par fichier : nom de sortie, période réelle, taille exacte, télémétrie .SRT
    du même nom s'il y en a une. Un fichier que l'on ne sait pas découper porte « erreur » et n'arrête pas les autres."""
    meta = pl.get("meta", True) is not False
    side = {x.name.lower(): x for x in d.iterdir() if x.is_file() and x.suffix.lower() == ".srt"}
    out = []
    for it in pl.get("fichiers") or []:
        name = clean(str(it.get("fichier") or "")); f = d / name
        if not f.is_file() or f.parent != d or not is_source(name): raise ValueError("rush introuvable : " + name)
        a, b = float(it.get("debut") or 0), float(it.get("fin") or 0)
        e = {"fichier": name}
        try:
            c = mp4_cut(*mp4_head(f), a, b, meta)
        except ValueError as x: e["erreur"] = str(x)
        except (struct.error, IndexError, OverflowError, MemoryError): e["erreur"] = "index du fichier illisible"
        else:
            e.update(sortie=cut_name(name, c["debut"]), debut=round(c["debut"], 3), fin=round(c["fin"], 3), taille=c["taille"], _cut=c, _src=f)
            s = side.get(Path(name).stem.lower() + ".srt")
            if s:
                txt = srt_cut(s.read_bytes().decode("utf-8", errors="replace"), c["debut"], c["fin"]).encode("utf-8")
                e["srt"] = {"sortie": e["sortie"][:len(e["sortie"]) - len(Path(e["sortie"]).suffix)] + s.suffix, "taille": len(txt), "_txt": txt}
        out.append(e)
    return out

def cut_public(plan):
    """Plan de découpe sans ses données internes, pour la réponse à l'appli."""
    return [{k: ({k2: v2 for k2, v2 in v.items() if not k2.startswith("_")} if isinstance(v, dict) else v)
             for k, v in e.items() if not k.startswith("_")} for e in plan]

def cut_folder(pl):
    """Nom du sous-dossier qui reçoit les rushs découpés (donné par l'appli, nettoyé)."""
    name = re.sub(r'[\\/:*?"<>|]', "_", clean(pl.get("nom") or "ESAM_Rushs")).strip(" .")
    if not name.startswith("ESAM_Rushs"): name = "ESAM_Rushs_" + name
    return name[:120]

def do_decoupe(job):
    """Calcul « decoupe » : rushs bruts de la période, recopiés sans réencodage dans un sous-dossier de l'intervention,
    avec leur télémétrie .SRT si elle est demandée."""
    d = folder(job["dossier"]); pl = job["_payload"]
    job["libelle"] = "Lecture des rushs"
    plan = [e for e in cut_plan(d, pl) if "_cut" in e]
    if not plan: raise ValueError("aucun rush à découper sur cette période")
    srt = pl.get("srt", True) is not False
    total = sum(e["taille"] + (e["srt"]["taille"] if srt and e.get("srt") else 0) for e in plan)
    free = shutil.disk_usage(d).free
    if free < total + (64 << 20):
        raise RuntimeError("Espace disque insuffisant dans le dossier de l'intervention : %.1f Go libres, %.1f Go nécessaires" % (free / 2**30, total / 2**30))
    sub = cut_folder(pl); dest = d / sub; dest.mkdir(exist_ok=True)
    log("Découpe %s : %d fichiers, %.2f Go, métadonnées : %s" % (sub, len(plan), total / 2**30, "gardées" if pl.get("meta", True) is not False else "retirées"))
    done = [0]; files = []
    for k, e in enumerate(plan):
        job["libelle"] = "Rush %d sur %d : %s" % (k + 1, len(plan), e["sortie"])
        part = dest / (e["sortie"] + ".partiel")
        try:
            with open(e["_src"], "rb") as fi, open(part, "wb") as fo:
                fo.write(e["_cut"]["tete"]); done[0] += len(e["_cut"]["tete"])
                for s, z in e["_cut"]["plages"]:
                    fi.seek(s); left = z - s
                    while left > 0:
                        if job.get("cancel"): raise Cancelled()
                        buf = fi.read(min(8 << 20, left))
                        if not buf: raise RuntimeError("lecture incomplète de " + e["fichier"])
                        fo.write(buf); left -= len(buf); done[0] += len(buf)
                        job["avance"] = 0.99 * done[0] / max(1, total)
            if part.stat().st_size != e["taille"]: raise RuntimeError("copie incomplète de " + e["fichier"])
            os.replace(part, dest / e["sortie"])
        except BaseException:
            try: part.unlink()
            except OSError: pass
            raise
        files.append({"nom": e["sortie"], "taille": e["taille"]})
        if srt and e.get("srt"):
            (dest / e["srt"]["sortie"]).write_bytes(e["srt"]["_txt"]); done[0] += e["srt"]["taille"]
            files.append({"nom": e["srt"]["sortie"], "taille": e["srt"]["taille"]})
    job["resultat"] = {"decoupe": True, "sous_dossier": sub, "fichiers": files, "taille": total,
                       "meta": pl.get("meta", True) is not False}
    job["libelle"] = "Rushs découpés : %d fichiers" % len(files)

# ---------------------------------------------------------------- veille Windows
def keep_awake(on):
    """Empêche (ou autorise à nouveau) la mise en veille de Windows pendant un calcul."""
    if not WIN: return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))

def user_idle_seconds():
    """Secondes écoulées depuis la dernière action clavier ou souris sur le PC (Windows)."""
    if not WIN: return 1e9
    import ctypes
    class LII(ctypes.Structure): _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    lii = LII(); lii.cbSize = ctypes.sizeof(LII)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii))
    return (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000.0

def idle_watch():
    """Fil qui met le PC en veille ou l'arrête après `veille_apres_minutes` sans calcul, sans appli et sans utilisateur."""
    while True:
        time.sleep(30)
        if IDLE_MODE == "aucun" or not WIN: continue
        with JLOCK: busy = bool(QUEUE) or any(j["etat"] == "en_cours" for j in JOBS)
        idle = min(time.time() - LAST_ACTIVITY[0], user_idle_seconds())
        if busy or idle < IDLE_MIN * 60: continue
        log("Inactif depuis %d min : %s" % (IDLE_MIN, IDLE_MODE))
        LAST_ACTIVITY[0] = time.time()
        if IDLE_MODE == "arret":
            subprocess.run(["shutdown", "/s", "/t", "60", "/c", "Dérushage ESAM : arrêt après inactivité"], creationflags=NOWIN)
        else:
            subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Add-Type -Assembly System.Windows.Forms; [System.Windows.Forms.Application]::SetSuspendState('Suspend',$false,$false)"],
                           creationflags=NOWIN)

# ---------------------------------------------------------------- HTTP
class H(BaseHTTPRequestHandler):
    server_version = "ESAMDerushage/" + VERSION
    def log_message(self, *a): pass

    def send_json(self, obj, code=200):
        """Réponse JSON (UTF-8, non mise en cache)."""
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store"); self.end_headers()
        self.wfile.write(b)

    def body(self):
        """Corps JSON de la requête, ou {} s'il est vide."""
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

    def do_GET(self):
        """Routes de lecture : page, état du serveur, interventions, manifeste, images, état de dérushage, fichiers des rushs, vendor."""
        LAST_ACTIVITY[0] = time.time()
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        try:
            if u.path in ("/", "/index.html"): return self.send_file(HERE / "index.html")
            if u.path.startswith("/vendor/"):
                name = u.path[len("/vendor/"):]
                if not re.fullmatch(r"[A-Za-z0-9._-]+", name): return self.send_error(400)
                return self.send_file(HERE / "vendor" / name)
            if u.path == "/api/status":
                with JLOCK: jobs = [public(j) for j in JOBS]
                return self.send_json({"ok": True, "version": VERSION, "racine": str(ROOT), "racine_ok": ROOT.is_dir(), "gpu": ENC.get("gpu"),
                                       "travaux": jobs, "veille": {"mode": IDLE_MODE, "minutes": IDLE_MIN}})
            if u.path == "/api/interventions": return self.send_json({"interventions": list_interventions()})
            if u.path == "/api/manifest": return self.send_json(manifest(folder(q.get("d")), q.get("src")))
            if u.path == "/api/image": return self.send_file(photo_copy(folder(q.get("d")), q.get("f"), q.get("taille")))
            if u.path == "/api/etat":
                raw, rev = etat_lu(folder(q.get("d")), q.get("src"))
                return self.send_json(dict(json.loads(raw.decode("utf-8")) if raw else {}, rev=rev))
            if u.path.startswith("/files/"):
                parts = [urllib.parse.unquote(x) for x in u.path[len("/files/"):].split("/")]
                if any(x in ("", ".", "..") for x in parts): return self.send_error(400)
                p = (ROOT.joinpath(*parts)).resolve()
                if ROOT.resolve() not in p.parents: return self.send_error(403)
                return self.send_file(p)
            self.send_error(404)
        except ValueError as e: self.send_json({"erreur": str(e)}, 400)
        except (BrokenPipeError, ConnectionResetError): pass

    def do_POST(self):
        """Routes d'écriture : musique (fichier brut), lancement et annulation des calculs, état de dérushage, présence, fiche, photo."""
        u = urllib.parse.urlparse(self.path)
        if u.path != "/api/presence": LAST_ACTIVITY[0] = time.time()      # un onglet laissé ouvert n'empêche pas la veille du PC
        try:
            if u.path == "/api/musique":      # fichier brut, pas du JSON
                q = dict(urllib.parse.parse_qsl(u.query))
                d = folder(q.get("d")); n = int(self.headers.get("Content-Length") or 0)
                ext = Path(clean(q.get("nom") or "")).suffix.lower()
                if ext not in MUSIC_EXT: raise ValueError("format de musique non pris en charge (mp3, m4a, aac, wav, ogg, flac)")
                if n <= 0 or n > 60 * 1048576: raise ValueError("fichier vide ou trop lourd (60 Mo maximum)")
                w = d / WORK_DIR; w.mkdir(exist_ok=True)
                tmp = w / "musique.tmp"
                with open(tmp, "wb") as f:
                    left = n
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk: break
                        f.write(chunk); left -= len(chunk)
                if left > 0: tmp.unlink(); raise ValueError("envoi incomplet")
                for old in w.glob("musique.*"):
                    if old.name != "musique.tmp": old.unlink()
                os.replace(tmp, w / ("musique" + ext))
                return self.send_json({"ok": True, "fichier": "musique" + ext})
            b = self.body()
            if u.path == "/api/proxies":
                d = folder(b.get("d")); src = "compil" if b.get("src") == "compil" else "rushs"
                with JLOCK:
                    j = next((x for x in JOBS if x["dossier"] == d.name and x["type"] == "proxies" and x.get("source", "rushs") == src
                              and x["etat"] in ("attente", "en_cours")), None)
                return self.send_json(public(j or new_job("proxies", d, {"src": src})))
            if u.path == "/api/video": return self.send_json(public(new_job("video", folder(b.get("d")), b)))
            if u.path == "/api/reel": return self.send_json(public(new_job("reel", folder(b.get("d")), b)))
            if u.path == "/api/decoupe":      # essai : tailles exactes sans rien écrire ; sinon le calcul est lancé
                d = folder(b.get("d"))
                if b.get("essai"):
                    return self.send_json({"fichiers": cut_public(cut_plan(d, b)), "sous_dossier": cut_folder(b), "libre": shutil.disk_usage(d).free})
                return self.send_json(public(new_job("decoupe", d, b)))
            if u.path == "/api/annuler":
                with JLOCK: j = next((x for x in JOBS if x["id"] == b.get("id")), None)
                if j:
                    j["cancel"] = True
                    if j["etat"] == "attente":
                        with JLOCK:
                            if j in QUEUE: QUEUE.remove(j)
                        j["etat"] = "annule"
                return self.send_json({"ok": bool(j)})
            if u.path == "/api/etat":
                return self.send_json({"ok": True, "rev": etat_ecrit(folder(b.get("d")), b)})
            if u.path == "/api/presence": return self.send_json(presence(folder(b.get("d")), b))
            if u.path == "/api/fiche":
                d = folder(b.get("d"))
                name = re.sub(r'[\\/:*?"<>|]', "_", clean(b.get("nom") or "ESAM_Derushage.md"))
                if not name.lower().endswith(".md"): raise ValueError("nom de fichier Markdown attendu")
                if name.startswith("ESAM_Derushage_"):    # la liste des plans (ESAM_Plans_...) passe aussi par ici
                    etat_verifie(d, b, *etat_lu(d))       # une page dépassée ne remplace pas non plus la fiche
                    for old in d.glob("ESAM_Derushage_*.md"):
                        if old.name != name: old.unlink()     # une seule fiche vivante par intervention
                (d / name).write_text(clean(b.get("md", "")), encoding="utf-8")
                return self.send_json({"ok": True, "fichier": name})
            if u.path == "/api/photo":
                out = photo(folder(b.get("d")), b.get("fichier"), float(b.get("t", 0)))
                return self.send_json({"ok": True, "fichier": "Photos/" + out.name})
            self.send_error(404)
        except Conflit as e: self.send_json({"erreur": str(e), "conflit": True}, 409)
        except ValueError as e: self.send_json({"erreur": str(e)}, 400)
        except Exception as e:
            log("ERREUR", u.path, traceback.format_exc()); self.send_json({"erreur": clean(str(e))[:300]}, 500)

    def send_file(self, p):
        """Envoie un fichier avec son type MIME, les requêtes Range (lecture vidéo) et un cache d'une heure sauf pour la page."""
        if not p.is_file(): return self.send_error(404)
        size = p.stat().st_size
        ctype = {".html": "text/html; charset=utf-8", ".mp4": "video/mp4", ".jpg": "image/jpeg", ".json": "application/json",
                 ".md": "text/markdown; charset=utf-8", ".png": "image/png", ".js": "text/javascript; charset=utf-8", ".woff2": "font/woff2",
                 ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav", ".ogg": "audio/ogg", ".flac": "audio/flac"}.get(p.suffix.lower(), "application/octet-stream")
        rng = self.headers.get("Range"); a, z = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m:
            if m.group(1): a = int(m.group(1)); z = int(m.group(2)) if m.group(2) else size - 1
            else: a = max(0, size - int(m.group(2)))
            z = min(z, size - 1)
            if a > z: self.send_response(416); self.send_header("Content-Range", "bytes */%d" % size); self.end_headers(); return
            self.send_response(206); self.send_header("Content-Range", "bytes %d-%d/%d" % (a, z, size))
        else: self.send_response(200)
        self.send_header("Content-Type", ctype); self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(z - a + 1))
        self.send_header("Cache-Control", "no-store" if p.suffix == ".html" else "private, max-age=3600")
        self.end_headers()
        with open(p, "rb") as f:
            f.seek(a); left = z - a + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk: break
                self.wfile.write(chunk); left -= len(chunk)

def main():
    """Démarre le serveur : encodeurs, historique des calculs, fil de calcul, fil de veille, HTTP."""
    if not shutil.which("ffmpeg"): log("ATTENTION : ffmpeg introuvable dans le PATH")
    if not ROOT.is_dir(): log("ATTENTION : dossier des rushs introuvable :", ROOT)
    detect_encoders()
    detect_filter_file()
    load_jobs()
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=idle_watch, daemon=True).start()
    srv = ThreadingHTTPServer((HOST, PORT), H)
    log("Dérushage ESAM v" + VERSION + " prêt sur http://%s:%d  (rushs : %s)" % (HOST, PORT, ROOT))
    srv.serve_forever()

if __name__ == "__main__":
    main()
