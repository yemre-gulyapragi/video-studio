"""Ses efekti kütüphanesini Freesound'dan indirir (yalnız CC0 sesler).

Her ad için (backend/app/sfx.py NAMES) arama yapılır, en çok indirilen kısa CC0 ses seçilir,
yüksek kaliteli önizlemesi (mp3) indirilip 24 kHz mono WAV'a çevrilir, ses seviyesi eşitlenir.
Sonuç: data/sfx/<ad>.wav ve data/sfx/sfx.json (kaynak, yazar, lisans).

Çalıştırma: .venv\\Scripts\\python.exe scripts\\sfx_indir.py FREESOUND_API_ANAHTARI [ad ...]
Ad verilirse yalnız onlar indirilir; o adın sesi zaten varsa bir sonraki aday seçilir (beğenilmeyeni değiştirmek için).
"""

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app import media, sfx  # noqa: E402

API = "https://freesound.org/apiv2/search/text/"
# Elle seçilen sesler (Freesound id, 26 Ekim): aramanın ilk sonucu yanlış ya da boş çıkanlar.
PICKS = {
    "laugh": 371342,  # D2_kidslaughing
    "giggle": 19260,  # cute giggles
    "gasp": 341908,  # Gasp.
    "cry": 156098,  # Child crying
    "whine": 350593,  # Chihuahua Puppy Whine
    "applause": 277021,  # Applause 2
    "cheer": 162395,  # yay
    "thud": 339114,  # thud
    "ding": 407258,  # Ding! idea
    "tada": 397355,  # Tada Fanfare A
    "rain": 137022,  # Light rain
}
FIELDS = "id,name,username,license,previews,duration,url"
LONG = {"applause": 5.0, "cheer": 4.0, "rain": 6.0, "footsteps": 3.0, "laugh": 4.0, "cry": 4.0}
MAX_SECONDS = 2.5


def search(key: str, name: str, skip: set[int]) -> dict | None:
    longest = LONG.get(name, MAX_SECONDS)
    params = {
        "query": sfx.NAMES[name],
        "filter": f'license:"Creative Commons 0" duration:[0.2 TO {longest + 3}]',
        "sort": "downloads_desc",
        "fields": FIELDS,
        "page_size": 15,
        "token": key,
    }
    req = urllib.request.Request(f"{API}?{urllib.parse.urlencode(params)}", headers={"User-Agent": "VideoStudio"})
    results = json.load(urllib.request.urlopen(req, timeout=30)).get("results", [])
    for r in results:
        if r["id"] not in skip:
            return r
    return None


def prepare(src: Path, out: Path, seconds: float) -> None:
    fade = min(0.3, seconds / 4)
    media.run(["-i", str(src), "-af",
               "silenceremove=start_periods=1:start_threshold=-50dB,"  # baştaki sessizlik: efekt çekimle başlasın
               f"atrim=0:{seconds},afade=t=out:st={max(seconds - fade, 0):.2f}:d={fade:.2f},loudnorm=I=-20:TP=-2",
               "-ac", "1", "-ar", str(media.VOICE_RATE), "-sample_fmt", "s16", str(out)])


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    key, only = args[0], [sfx.normalize(a) for a in args[1:]]
    sfx.SFX_DIR.mkdir(parents=True, exist_ok=True)
    lib = sfx.library()
    for name in only or sfx.NAMES:
        if name not in sfx.NAMES:
            print(f"{name}: bilinmeyen ad")
            continue
        skip = {lib[name]["id"]} if only and name in lib else set()
        if name in PICKS and PICKS[name] not in skip:
            url = f"https://freesound.org/apiv2/sounds/{PICKS[name]}/?fields={FIELDS}&token={key}"
            hit = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "VideoStudio"}),
                                                   timeout=30))
        else:
            hit = search(key, name, skip)
        if not hit:
            print(f"{name}: CC0 ses bulunamadı")
            continue
        mp3 = sfx.SFX_DIR / f"_{name}.mp3"
        urllib.request.urlretrieve(hit["previews"]["preview-hq-mp3"], mp3)
        prepare(mp3, sfx.SFX_DIR / f"{name}.wav", min(hit["duration"], LONG.get(name, MAX_SECONDS)))
        mp3.unlink(missing_ok=True)
        lib[name] = {"file": f"{name}.wav", "id": hit["id"], "title": hit["name"], "author": hit["username"],
                     "license": "CC0", "url": hit["url"]}
        sfx.MANIFEST.write_text(json.dumps(lib, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{name}: {hit['name']} ({hit['duration']:.1f} sn, {hit['username']})")


if __name__ == "__main__":
    main()
