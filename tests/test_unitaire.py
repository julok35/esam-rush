"""Tests unitaires des calculs de l'appli, par ses crochets window.ESAM_TEST : lissage des points, cadre au format, couleurs,
coupe des stories, reprise d'une fiche, découpe sans réencodage, chapitres et index placés en tête d'une vidéo.

Usage : python tests/test_unitaire.py      (quelques secondes)
Prérequis : ffmpeg, playwright (pip install playwright ; playwright install chromium).
"""
import base64, io, json, subprocess, tempfile, zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from outils import RACINE, boites, fausses_adresses, sonde

TMP = Path(tempfile.mkdtemp(prefix="esam_unit_"))

def lisse(ks, t, f):
    """Valeur entre les points : départ et arrivée adoucis, en ligne droite après un point « l » (suivi automatique)."""
    if t <= ks[0]["t"]: return ks[0][f]
    for a, b in zip(ks, ks[1:]):
        if t < b["t"]:
            s = (t - a["t"]) / (b["t"] - a["t"]); s = s if a.get("l") else s * s * (3 - 2 * s)
            return a[f] + (b[f] - a[f]) * s
    return ks[-1][f]

def test_lissage(pg):
    keys = [{"t": 0.5, "x": 0.2, "y": 0.8}, {"t": 1.2, "x": 0.35, "y": 0.8, "l": 1}, {"t": 3.0, "x": 0.9, "y": 0.1}, {"t": 3.2, "x": 0.85, "y": 0.4, "l": 1}, {"t": 4.0, "x": 0.1, "y": 0.5, "l": 1}]
    for f in ("x", "y"):
        for t in (-1, 0, 0.5, 0.7, 1.19, 1.2, 1.5, 1.65, 2.0, 2.9, 3.1, 3.2, 3.35, 3.9, 4, 8):
            js = pg.evaluate("([k, t, f]) => ESAM_TEST.keyAt(k, t, f)", [keys, t, f]); assert abs(js - lisse(keys, t, f)) < 1e-6, (f, t, js, lisse(keys, t, f))

# (format, image, zoom, cadre, course horizontale, course verticale) ; zoom 1 : le plus grand cadre au format dans l'image ;
# zoom 0 : image entière, cadre plus grand que l'image, donc course négative
CADRES = [("reel", (1920, 1080), 1, (608, 1080), 1312, 0), ("reel", (1080, 1920), 1, (1080, 1920), 0, 0), ("reel", (1000, 1000), 1, (562, 1000), 438, 0),
          ("li", (1920, 1080), 1, (864, 1080), 1056, 0), ("carre", (1920, 1080), 1, (1080, 1080), 840, 0), ("li", (1080, 1920), 1, (1080, 1350), 0, 570),
          ("li", (1080, 1920), 2, (540, 676), 540, 1244), ("li", (1080, 1920), 9, (270, 338), 810, 1582),      # zoom 4 au plus
          ("reel", (1920, 1080), 0, (1920, 3414), 0, -2334), ("carre", (1080, 1920), 0, (1920, 1920), -840, 0)]

def test_cadre(pg):
    for fmt, (w, h), z, (cw, ch), cx, cy in CADRES:
        for x, y in ((0, 0), (0.5, 0.5), (0.3, 0.9), (1, 1)):
            c = pg.evaluate("([f, w, h, x, y, z]) => ESAM_TEST.crop(f, w, h, x, y, z)", [fmt, w, h, x, y, z])
            for k, v in (("cw", cw), ("ch", ch), ("free", cx), ("freeY", cy), ("sx", cx * x), ("sy", cy * y)): assert abs(c[k] - v) <= 2, (fmt, w, h, z, x, y, k, c[k], v)

COULEURS = [{}, {"lum": 20}, {"con": -40}, {"sat": 60}, {"sat": -100}, {"temp": 50}, {"temp": -70},
            {"lum": 20, "con": -15, "sat": 10, "temp": 5}, {"lum": -35, "con": 80, "sat": -30, "temp": -100},
            {"lum": 100, "con": 100, "sat": 100, "temp": 100}, {"lum": "12.5", "con": None, "sat": 300}]
PIXELS = [[0, 0, 0], [255, 255, 255], [128, 128, 128], [30, 30, 30], [220, 220, 220], [200, 40, 30], [20, 160, 60],
          [40, 70, 210], [250, 240, 30], [90, 120, 140], [180, 150, 120], [10, 200, 250], [64, 64, 200], [127, 128, 129]]

def ref_pix(p, q):
    """Modèle des couleurs écrit à part (fxColPix dans index.html) : un pixel de 0 à 255."""
    cl = lambda x: min(1.0, max(0.0, x))
    r, g, b = (cl((cl(cl(v / 255 * gn) * p["b"]) - 0.5) * p["c"] + 0.5) for v, gn in zip(q, (p["gr"], p["gg"], p["gb"])))
    s = p["s"]
    r, g, b = (cl((0.213 + 0.787 * s) * r + (0.715 - 0.715 * s) * g + (0.072 - 0.072 * s) * b),
               cl((0.213 - 0.213 * s) * r + (0.715 + 0.285 * s) * g + (0.072 - 0.072 * s) * b),
               cl((0.213 - 0.213 * s) * r + (0.715 - 0.715 * s) * g + (0.072 + 0.928 * s) * b))
    return [round(r * 255), round(g * 255), round(b * 255)]

def test_couleurs(pg):
    """Le canevas (ctx.filter, et le calcul pixel par pixel des navigateurs sans ctx.filter) suit le modèle."""
    assert pg.evaluate("c => ESAM_TEST.colParams(c)", {"lum": 20, "con": -15, "sat": 10, "temp": 5}) == {"b": 1.1, "c": 0.925, "s": 1.1, "gr": 1, "gg": 0.997, "gb": 0.99}
    for c in COULEURS:
        p = pg.evaluate("c => ESAM_TEST.colParams(c)", c)
        for pix in (False, True):
            for q, o in zip(PIXELS, pg.evaluate("([c, px, pix]) => ESAM_TEST.colCanvas(c, px, pix)", [c, PIXELS, pix])):
                assert max(abs(a - b) for a, b in zip(o, ref_pix(p, q))) <= 3 and o[3] == 255, (c, pix, q, o, ref_pix(p, q))
    # seule l'image source change : une bande (ici les 3 premiers pixels) reste telle quelle et opaque
    for pix in (False, True):
        cv = pg.evaluate("([c, px, pix]) => ESAM_TEST.colCanvas(c, px, pix, 3)", [COULEURS[-2], PIXELS, pix])
        assert cv[:3] == [q + [255] for q in PIXELS[:3]] and all(o[3] == 255 for o in cv) and cv[5][:3] != PIXELS[5], (pix, cv)

def test_story_cuts(pg):
    """Coupe à la limite de passage la plus tardive sous 60 s ; sans limite utile, à 58 s."""
    for durs, fin, attendu in (([20, 20, 10], 0, [0, 50]), ([30, 25, 15, 30], 0, [0, 55, 100]), ([5, 125], 0, [0, 58, 116, 130]),
                               ([12, 25, 7], 3, [0, 47]), ([8] * 9, 3, [0, 56, 75]), ([59, 2, 2, 2], 3, [0, 59, 68])):
        js = pg.evaluate("([durs, fin]) => ESAM_TEST.storyCuts(durs, fin)", [durs, fin]); assert [round(x, 3) for x in js] == attendu, (durs, fin, js)

def test_fiche_ancienne_avec_retex(pg):
    """Une fiche ancienne (section Chronologie RETEX, thèmes sous « Ce qu'on voit ») se reprend toujours."""
    data = {"app": "esam-derushage", "v": 1, "base": 1789223405, "real": True, "meta": {"intervention": "Test", "version": 0.3, "log": []},
            "offsets": {}, "markers": [{"id": "a1", "at": 1789223410, "to": 1789223420, "preset": "Décollage", "title": "Décollage",
                                        "themes": ["Recherche"], "interest": 2, "sens": ["Aucune"], "note": "", "comment": "", "cam": "W"}]}
    fiche = ("# Dérushage drone - Test\n\n### 1. 14:30:10 - Décollage #1\n\n- Ce qu'on voit : Recherche\n\n"
             "## Chronologie RETEX\n\n| Indicateur | Valeur |\n|---|---|\n| Nombre de vols | 1 |\n\n"
             "<!-- derushage-data " + json.dumps(data, ensure_ascii=False) + " -->")
    assert pg.evaluate("t => ESAM_TEST.fiche(t)", fiche) == 1

def rush_essai(nom="DJI_20260912143005_0001_W.MP4", sec=20):
    """Petit rush H.264 + son, images B, une image clé toutes les 2 s, titre et date : de quoi exercer la découpe."""
    f = TMP / nom
    if not f.exists():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=%d" % sec,
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=%d" % sec, "-c:v", "libx264", "-preset", "ultrafast", "-bf", "2",
                        "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
                        "-metadata", "title=Essai ESAM", "-metadata", "creation_time=2026-09-12T12:30:05Z", str(f)], check=True)
    return f

SRT_ESSAI = "".join("%d\n00:00:%02d,000 --> 00:00:%02d,000\n<font size=\"28\">FrameCnt: %d</font>\n[latitude: 45.1] [longitude: 5.9]\n\n" % (i + 1, i, i + 1, i * 30 + 1)
                    for i in range(20))

def test_decoupe(pg):
    """mp4Cut : paquets recopiés tels quels à partir de l'image clé qui précède, durée, métadonnées gardées ou retirées."""
    src = rush_essai(); b64 = base64.b64encode(src.read_bytes()).decode()
    pq = lambda f, st: sonde(f, "-select_streams", st, "-show_entries", "packet=pts_time,flags,data_hash", "-show_data_hash", "md5")["packets"]
    couper = lambda x, a, b, meta: pg.evaluate("([x, a, b, m]) => ESAM_TEST.cut.mp4(x, a, b, m)", [x, a, b, meta])
    for a, b, deb in ((7.3, 12.9, 6.0), (0, 5, 0.0), (15.2, 99, 14.0), (3.0, 3.5, 2.0), (5.999, 6.001, 4.0)):
        for meta in (True, False):
            c = couper(b64, a, b, meta); data = base64.b64decode(c["b64"]); out = TMP / "coupe.mp4"; out.write_bytes(data)
            assert len(data) == c["taille"], "taille annoncée différente de la taille écrite"
            assert abs(c["debut"] - deb) < 0.001 and abs(c["fin"] - min(b, 20)) < 0.05 and c["pistes"] == 2, c["debut"]
            err = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "null", "-"], capture_output=True, text=True).stderr
            assert not err, err
            info = sonde(out)["format"]; tags = info.get("tags", {}); assert abs(float(info["duration"]) - (c["fin"] - c["debut"])) < 0.1, info["duration"]
            assert (tags.get("title") == "Essai ESAM") == meta and ("creation_time" in tags) == meta, tags
            if meta: assert tags["creation_time"].startswith("2026-09-12T12:30:%02d" % (5 + deb)), tags      # la date du fichier avance du début de la coupe
            for st in ("v:0", "a:0"):
                ps, pc = pq(src, st), pq(out, st); hs = [x["data_hash"] for x in ps]; i = hs.index(pc[0]["data_hash"])
                assert hs[i:i + len(pc)] == [x["data_hash"] for x in pc], "paquets différents de la source"
                if st == "v:0": assert "K" in pc[0]["flags"] and abs(float(ps[i]["pts_time"]) - deb) < 0.001 and abs(float(pc[0]["pts_time"])) < 0.001
    # un MP4 fragmenté (enregistrement d'écran, flux) n'a pas d'index complet : refusé avec un message clair
    frag = TMP / "frag.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-t", "4", "-c", "copy", "-movflags", "frag_keyframe+empty_moov", str(frag)], check=True)
    try: couper(base64.b64encode(frag.read_bytes()).decode(), 1, 2, True)
    except Exception as e: assert "fragment" in str(e), e
    else: raise AssertionError("MP4 fragmenté accepté")

def test_decoupe_adresses_fausses(pg):
    """Images déclarées à l'octet 0 (index abîmé de rushs DJI) : la découpe rend les vraies images, avec un index juste."""
    ok, src, out = TMP / "muet.mp4", TMP / "adresses.mp4", TMP / "coupe_adresses.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(rush_essai()), "-an", "-bf", "0", "-g", "60", "-c:v", "libx264", str(ok)], check=True)
    fausses_adresses(ok, src, {200, 230, 231, 240})
    c = pg.evaluate("([x, a, b, m]) => ESAM_TEST.cut.mp4(x, a, b, m)", [base64.b64encode(src.read_bytes()).decode(), 6, 10, True]); out.write_bytes(base64.b64decode(c["b64"]))
    h = lambda f: [x["data_hash"] for x in sonde(f, "-show_entries", "packet=data_hash", "-show_data_hash", "md5")["packets"]]
    assert h(src) != h(ok) and h(out) == h(ok)[180:300], "paquets différents de la source"

def test_decoupe_noms_et_telemetrie(pg):
    for nom, deb, attendu in (("DJI_20260912143005_0001_W.MP4", 20.4, "DJI_20260912143025_0001_W.MP4"), ("DJI_20260912235950_0012_T.MP4", 15, "DJI_20260913000005_0012_T.MP4"),
                              ("DJI_20260912143005_0001_Z.SRT", 0, "DJI_20260912143005_0001_Z.SRT"), ("PXL_20260912_143040.mp4", 0, "PXL_20260912_143040.mp4"),
                              ("PXL_20260912_143040.mp4", 3725.6, "PXL_20260912_143040_extrait_010206.mp4"), ("sans_extension", 7.5, "sans_extension_extrait_000008"),
                              ("DJI_20269912143005_0001_W.MP4", 5, "DJI_20269912143005_0001_W_extrait_000005.MP4"),        # dates impossibles : suffixe
                              ("DJI_20260229120000_0001_S.MP4", 1, "DJI_20260229120000_0001_S_extrait_000001.MP4")):
        js = pg.evaluate("([n, d]) => ESAM_TEST.cut.name(n, d)", [nom, deb]); assert js == attendu, (nom, deb, js)
    couper = lambda t, a, b: pg.evaluate("([t, a, b]) => ESAM_TEST.cut.srt(t, a, b)", [t, a, b])
    out = couper(SRT_ESSAI, 6.0, 12.9).strip().split("\n\n")
    assert len(out) == 7 and out[0].startswith("1\n00:00:00,000 --> 00:00:01,000\n") and "FrameCnt: 181<" in out[0], out[0]
    assert out[-1].startswith("7\n00:00:06,000 --> 00:00:06,900\n") and "[latitude: 45.1]" in out[-1], out[-1]
    assert couper("\ufeff" + SRT_ESSAI.replace("\n", "\r\n"), 6.0, 12.9) == couper(SRT_ESSAI, 6.0, 12.9)
    assert couper(SRT_ESSAI, 30, 40) == "" and couper("n'importe quoi", 0, 9) == ""

def test_archive_zip(pg):
    """zipBlob : archive lue par un autre outil (sommes de contrôle, noms accentués, fichier vide), en Zip ordinaire et en Zip64."""
    xs = [["D/Écran/a.txt", "é" * 5001], ["D/vide.txt", ""], ["D/b.txt", "0123456789" * 7 + "abc"], ["D/c.txt", "fin"]]
    for seuil in (None, 9000, 50, 1):
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(pg.evaluate("([x, m]) => ESAM_TEST.cut.zip(x, m)", [xs, seuil]))))
        assert z.testzip() is None and [[n, z.read(n).decode()] for n in z.namelist()] == xs, (seuil, z.namelist())

def test_chapitres_et_index(pg):
    """mp4Fin : index avant les images, titre et chapitres lus par ffprobe, images et son inchangés ; un fichier illisible est rendu tel quel."""
    fin = lambda data, titre, chaps: base64.b64decode(pg.evaluate("([x, t, c]) => ESAM_TEST.fin(x, t, c)", [base64.b64encode(data).decode(), titre, chaps]))
    src = rush_essai(); hs = lambda f, st: [x["data_hash"] for x in sonde(f, "-select_streams", st, "-show_entries", "packet=data_hash", "-show_data_hash", "md5")["packets"]]
    sans = TMP / "sans.mp4"; subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-map_metadata", "-1", "-c", "copy", str(sans)], check=True)
    assert boites(sans).index("mdat") < boites(sans).index("moov")
    chaps = [[0, "Ouverture"], [3, "1. Chien repéré (14:30:10)"], [11.5, "2. " + "é" * 200]]
    for liste in (chaps, []):
        out = TMP / "fin.mp4"; out.write_bytes(fin(sans.read_bytes(), "ESAM - Chien égaré", liste)); s = sonde(out); bo = boites(out)
        assert bo.index("moov") < bo.index("mdat") and s["format"]["tags"]["title"] == "ESAM - Chien égaré" and abs(float(s["format"]["duration"]) - 20) < 0.1, (bo, s["format"])
        lus = [(float(c["start_time"]), c["tags"]["title"]) for c in s["chapters"]]; assert len(lus) == len(liste)
        for (t, n), (t2, n2) in zip(lus, liste): assert abs(t - t2) < 0.01 and n2.startswith(n) and len(n) > 8, (t, n)
        assert not liste or abs(float(s["chapters"][-1]["end_time"]) - 20) < 0.1
        assert hs(out, "v:0") == hs(sans, "v:0") and hs(out, "a:0") == hs(sans, "a:0")
        assert not subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-map", "0:v", "-map", "0:a", "-f", "null", "-"], capture_output=True, text=True).stderr
    assert fin(b"pas une video", "x", chaps) == b"pas une video"

if __name__ == "__main__":
    n = 0
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(); pg.goto((RACINE / "index.html").as_uri())
        for name, fn in sorted(globals().items()):
            if name.startswith("test_") and callable(fn): fn(pg); n += 1; print("ok", name)
        b.close()
    print(n, "tests OK")
