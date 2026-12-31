"""États moins courants : passage sensible et nommé, calcul en cours et terminé, accueil avec reprise. Usage : python tests/captures_etats.py SORTIE [tel|pc|tout] [light|dark]"""
import asyncio, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from outils import aller, marquer, ouvrir, page, remplir, rushs, servir
from playwright.async_api import async_playwright
TMP = Path(tempfile.mkdtemp(prefix="esam_captures_"))
D = rushs(TMP)      # faux rushs, fabriqués à chaque lancement
TAILLES = {"tel": (390, 844), "pc": (1400, 900)}
async def run(out, quoi, theme):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    url, srv = servir(TMP)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for nom in (["tel", "pc"] if quoi == "tout" else [quoi]):
            W, H = TAILLES[nom]
            ctx = await b.new_context(viewport={"width": W, "height": H}, color_scheme=theme, has_touch=(nom == "tel"))
            err = []
            async def shot(pg, s, **k):
                await pg.wait_for_timeout(400); await pg.screenshot(path=str(out / f"{nom}_{theme}_{s}.png"), **k)
            async def etape(s, fn):
                try: await fn()
                except Exception as e: print("ECHEC", nom, s, repr(e)[:300])
            pg = await page(ctx, url, err, taille=(W, H))
            await remplir(pg, url, TMP, D); await ouvrir(pg)
            await pg.fill("#mName", "Chien égaré, Belledonne"); await pg.keyboard.press("Enter")
            await marquer(pg, 5, 12)
            async def nommer():
                await pg.click('#inWinBtns [data-wa="name"] >> nth=2'); await shot(pg, "20_bandeau_nomme")
                await pg.click('#inWinBtns [data-wa="desc"]'); await pg.wait_for_timeout(300); await shot(pg, "21_bandeau_ce_quon_voit")
                await pg.fill("#iwDesc", "Le chien couché sous une barre rocheuse"); await pg.keyboard.press("Enter")
            await etape("nommer", nommer)
            await marquer(pg, 40, 47)
            async def sensible():
                await pg.click('#inWinBtns [data-wa="edit"]'); await pg.wait_for_selector("#sheet[open]")
                await pg.click('#sheet .chip:has-text("Visage identifiable")'); await shot(pg, "22_fiche_sensible")
                await pg.click("#shSave")
            await etape("sensible", sensible)
            await pg.wait_for_timeout(9000)
            await shot(pg, "23_selection_sensible", full_page=True)
            await pg.click("#tabSum"); await pg.wait_for_timeout(1500); await shot(pg, "24_compilation_sensible", full_page=True)
            async def calcul():
                await pg.click("#cmpOpen"); await pg.wait_for_selector("#cmp[open]"); await shot(pg, "25_calcul_rappel")
                await pg.click("#cmpGo"); await pg.wait_for_timeout(2500); await shot(pg, "26_calcul_en_cours")
                await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=300000); await shot(pg, "27_calcul_termine")
                await pg.keyboard.press("Escape"); await pg.wait_for_timeout(300)
                if await pg.locator("#cmp[open]").count(): await pg.click("#cmp .sheetbtns .btn >> nth=0")
            await etape("calcul", calcul)
            async def reel():
                await pg.click("#tabReel"); await pg.wait_for_timeout(600); await pg.click("#rAddAll"); await pg.wait_for_timeout(9000); await shot(pg, "28_reseaux_sensible")
            await etape("reel", reel)
            async def accueil():
                await pg.click("#home"); await pg.wait_for_timeout(400)
                if await pg.locator("#toast button").count(): await pg.click("#toast button")
                await pg.wait_for_timeout(1200); await shot(pg, "29_accueil_reprise", full_page=True)
            await etape("accueil", accueil)
            print(nom, "erreurs page :", err)
            await ctx.close()
        await b.close()
    srv.shutdown()
asyncio.run(run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "tout", sys.argv[3] if len(sys.argv) > 3 else "light"))
