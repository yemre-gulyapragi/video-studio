# Video Studio – Proje Fikri ve Tasarım Dokümanı

> Kişisel kullanım için, yapay zeka ile otomatik video üreten stüdyo uygulaması.
> İlk kayıt: 27 Eylül 2026 · Kararlar işlendi: 1 Ekim 2026
> Kaynak: 27 Eylül planı + 29 Eylül kararları (o gün dosyaya yazılamamıştı).

---

## 1. Özet

Tek kullanıcılı, bilgisayarda çalışan bir "video fabrikası". Kullanıcı bir **workflow** oluşturur, formatı, süreyi, dili, tarzı ve karakterleri bir kere kilitler. Sonrasında sadece **konu** girer. Sistem hikayeyi yazar (veya kullanıcı kendisi yazar), sahnelere böler, karakter tutarlı görseller üretir, videoya çevirir, seslendirir, dudak senkronu yapar, altyazı ve müzik ekler ve final videoyu belirlenen klasöre kaydeder.

**Temel prensipler:**
- Şifre yok, uygulama açılınca direkt panel gelir.
- Mümkün olan her şey **yerelde ve ücretsiz** çalışır.
- **Sadece ticari kullanıma açık, ücretsiz, açık kaynak modeller** kullanılır (29 Eylül kararı). Her modelin yanında lisansı görünür. Ticari kullanıma kapalı modeller (XTTS v2, InstantID / InsightFace, Wav2Lip) varsayılan listeden çıkarıldı.
- **İstisna:** Hikaye ve senaryo **Gemini API ücretsiz kotasında** kalır (1 Ekim 2026). Açık kaynak değildir. Yerel hikaye modeli yok.
- Pahalı adımlardan önce **onay noktaları** vardır.
- Zorunlu ayarlardan biri eksikse üretim **başlatılamaz** (çöp video çıkmasın diye).
- Kuyruk **kaldığı yerden devam eder**, bilgisayar kapansa bile iş kaybolmaz.
- **Bir video baştan sona tek işçide** üretilir. Laptop ve bulut farklı video modelleri kullandığı için sahneler karışık işçilere dağıtılmaz.

---

## 2. Donanım Durumu

| Bileşen | Değer |
|---|---|
| Ekran kartı | NVIDIA GeForce RTX 4050 Laptop |
| Ekran kartı belleği (VRAM) | 6 GB |
| Sistem RAM'i | 16 GB |

**Sonuç:** Görsel, seslendirme, dudak senkronu ve altyazı yerelde rahat çalışır. Video üretimi yerelde çalışır ama **yavaştır** (60 saniyelik bir Reels birkaç saat sürebilir). Bu yüzden karma sahne modu, kaldığı yerden devam eden kuyruk ve saatlik bulut işçisi sisteme eklenmiştir.

---

## 3. Kullanım Senaryosu (Adım Adım)

1. Uygulama açılır, şifre sormadan **Dashboard** gelir.
2. **Yeni Workflow** oluşturulur ve isim verilir.
3. Workflow ayarları yapılır ve kilitlenir:
   - Platform ve format
   - Süre
   - Dil (Türkçe / İngilizce)
   - Görsel tarz
   - İçerik türü (hikaye, anlatım, skeç; workflow'a göre değişir)
   - Anlatıcı (ayrı ses / bir karakter anlatır / yok)
   - Altyazı stili
   - Genel prompt (workflow'un kimliği)
   - Karakterler (fotoğraf veya tariften üretim, tarif, ses, isteğe bağlı ücretli LoRA)
   - Sahne modu
   - Çıktı klasörü
4. Her yeni video için **konu** girilir (veya konu kuyruğuna toplu konu eklenir).
5. **Hikaye modu** seçilir: yapay zeka yazar veya kullanıcı kendisi yazar.
6. Hikaye ve diyaloglar senaryo olarak çıkar. **Onay 1** (uygulama veya, laptop açıkken, Telegram).
7. Senaryo sahnelere bölünür, her sahne için karakter referanslı görsel üretilir. **Onay 2** (sadece uygulamada).
8. Sistem videoya uygun müziği tarif eder. Etiketli kütüphaneden bir parça önerir; kullanıcı onaylar veya o video için kendi dosyasını atar. **Müzik onaylanmadan üretim başlamaz.**
9. **Kontrol ekranı** tüm ayarları, tahmini süreyi ve maliyeti gösterir. Varsayılan işçi laptopdur. Kullanıcı isterse bu iş için **“Buluta gönder”** der.
10. Üretim başlar: video klipler, seslendirme, dudak senkronu veya basit ağız hareketi, altyazı, müzik ve birleştirme.
11. Final video ve yan dosyalar çıktı klasörüne düşer.
12. Buluta yalnızca elle gönderilen iş gider. Bilgisayar kapanınca, süre dolunca, hata olunca veya bilgisayar meşgulken iş kendiliğinden buluta geçmez. Laptopta yarım kalan iş, uygulama açılınca kaldığı klipten devam eder.

---

## 4. Arayüz

### 4.1 Sol Menü

| Menü | İçerik |
|---|---|
| **Dashboard** | Workflow kartları, son üretilen videolar, kuyruk durumu, aylık bulut harcaması |
| **Workflow'lar** | Workflow listesi: oluştur, düzenle, kopyala, sil |
| **Karakter Kütüphanesi** | Tüm karakterler, fotoğrafları, tarifleri ve sesleri. Birden fazla workflow'da kullanılabilir. |
| **Müzik Kütüphanesi** | Etiketli parçalar (duygu, tempo, tür). Sistem öneriyi buradan yapar. |
| **API / Motor Ayarları** | Gemini API anahtarı, ComfyUI bağlantısı, RunPod API anahtarı, model seçimleri ve her modelin lisans bilgisi |
| **Üretim Kuyruğu** | Bekleyen, çalışan, yarım kalan ve biten işler |
| **Ayarlar** | Varsayılan klasör, güç yönetimi, arka plan modu, ısı koruması |

### 4.2 Ekranlar

1. **Dashboard:** Workflow kartları ve hızlı "Yeni Video" butonu.
2. **Workflow Oluşturma / Düzenleme:** Tüm zorunlu ayarlar. Eksikler kırmızı gösterilir.
3. **Karakter Kilitleme:** Gerçek fotoğraf yükleme veya tariften aday üretip seçme, sabit tarif, ses örneği veya hazır ses, ses önizleme, isteğe bağlı LoRA eğitimi. LoRA bulutta bir kere, ücretli yapılır. Eğitim yoksa referans görsel ve sabit tarif yeter.
4. **Konu Girişi:** Tek konu veya toplu konu listesi, hikaye modu seçimi.
5. **Hikaye Onayı (Onay 1):** Senaryoyu okuma, düzenleme, yeniden yazdırma, onaylama.
6. **Storyboard Onayı (Onay 2):** Sahne görselleri grid halinde gösterilir. Her sahne için "yeniden üret", "prompt düzenle", "video / kamera hareketi" seçimi yapılır. Bu onay sadece uygulamada verilir.
7. **Müzik Atama:** Sistem duygu, tempo, tür ve videonun hangi bölümünde müziğin değişeceğini yazar. Etiketli kütüphaneden uygun parçayı önerir; kullanıcı onaylar. İsterse o video için kendi dosyasını atar. Onaylanmadan üretim başlamaz.
8. **Kontrol Ekranı:** Tüm ayarların özeti, tahmini süre ve maliyet. Varsayılan işçi laptopdur. İstenirse “Buluta gönder”, sonra “Üretimi Başlat”.
9. **Üretim Kuyruğu:** İlerleme çubukları, sahne bazında durum, duraklat / devam et / iptal.
10. **Sonuç Ekranı:** Final video önizleme, klasörü açma, sahneleri tek tek yeniden üretme.

Uygulama gerçek bir **masaüstü penceresi** olarak açılır. Masaüstü kısayoluna çift tıklanınca arayüz, Python arka ucu, ComfyUI ve Telegram botu kendiliğinden başlar. Şifre yok. Ayrı bir telefon arayüzü yok.

---

## 5. Workflow Ayarları (Hepsi Zorunlu)

### 5.1 Platform ve Format

| Platform | En-boy oranı | Çözünürlük (hedef) |
|---|---|---|
| Instagram Reels | 9:16 | 1080x1920 |
| YouTube Shorts | 9:16 | 1080x1920 |
| TikTok | 9:16 | 1080x1920 |
| YouTube (uzun video) | 16:9 | 1920x1080 |
| Instagram gönderi | 4:5 | 1080x1350 |
| Instagram kare | 1:1 | 1080x1080 |

### 5.2 Süre
Seçenekler: 15 sn, 30 sn, 60 sn, 90 sn, 3 dk, 5 dk, 10 dk ve üzeri.
Sistem süreye göre sahne sayısını otomatik hesaplar (1 klip ≈ 5–10 sn).

### 5.3 Dil
- **Türkçe** veya **İngilizce** (sadece bu ikisi).
- Dil seçimi şunları belirler:
  - Hikaye ve diyalogların dili
  - Seslendirme dili (karakterin klonlanmış sesi iki dilde de kullanılabilir)
  - Altyazı dili
  - Kapak metni, başlık ve açıklama dili

### 5.4 Görsel Tarz
Hazır ayarlar: Gerçekçi / Sinematik, 3D (Pixar tarzı), Anime / 2D, ve eklenebilir özel tarzlar.
Tarz, her sahne prompt'una otomatik eklenir ve workflow boyunca sabit kalır.

### 5.5 Genel Prompt
Workflow'un kimliği: kanal konsepti, ton, anlatım tarzı, hedef kitle, kaçınılacak şeyler.

### 5.6 İçerik Türü
Workflow'a göre değişir: hikaye / masal / dram, anlatımlı içerik, komedi skeçi. Anlatıcı ve diyalog yapısını bu seçim belirler.

### 5.7 Anlatıcı
Üç seçenekten biri:
- Karakterlerden bağımsız ayrı bir anlatıcı sesi
- Anlatıcı da bir karakter olarak tanımlansın
- Anlatıcı yok

### 5.8 Altyazı Stili
- Videoya gömülü, kelime kelime vurgulu (Reels / TikTok)
- Videoya gömülü, klasik alt satır
- Sadece `.srt` dosyası, videoya gömülmesin

### 5.9 Karakterler (Kilitlenir)
Karakter iki yoldan oluşturulur:
- **Gerçek fotoğraf:** kullanıcının kendisi veya izin verdiği biri
- **Tariften üretim:** sistem birkaç aday üretir, beğenilen referans olarak kilitlenir

Her karakter için:
- **Referans görseller** (birden fazla açı önerilir)
- **Sabit metin tarifi** (yüz, saç, yaş, kıyafet, ayırt edici özellikler). Her sahne prompt'una otomatik eklenir.
- **İsteğe bağlı LoRA:** bulutta bir kere, ücretli eğitilir. Tutarlılığın asıl garantisi budur. 6 GB'ta eğitim pratik değildir. Eğitim yapılmazsa referans görsel ve sabit tarif yeter.
- **Sabit ses** (birkaç saniyelik örnekten klonlanır veya hazır ses seçilir)
- İsim ve kısa kişilik açıklaması (hikaye yazımında kullanılır)

Karakterler kilitlendikten sonra değişmez, tüm videolarda aynı görünür ve aynı sesle konuşur. Bir karakter birden fazla workflow'da kullanılabilir.

Bir sahnede birden fazla karakter görünebilir, ama o sahnede **sadece biri konuşur**.

### 5.10 Sahne Modu
- **Tam video:** Her sahne gerçek video klip olur. En kaliteli, en yavaş.
- **Karma (varsayılan):** Sadece konuşma ve aksiyon sahneleri video olur. Diğerleri görsel üzerine kamera hareketiyle (yakınlaşma, kaydırma) yapılır. Yaklaşık yarı yarıya zaman ve maliyet tasarrufu sağlar.
- Uzun YouTube videoları için karma mod özellikle önerilir.

### 5.11 İşçi
Workflow'a kilitlenen otomatik bir işçi kuralı yoktur. Varsayılan her zaman laptopdur.
- **Laptop:** ücretsiz, yavaş. Üretim burada başlar.
- **Buluta gönder:** kullanıcı bir iş için açıkça isterse o video baştan sona RunPod'da üretilir. Hızlıdır, ücretlidir.
- Kapanış, süre limiti, hata veya meşguliyet işi kendiliğinden buluta taşımaz.

### 5.12 Çıktı Klasörü
Videoların kaydedileceği klasör.

### 5.13 Hikaye Modu
- **Yapay zeka yazar:** Genel prompt, konu ve karakterlerden hikaye ve diyalog üretir.
- **Manuel:** Kullanıcı hikayeyi kendisi yazar. Sistem sadece sahnelere böler.

---

## 6. Zorunlu Alan Kontrolü

Aşağıdakilerden biri eksikse **"Üretimi Başlat" butonu kilitli kalır** ve eksik alanlar kırmızıyla gösterilir:

- [ ] Workflow adı
- [ ] Platform ve format
- [ ] Süre
- [ ] Dil
- [ ] Görsel tarz
- [ ] İçerik türü
- [ ] Anlatıcı seçimi
- [ ] Altyazı stili
- [ ] Genel prompt
- [ ] En az bir karakter (referans görsel + tarif + ses)
- [ ] Konu
- [ ] Hikaye modu
- [ ] Sahne modu
- [ ] Çıktı klasörü
- [ ] Müzik onayı (kütüphane önerisi onaylanır veya o video için dosya atanır)

Toplu konu kuyruğunda da her video için iki onay zorunludur. Otomatik onay yok.

Ek olarak üretim öncesi **kontrol ekranı** tüm ayarları özetler. Örnek:

> Reels 9:16 · 60 sn · Türkçe · Anime · 2 karakter · Karma mod · İşçi: Laptop
> Tahmini süre: 2 saat 40 dk · Tahmini maliyet: 0 TL

---

## 7. Üretim Akışı (Teknik)

```
Konu
  → Hikaye / Diyalog                                 [Onay 1: uygulama veya Telegram]
  → Senaryo: sahne listesi (kim, ne diyor, hangi duygu, kamera, ortam)
  → Sahne görselleri (karakter referanslı / LoRA)    [Onay 2: sadece uygulama]
  → Müzik tarifi + kütüphane önerisi veya elle dosya     [onay zorunlu]
  → Kontrol ekranı                                   [Son onay]
  → Aşama aşama üretim (6 GB aynı anda bir model tutar):
       1. Tüm sahne görselleri
       2. Tüm seslendirmeler
       3. Tüm video klipler veya kamera hareketleri
       4. Dudak senkronu veya basit ağız hareketi
  → Altyazı (ses dosyasından otomatik)
  → Atanan müzikle FFmpeg birleştirme
  → Çıktı klasörüne kayıt
```

6 GB ekran belleği birden fazla modeli aynı anda tutamaz. Üretim sahne sahne model değiştirerek değil, **aşama aşama** gider. Aksi halde modeller sürekli yüklenip boşaltılır.

### 7.1 Karakter Tutarlılığı
- Asıl yöntem, karakter başına bir kere eğitilen **LoRA**.
- LoRA yoksa referans görsel + sabit tarif kullanılır. InstantID ve InsightFace ticari kullanıma kapalı olduğu için kullanılmaz.
- Aynı karede iki karakter en zor kısımdır. İki LoRA birbirine karışabilir. Bölgesel prompt veya tek tek boyama (inpaint) gerekir.
- Video, bu tutarlı görselden üretilir (görselden video).

### 7.2 Konuşan Karakterler
1. Senaryo her replik için konuşan karakteri, metni ve duyguyu belirtir.
2. Her replik o karakterin sesiyle seslendirilir.
3. Sahne videosu üretilir.
4. **Gerçekçi ve 3D tarzda** gerçek dudak senkronu (MuseTalk) uygulanır. 3D'de yüz bulunamazsa (hayvan karakter) basit ağız aç-kapaya düşülür.
5. **Anime ve özel tarzda** sese göre basit ağız aç-kapa hareketi kullanılır. Bu kendi kodumuzla yapılır.

### 7.3 Müzik
Sistem videoya uygun müziği tarif eder: duygu, tempo, tür, hangi saniyede değişeceği. Etiketli bir müzik kütüphanesinden uygun parçayı önerir. Kullanıcı öneriyi onaylar veya o video için kendi dosyasını atar. Müzik onaylanmadan üretim başlamaz. Müzik yapay zeka ile üretilmez.

---

## 8. Kullanılacak Modeller ve Araçlar

Kural: varsayılan olarak **ticari kullanıma açık, ücretsiz, açık kaynak** modeller. Arayüzde her modelin lisansı yazılır. Yeni sürüm çıkınca lisans tekrar kontrol edilir. Aşağıdaki isimler 29 Eylül önerisidir; kurulumdan önce lisans bir kez daha doğrulanır.

**Kullanılmayacaklar:** XTTS v2 (ticari kapalı), InstantID / InsightFace (ticari kapalı), Wav2Lip (ticari kapalı).

### 8.1 Yerel ve Ücretsiz (Varsayılan)

| İş | Araç / Model | Not |
|---|---|---|
| Hikaye ve senaryo | **Gemini API** (ücretsiz kota) | Kilitli istisna (1 Ekim 2026). Açık kaynak değil. Yerel hikaye modeli yok. |
| Karakter tutarlı görsel | **SDXL + isteğe bağlı karakter LoRA'sı** | LoRA bulutta bir kere, ücretli eğitilir, sonra 6 GB'ta kullanılır. LoRA yoksa referans görsel (IP-Adapter Plus, Apache 2.0) + sabit tarif. Hızlı mod SDXL-Lightning 8 adım. |
| Görselden video | **LTX-Video 2B 0.9.8 distilled** (fp8) + T5-XXL fp8 | LTXV Open Weights License 0.X: yıllık geliri 10 milyon doların altındakilere ticari dahil ücretsiz; içeriğin yapay zeka ile üretildiği belirtilmeli. T5 Apache 2.0. 6 GB'ta 576×1024, 6.7 sn'lik sahne ~70 sn. |
| Seslendirme | **Chatterbox Multilingual** | XTTS yerine. Türkçe ve ses klonlama. MIT (1 Ekim 2026 doğrulandı). |
| Dudak senkronu (gerçekçi) | **MuseTalk 1.5** + sd-vae-ft-mse + whisper-tiny | MIT · MIT · Apache 2.0. Yüz bulucu YuNet (MIT); DWPose, S3FD ve yüz ayrıştırıcı kullanılmaz. LatentSync InsightFace istediği ve 8 GB+ VRAM gerektirdiği için seçilmedi. Wav2Lip yok. |
| Ağız hareketi (anime / 3D) | Kendi kodumuz | Sese göre çene açma. Ağız YuNet yüz kutusundaki koyu çizgiden bulunur (hayvan karakterlerde de). Lisans derdi yok. |
| Altyazı | **faster-whisper** + Whisper large-v3-turbo | Türkçe ve İngilizce, MIT. Metin senaryodan, zaman Whisper'dan. |
| Kamera hareketi sahneleri | **FFmpeg** (zoompan) | Anında, ücretsiz |
| Birleştirme | **FFmpeg** | |
| Yerel model motoru | **ComfyUI** | Uygulama arka planda ComfyUI'a iş gönderir, model değiştirmek kolay |

### 8.2 Bulut (Saatlik, Gerektiğinde)
- **RunPod Serverless:** Sadece iş varken çalışır, saniye bazında ücret.
- Bulutta 24 GB'lık kartlar (RTX 4090 / 3090 / A5000 / L4) kullanılır. Bu sayede daha kaliteli video modelleri (örneğin Wan, Apache 2.0) çalıştırılabilir.
- Uzun videoda RunPod iş süresi limiti aşılırsa, iş bitince kendini kapatan saatlik bir makine (Pod) kullanılır.
- Bulut yalnızca kullanıcı o iş için “Buluta gönder” derse çalışır.
- Aylık tavan yoktur. Harcama dashboard'da görünür ve uyarı verir. Limit dolunca işçiyi kapatan bir kural yoktur.
- Deneysel alternatif: **Kaggle** (haftalık ücretsiz ekran kartı kotası, kullanım şartları kontrol edilecek). İleride.

---

## 9. İşçi (Worker) Sistemi

Uygulama işleri kuyruğa koyar, **işçiler** kuyruktan iş alıp üretir.

### 9.1 İşçi 1: Laptop (Varsayılan, Ücretsiz)
- Yerel ComfyUI, seslendirme, dudak senkronu ve faster-whisper ile çalışır.
- Tamamen ücretsiz.
- 6 GB yüzünden üretim aşama aşama gider.

### 9.2 İşçi 2: RunPod (Saatlik)
- Yalnızca kullanıcı bir iş için **“Buluta gönder”** derse kullanılır.
- **Bir video tek işçide biter.** Yarısı laptopta, yarısı bulutta üretilmez.
- Gönderilen paket: senaryo, onaylı görseller, LoRA'lar, ses örnekleri, onaylı müzik, ayarlar.
- Kapanış, süre dolması, hata veya meşguliyet paketi kendiliğinden göndermez.
- Onaylanmamış işler bekler. PC kapalıyken yeni onay verilemez.
- Sonuçlar bulut depoda bekler, uygulama açıldığında çıktı klasörüne iner.

### 9.3 Telegram
- Yalnızca laptop açıkken çalışır. 7/24 sunucu yok.
- Yalnızca **hikaye onayı** (Onay 1): onayla, yeniden yaz, not ekleyip yeniden yaz.
- Storyboard, müzik ve yeni konu Telegram'dan yapılmaz.

### 9.3 İleride Eklenebilecek İşçiler
- Aylık kiralık ekran kartlı sunucu (üretim artarsa). Sadece yeni bir işçi olarak bağlanır, sistemin geri kalanı değişmez.

---

## 10. Kuyruk ve Güç Yönetimi

Bilgisayar gece boyunca açık kalamayacağı için:

### 10.1 Kaldığı Yerden Devam
- Her klip bittiği anda diske kaydedilir ve "tamamlandı" işaretlenir.
- Bilgisayar kapanırsa sadece o an üretilen klip yarım kalır.
- Uygulama açılınca "X iş yarım kaldı, devam edilsin mi?" diye sorar ve eksik klipten devam eder.
- Uzun bir iş birkaç güne bölünerek bitirilebilir.

### 10.2 Arka Plan Modu
- Ekran kartını tam kullanmadan çalışır, kullanıcı hafif işler yaparken üretim devam eder.
- Oyun veya ağır bir uygulama açılırsa otomatik duraklar.

### 10.3 Akıllı Kapanma
- **"Kuyruk bitince bilgisayarı kapat"**
- **"Saat XX:XX'te dur ve kapat"** (o anki klibi bitirip kapanır)
- Kapanış işi buluta göndermez. Yarım kalan klip diskte kalır ve sonraki açılışta devam eder.

### 10.4 Koruma
- İş sürerken Windows'un uyku moduna geçmesi engellenir.
- Şarj kablosu takılı değilse uyarı verilir.
- **Isı koruması:** Belirli sayıda klipten sonra soğuma molası.

### 10.5 Hız Optimizasyonları
- Klipler düşük çözünürlükte üretilip sonra büyütülür (upscale).
- Karma sahne modu varsayılan olarak açık.
- Kontrol ekranında tahmini süre gösterilir.

---

## 11. Maliyet Takibi

- Kontrol ekranında her iş için **tahmini bulut maliyeti** gösterilir (yerelde 0 TL).
- Dashboard'da **aylık toplam bulut harcaması** tutulur ve uyarı olarak gösterilir.
- Aylık tavan yoktur. Harcama belli bir rakamı aşınca bulut işçisini kapatan bir kural yoktur.
- Amaç: "Aylık sunucu almak mantıklı mı?" kararını gerçek rakamlarla vermek.

---

## 12. Konu Kuyruğu (Toplu Üretim)

- Bir workflow'a birden fazla konu yapıştırılabilir (her satır bir konu).
- Sistem hikayeleri sırayla yazar ve onaya sunar.
- Onaylananlar sırayla üretime girer.
- Her video için Onay 1 ve Onay 2 zorunludur. Toplu işte de otomatik geçiş yoktur.
- Seri içerik üretimi için idealdir.

---

## 13. Çıktı Klasör Yapısı

```
<Çıktı Klasörü>/
└── <Workflow Adı>/
    └── 2026-09-27_<konu-kisa-adi>/
        ├── final.mp4              # Final video
        ├── kapak.jpg              # Kapak görseli
        ├── senaryo.txt            # Hikaye ve diyaloglar
        ├── baslik_aciklama.txt    # Başlık, açıklama, hashtag
        ├── altyazi.srt            # Altyazı dosyası
        ├── sahneler/
        │   ├── sahne_01.png
        │   ├── sahne_01.mp4
        │   ├── sahne_02.png
        │   └── ...
        └── ses/
            ├── replik_01.wav
            └── ...
```

---

## 14. Teknoloji Yığını

| Katman | Teknoloji |
|---|---|
| Arayüz | **Next.js** (statik derleme), masaüstü kabuğu olarak **Electron** |
| Arka uç ve kuyruk | **Python – FastAPI** |
| Veritabanı | **SQLite** |
| Yerel model motoru | **ComfyUI** (API üzerinden) |
| Seslendirme | **Chatterbox Multilingual** (XTTS yerine, MIT) |
| Dudak senkronu | Gerçekçi: **LatentSync** veya **MuseTalk**. Anime/3D: kendi ağız hareketi kodu |
| Altyazı | **faster-whisper** |
| Hikaye | **Gemini API** ücretsiz kota (kilitli istisna, açık kaynak değil) |
| Karakter tutarlılığı | **SDXL**. LoRA isteğe bağlı, bulutta bir kere ücretli |
| Video işleme | **FFmpeg** |
| Bulut işçi | **RunPod Serverless** |
| Bildirim / Onay 1 | **Telegram botu** (yalnızca laptop açıkken) |

---

## 15. Veri Yapısı (Taslak)

### Workflow
- id, ad, platform, format (en-boy oranı), süre, dil, görsel tarz, içerik türü, anlatıcı, altyazı stili, genel prompt, sahne modu, çıktı klasörü, oluşturma tarihi

### Karakter
- id, ad, kişilik açıklaması, sabit tarif, referans görseller, oluşturma yolu (fotoğraf / tariften), LoRA yolu (varsa, ücretli tek seferlik eğitim), ses örneği / ses kimliği
- Workflow ile çoka-çok ilişki (bir karakter birden fazla workflow'da kullanılabilir)

### Müzik
- id, dosya yolu, etiketler (duygu, tempo, tür)
- Video ile: önerilen parça, onay durumu, ya da o videoya elle atanan dosya

### Video (İş)
- id, workflow_id, konu, hikaye modu, durum (taslak / hikaye onayı bekliyor / storyboard onayı bekliyor / müzik bekliyor / kuyrukta / üretiliyor / buluta gönderildi / yarım kaldı / tamamlandı / hata), senaryo, müzik tarifi, müzik dosyası, işçi (laptop, ya da kullanıcı “buluta gönder” dediyse runpod), tahmini süre, tahmini maliyet, gerçek maliyet, çıktı yolu

### Sahne
- id, video_id, sıra, açıklama, görsel prompt'u, konuşan karakter, replik, duygu, kamera hareketi, tip (video / kamera hareketi), görsel yolu, ses yolu, klip yolu, durum

### İşçi
- id, tip (laptop / runpod), durum (aktif / boşta / kapalı), son görülme

### Harcama
- id, video_id, işçi, süre, tutar, tarih

---

## 16. Kapsam Dışı (Şimdilik)

- Sosyal medyaya otomatik yükleme (videolar sadece klasöre düşer)
- 7/24 çalışan sunucu / VDS (ileride üretim artarsa değerlendirilecek)
- Tailscale / Syncthing (sunucu olmadığı için gerek yok)
- Telefondan panel veya PC kapalıyken onay
- Türkçe ve İngilizce dışındaki diller
- Ticari kullanıma kapalı modeller
- Yapay zeka ile müzik üretimi (müzik kütüphaneden onaylanır veya dosya atanır)

---

## 17. İleride Değerlendirilebilecekler

- **Aylık ekran kartlı sunucu:** Üretim artarsa. Araştırılan seçenekler:
  - EniyiSunucum – "Ekran Kartlı Dedicated Sunucu", RTX A4000 16 GB, ~14.600 TL/ay'dan
  - KavesNET – RTX A4000 16 GB ~9.000 TL/ay, RTX A5000 24 GB ~18.000 TL/ay
  - SistemDC – RTX 5060 Ti 16 GB / RTX 5090 32 GB, ~14.000 TL/ay'dan
  - Hetzner – GPU Server (GEX44)
- **Ucuz VDS + işçi mimarisi:** Panel 7/24 açık, telefondan onay verme.
- **Otomatik sosyal medya paylaşımı.**
- **Kaggle işçisi** (ücretsiz, deneysel).

> Fiyatlar 27 Eylül 2026 tarihinde sitelerden alınmıştır, değişebilir.

---

## 18. Geliştirme Yol Haritası

### Aşama 1 – İskelet ve Arayüz
- Next.js + FastAPI + SQLite proje yapısı
- Sol menü, Dashboard, Workflow oluşturma, Karakter Kütüphanesi
- Zorunlu alan kontrolü
- Sahte (mock) üretim ile arayüzün uçtan uca denenmesi

### Aşama 2 – Hikaye ve Senaryo
- Gemini entegrasyonu
- Hikaye modu (yapay zeka / manuel)
- Senaryo ve sahne bölme
- Hikaye onay ekranı

### Aşama 3 – Yerel Kurulum ve Görsel
- ComfyUI kurulumu ve SDXL
- İsteğe bağlı bulut LoRA eğitimi
- Storyboard onay ekranı

### Aşama 4 – Ses, Video ve Birleştirme
- Ticari kullanıma açık ses klonlama (Chatterbox önerisi, lisans doğrulanacak)
- FramePack / LTX-Video ile görselden video
- Gerçekçi dudak senkronu ve anime/3D basit ağız hareketi
- faster-whisper altyazı
- Zorunlu müzik onayı (kütüphane önerisi veya elle dosya)
- FFmpeg kamera hareketi ve birleştirme
- Çıktı klasör yapısı

### Aşama 5 – Kuyruk ve Güç Yönetimi
- Kaldığı yerden devam
- Arka plan modu, akıllı kapanma, uyku engelleme, ısı koruması
- Konu kuyruğu

### Aşama 6 – Bulut İşçi
- RunPod Serverless entegrasyonu
- Bir video tek işçi kuralı
- İş başına elle “Buluta gönder”
- Harcama takibi ve dashboard uyarısı (otomatik kesme yok)
- Telegram'dan hikaye onayı (laptop açıkken)

### Aşama 8 – Bulut imajı, LoRA ve son düzenlemeler (2 Ekim 2026, yapıldı)
- Açılış ekranı workflow oluşturma; altında var olan workflow'lar. Menü: Workflow oluştur, Dashboard, karakterler, müzik, kuyruk, API / Motor, Ayarlar.
- Çok yüzlü sahnede dudak senkronu konuşan karakterin yüzüne yapılır.
- RunPod imajı (`cloud/Dockerfile`), akışlı çıktı, bulutta karakter LoRA eğitimi ve LoRA'nın sahne görsellerinde kullanımı.

---

## 19. Konuşulan Fikir ve Karar Listesi

### Fikir
Tek kullanıcılı video fabrikası. Kanal kimliği bir workflow olarak bir kere kilitlenir. Sonra sadece konu girilir. Sistem hikayeyi yazar, sahnelere böler, karakteri aynı tutar, seslendirir, dudak senkronu yapar, altyazı ve müzik ekler, videoyu klasöre bırakır.

### 27 Eylül 2026 – kabul edilenler
- Şifresiz panel, doğrudan dashboard.
- Platform ve format: Reels, Shorts, TikTok (9:16), uzun YouTube (16:9), Instagram 4:5 ve 1:1.
- Süre seçenekleri ve süreye göre otomatik sahne sayısı.
- Dil yalnızca Türkçe veya İngilizce. Dil; hikaye, ses, altyazı ve kapak metnini birlikte belirler.
- Görsel tarz workflow'a kilitlenir: gerçekçi, 3D, anime, özel tarz.
- Genel prompt, kilitli karakterler (görsel, tarif, ses), hikaye modu (yapay zeka veya manuel).
- İki onay: hikaye, sonra storyboard. Sonra kontrol ekranı. Eksik zorunlu alan varsa üretim başlamaz.
- Karma sahne modu varsayılan. Konuşma ve aksiyon video, diğerleri kamera hareketi.
- Konuşan karakter: sabit ses, sonra dudak senkronu.
- Çıktı yalnızca klasör. Sosyal medyaya yükleme yok.
- Donanım: RTX 4050 Laptop, 6 GB VRAM, 16 GB RAM. Video yerelde yavaş.
- Kuyruk kaldığı yerden devam eder. Arka plan modu, akıllı kapanma, uyku engeli, şarj uyarısı, ısı molası, düşük çözünürlükten büyütme.
- İşçiler: laptop (ücretsiz) ve saatlik RunPod. O günkü işçi kuralı (sadece laptop / olmazsa bulut / direkt bulut) 1 Ekim 2026'da elle “Buluta gönder” olarak değiştirildi.
- Aylık GPU sunucu ve VDS ertelendi. Harcama takip edilir, sunucu kararı sonra verilir.
- Tailscale ve Syncthing şimdilik yok.
- Yığın: Next.js, FastAPI, SQLite, ComfyUI, FFmpeg, Gemini ücretsiz kotası.
- Konu kuyruğu ile toplu üretim.

### 29 Eylül 2026 – eklenen kararlar
Bu kararlar o gün dosyaya yazılamadı (ödeme hatası). 1 Ekim 2026'da işlendi. Kullanıcının son sözü: yalnızca ticari lisansı olan, ücretsiz, açık kaynak modeller kullanılsın ve bu kurallar sadece bu dosyaya eklensin.

- İçerik türü workflow'a göre değişir.
- Anlatıcı: ayrı ses, bir karakter, veya yok.
- Altyazı stili workflow ayarıdır: kelime kelime, klasik, veya sadece srt.
- Karakter gerçek fotoğraftan veya tariften üretilip kilitlenebilir.
- İsteğe bağlı LoRA, bulutta bir kere eğitilir. Ücret 1 Ekim'de kabul edildi.
- Bir sahnede birden fazla karakter görünebilir, yalnızca biri konuşur.
- Müzik zorunlu. 1 Ekim'de kütüphane önerisi + elle dosya olarak netleşti.
- Toplu kuyrukta da her video için iki onay zorunlu.
- Onay 1 uygulama veya Telegram'dan. Telegram yalnızca laptop açıkken ve yalnızca hikaye onayı için.
- Onay 2 yalnızca uygulamada.
- Bir video baştan sona tek işçide üretilir. Otomatik bulut devri 1 Ekim'de kaldırıldı.
- Gerçekçi ve 3D tarzda dudak senkronu. Anime ve özel tarzda basit ağız aç-kapa.
- 6 GB için üretim aşama aşama: önce tüm görseller, sonra tüm sesler, sonra tüm klipler.
- Masaüstü penceresi, tek tıkla açılış. Telefon arayüzü yok.
- Varsayılan modeller ticari kullanıma açık olur. XTTS, InstantID ve Wav2Lip kullanılmaz.
- Gelir hedefi var. Bu yüzden lisans kuralı sıkı. Platformların sentetik içerik ve seri üretim kuralları ayrıca kullanıcıya aittir.

### 1 Ekim 2026 – kilitlenen kararlar
29 Eylül taslağındaki otomatik bulut devri ve aylık kesme bu tarihte kaldırıldı.

- Hikaye ve senaryo Gemini ücretsiz kotasında kalır. Ticari açık kaynak kuralının bilinen istisnasıdır. Yerel hikaye modeli yok.
- LoRA isteğe bağlıdır. Bulutta bir kere, ücretli eğitim kabul edilir. Eğitim yoksa referans görsel ve sabit tarif yeter.
- Müzik iki yoldan gelir. Etiketli kütüphane vardır; sistem uygun parçayı önerir, kullanıcı onaylar. İstenirse o video için dosya elle atanır. Onaylanmadan üretim başlamaz.
- Bulut yalnızca kullanıcı o iş için “Buluta gönder” derse çalışır. Kapanış, süre, hata ve meşguliyet otomatik devir yapmaz. Gönderilen video baştan sona tek işçide biter.
- Aylık harcama tavanı yoktur. Dashboard tutarı gösterir ve uyarı verir. Limitle bulut işçisini kapatan kural yoktur.
- Masaüstü kabuğu **Electron** (1 Ekim kararı; Tauri için gereken Rust bu makinede yok). Ses modeli adayı Chatterbox Multilingual'dır; kurulumda lisans doğrulanır.
- Hikaye modeli (Faz 2): önce `gemini-flash-latest`, yoğunsa veya kotası bittiyse `gemini-flash-lite-latest`. İkisi de API / Motor Ayarları'ndan değiştirilebilir. Gemini her sahneyi JSON şemasıyla döndürür: konuşmacı (yalnızca workflow karakterleri, anlatıcı veya "konuşma yok"), replik (video dilinde), görsel tarif, ortam, duygu, kamera ve sahne tipi (video veya kamera hareketi). Görsel tarif, ortam, duygu ve kamera Türkçe yazılır.
- Görsel (Faz 3): taşınabilir ComfyUI (cu126 paketi; bu makinenin 546 sürücüsüyle çalışır) `engines/` altına kurulur, uygulama ilk görsel işinde kendisi açar ve kapanırken kapatır. Model: SDXL base 1.0; varsayılan hızlı mod SDXL-Lightning 8 adım LoRA'sı (OpenRAIL++-M), istenirse 28 adımlık kaliteli mod. Karakter benzerliği LoRA yoksa IP-Adapter Plus SDXL (Apache 2.0) + CLIP ViT-H (MIT) ile referans görselden gelir; InstantID kullanılmaz. Gemini, Türkçe sahne tarifinden İngilizce SDXL promptu ve karakter başına sabit İngilizce görünüş etiketi yazar; etiket karakterde saklanır, tarif değişince yenilenir. Prompt = tarz + sahne + karakter etiketleri. Görsel boyutu formata göre: 9:16 832×1216'da üretilip ortadan 720×1280'e kırpılır (768×1344'te IP-Adapter karakteri üst üste kopyalıyordu), 16:9 1216×832 → 1280×720, 4:5 896×1152, 1:1 1024×1024. IP-Adapter "weak input" ağırlık tipiyle 0.5 güçte çalışır. Tariften karakter: 4 aday üretilir, seçilen referans görsele kopyalanır. Onay 2'de her sahne tek tek yeniden üretilir, prompt düzenlenir, video/kamera seçilir; tüm görseller hazır olmadan onaylanamaz.

- Ses, altyazı, müzik ve birleştirme (Faz 4): Seslendirme **Chatterbox Multilingual 0.1.7** (MIT, 1 Ekim 2026'da PyPI ve model kartından doğrulandı; çıktıya duyulmayan Perth filigranı ekler). Karakterin 5-10 sn'lik örneğinden Türkçe ve İngilizce klonlar; anlatıcı satırı ayrı anlatıcı sesiyle veya anlatıcı karakterin sesiyle okunur. Sahne duygusu ses yoğunluğunu ±0.15 oynatır. Ses motoru PyTorch istediği için ayrı ortama (`engines/voice/venv`) kurulur, her aşamada bir kere açılıp tüm replikleri üretir ve kapanır; ekran kartını ComfyUI ile sırayla kullanır (motor değişince öncekinin modelleri boşaltılır). Altyazı metni her zaman senaryodan gelir; **faster-whisper** (Whisper large-v3-turbo, MIT) yalnızca kelime zamanlarını verir, tanınmayan kelimelerin zamanı komşulardan bölüştürülür. Kelime kelime stilde 2-3 kelimelik büyük grup, konuşulan kelime sarı; klasik stilde iki satırlık kutu; `.srt` her stilde yazılır. Müzik tarifi storyboard onayından sonra Gemini'nin tek çağrısıyla yazılır (duygu, tempo, tür, değişim anları, kütüphaneden parça önerisi, başlık/açıklama/etiketler); Gemini yanıt vermezse sahne duygularından yerel tarif ve etiket eşleşmesi yapılır. Müzik Kütüphanesi ayrı menüdür (duygu, tempo, tür etiketleri). Birleştirme FFmpeg ile: her sahne görselden kamera hareketli klip (yakınlaşma/uzaklaşma/pan, kamera notundan seçilir), sahneler arası 0.4 sn geçiş, replik sahne başından 0.25 sn sonra, konuşmasız sahne 3.5 sn, müzik konuşmada kısılır (sidechain), ses -14 LUFS'a normalize edilir, 1080p (formatın hedef çözünürlüğü) H.264. Bu fazda "video" sahneleri de kamera hareketidir; gerçek klip ve dudak senkronu Faz 5'te 3. aşamaya girer. Çıktı klasörü bölüm 13'teki yapıdadır. Kısa replikli sahne "seçilen süre ÷ sahne sayısı" kadar uzatılır (kalan kısımda müzik açılır), böylece 30 sn seçilen video 30 sn çıkar; hikaye istemi de replik için alt ve üst kelime sınırı verir. Ses modelleri `backend/sidecar/models.json`'daki sabit sürümlerle kendi indiricimizle `engines/voice/models` altına iner (HF'nin xet indiricisi bu ağda veri almadan takıldı; kendi indiricimiz kaldığı yerden devam eder). 16 GB RAM'de boştaki ComfyUI ~4 GB tuttuğu için ses motoru devreye girerken uygulamanın açtığı ComfyUI kapatılır, sonraki görsel işinde yeniden açılır. Ölçülen süre (RTX 4050, 5 sahne, 30 sn): seslendirme ~66 sn (model yüklemesi ~35 sn), altyazı 6, klipler 10, birleştirme 22 sn.

- Video klip ve dudak senkronu (Faz 5): "video" sahneleri **LTX-Video 2B 0.9.8 distilled fp8** + T5-XXL fp8 ile ComfyUI'ın kendi düğümleriyle sahne görselinden üretilir (8 adımlık distilled sigma, 24 fps). Lisans LTXV Open Weights 0.X: yıllık geliri 10 milyon doların altındakilere ticari dahil ücretsiz, içeriğin yapay zeka ile üretildiği belirtilmeli; bu yüzden her işte `baslik_aciklama.txt` sonuna video dilinde "Bu video yapay zeka ile üretilmiştir." eklenir. Boyut 9:16'da 576×1024 (16:9 1024×576, 4:5 640×800, 1:1 704×704): 704×1248 daha net ama çizgi karakterde kafayı ikiler ve fazladan kuyruk ekler, 512×896 bulanık. Bir parça en fazla 193 kare (8 sn); uzun sahne önceki parçanın son karesinden zincirlenir, FFmpeg sahne süresine uydurup 30 fps'e çevirir. Hareket istemini Gemini sahne tarifinden İngilizce yazar (yoksa yerel kalıp): küçük ve yavaş hareket, karakter yerinde durur (zıplama, koşma, kameraya yürüme, dönme yok; bunlarda karakter bozuluyordu), kamera sabit veya çok yavaş yaklaşır, konuşan karakter kameraya bakıp ağzını açıp kapar. "Kamera" sahneleri Faz 4'teki gibi FFmpeg kamera hareketidir; karma mod ikisini sahne sahne karıştırır. Dudak: gerçekçi tarzda **MuseTalk 1.5** (MIT; VAE sd-vae-ft-mse MIT, whisper-tiny Apache 2.0), yüz bulucu **YuNet** (MIT). LatentSync InsightFace istediği ve 8 GB+ VRAM gerektirdiği için seçilmedi. Anime/3D'de kendi kodumuz: ağız YuNet yüz kutusunun alt yarısındaki ince, geniş, ortalı koyu çizgiden bulunur (YuNet'in yüz noktaları hayvan karakterde gözü alna koyuyordu; yalnızca skor ≥0.85 ve geometri makulse kullanılır). Yüz önce 640, bulunamazsa 960 piksellik karede aranır. Ana karakterin yarısından küçük yüzler ve komşulardan uzak düşen bulgular atılır, 1.5 sn'ye kadar boşluklar doldurulur. Çene sese göre parabolik olarak aşağı esner, açılan yer koyudan dile geçen ağız içiyle dolar (dikiş yok). Konuşma karelerinin %30'undan azında yüz/ağız bulunursa klip olduğu gibi kalır ve sahnede "dudak atlandı" notu görünür. Üretim 5 aşamadır: ses %15, altyazı %5, klip %55, dudak %15, birleştirme %10; her sahne ve dudak sonucu veritabanına yazılır, iş kaldığı yerden devam eder. Ekran kartı sıralıdır: ComfyUI motor ailesi değişince modelleri boşaltır, ses/dudak motoru gelince uygulamanın açtığı ComfyUI kapanır. Ölçülen süre (RTX 4050 6 GB, 5 sahne, 30 sn, 4 video sahnesi): ses 56 sn, altyazı 4, klip 279 (sahne başına ~70 sn, en yüksek VRAM ~5.3 GB), dudak 38 (ağız modu), birleştirme 16; toplam ~5.5 dk. MuseTalk 7.5 sn'lik klipte model yüklemesi dahil ~62 sn, VRAM 4.1 GB. Gemini flash'ın günlük ücretsiz kotası (20 istek) denemede bitti, uygulama flash-lite'a geçerek devam etti.

- Bulut işçi (Faz 6): RunPod Serverless'a yalnızca kontrol ekranındaki **Buluta gönder** ile gidilir. Başlamış laptop işi taşınmaz; hata, süre dolması ve kapanma işi laptoba döndürmez. Duraklatıp devam etmek aynı uç noktaya baştan gönderir. Paket: senaryo, onaylı görseller, karakter sesleri, varsa LoRA, onaylı müzik ve ayarlar (zip; yaklaşık 6,5 MB üstü reddedilir, iş laptoba alınmaz). Uç nokta `cloud/handler.py` sözleşmesiyle `final.mp4` döndürür. Motorlu imaj bu depoda yoktur; imaj hazır değilse iş hata olur. Ücret, RunPod'un bildirdiği çalışma süresi × ayarlardaki saatlik USD × dolar kurudur. Varsayılan tahmin 0,69 USD/saat ve 43 TL; süre tahmini laptop tahmininin yaklaşık 6'da 1'idir. Fatura tahmine değil gerçek süreye yazılır. Dashboard aylık tutarı gösterir. Uyarı eşiği varsayılan 500 TL; aşınca uyarı verir, gönderimi durdurmaz. Telegram yalnızca laptop açıkken ve yalnızca hikaye onayıdır: onayla, yeniden yaz, ya da mesajı notla yanıtla. Storyboard, müzik ve yeni konu bottan yapılmaz. Başka sohbet yok sayılır.
- Güç yönetimi (Faz 7; ilk planda Aşama 5'teydi, bulut önce yapıldığı için sırası değişti): Uygulama açılırken "üretiliyor" kalan laptop işi **Yarım kaldı** olur ve kendiliğinden başlamaz; dashboard, kuyruk ve kontrol ekranı "X iş yarım kaldı, devam edilsin mi?" diye sorar, devam biten parçaları atlayıp kalandan sürdürür. Üretim sürerken ve buluttaki iş beklenirken Windows uykusu engellenir (RunPod sonucu yaklaşık 30 dakika tutar; laptop uyursa sonuç kaybolabilir). İş sürerken şarj kablosu takılı değilse uyarı çıkar. **Isı molası**: varsayılan her 5 video klipten (LTX) sonra 3 dk; kamera hareketi sahneleri sayılmaz, o anki adım biter, mola bandından erken bitirilebilir, 0 kapatır. **Arka plan modu**: ComfyUI, ses motoru ve FFmpeg düşük öncelikte çalışır (ekran kartı kullanımı klip içinde sınırlanamaz, yalnızca öncelik düşer); tam ekran Direct3D oyun veya listedeki ağır program (varsayılan Blender, DaVinci Resolve, Premiere, After Effects) açılınca o anki parça kesilir, ekran kartı boşaltılır, görsel kuyruğu da bekler; program kapanınca kaldığı yerden sürer. Windows'un "meşgul/tam ekran" durumu ekranı kaplayan sıradan pencerelerde de döndüğü için kullanılmaz; çerçevesiz pencerede oynanan oyunun .exe adı listeye eklenir. **Kuyruk bitince kapat**: bu oturumda laptop işi yapıldıysa ve bekleyen bulut işi yoksa. **Saatte dur ve kapat**: saat oturum içinde geçilince o anki adım biter, yeni adım başlamaz; uygulama o saatten sonra açılırsa kapatmaz. Kapanma `shutdown /s /t 60` ile 60 sn geri sayımlıdır, bantta iptal edilir; iptal edilirse üretim sürer.
- Açılış ve dudak (Faz 8, 2 Ekim): Uygulama workflow oluşturma ekranıyla açılır; eski dashboard `/dashboard`'dadır. Sahnede birden fazla yüz varsa konuşan karakter referans görselleriyle bulunur: gerçekçide **SFace** yüz kimliği (OpenCV zoo, Apache 2.0), çizgi/3D'de saç ve kulakları da içeren renk histogramı. Klipten 12 kare örneklenir, yüzler konumlarına göre gruplanır, en benzeyen grup seçilir ve izleme o konuma bağlanır. Hiçbir yüz yeterince benzemiyorsa (ör. konuşan karakter karede yok) sahne yanlış ağzı oynatmak yerine "dudak atlandı" notuyla olduğu gibi kalır.
- Bulut imajı ve LoRA (Faz 8, 2 Ekim): Faz 6 sözleşmesindeki base64 `output` RunPod'un 10 MB yanıt sınırını aşıyordu; handler artık üreteçtir ve dosyaları ~600 KB'lık parçalarla akıtır (akış öğesi sınırı 1 MB). Laptop `/stream` ile çeker, her parçayı hemen `data/uploads/cloud/<iş>/` altına yazar, sonuç özeti ve tüm parçalar gelince birleştirip çıktı klasörüne taşır; sahne görselleri buluttan geri inmez. Bulut video işi laptoptaki üretim kodunun (`app.worker.Job`) aynısını ayrı bir süreçte, geçici bir veritabanıyla çalıştırır; video istemleri gönderimden önce laptopta yazılır (Gemini anahtarı buluta gitmez). İş başına süre sınırı istekle verilir: tahminin 3 katı, en az 30 dk, en çok 3 saat; LoRA 60 dk. İmaj (`cloud/Dockerfile`, Ubuntu 24.04) laptoptaki ortamların birebir kopyasıdır: ComfyUI 0.38.0 + torch 2.14 (CUDA 12.6), ses ortamı torch 2.6 (CUDA 12.4) ve `cloud/requirements-voice.txt` sabit sürümleri, uygulama ortamı + runpod 1.12. Bulutta sahne görseli üretilmediği için imaja yalnızca LTX + T5, SDXL base (eğitim için) ve ses/altyazı/dudak modelleri girer (~20 GB). Altyazı yazı tipi Linux'ta Liberation Sans'tır (Arial metrikleri, SIL OFL). **LoRA**: karakter sayfasında "LoRA eğit (bulut, ücretli)"; referans görseller 1280 piksele küçültülüp gönderilir, eğitim kendi kodumuzla diffusers + peft (Apache 2.0) üzerinde yapılır: SDXL base, rank 16, yalnızca dikkat katmanları, 600-1500 adım (görsel başına 150), lr 1e-4, aynalı kopya, oran koruyan kovalar, bf16. Eğitim yazısı "vschar<id>, <görünüş etiketi>"dir. Çıktı kohya biçimindedir (~46 MB); ComfyUI'ın 560 katmanın hepsini yüklediği doğrulandı. Hazır LoRA sahne görsellerinde IP-Adapter yerine 0.8 güçle kullanılır ve tetik sözcüğü istemin başına eklenir; LoRA dosyası ComfyUI'ın loras klasörüne `videostudio_karakter_<id>_...` adıyla kopyalanır. Ücret ve harcama video gibi gerçek süreden yazılır; tahmin 20 dk. Eğitim iptal edilebilir; iptal ve yeniden eğitim var olan LoRA'yı korur, yeni LoRA gelince eskisi silinir. Laptopta ölçülen: bulut video işi aynı kodla 2 sahnelik 10 sn videoyu 192 sn'de üretti; LoRA eğiticisi RTX 4050'de 512 pikselde çalıştı (bulutta 1024). İmaj yerelde Docker'da GPU ile denendi; video işi (ses, altyazı, LTX klip, dudak, birleştirme) ve LoRA eğitimi konteynerde baştan sona geçti. Denemede çıkan üç Linux farkı düzeltildi: ses ortamının cuDNN yolu genel `LD_LIBRARY_PATH` olunca ComfyUI'nin torch'u yanlış cuDNN'i yükleyip çöküyordu (yol artık yalnızca ses sürecine verilir); Ubuntu'nun ffmpeg 6.1'i `-/filter_complex`'i tanımıyordu (imaja laptoptakiyle aynı ana sürüm, statik ffmpeg 9.0 kondu); Chatterbox açılışta GitHub'dan indirdiği sözlüğü artık imajdan okur. Handler hata gördüğünde alt süreci sonuna kadar bekler, böylece motor günlükleri RunPod günlüğüne düşer. Modeller imaja gömülmelidir: ComfyUI'nin dosya okuyucusu Windows'tan bağlanan klasörde çalışmadı.
- İlk 3D videonun düzeltmeleri (5 Ekim): Karakterlerin renkleri birbirine karışıyordu; neden tek IP-Adapter referansının ve tüm karakter etiketlerinin bütün kareye verilmesiydi (kız, referansı olan oğlanın kırmızı kapüşonlusunu giydi). Birden çok karakterli sahnede kare soldan sağa eşit şeritlere bölünür; her karakterin etiketi (`ConditioningSetMask`) ve referansı (IP-Adapter `attn_mask`) yalnızca kendi şeridine uygulanır, ortak istem karakter sayısını ve aksiyonu söyler (`Scene.image_regions`). Gemini karakterleri soldan sağa sıralar. LoRA bütün kareyi etkilediği için çok karakterli sahnede kullanılmaz. İki karakterde güvenilir; üçte SDXL bazen fazladan karakter ekliyor, bu yüzden hikaye yazarı sahne başına en fazla iki karakter koyar. LTX istemi artık sahne görseli de eklenerek yazılır ve görselde olmayan karakter anılmaz (anılınca LTX yeni çekime atlayıp karakteri uyduruyordu). Konuşan karakter istemde konuşmaz, ağzı sakin kalır; ağzı dudak senkronu oynatır. LTX çocuk animasyonunda konuşma olmasa da kareye uydurma altyazı çizebiliyor; negatif istem ve CFG 2-3 bunu engellemedi. Her parça PP-OCRv3 yazı bulucusuyla (OpenCV Zoo, Apache 2.0, işlemcide ~1,5 sn) denetlenir; ilk karede olmayan, altta, geniş ve yassı yazı birden çok karede görünürse parça başka tohumla en çok iki kez yeniden üretilir. Dudak: 3D tarzda MuseTalk kullanılır (kendi ağız aç-kapa kodumuz 3D yüzde kapak gibi açılıyordu); yüz bulunamazsa ağız aç-kapaya düşülür. MuseTalk'un yüz bölgesi Lab ortancasıyla çevresine renk eşitlenir (yanak allığı soluyordu). Ağız aç-kapa, yüz kaybolunca son konumu 0,5 sn tutup ağzı saça ve kaşa çiziyordu; artık en çok 2 kare tutulur.

### Bilinçli olarak ertelenenler
- Aylık ekran kartlı sunucu (EniyiSunucum, KavesNET, SistemDC, Hetzner fiyatları bölüme 17'de).
- Ucuz VDS, Tailscale, Syncthing, telefondan panel.
- Kaggle işçisi.
- Otomatik sosyal medya paylaşımı.

---

## 20. Açık Sorular

1 Ekim 2026 itibarıyla kapanmıştır. Kararlar bölüm 19'un son maddesindedir. Kodlama, kullanıcı söyleyince başlar.
