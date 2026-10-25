"""Altyazı: kelime zamanlarını senaryo metnine oturtur, .srt ve .ass (gömülü) dosyası yazar.

Metin her zaman senaryodan gelir. faster-whisper yalnızca zamanı verir; tanıdığı
kelimeler senaryodakiyle eşleştirilir, eşleşmeyenlerin zamanı komşulardan bölüştürülür.
Böylece Türkçede tanıma hatası olsa bile altyazıda yanlış kelime görünmez.
"""

import difflib
import re
from dataclasses import dataclass

TR_FOLD = str.maketrans("çğıöşüâîûİI", "cgiosuaiuii")


@dataclass
class Word:
    text: str
    start: float
    end: float


def _norm(token: str) -> str:
    return re.sub(r"[^\w]", "", token.translate(TR_FOLD).lower().translate(TR_FOLD))


def _spread(tokens: list[str], start: float, end: float) -> list[Word]:
    """Zamanı bilinmeyen kelimeleri [start, end] aralığına uzunluklarına göre dağıtır."""
    if not tokens:
        return []
    weights = [max(len(_norm(t)), 1) + 1 for t in tokens]
    total = sum(weights)
    span = max(end - start, 0.05 * len(tokens))
    words, t = [], start
    for token, w in zip(tokens, weights):
        dur = span * w / total
        words.append(Word(token, t, t + dur))
        t += dur
    return words


def align(text: str, recognized: list[dict], duration: float) -> list[Word]:
    """recognized: [{"w", "s", "e"}] (Whisper). Senaryo kelimelerini zamanlarıyla döner."""
    tokens = text.split()
    if not tokens:
        return []
    heard = [r for r in recognized if _norm(str(r.get("w", "")))]
    if not heard:
        return _spread(tokens, 0.05, max(duration - 0.05, 0.1))

    script_n = [_norm(t) for t in tokens]
    heard_n = [_norm(str(r["w"])) for r in heard]
    timed: list[Word | None] = [None] * len(tokens)
    matcher = difflib.SequenceMatcher(a=script_n, b=heard_n, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                h = heard[j1 + k]
                timed[i1 + k] = Word(tokens[i1 + k], float(h["s"]), float(h["e"]))
        elif tag == "replace":
            # Farklı sayıda kelime: tanınan bloğun zaman aralığını senaryo kelimelerine bölüştür.
            block = _spread(tokens[i1:i2], float(heard[j1]["s"]), float(heard[j2 - 1]["e"]))
            for k, w in enumerate(block):
                timed[i1 + k] = w

    # Kalan boşluklar (Whisper'ın duymadığı kelimeler): önceki ve sonraki bilinen zaman arasına.
    i = 0
    while i < len(tokens):
        if timed[i] is not None:
            i += 1
            continue
        j = i
        while j < len(tokens) and timed[j] is None:
            j += 1
        start = timed[i - 1].end if i > 0 else 0.05
        end = timed[j].start if j < len(tokens) else max(duration - 0.05, start + 0.1)
        for k, w in enumerate(_spread(tokens[i:j], start, max(end, start + 0.05 * (j - i)))):
            timed[i + k] = w
        i = j

    words = [w for w in timed if w is not None]
    for a, b in zip(words, words[1:]):  # sıra bozulmasın
        if b.start < a.start:
            b.start = a.start
        if a.end > b.start:
            a.end = b.start
    for w in words:
        w.end = max(w.end, w.start + 0.04)
    return words


def chunks(words: list[Word], max_words: int, max_chars: int) -> list[list[Word]]:
    """Ekranda birlikte görünecek kelime grupları; noktalama işaretinde grup kapanır."""
    groups: list[list[Word]] = []
    current: list[Word] = []
    for w in words:
        length = sum(len(x.text) + 1 for x in current) + len(w.text)
        if current and (len(current) >= max_words or length > max_chars):
            groups.append(current)
            current = []
        current.append(w)
        if re.search(r"[.!?…:;]$", w.text) or (w.text.endswith(",") and len(current) >= max(1, max_words // 3)):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def upper_tr(text: str, language: str) -> str:
    if language == "tr":
        text = text.replace("i", "İ").replace("ı", "I")
    return text.upper()


def _ts_srt(t: float) -> str:
    ms = int(round(max(t, 0) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _ts_ass(t: float) -> str:
    cs = int(round(max(t, 0) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _ass_text(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")")


@dataclass
class Cue:
    start: float
    end: float
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


def cues(words: list[Word], max_words: int, max_chars: int, scene_end: float) -> list[Cue]:
    """Gruplar arasında kısa boşluk kalmasın diye her grup bir sonrakine kadar uzar (en fazla 0.4 sn)."""
    groups = chunks(words, max_words, max_chars)
    result = []
    for n, g in enumerate(groups):
        nxt = groups[n + 1][0].start if n + 1 < len(groups) else scene_end
        result.append(Cue(g[0].start, min(max(g[-1].end, g[0].start + 0.3) + 0.4, nxt), g))
    return result


def wrap_two_lines(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    words = text.split()
    best, best_diff = text, len(text)
    for k in range(1, len(words)):
        a, b = " ".join(words[:k]), " ".join(words[k:])
        if abs(len(a) - len(b)) < best_diff:
            best, best_diff = f"{a}\\N{b}", abs(len(a) - len(b))
    return best


def srt(all_cues: list[Cue]) -> str:
    out = []
    for n, c in enumerate(all_cues, start=1):
        out.append(f"{n}\n{_ts_srt(c.start)} --> {_ts_srt(c.end)}\n{c.text}\n")
    return "\n".join(out)


def _header(width: int, height: int, font: str, size: int, outline: float, margin_v: int, box: bool) -> str:
    border_style = 3 if box else 1
    back = "&H99000000" if box else "&H64000000"
    return (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding\n"
        f"Style: Default,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,{back},-1,0,0,0,100,100,0,0,"
        f"{border_style},{outline},2,2,{int(width * 0.06)},{int(width * 0.06)},{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


HIGHLIGHT = "&H0000D7FF"  # sarı (ASS renkleri BBGGRR)


def ass_word_by_word(all_cues: list[Cue], width: int, height: int, language: str, font: str = "Arial Black") -> str:
    """Reels/TikTok stili: 2-3 kelimelik büyük grup, konuşulan kelime sarı."""
    short = min(width, height)
    vertical = height > width
    header = _header(width, height, font, int(short * 0.085), short * 0.009, int(height * (0.26 if vertical else 0.12)), False)
    lines = []
    for c in all_cues:
        texts = [_ass_text(upper_tr(w.text, language)) for w in c.words]
        for k, w in enumerate(c.words):
            start = c.start if k == 0 else w.start
            end = c.words[k + 1].start if k + 1 < len(c.words) else c.end
            if end - start < 0.02:
                continue
            body = " ".join(f"{{\\c{HIGHLIGHT}&}}{t}{{\\c&H00FFFFFF&}}" if i == k else t for i, t in enumerate(texts))
            lines.append(f"Dialogue: 0,{_ts_ass(start)},{_ts_ass(end)},Default,,0,0,0,,{body}")
    return header + "\n".join(lines) + "\n"


def ass_color(hex_rgb: str, alpha: int = 0) -> str:
    """#RRGGBB -> ASS &HAABBGGRR. Geçersizse koyu mavi."""
    h = hex_rgb.strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        h = "2F5FD0"
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


@dataclass
class Overlay:
    """Ekranda bir süre duran etiket (ör. "LATER IN THIS EPISODE...")."""

    start: float
    end: float
    text: str


def ass_box(
    lines: list[Cue], width: int, height: int, color: str, badge: str = "", tags: list[Overlay] | None = None,
    total: float = 0.0, font: str = "Arial Rounded MT Bold", language: str = "en",
) -> str:
    """Öğrenme kanalı stili (DG Slow English): kısa kelime grupları BÜYÜK HARFLE, alt ortada kanal renginde
    kutu içinde; köşede seviye rozeti, sol üstte bölüm etiketleri."""
    short = min(width, height)
    vertical = height > width
    box = ass_color(color)
    size = int(short * (0.065 if vertical else 0.085))
    pad = round(short * 0.02, 1)
    margin = int(width * 0.08)
    style = (
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding\n"
        f"Style: Default,{font},{size},&H00FFFFFF,&H00FFFFFF,{box},{box},-1,0,0,0,100,100,0,0,3,{pad},0,2,"
        f"{margin},{margin},{int(height * (0.12 if vertical else 0.085))},1\n"
        f"Style: Badge,{font},{int(size * 0.62)},&H00FFFFFF,&H00FFFFFF,{box},{box},-1,0,0,0,100,100,0,0,3,"
        f"{round(pad * 0.8, 1)},0,3,{int(width * 0.025)},{int(width * 0.025)},{int(height * 0.03)},1\n"
        f"Style: Tag,{font},{int(size * 0.55)},&H00402010,&H00402010,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,"
        f"{round(pad * 0.7, 1)},0,7,{int(width * 0.025)},{int(width * 0.025)},{int(height * 0.035)},1\n"
    )
    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {width}\nPlayResY: {height}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        f"[V4+ Styles]\n{style}\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    max_chars = 30 if vertical else 46
    events = [
        f"Dialogue: 0,{_ts_ass(c.start)},{_ts_ass(c.end)},Default,,0,0,0,,"
        f"{wrap_two_lines(_ass_text(upper_tr(c.text, language)), max_chars)}"
        for c in lines
    ]
    if badge and total:
        events.append(f"Dialogue: 1,{_ts_ass(0)},{_ts_ass(total)},Badge,,0,0,0,,{_ass_text(badge)}")
    for t in tags or []:
        events.append(f"Dialogue: 1,{_ts_ass(t.start)},{_ts_ass(t.end)},Tag,,0,0,0,,{_ass_text(t.text)}")
    return header + "\n".join(events) + "\n"


def ass_classic(all_cues: list[Cue], width: int, height: int, font: str = "Arial") -> str:
    """Klasik alt satır: en fazla iki satır, yarı saydam kutu üstünde."""
    short = min(width, height)
    vertical = height > width
    max_chars = 28 if vertical else 42
    header = _header(width, height, font, int(short * 0.048), short * 0.012, int(height * (0.14 if vertical else 0.07)), True)
    lines = [
        f"Dialogue: 0,{_ts_ass(c.start)},{_ts_ass(c.end)},Default,,0,0,0,,{wrap_two_lines(_ass_text(c.text), max_chars)}"
        for c in all_cues
    ]
    return header + "\n".join(lines) + "\n"
