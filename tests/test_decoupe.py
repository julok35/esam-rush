"""Test de bout en bout de la découpe des rushs bruts (menu Exporter, « Rushs bruts découpés »).

Usage : python tests/test_decoupe.py
Prérequis : ffmpeg, playwright (pip install playwright ; playwright install chromium).

1. Dossier ouvert : tête de lecture à 14:30:55, 30 s avant et 15 s après. Les trois pistes du drone et la vidéo du téléphone
   sont découpées avec leur télémétrie .SRT dans un sous-dossier ; la taille annoncée avant le calcul est celle des fichiers
   écrits. Chaque fichier est contrôlé par ffprobe : durée, images identiques à celles de la source (mêmes paquets, donc aucun
   réencodage), nom DJI avancé du début réel de la coupe (l'image clé qui précède 14:30:25), .SRT recalé sur la coupe. Puis la
   même découpe sans métadonnées : la date et l'appareil du téléphone ont disparu, une piste décochée n'est pas écrite.
2. Fichiers choisis un par un, sans dossier (téléphone), autour d'un repère : plusieurs fichiers sortent en une seule
   archive .zip (un seul enregistrement), un fichier seul est téléchargé tel quel ; mêmes octets que dans le dossier.
3. Par passages : seules les phases marquées sortent, un sous-dossier par piste ; grand angle et thermique cochés d'office, deux
   passages qui se recouvrent ne donnent qu'un fichier, un passage à cheval sur deux vols en donne un par vol, un passage décoché
   n'est pas écrit. Le choix des pistes est retenu.
Les captures d'écran (téléphone et grand écran) sont écrites dans le dossier temporaire affiché.
"""
import asyncio, hashlib, subprocess, tempfile, zipfile
from pathlib import Path
from outils import aller, contenu, marquer, ouvrir, page, remplir, rushs, servir, sonde, sortir

SOUS = "ESAM_Rushs_2026-09-12_143025-143110"
DRONE = ["DJI_20260912143005_0001_%s.MP4" % p for p in "WZT"]
TEL = "PXL_20260912_143040.mp4"

def paquets(p): return sonde(p, "-select_streams", "v:0", "-show_entries", "packet=pts_time,data_hash", "-show_data_hash", "md5")["packets"]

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

async def dossier(b, tmp, d, url):
    dest = tmp / "sorties" / SOUS; erreurs = []
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2); pg = await page(ctx, url, erreurs)
    async def relire():
        lus = {n.split("/")[1]: t for n, t in (await contenu(pg)).items() if n.startswith(SOUS + "/")}; await sortir(pg, url, tmp, [f"{SOUS}/{n}" for n in lus]); return lus
    await remplir(pg, url, tmp, d); await ouvrir(pg); await aller(pg, 50)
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
    ecrits = await relire()
    assert sorted(ecrits) == sorted(noms + [n.replace(".MP4", ".SRT") for n in noms] + [TEL]), ecrits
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
    # sans métadonnées, zoom décoché : la date et l'appareil du téléphone disparaissent, le zoom n'est pas réécrit
    for x in dest.iterdir(): x.unlink()
    await pg.evaluate("async n => (await window.showDirectoryPicker()).removeEntry(n, {recursive:true})", SOUS)
    await pg.click("#cmpBack"); await pg.wait_for_selector("#cmpCut:not([hidden])")
    await pg.click('#cutMeta [data-k="1"]'); await pg.click('#cutList [data-lens="Z"]')
    et2 = await tailles_pretes(pg)
    assert "GPS" in await pg.inner_text("#cutNote")
    assert [f["nom"] for f in et2["fichiers"]] == [DRONE[0], DRONE[2], TEL] and et2["total"] < et["total"]
    await pg.click("#cutGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=120000)
    assert "Sans date" in await pg.inner_text("#cmpInfo")
    ecrits = await relire(); assert noms[1] not in ecrits, ecrits
    tags = sonde(dest / TEL)["format"].get("tags", {})
    assert "com.android.model" not in tags and "creation_time" not in tags, tags
    controle(d / TEL, dest / TEL, 0, 15); controle(d / DRONE[0], dest / noms[0], deb, 65 - deb)
    await pg.click("#cmpClose2")
    # écran large
    # rouvrir le dossier ne prend pas les rushs découpés pour des rushs
    pcw = await page(ctx, url, erreurs, taille=(1400, 900)); await ouvrir(pcw); await aller(pcw, 50)
    assert sum(len(x) for x in await pcw.evaluate("ESAM_TEST.tl.clips()")) == 6
    await ouvrir_decoupe(pcw, 0.5, 0.25); await tailles_pretes(pcw)
    await pcw.screenshot(path=str(tmp / "d4_pc.png"))
    assert not erreurs, erreurs
    await ctx.close()
    print("dossier ouvert : OK")
    return hache, noms[0]

async def sans_dossier(b, tmp, d, url, hache, nom):
    """Téléphone : une archive pour plusieurs fichiers, le fichier lui-même s'il est seul."""
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True); erreurs = []
    await ctx.add_init_script("window.showDirectoryPicker = undefined"); pg = await page(ctx, url, erreurs, dossier=False)
    await pg.set_input_files("#fileIn", [str(d / n) for n in DRONE + [TEL]] + [str(d / n.replace(".MP4", ".SRT")) for n in DRONE])
    await pg.wait_for_selector("#view:not([hidden])", timeout=30000); await pg.wait_for_timeout(1500)
    await aller(pg, 50); await pg.click("#mkP"); await pg.wait_for_timeout(300)
    if await pg.is_visible("#sheet"): await pg.click("#shSave")
    await aller(pg, 3); await ouvrir_decoupe(pg, 0.5, 0.25); await pg.select_option("#cutAt", index=1)
    et = await tailles_pretes(pg); assert [f["nom"] for f in et["fichiers"]] == DRONE + [TEL], et["fichiers"]
    await pg.screenshot(path=str(tmp / "d5_telephone.png"))
    assert ".zip" in await pg.inner_text("#cutNote") and "Chrome ou Edge" in await pg.inner_text("#cutNote")
    recus = []; pg.on("download", lambda x: recus.append(x))
    await pg.click("#cutGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=60000); await pg.screenshot(path=str(tmp / "d9_archive.png"))
    async with pg.expect_download() as dl: await pg.click("#cmpSave")
    z = zipfile.ZipFile(await (await dl.value).path()); await pg.wait_for_timeout(1500); assert len(recus) == 1, "un seul enregistrement attendu"
    assert (await dl.value).suggested_filename == et["dossier"] + ".zip" and z.testzip() is None
    lus = {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}; assert len(lus) == 7 and lus == {f"{et['dossier']}/{n}": h for n, h in hache.items()}, (lus, hache)
    print("archive :", (await pg.inner_text("#cmpFile")).replace("\n", ", "), "|", await pg.inner_text("#cmpInfo")); await pg.click("#cmpBack"); await tailles_pretes(pg)
    for lens in ("Z", "T"): await pg.click(f'#cutList [data-lens="{lens}"]')
    await pg.click("#cutList [data-srt]")
    await pg.click('#cutList input[data-lens]:not([data-lens="W"]):checked')      # la piste du téléphone
    et = await tailles_pretes(pg); assert [f["nom"] for f in et["fichiers"]] == [DRONE[0]], et["fichiers"]
    await pg.click("#cutGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=60000)
    async with pg.expect_download() as dl: await pg.click("#cmpSave")
    recu = await (await dl.value).path()
    assert (await dl.value).suggested_filename == nom and sha(recu) == hache[nom]
    assert not erreurs, erreurs
    await ctx.close(); print("sans dossier : fichier téléchargé identique")

async def passages(b, tmp, d, url):
    """Trois passages (14:30:30 à 14:30:45, 14:30:40 à 14:30:50, 14:31:20 à 14:33:20 sur deux vols) et un quatrième décoché."""
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2); erreurs = []; pg = await page(ctx, url, erreurs)
    rs = [str(x) for x in sorted(d.iterdir()) if x.suffix.lower() in (".mp4", ".srt")]
    async def charger(): await pg.set_input_files("#fileIn", rs); await pg.wait_for_selector("#view:not([hidden])", timeout=30000); await pg.wait_for_timeout(1500)
    await charger(); await marquer(pg, 25, 40); await marquer(pg, 35, 45); await pg.wait_for_timeout(1500)
    await pg.evaluate("""() => Object.keys(localStorage).filter(k => k.indexOf("esam-derush:") === 0).forEach(k => { const e = JSON.parse(localStorage.getItem(k)), m = e.markers[0], t0 = m.at - 25;
      [["c3", 75, 195], ["c4", 200, 210]].forEach(x => e.markers.push(Object.assign({}, m, {id:x[0], at:t0 + x[1], to:t0 + x[2]}))); localStorage.setItem(k, JSON.stringify(e)); })""")
    await pg.reload(); await charger()
    await pg.click("#xBtn"); await pg.click("#xCutGo"); await pg.wait_for_selector("#cmpCut:not([hidden])")
    assert await pg.is_visible("#cutPass") and not await pg.is_visible("#cutBefore"), "découpe par passages attendue d'office"
    assert await pg.locator("#cutPass input").count() == 4
    await pg.click('#cutPass [data-pass="c4"]'); et = await tailles_pretes(pg)
    coches = await pg.evaluate("[...document.querySelectorAll('#cutList [data-lens]')].filter(x => x.checked).map(x => x.dataset.lens)"); assert sorted(coches) == ["T", "W"], coches
    assert [[round(p["a"]), round(p["z"])] for p in et["periodes"]] == [[25, 45], [75, 195]], et["periodes"]
    assert len(et["fichiers"]) == 6 and all(f["srt"] for f in et["fichiers"]), et["fichiers"]
    await pg.screenshot(path=str(tmp / "d6_passages.png")); await pg.set_viewport_size({"width": 1400, "height": 900}); await pg.screenshot(path=str(tmp / "d7_passages_pc.png"))
    print("passages :", await pg.inner_text("#cutSpan"), "|", (await pg.inner_text("#cutList")).replace("\n", " | "))
    await pg.click("#cutGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=60000); print("résultat :", (await pg.inner_text("#cmpFile")).replace("\n", ", ")); await pg.screenshot(path=str(tmp / "d8_resultat.png"))
    sous = et["dossier"]; assert sous.startswith("ESAM_Rushs_passages_2026-09-12") and sous.endswith("_143030-143320"), sous
    ecrits = {n: t for n, t in (await contenu(pg)).items() if n.startswith(sous + "/")}; await sortir(pg, url, tmp, list(ecrits), "passages")
    attendu = {f"{sous}/{'Grand_angle' if '_W' in f['nom'] else 'Thermique'}/{x['sortie']}": x["taille"] for f in et["fichiers"] for x in (f, f["srt"])}
    assert ecrits == attendu and len(ecrits) == 12, (ecrits, attendu)
    for f, (a, z) in zip(et["fichiers"], [(25, 45), (75, 90), (0, 20)] * 2):      # vol 2 : 14:33:00, soit 175 s après le début du premier
        assert a - 9 < f["debut"] <= a and abs(f["fin"] - z) < 0.1, (f, a, z)
        controle(d / f["nom"], tmp / "passages" / sous / ("Grand_angle" if "_W" in f["nom"] else "Thermique") / f["sortie"], f["debut"], z - f["debut"])
    # le choix des pistes est retenu ; l'autre mode garde toutes les pistes
    await pg.click("#cmpBack"); await pg.click('#cutList [data-lens="Z"]'); await pg.click("#cutMode [data-k='1']"); assert await pg.is_visible("#cutBefore") and not await pg.is_visible("#cutPass")
    assert await pg.evaluate("[...document.querySelectorAll('#cutList [data-lens]')].every(x => x.checked)")
    await pg.click("#cutMode [data-k='0']"); await tailles_pretes(pg); await pg.reload(); await charger()
    await pg.click("#xBtn"); await pg.click("#xCutGo"); await tailles_pretes(pg); assert await pg.is_checked('#cutList [data-lens="Z"]') and await pg.is_checked('#cutList [data-lens="T"]')
    assert not erreurs, erreurs
    await ctx.close(); print("par passages : OK")

async def tout(tmp, d, url):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(); hache, nom = await dossier(b, tmp, d, url); await asyncio.gather(sans_dossier(b, tmp, d, url, hache, nom), passages(b, tmp, d, url)); await b.close()

def main():
    tmp = Path(tempfile.mkdtemp(prefix="esam_decoupe_test_")); d = rushs(tmp); url, srv = servir(tmp)
    asyncio.run(tout(tmp, d, url)); srv.shutdown(); print("OK, captures dans", tmp)

if __name__ == "__main__":
    main()
