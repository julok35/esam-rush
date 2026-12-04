"""Test de bout en bout de la découpe des rushs bruts (menu Exporter, « Rushs bruts découpés »).

Usage : python tests/test_decoupe.py
Prérequis : ffmpeg, playwright (pip install playwright ; playwright install chromium).

1. Mode PC (port 8793, config temporaire) : tête de lecture à 14:30:55, 30 s avant et 15 s après. Les trois pistes du
   drone et la vidéo du téléphone sont découpées avec leur télémétrie .SRT ; la taille annoncée avant le calcul est celle
   des fichiers écrits. Chaque fichier est contrôlé par ffprobe : durée, images identiques à celles de la source (mêmes
   paquets, donc aucun réencodage), nom DJI avancé du début réel de la coupe (l'image clé qui précède 14:30:25), .SRT
   recalé sur la coupe. Puis la même découpe sans
   métadonnées : la date et l'appareil du téléphone ont disparu, une piste décochée n'est pas écrite.
2. Mode navigateur (port 8792) : les mêmes fichiers choisis avec leurs .SRT, même découpe autour d'un repère : les
   fichiers écrits dans le dossier choisi sont, octet pour octet, ceux du PC ; sans dossier, le fichier est téléchargé.
Les captures d'écran (téléphone et PC) sont écrites dans le dossier temporaire affiché.
"""
import asyncio, hashlib, json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent; RACINE = ICI.parent; PORT = 8793; PORT_NAV = 8792
IV = "2026-09-12 Chien egare Belledonne"
SOUS = "ESAM_Rushs_2026-09-12_Chien_egare_Belledonne_143025-143110"
DRONE = ["DJI_20260912143005_0001_%s.MP4" % p for p in "WZT"]
TEL = "PXL_20260912_143040.mp4"

def api(path, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r: return json.load(r)

def sonde(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(p)], capture_output=True, text=True)
    return json.loads(out.stdout)

def paquets(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,data_hash", "-show_data_hash", "md5",
                          "-of", "json", str(p)], capture_output=True, text=True)
    return json.loads(out.stdout)["packets"]

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def avance(nom, sec):
    """Nom DJI dont l'heure (14:30:05) avance de sec secondes."""
    return nom.replace("143005", "1430%02d" % (5 + int(sec + 0.5)))

def controle(src, cut, debut, duree):
    """Le fichier découpé se lit sans erreur, dure ce qui est attendu et porte les paquets de la source à partir de debut."""
    err = subprocess.run(["ffmpeg", "-v", "error", "-i", str(cut), "-f", "null", "-"], capture_output=True, text=True).stderr
    assert not err, err
    d = float(sonde(cut)["format"]["duration"]); assert abs(d - duree) < 0.1, (cut.name, d, duree)
    ps, pc = paquets(src), paquets(cut)
    i = next(k for k, p in enumerate(ps) if abs(float(p["pts_time"]) - debut) < 0.001)
    assert abs(float(pc[0]["pts_time"])) < 0.001, pc[0]
    assert [p["data_hash"] for p in ps[i:i + len(pc)]] == [p["data_hash"] for p in pc], "paquets différents de la source : " + cut.name

async def ouvrir_decoupe(pg, avant, apres):
    await pg.click("#xBtn"); await pg.click("#xCutGo"); await pg.wait_for_selector("#cmpCut:not([hidden])")
    await pg.fill("#cutBefore", str(avant)); await pg.fill("#cutAfter", str(apres))

async def tailles_pretes(pg):
    await pg.wait_for_function("ESAM_TEST.cut.etat().total != null && !document.querySelector('#cutGo').disabled", timeout=20000)
    return await pg.evaluate("ESAM_TEST.cut.etat()")

async def pc(p, tmp):
    d = tmp / "rushs" / IV; dest = d / SOUS
    b = await p.chromium.launch(); pg = await b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    erreurs = []; pg.on("pageerror", lambda e: erreurs.append(str(e)))
    await pg.goto(f"http://127.0.0.1:{PORT}/"); await pg.wait_for_selector("[data-open]", timeout=15000)
    await pg.click("[data-open]"); await pg.wait_for_selector("#view:not([hidden])"); await pg.wait_for_timeout(800)
    await pg.evaluate("document.querySelector('#v').currentTime=50"); await pg.wait_for_timeout(500)
    await pg.click("#xBtn"); await pg.wait_for_timeout(200)
    await pg.screenshot(path=str(tmp / "d1_menu.png"))
    await pg.click("#xBtn")
    await ouvrir_decoupe(pg, 0.5, 0.25)
    et = await tailles_pretes(pg)
    await pg.screenshot(path=str(tmp / "d2_decoupe.png"))
    print("période :", await pg.inner_text("#cutSpan")); print("pistes :", (await pg.inner_text("#cutList")).replace("\n", " | "))
    print("total :", await pg.inner_text("#cutTot"), "|", await pg.inner_text("#cutNote"))
    assert "14:30:25" in await pg.inner_text("#cutSpan") and "14:31:10" in await pg.inner_text("#cutSpan")
    assert et["dossier"] == SOUS, et["dossier"]
    assert [f["nom"] for f in et["fichiers"]] == [DRONE[0], DRONE[1], DRONE[2], TEL], et["fichiers"]
    assert all(f["srt"] for f in et["fichiers"][:3]) and not et["fichiers"][3]["srt"]
    assert "Télémétrie .SRT" in await pg.inner_text("#cutList")
    await pg.click("#cutGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=120000)
    info = await pg.inner_text("#cmpInfo"); assert "[" not in info, info
    print("résultat :", info, "|", (await pg.inner_text("#cmpFile")).replace("\n", ", "))
    await pg.screenshot(path=str(tmp / "d3_resultat.png"))
    # taille annoncée = taille écrite ; images identiques à la source ; nom avancé du début réel ; télémétrie recalée
    # la coupe part de l'image clé qui précède 14:30:25 (20 s dans le fichier) : la même sur les trois pistes du drone
    deb = et["fichiers"][0]["debut"]; assert 12 < deb <= 20 and all(abs(f["debut"] - deb) < 0.001 for f in et["fichiers"][:3]), et["fichiers"]
    assert et["fichiers"][3]["debut"] == 0 and abs(et["fichiers"][3]["fin"] - 15) < 0.05
    noms = [avance(n, deb) for n in DRONE]
    ecrits = sorted(x.name for x in dest.iterdir())
    assert ecrits == sorted(noms + [n.replace(".MP4", ".SRT") for n in noms] + [TEL]), ecrits
    for f in et["fichiers"]:
        assert (dest / f["sortie"]).stat().st_size == f["taille"], f
        if f["srt"]: assert (dest / f["srt"]["sortie"]).stat().st_size == f["srt"]["taille"], f
    assert sum(x.stat().st_size for x in dest.iterdir()) == et["total"]
    for n in DRONE: controle(d / n, dest / avance(n, deb), deb, 65 - deb)
    controle(d / TEL, dest / TEL, 0, 15)
    blocs = (dest / noms[0].replace(".MP4", ".SRT")).read_text(encoding="utf-8").strip().split("\n\n")
    nb = 65 - int(deb); ms = lambda x: "00:00:%02d,%03d" % (int(x * 1000 + 0.5) // 1000, int(x * 1000 + 0.5) % 1000)
    assert len(blocs) == nb and blocs[0].startswith("1\n00:00:00,000 --> %s\n" % ms(int(deb) + 1 - deb)), blocs[0]
    assert "2026-09-12 14:30:%02d.000" % (5 + int(deb)) in blocs[0] and "latitude" in blocs[0], blocs[0]
    assert blocs[-1].startswith("%d\n%s --> %s\n" % (nb, ms(64 - deb), ms(65 - deb))) and "FrameCnt: 1921," in blocs[-1], blocs[-1]
    tags = sonde(dest / TEL)["format"]["tags"]
    assert tags.get("com.android.model") == "Pixel 8" and tags.get("creation_time"), tags
    hache = {x.name: sha(x) for x in dest.iterdir()}
    # la liste des interventions ne compte pas les rushs découpés comme des rushs
    assert api("api/interventions")["interventions"][0]["videos"] == 6
    # sans métadonnées, zoom décoché : la date et l'appareil du téléphone disparaissent, le zoom n'est pas réécrit
    for x in dest.iterdir(): x.unlink()
    await pg.click("#cmpBack"); await pg.wait_for_selector("#cmpCut:not([hidden])")
    await pg.click('#cutMeta [data-k="1"]'); await pg.click('#cutList [data-lens="Z"]')
    et2 = await tailles_pretes(pg)
    assert "GPS" in await pg.inner_text("#cutNote")
    assert [f["nom"] for f in et2["fichiers"]] == [DRONE[0], DRONE[2], TEL] and et2["total"] < et["total"]
    await pg.click("#cutGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=120000)
    assert "Sans date" in await pg.inner_text("#cmpInfo")
    assert not (dest / noms[1]).exists()
    tags = sonde(dest / TEL)["format"].get("tags", {})
    assert "com.android.model" not in tags and "creation_time" not in tags, tags
    controle(d / TEL, dest / TEL, 0, 15); controle(d / DRONE[0], dest / noms[0], deb, 65 - deb)
    await pg.click("#cmpClose2")
    # écran large
    pcw = await b.new_page(viewport={"width": 1400, "height": 900})
    await pcw.goto(f"http://127.0.0.1:{PORT}/"); await pcw.wait_for_selector("[data-open]"); await pcw.click("[data-open]")
    await pcw.wait_for_selector("#view:not([hidden])"); await pcw.wait_for_timeout(800)
    await pcw.evaluate("document.querySelector('#v').currentTime=50"); await pcw.wait_for_timeout(500)
    await ouvrir_decoupe(pcw, 0.5, 0.25); await tailles_pretes(pcw)
    await pcw.screenshot(path=str(tmp / "d4_pc.png"))
    assert not erreurs, erreurs
    await b.close()
    print("mode PC : OK")
    return hache, noms[0]

async def navigateur(p, tmp, hache, nom):
    d = tmp / "rushs" / IV
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT_NAV), "--bind", "127.0.0.1"], cwd=str(RACINE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(0.8)
        b = await p.chromium.launch(); ctx = await b.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True)
        pg = await ctx.new_page(); erreurs = []; pg.on("pageerror", lambda e: erreurs.append(str(e)))
        # le sélecteur de dossier ne se pilote pas : il rend le stockage privé du navigateur, où les fichiers sont relus
        await pg.add_init_script("window.showDirectoryPicker = () => navigator.storage.getDirectory()")
        await pg.goto(f"http://127.0.0.1:{PORT_NAV}/index.html")
        fichiers = [str(d / n) for n in DRONE + [TEL]] + [str(d / n.replace(".MP4", ".SRT")) for n in DRONE]
        await pg.set_input_files("#fileIn", fichiers); await pg.wait_for_selector("#view:not([hidden])", timeout=30000); await pg.wait_for_timeout(1500)
        await pg.evaluate("document.querySelector('#v').currentTime=50"); await pg.wait_for_timeout(500)
        await pg.click("#mkP"); await pg.wait_for_timeout(300)
        if await pg.is_visible("#sheet"): await pg.click("#shSave")
        await pg.evaluate("document.querySelector('#v').currentTime=3"); await pg.wait_for_timeout(400)
        await ouvrir_decoupe(pg, 0.5, 0.25)
        await pg.select_option("#cutAt", index=1)
        et = await tailles_pretes(pg)
        await pg.screenshot(path=str(tmp / "d5_navigateur.png"))
        print("navigateur :", (await pg.inner_text("#cutList")).replace("\n", " | "), "| total", await pg.inner_text("#cutTot"))
        assert [f["nom"] for f in et["fichiers"]] == [DRONE[0], DRONE[1], DRONE[2], TEL], et["fichiers"]
        await pg.click("#cutGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=120000)
        info = await pg.inner_text("#cmpInfo"); assert "[" not in info, info
        print("résultat :", info, "|", (await pg.inner_text("#cmpFile")).replace("\n", ", "))
        lus = await pg.evaluate("""async () => {
            const root = await navigator.storage.getDirectory(), out = {}; let sub = null;
            for await (const e of root.values()) if(e.kind === "directory" && /^ESAM_Rushs_/.test(e.name)) sub = e;
            for await (const e of sub.values()){
              const h = await crypto.subtle.digest("SHA-256", await (await e.getFile()).arrayBuffer());
              out[e.name] = Array.from(new Uint8Array(h)).map(x => x.toString(16).padStart(2, "0")).join("");
            }
            return {nom:sub.name, fichiers:out};
        }""")
        # même intervention sans nom (les fichiers ne viennent pas d'un dossier) : seul le nom du sous-dossier diffère
        assert lus["nom"] == "ESAM_Rushs_2026-09-12_143025-143110", lus["nom"]
        assert lus["fichiers"] == hache, (sorted(lus["fichiers"]), sorted(hache))
        print("navigateur : %d fichiers identiques à ceux du PC" % len(hache))
        # sans dossier (téléphone) : une seule piste, le fichier découpé est téléchargé
        await pg.add_init_script("window.showDirectoryPicker = undefined")
        await pg.reload(); await pg.set_input_files("#fileIn", fichiers); await pg.wait_for_selector("#view:not([hidden])", timeout=30000); await pg.wait_for_timeout(1500)
        await ouvrir_decoupe(pg, 0.5, 0.25); await pg.select_option("#cutAt", index=1)
        for lens in ("Z", "T"): await pg.click(f'#cutList [data-lens="{lens}"]')
        await pg.click("#cutList [data-srt]")
        await pg.click('#cutList input[data-lens]:not([data-lens="W"]):checked')      # la piste du téléphone
        et = await tailles_pretes(pg); assert [f["nom"] for f in et["fichiers"]] == [DRONE[0]], et["fichiers"]
        await pg.click("#cutGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=60000)
        async with pg.expect_download() as dl: await pg.click("#cmpSave")
        recu = await (await dl.value).path()
        assert (await dl.value).suggested_filename == nom and sha(recu) == hache[nom]
        print("navigateur : fichier téléchargé identique")
        assert not erreurs, erreurs
        await b.close()
    finally:
        srv.terminate()

async def tout(tmp):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        hache, nom = await pc(p, tmp)
        await navigateur(p, tmp, hache, nom)

def main():
    tmp = Path(tempfile.mkdtemp(prefix="esam_decoupe_test_"))
    subprocess.run([sys.executable, str(ICI / "fabriquer_rushs.py"), str(tmp / "rushs"), "--vp9"], check=True, stdout=subprocess.DEVNULL)
    cfg = json.loads((RACINE / "config.exemple.json").read_text(encoding="utf-8"))
    cfg.update({"dossier_rushs": str(tmp / "rushs"), "port": PORT, "mode_inactivite": "aucun", "_test_vp9": True, "dossier_travail": str(tmp / "travail")})
    (tmp / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    srv = subprocess.Popen([sys.executable, str(RACINE / "server.py")], env=dict(os.environ, ESAM_CONFIG=str(tmp / "config.json")))
    try:
        for _ in range(40):
            try: api("api/status"); break
            except Exception: time.sleep(0.25)
        api("api/proxies", {"d": IV})
        while True:
            x = api("api/interventions")["interventions"][0]
            if x["proxies"] == x["videos"]: break
            time.sleep(0.5)
        asyncio.run(tout(tmp))
        print("OK, captures dans", tmp)
    finally:
        srv.terminate()

if __name__ == "__main__":
    main()
