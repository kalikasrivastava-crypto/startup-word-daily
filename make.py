#!/usr/bin/env python3
"""Startup Word Daily: one startup word in, one finished 9:16 short out.

    python make.py "runway"          # one video -> output/runway.mp4
    python make.py --daily           # today's word from the bank (used by the scheduler)
    python make.py "unit economics"  # a word not in the bank: script written by `claude -p`

Pipeline: script -> voice (edge-tts, word timings) -> music (synthesised, royalty-free)
          -> visuals (animated frames) -> captions (word-by-word, burned in) -> MP4.
"""
import argparse
import asyncio
import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import edge_tts
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
W, H, FPS = 1080, 1920, 30
SR = 44100
PAGE = "STARTUP WORD DAILY"
HANDLE = "@StartupWordDaily"
VOICE = os.environ.get("VOICE", "en-IN-NeerjaExpressiveNeural")
RATE = os.environ.get("VOICE_RATE", "+6%")
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

ACCENT = (255, 210, 63)    # yellow: the word, highlights
TEAL = (64, 224, 208)      # labels
WHITE = (255, 255, 255)

LEAD_IN, GAP, TAIL = 0.15, 0.35, 1.0


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- 1. script
PROMPT = """You write 25-second vertical videos for a page called Startup Word Daily,
which explains one startup term a day to Indian students and first-time founders.
Write a script for the term: "{topic}".
Return ONLY JSON, no prose, in exactly this shape:
{{"word": "<Term in Title Case>", "segments": [
 {{"label": "TODAY'S WORD", "card": "<the term>", "say": "<hook, max 12 words, a surprising fact or question>"}},
 {{"label": "WHAT IT MEANS", "card": "<definition in max 7 words>", "say": "<plain definition, max 25 words>"}},
 {{"label": "IN REAL LIFE", "card": "<example in max 8 words>", "say": "<one concrete example, Indian context welcome, max 25 words>"}},
 {{"label": "REMEMBER", "card": "<takeaway in max 8 words>", "say": "<takeaway line>. Follow Startup Word Daily for a new word every day."}}
]}}
Use only plain ASCII characters. Facts must be true."""


def get_script(topic):
    bank = json.loads((ROOT / "words.json").read_text())
    key = topic.strip().lower()
    if key in bank:
        log(f"script: from words.json ({key})")
        return bank[key]
    if not shutil.which("claude"):
        sys.exit(f"'{topic}' is not in words.json and the claude CLI is not installed to write a new script.")
    log("script: asking claude -p ...")
    res = subprocess.run(["claude", "-p", PROMPT.format(topic=topic)],
                         capture_output=True, text=True, timeout=240)
    match = re.search(r"\{.*\}", res.stdout, re.S)
    if not match:
        sys.exit(f"claude -p returned no JSON:\n{res.stdout}\n{res.stderr}")
    data = json.loads(match.group(0))
    assert len(data["segments"]) == 4 and all(s["say"] for s in data["segments"])
    return data


# ---------------------------------------------------------------- 2. voice
async def _tts(text, mp3):
    comm = edge_tts.Communicate(text, VOICE, rate=RATE, boundary="WordBoundary")
    words = []
    with open(mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append([start, start + chunk["duration"] / 1e7, chunk["text"]])
    return words


def read_audio(path, tmp):
    wav = Path(tmp) / (Path(path).stem + ".wav")
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), str(wav)],
                   check=True)
    with wave.open(str(wav)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768


def make_voice(script, tmp):
    """Synthesise each segment, then lay them on one timeline with absolute word timings."""
    pieces, timeline, cursor = [np.zeros(int(LEAD_IN * SR), np.float32)], [], LEAD_IN
    for i, seg in enumerate(script["segments"]):
        mp3 = Path(tmp) / f"seg{i}.mp3"
        words = asyncio.run(_tts(seg["say"], mp3))
        audio = read_audio(mp3, tmp)
        dur = len(audio) / SR
        timeline.append({**seg, "start": cursor, "end": cursor + dur,
                         "words": [(cursor + a, cursor + b, w) for a, b, w in words]})
        pieces += [audio, np.zeros(int(GAP * SR), np.float32)]
        cursor += dur + GAP
    pieces.append(np.zeros(int(TAIL * SR), np.float32))
    voice = np.concatenate(pieces)
    log(f"voice: {len(voice) / SR:.1f}s, {sum(len(s['words']) for s in timeline)} words timed")
    return voice, timeline


# ---------------------------------------------------------------- 3. music
def make_music(n, voice):
    """A soft lo-fi pad + arpeggio, synthesised here, so there is no copyright question."""
    t = np.arange(n) / SR
    out = np.zeros(n, np.float32)
    chords = [[48, 52, 55, 59], [45, 48, 52, 55], [41, 45, 48, 52], [43, 47, 50, 53]]  # Cmaj7 Am7 Fmaj7 G7
    bar = 2.4
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)
    for b in range(int(math.ceil(n / SR / bar))):
        s, e = int(b * bar * SR), min(n, int((b + 1) * bar * SR))
        if s >= n:
            break
        tt = t[s:e] - b * bar
        env = np.minimum(1, tt / 0.4) * np.minimum(1, (bar - tt) / 0.4)
        chord = chords[b % 4]
        for m in chord:
            f = hz(m)
            out[s:e] += 0.18 * env * (np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(2 * np.pi * f * 1.003 * tt))
        step = bar / 8
        for k in range(8):  # pluck arpeggio, eighth notes
            ps = s + int(k * step * SR)
            pe = min(e, ps + int(step * SR * 1.6))
            if ps >= e:
                break
            pt = t[ps:pe] - t[ps]
            f = hz(chord[[0, 1, 2, 3, 2, 1, 2, 3][k]] + 24)
            out[ps:pe] += 0.12 * np.exp(-7 * pt) * np.sin(2 * np.pi * f * pt)
        kick_t = tt[: int(0.15 * SR)]  # soft kick on the bar
        out[s:s + len(kick_t)] += 0.35 * np.exp(-25 * kick_t) * np.sin(2 * np.pi * 60 * kick_t)
    out /= np.abs(out).max() + 1e-9
    # duck the music under the voice
    k = int(0.25 * SR)
    env = np.convolve(np.abs(voice), np.ones(k) / k, mode="same")
    env = np.clip(env / (env.max() + 1e-9) * 3, 0, 1)
    gain = 0.16 - 0.10 * env
    fade = np.minimum(1, np.minimum(t / 0.5, (t[-1] - t) / 1.2))
    return out * gain * fade


# ---------------------------------------------------------------- 4. visuals + 5. captions
FONT_DIRS = ["/System/Library/Fonts/Supplemental", "/System/Library/Fonts", "/Library/Fonts",
             "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation", str(ROOT / "fonts")]


def font(size, heavy=True):
    names = (["Arial Black.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"] if heavy
             else ["Arial Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"])
    for d in FONT_DIRS:
        for n in names:
            if (Path(d) / n).exists():
                return ImageFont.truetype(str(Path(d) / n), size)
    return ImageFont.load_default(size)


def wrap(text, fnt, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if fnt.getlength(trial) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    return lines + [cur] if cur else lines


def make_background():
    """A large, blurred gradient with colour blobs; each frame crops a drifting window from it."""
    bw, bh = W + 240, H + 260
    y = np.linspace(0, 1, bh)[:, None, None]
    top, bot = np.array([18, 14, 52]), np.array([40, 20, 72])
    img = (top * (1 - y) + bot * y) * np.ones((1, bw, 1))
    bg = Image.fromarray(img.astype(np.uint8), "RGB")
    blobs = Image.new("RGB", (bw, bh))
    d = ImageDraw.Draw(blobs)
    for (x, yy, r, c) in [(200, 300, 380, (255, 120, 60)), (1100, 700, 420, (40, 190, 200)),
                          (300, 1500, 450, (150, 60, 220)), (1050, 1900, 380, (255, 80, 140))]:
        d.ellipse([x - r, yy - r, x + r, yy + r], fill=c)
    blobs = blobs.filter(ImageFilter.GaussianBlur(170))
    return Image.blend(bg, blobs, 0.42)


def ease(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def render_card(seg, first):
    """The big on-screen text for a scene, rendered once into a transparent layer."""
    layer = Image.new("RGBA", (W, 900), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    lab = font(50, heavy=False)
    label = "  ".join(seg["label"])  # letter-spaced look
    d.text((W / 2, 40), label, font=lab, fill=TEAL + (255,), anchor="mm")
    if first:
        size = 230
        f = font(size)
        while f.getlength(seg["card"].upper()) > 940 and size > 90:
            size -= 6
            f = font(size)
        d.rounded_rectangle([60, 140, W - 60, 140 + size + 120], radius=48, fill=(255, 255, 255, 26))
        d.text((W / 2, 200 + size / 2), seg["card"].upper(), font=f, fill=ACCENT + (255,), anchor="mm",
               stroke_width=4, stroke_fill=(30, 20, 60, 255))
    else:
        f = font(92)
        lines = wrap(seg["card"], f, 880)
        lh = 118
        box_h = lh * len(lines) + 90
        d.rounded_rectangle([60, 120, W - 60, 120 + box_h], radius=44, fill=(255, 255, 255, 30))
        d.rectangle([60, 120 + 40, 74, 120 + box_h - 40], fill=ACCENT + (255,))
        for i, line in enumerate(lines):
            d.text((W / 2 + 8, 120 + 45 + lh * i + lh / 2), line, font=f, fill=WHITE + (255,), anchor="mm")
    return layer


def caption_chunks(timeline):
    """Group the spoken words into on-screen chunks of up to 3 words, breaking at punctuation."""
    chunks = []
    for seg in timeline:
        cur = []
        for w in seg["words"]:
            cur.append(w)
            if len(cur) == 3 or re.search(r"[.,?!:;]$", w[2]):
                chunks.append(cur)
                cur = []
        if cur:
            chunks.append(cur)
    for i, c in enumerate(chunks):  # hold each chunk until the next one starts (max 0.6s after)
        nxt = chunks[i + 1][0][0] if i + 1 < len(chunks) else c[-1][1] + 0.6
        c.append(min(nxt, c[-1][1] + 0.6))
    return chunks


CAP_FONT = None


def layout_chunk(chunk):
    global CAP_FONT
    words = [w[2].upper() for w in chunk[:-1]]
    size = 104
    f = font(size)
    space = f.getlength(" ")
    while sum(f.getlength(x) for x in words) + space * (len(words) - 1) > 960 and size > 50:
        size -= 4
        f = font(size)
        space = f.getlength(" ")
    total = sum(f.getlength(x) for x in words) + space * (len(words) - 1)
    x = (W - total) / 2
    pos = []
    for wtxt in words:
        pos.append((x, wtxt))
        x += f.getlength(wtxt) + space
    return f, pos


def draw_frame(t, total, bg, timeline, cards, chunks, layouts):
    ox = 120 + 110 * math.sin(t * 0.35)
    oy = 130 + 120 * math.cos(t * 0.27)
    frame = bg.crop((int(ox), int(oy), int(ox) + W, int(oy) + H)).convert("RGBA")
    d = ImageDraw.Draw(frame)

    # floating particles
    for i in range(14):
        px = (i * 197 + t * (20 + i * 3)) % W
        py = H - ((i * 331 + t * (35 + i * 4)) % (H + 100))
        r = 3 + (i % 4) * 2
        d.ellipse([px - r, py - r, px + r, py + r], fill=(255, 255, 255, 60))

    # progress bar + brand
    d.rectangle([0, 0, W, 14], fill=(255, 255, 255, 40))
    d.rectangle([0, 0, int(W * t / total), 14], fill=ACCENT + (255,))
    brand = font(40, heavy=False)
    bw_ = brand.getlength(PAGE) + 70
    d.rounded_rectangle([(W - bw_) / 2, 110, (W + bw_) / 2, 186], radius=38, fill=(0, 0, 0, 90))
    d.text((W / 2, 148), PAGE, font=brand, fill=WHITE, anchor="mm")

    # scene card, slides up and fades in on each new scene
    idx = 0
    for i, seg in enumerate(timeline):
        if t >= seg["start"] - 0.2:
            idx = i
    p = ease((t - (timeline[idx]["start"] - 0.2)) / 0.45)
    card = cards[idx]
    if p < 1:
        card = card.copy()
        card.putalpha(card.getchannel("A").point(lambda a: int(a * p)))
    y = 330 + int(70 * (1 - p)) - int(6 * math.sin(t * 1.3))
    frame.alpha_composite(card, (0, y))

    # captions: the chunk being spoken, current word in yellow
    for ci, ch in enumerate(chunks):
        if ch[0][0] - 0.05 <= t < ch[-1]:
            f, pos = layouts[ci]
            pop = ease((t - ch[0][0] + 0.05) / 0.12)
            cy = 1330 + int(18 * (1 - pop))
            for wi, (x, wtxt) in enumerate(pos):
                a, b, _ = ch[wi]
                active = a - 0.03 <= t < (ch[wi + 1][0] if wi + 1 < len(ch) - 1 else ch[-1])
                d.text((x, cy), wtxt, font=f, anchor="lm", fill=ACCENT if active else WHITE,
                       stroke_width=9, stroke_fill=(0, 0, 0))
            break

    # call to action on the last scene
    if idx == len(timeline) - 1:
        pulse = 1 + 0.04 * math.sin(t * 6)
        cta = font(int(50 * pulse))
        text = "FOLLOW  " + HANDLE
        cw = cta.getlength(text) + 80
        d.rounded_rectangle([(W - cw) / 2, 1520, (W + cw) / 2, 1620], radius=50, fill=ACCENT)
        d.text((W / 2, 1570), text, font=cta, fill=(25, 15, 50), anchor="mm")
    return frame.convert("RGB")


# ---------------------------------------------------------------- 6. assemble
def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def make(topic):
    OUT.mkdir(exist_ok=True)
    script = get_script(topic)
    slug = slugify(script["word"])
    with tempfile.TemporaryDirectory() as tmp:
        voice, timeline = make_voice(script, tmp)
        audio = voice * 0.95 + make_music(len(voice), voice)
        audio = np.clip(audio / max(1.0, np.abs(audio).max()), -1, 1)
        wav = Path(tmp) / "mix.wav"
        with wave.open(str(wav), "w") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes((audio * 32767).astype(np.int16).tobytes())
        log("music: synthesised and ducked under the voice")

        total = len(voice) / SR
        n_frames = int(total * FPS)
        bg = make_background()
        cards = [render_card(s, i == 0) for i, s in enumerate(timeline)]
        chunks = caption_chunks(timeline)
        layouts = [layout_chunk(c) for c in chunks]

        out = OUT / f"{slug}.mp4"
        cmd = [FFMPEG, "-y", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
               "-i", str(wav),
               "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        for i in range(n_frames):
            proc.stdin.write(draw_frame(i / FPS, total, bg, timeline, cards, chunks, layouts).tobytes())
            if i % (FPS * 5) == 0:
                log(f"visuals: frame {i}/{n_frames}")
        proc.stdin.close()
        if proc.wait() != 0:
            sys.exit("ffmpeg failed")

    # post copy, ready to paste into YouTube Shorts / Reels
    hook = script["segments"][0]["say"]
    (OUT / f"{slug}.txt").write_text(
        f"TITLE: {script['word']}: explained in 30 seconds #shorts\n\n"
        f"DESCRIPTION:\n{hook} {script['segments'][1]['say']}\n\n"
        f"A new startup word every day. Follow {HANDLE}.\n\n"
        f"#startups #entrepreneurship #founders #startupindia #business #shorts\n")
    log(f"done: {out.relative_to(ROOT)} ({total:.1f}s, {W}x{H})")
    return out


def main():
    ap = argparse.ArgumentParser(description="Startup Word Daily: a word in, a short video out.")
    ap.add_argument("topic", nargs="?", help="startup word, e.g. 'runway'")
    ap.add_argument("--daily", action="store_true", help="pick today's word from words.json")
    ap.add_argument("--all", action="store_true", help="render every word in words.json")
    a = ap.parse_args()
    bank = list(json.loads((ROOT / "words.json").read_text()))
    if a.all:
        for k in bank:
            make(k)
    elif a.daily:
        make(bank[dt.date.today().toordinal() % len(bank)])
    elif a.topic:
        make(a.topic)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
