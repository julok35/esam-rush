"""Test des rushs avec des images abîmées (« lecture impossible de DJI_..._S.MP4 » sur un fichier que l'écran lit très bien).

Usage : python tests/test_images_abimees.py      (une minute)
Prérequis : ffmpeg, playwright (pip install playwright ; playwright install chromium).
Un rush H.264 de 20 s est abîmé à différents endroits, puis le passage de 5 à 9 s est sorti en extrait brut :
- adresses fausses dans l'index (l'image est intacte, cas des rushs du M30T) : l'extrait est complet, rien n'est signalé ;
- image abîmée après la fin du passage : l'extrait est complet, rien n'est signalé ;
- image abîmée dans le passage : le calcul aboutit et le résultat dit ce qui a été sauté ;
- décodeur du navigateur en panne : les images viennent du lecteur vidéo, à la bonne place et dans le bon sens (téléphone en portrait) ;
- rien de lisible : message clair, avec le fichier et l'endroit.
"""
import asyncio, re, subprocess, sys, tempfile
from pathlib import Path

import outils

NOM = "DJI_20260912143005_0002_S.MP4"
# panne : tout décodeur s'arrête dès la première image ; muet : le lecteur vidéo de secours échoue aussi
PANNE = """(() => { const O = VideoDecoder; window.VideoDecoder = class extends O {
    constructor(o){ super(o); this.ko = o.error; }
    decode(){ if(!window.PANNE) return super.decode(...arguments); if(this.state === "closed") throw new DOMException("closed", "InvalidStateError"); this.close(); setTimeout(() => this.ko(new DOMException("panne simulée", "EncodingError"))); }
    flush(){ return window.PANNE ? Promise.reject(new DOMException("panne simulée", "EncodingError")) : super.flush(); } };
  const c = document.createElement.bind(document); document.createElement = (n, ...a) => { const e = c(n, ...a);
    if(n === "video" && window.MUET) setTimeout(() => e.dispatchEvent(new Event("error"))); return e; }; })()"""

def source(tmp):
    p = tmp / "ok.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=20", "-vf", "scale=out_color_matrix=bt709:out_range=tv",
                    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-c:v", "libx264", "-preset", "veryfast", "-bf", "0",
                    "-pix_fmt", "yuv420p", "-g", "60", str(p)], check=True)
    return p

def abimer(src, out, image):
    """Remplit une image du fichier de zéros, sans toucher au reste (les durées et l'index restent justes)."""
    b = bytearray(src.read_bytes()); pk = outils.sonde(src, "-select_streams", "v", "-show_packets")["packets"][image]
    a, n = int(pk["pos"]), int(pk["size"]); b[a:a + n] = bytes(n); out.write_bytes(b)

async def extrait(b, url, tmp, cas, video, panne=False, muet=False):
    d = tmp / cas; d.mkdir(); f = d / NOM; f.write_bytes(video.read_bytes())
    ctx = await b.new_context(viewport={"width": 1400, "height": 900}); erreurs = []; pg = await outils.page(ctx, url, erreurs, dossier=False)
    await pg.evaluate(PANNE); await pg.set_input_files("#fileIn", str(f)); await pg.wait_for_selector("#view:not([hidden])", timeout=30000); await pg.wait_for_timeout(1000)
    await outils.marquer(pg, 5, 9)
    await pg.click("#tabSum"); await pg.click("#cmpOpen"); await pg.wait_for_timeout(300); await pg.click('#cmpHab [data-k="1"]')
    await pg.evaluate("([p, m]) => { window.PANNE = p; window.MUET = m; }", [panne, muet])
    await pg.click("#cmpGo"); await pg.wait_for_selector("#cmpDone:not([hidden])", timeout=60000)
    info = await pg.inner_text("#cmpInfo"); print(f"{cas} : {info}"); out = None
    if not info.startswith("["):
        async with pg.expect_download() as dl: await pg.click("#cmpSave")
        out = d / "sortie.mp4"; await (await dl.value).save_as(str(out)); outils.lisible(out)
    assert not erreurs, (cas, erreurs)
    await ctx.close(); return info, out

def ressemble(src, out):
    """Écart le plus fort (PSNR minimal, en dB) entre l'extrait et la source à partir de 5 s, image par image."""
    r = subprocess.run(["ffmpeg", "-i", str(out), "-ss", "5", "-t", "4", "-i", str(src), "-lavfi", "[0:v]settb=1/30,setpts=N[a];[1:v]settb=1/30,setpts=N[b];[a][b]psnr=shortest=1", "-f", "null", "-"], capture_output=True, text=True)
    return float(re.search(r"min:([\d.]+|inf)", r.stderr).group(1))

async def tests(tmp):
    from playwright.async_api import async_playwright
    ok = source(tmp); v = {}
    for cas, im in (("apres", 285), ("milieu", 200), ("cle", 180)): v[cas] = tmp / f"{cas}.mp4"; abimer(ok, v[cas], im)
    v["adresses"] = tmp / "adresses.mp4"; outils.fausses_adresses(ok, v["adresses"], {200, 230, 231})
    tel = tmp / "tel.mp4"; subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", "90", "-i", str(ok), "-c", "copy", str(tel)], check=True)
    url, srv = outils.servir(tmp)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        r = dict(zip(("intact", "adresses", "apres", "milieu", "cle", "secours", "portrait", "rien"), await asyncio.gather(
            extrait(b, url, tmp, "intact", ok), extrait(b, url, tmp, "d_adresses", v["adresses"]), extrait(b, url, tmp, "d_apres", v["apres"]), extrait(b, url, tmp, "d_milieu", v["milieu"]), extrait(b, url, tmp, "d_cle", v["cle"]),
            extrait(b, url, tmp, "secours", ok, panne=True), extrait(b, url, tmp, "portrait", tel, panne=True), extrait(b, url, tmp, "rien", ok, panne=True, muet=True))))
        await b.close()
    srv.shutdown()
    for cas in ("intact", "adresses", "apres", "secours", "portrait"):
        info, out = r[cas]; assert out and "abîmées" not in info, (cas, info)
        assert abs(outils.duree(out) - 4) < 0.05, (cas, outils.duree(out))
        q = ressemble(tel if cas == "portrait" else ok, out); print(f"{cas} : PSNR minimal {q} dB"); assert q > 25, (cas, q)
    for cas, reste in (("milieu", 3.33), ("cle", 3)):      # images 200 (6,67 s) et 180 (6 s) : reprise à l'image clé suivante, 8 s
        info, out = r[cas]; assert out and f"Images abîmées sautées dans {NOM}" in info, (cas, info)
        assert 1.9 < outils.duree(out) <= reste, (cas, outils.duree(out))
    assert "lecture impossible de " + NOM + " entre 00:05 et 00:09" in r["rien"][0], r["rien"]
    print("OK,", tmp)

if __name__ == "__main__":
    asyncio.run(tests(Path(tempfile.mkdtemp(prefix="esam_abime_"))))
