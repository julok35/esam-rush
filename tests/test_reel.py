"""Test de bout en bout de l'étape Réseaux en mode PC : séquences, montage (cadrage sur l'image du rendu), musique, réel et story.

Usage : python tests/test_reel.py [--garder]
Prérequis : ffmpeg, playwright (pip install playwright ; playwright install chromium).
Fabrique de faux rushs, lance server.py (port 8798, config temporaire), pose trois marqueurs,
choisit les séquences (outil Séquences), monte un réel de plus de 60 s (une seule image au format, qui sert aussi à cadrer
et à poser) avec cadrage suivi pendant la lecture du réel, flou et cercle visés sur l'image, ralenti, accéléré, textes et musique, le fait calculer
par le PC puis en story, puis en vidéo LinkedIn 4:5 (un passage pris sur la vidéo de téléphone en portrait, cadre zoomé
et remonté, puis dupliqué), et vérifie les fichiers produits (1080 x 1920 ou 1080 x 1350, durée, piste son).
Les captures d'écran sont écrites dans le dossier temporaire affiché.
"""
import asyncio, json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent; RACINE = ICI.parent; PORT = 8798

def api(path, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r: return json.load(r)

def ffprobe(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)], capture_output=True, text=True)
    d = json.loads(out.stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    a = [s for s in d["streams"] if s["codec_type"] == "audio"]
    return {"w": v["width"], "h": v["height"], "dur": float(d["format"]["duration"]), "audio": bool(a)}

async def navigateur(tmp, iv):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        erreurs = []; pg.on("pageerror", lambda e: erreurs.append(str(e)))
        await pg.goto(f"http://127.0.0.1:{PORT}/"); await pg.wait_for_selector("[data-open]", timeout=15000)
        await pg.click("[data-open]"); await pg.wait_for_selector("#view:not([hidden])")
        await pg.wait_for_timeout(800)
        async def at(t):
            await pg.evaluate(f"document.querySelector('#v').currentTime={t}"); await pg.wait_for_timeout(350)
        async def outil(cle):
            # un outil à la fois, son panneau sous l'image (téléphone) ; le retoucher le fermerait
            b = pg.locator(f'#rTools [data-rtool="{cle}"]')
            if await b.get_attribute("aria-selected") != "true": await b.click(); await pg.wait_for_timeout(250)
            assert await pg.evaluate("ESAM_TEST.reel().outil") == cle
        async def suivi():
            await pg.wait_for_function("!ESAM_TEST.etat().fx.suivi", timeout=60000); await pg.wait_for_timeout(200)
        async def curseur(sel, v):
            await pg.evaluate("([q, v]) => { const s = document.querySelector(q); s.value = v; ['input', 'change'].forEach(n => s.dispatchEvent(new Event(n, {bubbles:true}))); }", [sel, v])
            await pg.wait_for_timeout(400)
        async def image(fx, fy):
            r = await pg.locator("#rCv").bounding_box(); return r["x"] + r["width"] * fx, r["y"] + r["height"] * fy
        for a, z in ((3, 80), (40, 55)):
            await at(a); await pg.click("#mkS"); await at(z); await pg.click("#mkE")
            if await pg.is_visible("#sheet"): await pg.click("#shSave")
        await at(70); await pg.click("#mkP")
        if await pg.is_visible("#sheet"): await pg.click("#shSave")
        await pg.click("#tabReel"); await pg.wait_for_timeout(500)
        await pg.screenshot(path=str(tmp / "r0_vide.png"))
        for _ in range(3):
            await pg.click("#rAdd [data-radd] >> nth=0"); await pg.wait_for_timeout(300)
        print("montage :", await pg.inner_text("#rList"))
        # l'image et la liste sont visibles ensemble, sans défilement de page ; une case par séquence et le carton de fin
        assert await pg.is_visible("#rCv") and await pg.is_visible("#rList")
        assert await pg.evaluate("document.documentElement.scrollHeight <= innerHeight + 1")
        assert await pg.locator("#rStrip [data-rstrip]").count() == 4
        # passage 2 : accéléré x4 et texte
        await pg.click("#rList [data-rsel] >> nth=1"); await pg.wait_for_timeout(500)
        await outil("vit"); await pg.click('#rEdit [data-rvit="4"]')
        await outil("col"); await curseur("#rCol_sat", 40); assert "+40" in await pg.inner_text("#rCol_satV")
        await outil("elems"); await pg.fill("#rTexte", "Le chien est repéré au bord du torrent")
        # passage 1, depuis la bande : cadrage sur l'image du rendu, suivi du doigt pendant la lecture du réel
        await pg.click("#rStrip [data-rstrip] >> nth=0"); await outil("cadre"); await pg.wait_for_timeout(1200)
        assert "1. " in await pg.inner_text("#rEdit .rwho")
        # le même outil retouché se ferme et rend la place à l'image
        h0 = (await pg.locator("#rStage").bounding_box())["height"]
        await pg.click('#rTools [data-rtool="cadre"]'); await pg.wait_for_timeout(300)
        assert await pg.is_hidden("#rPanel") and (await pg.locator("#rStage").bounding_box())["height"] > h0 + 100
        cx, cy = await image(0.5, 0.5)
        await pg.mouse.move(cx, cy); await pg.mouse.down()
        await pg.mouse.move(cx - 60, cy, steps=5)
        await pg.evaluate("document.getElementById('rPlay').click()")
        for i in range(10):
            await pg.mouse.move(cx - 60 + i * 15, cy); await pg.wait_for_timeout(150)
        await pg.mouse.up(); await pg.evaluate("document.getElementById('rPlay').click()"); await pg.wait_for_timeout(300)
        # début de la séquence à l'instant affiché ; flou visé sur l'image, puis suivi du doigt pendant la lecture
        a0 = (await pg.evaluate("ESAM_TEST.reel().items[0].a")); await pg.click('#rTrans [data-rtrim="a"]'); await pg.wait_for_timeout(200)
        assert await pg.evaluate("ESAM_TEST.reel().items[0].a") > a0
        await outil("elems"); await pg.click('#rEdit [data-radd-el="flou"]'); await pg.wait_for_timeout(200)
        assert await pg.is_visible("#rAim") and await pg.evaluate("ESAM_TEST.reel().vise") == "flou"
        await pg.mouse.click(*await image(0.5, 0.5)); await suivi()
        assert (await pg.evaluate("ESAM_TEST.reel().choix")).startswith("fx:") and await pg.is_hidden("#rAim")
        await curseur("#rFxSize", 32); await pg.click('#rEdit [data-fxmode="pixel"]'); await pg.wait_for_timeout(200)
        await pg.click("#rPlay"); await pg.wait_for_timeout(300)
        cle = await pg.evaluate("ESAM_TEST.reel().choix"); cx, cy = await image(0.5, 0.5)
        await pg.mouse.move(cx, cy); await pg.mouse.down()
        for i in range(8):
            await pg.mouse.move(cx - 40 + i * 10, cy - 15 + i * 3); await pg.wait_for_timeout(150)
        await pg.mouse.up(); await pg.click("#rPlay"); await pg.wait_for_timeout(300)
        # cercle entouré sur l'image (Échap annule, puis pour de bon), puis ralenti à mi-passage
        if await pg.evaluate("ESAM_TEST.reel().choix"): await pg.click("#rEdit [data-fxunsel]")
        await pg.click('#rEdit [data-radd-el="cercle"]'); await pg.keyboard.press("Escape"); assert await pg.is_hidden("#rAim")
        await pg.click('#rEdit [data-radd-el="cercle"]'); await pg.wait_for_timeout(200)
        await pg.mouse.move(*await image(0.3, 0.4)); await pg.mouse.down(); await pg.mouse.move(*await image(0.6, 0.55), steps=5); await pg.mouse.up(); await suivi()
        await outil("vit"); await curseur("#rSlider", 500); await pg.click('#rEdit [data-rfxvit="0.5"]'); await pg.wait_for_timeout(300)
        await pg.screenshot(path=str(tmp / "r1b_retouches.png"))
        # photo du drone dans le montage, avec texte de 8 s
        await outil("seq")
        print("photos :", await pg.locator("#rPhList [data-rph]").count())
        await pg.click("#rPhList [data-rph] >> nth=0"); await pg.wait_for_timeout(1200)
        await outil("elems"); await pg.fill("#rTexte", "Photo prise par le drone"); await pg.wait_for_timeout(200)
        await pg.click('#rEdit [data-rtdur="8"]'); await pg.wait_for_timeout(200)
        await pg.click('#rEdit [data-radd-el="flou"]'); await pg.wait_for_timeout(200); await pg.mouse.click(*await image(0.4, 0.4)); await pg.wait_for_timeout(300)
        assert (await pg.evaluate("ESAM_TEST.reel().choix")).startswith("pf:")
        await outil("vit"); await pg.click('#rEdit [data-rpdur="5"]'); await pg.wait_for_timeout(200)
        await pg.screenshot(path=str(tmp / "r1c_photo.png"))
        await outil("hab"); await pg.fill("#rTitre", "Perdu depuis trois jours, retrouvé par le drone")
        await pg.set_input_files("#rMusIn", str(tmp / "musique.mp3"))
        await pg.wait_for_function("document.getElementById('rMusInfo').textContent.indexOf('envoyée') >= 0", timeout=10000)
        await pg.fill("#rMusOff", "2")
        await pg.click('#rTitreDur .chip >> nth=2')
        await pg.click('#rLogo .chip >> nth=0')
        # titre : « Placer » ouvre ses réglages, l'image le montre ; déplacé puis agrandi à la souris
        await pg.click("#rTitrePlace"); await pg.wait_for_timeout(800)
        assert await pg.is_visible("#rCv") and "Titre" in await pg.inner_text("#rEdit .rsel")
        box = await pg.locator("#rCv").bounding_box()
        tx, ty = box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.27
        await pg.mouse.move(tx, ty); await pg.mouse.down(); await pg.mouse.move(tx, ty + 120, steps=6); await pg.mouse.up()
        await pg.fill("#rElSize", "130"); await pg.dispatch_event("#rElSize", "input")
        await pg.click('#rEdit [data-rcol="#F9DD10"]'); await pg.wait_for_timeout(300)
        await pg.screenshot(path=str(tmp / "r1d_titre.png"))
        # « Terminé » ramène à l'habillage ; flèche rouge tournée (sur la photo : fixe à l'écran), puis texte libre sans fond
        await pg.click("#rEdit [data-fxunsel]"); assert await pg.evaluate("ESAM_TEST.reel().outil") == "hab"
        await outil("elems"); await pg.click(f"#rStrip [data-rstrip='{await pg.evaluate("ESAM_TEST.reel().items.find(x => x.photo).id")}']"); await pg.wait_for_timeout(500)
        await pg.click('#rEdit [data-radd-el="fleche"]'); await pg.wait_for_timeout(200); await pg.mouse.click(*await image(0.5, 0.6)); await pg.wait_for_timeout(500)
        await pg.fill("#rElRot", "135"); await pg.dispatch_event("#rElRot", "input")
        await pg.fill("#rElSx", "200"); await pg.dispatch_event("#rElSx", "input")          # flèche allongée, pointe inchangée
        await pg.click('#rEdit [data-rcol="#E20C0F"]'); await pg.click('#rEdit [data-rel-dur="5"]'); await pg.wait_for_timeout(300)
        await pg.click("#rEdit [data-fxunsel]")
        await pg.click('#rEdit [data-radd-el="texte"]'); await pg.wait_for_timeout(500)
        await pg.fill("#rElTxt", "Le chien est ici"); await pg.click('#rEdit [data-rfond="0"]'); await pg.wait_for_timeout(300)
        # posé à l'instant affiché, donc visible aussitôt : il se laisse glisser
        r = await pg.evaluate("ESAM_TEST.reel()"); assert r["choix"] == f"el:{r['elems'][-1]['id']}"
        box = await pg.locator("#rCv").bounding_box()
        await pg.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5); await pg.mouse.down()
        await pg.mouse.move(box["x"] + box["width"] * 0.35, box["y"] + box["height"] * 0.62, steps=6); await pg.mouse.up(); await pg.wait_for_timeout(300)
        await pg.screenshot(path=str(tmp / "r1e_formes.png"))
        await pg.click('#rEdit [data-fxunsel]')
        # lecture du réel depuis la séquence affichée : elle continue sur les suivantes ; carton de fin à l'image
        await pg.click("#rPlay"); await pg.wait_for_timeout(1800); await pg.click("#rPlay")
        await pg.wait_for_timeout(200)
        print("lecture :", (await pg.inner_text("#rTime")).replace("\n", " "), "|", await pg.inner_text("#rInfo"))
        await pg.click('#rStrip [data-rstrip="fin"]'); await pg.wait_for_timeout(400)
        assert "Carton de fin" in await pg.inner_text("#rTime")
        await pg.screenshot(path=str(tmp / "r2b_fin.png"))
        await pg.click("#rStrip [data-rstrip] >> nth=0"); await pg.wait_for_timeout(800)
        await pg.screenshot(path=str(tmp / "r2_apercu.png"), full_page=False)
        await pg.screenshot(path=str(tmp / "r3_page.png"), full_page=True)
        etat = api("api/etat?d=" + urllib.parse.quote(iv))
        reel = etat["meta"]["reel"]
        fx = [m.get("fx") or {} for m in etat["markers"]]
        print("titre :", reel["titreBox"], reel["titreDur"], "logo :", reel["logo"], "flous des photos :", [len(x.get("flous") or []) for x in reel["items"]])
        print("retouches :", [(len(f.get("flous") or []), len(f.get("formes") or []), f.get("vits")) for f in fx], [len(z["keys"]) for f in fx for z in (f.get("flous") or [])])
        print("éléments :", reel["elems"])
        assert reel["titreBox"]["y"] > 0.3 and reel["titreBox"]["s"] == 1.3 and reel["titreBox"]["c"] == "#F9DD10" and reel["titreDur"] == 8
        assert [e["kind"] for e in reel["elems"]] == ["fleche", "texte"] and reel["elems"][0]["rot"] == 135 and reel["elems"][1]["x"] < 0.45
        assert reel["elems"][0]["sx"] == 2 and "sy" not in reel["elems"][0], reel["elems"][0]
        assert any(c["sat"] == 40 for f in fx for c in (f.get("couleurs") or [])), fx
        assert any(x.get("photo") and x.get("flous") for x in reel["items"])
        # cadre suivi du doigt pendant la lecture du réel : plusieurs points sur la première séquence
        assert any(len(x.get("keys") or []) >= 3 for x in reel["items"] if not x.get("photo")), [x.get("keys") for x in reel["items"]]
        # le flou du passage est rangé dans les retouches du marqueur (partagées avec la vidéo compilée), avec ses points de suivi
        assert any(len(z["keys"]) >= 2 and z["mode"] == "pixel" for f in fx for z in (f.get("flous") or []))
        assert any((f.get("formes") or []) and (f.get("vits") or []) and f["vits"][0]["v"] == 0.5 for f in fx)
        print("enregistré :", len(reel["items"]), "passages,", [len(x.get("keys") or []) for x in reel["items"]], "points, vitesses", [x.get("vit") for x in reel["items"]], "musique", reel.get("musique"))
        # outil d'une séquence ouvert : « Créer » laisse la place à l'image ; Habillage ou aucun outil : il est là
        await outil("elems"); assert await pg.is_hidden("#rGoReel"); await outil("hab"); assert await pg.is_visible("#rGoReel")
        await pg.screenshot(path=str(tmp / "r3b_habillage.png"))
        for story in (False, True):
            await pg.click("#rGoStory" if story else "#rGoReel")
            await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=600000)
            print("résultat :", await pg.inner_text("#cmpInfo"))
            await pg.click("#cmpClose2")
        # vidéo LinkedIn : même montage au format 4:5, pas de story ; puis aperçu en carré
        await outil("hab"); await pg.click("#rTools [data-rtool='hab']")          # outils fermés : format et « Créer » reviennent
        await pg.click("#rFmt .chip >> nth=1"); await pg.wait_for_timeout(500)
        assert await pg.is_hidden("#rGoStory") and "LinkedIn" in await pg.inner_text("#rGoReel")
        # passage 2 pris sur la vidéo du téléphone (portrait) : cadre zoomé et remonté (cadre libre), puis plan dupliqué
        await pg.click("#rStrip [data-rstrip] >> nth=1"); await pg.wait_for_timeout(800)
        await outil("cadre"); tel = [c for c in await pg.locator("#rEdit [data-rcam]").all_inner_texts() if "Pixel" in c]
        assert tel, "pas de piste du téléphone sur le passage 2"
        await pg.click(f'#rEdit [data-rcam] >> text="{tel[0]}"'); await pg.wait_for_timeout(1500)
        await pg.evaluate("const s = document.getElementById('rCamZ'); s.value = 600; s.dispatchEvent(new Event('input', {bubbles:true}))")
        await pg.wait_for_timeout(600)
        box = await pg.locator("#rCv").bounding_box()
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        # l'image suit le doigt : la tirer vers le bas remonte le cadre
        await pg.mouse.move(cx, cy); await pg.mouse.down(); await pg.mouse.move(cx, cy + 120, steps=6); await pg.mouse.up(); await pg.wait_for_timeout(600)
        await pg.screenshot(path=str(tmp / "r5b_telephone_45.png"))
        await outil("seq"); await pg.click("#rList [data-rdup]"); await pg.wait_for_timeout(800)
        reel = api("api/etat?d=" + urllib.parse.quote(iv))["meta"]["reel"]
        its = [x for x in reel["items"] if (x.get("cam") or "").startswith("@")]
        print("téléphone en 4:5 :", [(x["id"], x["mk"], x["keys"]) for x in its])
        assert len(its) == 2 and its[0]["mk"] == its[1]["mk"] and its[0]["id"] != its[1]["id"]
        assert all(k["z"] > 1.2 and k["y"] < 0.45 for k in its[0]["keys"]), its[0]["keys"]
        # poignée : la première séquence glissée sous la deuxième
        ids = await pg.evaluate("ESAM_TEST.reel().items.map(x => x.id)"); await pg.evaluate("document.getElementById('rPanel').scrollTop = 0")
        g = [await pg.locator("#rList [data-rgrip]").nth(i).bounding_box() for i in (0, 1)]
        await pg.mouse.move(g[0]["x"] + 18, g[0]["y"] + 22); await pg.mouse.down(); await pg.mouse.move(g[0]["x"] + 18, g[1]["y"] + 40, steps=6); await pg.wait_for_timeout(100); await pg.mouse.up(); await pg.wait_for_timeout(300)
        assert await pg.evaluate("ESAM_TEST.reel().items.map(x => x.id)") == [ids[1], ids[0]] + ids[2:]
        await pg.click("#rTools [data-rtool='seq']"); await pg.wait_for_timeout(500)
        await pg.screenshot(path=str(tmp / "r5_linkedin.png"))
        await pg.click("#rGoReel")
        await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=600000)
        print("résultat LinkedIn :", await pg.inner_text("#cmpInfo"))
        await pg.click("#cmpClose2")
        await pg.click("#rFmt .chip >> nth=2"); await pg.wait_for_timeout(800)
        await pg.screenshot(path=str(tmp / "r6_carre.png"))
        etat = api("api/etat?d=" + urllib.parse.quote(iv))
        assert etat["meta"]["reel"]["fmt"] == "carre"
        pc = await b.new_page(viewport={"width": 1400, "height": 900})
        await pc.goto(f"http://127.0.0.1:{PORT}/"); await pc.wait_for_selector("[data-open]"); await pc.click("[data-open]")
        await pc.wait_for_selector("#view:not([hidden])"); await pc.click("#tabReel"); await pc.wait_for_timeout(1200)
        await pc.screenshot(path=str(tmp / "r4_pc.png"))
        assert not erreurs, erreurs
        await b.close()

def main():
    import urllib.parse
    globals()["urllib"] = urllib
    tmp = Path(tempfile.mkdtemp(prefix="esam_reel_test_"))
    subprocess.run([sys.executable, str(ICI / "fabriquer_rushs.py"), str(tmp / "rushs"), "--vp9"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=150", "-ac", "2", str(tmp / "musique.mp3")], check=True)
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
        asyncio.run(navigateur(tmp, iv))
        d = tmp / "rushs" / iv
        outs = sorted(p.name for p in d.glob("ESAM_*.mp4"))
        print("fichiers :", outs)
        for n in outs:
            print(" ", n, ffprobe(d / n))
        assert any(n.startswith("ESAM_Reel_") for n in outs)
        assert sum(1 for n in outs if n.startswith("ESAM_Story_")) >= 2
        assert any(n.startswith("ESAM_LinkedIn_") for n in outs)
        for n in outs:
            i = ffprobe(d / n); assert (i["w"], i["h"]) == ((1080, 1350) if n.startswith("ESAM_LinkedIn_") else (1080, 1920)) and i["audio"], (n, i)
            if n.startswith("ESAM_Story_"): assert i["dur"] <= 61, (n, i)
        print("OK, captures dans", tmp)
    finally:
        srv.terminate()

if __name__ == "__main__":
    main()
