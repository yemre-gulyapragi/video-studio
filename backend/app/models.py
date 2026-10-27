from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now().astimezone()


class WorkflowCharacter(SQLModel, table=True):
    workflow_id: int = Field(foreign_key="workflow.id", primary_key=True)
    character_id: int = Field(foreign_key="character.id", primary_key=True)


class Workflow(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = ""
    platform: Optional[str] = None
    duration_sec: Optional[int] = None
    language: Optional[str] = None
    style: Optional[str] = None
    custom_style: str = ""
    content_type: Optional[str] = None
    narrator_mode: Optional[str] = None
    narrator_character_id: Optional[int] = Field(default=None, foreign_key="character.id")
    narrator_voice_path: Optional[str] = None
    subtitle_style: Optional[str] = None
    general_prompt: str = ""
    scene_mode: str = "karma"
    english_level: str = "A2"  # içerik türü "ingilizce" iken hikayenin dil seviyesi
    output_dir: str = ""
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class Character(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = ""
    personality: str = ""
    description: str = ""
    creation_method: str = "foto"  # foto | tarif
    voice_path: Optional[str] = None
    lora_path: Optional[str] = None
    # Bulutta eğitilen LoRA. Durum: "" | egitiliyor | hazir | hata. Tetik sözcüğü istemin başına eklenir.
    lora_status: str = ""
    lora_trigger: str = ""
    lora_job_id: str = ""
    lora_error: str = ""
    lora_cost_tl: float = 0.0
    # Görsel modeli için İngilizce görünüş etiketi; prompt_src değişince yeniden yazılır.
    prompt_en: str = ""
    prompt_src: str = ""
    created_at: datetime = Field(default_factory=now)


class CharacterImage(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    character_id: int = Field(foreign_key="character.id", index=True)
    path: str
    # Açı fotoğrafı: front | side | back. Sahnede açıya uyan seçilir (imaging.ref_view); yoksa front.
    view: str = "front"


class CharacterCandidate(SQLModel, table=True):
    """Tariften üretilen aday görsel. Seçilen aday referans görsele kopyalanır."""

    id: Optional[int] = Field(default=None, primary_key=True)
    character_id: int = Field(foreign_key="character.id", index=True)
    style: str = "3d"
    seed: int = 0
    # front: tariften SDXL ile. side/back: ön referanstan FLUX Kontext ile aynı karakterin yan/arka görünümü.
    view: str = "front"
    path: Optional[str] = None
    status: str = "bekliyor"  # bekliyor | uretiliyor | hazir | hata
    error: str = ""
    created_at: datetime = Field(default_factory=now)


class Video(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    workflow_id: int = Field(foreign_key="workflow.id", index=True)
    topic: str = ""
    story_mode: Optional[str] = None
    manual_story: str = ""
    title: str = ""
    story_summary: str = ""
    story_note: str = ""  # son "notla yeniden yazdır" isteği
    story_model: str = ""  # hikayeyi yazan Gemini modeli
    script: str = ""  # sahnelerden üretilen okunur metin (senaryo.txt)
    status: str = "hikaye_yaziliyor"
    music_brief: str = ""  # boşsa tarif henüz yazılmadı
    music_tags: str = ""  # JSON: mood, tempo, genre, changes
    music_suggested_id: Optional[int] = Field(default=None, foreign_key="musictrack.id")
    music_track_id: Optional[int] = Field(default=None, foreign_key="musictrack.id")  # kütüphaneden onaylanan
    music_path: Optional[str] = None
    music_approved: bool = False
    publish_text: str = ""  # baslik_aciklama.txt
    thumbnail_text: str = ""  # kapak görselinde büyük yazan kısa ifade
    stage: str = ""  # üretim aşaması: ses | altyazi | klip | dudak | birlestirme
    duration_sec: float = 0.0  # final videonun süresi
    worker: str = "laptop"
    cloud_job_id: str = ""
    cloud_exec_ms: int = 0
    telegram_message_id: int = 0  # hikaye onayı mesajı; 0 ise henüz gönderilmedi
    progress: float = 0.0
    est_minutes: int = 0
    est_cost_tl: float = 0.0
    actual_cost_tl: float = 0.0
    output_path: str = ""
    error: str = ""
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class Scene(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    video_id: int = Field(foreign_key="video.id", index=True)
    order: int = 0
    setting: str = ""  # ortam
    description: str = ""  # görsel tarif
    # Boşsa ve replik varsa konuşan anlatıcıdır.
    speaker_character_id: Optional[int] = Field(default=None, foreign_key="character.id")
    line: str = ""
    emotion: str = ""
    camera: str = ""
    kind: str = "kamera"  # video | kamera
    image_prompt: str = ""  # SDXL'e giden tam İngilizce prompt; Onay 2'de düzenlenir
    image_seed: int = 0
    image_status: str = "yok"  # yok | bekliyor | uretiliyor | hazir | hata
    image_error: str = ""
    image_check: str = ""  # otomatik denetim: "" | yeniden | tamam | uyari | kontrolsuz
    image_note: str = ""  # denetimin bulduğu sorunlar (Türkçe)
    image_tries: int = 0  # denetim yüzünden kaç kez yeniden çizildi
    ref_character_id: Optional[int] = Field(default=None, foreign_key="character.id")
    # Birden çok karakterli sahnede soldan sağa karakter şeritleri, JSON: [{"character_id", "prompt"}]
    image_regions: str = ""
    image_path: Optional[str] = None
    audio_path: Optional[str] = None
    audio_duration: float = 0.0
    words_json: str = ""  # replik kelimelerinin ses içindeki zamanları (altyazı)
    clip_path: Optional[str] = None
    clip_duration: float = 0.0
    status: str = "bekliyor"  # bekliyor | tamamlandi (klibi hazır)
    video_prompt: str = ""  # LTX-Video'ya giden İngilizce hareket istemi ("video" sahneleri)
    # "": gerekmez | bekliyor | tamam | atlandi (yüz bulunamadı; klip olduğu gibi kalır)
    lip_status: str = ""
    lip_note: str = ""
    # Çekim çekim modu: 0 ise kendi görseli üretilir; doluysa o sıradaki sahnenin görseli kullanılır
    # (aynı kareden farklı kadraj). Açılış özetindeki sahneler sonraki sahnelerin görselini alır.
    image_from: int = 0
    shot: str = ""  # genis | orta | yakin (kadraj; aynı görselde yakın plan kırpılarak elde edilir)
    tag: str = ""  # ekranın üstünde yazan etiket, ör. "LATER IN THIS EPISODE..."
    sfx: str = ""  # hazır senaryodaki ses efekti adı (app/sfx.py NAMES), çekim başında çalar
    motion: str = ""  # hazır senaryodaki beden hareketi (İngilizce, ör. "waves and smiles"); video istemine girer


class MusicTrack(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    path: str
    title: str = ""
    mood: str = ""
    tempo: str = ""
    genre: str = ""
    duration_sec: float = 0.0
    created_at: datetime = Field(default_factory=now)


class Worker(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    kind: str  # laptop | runpod
    status: str = "bosta"  # aktif | bosta | kapali
    last_seen: datetime = Field(default_factory=now)


class Expense(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    video_id: Optional[int] = Field(default=None, foreign_key="video.id")
    character_id: Optional[int] = Field(default=None, foreign_key="character.id")  # LoRA eğitimi
    worker: str = "runpod"
    seconds: int = 0
    amount_tl: float = 0.0
    created_at: datetime = Field(default_factory=now)


class Setting(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str = ""
