"""Test du calcul sans carte graphique (petits blocs noirs) : vidéo LinkedIn et vidéo compilée.

Usage : python tests/test_reel_navigateur.py      (une minute)
Prérequis : ffmpeg, playwright (pip install playwright ; playwright install chromium).
Un rush très détaillé et sans aucun noir (type éboulis) est monté en 4:5 : l'encodeur logiciel doit être choisi (blocs noirs
de la carte graphique), le décodage logiciel aussi, aucun pixel noir ne doit apparaître hors du logo et du texte, et un encodeur
logiciel en échec doit laisser la place à celui du navigateur. Même chose pour la vidéo compilée en 1080p, où l'on peut
aussi choisir la carte graphique. Une machine sans carte graphique ne reproduit pas les blocs noirs eux-mêmes.
"""
import asyncio, json, subprocess, sys, tempfile, time
from pathlib import Path

ICI = Path(__file__).resolve().parent; RACINE = ICI.parent; PORT_NAV = 8791

ESPION = """(() => { window.CFGS = []; window.DECS = []; const V = VideoEncoder.prototype, c = V.configure, D = VideoDecoder.prototype, d = D.configure;
  D.configure = function(cfg){ window.DECS.push(cfg.hardwareAcceleration || '-'); return d.call(this, cfg); };
  V.configure = function(cfg){ window.CFGS.push(cfg.codec + ' ' + (cfg.hardwareAcceleration || '-'));
    if(window.PANNE && cfg.hardwareAcceleration === 'prefer-software') throw new Error('panne simulée'); return c.call(this, cfg); }; })()"""

def gris(p, w, h):
    """Images d'une vidéo en niveaux de gris, 2 par seconde."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-r", "2", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    n = w * h; assert raw and len(raw) % n == 0
    return [raw[i:i + n] for i in range(0, len(raw), n)]

async def monter(p, tmp, video, panne):
    b = await p.chromium.launch(); pg = await b.new_page(viewport={"width": 1400, "height": 900})
    erreurs = []; pg.on("pageerror", lambda e: erreurs.append(str(e)))
    await pg.add_init_script(ESPION); await pg.goto(f"http://127.0.0.1:{PORT_NAV}/index.html")
    await pg.set_input_files("#fileIn", str(video)); await pg.wait_for_selector("#view:not([hidden])", timeout=30000); await pg.wait_for_timeout(800)
    for t, bt in ((1, "#mkS"), (5, "#mkE")):      # attendre l'horloge : le passage doit durer 4 s, avant le carton de fin (3 s, fond noir)
        await pg.evaluate(f"document.querySelector('#v').currentTime={t}")
        await pg.wait_for_function(f"document.querySelector('#clock').textContent === '14:30:{5 + t:02d}'"); await pg.click(bt)
    if await pg.is_visible("#sheet"): await pg.click("#shSave")
    await pg.click("#tabReel"); await pg.wait_for_timeout(500)
    await pg.click("#rAdd [data-radd] >> nth=0"); await pg.wait_for_timeout(300)
    await pg.click("#rFmt .chip >> nth=1"); await pg.wait_for_timeout(500)
    await pg.evaluate("p => { window.PANNE = p; window.CFGS = []; window.DECS = []; }", panne)
    t0 = time.time(); await pg.click("#rGoReel"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=120000)
    cfgs = await pg.evaluate("CFGS"); decs = await pg.evaluate("DECS"); print("panne simulée :" if panne else "encodeur :", cfgs, "| décodeur :", decs, "| calcul", round(time.time() - t0, 1), "s |", (await pg.inner_text("#cmpInfo"))[:110])
    async with pg.expect_download() as dl: await pg.click("#cmpSave")
    d = await dl.value; out = tmp / (("panne_" if panne else "") + d.suggested_filename); await d.save_as(str(out))
    await pg.screenshot(path=str(tmp / "n1.png")); assert not erreurs, erreurs
    assert decs and ("prefer-software" in decs) != panne, decs      # en panne, le calcul s'arrête avant de décoder puis reprend sans contrainte
    # vidéo compilée des mêmes images : processeur d'office en 1080p, repli en cas de panne, choix de la carte graphique respecté et retenu
    await pg.click("#cmpClose2"); await pg.click("#tabSum"); comp = []
    for carte in (False, True):
        await pg.click("#cmpOpen"); await pg.wait_for_timeout(300)
        if carte: await pg.click("#cmpBack"); await pg.click("#cmpOptsSum"); await pg.click('#cmpSoft [data-k="0"]'); await pg.screenshot(path=str(tmp / "n2_reglages.png"))
        await pg.evaluate("() => { window.CFGS = []; window.DECS = []; }"); await pg.click("#cmpGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=120000)
        cfgs3 = await pg.evaluate("CFGS"); decs3 = await pg.evaluate("DECS"); info = await pg.inner_text("#cmpInfo"); print("compilée,", "carte :" if carte else "d'office :", cfgs3, decs3, "|", info[:100])
        doux = not (panne or carte); assert ("sans la carte graphique" in info) == doux and "[" not in info and cfgs3[-1].endswith("prefer-software") == doux, (cfgs3, info)
        assert ("prefer-software" in decs3) == doux and (carte or cfgs3[0].endswith("prefer-software")), (cfgs3, decs3)
        async with pg.expect_download() as dl: await pg.click("#cmpSave")
        d = await dl.value; f = tmp / f"{int(panne)}{int(carte)}_{d.suggested_filename}"; await d.save_as(str(f)); comp.append(f); await pg.click("#cmpClose2")
    assert await pg.evaluate("localStorage.getItem('esam-calcul')") == "carte" and not erreurs, erreurs
    await b.close(); return out, cfgs, comp

async def navigateur(tmp, video):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        (out, cfgs, comp), (out2, cfgs2, comp2) = await asyncio.gather(monter(p, tmp, video, False), monter(p, tmp, video, True))
    assert cfgs == ["avc1.640028 prefer-software"], cfgs
    assert cfgs2[0].endswith("prefer-software") and cfgs2[-1].endswith(" -"), cfgs2
    W, H = 1080, 1350
    for f in (out, out2):
        i = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(f)], capture_output=True, text=True).stdout)
        s = i["streams"][0]; assert (s["width"], s["height"]) == (W, H) and s["codec_name"] == "h264", s
        dur = float(i["format"]["duration"]); assert abs(dur - 7) < 0.3, dur
        # moitié basse de l'image, pendant le passage (avant le carton de fin) : ni logo ni titre, donc aucun noir attendu
        for k, im in enumerate(gris(f, W, H)[:8]):
            bas = im[W * H * 6 // 10:]; noirs = sum(bas.count(v) for v in range(32))
            assert noirs == 0, (f.name, k, noirs)
        assert max(gris(f, W, H)[-1][W * H * 9 // 10:W * H * 9 // 10 + W]) < 64, "le contrôle ne voit pas le noir du carton de fin"
    for f in comp + comp2:      # ouverture (3 s) et carton (3 s), puis le passage ; ni l'heure ni le logo ne sont dans la bande contrôlée
        ims = gris(f, 1920, 1080)[14:19]; assert len(ims) == 5, (f.name, len(ims))
        for k, im in enumerate(ims):
            bas = im[1920 * 400:1920 * 800]; noirs = sum(bas.count(v) for v in range(24)); assert noirs == 0, (f.name, k, noirs)
    print("aucun bloc noir :", out.name, "et", comp[0].name)

def main():
    tmp = Path(tempfile.mkdtemp(prefix="esam_reel_nav_")); video = tmp / "DJI_20260912143005_0001_W.MP4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x909090:s=2300x1300,noise=alls=70:allf=u,gblur=sigma=1.2,format=yuv420p", "-frames:v", "1", str(tmp / "texture.png")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", "30", "-i", str(tmp / "texture.png"), "-t", "7", "-vf", "crop=1920:1080:x='40*t':y='100+60*sin(t)',format=yuv420p",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-g", "30", str(video)], check=True)
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT_NAV), "--bind", "127.0.0.1"], cwd=str(RACINE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1); asyncio.run(navigateur(tmp, video)); print("OK, captures dans", tmp)
    finally: srv.terminate()

if __name__ == "__main__":
    main()
