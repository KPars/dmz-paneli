"""DMZ Paneli: depo ekran görüntüsünü okur, hangi yükseltmeye ne kaldığını gösterir.
Oyuna dokunmaz; sadece panoya, ekran görüntüsü klasörüne ya da panele bırakılan resme bakar. Resimler bu bilgisayardan çıkmaz."""
import base64, ctypes, io, json, os, queue, re, secrets, subprocess, sys, threading, time, traceback, urllib.error, urllib.request, webbrowser, winsound
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KOK = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.path.insert(0, str(KOK))
import numpy as np
from PIL import Image, ImageGrab
import tanima

SURUM = "1.1"
EV = Path(os.environ.get("DMZ_EV") or Path.home() / ".dmz_panel")
EV.mkdir(parents=True, exist_ok=True)
VERI = json.loads((KOK / "yukseltmeler.json").read_text(encoding="utf-8"))
AILE = {f["k"]: f for f in VERI["aile"]}
MALZEME = VERI["nadir"]
NADIR = dict(zip(tanima.AD, (int(x) for x in tanima.NAD)))
ROMA = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI"]
API = "https://mantledb.sh/v2"


def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


SLUG = {slug(n): n for n in MALZEME}


def tam(v):
    try:
        return max(0, min(9999, int(v)))
    except (TypeError, ValueError):
        return 0


def up_ad(k, i):
    f = AILE[k]
    return f["ad"] + (f" {ROMA[i]}" if len(f["sev"]) > 1 else "")


class Durum:
    """Panelin hafızası. Her değişiklik diske yazılır, sürüm artar, arayüz yenilenir."""

    def __init__(self):
        self.k = threading.RLock()
        self.surum = 1
        self.sev = {k: 0 for k in AILE}
        self.var = {}
        self.depo = None            # {'kutu': [...], 'okunan': n, 'esya': (dolu, kap), 't': zaman}
        self.onceki = None          # son okumadan önceki hali (geri al)
        self.sahne = None           # birleştirme için son taramanın satırları (diske yazılmaz)
        self.ses = True
        self.site = None            # {'ns':..., 'belge':..., 'adres':...} yalnızca liste sahibinde
        self.mesaj = {"no": 0, "yazi": "", "tur": "", "alt": []}
        self.net = ""
        self.calisiyor = False
        self.oku()

    def oku(self):
        try:
            d = json.loads((EV / "durum.json").read_text(encoding="utf-8"))
            self.sev.update({k: min(tam(v), len(AILE[k]["sev"])) for k, v in d.get("sev", {}).items() if k in AILE})
            self.var = {n: tam(v) for n, v in d.get("var", {}).items() if n in MALZEME}
            self.depo, self.ses = d.get("depo"), bool(d.get("ses", True))
        except (OSError, ValueError, KeyError, AttributeError):
            pass
        try:
            s = json.loads((EV / "site.json").read_text(encoding="utf-8"))
            self.site = s if s.get("ns") and s.get("belge") else None
        except (OSError, ValueError, AttributeError):
            pass

    def degisti(self, kaydet=True):
        self.surum += 1
        if kaydet:
            g = EV / "durum.json.yeni"
            g.write_text(json.dumps({"sev": self.sev, "var": self.var, "depo": self.depo, "ses": self.ses}, ensure_ascii=False), encoding="utf-8")
            os.replace(g, EV / "durum.json")

    def soyle(self, yazi, tur="tamam", alt=()):
        with self.k:
            self.mesaj = {"no": self.mesaj["no"] + 1, "yazi": yazi, "tur": tur, "alt": list(alt)}
            self.surum += 1

    def json(self):
        with self.k:
            return {"surum": self.surum, "sev": self.sev, "var": self.var, "depo": self.depo, "ses": self.ses, "mesaj": self.mesaj, "net": self.net,
                    "site": self.site.get("adres") if self.site else None, "calisiyor": self.calisiyor, "bekleyen": bekleyen(), "geri": self.onceki is not None}


D = Durum()
KUYRUK = queue.Queue()


def bekleyen():
    return KUYRUK.qsize()


# ---------------------------------------------------------------- depo taraması
def _ayni(a, b):
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x["s"] != y["s"] or x["renk"] != y["renk"] or x["ad"] != y["ad"]:
            return False
        if x["adet"] != y["adet"] and None not in (x["adet"], y["adet"]) and -1 not in (x["adet"], y["adet"]):
            return False
        if x["ad"] is None and float(x["iz"] @ y["iz"]) < .85:
            return False
    return True


def birlestir(eski, yeni):
    """Kaydırılmış iki görüntüyü ortak satırlarından ekler. Ortak satır yoksa None"""
    en = None
    for k in range(-len(yeni) + 1, len(eski)):           # yeni[0], eski[k] hizasında
        a, b = max(0, k), min(len(eski), k + len(yeni))
        ortak = b - a
        if ortak < 1 or not all(_ayni(eski[i], yeni[i - k]) for i in range(a, b)):
            continue
        if ortak < 2 and sum(len(eski[i]) for i in range(a, b)) < 4 and ortak < min(len(eski), len(yeni)):
            continue                                       # tek yarım satır tesadüf olabilir
        if en is None or ortak > en[0]:
            en = (ortak, k)
    if en is None:
        return None
    k = en[1]
    return yeni[:max(0, -k)] + eski + yeni[max(0, len(eski) - k):] if k < 0 else eski + yeni[len(eski) - k:]


def kirp(im, kutu):
    x, y, w = kutu
    c = im.crop((round(x), round(y), round(x + w), round(y + w))).resize((88, 88), Image.LANCZOS)
    b = io.BytesIO()
    c.save(b, "JPEG", quality=86)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def ogrenilen():
    """Kullanıcının adını söylediği eşyalar: tanıma verisine eklenir"""
    try:
        return json.loads((EV / "ogrenilen.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def ogren_uygula(satirlar):
    og = [(o["ad"], o["renk"], np.array(o["iz"])) for o in ogrenilen()]
    for r in satirlar:
        for k in r:
            if k["ad"] is None:
                e = max(((float(iz @ k["iz"]), ad) for ad, renk, iz in og if renk == k["renk"]), default=(0, None))
                if e[0] > .8:
                    k["ad"] = e[1]


def depo_isle(im, r):
    sat = r["satir"]
    ogren_uygula(sat)
    for l in sat:
        for k in l:
            k["resim"] = kirp(im, k["kutu"])
    with D.k:
        s, ek = D.sahne, False
        say = lambda q: sum(len(l) for l in q)
        if s and time.time() - s["t"] < 900 and (s["esya"] == r["esya"] or None in (s["esya"], r["esya"])):
            b = birlestir(s["satir"], sat)
            if b is None and s["esya"] and say(s["satir"]) + say(sat) <= s["esya"][0]:
                b = sat + s["satir"] if r["silah"] else s["satir"] + sat      # arada satır atlanmış olabilir, sayı tutmazsa söylenir
            if b is not None and not (s["esya"] and say(b) > s["esya"][0]):
                sat, ek = b, True
        esya = r["esya"] or (s["esya"] if s and ek else None)
        if not ek:
            D.onceki = {"var": dict(D.var), "depo": D.depo}
        D.sahne = {"satir": sat, "esya": esya, "t": time.time()}
        depo_yaz()
        o, top = D.depo["okunan"], esya[0] if esya else None
        bos = D.depo["adetsiz"]
        yama = {n: D.var.get(n, 0) for n in MALZEME if (n in D.depo["gorulen"] or D.depo["tam"]) and n not in bos}
        D.degisti()
    alt = []
    if top and o < top:
        alt.append(f"{o} / {top} eşya okundu. Depoda aşağı kaydırıp bir görüntü daha al.")
    if bos:
        alt.append("Sayısı okunamadı, elle gir: " + ", ".join(bos))
    if D.depo["taninmayan"]:
        alt.append(f"{D.depo['taninmayan']} eşya tanınmadı. Depoda üstüne tıklayıp adını seçebilirsin.")
    D.soyle("Depo tamam, bütün eşyalar okundu" if top and o >= top else "Depo görüntüsü eklendi" if ek else "Depo görüntüsü okundu", "eksik" if alt else "tamam", alt)
    SITE.gonder({"h_" + slug(n): v for n, v in yama.items()})
    return not alt


def depo_yaz():
    """Sahnedeki satırlardan toplamları ve gösterilecek kutuları çıkarır"""
    s = D.sahne
    kutu, sira, adetsiz, bilinmeyen = {}, [], [], 0
    for l in s["satir"]:
        for k in l:
            a = k["ad"] or f"?{len(sira)}"
            if k["ad"] is None:
                bilinmeyen += 1
            if a not in kutu:
                kutu[a] = {"ad": k["ad"], "renk": k["renk"], "adet": 0, "yigin": 0, "resim": k["resim"], "mal": k["ad"] in MALZEME, "no": len(sira)}
                if k["ad"] is None:
                    kutu[a]["iz"] = [round(float(v), 4) for v in k["iz"]]
                sira.append(a)
            q = k["adet"]
            if (q is None or q < 0) and k["ad"] in MALZEME:
                if k["ad"] not in adetsiz:
                    adetsiz.append(k["ad"])
                q = 0
            kutu[a]["adet"] += q if q and q > 0 else (0 if k["ad"] in MALZEME else 1)
            kutu[a]["yigin"] += 1
    n = sum(len(l) for l in s["satir"])
    tamam = bool(s["esya"]) and n == s["esya"][0]
    gor = [a for a in sira if a in MALZEME]
    for a in gor:
        if a not in adetsiz:                    # sayısı okunamayanda eski bilgi kalır
            D.var[a] = kutu[a]["adet"]
    if tamam:
        for a in MALZEME:
            if a not in gor:
                D.var[a] = 0
    D.depo = {"kutu": [kutu[a] for a in sira], "okunan": n, "esya": s["esya"], "t": int(time.time() * 1000), "tam": tamam, "gorulen": gor, "adetsiz": adetsiz, "taninmayan": bilinmeyen}


def site_sev(k):
    """Ortak listede bu yükseltmenin yalnızca sıradaki seviyesi görünsün"""
    return {f"u_{k}{i + 1}": 1 if i == D.sev[k] else None for i in range(len(AILE[k]["sev"]))}


def fob_isle(im):
    """3D Printer > Upgrades ekranı: soldaki listeden seviyeler, sağdaki tariften sayılar. None: o ekran değil"""
    try:
        import okuma
        r, l = okuma.oku(im), okuma.liste_oku(im)
    except (ImportError, OSError, RuntimeError):
        return None
    if not r and not l:
        return None
    yama, alt, elle = {}, [], []
    with D.k:
        once = {"var": dict(D.var), "depo": D.depo, "sev": dict(D.sev)}
        sev = dict(l["sev"]) if l else {}
        if r:
            for n, v in r["sayi"].items():
                if D.var.get(n, 0) != v:
                    alt.append(f"{n}: {D.var.get(n, 0)} → {v}")
                D.var[n] = v
                yama["h_" + slug(n)] = v
            if r["up"]:
                k, i = re.match(r"([a-z]+)(\d+)", r["up"]).groups()
                sev[k] = int(i) - 1
            elle += r["okunamadi"]
        degisen = [k for k in AILE if k in sev and sev[k] != D.sev[k]]
        for k in sev:
            D.sev[k] = sev[k]
            yama |= site_sev(k)
        for k in degisen:
            alt.append(f"{up_ad(k, sev[k])} sırada" if sev[k] < len(AILE[k]["sev"]) else f"{AILE[k]['ad']} bitti")
        if degisen:
            D.sahne = None                      # yükseltme malzeme harcar: eski depo görüntüsüyle birleştirme
            D.onceki = once
        D.degisti()
    if l:
        elle += [a for a in l["okunamadi"] if not (r and r["up"] and AILE[re.match("[a-z]+", r["up"])[0]]["ad"] == a)]
    if elle:
        alt.append("Okunamadı, elle gir: " + ", ".join(elle))
    if degisen and not r:
        alt.append("Malzeme sayıları için deponun da görüntüsünü al.")
    D.soyle(f"{r['ad']} okundu" if r else "Yükseltme listesi okundu", "eksik" if elle else "tamam", alt or ["Her şey zaten güncel"])
    SITE.gonder(yama)
    return not elle


def bip(iyi):
    if D.ses and not os.environ.get("DMZ_SESSIZ"):
        for f, t in ((880, 110), (1320, 160)) if iyi else ((880, 110), (587, 220)) if iyi is not None else ((330, 300),):
            winsound.Beep(f, t)


class Isci(threading.Thread):
    """Görüntüleri sırayla okur"""

    def __init__(self):
        super().__init__(daemon=True)
        self.son = []

    def run(self):
        while True:
            im, elle = KUYRUK.get()
            with D.k:
                D.calisiyor = True
                D.surum += 1
            try:
                im = im.convert("RGB")
                # Ekran alıntısı hem panoya hem klasöre düşer: aynı resmi ikinci kez okuma
                iz = hash(im.resize((64, 64)).tobytes())
                simdi = time.time()
                self.son = [q for q in self.son if simdi - q[1] < 20]
                if not elle and any(q[0] == iz for q in self.son):
                    continue
                self.son.append((iz, simdi))
                r = tanima.depo_oku(im)
                if r and r["kucuk"]:            # sohbetteki küçük önizleme: kendiliğinden geldiyse sessizce geç
                    if elle:
                        D.soyle("Bu depo görüntüsü çok küçük", "hata", ["Sayılar okunmuyor. Resmin tam boy halini kullan."])
                        bip(None)
                    continue
                iyi = depo_isle(im, r) if r else fob_isle(im)
                if iyi is None:
                    if elle:
                        D.soyle("Bu görüntüde depo ya da yükseltme ekranı bulamadım", "hata", ["Deponun ya da 3D Printer yükseltme ekranının tamamını al."])
                        bip(None)
                    continue
                bip(iyi)
            except Exception:
                (EV / "hata.log").write_text(traceback.format_exc(), encoding="utf-8")
                D.soyle("Görüntü okunurken bir hata oldu", "hata", [f"Ayrıntısı {EV / 'hata.log'} dosyasında."])
            finally:
                with D.k:
                    D.calisiyor = False
                    D.surum += 1


# ---------------------------------------------------------------- otomatik yakalama
def klasorler():
    ev = Path.home()
    out = []
    for kok in (ev / "Pictures", ev / "OneDrive" / "Pictures", ev / "OneDrive" / "Resimler", ev / "Resimler"):
        out += [kok / "Screenshots", kok / "Ekran Görüntüleri", kok / "Ekran görüntüleri"]
    gor, son = set(), []
    for d in out + [ev / "Videos" / "Captures"]:
        if d.is_dir() and str(d.resolve()).lower() not in gor:
            gor.add(str(d.resolve()).lower())
            son.append(d)
    return son


class Izleyici(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.u = ctypes.windll.user32
        self.sira = self.u.GetClipboardSequenceNumber()
        self.gorulen = set(self.dosyalar())

    def dosyalar(self):
        for d in klasorler():
            try:
                for f in os.scandir(d):
                    if f.name.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp")):
                        yield f.path
            except OSError:
                pass

    def pano(self):
        if self.u.GetClipboardSequenceNumber() == self.sira:
            return
        self.sira = self.u.GetClipboardSequenceNumber()
        for _ in range(5):
            time.sleep(.15)
            try:
                g = ImageGrab.grabclipboard()
                self.sira = self.u.GetClipboardSequenceNumber()
                if isinstance(g, Image.Image):
                    KUYRUK.put((g, False))
                return
            except Exception:
                continue

    def klasor(self):
        for f in list(self.dosyalar()):
            if f in self.gorulen:
                continue
            self.gorulen.add(f)
            try:
                if time.time() - os.path.getctime(f) > 120:
                    continue                    # eşitlemeyle gelen eski görüntü
                boy = -1
                for _ in range(20):
                    time.sleep(.2)
                    b = os.path.getsize(f)
                    if b and b == boy:
                        with Image.open(f) as im:
                            KUYRUK.put((im.convert("RGB"), False))
                        break
                    boy = b
            except Exception:
                continue

    def run(self):
        tur = 0
        while True:
            try:
                self.pano()
                if tur % 4 == 0:
                    self.klasor()
            except Exception:
                pass
            tur += 1
            time.sleep(.4)


# ---------------------------------------------------------------- ortak liste sitesi (yalnızca ~/.dmz_panel/site.json varsa)
class Site(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.q = queue.Queue()

    def gonder(self, yama):
        if D.site and yama:
            self.q.put(yama)

    def istek(self, yontem, veri=None):
        s = D.site
        r = urllib.request.Request(f"{API}/{s['ns']}/{s['belge']}", method=yontem, data=None if veri is None else json.dumps(veri).encode(),
                                   headers={"Content-Type": "application/json", "User-Agent": "dmz-panel/" + SURUM})
        with urllib.request.urlopen(r, timeout=12) as c:
            return json.loads(c.read())

    def al(self):
        """Arkadaşının siteden işaretlediği eşyalar panele de yansısın"""
        S = self.istek("GET")
        if not isinstance(S, dict) or not self.q.empty():
            return
        with D.k:
            yeni = {SLUG[k[2:]]: tam(v) for k, v in S.items() if k.startswith("h_") and k[2:] in SLUG}
            degisti = {n: v for n, v in yeni.items() if D.var.get(n, 0) != v}
            D.var.update(yeni)
            if not any(D.sev.values()):          # ilk açılış: sitedeki seçimlerden seviyeyi çıkar
                for k in AILE:
                    a = [int(u[len(k) + 2:]) for u, v in S.items() if v and re.fullmatch(rf"u_{k}\d+", u)]
                    if a and min(a) <= len(AILE[k]["sev"]):
                        D.sev[k] = min(a) - 1
                        degisti[k] = 1
            if degisti:
                D.degisti()

    def ag(self, yazi):
        if D.net != yazi:
            with D.k:
                D.net = yazi
                D.surum += 1

    def run(self):
        son = 0
        bekle = None
        while True:
            if not D.site:
                time.sleep(2)
                continue
            try:
                if bekle is None:
                    try:
                        bekle = self.q.get(timeout=1)
                    except queue.Empty:
                        pass
                if bekle is not None:
                    self.istek("PATCH", bekle)
                    bekle = None
                    self.ag("Site güncel")
                elif time.time() - son > 30:
                    son = time.time()
                    self.al()
                    self.ag("Site güncel")
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                self.ag("Siteye ulaşılamıyor, tekrar deneniyor" if bekle else "Siteye ulaşılamıyor")
                time.sleep(4)


SITE = Site()


# ---------------------------------------------------------------- pano
def panoya(metin):
    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    k.GlobalAlloc.restype = k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [ctypes.c_void_p]
    u.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    u.SetClipboardData.restype = ctypes.c_void_p
    b = metin.replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"
    for _ in range(20):
        if u.OpenClipboard(None):
            break
        time.sleep(.03)
    else:
        return False
    try:
        u.EmptyClipboard()
        h = k.GlobalAlloc(2, len(b))
        ctypes.memmove(k.GlobalLock(h), b, len(b))
        k.GlobalUnlock(h)
        if not u.SetClipboardData(13, h):
            k.GlobalFree(h)
            return False
        return True
    finally:
        u.CloseClipboard()


def eksik(ups):
    """Verilen yükseltmelerin toplam eksiği: [(ad, adet)]"""
    t = {}
    for k, i in ups:
        for n, q in AILE[k]["sev"][i]["esya"]:
            t[n] = t.get(n, 0) + q
    return [(n, q - D.var.get(n, 0)) for n, q in t.items() if q > D.var.get(n, 0)]


# ---------------------------------------------------------------- arayüzden gelen işler
def is_yap(b):
    t = b.get("is")
    if t == "kopyala":
        ups = [(k, tam(i)) for k, i in b["up"] if k in AILE and tam(i) < len(AILE[k]["sev"])]
        with D.k:
            e = eksik(ups)
        if not e:
            return {"yazi": "", "tamam": True}
        yazi = ", ".join(f"{q}x {n}" for n, q in e)
        return {"yazi": yazi, "tamam": panoya(yazi)}
    with D.k:
        if t == "seviye":
            k, yeni = b["k"], tam(b["sev"])
            if k not in AILE or yeni > len(AILE[k]["sev"]):
                return {"hata": 1}
            eski, yama = D.sev[k], {}
            if yeni > eski and b.get("dus"):
                for n, q in AILE[k]["sev"][eski]["esya"]:
                    D.var[n] = max(0, D.var.get(n, 0) - q)
                    yama["h_" + slug(n)] = D.var[n]
                    for c in (D.depo or {}).get("kutu", []):
                        if c["ad"] == n:
                            c["adet"] = D.var[n]
            D.sev[k] = yeni
            yama |= site_sev(k)
            if D.onceki and "sev" in D.onceki:   # liste okuması artık geri alınamaz, bu değişikliği de silerdi
                D.onceki = None
            D.sahne = None
            D.degisti()
            SITE.gonder(yama)
        elif t == "geri":                       # son "Yaptım" geri alınır
            D.sev[b["k"]] = min(tam(b["sev"]), len(AILE[b["k"]]["sev"]))
            v = {n: tam(q) for n, q in b["var"].items() if n in MALZEME}
            D.var.update(v)
            for c in (D.depo or {}).get("kutu", []):
                if c["ad"] in v:
                    c["adet"] = v[c["ad"]]
            D.degisti()
            SITE.gonder({"h_" + slug(n): q for n, q in v.items()} | site_sev(b["k"]))
        elif t == "adet" and b["ad"] in MALZEME:
            D.var[b["ad"]] = tam(b["adet"])
            for c in (D.depo or {}).get("kutu", []):
                if c["ad"] == b["ad"]:
                    c["adet"] = D.var[b["ad"]]
            if D.depo and b["ad"] in D.depo["adetsiz"]:
                D.depo["adetsiz"].remove(b["ad"])
            D.degisti()
            SITE.gonder({"h_" + slug(b["ad"]): D.var[b["ad"]]})
        elif t == "adlandir" and b["ad"] in NADIR:
            c = next((c for c in D.depo["kutu"] if c["no"] == b["no"] and c["ad"] is None), None)
            if c and c.get("iz"):
                o = ogrenilen()
                o.append({"ad": b["ad"], "renk": c["renk"], "iz": c["iz"]})
                (EV / "ogrenilen.json").write_text(json.dumps(o[-200:], ensure_ascii=False), encoding="utf-8")
                if D.sahne:
                    ogren_uygula(D.sahne["satir"])
                    depo_yaz()
                else:
                    c["ad"], c["mal"] = b["ad"], b["ad"] in MALZEME
                    if c["mal"]:
                        D.var[b["ad"]] = D.var.get(b["ad"], 0) + c["adet"]
                    D.depo["taninmayan"] = max(0, D.depo["taninmayan"] - 1)
                D.degisti()
                if b["ad"] in MALZEME:
                    SITE.gonder({"h_" + slug(b["ad"]): D.var.get(b["ad"], 0)})
        elif t == "okuma_geri" and D.onceki:
            eski, o, yama = D.var, D.onceki, {}
            D.var, D.depo, D.sahne, D.onceki = o["var"], o["depo"], None, None
            for k, n in o.get("sev", {}).items():
                if D.sev[k] != n:
                    D.sev[k] = n
                    yama |= site_sev(k)
            D.degisti()
            SITE.gonder(yama | {"h_" + slug(n): D.var.get(n, 0) for n in MALZEME if D.var.get(n, 0) != eski.get(n, 0)})
        elif t == "ses":
            D.ses = bool(b["ac"])
            D.degisti()
        elif t == "sifirla":
            D.onceki = {"var": D.var, "depo": D.depo}
            D.depo, D.sahne, D.var = None, None, {}
            D.degisti()
        elif t == "site" and D.site and D.site.get("adres"):
            webbrowser.open(D.site["adres"])
        else:
            return {"hata": 1}
    return {"tamam": True}


# ---------------------------------------------------------------- yerel sunucu (yalnızca bu bilgisayar)
ANAHTAR = os.environ.get("DMZ_ANAHTAR") or secrets.token_urlsafe(18)
SON_ISTEK = [time.time()]
KAPANDI = [0.0]              # sayfa kapanırken haber verir (yedek pencere için)


class Kapi(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def yolla(self, kod, veri=b"", tur="application/json; charset=utf-8"):
        self.send_response(kod)
        self.send_header("Content-Type", tur)
        self.send_header("Content-Length", str(len(veri)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(veri)

    def izinli(self):
        ev = self.headers.get("Host", "") == f"127.0.0.1:{self.server.server_port}"
        return ev and (secrets.compare_digest(self.headers.get("X-Anahtar", ""), ANAHTAR) or f"?a={ANAHTAR}" in self.path)

    def do_GET(self):
        if not self.izinli():
            return self.yolla(403)
        SON_ISTEK[0] = time.time()
        yol = self.path.split("?")[0]
        if yol == "/":
            s = (KOK / "arayuz.html").read_text(encoding="utf-8")
            v = {"aile": VERI["aile"], "nadir": MALZEME, "adlar": sorted(set(NADIR)), "anahtar": ANAHTAR, "surum": SURUM}
            s = s.replace("/*VERI*/null", json.dumps(v, ensure_ascii=False).replace("</", "<\\/"))
            return self.yolla(200, s.encode(), "text/html; charset=utf-8")
        if yol == "/durum":
            if self.headers.get("X-Surum") == str(D.surum):
                return self.yolla(204)
            return self.yolla(200, json.dumps(D.json(), ensure_ascii=False).encode())
        self.yolla(404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not self.izinli() or n > 80_000_000:
            self.close_connection = True
            return self.yolla(403)
        b = self.rfile.read(n)
        try:
            if self.path == "/goruntu":
                im = Image.open(io.BytesIO(b))
                im.load()
                KUYRUK.put((im, True))
                with D.k:
                    D.surum += 1
                return self.yolla(200, b"{}")
            if self.path.split("?")[0] == "/kapandi":
                KAPANDI[0] = time.time()
                return self.yolla(204)
            if self.path == "/is":
                return self.yolla(200, json.dumps(is_yap(json.loads(b)), ensure_ascii=False).encode())
        except Exception:
            return self.yolla(400, b'{"hata":1}')
        self.yolla(404)


class Sunucu(ThreadingHTTPServer):
    daemon_threads = True


def tarayici_penceresi(url):
    """WebView2 yoksa: Edge'in çerçevesiz uygulama penceresi, o da yoksa varsayılan tarayıcı"""
    edge = None
    for kok in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        e = Path(kok or "C:/") / "Microsoft/Edge/Application/msedge.exe"
        if e.is_file():
            edge = subprocess.Popen([str(e), f"--app={url}", f"--user-data-dir={EV / 'pencere'}", "--no-first-run", "--no-default-browser-check", "--disable-background-mode", "--window-size=1320,900"])
            break
    else:
        webbrowser.open(url)
    time.sleep(15)
    # Pencere kapandıysa çık. Yenilemede sayfa hemen geri gelir; küçültülmüş pencere dakikada bir yoklar
    while time.time() - SON_ISTEK[0] < 180 and not (KAPANDI[0] and SON_ISTEK[0] < KAPANDI[0] + .5 and time.time() - KAPANDI[0] > 4):
        time.sleep(1)
    if edge:                    # yalnızca bizim açtığımız, kendi klasörünü kullanan Edge
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(edge.pid)], capture_output=True, creationflags=0x08000000)


def ana():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW(None, False, "DMZPaneli_" + slug(str(EV)))
    if ctypes.get_last_error() == 183:
        ctypes.windll.user32.MessageBoxW(None, "DMZ Paneli zaten açık. Görev çubuğuna bak.", "DMZ Paneli", 0x40)
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("dmz.panel")
    except Exception:
        pass
    s = Sunucu(("127.0.0.1", int(os.environ.get("DMZ_KAPI", 0))), Kapi)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    Isci().start()
    if not os.environ.get("DMZ_IZLEME_YOK"):
        Izleyici().start()
    SITE.start()
    url = f"http://127.0.0.1:{s.server_port}/?a={ANAHTAR}"
    if os.environ.get("DMZ_PENCERESIZ"):
        while True:
            time.sleep(1)
    try:
        if os.environ.get("DMZ_EDGE"):
            raise RuntimeError
        import webview
        webview.create_window("DMZ Paneli", url, width=1320, height=900, min_size=(420, 560), background_color="#191d1a")
        webview.start(private_mode=True, icon=str(KOK / "dmz.ico"))
    except Exception:
        (EV / "pencere.log").write_text(traceback.format_exc(), encoding="utf-8")
        tarayici_penceresi(url)


if __name__ == "__main__":
    ana()
    os._exit(0)
