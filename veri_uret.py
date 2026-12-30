"""Tanıma verisini (veri.npz) hazırlar. Sadece geliştirirken çalışır: python veri_uret.py <simge klasörü> <ekran görüntüsü klasörü>"""
import re, sys
from pathlib import Path
import numpy as np
from PIL import Image
S, G = Path(sys.argv[1]), Path(sys.argv[2])
ATLA = {"synthetics", "electronics", "chemicals", "metals"}
OZEL = {"cpu": "CPU", "c4": "C4", "uav": "UAV", "advanced-uav": "Advanced UAV", "ddos": "DDOS", "wmd-manifest": "W.M.D Manifest", "high-tenacity-fibers": "High-Tenacity Fibers", "nano-structured-alloy": "Nano-Structured Alloy",
        "prototype-rf-module": "Prototype RF Module", "self-revive-kit": "Self-Revive Kit", "sam-airburst-turret": "SAM Airburst Turret", "3-5-plate-armor-vest": "3.5-Plate Armor Vest", "flash": "Flash Grenade",
        "r-4-bio-compound": "R-4 Bio Compound", "r-18-grade-3-bio-toxin": "R-18 Grade 3 Bio Toxin", "sr-16-bio-agent-sample": "SR-16 Bio Agent Sample", "human-trial-records-r-18": "Human Trial Records R-18", "animal-trial-records-r-4": "Animal Trial Records R-4",
        "ju-kwons-glasses": "Ju-Kwon's Glasses", "reeds-helmet": "Reed's Helmet", "rexs-goggles": "Rex's Goggles", "ceramic-pup-of-loyalty": "Ceramic Pup of Loyalty", "weapons-grade-isotope": "Weapons-Grade Isotope"}
RENK = np.array([[118, 118, 118], [102, 146, 66], [52, 108, 158], [116, 102, 180], [190, 116, 58], [196, 56, 44]], float)
ad, nad, ref = [], [], []
for f in sorted(S.glob("*.webp")):
    if f.stem in ATLA:
        continue
    a = Image.open(f).convert("RGBA")
    z = Image.new("RGBA", a.size, (14, 17, 16, 255)); z.alpha_composite(a)
    im = np.asarray(z.convert("RGB"), float)
    c = np.median(im[1:5, 12:-12].reshape(-1, 3), 0)
    n = int(np.argmin(np.linalg.norm(RENK / np.linalg.norm(RENK, axis=1)[:, None] - c / np.linalg.norm(c), axis=1)))
    t = OZEL.get(f.stem)
    if not t:
        t = re.sub(r"^(\d) Plate", r"\1-Plate", f.stem.replace("-", " ").title()).replace(" Of ", " of ")
    ad.append(t); nad.append(n); ref.append(np.asarray(z.convert("RGB").resize((48, 48), Image.LANCZOS)))
# Listede çizimi olmayan ya da farklı duranlar kendi ekran görüntümüzden: (dosya, x, y, kutu, ad, nadirlik)
for f, x, y, w, t, n in (("10.webp", 594, 938, 77.5, "Keycard", 4), ("10.webp", 680, 938, 77.5, "Key", 2), ("10.webp", 852, 852, 77.5, "Trip Wire", 1),
                         ("10.webp", 766, 938, 77.5, "Key", 1)):
    im = Image.open(G / f).convert("RGB").crop((x, y, round(x + w), round(y + w))).resize((48, 48), Image.LANCZOS)
    ad.append(t); nad.append(n); ref.append(np.asarray(im))
# Rakam şablonları: doğrusu bilinen kutular ve başlık
sys.argv = [""]
np.savez("veri.npz", ad=ad, nadir=nad, ref=np.array(ref, np.uint8), rakam=np.zeros((1, 20, 12), np.uint8), rakam_ad=["x"])
import importlib, tanima
im = np.asarray(Image.open(G / "11.webp").convert("RGB"), float)
x0, sat, w, p, y0, _ = tanima._izgara(im)
print("ızgara", round(x0, 1), round(w, 2), round(p, 2), len(sat))
DOGRU = ["     1", "1 2 4 1 10 2", "7 4 10 1 1 4", "10 6 3 10 10 3", "2 10 6 2 10 10", "10 8 10 10 10 4", "10 9 2 2 3 9", "6 8 2 10 1 10", "4 10 3"]
tpl = {}
def ekle(g, metin, e=.6):
    h = [q for q in tanima._harfler(g, e) if q[3] - q[2] > 15]
    if len(h) >= len(metin):
        for q, c in zip(h[-len(metin):], metin): tpl.setdefault(c, []).append(q[4])
    else: print("atla", metin, len(h))
for r, l in enumerate(DOGRU):
    l = l.split()
    for s, v in enumerate(l):
        s = 5 if r == 0 else s
        x, y = x0 + s * p, y0 + (sat[0][0] + r) * p
        k = im[round(y + .085 * w):round(y + .36 * w), round(x + .52 * w):round(x + .985 * w)].min(-1)
        b = 40 / k.shape[0]
        ekle(np.asarray(Image.fromarray(k.astype(np.uint8)).resize((round(k.shape[1] * b), 40), Image.BICUBIC), float), v)
def serit(dosya, kutu, metin, e=.55):
    g = np.asarray(Image.open(G / dosya).convert("RGB").crop(kutu), float).min(-1); k = 48 / g.shape[0]
    g = np.asarray(Image.fromarray(g.astype(np.uint8)).resize((round(g.shape[1] * k), 48), Image.BICUBIC), float)
    h = [q for q in tanima._harfler(g, e)]
    print(dosya, metin, len(h))
    if len(h) == len(metin):
        for q, c in zip(h, metin):
            if c != "_": tpl.setdefault(c, []).append(q[4])
serit("11.webp", (425, 108, 552, 138), "11/18WEAPONS")
serit("11.webp", (583, 108, 692, 138), "69/76ITEMS")
serit("10.webp", (420, 94, 549, 124), "11/18WEAPONS")
serit("10.webp", (581, 94, 691, 124), "69/76ITEMS")
serit("11.webp", (1350, 60, 1422, 92), "246,635")
serit("10.webp", (1358, 45, 1432, 77), "246,635")
rk, ra = [], []
for c, l in sorted(tpl.items()):
    if c == ",": continue
    l = np.array(l)
    rk.append(l.mean(0)); ra.append(c)
    print(c, len(l), end=" | ")
np.savez_compressed("veri.npz", ad=ad, nadir=nad, ref=np.array(ref, np.uint8), rakam=np.array(rk).astype(np.uint8), rakam_ad=ra)
print("\n", len(ad), Path("veri.npz").stat().st_size)
