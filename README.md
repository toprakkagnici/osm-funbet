# OSM FunBet

Arkadaş arası OSM ligi için **sanal jetonlu** bahis sitesi. Gerçek para yoktur.
Tamamen Railway üzerinde çalışır. Bilgisayara bağlı hiçbir parça yoktur.

- 18 takımlı lig, günde bir hafta (34 hafta, çift devre)
- Marketler: **MS 1/X/2**, **Alt/Üst 1.5 · 2.5 · 3.5**, **KG Var/Yok**, tekli veya kombine kupon
- Oranlar **kadro değeri + Elo form puanı → Poisson skor modeli** ile otomatik hesaplanır
- Sonuç girildiği anda kuponlar sonuçlanır, güçler ve oranlar güncellenir
- Mobil uyumlu sade arayüz, admin paneli telefondan kullanılabilir

## Railway'e kurulum (bir kerelik, ~5 dk)

1. **railway.com → New Project → Deploy from GitHub repo →** `osm-funbet` reposunu seç.
2. Projede **+ Create → Database → PostgreSQL** ekle.
3. Web servisine tıkla → **Variables** sekmesinde şunları ekle:
   | Değişken | Değer |
   |---|---|
   | `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (referans olarak seç) |
   | `SECRET_KEY` | uzun rastgele bir metin (oturum çerezleri için) |
   | `ADMIN_USERNAME` | `admin` (ya da istediğin ad, küçük harf) |
   | `ADMIN_PASSWORD` | admin şifren |
4. **Settings → Networking → Generate Domain** ile `xxx.up.railway.app` adresini al.
5. Siteye gir, admin hesabıyla giriş yap ve **Admin** sekmesindeki sırayı takip et:
   Takımlar → Fikstür → Kullanıcılar.

GitHub'a her push'ta Railway otomatik yeniden deploy eder.
Veritabanı tabloları ilk açılışta kendiliğinden oluşur.

**Maliyet:** Tek web servisi + Postgres, Hobby planın $5'lık kullanım kredisi içinde kalır.
Ayrı bir cron servisi **gerekmez**. Oranlar her sayfa açılışında güncel verilerle hesaplanır,
haftalık harçlık da kullanıcı siteye girdiğinde verilir. Daha da tasarruf için web servisinde
*Settings → Serverless* açılabilir: trafik yokken servis uyur, ilk istek birkaç saniye gecikir.

## Günlük kullanım

- Maçlar oynandıktan sonra **Admin → Sonuçlar** ekranında skorları girip kaydet. O kadar.
- Yanlış skor girdiysen düzeltip tekrar kaydet. Kuponlar, bakiyeler ve güçler baştan hesaplanır.
- Ertelenen/iptal maç için **İptal** kutusunu işaretle. O seçim kuponlarda 1.00 sayılır.
- Kadro değerleri değiştikçe **Admin → Takımlar**'dan güncelle (toplu yapıştırma var).

## Fikstür

OSM'nin herkese açık bir API'si olmadığı için fikstür otomatik çekilmez. İki yol var:

1. **Yapıştır:** Admin → Fikstür'e her satıra bir maç yaz:
   ```
   2026-12-06 20:00;Takım A;Takım B
   06.12.2026;Takım C - Takım D
   1;06.12.2026 20:00;Takım E;Takım F
   ```
2. **Otomatik oluştur:** Başlangıç tarihi ve saat ver; 18 takım için 34 haftalık çift devre üretilir.

## Oran modeli

| Adım | Formül |
|---|---|
| Kadro puanı | `1500 + k · ln(değer / geometrik ortalama)` (k = 180) |
| Form puanı (Elo) | 0'dan başlar; `Δ = K · G · (S − E)`, `G = ln(|gol farkı|+1)+1`, K = 24 |
| Güç | `Kadro puanı + Form puanı` |
| Beklenen gol | `d = (R_ev + 50 − R_dep)/400`, `λ_ev = μ·e^(β·d)`, `λ_dep = μ·e^(−β·d)` |
| Skor dağılımı | Poisson + Dixon-Coles düzeltmesi (0-0, 1-1 vb.) |
| Oran | `1 / (p · (1 + marj))`, marj = %6 |

`μ` (lig gol ortalaması) oynanan maçlardan öğrenilir. Bütün parametreler **Admin → Ayarlar**'dan
kod değiştirmeden ayarlanabilir. Aynı sayfada modelin geçmiş maçlardaki başarımı
(Brier skoru, log-loss, isabet oranı) gösterilir; parametreleri kıyaslamak için kullanılabilir.

## Yerelde geliştirme

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
ADMIN_PASSWORD=admin123 uvicorn app.main:app --reload   # SQLite ile çalışır
pytest
```

## Yapı

```
app/
  engine.py         oran motoru (saf fonksiyonlar)
  league.py         DB ↔ motor, puan durumu
  betting.py        kupon, sonuçlandırma, jeton hareketleri
  fixtures.py       fikstür üretimi / metin içe aktarma
  settings_store.py admin ayarları
  main.py           web rotaları
  templates/, static/
tests/
```
