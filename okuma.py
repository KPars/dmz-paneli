"""DMZ geliştirme ekranı görüntüsünden eşya sayılarını okur. Her şey bu bilgisayarda yapılır, görüntü bir yere gönderilmez."""
import asyncio, json, re, sys, unicodedata
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
import numpy as np
from PIL import Image, ImageChops, ImageOps
from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter

KOK = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ROMA = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI"]


def tarifler():
    t = {}
    for f in json.loads((KOK / "yukseltmeler.json").read_text(encoding="utf-8"))["aile"]:
        for i, x in enumerate(f["sev"]):
            t[f"{f['k']}{i + 1}"] = {"aile": f["k"], "sev": i + 1, "aile_ad": f["ad"], "ad": f"{f['ad']} {ROMA[i]}" if len(f["sev"]) > 1 else f["ad"], "esya": dict(map(tuple, x["esya"]))}
    return t


TARIF = tarifler()
GEREK = {}
for _t in TARIF.values():
    for _n, _q in _t["esya"].items():
        GEREK.setdefault(_n, set()).add(_q)

_motor = None


def _ocr(gri):
    global _motor
    if _motor is None:
        _motor = OcrEngine.try_create_from_user_profile_languages()
        if _motor is None:
            d = list(OcrEngine.available_recognizer_languages)
            _motor = OcrEngine.try_create_from_language(d[0]) if d else None
        if _motor is None:
            raise RuntimeError("Windows yazı okuyucusu bulunamadı")
    w = DataWriter()
    w.write_bytes(gri.convert("RGBA").tobytes("raw", "BGRA"))
    bmp = SoftwareBitmap(BitmapPixelFormat.BGRA8, gri.width, gri.height, BitmapAlphaMode.PREMULTIPLIED)
    bmp.copy_from_buffer(w.detach_buffer())

    async def oku():
        return await _motor.recognize_async(bmp)
    r = asyncio.run(oku())
    return [[(k.text, k.bounding_rect.x, k.bounding_rect.y, k.bounding_rect.width, k.bounding_rect.height) for k in l.words] for l in r.lines]


def _norm(s):
    s = unicodedata.normalize("NFKD", s.replace("ı", "i").replace("İ", "I")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s.replace("/", "l"))


_AD = {n: _norm(n) for n in GEREK}


def _benzer(a, b):
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


def _parlak(im):
    r, g, b = im.convert("RGB").split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b)


def _adlar(satirlar):
    """Satırlardaki eşya adlarını bulur: {ad: (x, y, w, h, benzerlik)}"""
    out = {}
    for l in satirlar:
        for i in range(len(l)):
            for j in range(i + 1, min(len(l), i + 5) + 1):
                p = l[i:j]
                t = _norm("".join(k[0] for k in p))
                if len(t) < 3:
                    continue
                for n, a in _AD.items():
                    if abs(len(a) - len(t)) > 2 or (len(a) < 6 and a != t):
                        continue
                    b = _benzer(t, a)
                    if b >= .84 and (n not in out or b > out[n][4]):
                        x, y = min(k[1] for k in p), min(k[2] for k in p)
                        out[n] = (x, y, max(k[1] + k[3] for k in p) - x, max(k[2] + k[4] for k in p) - y, b)
    return out


_SAYI = re.compile(r"(\d{1,4})/(\d{1,3})(?!\d)")
_DUZ = str.maketrans({"O": "0", "o": "0", "Q": "0", "D": "0", "l": "1", "I": "1", "|": "1", "ı": "1", "i": "1", "İ": "1", "S": "5", "B": "8", "Z": "2", "\\": "/"})


def _say(satirlar, gerek):
    out = []
    for l in satirlar:
        t = "".join(k[0] for k in l).translate(_DUZ)
        out += [int(a) for a, b in _SAYI.findall(t) if int(b) in gerek]
    return out


def _sayi_oku(par, kutu, olcek, gerek):
    x, y, w, h, _ = [v / olcek for v in kutu[:4]] + [0]
    oy = Counter()
    for ust, alt, sag in ((1.12, 2.75, 6.2), (1.0, 2.9, 5.0), (1.2, 2.6, 4.2)):
        b = par.crop((int(x - .4 * h), int(y + h * ust), int(x + sag * h), int(y + h * alt)))
        if b.width < 8 or b.height < 8:
            return None
        _oyla(b, gerek, oy)
        if oy:
            (v, a), *kalan = oy.most_common()
            if a >= 2 and a > sum(x for _, x in kalan):
                return v
    return None


def _oyla(b, gerek, oy):
    for hedef, esik in ((64, None), (90, None), (64, .30), (90, .38), (120, None)):
        k = hedef / b.height
        c = ImageOps.autocontrast(b.resize((max(1, round(b.width * k)), hedef), Image.LANCZOS), cutoff=(2, .5))
        if esik:
            c = c.point(lambda v, e=esik * 255: max(0, min(255, int((v - e) * 4 + 128))))
        c = ImageOps.invert(c)
        # Kısa yazıyı motor atlıyor: yan yana üç kez dizince okuyor
        t = Image.new("L", (c.width * 3 + 40, hedef * 2), 255)
        for i in range(3):
            t.paste(c, (20 + i * c.width, hedef // 2))
        s = _say(_ocr(t), gerek)
        if s:
            v, adet = Counter(s).most_common(1)[0]
            oy[v] += 1


def oku(im):
    """None: geliştirme ekranı değil. Yoksa {'up': kimlik|None, 'ad':..., 'sayi': {ad: adet}, 'okunamadi': [ad]}"""
    if im.width < 300 or im.height < 200:
        return None
    im = im.convert("RGB")
    par = _parlak(im)
    iyi = None
    for o in ((3.0, 2.0, 1.5) if im.height < 900 else (2.0, 1.5, 2.6, 1.0)):
        s = _dene(im, par, min(o, 9000 / max(im.size)))
        if s == "yazi yok":
            return iyi
        if s and (iyi is None or len(s["sayi"]) > len(iyi["sayi"])):
            iyi = s
        if iyi and not iyi["okunamadi"]:
            break
    return iyi


def _dene(im, par, olcek):
    buyuk = ImageOps.invert(ImageOps.autocontrast(par, cutoff=1)).resize((round(im.width * olcek), round(im.height * olcek)), Image.LANCZOS)
    sat = _ocr(buyuk)
    ad = _adlar(sat)
    if not ad:
        # Hiç eşya adı yoksa bu başka bir ekran görüntüsüdür, uzatma
        return "yazi yok"
    # Aynı sütunda duranlar: tarif listesi. Başka yerdeki benzer yazıları at
    xs = sorted(k[0] for k in ad.values())
    orta = xs[len(xs) // 2]
    h = sorted(k[3] for k in ad.values())[len(ad) // 2]
    ad = {n: k for n, k in ad.items() if abs(k[0] - orta) < 2 * h}
    kume = set(ad)
    aday = [u for u, t in TARIF.items() if t["esya"] and set(t["esya"]) == kume]
    # Başlık: eşyaların üstünde, sol listenin sağında kalan yazı
    ust = min(k[1] for k in ad.values())
    bas = _norm("".join(k[0] for l in sat for k in l if k[2] + k[4] < ust and k[1] > orta - 7 * h))
    if not aday:
        return None
    if len(aday) > 1:
        puan = sorted(((_icinde(_norm(TARIF[u]["aile_ad"]), bas), u) for u in aday), reverse=True)
        up = puan[0][1] if puan[0][0] >= .75 and puan[0][0] - puan[1][0] > .1 else None
    else:
        up = aday[0]
    sayi, yok = {}, []
    for n, k in sorted(ad.items(), key=lambda z: z[1][1]):
        gerek = {TARIF[u]["esya"][n] for u in aday}
        v = _sayi_oku(par, k, olcek, gerek)
        if v is None:
            yok.append(n)
        else:
            sayi[n] = v
    if not sayi:
        return None
    return {"up": up, "ad": TARIF[up]["ad"] if up else " / ".join(TARIF[u]["ad"] for u in aday), "sayi": sayi, "okunamadi": yok}


def _icinde(a, b):
    """a'nın b içindeki en iyi eşleşmesi"""
    return max((_benzer(a, b[i:i + len(a)]) for i in range(max(1, len(b) - len(a) + 1))), default=0)


# ---------------------------------------------------------------- yükseltme listesi (soldaki kartlar)
_ANAHTAR = {"si": ("stash", "item"), "sw": ("stash", "weapon"), "gs": ("gunsmith",), "vi": ("vendor",), "dt": ("case",), "mia": ("recovery",), "up": ("uncommon",), "ep": ("epic",), "bk": ("bank",)}
_AILE = {}
for _t in TARIF.values():
    _AILE[_t["aile"]] = (len(_t["aile_ad"].split()), max(_t["sev"], _AILE.get(_t["aile"], (0, 0))[1]))


def _dizi(v):
    """Doğru değerlerin kesintisiz aralıkları: [(baş, son)]"""
    d = np.flatnonzero(np.diff(np.concatenate(([0], v.astype(np.int8), [0]))))
    return list(zip(d[::2], d[1::2]))


def _harfler(gri, h):
    """Tek satırlık yazıyı harflere ayırır, I V X olanları tanır: [(baş, son, 'I'|'V'|'X'|None)], ölçü harf boyu"""
    if gri.width < 3 or gri.height < 5:
        return []
    k = 40 / h
    a = np.asarray(gri.resize((max(1, round(gri.width * k)), max(1, round(gri.height * k))), Image.LANCZOS), float)
    dip, tepe = np.median(a), np.percentile(a, 99)
    if tepe - dip < 35:
        return []
    m = a > dip + (tepe - dip) * .5
    sat = [s for s in _dizi(m.sum(1) >= 3) if s[1] - s[0] > 20]
    if not sat:
        return []
    u, v = max(sat, key=lambda s: s[1] - s[0])
    m = m[u:v]
    b = v - u
    out = []
    for x, y in _dizi(m.sum(0) >= 2):
        g = m[:, x:y]
        dolu = np.flatnonzero(g.any(1))
        if y - x < 2 or dolu[-1] - dolu[0] < b * .75:
            out.append((x / b, y / b, None))
            continue
        say = [[s for s in _dizi(g[int(b * p[0]):max(int(b * p[1]), int(b * p[0]) + 1)].mean(0) > .5) if s[1] - s[0] > 1] for p in ((.12, .24), (.44, .56), (.8, .92))]
        n = [len(s) for s in say]
        orta = sum(s[1] - s[0] for s in say[1]) / b
        if n[1] == 1 and orta < .34 and n[0] <= 1 and n[2] <= 1 and y - x < b * .8:
            c = "I"
        elif n[0] == 2 and n[2] == 1 and y - x > b * .4:
            c = "V"
        elif n == [2, 1, 2] and y - x > b * .4:
            c = "X"
        else:
            c = None
        out.append((x / b, y / b, c))
    return out


def _roma(h):
    t = "".join(c or "?" for _, _, c in h)
    return ROMA.index(t) + 1 if t in ROMA else None


def _kart_sev(yesil, mavi, x, y, h, kelime):
    """Kartın seviyesi iki yerde yazar: başlığın sonunda ve simgenin köşesinde. Çelişirse None"""
    har = _harfler(yesil.crop((round(x - .5 * h), round(y - .35 * h), round(x + 16.6 * h), round(y + 1.35 * h))), h)
    gr = []
    for q in har:
        if gr and q[0] - gr[-1][-1][1] < .34:
            gr[-1].append(q)
        else:
            gr.append([q])
    a = _roma(gr[kelime]) if len(gr) > kelime else None
    # Köşedeki rakam beyaz, simge altın renginde: mavi kanalda yalnızca rakam parlar
    kose = _harfler(mavi.crop((round(x - 3.6 * h), round(y - 2.1 * h), round(x - .75 * h), round(y - .95 * h))), h * .74)
    b = None
    for i in range(len(kose)):                  # simge soldan taşabilir: sağdan başlayan geçerli rakam
        b = _roma(kose[i:])
        if b and (i == 0 or kose[i][0] - kose[i - 1][1] > .3):
            break
        b = None
    return a if a and b in (None, a) else b if not a else None


def _aile_bul(l):
    """Bir yazı satırı hangi yükseltmenin adı?"""
    kel = [_norm(k[0]) for k in l]
    if any(_benzer(w[:7], s) >= .8 for w in kel for s in ("upgrade", "discoun", "ingredi")):
        for a, ist in _ANAHTAR.items():
            if all(any(_benzer(w, s) >= .75 for w in kel) for s in ist):
                return a
    return None


def _turuncu(b, yazi):
    if not b.size:
        return 0
    r, g, m = b[..., 0], b[..., 1], b[..., 2]
    return ((r > .5 * yazi) & (r - m > .3 * yazi) & (r - g > .16 * yazi) & (r - g > .22 * r)).mean()


def liste_oku(im):
    """None: yükseltme listesi yok. Yoksa {'sev': {aile: yapılan son seviye}, 'biten': {aile}, 'okunamadi': [ad]}"""
    if im.width < 250 or im.height < 250:
        return None
    im = im.convert("RGB")
    par, yesil, mavi = _parlak(im), im.getchannel("G"), im.getchannel("B")
    kart = {}
    for o in (1.5, 2.0, 1.0) if im.height < 1600 else (1.0, 1.5):
        o = min(o, 9000 / max(im.size))
        for l in _ocr(ImageOps.invert(ImageOps.autocontrast(par, cutoff=1)).resize((round(im.width * o), round(im.height * o)), Image.LANCZOS)):
            a = _aile_bul(l)
            if a:
                kart.setdefault(a, []).append((l[0][1] / o, min(k[2] for k in l) / o, sorted(k[4] for k in l)[len(l) // 2] / o))
        if not kart:
            return None                         # ilk okumada tek kart bile yoksa başka bir ekrandır
    # Aynı sütunda, aynı boyda duranlar kartlardır; sağdaki büyük başlık değil
    hep = [(x, h) for v in kart.values() for x, y, h in v]
    x0, h0 = max(hep, key=lambda q: (sum(abs(q[0] - z[0]) < .6 * q[1] and abs(q[1] - z[1]) < .2 * q[1] for z in hep), -q[0]))
    ayni = [q for q in hep if abs(q[0] - x0) < .6 * h0 and abs(q[1] - h0) < .2 * h0]
    x0, h0 = (float(np.median([q[i] for q in ayni])) for i in (0, 1))
    # İlk kelimesi okunmayan satır sağdan başlayabilir
    yer = {a: [q[1] for q in v if abs(q[2] - h0) < .25 * h0 and -.8 * h0 < q[0] - x0 < 5 * h0] for a, v in kart.items()}
    yer = {a: float(np.median(v)) for a, v in yer.items() if v}
    # Kartlar eşit aralıkla dizilir (yazı boyunun ~6,7 katı): başka yazılar bu düzene uymaz
    ys = sorted(yer.values())
    ara = [(q - p, max(1, round((q - p) / h0 / 6.75))) for p, q in zip(ys, ys[1:])]
    if len(ys) < 3 or not all(5.6 < d / n / h0 < 7.9 for d, n in ara):
        return None
    adim = float(np.median([d / n for d, n in ara]))
    # Listenin kenarındaki soluk kartlar ilk okumada görünmez: yerleri belli, tek tek açıp bak
    bos = [ys[0] - adim, ys[-1] + adim] + [p + adim * i for p, (_, n) in zip(ys, ara) for i in range(1, n)]
    for y in bos:
        if y < 0 or y + 1.4 * h0 > im.height or len(yer) == len(_ANAHTAR):
            continue
        for o in (29 / h0, 42 / h0, 22 / h0, 35 / h0):
            b = yesil.crop((max(0, round(x0 - h0)), max(0, round(y - h0)), round(x0 + 16.6 * h0), round(y + 2 * h0)))
            a = next(filter(None, map(_aile_bul, _ocr(ImageOps.invert(ImageOps.autocontrast(b, cutoff=(5, .5)).resize((round(b.width * o), round(b.height * o)), Image.LANCZOS))))), None)
            if a and a not in yer:
                yer[a] = y
                break
    sev, biten, yok = {}, set(), []
    renk = np.asarray(im, float)
    for a, y in sorted(yer.items(), key=lambda z: z[1]):
        kelime, son = _AILE[a]
        b = renk[max(0, round(y - 2.6 * h0)):round(y + 3.4 * h0), round(x0 + 12.8 * h0):round(x0 + 20.5 * h0)]
        # Bitenin üstünde turuncu bir tik var. Ekran koyu da açık da olabilir: renk, yazının parlaklığına göre ölçülür
        tik = _turuncu(b, np.percentile(renk[max(0, round(y)):round(y + h0), round(x0):round(x0 + 10 * h0)], 98)) > .03
        n = 1 if son == 1 else _kart_sev(yesil, mavi, x0, y, h0, kelime)
        if n is None or n > son:
            yok.append(next(t["aile_ad"] for t in TARIF.values() if t["aile"] == a))
            continue
        sev[a] = n if tik else n - 1
        if tik and n == son:
            biten.add(a)
    return {"sev": sev, "biten": biten, "okunamadi": yok} if sev else None
