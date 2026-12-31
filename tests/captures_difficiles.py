"""Cas difficiles : noms très longs, beaucoup de passages, téléphone couché, tablette. python tests/captures_difficiles.py SORTIE"""
import asyncio, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from outils import aller, marquer, ouvrir, page, remplir, rushs, servir
from playwright.async_api import async_playwright
TMP = Path(tempfile.mkdtemp(prefix="esam_captures_")); D = rushs(TMP)      # faux rushs, fabriqués à chaque lancement
LONG = "Recherche du berger australien disparu depuis mardi au col de la Croix de Fer, versant Maurienne"
DEB = """() => { const o = []; const W = document.documentElement.clientWidth;
  if(document.documentElement.scrollWidth > W + 1) o.push('page ' + document.documentElement.scrollWidth);
  document.querySelectorAll('body *').forEach(e => { if(!e.offsetParent || e.closest('[hidden]')) return; const r = e.getBoundingClientRect(); if(!r.width || !r.height) return;
    if(r.right > W + 2 && !e.closest('#tl, .tlwrap, .inwin, .iwb, .rstrip, .tracks, #scroll, .tlscroll, video, canvas')) o.push((e.id || e.className || e.tagName) + ' ' + Math.round(r.right)); });
  return [...new Set(o)].slice(0, 12); }"""
async def main(out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True); url, srv = servir(TMP)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for nom, (W, H), touch in [("tel", (390, 844), True), ("couche", (844, 390), True), ("tablette", (768, 1024), True), ("pc", (1400, 900), False)]:
            ctx = await b.new_context(viewport={"width": W, "height": H}, has_touch=touch); err = []
            pg = await page(ctx, url, err, taille=(W, H)); await remplir(pg, url, TMP, D); await ouvrir(pg)
            for i in range(12): await marquer(pg, 3 + i * 5, 6 + i * 5)
            await pg.wait_for_timeout(8500)
            await pg.fill("#mName", LONG); await pg.keyboard.press("Enter"); await pg.wait_for_timeout(300)
            async def s(n, **k):
                await pg.wait_for_timeout(400); await pg.screenshot(path=str(out / f"{nom}_{n}.png"), **k); d = await pg.evaluate(DEB)
                if d: print(nom, n, "DEBORDE", d)
            await s("1_selection")
            await s("3_selection_nom_long")
            await pg.click("#xBtn"); await s("4_exporter"); await pg.keyboard.press("Escape")
            await pg.click("#tabSum"); await pg.wait_for_timeout(1500); await s("5_compilation")
            try:
                await pg.click("#xBtn"); await pg.wait_for_timeout(200); await pg.click("#xMenu button >> nth=0"); await pg.wait_for_selector("#cmp[open]", timeout=4000); await s("6_calcul"); await pg.keyboard.press("Escape")
            except Exception as e: print("ECHEC calcul", nom, repr(e)[:200])
            await pg.click("#tabReel"); await pg.wait_for_timeout(800)
            for _ in range(3):
                if await pg.locator("#rAdd [data-radd]").count(): await pg.click("#rAdd [data-radd] >> nth=0"); await pg.wait_for_timeout(400)
            await pg.wait_for_timeout(1000); await s("7_reseaux")
            try:
                await pg.click('#rTools [data-rtool="hab"]'); await s("8_reseaux_hab")
            except Exception as e: print("ECHEC hab", nom, repr(e)[:200])
            await pg.click("#tabView"); await pg.wait_for_timeout(300); await pg.click("#helpBtn"); await s("9_aide"); await pg.keyboard.press("Escape")
            print(nom, "erreurs page :", err); await ctx.close()
        await b.close()
    srv.shutdown()
asyncio.run(main(sys.argv[1]))
