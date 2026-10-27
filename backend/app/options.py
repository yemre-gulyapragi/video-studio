"""Workflow seçeneklerinin tek kaynağı. Arayüz bunları /api/options üzerinden okur."""

PLATFORMS = {
    "reels": {"label": "Instagram Reels", "aspect": "9:16", "resolution": "1080x1920"},
    "shorts": {"label": "YouTube Shorts", "aspect": "9:16", "resolution": "1080x1920"},
    "tiktok": {"label": "TikTok", "aspect": "9:16", "resolution": "1080x1920"},
    "youtube": {"label": "YouTube (uzun video)", "aspect": "16:9", "resolution": "1920x1080"},
    "ig_post": {"label": "Instagram gönderi", "aspect": "4:5", "resolution": "1080x1350"},
    "ig_square": {"label": "Instagram kare", "aspect": "1:1", "resolution": "1080x1080"},
}

DURATIONS = {
    10: "10 sn",
    15: "15 sn",
    30: "30 sn",
    45: "45 sn",
    60: "60 sn",
    90: "90 sn",
    120: "2 dk",
    180: "3 dk",
    300: "5 dk",
    600: "10 dk",
    900: "15 dk",
    1200: "20 dk",
    1800: "30 dk",
}

LANGUAGES = {"tr": "Türkçe", "en": "İngilizce"}

STYLES = {
    "gercekci": "Gerçekçi / Sinematik",
    "3d": "3D (Pixar tarzı)",
    "anime": "Anime / 2D",
    "ozel": "Özel tarz",
}

CONTENT_TYPES = {
    "hikaye": "Hikaye / masal / dram",
    "anlatim": "Anlatımlı içerik",
    "skec": "Komedi skeçi",
    "ingilizce": "Yavaş İngilizce öğrenme hikayesi (aile hikayesi, seviyeye göre)",
}

ENGLISH_LEVELS = {"A1": "A1 (başlangıç)", "A2": "A2 (temel)", "B1": "B1 (orta)"}

NARRATOR_MODES = {
    "ayri": "Ayrı anlatıcı sesi",
    "karakter": "Bir karakter anlatır",
    "yok": "Anlatıcı yok",
}

SUBTITLE_STYLES = {
    "kelime": "Videoya gömülü, kelime kelime vurgulu",
    "klasik": "Videoya gömülü, klasik alt satır",
    "srt": "Sadece .srt dosyası",
    "kutu": "Videoya gömülü, renkli kutu içinde tam replik (öğrenme kanalı)",
}

SCENE_MODES = {
    "karma": "Karma (konuşma ve aksiyon video, gerisi kamera hareketi)",
    "tam": "Tam video (her sahne gerçek klip)",
    "cekim": "Çekim çekim (her replik ayrı çekim, kamera hareketli görsel; uzun videolar için hızlı)",
}

STORY_MODES = {"ai": "Yapay zeka yazar", "manuel": "Kendim yazarım", "senaryo": "Hazır senaryo (JSON)"}

VIDEO_STATUSES = {
    "hikaye_yaziliyor": "Hikaye yazılıyor",
    "hikaye_hatasi": "Hikaye yazılamadı",
    "hikaye_onayi": "Hikaye onayı bekliyor",
    "gorsel_uretiliyor": "Görseller üretiliyor",
    "gorsel_hatasi": "Görseller üretilemedi",
    "storyboard_onayi": "Storyboard onayı bekliyor",
    "muzik_bekliyor": "Müzik bekliyor",
    "hazir": "Kontrol ekranında",
    "kuyrukta": "Kuyrukta",
    "uretiliyor": "Üretiliyor",
    "buluta_gonderildi": "Buluta gönderildi",
    "duraklatildi": "Duraklatıldı",
    "yarim_kaldi": "Yarım kaldı",
    "tamamlandi": "Tamamlandı",
    "iptal": "İptal edildi",
    "hata": "Hata",
}

SECONDS_PER_SCENE = 7
# Hazır senaryodaki "angle" alanı: kamera açısı. Türkçesi sahnenin camera metnine " · " ile eklenir,
# imaging.angle_of oradan geri okur (ayrı sütun yok).
ANGLES = {
    "front": "önden",
    "side": "yandan",
    "back": "arkadan",
    "over_shoulder": "omuz üstünden",
    "pov": "gözünden",
    "low": "alttan",
    "high": "üstten",
}
# Çekim çekim modunda bir replik. DG Slow English'te iki replik arası medyan 2,6-3,6 sn (25 Ekim ölçümü);
# 10 dk = 180 çekim. Çekim bu süreye uzatılmaz, replik kadar sürer (media.timeline, scene_min yok).
SECONDS_PER_SHOT = 60 / 18

PRODUCTION_STAGES = {
    "ses": "Seslendirme",
    "altyazi": "Altyazı zamanlaması",
    "klip": "Sahne klipleri",
    "dudak": "Dudak / ağız",
    "birlestirme": "Birleştirme",
}

MUSIC_MOODS = {
    "neseli": "Neşeli",
    "sakin": "Sakin",
    "duygusal": "Duygusal",
    "heyecanli": "Heyecanlı",
    "gerilimli": "Gerilimli",
    "gizemli": "Gizemli",
    "epik": "Epik",
    "komik": "Komik",
    "romantik": "Romantik",
    "huzunlu": "Hüzünlü",
}

MUSIC_TEMPOS = {"yavas": "Yavaş", "orta": "Orta", "hizli": "Hızlı"}

# Hikaye aşaması (Onay 1 dahil). Bu durumlarda sahneler düzenlenebilir veya yeniden yazılır.
STORY_STATUSES = ("hikaye_yaziliyor", "hikaye_hatasi", "hikaye_onayi")
# Storyboard aşaması (Onay 2 dahil).
STORYBOARD_STATUSES = ("gorsel_uretiliyor", "gorsel_hatasi", "storyboard_onayi")
# Müzik atanabilen durumlar: müzik adımı ve kontrol ekranı.
MUSIC_STATUSES = ("muzik_bekliyor", "hazir")

NARRATOR_LABEL = "Anlatıcı"
NO_SPEAKER_LABEL = "Konuşma yok"


def all_options() -> dict:
    def pairs(d: dict) -> list[dict]:
        return [{"value": k, "label": v if isinstance(v, str) else v["label"]} for k, v in d.items()]

    return {
        "platforms": [{"value": k, **v} for k, v in PLATFORMS.items()],
        "durations": [{"value": k, "label": v} for k, v in DURATIONS.items()],
        "languages": pairs(LANGUAGES),
        "styles": pairs(STYLES),
        "content_types": pairs(CONTENT_TYPES),
        "narrator_modes": pairs(NARRATOR_MODES),
        "subtitle_styles": pairs(SUBTITLE_STYLES),
        "scene_modes": pairs(SCENE_MODES),
        "english_levels": pairs(ENGLISH_LEVELS),
        "story_modes": pairs(STORY_MODES),
        "video_statuses": pairs(VIDEO_STATUSES),
        "production_stages": pairs(PRODUCTION_STAGES),
        "music_moods": pairs(MUSIC_MOODS),
        "music_tempos": pairs(MUSIC_TEMPOS),
    }
