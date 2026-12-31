"""Captures d'écran de l'appli dans ses états principaux. Usage : python tests/captures.py DOSSIER_SORTIE [tel|pc|tout] [light|dark] [etats,...]"""
import asyncio, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from outils import aller, marquer, ouvrir, page, remplir, rushs, servir
from playwright.async_api import async_playwright

TMP = Path(tempfile.mkdtemp(prefix="esam_captures_"))
D = rushs(TMP)      # faux rushs, fabriqués à chaque lancement
TAILLES = {"tel": (390, 844), "pc": (1400, 900), "petit": (360, 740), "moyen": (1100, 800), "large": (1920, 1080)}

async def prep(pg):
    """Trois passages et un repère, avec noms, sensibilité, description."""
    await marquer(pg, 5, 22); await marquer(pg, 40, 58)
    await aller(pg, 70); await pg.click("#mkP")
    if await pg.is_visible("#sheet"): await pg.click("#shSave")
    await pg.wait_for_timeout(300)
    await pg.evaluate("""() => { const e = window.ESAM_TEST && ESAM_TEST.etat && ESAM_TEST.etat(); }""")

async def run(out, quoi, theme, etats):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    url, srv = servir(TMP)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for nom in (["tel", "pc"] if quoi == "tout" else [quoi]):
            W, H = TAILLES[nom]
            ctx = await b.new_context(viewport={"width": W, "height": H}, color_scheme=theme, has_touch=(nom in ("tel", "petit")), device_scale_factor=1)
            err = []
            async def shot(pg, s, **k):
                if etats and s not in etats: return
                await pg.wait_for_timeout(350); await pg.screenshot(path=str(out / f"{nom}_{theme}_{s}.png"), **k)
            async def etape(s, fn):
                try: await fn()
                except Exception as e: print("ECHEC", nom, s, repr(e)[:300])
            pg = await page(ctx, url, err, taille=(W, H))
            await pg.wait_for_timeout(600); await shot(pg, "01_accueil", full_page=True)
            await remplir(pg, url, TMP, D); await ouvrir(pg)
            await shot(pg, "02_selection_vide")
            await prep(pg)
            await shot(pg, "03_selection", full_page=True)
            async def fiche():
                await pg.click(".mh >> nth=0"); await pg.wait_for_selector("#sheet[open]"); await shot(pg, "04_fiche")
                await pg.evaluate("document.querySelector('#sheet .sheetin, #sheet').scrollTo(0, 9999)"); await shot(pg, "04b_fiche_bas")
                await pg.click("#shSave")
            await etape("fiche", fiche)
            async def exporter():
                await pg.click("#xBtn"); await shot(pg, "05_exporter"); await pg.keyboard.press("Escape")
            await etape("exporter", exporter)
            async def compilation():
                await pg.click("#tabSum"); await pg.wait_for_timeout(1500); await shot(pg, "06_compilation", full_page=True)
            await etape("compilation", compilation)
            async def fx():
                await pg.click("#list [data-fx] >> nth=0"); await pg.wait_for_selector("#fx[open]"); await pg.wait_for_timeout(1200); await shot(pg, "07_retouches")
                await pg.click("#fxDone")
            await etape("fx", fx)
            async def cmp():
                await pg.click("#xBtn"); await pg.wait_for_timeout(200); await pg.click("#xMenu button >> nth=0"); await pg.wait_for_selector("#cmp[open]", timeout=4000); await shot(pg, "08_calcul")
                await pg.keyboard.press("Escape")
            await etape("cmp", cmp)
            async def reel():
                await pg.click("#tabReel"); await pg.wait_for_timeout(800); await shot(pg, "09_reseaux_vide")
                for _ in range(2):
                    if await pg.locator("#rAdd [data-radd]").count(): await pg.click("#rAdd [data-radd] >> nth=0"); await pg.wait_for_timeout(400)
                await pg.wait_for_timeout(1200); await shot(pg, "10_reseaux")
                for t in ["seq", "cadre", "elems", "vit", "col", "hab"]:
                    try:
                        bt = pg.locator(f'#rTools [data-rtool="{t}"]')
                        if await bt.get_attribute("aria-selected") != "true" and await bt.get_attribute("aria-pressed") != "true": await bt.click()
                        await pg.wait_for_timeout(500); await shot(pg, f"11_reseaux_{t}")
                    except Exception as e: print("ECHEC outil", t, repr(e)[:200])
            await etape("reel", reel)
            async def aide():
                await pg.click("#tabView"); await pg.wait_for_timeout(300)
                await pg.evaluate("document.querySelector('#helpBtn, [data-help], #ver') && (document.querySelector('#helpBtn') || document.querySelector('#ver')).click()")
                await pg.wait_for_timeout(400); await shot(pg, "12_aide"); await pg.keyboard.press("Escape")
            await etape("aide", aide)
            print(nom, "erreurs page :", err)
            await ctx.close()
        await b.close()
    srv.shutdown()

if __name__ == "__main__":
    a = sys.argv[1:]
    asyncio.run(run(a[0], a[1] if len(a) > 1 else "tout", a[2] if len(a) > 2 else "light", set(a[3].split(",")) if len(a) > 3 else None))
