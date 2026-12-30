"""DMZ geliştirme ekranı görüntüsünden eşya sayılarını okur. Her şey bu bilgisayarda yapılır, görüntü bir yere gönderilmez."""
import asyncio, json, re, sys, unicodedata
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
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
