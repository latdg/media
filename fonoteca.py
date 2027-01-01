#!/usr/bin/env python3
# =============================================================================
# LA TdG FONOTECA — arxiu permanent dels àudios de «declaracions» (05.11.2026)
#
# El disc dur no deixa llistar carpetes, així que la fonoteca no busca a
# cegues: arxiva NOMÉS els àudios que el publicador ja ha difós (registre.tsv
# de la branca «fitxers»). Entren sols, amb la fitxa que s'omple al publicador.
#
# 07.11.2026: ja no s'afegeixen àudios a mà des de la pàgina La TdG fonoteca
# (abans, amb el nom del fitxer de /xarxes/declaracions/). Del catàleg
# (dades/fonoteca.json de latdg/tauler) només es llegeixen els eliminats.
#
# Per a cada àudio que encara no té: el baixa del disc dur, el comprimeix per
# a veu (MP3 mono, volum igualat a -16 LUFS) i el desa a la carpeta de sortida
# amb l'inventari (inventari.json): durada, mida i data.
#
# Aquí no s'esborra mai res. L'adreça del disc dur i les credencials arriben
# com a secrets i no s'escriuen MAI als registres (tot passa per «amaga()»).
# =============================================================================
import array, json, os, re, subprocess, sys, time, unicodedata
import urllib.parse, urllib.request, base64
from email.utils import parsedate_to_datetime

CATALEG_URL = "https://raw.githubusercontent.com/latdg/tauler/main/dades/fonoteca.json"
CARPETA = "declaracions/"

BASE = re.sub(r"[\r\n\t \"'`<>]", "", os.environ.get("MEDIA_SERVER_BASE", ""))
if BASE and not BASE.startswith(("http://", "https://")):
    BASE = "http://" + BASE
if not BASE.endswith("/"):
    BASE += "/"
USUARI = os.environ.get("MEDIA_SERVER_USER", "")
CONTRA = os.environ.get("MEDIA_SERVER_PASSWORD", "")
AUTH = "Basic " + base64.b64encode((USUARI + ":" + CONTRA).encode()).decode()
_parts = urllib.parse.urlsplit(BASE)
LOCAL_NOM, _, LOCAL_CAMI = os.environ.get("FONOTECA_LOCAL", "").partition("|")
LOCAL_CAMI = os.path.abspath(LOCAL_CAMI) if LOCAL_CAMI else ""


def amaga(text):
    t = str(text)
    for h in (_parts.netloc, _parts.hostname):
        if h:
            t = t.replace(h, "[disc]")
    return t


def url_de(nom):
    return BASE + urllib.parse.quote(CARPETA + nom)


def capcalera(url):
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"Authorization": AUTH, "User-Agent": "LaTdG-fonoteca/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            lm = r.headers.get("Last-Modified")
            return True, (parsedate_to_datetime(lm).strftime("%Y-%m-%d") if lm else "")
    except urllib.error.HTTPError as e:
        return (e.code != 404), ""
    except Exception:
        return True, ""


def data_del_nom(nom):
    """20261103evigo.mp3 → 2026-11-03 (també 2026-11-03… i 03.11.2026…)."""
    m = re.search(r"(20\d\d)[-_.]?([01]\d)[-_.]?([0-3]\d)", nom)
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31:
        return "%s-%s-%s" % m.groups()
    m = re.search(r"([0-3]\d)[-_.]([01]\d)[-_.](20\d\d)", nom)
    if m and 1 <= int(m.group(2)) <= 12:
        return "%s-%s-%s" % (m.group(3), m.group(2), m.group(1))
    return ""


def slug(text):
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:80] or "audio"


def durada(fitxer):
    try:
        s = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", fitxer],
                           capture_output=True, text=True, timeout=60).stdout.strip()
        return int(float(s))
    except Exception:
        return 0


XIFRES = "0123456789abcdefghijklmnopqrstuvwxyz"


def ona_de(fitxer, barres=240):
    """01.01.2027: forma d'ona de l'àudio per al reproductor: un text de
    «barres» caràcters de 0 (silenci) a z (fort). Es llegeix a trossos, perquè
    els àudios de més d'una hora no omplin la memòria. Torna també el volum de
    cada instant (20 caràcters per segon), que és el que fa moure l'ona mentre
    sona. ("", "") si no es pot fer."""
    try:
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", fitxer, "-vn", "-ac", "1", "-ar", "4000", "-f", "s16le", "-"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        pics = []
        while True:
            tros = p.stdout.read(400)  # 200 mostres = 50 ms
            if len(tros) < 2:
                break
            m = array.array("h", tros[:len(tros) // 2 * 2])
            pics.append(max(max(m), -min(m)))
        if p.wait() != 0 or not pics:
            return "", ""
        mitjanes = []
        for i in range(barres):
            a = i * len(pics) // barres
            b = max(a + 1, (i + 1) * len(pics) // barres)
            mitjanes.append(sum(pics[a:b]) / (b - a))
        sostre = sorted(mitjanes)[int(barres * 0.98)] or 1
        fort = sorted(pics)[int((len(pics) - 1) * 0.98)] or 1
        return ("".join(XIFRES[min(35, round(35 * v / sostre))] for v in mitjanes),
                "".join(XIFRES[min(35, round(35 * v / fort))] for v in pics))
    except Exception:
        return "", ""


def demanats(registre):
    """Noms de fitxer que han d'entrar a la fonoteca (els que ha difós el
    publicador), i els eliminats a la pàgina. Si no es pot llegir el catàleg,
    eliminats és None (llavors no s'esborra res)."""
    noms, eliminats = [], set()
    try:
        with urllib.request.urlopen(CATALEG_URL + "?t=%d" % time.time(), timeout=30) as r:
            for a in json.load(r).get("audios", []):
                nom = (a.get("fitxer") or "").strip().split("/")[-1]
                if not nom:
                    continue
                # 07.11.2026: les fitxes del catàleg ja no fan entrar cap àudio.
                if a.get("eliminat"):
                    eliminats.add(nom)
    except Exception as e:
        print("⚠️ No s'ha pogut llegir el catàleg de la fonoteca:", e)
        eliminats = None
    if registre and os.path.exists(registre):
        for linia in open(registre, encoding="utf-8"):
            parts = linia.rstrip("\n").split("\t")
            if len(parts) > 1 and parts[1].startswith("a/"):
                noms.append(parts[1][2:])
    vist, sortida = set(), []
    for n in noms:
        if n and n not in vist and not (eliminats and n in eliminats):
            vist.add(n)
            sortida.append(n)
    return sortida, eliminats


def kbps_de(fitxer):
    """Kbps d'un MP3 (0 si no es pot saber)."""
    try:
        s = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=bit_rate", "-of", "default=nw=1:nk=1", fitxer],
                           capture_output=True, text=True, timeout=60).stdout.strip()
        return int(s) // 1000
    except Exception:
        return 0


def arxiva(sortida, registre, max_minuts, kbps):
    os.makedirs(sortida, exist_ok=True)
    cami_inv = os.path.join(sortida, "inventari.json")
    inv = {"audios": []}
    if os.path.exists(cami_inv):
        inv = json.load(open(cami_inv, encoding="utf-8"))
    per_nom = {a["fitxer_original"]: a for a in inv["audios"]}
    ids = {a["id"] for a in inv["audios"]}
    no_trobats = []
    inici, nous = time.time(), 0
    noms, eliminats = demanats(registre)

    # 05.11.2026: àudios eliminats a la pàgina. Es treu la còpia de la
    # fonoteca (GitHub); l'original del disc dur NO es toca mai.
    if eliminats is not None:
        for nom in sorted(eliminats):
            a = per_nom.pop(nom, None)
            if a:
                for f in (a["fitxer"], a["id"] + ".ona.txt"):
                    try:
                        os.remove(os.path.join(sortida, f))
                    except FileNotFoundError:
                        pass
                inv["audios"] = [x for x in inv["audios"] if x["fitxer_original"] != nom]
                print("🗑️ Eliminat de la fonoteca:", nom, "(l'original del disc dur es manté)")
        inv["eliminats"] = sorted(eliminats)

    for nom in noms:
        if nom in per_nom:
            continue
        if time.time() - inici > max_minuts * 60:
            print("⏱️ Límit de temps d'aquesta passada; la resta, a la propera.")
            break
        base_id = slug(nom.rsplit(".", 1)[0])
        ident, n = base_id, 2
        while ident in ids:
            ident, n = "%s-%d" % (base_id, n), n + 1
        desti = os.path.join(sortida, ident + ".mp3")

        # 18.11.2026: si el publicador ja té el MP3 (branca «fitxers», carpeta a/),
        # es copia tal qual: ja està comprimit i amb el volum igualat, i entra al
        # moment. Només si té menys qualitat que la de la fonoteca (àudios molt
        # llargs) o ja no hi és (passats 60 dies) es recodifica l'original del disc dur.
        publicat = os.path.join(os.path.dirname(registre or ""), "a", nom)
        # (marge de 2 kbps: ffprobe calcula el bitrate per mida i durada i pot donar 47 en un de 48)
        if nom.lower().endswith(".mp3") and os.path.isfile(publicat) and kbps_de(publicat) >= kbps - 2:
            print("➕", nom, "(còpia del MP3 del publicador)")
            subprocess.run(["cp", publicat, "original"], check=True)
            subprocess.run(["cp", publicat, desti], check=True)
            data_fitxer = ""
        else:
            # 18.11.2026: si el publicador ja té l'original baixat (FONOTECA_LOCAL=nom|camí),
            # es fa servir aquest i no es torna a baixar del disc dur.
            if LOCAL_NOM == nom and os.path.isfile(LOCAL_CAMI):
                print("➕", nom, "(àudio llarg: versió de la fonoteca a partir de l'original)")
                subprocess.run(["cp", LOCAL_CAMI, "original"], check=True)
                data_fitxer = ""
            else:
                url = url_de(nom)
                existeix, data_fitxer = capcalera(url)
                if not existeix:
                    no_trobats.append(nom)
                    continue
                print("➕", nom)
                try:
                    subprocess.run(["curl", "-fsS", "--retry", "3", "--max-time", "1800", "-u", USUARI + ":" + CONTRA, "-o", "original", url],
                                   check=True, stderr=subprocess.DEVNULL)
                except Exception:
                    print("   ⚠️ No s'ha pogut baixar; es tornarà a provar a la propera passada.")
                    continue
            ordre = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", "original", "-vn",
                     "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ac", "1", "-ar", "44100",
                     "-c:a", "libmp3lame", "-b:a", "%dk" % kbps, desti]
            if subprocess.run(ordre).returncode != 0:
                del ordre[8:10]
                if subprocess.run(ordre).returncode != 0:
                    print("   ⚠️ ffmpeg no l'ha pogut convertir.")
                    continue
        entrada = {
            "id": ident,
            "fitxer_original": nom,
            "fitxer": ident + ".mp3",
            "durada": durada("original") or durada(desti),
            "mida": os.path.getsize(desti),
            "data": data_del_nom(nom) or data_fitxer,
            "afegit": time.strftime("%Y-%m-%d"),
        }
        os.remove("original")
        inv["audios"].append(entrada)
        per_nom[nom] = entrada
        ids.add(ident)
        nous += 1
        print("   ✅ %s · %d:%02d · %.1f MB" % (entrada["fitxer"], entrada["durada"] // 60, entrada["durada"] % 60, entrada["mida"] / 1048576))

    # 01.01.2027: forma d'ona dels àudios que encara no la tenen (un sol cop per àudio).
    for a in inv["audios"]:
        cami = os.path.join(sortida, a["fitxer"])
        cami_mov = os.path.join(sortida, a["id"] + ".ona.txt")
        if (not a.get("ona") or not os.path.isfile(cami_mov)) and os.path.isfile(cami):
            ona, moviment = ona_de(cami)
            if ona:
                a["ona"] = ona
                with open(cami_mov, "w") as f:
                    f.write(moviment)
                print("〰️ Forma d'ona:", a["fitxer"])

    inv["no_trobats"] = no_trobats
    inv["total_mb"] = round(sum(a["mida"] for a in inv["audios"]) / 1048576, 1)
    inv["audios"].sort(key=lambda a: (a.get("data") or "", a["id"]), reverse=True)
    if nous or "actualitzat" not in inv:
        inv["actualitzat"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    json.dump(inv, open(cami_inv, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if no_trobats:
        print("🔎 No són a /xarxes/declaracions/:", ", ".join(no_trobats))
    print("Nous: %d · A la fonoteca: %d àudios, %.1f MB" % (nous, len(inv["audios"]), inv["total_mb"]))
    if inv["total_mb"] > 850:
        print("::warning::La fonoteca ja ocupa %.0f MB (GitHub Pages admet fins a 1 GB)." % inv["total_mb"])
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
        f.write("nous=%d\n" % nous)


if __name__ == "__main__":
    if not BASE.strip("/"):
        sys.exit("Falta MEDIA_SERVER_BASE")
    arxiva(os.environ.get("FONOTECA_SORTIDA", "fono/f"), os.environ.get("FONOTECA_REGISTRE", ""),
           int(os.environ.get("FONOTECA_MAX_MINUTS", "300")), int(os.environ.get("FONOTECA_KBPS", "48")))
