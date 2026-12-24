import asyncio
import datetime
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import edge_tts
import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from PIL import Image, ImageDraw, ImageFont

# ==============================
# Configuration
# ==============================
WIDTH = 720
HEIGHT = 1280
FPS = 30
COUNTDOWN_SECONDS = 5
REVEAL_SECONDS = 5

DURATION_MINUTES = int(os.getenv("DURATION_MINUTES", "120"))
NUM_QUESTIONS = int(os.getenv("NUM_QUESTIONS", "120"))
PRIVACY_STATUS = os.getenv("PRIVACY_STATUS", "public").strip().lower()
DRY_RUN = os.getenv("DRY_RUN", "false").strip().lower() == "true"

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
YT_CLIENT_ID = os.getenv("YT_CLIENT_ID", "").strip()
YT_CLIENT_SECRET = os.getenv("YT_CLIENT_SECRET", "").strip()
YT_REFRESH_TOKEN = os.getenv("YT_REFRESH_TOKEN", "").strip()

TTS_VOICE = os.getenv("TTS_VOICE", "hi-IN-MadhurNeural")
BUILD_DIR = Path("build")

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
TODAY_IST = datetime.datetime.now(IST)
DATE_STR = TODAY_IST.strftime("%d %b %Y")
DAY_OF_YEAR = TODAY_IST.timetuple().tm_yday

DAILY_THEMES = [
    "Indian History, Freedom Struggle & Ancient Civilizations",
    "Indian & World Geography, Rivers, Mountains & National Parks",
    "General Science, Physics, Chemistry, Biology & Human Body",
    "Indian Polity, Constitution, Parliament & Important Articles",
    "ISRO, Space Missions, Defence & Science Technology",
    "Static GK, Awards, Books, Sports & International Organizations",
    "Mixed SSC, UPSC, Railway & Banking High-Frequency GK",
]
TODAY_THEME = DAILY_THEMES[DAY_OF_YEAR % len(DAILY_THEMES)]

GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
]

FALLBACK_QUESTIONS = [
    {
        "question": "Bharat ka rashtriya pakshi kaun sa hai?",
        "options": ["Mor (Peacock)", "Baaz (Eagle)", "Tota (Parrot)", "Kabootar (Pigeon)"],
        "answer_index": 0,
        "explanation": "Mor ko 1963 mein Bharat ka rashtriya pakshi ghoshit kiya gaya tha.",
    },
    {
        "question": "ISRO ka mukhyalaya (Headquarters) kahan sthit hai?",
        "options": ["Mumbai", "Bengaluru", "New Delhi", "Hyderabad"],
        "answer_index": 1,
        "explanation": "ISRO ka headquarters Bengaluru, Karnataka mein hai.",
    },
    {
        "question": "Surya ke sabse kareeb kaun sa grah (Planet) hai?",
        "options": ["Shukra (Venus)", "Prithvi (Earth)", "Budh (Mercury)", "Mangal (Mars)"],
        "answer_index": 2,
        "explanation": "Budh (Mercury) solar system mein Surya ke sabse nazdeek hai.",
    },
    {
        "question": "Bharat ka Samvidhan (Constitution) kab laagu hua tha?",
        "options": ["15 August 1947", "26 November 1949", "26 January 1950", "2 October 1950"],
        "answer_index": 2,
        "explanation": "26 January 1950 ko Bharat ka Samvidhan poori tarah laagu hua tha.",
    },
    {
        "question": "Manav sharir ki sabse badi haddi (Longest Bone) kaun si hai?",
        "options": ["Stapes", "Femur", "Tibia", "Humerus"],
        "answer_index": 1,
        "explanation": "Femur (jaangh ki haddi) manav sharir ki sabse lambi aur mazboot haddi hai.",
    },
]


# ==============================
# Font Helpers
# ==============================
def find_font(bold: bool = False) -> str:
    candidates = (
        [
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            return path
    return ""


def load_font(size: int, bold: bool = False):
    path = find_font(bold=bold)
    if path:
        return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    lines = []
    current = ""
    for w in words:
        test = f"{current} {w}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = w
    if current:
        lines.append(current)
    return lines or [text]


# ==============================
# Step 1: Generate Daily GK Quiz via Gemini Free API
# ==============================
def _fetch_question_batch(batch_size: int, theme: str, avoid_questions: list[str]) -> list[dict]:
    avoid_sample = "; ".join(avoid_questions[-40:]) if avoid_questions else "None"
    prompt = f"""Generate {batch_size} unique, engaging, exam-relevant Indian GK multiple-choice quiz questions in Hinglish (Hindi written clearly in English/Latin alphabet so it displays cleanly on all screens and sounds natural in Indian TTS).
Today's Date: {DATE_STR}
Batch Focus Theme: {theme}
Do NOT repeat any of these already-generated questions: {avoid_sample}

Strict rules:
- Return ONLY a valid JSON array of objects, with no markdown fences and no extra text.
- Each object must have exact keys:
  - "question": string (concise, max 110 characters)
  - "options": array of exactly 4 short strings (each max 35 characters)
  - "answer_index": integer 0, 1, 2, or 3
  - "explanation": string (1 short sentence in Hinglish, max 90 characters)
- Fact-check carefully so every answer is 100% accurate.
- Every question in this batch must cover a completely different fact/topic.
"""

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.9,
            "responseMimeType": "application/json",
        },
    }

    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(3):
            try:
                print(f"[INFO] Requesting {batch_size} GK questions ({theme[:28]}...) from {model} (attempt {attempt + 1})...")
                resp = requests.post(
                    url,
                    headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                    json=payload,
                    timeout=60,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                    raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.S)
                    questions = json.loads(raw_text)
                    valid = []
                    for q in questions:
                        if (
                            isinstance(q, dict)
                            and isinstance(q.get("question"), str)
                            and isinstance(q.get("options"), list)
                            and len(q["options"]) == 4
                            and isinstance(q.get("answer_index"), int)
                            and 0 <= q["answer_index"] <= 3
                        ):
                            q.setdefault("explanation", "")
                            valid.append(q)
                    if len(valid) >= 5:
                        return valid
                else:
                    print(f"[WARN] {model} HTTP {resp.status_code}: {resp.text[:160]}")
            except Exception as e:
                print(f"[WARN] {model} error: {e}")
            time.sleep(2 * (attempt + 1))
    return []


def generate_daily_questions(count: int) -> list[dict]:
    if not GEMINI_API_KEY:
        print("[WARN] GEMINI_API_KEY missing. Using fallback GK questions.")
        return FALLBACK_QUESTIONS[:count]

    collected: list[dict] = []
    seen_norm: set[str] = set()
    batch_size = 25
    max_batches = math.ceil(count / batch_size) + 2

    for b in range(max_batches):
        if len(collected) >= count:
            break
        remaining = count - len(collected)
        req_n = min(batch_size, max(10, remaining))
        theme = DAILY_THEMES[(DAY_OF_YEAR + b) % len(DAILY_THEMES)]
        batch = _fetch_question_batch(req_n, theme, [q["question"] for q in collected])
        added = 0
        for q in batch:
            norm = re.sub(r"[^a-z0-9]+", "", q["question"].lower())[:60]
            if norm and norm not in seen_norm:
                seen_norm.add(norm)
                collected.append(q)
                added += 1
                if len(collected) >= count:
                    break
        print(f"[OK] Batch {b + 1}: +{added} unique questions (total {len(collected)}/{count}).")
        if b < max_batches - 1 and len(collected) < count:
            time.sleep(1.5)

    if len(collected) >= 5:
        print(f"[OK] Total verified unique daily GK questions ready: {len(collected)}")
        return collected[:count]

    print("[WARN] Gemini generation failed. Falling back to built-in GK questions.")
    return FALLBACK_QUESTIONS[:count]


# ==============================
# Step 2: Audio Helpers (Edge-TTS + Procedural Tick/Chime WAV)
# ==============================
FALLBACK_VOICES = ["hi-IN-SwaraNeural", "en-IN-PrabhatNeural", TTS_VOICE]
_PREFERRED_VOICE_IDX = 0
_VOICE_LOCK = threading.Lock()
# Allow 3 concurrent TTS requests instead of strictly 1 at a time
_TTS_SEM = threading.Semaphore(3)


async def _tts_async(text: str, out_mp3: Path, voice: str):
    communicate = edge_tts.Communicate(text, voice=voice, rate="+6%")
    await communicate.save(str(out_mp3))


def _google_tts_fallback(text: str, out_mp3: Path) -> bool:
    """Free Google TTS HTTP fallback when Microsoft Edge-TTS rate-limits datacenter IPs."""
    try:
        words = text.split()
        chunks, cur = [], ""
        for w in words:
            if len(cur) + len(w) + 1 <= 175:
                cur = f"{cur} {w}".strip()
            else:
                if cur:
                    chunks.append(cur)
                cur = w
        if cur:
            chunks.append(cur)

        audio_bytes = bytearray()
        for chunk in chunks:
            r = requests.get(
                "https://translate.google.com/translate_tts",
                params={"ie": "UTF-8", "client": "tw-ob", "tl": "hi", "q": chunk},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=15,
            )
            if r.status_code == 200 and len(r.content) > 200:
                audio_bytes.extend(r.content)
            else:
                return False
        if len(audio_bytes) > 500:
            out_mp3.write_bytes(bytes(audio_bytes))
            return True
    except Exception as e:
        print(f"[WARN] Google TTS fallback error: {e}")
    return False


def make_tts(text: str, out_mp3: Path):
    with _TTS_SEM:
        _make_tts_unlocked(text, out_mp3)


def _make_tts_unlocked(text: str, out_mp3: Path):
    global _PREFERRED_VOICE_IDX
    with _VOICE_LOCK:
        start_idx = _PREFERRED_VOICE_IDX
    order = [(start_idx + i) % len(FALLBACK_VOICES) for i in range(len(FALLBACK_VOICES))]

    for idx in order:
        voice = FALLBACK_VOICES[idx]
        try:
            asyncio.run(_tts_async(text, out_mp3, voice))
            if out_mp3.exists() and out_mp3.stat().st_size > 500:
                with _VOICE_LOCK:
                    _PREFERRED_VOICE_IDX = idx
                return
        except Exception as e:
            print(f"[WARN] Edge-TTS ({voice}) failed: {e}")
            time.sleep(0.4)

    print("[INFO] Switching to Google Hindi TTS fallback for this line...")
    if _google_tts_fallback(text, out_mp3):
        return

    # Last-resort silent audio if both TTS services fail
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-t", "2.0", "-c:a", "libmp3lame", str(out_mp3),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def generate_countdown_wav(out_wav: Path, seconds: int = COUNTDOWN_SECONDS):
    sample_rate = 44100
    total_samples = int(sample_rate * seconds)
    samples = [0.0] * total_samples

    # Crisp tick every 1 second
    for s in range(seconds):
        start = int(s * sample_rate)
        tick_len = int(0.08 * sample_rate)
        freq = 880.0 if s < seconds - 1 else 1174.66
        for i in range(tick_len):
            if start + i < total_samples:
                env = math.exp(-i / (0.02 * sample_rate))
                samples[start + i] += 0.35 * env * math.sin(2.0 * math.pi * freq * i / sample_rate)

    with wave.open(str(out_wav), "w") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        raw = bytearray()
        for val in samples:
            clamped = max(-0.95, min(0.95, val))
            packed = struct.pack("<h", int(clamped * 32767))
            raw.extend(packed)
            raw.extend(packed)
        wf.writeframes(bytes(raw))


def generate_ding_wav(out_wav: Path):
    sample_rate = 44100
    dur = 0.45
    n = int(sample_rate * dur)
    with wave.open(str(out_wav), "w") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        raw = bytearray()
        for i in range(n):
            t = i / sample_rate
            env = math.exp(-t * 8.0)
            val = 0.35 * env * (
                math.sin(2.0 * math.pi * 1046.5 * t) + 0.5 * math.sin(2.0 * math.pi * 1567.98 * t)
            )
            clamped = max(-0.95, min(0.95, val))
            packed = struct.pack("<h", int(clamped * 32767))
            raw.extend(packed)
            raw.extend(packed)
        wf.writeframes(bytes(raw))


def probe_duration(path: Path) -> float:
    res = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(res.stdout.strip())


# ==============================
# Step 3: Render 9:16 Vertical Quiz Frames (Safe-Zone Aware for Shorts Live Chat)
# ==============================
def draw_gradient_bg(w: int, h: int) -> Image.Image:
    img = Image.new("RGB", (w, h))
    draw = ImageDraw.Draw(img)
    top = (11, 16, 38)
    bot = (24, 34, 74)
    for y in range(h):
        r = int(top[0] + (bot[0] - top[0]) * (y / h))
        g = int(top[1] + (bot[1] - top[1]) * (y / h))
        b = int(top[2] + (bot[2] - top[2]) * (y / h))
        draw.line([(0, y), (w, y)], fill=(r, g, b))
    return img


def render_quiz_slide(
    q_idx: int,
    total_q: int,
    q_data: dict,
    out_png: Path,
    countdown_val: int | None = None,
    reveal: bool = False,
):
    img = draw_gradient_bg(WIDTH, HEIGHT)
    draw = ImageDraw.Draw(img)

    font_badge = load_font(22, bold=True)
    font_counter = load_font(24, bold=True)
    font_q = load_font(34, bold=True)
    font_opt = load_font(28, bold=True)
    font_timer = load_font(32, bold=True)
    font_exp = load_font(23, bold=False)
    font_cta = load_font(22, bold=True)

    # Top LIVE badge + Date
    draw.rounded_rectangle([(36, 48), (440, 96)], radius=24, fill=(220, 38, 38))
    draw.text((58, 59), f"LIVE GK QUIZ  |  {DATE_STR}", font=font_badge, fill=(255, 255, 255))

    # Question counter pill
    draw.rounded_rectangle([(520, 48), (684, 96)], radius=24, fill=(30, 41, 82), outline=(99, 102, 241), width=2)
    draw.text((552, 58), f"Q {q_idx:02d} / {total_q:02d}", font=font_counter, fill=(199, 210, 254))

    # Question Card (kept in upper 68% so YouTube Shorts Live chat at bottom never overlaps options)
    q_box = [(36, 128), (WIDTH - 36, 365)]
    draw.rounded_rectangle(q_box, radius=24, fill=(21, 29, 64), outline=(59, 130, 246), width=3)

    q_lines = wrap_text(draw, q_data["question"], font_q, WIDTH - 128)
    line_h = 44
    total_h = len(q_lines) * line_h
    start_y = 128 + max(24, (237 - total_h) // 2)
    for idx, line in enumerate(q_lines[:5]):
        bbox = draw.textbbox((0, 0), line, font=font_q)
        tw = bbox[2] - bbox[0]
        draw.text(((WIDTH - tw) // 2, start_y + idx * line_h), line, font=font_q, fill=(248, 250, 252))

    # 4 Option Cards
    labels = ["A", "B", "C", "D"]
    opt_y = 395
    opt_h = 78
    opt_gap = 18
    ans_idx = q_data["answer_index"]

    for i, opt_text in enumerate(q_data["options"]):
        y1 = opt_y + i * (opt_h + opt_gap)
        y2 = y1 + opt_h
        is_correct = reveal and (i == ans_idx)

        if is_correct:
            fill_c = (16, 185, 129)
            outline_c = (167, 243, 208)
            badge_bg = (6, 95, 70)
            text_c = (255, 255, 255)
        else:
            fill_c = (26, 36, 76)
            outline_c = (71, 85, 130)
            badge_bg = (59, 130, 246)
            text_c = (241, 245, 249)

        draw.rounded_rectangle([(36, y1), (WIDTH - 36, y2)], radius=18, fill=fill_c, outline=outline_c, width=2)
        draw.rounded_rectangle([(52, y1 + 14), (104, y2 - 14)], radius=12, fill=badge_bg)
        draw.text((68, y1 + 21), labels[i], font=font_opt, fill=(255, 255, 255))

        clean_opt = opt_text[:38]
        draw.text((124, y1 + 22), clean_opt, font=font_opt, fill=text_c)

    # Status / Timer / Explanation Area (y: 785 to 930 — still safely above bottom live chat zone)
    if countdown_val is not None:
        bar_x1, bar_x2 = 36, WIDTH - 36
        bar_y1, bar_y2 = 795, 825
        draw.rounded_rectangle([(bar_x1, bar_y1), (bar_x2, bar_y2)], radius=15, fill=(30, 41, 82))
        frac = max(0.0, min(1.0, countdown_val / float(COUNTDOWN_SECONDS)))
        fill_w = int((bar_x2 - bar_x1) * frac)
        if fill_w > 12:
            bar_color = (250, 204, 21) if countdown_val > 2 else (239, 68, 68)
            draw.rounded_rectangle([(bar_x1, bar_y1), (bar_x1 + fill_w, bar_y2)], radius=15, fill=bar_color)

        timer_txt = f"COMMENT YOUR ANSWER: {countdown_val}s"
        bbox = draw.textbbox((0, 0), timer_txt, font=font_timer)
        tw = bbox[2] - bbox[0]
        draw.text(((WIDTH - tw) // 2, 845), timer_txt, font=font_timer, fill=(253, 224, 71))

    elif reveal:
        ans_label = labels[ans_idx]
        ans_banner = f"CORRECT ANSWER: {ans_label}"
        draw.rounded_rectangle([(36, 785), (WIDTH - 36, 915)], radius=18, fill=(6, 78, 59), outline=(52, 211, 153), width=2)
        bbox = draw.textbbox((0, 0), ans_banner, font=font_timer)
        tw = bbox[2] - bbox[0]
        draw.text(((WIDTH - tw) // 2, 798), ans_banner, font=font_timer, fill=(167, 243, 208))

        exp = q_data.get("explanation", "")
        if exp:
            exp_lines = wrap_text(draw, exp, font_exp, WIDTH - 110)
            for idx, line in enumerate(exp_lines[:2]):
                eb = draw.textbbox((0, 0), line, font=font_exp)
                ew = eb[2] - eb[0]
                draw.text(((WIDTH - ew) // 2, 845 + idx * 30), line, font=font_exp, fill=(236, 253, 245))
    else:
        cta_txt = "Type A, B, C or D in Live Chat!"
        bbox = draw.textbbox((0, 0), cta_txt, font=font_cta)
        tw = bbox[2] - bbox[0]
        draw.text(((WIDTH - tw) // 2, 820), cta_txt, font=font_cta, fill=(148, 163, 184))

    img.save(str(out_png))


def render_thumbnail(out_jpg: Path):
    img = draw_gradient_bg(1280, 720)
    draw = ImageDraw.Draw(img)
    f_big = load_font(86, bold=True)
    f_sub = load_font(44, bold=True)
    f_badge = load_font(36, bold=True)

    draw.rounded_rectangle([(60, 60), (430, 130)], radius=35, fill=(220, 38, 38))
    draw.text((95, 74), "LIVE GK QUIZ", font=f_badge, fill=(255, 255, 255))

    draw.text((60, 210), "DAILY GK / GS", font=f_big, fill=(250, 204, 21))
    draw.text((60, 320), "LIVE TEST SERIES", font=f_big, fill=(255, 255, 255))
    draw.text((60, 460), f"{DATE_STR}  |  SSC • UPSC • RAILWAY", font=f_sub, fill=(147, 197, 253))
    draw.text((60, 560), "Answer in Live Chat (A / B / C / D)", font=f_sub, fill=(167, 243, 208))

    img.save(str(out_jpg), quality=92)


# ==============================
# Step 4: Build Master Episode MP4 (YouTube Live RTMP Specs)
# ==============================
def build_question_clip(idx: int, total: int, q_data: dict, work_dir: Path, tick_wav: Path, ding_wav: Path) -> Path:
    prefix = f"q_{idx:03d}"
    q_png = work_dir / f"{prefix}_ask.png"
    rev_png = work_dir / f"{prefix}_reveal.png"

    render_quiz_slide(idx, total, q_data, q_png, countdown_val=None, reveal=False)
    render_quiz_slide(idx, total, q_data, rev_png, countdown_val=None, reveal=True)

    labels = ["A", "B", "C", "D"]
    ask_script = (
        f"Sawal number {idx}. {q_data['question']} "
        f"Option A: {q_data['options'][0]}. "
        f"Option B: {q_data['options'][1]}. "
        f"Option C: {q_data['options'][2]}. "
        f"Option D: {q_data['options'][3]}."
    )
    ans_label = labels[q_data["answer_index"]]
    ans_text = q_data["options"][q_data["answer_index"]]
    exp_text = q_data.get("explanation", "")
    reveal_script = f"Sahi jawab hai Option {ans_label}, {ans_text}. {exp_text}"

    ask_mp3 = work_dir / f"{prefix}_ask.mp3"
    rev_mp3 = work_dir / f"{prefix}_rev.mp3"
    make_tts(ask_script, ask_mp3)
    make_tts(reveal_script, rev_mp3)

    ask_dur = max(3.0, probe_duration(ask_mp3) + 0.4)
    rev_dur = max(float(REVEAL_SECONDS), probe_duration(rev_mp3) + 0.8)

    # 1) Ask segment
    ask_mp4 = work_dir / f"{prefix}_1_ask.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loop", "1", "-i", str(q_png), "-i", str(ask_mp3),
            "-t", f"{ask_dur:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-g", str(FPS * 2), "-b:v", "2500k", "-maxrate", "2500k", "-bufsize", "5000k",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            "-shortest", str(ask_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # 2) Countdown 5..1 segment
    cd_list = work_dir / f"{prefix}_cd.txt"
    with open(cd_list, "w", encoding="utf-8") as f:
        for sec in range(COUNTDOWN_SECONDS, 0, -1):
            cd_png = work_dir / f"{prefix}_cd_{sec}.png"
            render_quiz_slide(idx, total, q_data, cd_png, countdown_val=sec, reveal=False)
            f.write(f"file '{cd_png.resolve()}'\n")
            f.write("duration 1.0\n")
        # Repeat last frame for concat demuxer
        last_png = work_dir / f"{prefix}_cd_1.png"
        f.write(f"file '{last_png.resolve()}'\n")

    cd_mp4 = work_dir / f"{prefix}_2_cd.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(cd_list), "-i", str(tick_wav),
            "-t", str(COUNTDOWN_SECONDS),
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-g", str(FPS * 2), "-b:v", "2500k", "-maxrate", "2500k", "-bufsize", "5000k",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            str(cd_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # 3) Reveal segment (ding + voiceover mixed)
    rev_audio = work_dir / f"{prefix}_rev_mix.aac"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(ding_wav), "-i", str(rev_mp3),
            "-filter_complex", "[1:a]adelay=350|350[v];[0:a][v]amix=inputs=2:duration=longest:normalize=0[a]",
            "-map", "[a]", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            str(rev_audio),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    rev_mp4 = work_dir / f"{prefix}_3_rev.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loop", "1", "-i", str(rev_png), "-i", str(rev_audio),
            "-t", f"{rev_dur:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-g", str(FPS * 2), "-b:v", "2500k", "-maxrate", "2500k", "-bufsize", "5000k",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            str(rev_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Merge 3 sub-clips into 1 question clip
    q_concat = work_dir / f"{prefix}_concat.txt"
    with open(q_concat, "w", encoding="utf-8") as f:
        for p in [ask_mp4, cd_mp4, rev_mp4]:
            f.write(f"file '{p.resolve()}'\n")

    final_q_mp4 = work_dir / f"{prefix}_full.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(q_concat),
            "-c", "copy", str(final_q_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    # Cleanup intermediate files for this question to keep disk usage small for 100-250+ questions
    for tmp in work_dir.glob(f"{prefix}_*"):
        if tmp != final_q_mp4:
            try:
                tmp.unlink()
            except Exception:
                pass
    return final_q_mp4


def build_daily_episode(questions: list[dict]) -> tuple[Path, Path]:
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    tick_wav = BUILD_DIR / "tick.wav"
    ding_wav = BUILD_DIR / "ding.wav"
    generate_countdown_wav(tick_wav, COUNTDOWN_SECONDS)
    generate_ding_wav(ding_wav)

    thumb_jpg = BUILD_DIR / "thumbnail.jpg"
    render_thumbnail(thumb_jpg)

    total = len(questions)
    clip_map: dict[int, Path] = {}
    workers = min(4, max(1, os.cpu_count() or 2))
    print(f"[RENDER] Building {total} unique GK questions using {workers} parallel workers...")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_to_idx = {
            pool.submit(build_question_clip, idx, total, q_data, BUILD_DIR, tick_wav, ding_wav): idx
            for idx, q_data in enumerate(questions, start=1)
        }
        done_count = 0
        for fut in as_completed(future_to_idx):
            idx = future_to_idx[fut]
            clip_map[idx] = fut.result()
            done_count += 1
            if done_count % 10 == 0 or done_count == total:
                print(f"[RENDER] Completed {done_count}/{total} questions...")
    clip_paths = [clip_map[i] for i in range(1, total + 1)]

    master_list = BUILD_DIR / "episode_concat.txt"
    with open(master_list, "w", encoding="utf-8") as f:
        for p in clip_paths:
            f.write(f"file '{p.resolve()}'\n")

    episode_mp4 = BUILD_DIR / "daily_gk_episode.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(master_list),
            "-c", "copy", "-movflags", "+faststart", str(episode_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ep_dur = probe_duration(episode_mp4)
    print(f"[OK] Master daily episode ready: {episode_mp4} ({ep_dur / 60:.1f} min, {total} questions)")
    return episode_mp4, thumb_jpg


# ==============================
# Step 5: YouTube Live Broadcast API + 2-Hour RTMP Stream
# ==============================
def get_youtube_service():
    if not (YT_CLIENT_ID and YT_CLIENT_SECRET and YT_REFRESH_TOKEN):
        raise RuntimeError("Missing YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN in environment!")

    creds = Credentials(
        token=None,
        refresh_token=YT_REFRESH_TOKEN,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=YT_CLIENT_ID,
        client_secret=YT_CLIENT_SECRET,
        scopes=["https://www.googleapis.com/auth/youtube"],
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def create_and_bind_live_broadcast(youtube, thumb_jpg: Path) -> tuple[str, str]:
    now_utc = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    title = f"LIVE GK Quiz Test | {DATE_STR} | SSC UPSC Railway GK #shorts #gk"[:100]
    description = (
        f"Daily Live GK / GS Quiz ({DATE_STR})\n"
        f"Today's Topic: {TODAY_THEME}\n\n"
        "Comment your answers (A, B, C, D) in the Live Chat!\n"
        "#shorts #gklive #dailygk #quiz #ssc #upsc #railway"
    )

    broadcast = youtube.liveBroadcasts().insert(
        part="snippet,status,contentDetails",
        body={
            "snippet": {
                "title": title,
                "description": description,
                "scheduledStartTime": now_utc,
            },
            "status": {
                "privacyStatus": PRIVACY_STATUS,
                "selfDeclaredMadeForKids": False,
            },
            "contentDetails": {
                "enableAutoStart": True,
                "enableAutoStop": True,
                "latencyPreference": "normal",
            },
        },
    ).execute()
    broadcast_id = broadcast["id"]

    # Variable resolution/framerate is required for 9:16 Vertical Shorts Live
    stream = youtube.liveStreams().insert(
        part="snippet,cdn",
        body={
            "snippet": {"title": f"GK Shorts Stream {DATE_STR}"},
            "cdn": {
                "frameRate": "variable",
                "ingestionType": "rtmp",
                "resolution": "variable",
            },
        },
    ).execute()
    stream_id = stream["id"]
    ingestion = stream["cdn"]["ingestionInfo"]
    rtmp_url = f"{ingestion['ingestionAddress']}/{ingestion['streamName']}"

    youtube.liveBroadcasts().bind(
        part="id,contentDetails",
        id=broadcast_id,
        streamId=stream_id,
    ).execute()

    try:
        youtube.thumbnails().set(
            videoId=broadcast_id,
            media_body=MediaFileUpload(str(thumb_jpg), mimetype="image/jpeg"),
        ).execute()
        print("[OK] Uploaded custom daily thumbnail.")
    except Exception as e:
        print(f"[WARN] Thumbnail upload skipped: {e}")

    print(f"[OK] YouTube Live Broadcast created: https://youtube.com/live/{broadcast_id}")
    return broadcast_id, rtmp_url


def stream_rtmp_for_duration(episode_mp4: Path, rtmp_url: str, duration_seconds: int):
    start_time = time.time()
    end_time = start_time + duration_seconds
    attempt = 0

    while time.time() < end_time - 15:
        attempt += 1
        remaining = int(end_time - time.time())
        print(f"[LIVE] Starting RTMP push (attempt {attempt}, remaining {remaining // 60}m {remaining % 60}s)...")
        cmd = [
            "ffmpeg",
            "-re",
            "-stream_loop", "-1",
            "-i", str(episode_mp4),
            "-t", str(remaining),
            "-c", "copy",
            "-f", "flv",
            rtmp_url,
        ]
        proc = subprocess.run(cmd)
        if proc.returncode == 0 or time.time() >= end_time - 15:
            print("[LIVE] Scheduled live duration completed cleanly.")
            break
        print(f"[WARN] FFmpeg exited early (code {proc.returncode}). Reconnecting in 5s...")
        time.sleep(5)


def complete_broadcast(youtube, broadcast_id: str):
    try:
        youtube.liveBroadcasts().transition(
            broadcastStatus="complete",
            id=broadcast_id,
            part="status",
        ).execute()
        print(f"[OK] Broadcast {broadcast_id} transitioned to COMPLETE.")
    except Exception as e:
        print(f"[INFO] Auto-stop / transition note: {e}")


def main():
    print(f"=== Daily GK Vertical Shorts Live ({DATE_STR}) ===")
    print(f"Theme: {TODAY_THEME} | Questions: {NUM_QUESTIONS} | Duration: {DURATION_MINUTES} min | DryRun: {DRY_RUN}")

    questions = generate_daily_questions(NUM_QUESTIONS)
    episode_mp4, thumb_jpg = build_daily_episode(questions)

    if DRY_RUN:
        print("[DRY RUN] Video & thumbnail built successfully. Skipping YouTube Live push.")
        return

    youtube = get_youtube_service()
    broadcast_id, rtmp_url = create_and_bind_live_broadcast(youtube, thumb_jpg)
    try:
        stream_rtmp_for_duration(episode_mp4, rtmp_url, DURATION_MINUTES * 60)
    finally:
        complete_broadcast(youtube, broadcast_id)


if __name__ == "__main__":
    import traceback
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    try:
        main()
    except Exception as exc:
        print("\n[FATAL ERROR]", exc, flush=True)
        traceback.print_exc(file=sys.stdout)
        sys.stdout.flush()
        sys.exit(1)
