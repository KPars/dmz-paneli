"""Depo (Stash) ekran görüntüsünü okur: ızgarayı bulur, her kutudaki eşyayı ve adedini tanır.
Her şey bu bilgisayarda olur; internet ya da Windows dil paketi gerekmez."""
import sys
from pathlib import Path
import numpy as np
from PIL import Image

KOK = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
N = 48                       # karşılaştırma boyutu
RENK = np.array([[118, 118, 118], [102, 146, 66], [52, 108, 158], [116, 102, 180], [190, 116, 58], [196, 56, 44]], float)

_v = np.load(KOK / "veri.npz")
AD = [str(x) for x in _v["ad"]]
NAD = _v["nadir"].astype(int)
_REF = _v["ref"].astype(float)          # (k, N, N, 3)
_RAKAM = _v["rakam"].astype(float)      # (m, 20, 12)
_RAD = [str(x) for x in _v["rakam_ad"]]


def _maske():
    m = np.ones((N, N), bool)
    m[:6] = m[-2:] = False
    m[:, :2] = m[:, -2:] = False
    m[:17, 27:] = False                 # adet
    m[:15, :13] = False                 # iğne
    m[31:, :17] = False                 # tür simgesi
    return m


MASKE = _maske()


def _yumusat(a):
    """Zemindeki nokta desenini siler (3x3 ortalama, iki kez)"""
    for _ in range(2):
        p = np.pad(a, ((0, 0),) * (a.ndim - 3) + ((1, 1), (1, 1), (0, 0)), "edge")
        a = sum(p[..., i:i + a.shape[-3], j:j + a.shape[-2], :] for i in range(3) for j in range(3)) / 9
    return a


def _duz(a, m):
    v = a[..., m, :]
    v = v - v.mean(axis=-2, keepdims=True)
    return v.reshape(*v.shape[:-2], -1)


def _birim(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-6)


_TUR = np.zeros((N, N), bool)
_TUR[31:46, 2:17] = True                # sol alttaki tür simgesi (küp, elmas, anahtar...)
_R = _yumusat(_REF)
# Her nadirliğin ortak zemini (renkli parıltı) eşyayla karışmasın diye çıkarılır
_ZEMIN = np.array([_birim(_duz(np.median(_R[NAD == c], 0), MASKE)) for c in range(6)])


def _vek(a, renk):
    v = _duz(_yumusat(a), MASKE)
    return _birim(v - (v @ _ZEMIN[renk]) * _ZEMIN[renk])


_REFV = np.array([_vek(_REF[i], NAD[i]) for i in range(len(AD))])
_REFT = np.array([_birim(_duz(x, _TUR)) for x in _R])


def _kosular(satir, enaz):
    """Bir satırdaki aynı renkli kesintisiz parçalar: [(x0, x1)]"""
    d = np.flatnonzero(np.diff(np.concatenate(([-1], satir, [-1]))))
    return [(a, b, int(satir[a])) for a, b in zip(d[:-1], d[1:]) if b - a >= enaz and satir[a] > 0]


def _sinifla(im):
    """Piksel -> nadirlik rengi (1..5) ya da 0"""
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    mx, mn = im.max(-1), im.min(-1)
    doy = (mx - mn) / (mx + 1e-6)
    s = np.zeros(r.shape, np.int8)
    ok = (mx > 75) & (doy > .27)
    s[ok & (g >= r) & (g > b) & (g - b > 28) & (g - r > 14)] = 1
    s[ok & (b > g) & (g > r + 14) & (b - r > 45)] = 2
    s[ok & (b > r) & (r >= g - 4) & (b - g > 35)] = 3
    s[ok & (r > g + 28) & (g > b + 18) & (g > .45 * r)] = 4
    s[ok & (r > 2 * g) & (r > 2 * b)] = 5
    return s


def _cubuklar(im):
    """Kutuların üstündeki renkli çizgiler: [(x0, x1, y0, y1, renk)]"""
    s = _sinifla(im)
    acik, bitti = [], []
    for y in range(s.shape[0]):
        yeni = []
        for a, b, c in _kosular(s[y], 26):
            for k in acik:
                if k[4] == c and abs(k[0] - a) <= 2 and abs(k[1] - b) <= 2 and k[3] == y - 1:
                    k[3] = y
                    k[5].append((a, b))
                    yeni.append(k)
                    break
            else:
                yeni.append([a, b, y, y, c, [(a, b)]])
        bitti += [k for k in acik if k[3] < y - 1 or k not in yeni]
        acik = yeni
    out = []
    for a, b, y0, y1, c, l in bitti + acik:
        g = np.median([q - p for p, q in l])
        h = y1 - y0 + 1
        if 2 <= h <= .16 * g + 1:
            out.append((float(np.median([p for p, _ in l])), float(np.median([q for _, q in l])), y0, y1, c))
    return out


def _izgara(im):
    """(x0, y0'lar, kutu, adım) ya da None"""
    c = _cubuklar(im)
    if len(c) < 3:
        return None
    gen = np.array([b - a for a, b, *_ in c])
    # Kare kutu genişliği: en çok tekrar eden genişlik
    iyi = max(set(np.round(gen)), key=lambda w: (np.sum(abs(gen - w) <= max(1.5, .025 * w)), -w))
    kare = [k for k, g in zip(c, gen) if abs(g - iyi) <= max(1.5, .03 * iyi)]
    if len(kare) < 3:
        return None
    w = float(np.median([b - a for a, b, *_ in kare]))
    p = w * 1.1155
    # Aynı satır/sütun aralığından adımı ince ayarla
    xs = np.array(sorted(k[0] for k in kare))
    fark = [(d, round(d / p)) for i, x in enumerate(xs) for d in xs[i + 1:] - x if .8 * p < d < 5.4 * p and abs(d / p - round(d / p)) < .07]
    ys = np.array(sorted(k[2] for k in kare))
    fark += [(d, round(d / p)) for i, y in enumerate(ys) for d in ys[i + 1:] - y if .8 * p < d < 8.4 * p and abs(d / p - round(d / p)) < .07]
    if fark:
        p = float(sum(d * n for d, n in fark) / sum(n * n for _, n in fark))
    # En soldaki bitişik sütun kümesi: depo hep solda, çanta sağda
    sol = xs[0]
    sut = sorted({round((x - sol) / p) for x in xs if abs((x - sol) / p - round((x - sol) / p)) < .12})
    kume = [0]
    for s in sut[1:]:
        if s - kume[-1] <= 2 and s <= 5:
            kume.append(s)
    icer = [k for k in kare if round((k[0] - sol) / p) in kume and abs((k[0] - sol) / p - round((k[0] - sol) / p)) < .12]
    x0 = float(np.median([k[0] - round((k[0] - sol) / p) * p for k in icer]))
    if x0 > .6 * im.shape[1] and im.shape[1] > 12 * p:
        return None
    ref = icer[0][2]
    sat = {}
    for k in icer:
        n = (k[2] - ref) / p
        if abs(n - round(n)) < .12:
            sat.setdefault(round(n), []).append(k[2] - round(n) * p)
    y0 = float(np.median([v for l in sat.values() for v in l]))
    ust, alt = min(sat), max(sat)
    return x0, [(n, y0 + n * p) for n in range(ust, alt + 1)], w, p, y0, c


def _kutu_oku(im, x, y, w):
    a = Image.fromarray(im[max(0, round(y)):round(y + w), max(0, round(x)):round(x + w)].astype(np.uint8))
    return a


def _renk_bak(im, x, y, w):
    """Çizgisi bozuk (sıkıştırılmış) kutuda üst şeridin rengi, 0: renk yok"""
    b = im[max(0, round(y + .012 * w)):max(1, round(y + .045 * w)) + 1, round(x + .06 * w):round(x + .94 * w)]
    if not b.size:
        return 0
    s = _sinifla(b)
    c = np.bincount(s[s > 0], minlength=6)
    return int(c.argmax()) if c.max() > .75 * s.size else 0


def _gri_var(im, x, y, w):
    """Gri (Common) kutunun üst çizgisi: düz, parlak, altından belirgin açık"""
    if y < 0 or y + w > im.shape[0]:
        return False
    k = slice(round(x + .1 * w), round(x + .9 * w))
    ust = im[max(0, round(y + .012 * w)):round(y + .05 * w), k].mean(-1)
    alt = im[round(y + .10 * w):round(y + .15 * w), k].mean(-1)
    return ust.size > 0 and alt.size > 0 and ust.mean() > 78 and ust.std() < 22 and ust.mean() > 1.45 * alt.mean() + 8


def _harfler(g, esik=None):
    """Açık renkli yazıyı sütunlara böler: [(x0, x1, 20x12 şablon, en/boy)]"""
    if g.size == 0:
        return []
    z, t = np.percentile(g, 40), np.percentile(g, 99.3)
    if t - z < 45:
        return []
    e = z + (t - z) * (esik or .55)
    m = g > e
    sat = np.flatnonzero(m.any(1))
    if not len(sat):
        return []
    kol = np.concatenate(([0], m.any(0).astype(int), [0]))
    d = np.flatnonzero(np.diff(kol))
    out = []
    for a, b in zip(d[::2], d[1::2]):
        r = np.flatnonzero(m[:, a:b].any(1))
        u, v = r[0], r[-1] + 1
        if v - u < 5:
            continue
        p = np.clip((g[u:v, a:b] - z) / (t - z), 0, 1)
        en = max(b - a, round((v - u) * .5))
        q = np.zeros((v - u, en))
        o = (en - (b - a)) // 2
        q[:, o:o + b - a] = p
        s = np.asarray(Image.fromarray((q * 255).astype(np.uint8)).resize((12, 20), Image.BILINEAR), float)
        out.append((a, b, u, v, s))
    return out


def _rakam(s):
    a = s - s.mean()
    a /= np.linalg.norm(a) + 1e-6
    b = _RAKAM - _RAKAM.mean((1, 2), keepdims=True)
    b /= np.linalg.norm(b, axis=(1, 2), keepdims=True) + 1e-6
    k = (b * a).sum((1, 2))
    i = int(k.argmax())
    return _RAD[i], float(k[i])


def _adet(im, x, y, w):
    """Kutunun sağ üstündeki sayı. None: sayı yok, -1: okunamadı"""
    k = im[round(y + .085 * w):round(y + .36 * w), round(x + .52 * w):round(x + .985 * w)].min(-1)
    if k.size == 0:
        return None
    b = 40 / k.shape[0]
    g = np.asarray(Image.fromarray(k.astype(np.uint8)).resize((round(k.shape[1] * b), 40), Image.BICUBIC), float)
    if np.percentile(g, 99) < 120:
        return None
    oy = {}
    for e in (.5, .6, .7):
        # Sağdan sola: rakamlar sağa yaslı, aynı boyda ve birbirine yakın. Altından değen simge kesilir
        sayi, puan, son, bant = "", [], g.shape[1], (0, 36)
        while len(sayi) < 3:
            h = [q for q in _harfler(g[bant[0]:bant[1], :son], e) if q[3] - q[2] > 17]
            if not h:
                break
            a, c, u, v, s = h[-1]
            if c - a > .85 * (v - u) or son - c > (9 if sayi else .32 * g.shape[1]):
                break
            r, p = _rakam(s)
            if p < .62 or not r.isdigit():
                break
            if not sayi:
                bant = (max(0, bant[0] + u - 1), bant[0] + v + 1)
            sayi, son = r + sayi, a
            puan.append(p)
        if sayi and len(sayi) <= 2 and sayi[0] != "0":
            oy.setdefault(int(sayi), []).append(min(puan))
    if not oy:
        return None
    s, p = max(oy.items(), key=lambda z: (len(z[1]), sum(z[1])))
    return s if max(p) > .7 else -1


def _tani(im, x, y, w, renk):
    """(sıra, benzerlik, ikinciyle fark)"""
    en = (-1, -1.0, 0.0)
    for dx, dy in ((0, 0), (.012, 0), (-.012, 0), (0, .012), (0, -.012)):
        a = _kutu_oku(im, x + dx * w, y + dy * w, w)
        if min(a.size) < 12:
            continue
        a = np.asarray(a.resize((N, N), Image.LANCZOS), float)
        k = .75 * (_REFV @ _vek(a, renk)) + .25 * (_REFT @ _birim(_duz(_yumusat(a), _TUR)))
        k = np.where(NAD == renk, k, k - .25)
        s = np.argsort(k)[::-1]
        if k[s[0]] > en[1]:
            iki = next(j for j in s if AD[j] != AD[s[0]])
            en = (int(s[0]), float(k[s[0]]), float(k[s[0]] - k[iki]))
    return en


def _baslik(im, x0, yust, p):
    """'69/76 ITEMS' yazısından (dolu, kapasite)"""
    for ust, alt in ((1.0, .35), (.95, .25), (1.15, .3)):
        b = im[max(0, round(yust - ust * p)):max(0, round(yust - alt * p)), max(0, round(x0 - .1 * p)):round(x0 + 3.4 * p)]
        if b.shape[0] < 8:
            continue
        g = b.min(-1)
        k = 48 / g.shape[0]
        g = np.asarray(Image.fromarray(g.astype(np.uint8)).resize((round(g.shape[1] * k), 48), Image.BICUBIC), float)
        for e in (.5, .6, .42):
            h = _harfler(g, e)
            if len(h) < 8:
                continue
            metin, son = "", None
            for a, c, u, v, s in h:
                r, q = _rakam(s)
                if son is not None and a - son > .55 * (v - u):
                    metin += " "
                metin += r if q > .66 and c - a < .9 * (v - u) else "?"
                son = c
            import re
            ciftler = re.findall(r"(?<!\d)(\d{1,3})/(\d{2,3})(?!\d)", metin)
            ciftler = [(int(a), int(c)) for a, c in ciftler if int(a) <= int(c) and 12 <= int(c) <= 400]
            if len(ciftler) >= 2:
                return ciftler[0], ciftler[1]
            if len(ciftler) == 1 and ciftler[0][1] >= 40:
                return None, ciftler[0]
    return None, None


def depo_oku(img):
    """None: depo ekranı değil. Yoksa {'satir': [[kutu,...]], 'silah': n, 'esya': (dolu, kap) | None, 'silah_say':...}"""
    if img.width < 300 or img.height < 200:
        return None
    img = img.convert("RGB")
    k = 1.0
    if img.width > 2600:
        k = 2600 / img.width
    elif img.width < 1500 and img.height < 900:
        k = 1.5
    im = np.asarray(img if k == 1 else img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS), float)
    z = _izgara(im)
    if not z:
        return None
    x0, sat, w, p, y0, cub = z
    kucuk = w / k < 38                  # sohbet önizlemesi gibi: sayılar okunmaz
    satirlar, taninan = [], 0
    # Üstte/altta sadece gri kutu olan satır kaçmasın
    ilk, son = sat[0][0], sat[-1][0]
    sat = [(n, y0 + n * p) for n in range(ilk - 1, son + 2)]
    for n, y in sat:
        if y < 0 or y + .93 * w > im.shape[0]:
            continue
        r = []
        for s in range(6):
            x = x0 + s * p
            if x + w > im.shape[1] + 2:
                continue
            c = [q for q in cub if abs(q[0] - x) < .06 * w and abs(q[1] - x - w) < .06 * w and abs(q[2] - y) < .06 * w]
            renk = c[0][4] if c else _renk_bak(im, x, y, w) or (0 if _gri_var(im, x, y, w) else None)
            if renk is None:
                continue
            if renk == 0 and any(q[0] - 3 <= x and q[1] + 3 >= x + w and q[1] - q[0] > 1.6 * w and abs(q[2] - y) < .06 * w for q in cub):
                continue        # silah kutusunun yarısı
            i, b, f = _tani(im, x, y, w, renk)
            ad = AD[i] if b > .66 or (b > .55 and f > .15) else None
            if renk == 0 and ad is None and b < .5:
                continue        # gri silah kutusu ya da boş yer
            a = _adet(im, x, y, w)
            taninan += ad is not None
            r.append({"s": s, "ad": ad, "renk": renk, "adet": a, "benzer": round(b, 3), "fark": round(f, 3),
                      "kutu": (x / k, y / k, w / k), "iz": _vek(np.asarray(_kutu_oku(im, x, y, w).resize((N, N), Image.LANCZOS), float), renk)})
        if r:
            satirlar.append((n, r))
    if taninan < 3 or taninan < .4 * sum(len(r) for _, r in satirlar):
        return None
    silah = any(q[1] - q[0] > 1.9 * w and q[1] - q[0] < 2.3 * w and x0 - .1 * w < q[0] < x0 + 5 * p and q[2] < satirlar[0][1][0]["kutu"][1] * k for q in cub)
    ust = min([q[2] for q in cub if x0 - .1 * w < q[0] < x0 + 5 * p + .1 * w])
    bs, be = _baslik(im, x0, ust, p)
    return {"kucuk": kucuk, "satir": [r for _, r in satirlar], "silah": silah, "silah_say": bs, "esya": be}
