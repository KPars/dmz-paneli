# DMZ Paneli

Modern Warfare 4 **DMZ** için Windows uygulaması. Deponun ekran görüntüsünü okur, hangi yükseltmeye hangi malzemeden kaç tane kaldığını gösterir.

- **Depo okuma:** Depo ekranının görüntüsünü alınca eşyaları ve adetlerini okur. Depo tek ekrana sığmıyorsa kaydırıp ikinci bir görüntü al, panel ikisini birleştirir.
- **Yükseltmeler:** 32 yükseltmenin malzemeleri, elindeki ve eksik adetler tek ekranda.
- **Tıkla, kopyala:** Yükseltmeye tıklayınca eksikler panoya kopyalanır: `9x Nylon Cloth, 1x Power Regulator`
- **Yaptım:** Yükseltmeyi oyunda yapınca bas, harcanan malzemeler depodan düşer.

## Kullanım

1. [DMZ.Paneli.exe](https://github.com/KPars/dmz-paneli/raw/indir/DMZ.Paneli.exe) dosyasını indir ve aç. Kurulum gerekmez.
2. Oyunda 3D Printer ekranındaki yükseltme listesini aç ve ekran görüntüsü al. Panel seviyelerini kendisi ayarlar. İstersen "Tüm yükseltmeler" sekmesinden elle de seçebilirsin.
3. Depoyu aç, onun da görüntüsünü al (`Win + Shift + S`, `Win + Print Screen` ya da `Win + Alt + Print Screen`). Panel görüntüyü kendisi yakalar. Resmi pencereye sürükleyebilir ya da `Ctrl + V` ile yapıştırabilirsin.

Exe imzasız olduğu için Windows ilk açılışta uyarabilir: **Ek bilgi → Yine de çalıştır**.

## Gizlilik

Panel oyuna bağlanmaz, oyun dosyalarına ve hafızasına dokunmaz, yalnızca ekran görüntüsüne bakar. Görüntüler bilgisayardan çıkmaz. Kayıtlar `%USERPROFILE%\.dmz_panel` klasöründe durur.

## Kaynaktan çalıştırma

Windows 10/11 ve Python 3.13 ile:

```powershell
python -m pip install -r requirements.txt
python panel.pyw
```

Exe derlemek için (çıktı: `cikti\DMZ Paneli.exe`):

```powershell
powershell -ExecutionPolicy Bypass -File derle.ps1
```

| Dosya | Görevi |
| --- | --- |
| `panel.pyw` | Uygulamanın kendisi: pencere, ekran görüntüsü yakalama, kayıt |
| `arayuz.html` | Arayüz |
| `tanima.py`, `veri.npz` | Depo ekranını okuyan görüntü tanıma ve örnekleri |
| `okuma.py` | Yükseltme ekranını ve soldaki listeyi Windows'un yazı tanımasıyla okur |
| `yukseltmeler.json` | Yükseltmelerin istediği malzemeler |
| `veri_uret.py` | `veri.npz` dosyasını yeniden üretir |

## Kaynaklar

Yükseltme tarifleri ve eşya simgeleri: [CODCentral](https://codcentral.net/blog/mw4-dmz-3d-printer-recipes/). Oyun güncellenince tarifler değişebilir, farklıysa oyundaki doğrudur.

Resmî olmayan bir hayran projesidir. Call of Duty ve oyun görselleri Activision'a aittir.
