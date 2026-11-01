"""Hazır senaryo içe aktarma: ayrı bir senaristin (Claude) yazdığı JSON, Gemini'ye gitmeden sahnelere dönüşür.

Biçim Masaüstü\\Muffin English YouTube\\senarist_paketi\\SENARIST_BILGI.md'de: title, summary, teaser, vocabulary, youtube ve
shots (setting, speaker, line, description, motion, emotion, image new|same, shot wide|medium|close,
isteğe bağlı angle: options.ANGLES'taki kamera açısı, isteğe bağlı sfx: app/sfx.py NAMES'teki ses efekti adı).
"""

import json
import re

from app import options, sfx

IMAGE = {"new": "yeni", "same": "onceki"}
SHOT = {"wide": "genis", "medium": "orta", "close": "yakin"}
CAMERA = {"wide": "geniş plan", "medium": "orta plan", "close": "yakın plan"}
SILENT = {"none", ""}
ONE_FACE = ("over_shoulder", "pov", "back")


class ScenarioError(ValueError):
    pass


def _json_block(text: str) -> dict:
    """Yapıştırılan metinden JSON'u çıkarır (```json bloğu ya da ilk { ile son } arası)."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    elif "{" in text and "}" in text:
        text = text[text.index("{") : text.rindex("}") + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ScenarioError(f"Senaryo geçerli JSON değil ({exc.lineno}. satır, {exc.colno}. sütun): {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ScenarioError("Senaryo bir JSON nesnesi olmalı ({ ... })")
    return data


def _merge_parts(text: str) -> dict:
    """180+ çekimlik bölüm iki JSON bloğu halinde yapıştırılabilir; çekimler art arda eklenir."""
    blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if len(blocks) < 2:
        return _json_block(text)
    parts = [_json_block(b) for b in blocks]
    merged = dict(parts[0])
    merged["shots"] = [s for p in parts for s in p.get("shots") or []]
    return merged


def parse(text: str, speakers: dict[str, int | None]) -> dict:
    """Senaryoyu doğrular ve story.replace_scenes'in beklediği sahne sözlüklerine çevirir.

    speakers: konuşmacı adı -> karakter id (story.speaker_options). Ad büyük/küçük harf duyarsız eşleşir.
    Dönen: title, summary, scenes, teaser (çekim numaraları), publish (baslik_aciklama.txt metni).
    """
    data = _merge_parts(text)
    shots = data.get("shots")
    if not isinstance(shots, list) or not shots:
        raise ScenarioError('Senaryoda "shots" listesi yok ya da boş')
    names = {name.lower(): name for name in speakers if speakers[name]}
    named = [name for name in speakers if speakers[name]]  # kanalın karakterleri: aile ve misafirler (Rose)
    if options.NARRATOR_LABEL in speakers:  # anlatıcılı kanal (Etsy love story); senarist İngilizce de yazabilir
        names[options.NARRATOR_LABEL.lower()] = names["narrator"] = options.NARRATOR_LABEL
    scenes: list[dict] = []
    problems: list[str] = []
    in_frame: set[str] = set()  # son çizilen görseldeki adı olan karakterler
    for i, shot in enumerate(shots, start=1):
        if not isinstance(shot, dict):
            problems.append(f"{i}. çekim bir nesne değil")
            continue
        speaker = str(shot.get("speaker", "")).strip()
        line = str(shot.get("line", "")).strip()
        if speaker.lower() in SILENT:
            speaker_name, line = options.NO_SPEAKER_LABEL, ""
        elif speaker.lower() in names:
            speaker_name = names[speaker.lower()]
        else:
            problems.append(f'{i}. çekim: "{speaker}" workflow\'daki karakterler arasında yok')
            continue
        size = str(shot.get("shot", "")).strip().lower()
        angle = str(shot.get("angle", "")).strip().lower()
        motion = str(shot.get("motion", "")).strip()
        description = str(shot.get("description", "")).strip()
        image = "yeni" if i == 1 else IMAGE.get(str(shot.get("image", "")).strip().lower(), "yeni")
        # "same" önceki görseli yeniden kullanır; konuşan o görselde yoksa replik başkasının yüzünde oynardı.
        if image == "onceki" and speaker_name in named and speaker_name not in in_frame:
            image = "yeni"
        if image == "yeni":
            in_frame = {c for c in named if re.search(rf"\b{re.escape(c)}\b", description, re.I)} | {speaker_name}
            if angle in ONE_FACE:
                # Omuz üstü ve gözünden çekimde yalnız konuşanın yüzü görünür; arkadan çekimde kimsenin.
                in_frame = {speaker_name} if angle != "back" else set()
        camera = " · ".join(p for p in (CAMERA.get(size, ""), options.ANGLES.get(angle, "")) if p)
        scenes.append(
            {
                "setting": str(shot.get("setting", "")).strip(),
                "description": description,
                "speaker": speaker_name,
                "line": line,
                "emotion": str(shot.get("emotion", "")).strip(),
                "camera": camera,
                "kind": "video" if motion else "kamera",
                "image": image,
                "shot": SHOT.get(size, ""),
                "motion": motion,
                "sfx": sfx.normalize(shot.get("sfx")) if sfx.known(shot.get("sfx")) else "",
            }
        )
    if problems:
        shown = "; ".join(problems[:5]) + (f" (+{len(problems) - 5} hata daha)" if len(problems) > 5 else "")
        raise ScenarioError(f"Senaryoda sorun var: {shown}")
    teaser = sorted({n for n in data.get("teaser") or [] if isinstance(n, int) and 1 < n <= len(scenes)})
    return {
        "title": str(data.get("title", "")).strip(),
        "summary": str(data.get("summary", "")).strip(),
        "scenes": scenes,
        "teaser": teaser,
        "publish": publish_text(data),
        "thumbnail": _thumbnail(data),
    }


def _thumbnail(data: dict) -> str:
    """Kapakta büyük yazan kısa merak cümlesi (ör. WHAT HAPPENED TO MAX?)."""
    yt = data.get("youtube") if isinstance(data.get("youtube"), dict) else {}
    return str(yt.get("thumbnail_text") or "").strip().upper()[:60]


def publish_text(data: dict) -> str:
    """YouTube başlık, açıklama, kelime listesi ve etiketler (baslik_aciklama.txt). YouTube bilgisi yoksa boş."""
    yt = data.get("youtube") if isinstance(data.get("youtube"), dict) else {}
    title = str(yt.get("title") or "").strip()
    description = str(yt.get("description") or "").strip()
    if not (title or description):
        return ""
    words = [
        f"✅ {str(v.get('word', '')).strip()} – {str(v.get('example', '')).strip()}".rstrip(" –")
        for v in data.get("vocabulary") or []
        if isinstance(v, dict) and str(v.get("word", "")).strip()
    ]
    tags = [str(t).strip() for t in yt.get("tags") or [] if str(t).strip()]
    text = f"{title or data.get('title', '')}\n\n{description}"
    if words:
        text += "\n\n📚 Words in this video:\n" + "\n".join(words)
    if tags:
        text += "\n\nEtiketler (YouTube Studio'ya): " + ", ".join(tags)
    return text + "\n"


def engagement(text: str) -> dict:
    """İzleyiciyi işe katan bölümler (29 Ekim): çekim alanları "repeat" (Sıra sende: izleyici repliği tekrarlar) ve
    "pause" (Dur ve düşün sorusu), bölüm alanları "quiz" (sonda 3 soru), "replay" (bir sahne normal hızda tekrar),
    "vote" (sonraki bölüm oylaması) ve "series.next_hook" (gelecek bölüm merakı). Çekim numaraları 1'den başlar.
    Senaryo yoksa ya da bozuksa hepsi boş döner; video bu bölümler olmadan üretilir."""
    empty = {"repeat": [], "pause": {}, "quiz": [], "replay": None, "vote": None, "next_hook": ""}
    try:
        data = _merge_parts(text)
    except ScenarioError:
        return empty
    shots = [s for s in data.get("shots") or [] if isinstance(s, dict)]
    repeat = [n for n, s in enumerate(shots, 1) if s.get("repeat") is True and str(s.get("line", "")).strip()]
    pause = {n: str(s["pause"]).strip() for n, s in enumerate(shots, 1)
             if isinstance(s.get("pause"), str) and s["pause"].strip()}
    quiz = []
    for q in data.get("quiz") or []:
        opts = [str(o).strip() for o in (q.get("options") or [])] if isinstance(q, dict) else []
        answer = q.get("answer") if isinstance(q, dict) else None
        if str(q.get("question", "")).strip() and len(opts) == 3 and all(opts) and answer in (0, 1, 2):
            quiz.append({"question": str(q["question"]).strip(), "options": opts, "answer": answer})
    span = data.get("replay")
    replay = (tuple(span) if isinstance(span, list) and len(span) == 2 and all(isinstance(n, int) for n in span)
              and 1 <= span[0] < span[1] <= len(shots) else None)
    vote = data.get("vote")
    vote = ({k: str(vote[k]).strip() for k in ("question", "a", "b")}
            if isinstance(vote, dict) and all(str(vote.get(k, "")).strip() for k in ("question", "a", "b")) else None)
    series = data.get("series") if isinstance(data.get("series"), dict) else {}
    return {"repeat": repeat, "pause": pause, "quiz": quiz[:3], "replay": replay, "vote": vote,
            "next_hook": str(series.get("next_hook", "")).strip()}


MAX_THUMBNAILS = 3
THUMB_TEXT_WORDS = 4


def thumbnails(text: str) -> list[dict]:
    """Kapak seçenekleri (29 Ekim): her biri characters (en çok 2 ad), description (kapağa özel an), text (konuşma
    balonu, en çok 4 kelime), speaker (balon kimden; boşsa ilk karakter). YouTube'da Test ve Karşılaştır için 3 tane."""
    try:
        data = _merge_parts(text)
    except ScenarioError:
        return []
    out = []
    for t in data.get("thumbnails") or []:
        if not isinstance(t, dict):
            continue
        names = [str(c).strip() for c in t.get("characters") or [] if str(c).strip()][:2]
        description = str(t.get("description", "")).strip()
        if names and description:
            out.append({"characters": names, "description": description, "text": str(t.get("text", "")).strip(),
                        "speaker": str(t.get("speaker", "")).strip() or names[0]})
    return out[:MAX_THUMBNAILS]


def episode(text: str) -> int:
    """Dizideki bölüm numarası (kapakta EP 2); yoksa 0."""
    try:
        value = _merge_parts(text).get("episode")
    except ScenarioError:
        return 0
    return value if isinstance(value, int) and value > 0 else 0


# Kalıp hikaye ve DG kopyası olmasın (29 Ekim): bu replikler ve başlık kalıbı uyarı verir.
CLICHES = ("sharing is caring", "the end", "happily ever after", "the lesson", "always remember", "never give up",
           "friends forever", "be yourself", "believe in yourself", "teamwork makes", "family is everything")
DG_TITLE = re.compile(r"\bthen\b.*\b(this|THIS)\b", re.I)
REPEAT_EVERY, REPEAT_MAX_EVERY = 45, 20  # 180 çekimde 4-9 "Sıra sende"
REPLAY_SHOTS = (8, 20)


def _learning_problems(data: dict, shots: list[dict]) -> list[str]:
    """İngilizce öğrenme kanalına özel kurallar: izleyici bölümleri, dizi bağı, sürpriz/komik an, klişe yasağı."""
    problems: list[str] = []
    n_shots = len(shots)
    raw_text = json.dumps(data, ensure_ascii=False)
    got = engagement(raw_text)
    low, high = max(1, n_shots // REPEAT_EVERY), max(2, n_shots // REPEAT_MAX_EVERY)
    if not low <= len(got["repeat"]) <= high:
        problems.append(f'{len(got["repeat"])} shots have "repeat": true; use {low}-{high} (useful lines the viewer '
                        "repeats out loud, spread through the episode).")
    for n in got["repeat"]:
        if len(str(shots[n - 1].get("line", "")).split()) > 6:
            problems.append(f'Shot {n}: "repeat" line is too long for the viewer to repeat; max 6 words.')
    if not 1 <= len(got["pause"]) <= 3:
        problems.append(f'{len(got["pause"])} shots have a "pause" question; use 1-3 ("What will Ellie do?") '
                        "right before a surprise.")
    for n in got["pause"]:
        if n > n_shots * 0.9:
            problems.append(f'Shot {n}: "pause" question is too close to the end; ask it before the surprise.')
    if len(got["quiz"]) != 3:
        problems.append('"quiz" needs exactly 3 questions, each {"question", "options": [3 short answers], '
                        '"answer": 0-2}, answered by the story.')
    if not got["replay"]:
        problems.append('"replay" is missing: [first shot, last shot] of a fun spoken scene replayed at real speed.')
    else:
        a, b = got["replay"]
        if not REPLAY_SHOTS[0] <= b - a + 1 <= REPLAY_SHOTS[1]:
            problems.append(f'"replay" covers {b - a + 1} shots; use {REPLAY_SHOTS[0]}-{REPLAY_SHOTS[1]}.')
    if not got["vote"]:
        problems.append('"vote" is missing: {"question", "a", "b"} — viewers choose the next episode in comments.')
    if not got["next_hook"]:
        problems.append('"series.next_hook" is missing: one short teaser line for the next episode.')

    thumbs = thumbnails(raw_text)
    if not thumbs:
        problems.append('"thumbnails" is missing: 1-3 cover ideas, each {"characters": [max 2 names], "description": '
                        '"extreme close-up of the funniest or most shocking moment", "text": "max 4 words"}.')
    for k, t in enumerate(thumbs, 1):
        if len(t["text"].split()) > THUMB_TEXT_WORDS:
            problems.append(f'Thumbnail {k}: text "{t["text"]}" is too long; max {THUMB_TEXT_WORDS} words.')
    if not episode(raw_text):
        problems.append('"episode" is missing: the episode number in the series (shown as EP 2 on the cover).')

    beats = data.get("beats") if isinstance(data.get("beats"), dict) else {}
    valid = lambda key: [n for n in beats.get(key) or [] if isinstance(n, int) and 1 <= n <= n_shots]  # noqa: E731
    if len(valid("surprise")) < 1:
        problems.append('"beats.surprise" needs at least 1 shot number: a twist the viewer does not expect.')
    if len(valid("funny")) < 2:
        problems.append('"beats.funny" needs at least 2 shot numbers: real jokes or comic moments, not just smiles.')

    for n, s in enumerate(shots, 1):
        line = str(s.get("line", "")).lower()
        hit = next((c for c in CLICHES if c in line), "")
        if hit:
            problems.append(f'Shot {n}: cliché "{hit}". End scenes with a character-driven joke or feeling, '
                            "not a moral slogan.")
    yt = data.get("youtube") if isinstance(data.get("youtube"), dict) else {}
    if DG_TITLE.search(str(yt.get("title", ""))):
        problems.append('YouTube title copies the "... Then Dad Does THIS!" formula of other channels; '
                        "write our own title style.")
    return problems


# Senaryo kontrolcüsü: SENARIST_BILGI.md'deki tarz kurallarını denetler. Hata değil uyarıdır; senaryo yine
# içe aktarılabilir. Uyarılar Claude'a geri yapıştırılıp düzelttirilir (fix_prompt).
MAX_LINE_WORDS = 8
IDEAL_AVG_WORDS = 5.5
FLAT_RUN = 12  # bu kadar çekim art arda ünlemsiz, sorusuz ve duygusuz giderse tempo düşer
FLAT_EMOTIONS = {"", "calm", "neutral", "happy", "normal", "relaxed", "content", "smiling", "friendly"}
MAX_SAME_RUN = 3
MIN_VOCAB_USES = 3
MAX_SILENT_SHARE = 0.10
MIN_REPEAT_SHARE = 0.05  # "Too long! Too long!" gibi tekrarlı replik oranı
SHOT_TOLERANCE = 0.10
MIN_SHOT_SLACK = 2  # kısa videoda (30 sn = 9 çekim) 1-2 çekim fark uyarı sayılmaz
NAMED = ("Sam", "Emma", "Max", "Ellie", "Muffin")
# DG Slow English karşılaştırması (28 Ekim): örnek kanalda yakın yüz ve sırttan / omuz üstü çekim çok, mekânlar dolu.
ANGLE_BLOCK = 10  # her 10 çekimde:
MIN_CLOSE = 3  # en az bu kadar "close"
BACK_ANGLES = ("back", "over_shoulder")  # yeni görsellerden en az biri bu açılardan
MIN_SETTING_PARTS = 4  # yer, zaman + renkli ayrıntılar (virgülle ayrılmış)


def _words(line: str) -> list[str]:
    return re.findall(r"[A-Za-z']+", line.lower())


def _repeats(line: str, previous: str) -> bool:
    """Replik kendi içinde bir öbeği tekrarlıyor ya da bir önceki repliği yineliyor mu."""
    words = _words(line)
    if words and words == _words(previous):
        return True
    phrases = [p for p in (_words(x) for x in re.split(r"[.!?]+", line)) if p]
    return len(phrases) != len({tuple(p) for p in phrases}) or any(
        len(w) > 2 and words.count(w) > 1 for w in set(words)
    )


def check(text: str, target_shots: int = 0, learning: bool = False) -> dict:
    """Uyarılar ve Claude'a yapıştırılacak düzeltme istemi. JSON bozuksa tek uyarı o olur.
    learning: İngilizce öğrenme kanalı; izleyici bölümleri ve klişe kuralları da denetlenir."""
    try:
        data = _merge_parts(text)
    except ScenarioError as exc:
        problems = [str(exc)]
        return {"problems": problems, "fix_prompt": fix_prompt(problems)}
    shots = [s for s in data.get("shots") or [] if isinstance(s, dict)]
    problems: list[str] = []
    if not shots:
        problems.append('"shots" listesi yok ya da boş')
        return {"problems": problems, "fix_prompt": fix_prompt(problems)}

    if target_shots and abs(len(shots) - target_shots) > max(MIN_SHOT_SLACK, target_shots * SHOT_TOLERANCE):
        problems.append(f"Çekim sayısı {len(shots)}; bu workflow'un süresi için yaklaşık {target_shots} olmalı.")

    lines = [str(s.get("line", "")).strip() for s in shots]
    spoken = [ln for ln in lines if ln]
    for n, ln in enumerate(lines, 1):
        count = len(ln.split())
        if count > MAX_LINE_WORDS:
            problems.append(f"Shot {n}: line has {count} words (max {MAX_LINE_WORDS}, ideal 2-5). Split or shorten it.")
    if spoken:
        avg = sum(len(ln.split()) for ln in spoken) / len(spoken)
        if avg > IDEAL_AVG_WORDS:
            problems.append(f"Average line length is {avg:.1f} words; aim for 2-5 words per line.")
        share = sum(_repeats(ln, prev) for prev, ln in zip([""] + lines, lines) if ln) / len(spoken)
        if share < MIN_REPEAT_SHARE:
            problems.append(f"Only {share:.0%} of lines repeat a phrase; use more echoes like \"Too long! Too long!\".")

    # Kontrol kanalı bilmez: aile ve senaryoda konuşan misafirler sayılır.
    cast = (set(NAMED) | {str(s.get("speaker", "")).strip() for s in shots}) - {"", "none", "Narrator", "Anlatıcı"}
    for n, s in enumerate(shots, 1):
        desc = f'{s.get("description", "")} {s.get("speaker", "")}'
        named = {c for c in cast if re.search(rf"\b{re.escape(c)}\b", desc)}
        if len(named) > 2:
            problems.append(f"Shot {n}: {len(named)} named characters in frame ({', '.join(sorted(named))}); max 2.")

    run = 0
    for n, (s, ln) in enumerate(zip(shots, lines), 1):
        flat = not re.search(r"[!?]", ln) and str(s.get("emotion", "")).strip().lower() in FLAT_EMOTIONS
        run = run + 1 if flat else 0
        if run == FLAT_RUN:
            problems.append(f"Shots {n - FLAT_RUN + 1}-{n}: {FLAT_RUN} shots in a row without strong emotion, "
                            "exclamation or question. Add a reaction (shock, worry, crying, laughing).")

    same = 0
    for n, s in enumerate(shots, 1):
        same = same + 1 if str(s.get("image", "")).strip().lower() == "same" and n > 1 else 0
        if same == MAX_SAME_RUN + 1:
            problems.append(f'Shot {n}: more than {MAX_SAME_RUN} "same" images in a row; set "image": "new".')

    silent = sum(1 for ln in lines if not ln)
    if silent > len(shots) * MAX_SILENT_SHARE:
        problems.append(f"{silent} silent shots; keep at most {int(len(shots) * MAX_SILENT_SHARE)}.")

    all_text = " ".join(lines).lower()
    for v in data.get("vocabulary") or []:
        word = str(v.get("word", "")).strip().lower() if isinstance(v, dict) else ""
        uses = len(re.findall(rf"\b{re.escape(word)}", all_text)) if word else MIN_VOCAB_USES
        if uses < MIN_VOCAB_USES:
            problems.append(f'Vocabulary word "{word}" is used {uses} times in lines; use it at least {MIN_VOCAB_USES} times.')

    for n, s in enumerate(shots, 1):
        angle = str(s.get("angle") or "").strip().lower()
        if angle and angle not in options.ANGLES:
            problems.append(f'Shot {n}: unknown angle "{angle}". Use one of: {", ".join(options.ANGLES)} (or leave it out).')

    for n, s in enumerate(shots, 1):
        name = str(s.get("sfx") or "").strip()
        if name and not sfx.known(name):
            problems.append(f'Shot {n}: unknown sfx "{name}". Use one of: {", ".join(sfx.NAMES)} (or leave it out).')

    exact: dict[str, set[str]] = {}
    for s in shots:
        setting = str(s.get("setting", "")).strip()
        exact.setdefault(re.sub(r"\W+", " ", setting.lower()).strip(), set()).add(setting)
    for variants in exact.values():
        if len(variants) > 1:
            problems.append("Setting text must be identical for the same place: " + " / ".join(sorted(variants)))

    few_close, no_back = [], []
    for start in range(0, len(shots) - ANGLE_BLOCK + 1, ANGLE_BLOCK):
        block = shots[start : start + ANGLE_BLOCK]
        span = f"{start + 1}-{start + ANGLE_BLOCK}"
        if sum(str(s.get("shot", "")).strip().lower() == "close" for s in block) < MIN_CLOSE:
            few_close.append(span)
        if not any(str(s.get("image", "")).strip().lower() != "same"
                   and str(s.get("angle") or "").strip().lower() in BACK_ANGLES for s in block):
            no_back.append(span)
    if few_close:
        problems.append(f'Shots {", ".join(few_close)}: fewer than {MIN_CLOSE} "close" shots per {ANGLE_BLOCK}; '
                        "use close-ups for emotional moments.")
    if no_back:
        problems.append(f'Shots {", ".join(no_back)}: no new image with angle "back" or "over_shoulder" in these '
                        f"{ANGLE_BLOCK} shots; add at least one.")

    thin = sorted({v for vs in exact.values() for v in vs
                   if v and len([p for p in v.split(",") if p.strip()]) < MIN_SETTING_PARTS})
    if thin:
        problems.append(f"Settings need at least {MIN_SETTING_PARTS} comma-separated parts (place, time and 2-3 "
                        "colorful props or details, background people in public places): " + " / ".join(thin))

    if learning:
        problems += _learning_problems(data, shots)
    return {"problems": problems, "fix_prompt": fix_prompt(problems) if problems else ""}


def fix_prompt(problems: list[str]) -> str:
    return (
        "The script checker found these problems. Fix only these shots and keep everything else the same. "
        "Return the full JSON again.\n\n" + "\n".join(f"- {p}" for p in problems)
    )
