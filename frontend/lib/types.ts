export type Missing = { field: string; label: string };

export type Option<T = string> = { value: T; label: string };

export type Options = {
  platforms: (Option & { aspect: string; resolution: string })[];
  durations: Option<number>[];
  languages: Option[];
  styles: Option[];
  content_types: Option[];
  narrator_modes: Option[];
  subtitle_styles: Option[];
  scene_modes: Option[];
  english_levels: Option[];
  story_modes: Option[];
  video_statuses: Option[];
  production_stages: Option[];
  music_moods: Option[];
  music_tempos: Option[];
};

export type MusicTrack = {
  id: number;
  path: string;
  title: string;
  mood: string;
  tempo: string;
  genre: string;
  duration_sec: number;
  created_at: string;
  used_by?: number;
};

export type VoiceStatus = {
  installed: boolean;
  models: { tts: boolean; whisper: boolean; musetalk: boolean; musetalk_vae: boolean; musetalk_audio: boolean; face: boolean };
  ffmpeg: boolean;
};

export type Workflow = {
  id: number;
  name: string;
  platform: string | null;
  duration_sec: number | null;
  language: string | null;
  style: string | null;
  custom_style: string;
  content_type: string | null;
  narrator_mode: string | null;
  narrator_character_id: number | null;
  narrator_voice_path: string | null;
  subtitle_style: string | null;
  general_prompt: string;
  scene_mode: string;
  english_level: string;
  output_dir: string;
  character_ids: number[];
  character_names: string[];
  missing: Missing[];
  est_minutes: number;
  /** Storyboard görselleri (üretimden önce). */
  est_image_minutes: number;
  video_count: number;
};

export type Character = {
  id: number;
  name: string;
  personality: string;
  description: string;
  creation_method: "foto" | "tarif";
  voice_path: string | null;
  lora_path: string | null;
  lora_status: "" | "egitiliyor" | "hazir" | "hata";
  lora_trigger: string;
  lora_job_id: string;
  lora_error: string;
  lora_cost_tl: number;
  lora_progress: number | null;
  lora_estimate: { minutes: number; cost_tl: number };
  prompt_en: string;
  images: { id: number; path: string; view: CharacterView }[];
  candidates: Candidate[];
  workflow_ids: number[];
  missing: string[];
};

export type ImageStatus = "yok" | "bekliyor" | "uretiliyor" | "hazir" | "hata";

/** Karakter açı fotoğrafı: sahne yandan/arkadan çekilince o açının fotoğrafı referans olur. */
export type CharacterView = "front" | "side" | "back";

export type Candidate = {
  id: number;
  style: string;
  seed: number;
  view: CharacterView;
  path: string | null;
  status: ImageStatus;
  error: string;
};

export type EngineStatus = {
  installed: boolean;
  models: { sdxl: boolean; lightning: boolean; ipadapter: boolean; ltxv: boolean; wan: boolean; wan_hizli: boolean; flux: boolean; ltx23: boolean };
  running: boolean;
  started_here: boolean;
  ipadapter_node: boolean | null;
  url: string;
};

export type SceneFields = {
  /** Var olan sahnenin kimliği; düzenleyicide yeni eklenen sahnede yok. */
  id?: number;
  setting: string;
  description: string;
  /** null ve replik doluysa konuşan anlatıcıdır. */
  speaker_character_id: number | null;
  line: string;
  emotion: string;
  camera: string;
  kind: "video" | "kamera";
  /** Çekim çekim modu: 0 değilse bu sıradaki sahnenin görselini başka kadrajla kullanır. */
  image_from: number;
  shot: "" | "genis" | "orta" | "yakin";
  tag: string;
  /** Hazır senaryodaki beden hareketi (İngilizce); video istemine girer. */
  motion: string;
  /** Hazır senaryodaki ses efekti adı (ör. "gasp"); çekim başında çalar. */
  sfx: string;
};

export type Scene = SceneFields & {
  id: number;
  order: number;
  speaker_name: string;
  status: "bekliyor" | "tamamlandi";
  image_prompt: string;
  image_seed: number;
  image_status: ImageStatus;
  image_error: string;
  image_check: "" | "yeniden" | "tamam" | "uyari" | "kontrolsuz";
  image_note: string;
  image_tries: number;
  image_path: string | null;
  ref_character_id: number | null;
  audio_path: string | null;
  audio_duration: number;
  words_json: string;
  clip_path: string | null;
  clip_duration: number;
  video_prompt: string;
  /** "": konuşan karakter yok · bekliyor · tamam · atlandi (yüz bulunamadı) */
  lip_status: "" | "bekliyor" | "tamam" | "atlandi";
  lip_note: string;
};

export type Video = {
  id: number;
  workflow_id: number;
  workflow_name: string;
  topic: string;
  story_mode: string | null;
  manual_story: string;
  title: string;
  story_summary: string;
  story_note: string;
  story_model: string;
  script: string;
  status: string;
  status_label: string;
  music_brief: string;
  music_path: string | null;
  music_approved: boolean;
  music_suggested_id: number | null;
  music_track_id: number | null;
  music_suggested: MusicTrack | null;
  music_track: MusicTrack | null;
  publish_text: string;
  stage: string;
  stage_label: string;
  duration_sec: number;
  worker: string;
  cloud_job_id: string;
  actual_cost_tl: number;
  progress: number;
  est_minutes: number;
  est_cost_tl: number;
  laptop_est_minutes: number;
  cloud_est_minutes: number;
  cloud_est_cost_tl: number;
  month_cloud_cost_tl?: number;
  cloud_warn_tl?: number;
  cloud_warn?: boolean;
  output_path: string;
  error: string;
  missing: Missing[];
  created_at: string;
  updated_at: string;
  scenes?: Scene[];
};

export type Dashboard = {
  status_counts: Record<string, number>;
  waiting_approval: number;
  writing: number;
  drawing: number;
  in_queue: number;
  paused: number;
  done: number;
  month_cloud_cost_tl: number;
  cloud_warn_tl: number;
  cloud_warn: boolean;
  in_cloud: number;
  interrupted: number;
  workers: { kind: string; status: string; last_seen: string }[];
};

export type PowerStatus = {
  /** "": çalışıyor · isi: soğuma molası · oyun: arka plan modunda oyun/ağır program · kapanis: kapanma saati */
  hold: "" | "isi" | "oyun" | "kapanis";
  hold_text: string;
  break_left_sec: number;
  shutdown_pending: boolean;
  shutdown_left_sec: number;
  shutdown_reason: string;
  background: boolean;
  sleep_blocked: boolean;
  on_battery: boolean;
  percent: number | null;
  laptop_active: number;
  interrupted: number;
};

export type SettingsView = {
  values: Record<string, string>;
  secret_set: Record<string, boolean>;
};
