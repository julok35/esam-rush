"""Test de bout en bout du montage : retouches d'un passage, extraits bruts, reprise d'une vidéo compilée.

Usage : python tests/test_montage.py
Prérequis : ffmpeg, playwright (pip install playwright ; playwright install chromium).

1. Mode navigateur : une vidéo où un motif se déplace sur un fond bruité ; un flou est posé dessus et suivi
   automatiquement (l'écart entre le suivi et la vraie trajectoire est mesuré), la luminosité est relevée, puis des
   extraits bruts sont calculés dans le navigateur avec un accéléré (durée vérifiée, image plus claire que la source).
2. Mode PC (port 8797, config temporaire) : flou suivi du doigt, flèche, cercle et changement de vitesse sur un
   passage, couleurs assombries sur l'autre (« Appliquer à tous les passages » essayé puis annulé) ; vidéo compilée
   avec habillage, puis extraits bruts en un fichier par passage (durées vérifiées, second extrait plus sombre que la source) ;
   enfin la vidéo compilée est rouverte comme source et un morceau en est extrait, sans carton ni logo.
Les captures d'écran sont écrites dans le dossier temporaire affiché.
"""
import asyncio, json, math, os, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent; RACINE = ICI.parent; PORT = 8797; PORT_NAV = 8796

def api(path, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r: return json.load(r)

def duree(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    return float(out.stdout.strip())

def luma(p, debut=None, duree_=None):
    """Luminance moyenne (0 à 255) d'une vidéo ou d'une plage de la vidéo, sur des images réduites."""
    cmd = ["ffmpeg", "-v", "error"] + (["-ss", str(debut), "-t", str(duree_)] if debut is not None else []) + ["-i", str(p), "-vf", "fps=5,scale=64:36,format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return sum(raw) / max(1, len(raw))

def cible(t):
    """Centre du motif mobile de la vidéo de suivi, en fraction de l'image, à l'instant t."""
    return (80 + 28 * t + 32) / 640, (140 + 50 * math.sin(t * 0.9) + 32) / 360

async def curseur(pg, sel, valeur):
    await pg.evaluate("([s, v]) => { const e = document.querySelector(s); e.value = v; e.dispatchEvent(new Event('input', {bubbles:true})); e.dispatchEvent(new Event('change', {bubbles:true})); }", [sel, valeur])
    await pg.wait_for_timeout(500)

async def marquer(pg, a, z):
    for t, b in ((a, "#mkS"), (z, "#mkE")):
        await pg.evaluate(f"document.querySelector('#v').currentTime={t}"); await pg.wait_for_timeout(400); await pg.click(b)
    if await pg.is_visible("#sheet"): await pg.click("#shSave")
    await pg.wait_for_timeout(200)

async def navigateur(p, tmp):
    """Suivi automatique et extraits calculés dans le navigateur."""
    src = tmp / "nav"; src.mkdir()
    video = src / "DJI_20260912143005_0001_W.MP4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x5a6e52:s=640x360:r=30:d=14,noise=alls=14:allf=t+u",
                    "-f", "lavfi", "-i", "testsrc=s=64x64:r=30:d=14", "-filter_complex", "[0][1]overlay=x='80+28*t':y='140+50*sin(t*0.9)'",
                    "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "900k", "-f", "mp4", str(video)], check=True)
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT_NAV), "--bind", "127.0.0.1"], cwd=str(RACINE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        await asyncio.sleep(1)
        b = await p.chromium.launch(); pg = await b.new_page(viewport={"width": 390, "height": 844})
        erreurs = []; pg.on("pageerror", lambda e: erreurs.append(str(e)))
        await pg.goto(f"http://127.0.0.1:{PORT_NAV}/index.html")
        await pg.set_input_files("#fileIn", str(video))
        await pg.wait_for_selector("#view:not([hidden])", timeout=30000); await pg.wait_for_timeout(1200)
        await marquer(pg, 1, 11)
        # « ce qu'on voit » écrit dans le bandeau pendant la lecture : les lettres (i, o, m, r...) ne déclenchent aucun raccourci
        await pg.click("#play"); await pg.click('#inWinBtns [data-wa="desc"]'); await pg.keyboard.type("Motif mobile sur fond bruit"); await pg.keyboard.press("Enter")
        etat = await pg.evaluate("window.ESAM_TEST.etat()"); lit = await pg.evaluate("!document.querySelector('#v').paused")
        print("bandeau :", etat["markers"][0].get("desc"), "| lecture en cours :", lit)
        assert len(etat["markers"]) == 1 and etat["markers"][0]["desc"] == "Motif mobile sur fond bruit" and lit, etat["markers"]
        await pg.click("#play")
        await pg.click("#tabSum"); await pg.wait_for_selector("#list .cvp")
        await pg.click("#list [data-fx]"); await pg.wait_for_selector("#fx[open]"); await pg.wait_for_timeout(1200)
        # flou visé sur le motif : il le suit tout seul jusqu'à la fin du passage
        await pg.click('#fxPanel [data-fxadd="flou"]'); await pg.wait_for_timeout(300)
        t0 = (await pg.evaluate("window.ESAM_TEST.etat()"))["fx"]["t"]
        box = await pg.locator("#fxCv").bounding_box(); x, y = cible(t0)
        await pg.mouse.click(box["x"] + box["width"] * x, box["y"] + box["height"] * y); await pg.wait_for_timeout(300)
        await curseur(pg, "#fxSize", 24)
        for _ in range(80):
            await pg.wait_for_timeout(500)
            etat = await pg.evaluate("window.ESAM_TEST.etat()")
            if not etat["fx"]["suivi"]: break
        else: raise AssertionError("le suivi ne se termine pas")
        cles = etat["markers"][0]["fx"]["flous"][0]["keys"]
        # le point touché est recentré sur ce qui bouge dans le motif (décalage constant, dans le motif) : ensuite, aucune dérive
        ec = [(k["x"] - cible(k["t"])[0], k["y"] - cible(k["t"])[1]) for k in cles]; mx, my = (sum(e[i] for e in ec) / len(ec) for i in (0, 1))
        ecart = max(math.hypot(e[0] - mx, e[1] - my) for e in ec)
        print("recentrage :", round(mx, 4), round(my, 4)); assert abs(mx) < 0.05 and abs(my) < 0.09, (mx, my)
        print("suivi automatique :", len(cles), "points jusqu'à", round(cles[-1]["t"], 1), "s, écart maximal", round(ecart, 4))
        assert cles[-1]["t"] > 10.5, "le suivi s'est arrêté avant la fin du passage"
        assert ecart < 0.02, "le suivi s'écarte du motif"
        # accéléré x4 à partir du milieu : 10 s de passage deviennent 3 + 7/4 s
        await curseur(pg, "#fxSlider", 400)
        await pg.click('#fxPanel [data-fxvit="4"]'); await pg.wait_for_timeout(300)
        # couleurs : luminosité relevée sur ce passage (aperçu en direct, état dans le résumé du bloc)
        await pg.click("#fxColBox summary"); await curseur(pg, "#fxCol_lum", 60)
        assert "luminosité +60" in await pg.inner_text("#fxColSum")
        await pg.screenshot(path=str(tmp / "m1_suivi.png"))
        await pg.click("#fxDone"); await pg.wait_for_timeout(300)
        await pg.click("#cmpOpen"); await pg.wait_for_timeout(400)
        await pg.click("#cmpHab .chip >> nth=1"); await pg.wait_for_timeout(200)
        await pg.screenshot(path=str(tmp / "m2_extraits.png"))
        await pg.click("#cmpGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=300000)
        print("navigateur :", await pg.inner_text("#cmpInfo"))
        async with pg.expect_download() as dl: await pg.click("#cmpSave")
        d = await dl.value; out = tmp / d.suggested_filename; await d.save_as(str(out))
        assert out.name.startswith("ESAM_Extraits_2026-09-12"), out.name
        etat = await pg.evaluate("window.ESAM_TEST.etat()"); v = etat["markers"][0]["fx"]["vits"][0]
        attendu = (v["t"] - 1) + (11 - v["t"]) / 4
        print("extraits du navigateur :", out.name, round(duree(out), 2), "s, attendu", round(attendu, 2))
        assert abs(duree(out) - attendu) < 0.4, (duree(out), attendu)       # ni carton ni noir de fin : la durée est celle des passages
        assert etat["markers"][0]["fx"]["couleurs"] == [{"cam": "W", "lum": 60, "con": 0, "sat": 0, "temp": 0}], etat["markers"][0]["fx"]
        ls, lo = luma(video, 1, 10), luma(out)
        print("luminance moyenne : source", round(ls, 1), "extraits", round(lo, 1))
        assert lo > ls * 1.15, (ls, lo)                                     # luminosité +60 : image nettement plus claire
        # réel : « Suivre un sujet », un toucher sur le motif, et le cadre 9:16 le garde au centre pendant toute la séquence
        await pg.click("#cmpClose2"); await pg.click("#tabReel"); await pg.wait_for_timeout(400); await pg.click("#rAdd [data-radd]"); await pg.wait_for_timeout(900)
        await curseur(pg, "#rSlider", 450)                                 # instant où le motif est dans le cadre vertical
        await pg.click('#rTools [data-rtool="cadre"]'); await pg.click('#rEdit [data-rcamsuit="aim"]'); await pg.wait_for_timeout(300)
        async def ecran(r):
            v = r["vue"]; q = cible(r["t"]); return ((q[0] * v["sw"] - v["ox"]) * v["k"] / v["w"], (q[1] * v["sh"] - v["oy"]) * v["k"] / v["h"])
        x, y = await ecran(await pg.evaluate("ESAM_TEST.reel()")); box = await pg.locator("#rCv").bounding_box()
        await pg.mouse.click(box["x"] + box["width"] * x, box["y"] + box["height"] * y)
        await pg.wait_for_function("!ESAM_TEST.etat().fx.suivi", timeout=60000); await pg.wait_for_timeout(300)
        it = (await pg.evaluate("ESAM_TEST.reel()"))["items"][0]; f = it["suivi"]
        assert f["lo"] <= it["a"] + 0.2 and f["hi"] >= it["z"] - 0.2 and len(it["keys"]) > 3, f
        for p in (300, 450, 600):
            await curseur(pg, "#rSlider", p); r = await pg.evaluate("ESAM_TEST.reel()"); x, y = await ecran(r)
            print("cadre suivi à", round(r["t"], 1), "s : motif à", round(x, 2), "de la largeur"); assert abs(x - 0.5) < 0.12, x
        # la même flèche, d'un toucher : elle suit le motif sans autre geste
        await pg.click('#rTools [data-rtool="elems"]'); await pg.click('#rEdit [data-radd-el="fleche"]'); await pg.wait_for_timeout(200)
        box = await pg.locator("#rCv").bounding_box(); await pg.mouse.click(box["x"] + box["width"] * x, box["y"] + box["height"] * y)
        await pg.wait_for_function("!ESAM_TEST.etat().fx.suivi", timeout=60000)
        o = (await pg.evaluate("ESAM_TEST.etat()"))["markers"][0]["fx"]["formes"][0]
        assert o["suit"] and max(abs(k["x"] - cible(k["t"])[0]) for k in o["keys"]) < 0.06 and o["keys"][-1]["t"] > 10.5, o
        assert not erreurs, erreurs
        await b.close()
    finally:
        srv.terminate()

async def pc(p, tmp, iv):
    """Retouches, vidéo compilée, extraits séparés, puis reprise de la vidéo compilée, en mode PC."""
    d = tmp / "rushs" / iv
    b = await p.chromium.launch(); pg = await b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    erreurs = []; pg.on("pageerror", lambda e: erreurs.append(str(e)))
    async def calcul():
        await pg.click("#cmpGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=600000)
        info = await pg.inner_text("#cmpInfo"); assert "[" not in info, info
        print("résultat :", info, "|", (await pg.inner_text("#cmpFile")).replace("\n", ", "))
    await pg.goto(f"http://127.0.0.1:{PORT}/"); await pg.wait_for_selector("[data-open]", timeout=15000)
    await pg.click("[data-open]"); await pg.wait_for_selector("#view:not([hidden])"); await pg.wait_for_timeout(800)
    await marquer(pg, 5, 17); await marquer(pg, 30, 36)
    await pg.click("#tabSum"); await pg.wait_for_timeout(300)
    # passage 1 : flou rectangle suivi du doigt pendant la lecture, flèche rouge, cercle limité dans le temps, ralenti puis accéléré
    await pg.click("#list [data-fx] >> nth=0"); await pg.wait_for_selector("#fx[open]"); await pg.wait_for_timeout(1000)
    async def poser(genre, x=0.5, y=0.5):
        # l'élément choisi dans la palette se pose en touchant l'image, puis suit ce qu'il montre
        if await pg.locator("#fxPanel [data-fxunsel]").count(): await pg.click("#fxPanel [data-fxunsel]")
        await pg.click(f'#fxPanel [data-fxadd="{genre}"]'); await pg.wait_for_timeout(200)
        r = await pg.locator("#fxCv").bounding_box(); await pg.mouse.click(r["x"] + r["width"] * x, r["y"] + r["height"] * y)
        await pg.wait_for_function("!ESAM_TEST.etat().fx.suivi", timeout=60000); await pg.wait_for_timeout(200)
    await poser("flou")
    await pg.click('#fxPanel [data-fxforme="rect"]'); await pg.fill("#fxAr", "200"); await pg.dispatch_event("#fxAr", "input")
    await pg.locator("#fxCv").scroll_into_view_if_needed()
    box = await pg.locator("#fxCv").bounding_box(); cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    await pg.click("#fxPlay"); await pg.wait_for_timeout(300)             # lecture, puis le doigt se pose sur le flou et le suit
    await pg.mouse.move(cx, cy); await pg.mouse.down()
    for i in range(8):
        await pg.mouse.move(cx - 70 + i * 18, cy - 20 + i * 5); await pg.wait_for_timeout(150)
    await pg.mouse.up(); await pg.click("#fxPlay"); await pg.wait_for_timeout(300)
    await poser("fleche", 0.4, 0.6)
    await pg.click('#fxPanel [data-fxcol="#E20C0F"]'); await pg.fill("#fxRot", "-120"); await pg.dispatch_event("#fxRot", "input")
    await poser("cercle", 0.6, 0.4)
    await curseur(pg, "#fxSlider", 400); await pg.click('#fxPanel [data-fxvis="a"]')
    await curseur(pg, "#fxSlider", 0); await pg.click('#fxPanel [data-fxvit="0.5"]'); await pg.wait_for_timeout(200)      # ralenti dès le début
    await curseur(pg, "#fxSlider", 500); await pg.click('#fxPanel [data-fxvit="4"]'); await pg.wait_for_timeout(200)      # accéléré ensuite
    await pg.screenshot(path=str(tmp / "m3_retouches.png"))
    await pg.click("#fxDone"); await pg.wait_for_timeout(500)
    # passage 2 : couleurs assombries ; « Appliquer à tous les passages » puis Annuler laisse le passage 1 sans couleurs
    await pg.click("#list [data-fx] >> nth=1"); await pg.wait_for_selector("#fx[open]"); await pg.wait_for_timeout(1000)
    await pg.click("#fxColBox summary"); await curseur(pg, "#fxCol_lum", -60)
    await pg.click('#fxPanel [data-fxcolact="tous"]'); await pg.wait_for_timeout(200)
    tous = await pg.evaluate("window.ESAM_TEST.etat()")
    assert all(any(c["lum"] == -60 for c in (m.get("fx") or {}).get("couleurs", [])) for m in tous["markers"]), tous["markers"]
    await pg.click("#toast button"); await pg.wait_for_timeout(200)
    await pg.locator("#fxColBox").scroll_into_view_if_needed()
    await pg.screenshot(path=str(tmp / "m3b_couleurs.png"))
    await pg.click("#fxDone"); await pg.wait_for_timeout(800)
    assert "couleurs retouchées" in await pg.inner_text("#list .card >> nth=1")
    etat = api("api/etat?d=" + urllib.parse.quote(iv)); m1, m2 = sorted(etat["markers"], key=lambda m: m["at"])
    assert not m1["fx"].get("couleurs") and [c["lum"] for c in m2["fx"]["couleurs"]] == [-60], (m1["fx"].get("couleurs"), m2["fx"])
    fx = m1["fx"]
    print("retouches :", [(f["forme"], len(f["keys"])) for f in fx["flous"]], [(f["kind"], f.get("a")) for f in fx["formes"]], fx["vits"])
    assert fx["flous"][0]["forme"] == "rect" and len(fx["flous"][0]["keys"]) >= 2 and len(fx["formes"]) == 2 and [v["v"] for v in fx["vits"]] == [0.5, 4]
    base = (await pg.evaluate("window.ESAM_TEST.etat()"))["base"]
    t1, t2 = m1["at"] - base, m1["to"] - base; cut = fx["vits"][1]["t"]
    d1 = (cut - t1) / 0.5 + (t2 - cut) / 4; d2 = m2["to"] - m2["at"]
    # liste des plans : « ce qu'on voit » sur la carte, commentaire interne absent sauf demande ; enregistrée aussi sur le PC
    await pg.fill("#list textarea[data-desc] >> nth=0", "Le chien couché sous une barre rocheuse")
    await pg.fill("#list textarea[data-com] >> nth=1", "NE PAS PUBLIER ce commentaire")
    await pg.wait_for_timeout(1000)
    bande = await pg.inner_text("#durs"); print("bande des durées :", bande.replace("\n", " "))
    assert "2 plans" in bande and "Réseaux" in bande, bande
    # miniatures de l'étape Compilation : un carton et une image du plan par carte, dessinés (pixels non noirs)
    for k in range(2): await pg.locator("#list .cviz").nth(k).scroll_into_view_if_needed(); await pg.wait_for_timeout(400)
    clairs = await pg.evaluate("""() => [...document.querySelectorAll('#list .cviz canvas')].map(c => {
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0;
      for(let i = 0; i < d.length; i += 4) if(d[i] + d[i+1] + d[i+2] > 120) n++;
      return [c.className, c.width, n]; })""")
    print("miniatures :", clairs)
    assert [c[0].split()[0] for c in clairs] == ["cvc", "cvp", "cvc", "cvp"] and all(c[2] > 50 for c in clairs), clairs
    # menu Exporter de l'en-tête : liste des plans, puis vidéo compilée
    await pg.click("#xBtn"); await pg.wait_for_selector("#xMenu:not([hidden])")
    assert "2 plans" in await pg.inner_text("#xCmpDur")
    async with pg.expect_download() as dl: await pg.click("#xPlansDl")
    assert (await dl.value).suggested_filename.startswith("ESAM_Plans_2026-09-12")
    await pg.wait_for_timeout(500)
    plans = next(d.glob("ESAM_Plans_*.md")).read_text(encoding="utf-8")
    assert "Le chien couché sous une barre rocheuse" in plans and "NE PAS PUBLIER" not in plans and "### Plan 2" in plans, plans
    assert "NE PAS PUBLIER" in await pg.evaluate("window.ESAM_TEST.plans(true)")
    assert len(list(d.glob("ESAM_Derushage_*.md"))) == 1, "la liste des plans a remplacé la fiche"
    print("liste des plans :", next(d.glob("ESAM_Plans_*.md")).name, len(plans), "caractères")
    # vidéo compilée avec habillage, lancée depuis le menu Exporter : ouverture, cartons, passages retouchés
    assert await pg.is_hidden("#xMenu")                                 # le panneau se referme après une action
    await pg.click("#xBtn"); await pg.click("#xCmpGo"); await pg.wait_for_timeout(400)
    await pg.screenshot(path=str(tmp / "m4_compilation.png"))
    assert await pg.inner_text("#cmpTitle") == "Vidéo compilée"
    await calcul()
    comp = next(d.glob("ESAM_Compilation_*.mp4"))
    print("vidéo compilée :", comp.name, round(duree(comp), 2), "s ; passages attendus :", round(d1, 2), "+", round(d2, 2))
    assert abs(duree(comp) - (3 + 3 + 3 + d1 + d2)) < 1.0, duree(comp)             # ouverture 3 s, deux cartons de 3 s
    # extraits bruts, un fichier par passage : ni carton, ni logo
    await pg.click("#cmpBack"); await pg.wait_for_timeout(300)
    await pg.click("#cmpHab .chip >> nth=1"); await pg.click("#cmpSep .chip >> nth=1"); await pg.wait_for_timeout(200)
    assert await pg.inner_text("#cmpTitle") == "Extraits"
    await pg.screenshot(path=str(tmp / "m5_extraits.png"))
    await calcul()
    ex = sorted(d.glob("ESAM_Extraits_*.mp4"))
    print("extraits :", [(f.name, round(duree(f), 2)) for f in ex])
    assert len(ex) == 2 and "_01" in ex[0].name and "_02" in ex[1].name
    assert abs(duree(ex[0]) - d1) < 0.5 and abs(duree(ex[1]) - d2) < 0.5, (duree(ex[0]), d1, duree(ex[1]), d2)
    src2 = d / ("DJI_20260912143005_0001_%s.MP4" % m2["fx"]["couleurs"][0]["cam"])
    ls, lo = luma(src2, m2["at"] - base, d2), luma(ex[1])
    print("luminance moyenne du passage 2 : source", round(ls, 1), "extrait", round(lo, 1))
    assert lo < ls * 0.85, (ls, lo)                                     # luminosité -60 : image nettement plus sombre
    await pg.click("#cmpClose2")
    # reprise de la vidéo compilée comme source : préparation, ouverture, un morceau extrait sans habillage
    await pg.click("#home"); await pg.wait_for_selector("[data-openc]", timeout=15000)
    assert await pg.get_attribute("[data-openc]", "data-ready") == "0"
    await pg.click("[data-openc]")
    await pg.wait_for_selector('[data-openc][data-ready="1"]', timeout=180000)
    await pg.screenshot(path=str(tmp / "m6_liste.png"))
    await pg.click("[data-openc]"); await pg.wait_for_selector("#empty", state="hidden")      # l'appli rouvre sur l'étape quittée (Compilation)
    await pg.click("#tabView"); await pg.wait_for_selector("#view:not([hidden])"); await pg.wait_for_timeout(1000)
    pistes = await pg.eval_on_selector_all(".lab", "l => l.map(e => e.textContent.trim())"); print("source :", pistes, "|", await pg.inner_text("#mMeta"))
    await marquer(pg, 10, 14)
    await pg.click("#tabSum"); await pg.wait_for_timeout(300)
    assert "extraits" in (await pg.inner_text("#cmpOpen")).lower()
    await pg.click("#cmpOpen"); await pg.wait_for_timeout(400)
    assert await pg.inner_text("#cmpTitle") == "Extraits"              # d'office sans habillage : la source est une vidéo déjà montée
    await pg.screenshot(path=str(tmp / "m7_reprise.png"))
    avant = set(d.glob("ESAM_Extraits_*.mp4"))
    await calcul()
    neuf = [f for f in d.glob("ESAM_Extraits_*.mp4") if f not in avant]
    print("morceau de la vidéo compilée :", [(f.name, round(duree(f), 2)) for f in neuf])
    assert len(neuf) == 1 and abs(duree(neuf[0]) - 4) < 0.4, neuf
    assert (d / ".derushage" / "etat-compil.json").exists() and len(api("api/etat?d=" + urllib.parse.quote(iv))["markers"]) == 2      # marqueurs des rushs intacts
    assert len(list(d.glob("ESAM_Derushage_*.md"))) == 1
    await pg.click("#cmpClose2")
    pcw = await b.new_page(viewport={"width": 1400, "height": 900})
    await pcw.goto(f"http://127.0.0.1:{PORT}/"); await pcw.wait_for_selector("[data-open]"); await pcw.click("[data-open]")
    await pcw.wait_for_selector("#view:not([hidden])"); await pcw.click("#tabSum"); await pcw.wait_for_timeout(500)
    await pcw.click("#list [data-fx] >> nth=0"); await pcw.wait_for_selector("#fx[open]"); await pcw.wait_for_timeout(1500)
    await pcw.click('#fxPanel [data-fxsel] >> nth=0'); await pcw.wait_for_timeout(400)
    await pcw.screenshot(path=str(tmp / "m8_pc.png"))
    assert not erreurs, erreurs
    await b.close()

async def tout(tmp, iv):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        await navigateur(p, tmp)
        await pc(p, tmp, iv)

def main():
    tmp = Path(tempfile.mkdtemp(prefix="esam_montage_test_"))
    subprocess.run([sys.executable, str(ICI / "fabriquer_rushs.py"), str(tmp / "rushs"), "--vp9"], check=True, stdout=subprocess.DEVNULL)
    cfg = json.loads((RACINE / "config.exemple.json").read_text(encoding="utf-8"))
    cfg.update({"dossier_rushs": str(tmp / "rushs"), "port": PORT, "mode_inactivite": "aucun", "_test_vp9": True, "dossier_travail": str(tmp / "travail")})
    (tmp / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    srv = subprocess.Popen([sys.executable, str(RACINE / "server.py")], env=dict(os.environ, ESAM_CONFIG=str(tmp / "config.json")))
    try:
        for _ in range(40):
            try: api("api/status"); break
            except Exception: time.sleep(0.25)
        iv = api("api/interventions")["interventions"][0]["nom"]
        api("api/proxies", {"d": iv})
        while True:
            x = api("api/interventions")["interventions"][0]
            if x["proxies"] == x["videos"]: break
            time.sleep(0.5)
        asyncio.run(tout(tmp, iv))
        print("OK, captures dans", tmp)
    finally:
        srv.terminate()

if __name__ == "__main__":
    main()
