"""Outils communs aux tests : petit serveur web, faux dossier de rushs dans le navigateur, lecture des fichiers produits.

Les tests ouvrent l'appli comme sur le site, dans le Chromium de Playwright. Le sélecteur de dossier ne se pilote pas : il rend
un dossier du stockage privé du navigateur (OPFS), rempli avec les faux rushs, où l'appli lit et écrit comme dans un vrai dossier.
"""
import http.server, json, subprocess, sys, threading, urllib.parse
from pathlib import Path

ICI = Path(__file__).resolve().parent; RACINE = ICI.parent
IV = "2026-09-12 Chien egare Belledonne"

def servir(tmp):
    """Sert l'appli à la racine et le dossier tmp sous /_tmp/ (GET lit, POST écrit) ; rend l'adresse et le serveur."""
    tmp = Path(tmp).resolve()
    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
        def translate_path(self, path):
            p = urllib.parse.unquote(urllib.parse.urlsplit(path).path).lstrip("/")
            return str(tmp / p[5:] if p.startswith("_tmp/") else RACINE / p)
        def do_POST(self):
            f = Path(self.translate_path(self.path)); f.parent.mkdir(parents=True, exist_ok=True); reste = int(self.headers["Content-Length"])
            with open(f, "wb") as o:
                while reste: b = self.rfile.read(min(1 << 20, reste)); o.write(b); reste -= len(b)
            self.send_response(204); self.end_headers()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}", srv

def rushs(tmp, *options):
    """Faux rushs en VP9 (lus par tous les Chromium) ; rend le dossier de l'intervention."""
    subprocess.run([sys.executable, str(ICI / "fabriquer_rushs.py"), str(Path(tmp) / "rushs"), "--vp9", *options], check=True, stdout=subprocess.DEVNULL)
    return Path(tmp) / "rushs" / IV

CHOIX_DOSSIER = "window.showDirectoryPicker = async () => (await navigator.storage.getDirectory()).getDirectoryHandle(%s, {create:true});" % json.dumps(IV)

async def page(ctx, url, erreurs, dossier=True, taille=None):
    """Nouvelle page de l'appli ; dossier : le sélecteur de dossier rend le faux dossier de l'intervention."""
    pg = await ctx.new_page(); pg.on("pageerror", lambda e: erreurs.append(str(e)))
    if taille: await pg.set_viewport_size({"width": taille[0], "height": taille[1]})
    if dossier: await pg.add_init_script(CHOIX_DOSSIER)
    await pg.goto(url + "/index.html"); return pg

async def remplir(pg, url, tmp, d):
    """Copie le dossier d (sous tmp) dans le faux dossier du navigateur."""
    noms = [f.relative_to(d).as_posix() for f in sorted(d.rglob("*")) if f.is_file()]
    base = f"{url}/_tmp/{urllib.parse.quote(d.relative_to(tmp).as_posix())}/"
    await pg.evaluate("""async ([base, noms]) => { const racine = await window.showDirectoryPicker();
      for(const n of noms){ const p = n.split("/"); let dir = racine; for(const x of p.slice(0, -1)) dir = await dir.getDirectoryHandle(x, {create:true});
        const w = await (await dir.getFileHandle(p[p.length - 1], {create:true})).createWritable();
        await w.write(await (await fetch(base + p.map(encodeURIComponent).join("/"))).blob()); await w.close(); } }""", [base, noms])

async def ouvrir(pg):
    """Ouvre le faux dossier et attend l'étape Sélection."""
    await pg.click("#dirOpen"); await pg.wait_for_selector("#view:not([hidden])", timeout=60000); await pg.wait_for_timeout(1200)

async def contenu(pg):
    """Fichiers du faux dossier : {chemin : taille}."""
    return await pg.evaluate("""async () => { const out = {}; async function lire(d, pre){ for await(const e of d.values()){
        if(e.kind === "directory") await lire(e, pre + e.name + "/"); else out[pre + e.name] = (await e.getFile()).size; } }
      await lire(await window.showDirectoryPicker(), ""); return out; }""")

async def sortir(pg, url, tmp, noms, dest="sorties"):
    """Copie des fichiers du faux dossier vers tmp/dest ; rend leurs chemins."""
    await pg.evaluate("""async ([base, noms]) => { for(const n of noms){ const p = n.split("/"); let dir = await window.showDirectoryPicker();
        for(const x of p.slice(0, -1)) dir = await dir.getDirectoryHandle(x);
        await fetch(base + p.map(encodeURIComponent).join("/"), {method:"POST", body:await (await dir.getFileHandle(p[p.length - 1])).getFile()}); } }""",
        [f"{url}/_tmp/{dest}/", list(noms)])
    return [Path(tmp) / dest / n for n in noms]

async def texte(pg, nom):
    return await pg.evaluate("async n => (await (await (await window.showDirectoryPicker()).getFileHandle(n)).getFile()).text()", nom)

async def garde(pg):
    """État gardé dans le navigateur ({maj, markers, meta, offsets}) : le plus récent."""
    return await pg.evaluate("""() => Object.keys(localStorage).filter(k => k.indexOf("esam-derush:") === 0).map(k => JSON.parse(localStorage.getItem(k)))
      .sort((a, b) => (b.maj || 0) - (a.maj || 0))[0] || null""")

async def aller(pg, t):
    """Place la tête de lecture à t secondes de la première vidéo et attend l'image."""
    await pg.evaluate("t => { document.querySelector('#v').currentTime = t; }", t)
    await pg.wait_for_function("t => { const v = document.querySelector('#v'); return !v.seeking && Math.abs(v.currentTime - t) < 0.2; }", arg=t); await pg.wait_for_timeout(300)

async def marquer(pg, a, z):
    for t, b in ((a, "#mkS"), (z, "#mkE")): await aller(pg, t); await pg.click(b)
    if await pg.is_visible("#sheet"): await pg.click("#shSave")
    await pg.wait_for_timeout(200)

def sonde(p, *args):
    r = subprocess.run(["ffprobe", "-v", "error", *(args or ("-show_format", "-show_streams", "-show_chapters")), "-of", "json", str(p)], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)

def duree(p): return float(sonde(p, "-show_format")["format"]["duration"])

def lisible(p):
    """Le fichier se décode en entier sans la moindre erreur."""
    # base de temps du fichier : un ralenti a une cadence variable, que ffmpeg arrondirait
    err = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-map", "0:v", "-map", "0:a?", "-fps_mode", "passthrough", "-enc_time_base:v", "demux", "-f", "null", "-"], capture_output=True, text=True).stderr
    assert not err, (Path(p).name, err[:500])

def fausses_adresses(src, out, images):
    """Copie un MP4 (une seule piste, index à la fin) avec une adresse par image, et met à 0 celles des images données :
    défaut vu sur des rushs du M30T, où l'image elle-même est intacte."""
    pos = [int(x["pos"]) for x in sonde(src, "-show_packets")["packets"]]
    b = Path(src).read_bytes(); u = lambda n: int(n).to_bytes(4, "big")
    def refaire(d):
        s, i = b"", 0
        while i < len(d):
            n = int.from_bytes(d[i:i + 4], "big"); t, c = d[i + 4:i + 8], d[i + 8:i + n]; i += n
            if t in (b"trak", b"mdia", b"minf", b"stbl"): c = refaire(c)
            elif t == b"stsc": c = bytes(4) + u(1) + u(1) + u(1) + u(1)
            elif t == b"stco": c = bytes(4) + u(len(pos)) + b"".join(u(0 if k in images else p) for k, p in enumerate(pos))
            s += u(len(c) + 8) + t + c
        return s
    m = b.rindex(b"moov") - 4; assert m > max(pos), "index attendu à la fin"
    c = refaire(b[m + 8:]); Path(out).write_bytes(b[:m] + u(len(c) + 8) + b"moov" + c)

def boites(p):
    """Types des boîtes d'un MP4, dans l'ordre du fichier."""
    out, pos, n = [], 0, Path(p).stat().st_size
    with open(p, "rb") as f:
        while pos + 8 <= n:
            f.seek(pos); h = f.read(16); t = int.from_bytes(h[:4], "big"); out.append(h[4:8].decode("latin1"))
            pos += int.from_bytes(h[8:16], "big") if t == 1 else t or n - pos
    return out
