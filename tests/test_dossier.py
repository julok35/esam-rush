"""Test de l'ouverture d'un dossier de rushs et de tout ce qui doit y rester enregistré.

Usage : python tests/test_dossier.py      (moins d'une minute)
Prérequis : ffmpeg, playwright (pip install playwright ; playwright install chromium).
Pistes et timeline compacte ; fiche écrite dans le dossier ; rien ne se perd en quittant l'intervention ou en fermant la page
juste après une modification ; entre la fiche du dossier et le travail du navigateur, le plus récent gagne et l'autre reste
proposé ; photo rangée dans Photos ; musique retrouvée ; rien de l'intervention quittée ne passe dans la suivante.
"""
import asyncio, json, re, subprocess, tempfile
from pathlib import Path
from outils import IV, aller, contenu, garde, marquer, ouvrir, page, remplir, rushs, servir, texte

async def timeline_compacte(pg):
    """Temps morts repliés : les deux vols DJI des faux rushs sont séparés de 85 s sans image, soit une coupure ;
    tlX et tlT sont réciproques et croissantes, aucune image ne tombe dans une coupure, la bascule revient à l'échelle réelle."""
    segs = await pg.evaluate("ESAM_TEST.tl.segs()"); cuts = [s for s in segs if s["cut"]]
    assert len(cuts) == 1 and abs(cuts[0]["t0"] - 90) < 1 and abs(cuts[0]["t1"] - 175) < 1, cuts
    assert 0 < cuts[0]["x1"] - cuts[0]["x0"] <= 52
    for piste in await pg.evaluate("ESAM_TEST.tl.clips()"):
        for s, e in piste:
            assert not any(s < c["t1"] - 1e-6 and e > c["t0"] + 1e-6 for c in cuts), ("image dans une coupure", s, e)
    ecart = await pg.evaluate("""() => { const d = ESAM_TEST.tl.dur(); let w = 0, prev = -Infinity;
        for(let i = 0; i <= 1000; i++){ const t = d*i/1000, x = ESAM_TEST.tl.x(t); if(x < prev) return -1; prev = x;
          w = Math.max(w, Math.abs(ESAM_TEST.tl.t(x) - t)); } return w; }""")
    assert 0 <= ecart < 1e-6, ecart
    # dans la coupure, 85 s tiennent dans sa largeur ; hors coupure, l'échelle est la même de part et d'autre
    c = cuts[0]
    assert abs(await pg.evaluate("t => ESAM_TEST.tl.x(t)", (c["t0"] + c["t1"])/2) - (c["x0"] + c["x1"])/2) < 1e-6
    k1 = await pg.evaluate("() => ESAM_TEST.tl.x(50) - ESAM_TEST.tl.x(40)"); k2 = await pg.evaluate("() => ESAM_TEST.tl.x(200) - ESAM_TEST.tl.x(190)")
    assert abs(k1 - k2) < 1e-6, (k1, k2)
    assert await pg.is_visible("#tlCut") and await pg.get_attribute("#tlCut", "aria-pressed") == "true"
    await pg.click("#tlCut"); await pg.wait_for_timeout(200)
    assert not [s for s in await pg.evaluate("ESAM_TEST.tl.segs()") if s["cut"]] and await pg.locator("#cuts .cut").count() == 0
    assert await pg.evaluate("localStorage.getItem('esam-tl-echelle')") == "reelle"
    await pg.click("#tlCut"); await pg.wait_for_timeout(200)
    assert await pg.locator("#cuts .cut").count() == 1 and await pg.evaluate("ESAM_TEST.tl.compact()")
    print("timeline compacte : OK")

async def fiche(pg):
    """Fiche du dossier : (nom, texte, données de reprise) ; il n'y en a jamais qu'une."""
    f = [n for n in await contenu(pg) if re.match(r"ESAM_Derushage_.*\.md$", n)]; assert len(f) == 1, f
    t = await texte(pg, f[0]); return f[0], t, json.loads(re.search(r"<!-- derushage-data ([\s\S]*?) -->", t).group(1))

QUITTER = "() => { document.getElementById('mkP').click(); document.getElementById('home').click(); document.querySelector('#toast button').click(); }"
nb = lambda pg: pg.evaluate("ESAM_TEST.nbMarq()")

async def enregistrement(pg):
    await pg.click("#mkP"); await pg.fill("#mName", "Chien égaré"); await pg.dispatch_event("#mName", "change"); await pg.wait_for_timeout(2500)
    nom, t, d = await fiche(pg); print("fiche :", nom, "|", await pg.inner_text("#mSave"))
    assert "Chien_egare" in nom and len(d["markers"]) == 1 and d["maj"] > 0 and "Enregistré" in await pg.inner_text("#mSave")
    # revenir à l'accueil dans la même fraction de seconde : la fiche du dossier a le repère, et l'accueil n'affiche plus d'état
    await aller(pg, 10); await pg.evaluate(QUITTER); assert await pg.is_visible("#empty") and await pg.is_hidden("#mSave")
    await pg.wait_for_timeout(1000); assert len((await fiche(pg))[2]["markers"]) == 2, "repère perdu en quittant l'intervention"
    await pg.reload(); await pg.click("#dirResume"); await pg.wait_for_selector("#view:not([hidden])"); await pg.wait_for_timeout(1000)
    assert await nb(pg) == 2 and not await pg.locator("#toast button").count(), await pg.inner_text("#toast")
    # page fermée juste après une modification : la fiche n'a pas eu le temps de s'écrire, le navigateur a la version récente
    await aller(pg, 20); await pg.evaluate("() => { document.getElementById('mkP').click(); location.reload(); }"); await pg.wait_for_selector("#dirResume:not([hidden])")
    await pg.click("#dirResume"); await pg.wait_for_selector("#view:not([hidden])"); await pg.wait_for_timeout(1200)
    assert await nb(pg) == 3, "travail récent remplacé par une fiche plus ancienne"
    await pg.wait_for_timeout(2500); nom, t, d = await fiche(pg); assert len(d["markers"]) == 3
    print("quitter aussitôt : OK")
    # fiche modifiée depuis sur un autre ordinateur : elle gagne, et le travail du navigateur reste à portée de main
    async def autre(decalage, n):
        d2 = dict(d, maj=(await garde(pg))["maj"] + decalage, markers=d["markers"][:n])
        await pg.evaluate("""async ([nom, t]) => { const w = await (await (await window.showDirectoryPicker()).getFileHandle(nom, {create:true})).createWritable(); await w.write(t); await w.close(); }""",
                          [nom, t.replace(t[t.index("<!-- derushage-data"):], "<!-- derushage-data %s -->" % json.dumps(d2))])
        await pg.reload(); await pg.click("#dirResume"); await pg.wait_for_selector("#view:not([hidden])"); await pg.wait_for_timeout(1200)
    await autre(60000, 1); assert await nb(pg) == 1; msg = await pg.inner_text("#toast"); assert "plus récente" in msg, msg
    await pg.click("#toast button"); assert await nb(pg) == 3; await pg.wait_for_timeout(2500); assert len((await fiche(pg))[2]["markers"]) == 3
    await autre(-60000, 1); assert await nb(pg) == 3; msg = await pg.inner_text("#toast"); assert "plus récent que la fiche" in msg, msg
    await pg.wait_for_timeout(2500); assert len((await fiche(pg))[2]["markers"]) == 3
    print("fiche ou navigateur, le plus récent : OK")

async def photo_et_musique(pg, tmp, d):
    await aller(pg, 30); await pg.click("#cap"); await pg.wait_for_function("document.getElementById('toast').textContent.indexOf('Photo enregistrée') >= 0", timeout=20000)
    ph = [n for n in await contenu(pg) if n.startswith("Photos/ESAM_2026")]; print("photo :", ph, "|", await pg.inner_text("#toast")); assert len(ph) == 1
    await pg.click("#tabReel"); await pg.wait_for_timeout(600);
    assert await pg.locator("#rPhList [data-rph]").count() == 3, "la photo prise n'est pas proposée au montage"
    await pg.click("#rPhList [data-rph] >> nth=0"); await pg.wait_for_timeout(500)
    await pg.click('#rTools [data-rtool="hab"]'); await pg.set_input_files("#rMusIn", str(tmp / "musique.mp3")); await pg.wait_for_timeout(2500)
    assert "musique.mp3" in await pg.inner_text("#rMusInfo")
    await pg.reload(); await pg.click("#dirResume"); await pg.wait_for_selector("#empty", state="hidden"); await pg.wait_for_timeout(800)
    await pg.click("#tabReel"); await pg.wait_for_timeout(800); await pg.click('#rTools [data-rtool="hab"]')
    info = await pg.inner_text("#rMusInfo"); assert info == "musique.mp3", info
    # autre intervention, choisie par ses fichiers : ni la musique ni les photos de la précédente
    await pg.click("#home"); await pg.click("#toast button"); await pg.set_input_files("#fileIn", str(d / "DJI_20260912143300_0002_W.MP4"))
    await pg.wait_for_selector("#empty", state="hidden"); await pg.wait_for_timeout(800)
    await pg.click("#tabView"); await marquer(pg, 2, 6); await pg.click("#tabReel"); await pg.wait_for_timeout(500)
    assert await pg.locator("#rPhList [data-rph]").count() == 0 and "Aucune" in await pg.inner_text("#rPhEmpty")
    await pg.click("#rAdd [data-radd]"); await pg.click('#rTools [data-rtool="hab"]'); assert "Aucune" in await pg.inner_text("#rMusInfo"), await pg.inner_text("#rMusInfo")
    print("photo et musique : OK")

async def tout(tmp, d, url):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(); ctx = await b.new_context(viewport={"width": 390, "height": 844}); erreurs = []
        pg = await page(ctx, url, erreurs); await remplir(pg, url, tmp, d)
        await pg.screenshot(path=str(tmp / "a1_accueil.png")); await ouvrir(pg)
        pistes = await pg.eval_on_selector_all(".lab", "l => l.map(e => e.textContent.trim())"); print("pistes :", pistes)
        assert len(pistes) == 4 and any("Pixel 8" in x for x in pistes), "piste du téléphone non nommée d'après l'appareil"
        await timeline_compacte(pg); await enregistrement(pg); await pg.screenshot(path=str(tmp / "a2_selection.png")); await photo_et_musique(pg, tmp, d)
        assert not erreurs, erreurs
        await b.close()

def main():
    tmp = Path(tempfile.mkdtemp(prefix="esam_dossier_")); d = rushs(tmp)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=5", str(tmp / "musique.mp3")], check=True)
    url, srv = servir(tmp); asyncio.run(tout(tmp, d, url)); srv.shutdown(); print("OK, captures dans", tmp)

if __name__ == "__main__":
    main()
