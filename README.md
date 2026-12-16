# Startup Word Daily

**One startup word a day, explained in 30 seconds.** A vertical short for Indian students and
first-time founders who keep hearing "runway", "moat" and "burn rate" and want them in plain words.

**Live page:** [youtube.com/@StartupWordDaily](https://www.youtube.com/@StartupWordDaily) · **Posted video:** [youtube.com/shorts/wb0y-MW2_2s](https://youtube.com/shorts/wb0y-MW2_2s)

One command in, one finished 1080×1920 video out:

```bash
python make.py "runway"
# script ✓  voice ✓  music ✓  visuals ✓  captions ✓  → output/runway.mp4
```

Finished videos are in [`output/`](output/): `runway`, `pivot`, `moat`, `burn-rate`, `bootstrapping`.
Each video comes with a `.txt` file holding the title, description and hashtags, ready to paste when posting.

## Pipeline

| Step | How | Cost |
|---|---|---|
| 1. Script | `words.json` (hand-checked scripts) or, for any new word, `claude -p` writes one in a fixed 4-beat shape: **hook → meaning → real example → takeaway + follow** | free |
| 2. Voice | [edge-tts](https://github.com/rany2/edge-tts), Indian English voice `en-IN-NeerjaExpressiveNeural`, with per-word timings | free, no key |
| 3. Music | A lo-fi chord pad and arpeggio **synthesised in code** (no copyright), ducked under the voice | free |
| 4. Visuals | Animated frames drawn with Pillow: a drifting gradient background, floating particles, a scene card for each beat, a progress bar and a pulsing follow button | free |
| 5. Captions | Word-by-word captions from the TTS timings, burned in large, with the spoken word in yellow | free |
| 6. Video | ffmpeg (bundled via `imageio-ffmpeg`, nothing to install) → H.264 1080×1920 30 fps + AAC | free |

**No API keys are needed.** Nothing secret is in the repo, and `.env` is gitignored in case you add one.

## Run it

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python make.py "moat"            # one word from the bank
python make.py "unit economics"  # a new word: the script is written by `claude -p`
python make.py --daily           # today's word (what the scheduler runs)
python make.py --all             # render every word in words.json
```

Options: `VOICE=en-IN-PrabhatNeural python make.py pivot` changes the voice, and `VOICE_RATE=+10%` speeds it up.

## Schedule

[`.github/workflows/daily.yml`](.github/workflows/daily.yml) runs `python make.py --daily` every day at
08:00 IST, then commits the new MP4 to `output/`. It can also be started by hand from the Actions tab.

## Story structure (every video)

1. **Hook (0–2 s):** the word on screen and a surprising line ("Slack started as a video game. Then it pivoted.")
2. **What it means:** one plain-English definition
3. **In real life:** one concrete example, in rupees and Indian companies where possible
4. **Payoff:** a one-line takeaway, then "Follow Startup Word Daily"
