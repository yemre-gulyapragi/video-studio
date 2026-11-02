# Video Studio

A desktop app that turns a story script into a finished, narrated 3D-animated video, running fully on a
laptop GPU (RTX 4050, 6 GB VRAM, 16 GB RAM). It powers the YouTube channel **Muffin English**, which publishes
10-minute "Slow English" stories for A2 English learners.

From one JSON script (180 shots), the app produces:

- consistent character images for every shot (FLUX.1 Kontext with per-character reference photos)
- short animated clips from those images (LTX-Video / Wan 2.2)
- an expressive voice for each line (Chatterbox, with emotion-driven intensity), word-level timing (faster-whisper)
- box-style subtitles, sound effects and background music that pauses on story beats
- intro, "your turn" and quiz cards and three thumbnail options (Remotion)
- the final video, the subtitle file, the YouTube title and description, and three vertical Shorts

## How it works

```
script (JSON) ──► checker ──► images (ComfyUI + FLUX Kontext GGUF)
                                 │  automatic image review, retries
                                 ▼
                 voice (Chatterbox) ──► alignment (faster-whisper)
                                 ▼
                 clips (LTX / Wan) ──► FFmpeg: timeline, cuts, subtitles, SFX, music
                                 ▼
                 Remotion cards + thumbnails ──► delivery folder + 3 Shorts
```

- **Backend:** Python, FastAPI, SQLModel (SQLite). A background worker runs the pipeline stage by stage and can
  pause and resume. An autopilot advances approved videos without supervision overnight.
- **Engines:** each heavy model runs as a separate process in its own virtual environment (`backend/sidecar/`),
  so a crash or out-of-memory error never takes down the app, and VRAM is freed between stages.
- **Frontend:** Next.js + React (dashboard, workflows, character and music libraries, storyboard review).
- **Desktop:** Electron shell around the local server.
- **Video graphics:** Remotion (React) for cards, banners and thumbnail overlays.
- **Scripts:** a validator (`backend/app/scenario.py`) enforces the channel's format: line length,
  vocabulary repetition, camera-angle mix, at most two named characters per frame, and viewer-interaction
  fields (repeat, pause, quiz, replay, vote).

## Running locally

```
kurulum.cmd        # creates .venv, installs backend and frontend dependencies
baslat.cmd         # starts the app
```

Models are downloaded on first use into `engines/` (not tracked). Tests:

```
cd backend
..\.venv\Scripts\python -m pytest -q
```

## Repository layout

| Path | Contents |
|---|---|
| `backend/app/` | API, pipeline worker, media assembly, script parser and checker |
| `backend/sidecar/` | isolated runners for TTS, alignment, lip sync and video models |
| `frontend/` | Next.js UI |
| `desktop/` | Electron wrapper |
| `remotion/` | cards, thumbnails, banner |
| `scripts/` | Shorts cutting, compilations, channel art, maintenance |
| `senaryolar/`, `takvimler/` | episode scripts and the publishing calendar |
