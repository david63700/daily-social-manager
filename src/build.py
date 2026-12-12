
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFont
from llama_cpp import Llama

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
PUBLIC = ROOT / "public"
MEDIA = PUBLIC / "media"

MODEL_REPO = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
MODEL_FILE = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
TIMEZONE = ZoneInfo("Asia/Kolkata")


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def find_font(patterns: list[str], fallback: str) -> str:
    roots = [
        Path("/usr/share/fonts/truetype"),
        Path("/usr/share/fonts/opentype"),
    ]

    for root in roots:
        if root.exists():
            for pattern in patterns:
                found = list(root.rglob(pattern))
                if found:
                    return str(found[0])

    return fallback


LATIN_FONT = find_font(
    ["DejaVuSans.ttf"],
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
LATIN_BOLD = find_font(
    ["DejaVuSans-Bold.ttf"],
    LATIN_FONT,
)
DEV_FONT = find_font(
    ["NotoSansDevanagari-Regular.ttf", "NotoSansDevanagariUI-Regular.ttf"],
    LATIN_FONT,
)


def today_india() -> str:
    return datetime.now(TIMEZONE).date().isoformat()


def pick_topic(topics: list[dict], slot: int = 1):
    if slot not in (1, 2):
        raise ValueError("SLOT must be 1 or 2")

    if not topics:
        raise ValueError("Topic bank is empty.")

    today = datetime.now(TIMEZONE).date()
    start = datetime(2026, 12, 11).date()

    index = ((today - start).days * 2 + slot - 1) % len(topics)

    return index, topics[index], today.isoformat()


def generate_script(topic: dict, config: dict, today: str) -> dict:
    llm = Llama.from_pretrained(
        repo_id=MODEL_REPO,
        filename=MODEL_FILE,
        n_ctx=2048,
        n_threads=min(4, os.cpu_count() or 2),
        verbose=False,
    )

    system = (
        "You write accurate short Hindi-English educational explainers. "
        "Return only valid JSON. Use only supplied facts. "
        "Do not invent dates, statistics or claims. "
        "Write natural Hindi in Devanagari. "
        "Create exactly four short slides for a vertical video."
    )

    user = {
        "date": today,
        "topic": topic["topic"],
        "verified_meaning": topic["meaning"],
        "exact_example": topic["example"],
        "required_json_shape": {
            "title": "Short title",
            "caption": "Short Hindi-English description",
            "hashtags": [
                "EnglishLearning",
                "LearnEnglish",
                "HindiToEnglish",
            ],
            "slides": [
                {
                    "headline": "Topic",
                    "body_hi": "Hindi explanation",
                    "voice_hi": "Spoken Hindi",
                },
                {
                    "headline": "MEANING",
                    "body_hi": "Meaning",
                    "voice_hi": "Spoken explanation",
                },
                {
                    "headline": "EXAMPLE",
                    "body_hi": "Exact English example",
                    "voice_hi": "Hindi narration with exact example",
                },
                {
                    "headline": "PRACTISE",
                    "body_hi": "Practice prompt",
                    "voice_hi": "Short closing",
                },
            ],
        },
    }

    response = llm.create_chat_completion(
        messages=[
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": json.dumps(user, ensure_ascii=False),
            },
        ],
        temperature=0.4,
        max_tokens=900,
    )

    raw = response["choices"][0]["message"]["content"].strip()
    match = re.search(r"\{.*\}", raw, flags=re.S)

    if not match:
        raise RuntimeError("The AI did not return valid JSON.")

    data = json.loads(match.group(0))
    slides = data.get("slides")

    if not isinstance(slides, list) or len(slides) != 4:
        raise RuntimeError("Exactly four slides are required.")

    for slide in slides:
        for key in ("headline", "body_hi", "voice_hi"):
            if not isinstance(slide.get(key), str) or not slide[key].strip():
                raise RuntimeError(f"Missing slide field: {key}")

    slides[2]["body_hi"] = topic["example"]

    data["title"] = str(data.get("title", topic["topic"]))[:90]
    data["caption"] = str(data.get("caption", "आज का छोटा English lesson."))

    tags = data.get("hashtags", [])
    if not isinstance(tags, list):
        tags = []

    clean_tags = [
        re.sub(r"[^A-Za-z0-9_]", "", str(tag).lstrip("#"))
        for tag in tags[:5]
    ]

    clean_tags = [tag for tag in clean_tags if tag]

    data["hashtags"] = clean_tags
    data["caption"] += "\n\n" + " ".join(
        "#" + tag for tag in clean_tags
    )

    data["topic"] = topic["topic"]
    data["date"] = today
    data["voice_script"] = "\n".join(
        slide["voice_hi"] for slide in slides
    )

    return data


def wrap_by_width(draw, text, font, max_width):
    words = text.split()

    if not words:
        return [""]

    lines = []
    current = words[0]

    for word in words[1:]:
        candidate = current + " " + word

        if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word

    lines.append(current)

    return lines


def draw_centered_block(draw, text, y, font, fill, width=820, line_gap=20):
    lines = wrap_by_width(draw, text, font, width)

    heights = [
        draw.textbbox((0, 0), line, font=font)[3]
        - draw.textbbox((0, 0), line, font=font)[1]
        for line in lines
    ]

    total_height = sum(heights) + line_gap * max(0, len(lines) - 1)
    current_y = y - total_height // 2

    for line, height in zip(lines, heights):
        box = draw.textbbox((0, 0), line, font=font)
        x = (1080 - (box[2] - box[0])) // 2

        draw.text(
            (x, current_y - box[1]),
            line,
            font=font,
            fill=fill,
        )

        current_y += height + line_gap


def make_slide(slide, index, count, config, out_path):
    width = int(config["video_width"])
    height = int(config["video_height"])

    img = Image.new("RGB", (width, height), (12, 17, 30))
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle(
        (64, 80, width - 64, height - 80),
        radius=42,
        outline=(65, 83, 115),
        width=3,
    )

    draw.rounded_rectangle(
        (88, 112, width - 88, 132),
        radius=10,
        fill=(45, 58, 84),
    )

    draw.rounded_rectangle(
        (
            88,
            112,
            88 + int((width - 176) * (index + 1) / count),
            132,
        ),
        radius=10,
        fill=(75, 190, 170),
    )

    brand = config.get("slide_brand_line", "LEARN SOMETHING DAILY")

    draw.text(
        (width // 2, 205),
        brand,
        font=ImageFont.truetype(LATIN_BOLD, 25),
        fill=(130, 204, 196),
        anchor="mm",
    )

    headline = str(slide["headline"])
    body = str(slide["body_hi"])

    headline_font = ImageFont.truetype(LATIN_BOLD, 60)

    body_font_path = (
        DEV_FONT
        if any("\u0900" <= ch <= "\u097f" for ch in body)
        else LATIN_FONT
    )

    body_font = ImageFont.truetype(body_font_path, 50)

    draw.rounded_rectangle(
        (125, 360, width - 125, 580),
        radius=34,
        fill=(27, 40, 64),
        outline=(74, 98, 133),
        width=2,
    )

    draw_centered_block(
        draw,
        headline,
        470,
        headline_font,
        (245, 247, 250),
    )

    draw.rounded_rectangle(
        (125, 660, width - 125, 1370),
        radius=34,
        fill=(19, 29, 48),
        outline=(54, 77, 109),
        width=2,
    )

    draw_centered_block(
        draw,
        body,
        1015,
        body_font,
        (230, 237, 246),
    )

    small_font = ImageFont.truetype(LATIN_FONT, 26)

    draw.text(
        (width // 2, 1510),
        f"{index + 1:02d} / {count:02d}",
        font=small_font,
        fill=(145, 163, 190),
        anchor="mm",
    )

    draw.text(
        (width // 2, 1645),
        "PRACTISE • REPEAT • IMPROVE",
        font=small_font,
        fill=(100, 190, 176),
        anchor="mm",
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=94)


def run_piper(text, out_wav, voice_model, voice_dir):
    model_path = voice_dir / f"{voice_model}.onnx"

    if not model_path.exists():
        raise FileNotFoundError(
            f"Piper voice model not found: {model_path}"
        )

    subprocess.run(
        [
            sys.executable,
            "-m",
            "piper",
            "-m",
            str(model_path),
            "-f",
            str(out_wav),
        ],
        input=text,
        text=True,
        check=True,
        cwd=ROOT,
    )


def ffprobe_seconds(file):
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(file),
        ],
        text=True,
    ).strip()

    return max(1.0, float(raw))


def make_segment(image, audio, video, config):
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-loop",
            "1",
            "-i",
            str(image),
            "-i",
            str(audio),
            "-vf",
            (
                f"scale={config['video_width']}:"
                f"{config['video_height']},"
                f"fps={config['fps']}"
            ),
            "-c:v",
            "libx264",
            "-preset",
            config.get("video_preset", "veryfast"),
            "-crf",
            str(config.get("video_crf", 23)),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(video),
        ],
        check=True,
    )


def pull_recent_media(base_url, today, keep_days):
    if not base_url:
        print("PAGES_BASE_URL not configured; archive retrieval skipped.")
        return

    MEDIA.mkdir(parents=True, exist_ok=True)
    today_date = datetime.fromisoformat(today).date()

    for age in range(keep_days):
        day = (today_date - timedelta(days=age)).isoformat()

        for slot in (1, 2):
            for prefix, suffix in (
                ("video", ".mp4"),
                ("cover", ".jpg"),
            ):
                name = f"{prefix}-{day}-slot{slot}{suffix}"
                destination = MEDIA / name
                url = f"{base_url.rstrip('/')}/media/{name}"

                try:
                    response = requests.get(url, timeout=45)

                    if (
                        response.status_code == 200
                        and len(response.content) > 1000
                    ):
                        destination.write_bytes(response.content)

                except requests.RequestException as exc:
                    print(f"Archive retrieval failed for {name}: {exc}")


def main():
    config = load_json(ROOT / "config.json")
    topics = load_json(ROOT / "topics" / "english_lessons.json")

    if not topics:
        raise RuntimeError("Topic bank is empty.")

    slot = int(os.environ.get("SLOT", "1"))

    if slot not in (1, 2):
        raise ValueError("SLOT must be 1 or 2.")

    index, topic, today = pick_topic(topics, slot)

    OUT.mkdir(parents=True, exist_ok=True)

    base_url = os.environ.get("PAGES_BASE_URL", "").strip()
    keep_days = int(config.get("keep_media_days", 14))

    pull_recent_media(base_url, today, keep_days)

    existing_video = MEDIA / f"video-{today}-slot{slot}.mp4"

    if existing_video.exists() and existing_video.stat().st_size > 1000:
        raise RuntimeError(
            f"Duplicate prevention: a video already exists for {today}, slot {slot}."
        )

    existing_post = OUT / f"post-{slot}.json"

    if existing_post.exists():
        try:
            previous = json.loads(
                existing_post.read_text(encoding="utf-8")
            )

            if previous.get("date") == today:
                raise RuntimeError(
                    f"A post was already built for {today}, slot {slot}."
                )

        except json.JSONDecodeError:
            print("Previous post metadata is invalid; rebuilding.")

    data = generate_script(topic, config, today)

    if sum(len(s["voice_hi"]) for s in data["slides"]) > 1000:
        raise RuntimeError("Generated narration is too long.")

    work = ROOT / "work"
    work.mkdir(exist_ok=True)

    voice_dir = ROOT / "models" / "voices"
    voice_model = config["voice_model"]

    for i, slide in enumerate(data["slides"], start=1):
        image = work / f"slide-{i:02d}.jpg"
        audio = work / f"audio-{i:02d}.wav"
        segment = work / f"segment-{i:02d}.mp4"

        make_slide(
            slide,
            i - 1,
            len(data["slides"]),
            config,
            image,
        )

        run_piper(
            slide["voice_hi"],
            audio,
            voice_model,
            voice_dir,
        )

        make_segment(image, audio, segment, config)

    concat_file = work / "segments.txt"

    with concat_file.open("w", encoding="utf-8") as f:
        for i in range(1, 5):
            segment = work / f"segment-{i:02d}.mp4"
            f.write(f"file '{segment.as_posix()}'\n")

    video = OUT / f"video-{today}-slot{slot}.mp4"

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-c:v",
            "libx264",
            "-preset",
            config.get("video_preset", "veryfast"),
            "-crf",
            str(config.get("video_crf", 23)),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(video),
        ],
        check=True,
    )

    duration = ffprobe_seconds(video)

    if duration > int(config["max_video_seconds"]):
        raise RuntimeError(f"Video too long: {duration:.1f}s")

    if not video.exists() or video.stat().st_size < 1000:
        raise RuntimeError("Video output is missing or invalid.")

    cover = OUT / f"cover-{today}-slot{slot}.jpg"

    Image.open(work / "slide-01.jpg").save(cover, quality=92)

    data["duration_seconds"] = round(duration, 1)
    data["video_filename"] = video.name
    data["cover_filename"] = cover.name
    data["slot"] = slot

    (OUT / f"post-{slot}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    MEDIA.mkdir(parents=True, exist_ok=True)

    (MEDIA / video.name).write_bytes(video.read_bytes())
    (MEDIA / cover.name).write_bytes(cover.read_bytes())

    media_bytes = sum(
        p.stat().st_size
        for p in MEDIA.glob("*")
        if p.is_file()
    )

    if media_bytes > 750 * 1024 * 1024:
        raise RuntimeError(
            "Media archive exceeds the 750 MiB safety ceiling."
        )

    PUBLIC.mkdir(parents=True, exist_ok=True)

    (PUBLIC / "index.html").write_text(
        "<!doctype html><meta charset='utf-8'>"
        "<title>Daily Social Manager media</title>"
        "<p>Public media files used by scheduled social posts.</p>",
        encoding="utf-8",
    )

    (OUT / "topic_index.txt").write_text(
        f"{index}\n{topic['topic']}\n",
        encoding="utf-8",
    )

    print(
        f"SUCCESS: Built slot {slot}: "
        f"{video.name}, duration {duration:.1f}s"
    )


if __name__ == "__main__":
    main()
    return max(1.0, float(raw))


def make_segment(image, audio, video, config):
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-loop",
            "1",
            "-i",
            str(image),
            "-i",
            str(audio),
            "-vf",
            (
                f"scale={config['video_width']}:"
                f"{config['video_height']},"
                f"fps={config['fps']}"
            ),
            "-c:v",
            "libx264",
            "-preset",
            config.get("video_preset", "veryfast"),
            "-crf",
            str(config.get("video_crf", 23)),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(video),
        ],
        check=True,
    )


def pull_recent_media(base_url, today, keep_days):
    if not base_url:
        print("PAGES_BASE_URL not configured; archive retrieval skipped.")
        return

    MEDIA.mkdir(parents=True, exist_ok=True)
    today_date = datetime.fromisoformat(today).date()

    for age in range(keep_days):
        day = (today_date - timedelta(days=age)).isoformat()

        for slot in (1, 2):
            for prefix, suffix in (
                ("video", ".mp4"),
                ("cover", ".jpg"),
            ):
                name = f"{prefix}-{day}-slot{slot}{suffix}"
                destination = MEDIA / name
                url = f"{base_url.rstrip('/')}/media/{name}"

                try:
                    response = requests.get(url, timeout=45)

                    if (
                        response.status_code == 200
                        and len(response.content) > 1000
                    ):
                        destination.write_bytes(response.content)

                except requests.RequestException as exc:
                    print(f"Archive retrieval failed for {name}: {exc}")


def main():
    config = load_json(ROOT / "config.json")
    topics = load_json(ROOT / "topics" / "english_lessons.json")

    if not topics:
        raise RuntimeError("Topic bank is empty.")

    slot = int(os.environ.get("SLOT", "1"))

    if slot not in (1, 2):
        raise ValueError("SLOT must be 1 or 2.")

    index, topic, today = pick_topic(topics, slot)

    OUT.mkdir(parents=True, exist_ok=True)

    base_url = os.environ.get("PAGES_BASE_URL", "").strip()
    keep_days = int(config.get("keep_media_days", 14))

    pull_recent_media(base_url, today, keep_days)

    existing_video = MEDIA / f"video-{today}-slot{slot}.mp4"

    if existing_video.exists() and existing_video.stat().st_size > 1000:
        raise RuntimeError(
            f"Duplicate prevention: a video already exists for {today}, slot {slot}."
        )

    existing_post = OUT / f"post-{slot}.json"

    if existing_post.exists():
        try:
            previous = json.loads(
                existing_post.read_text(encoding="utf-8")
            )

            if previous.get("date") == today:
                raise RuntimeError(
                    f"A post was already built for {today}, slot {slot}."
                )

        except json.JSONDecodeError:
            print("Previous post metadata is invalid; rebuilding.")

    data = generate_script(topic, config, today)

    if sum(len(s["voice_hi"]) for s in data["slides"]) > 1000:
        raise RuntimeError("Generated narration is too long.")

    work = ROOT / "work"
    work.mkdir(exist_ok=True)

    voice_dir = ROOT / "models" / "voices"
    voice_model = config["voice_model"]

    for i, slide in enumerate(data["slides"], start=1):
        image = work / f"slide-{i:02d}.jpg"
        audio = work / f"audio-{i:02d}.wav"
        segment = work / f"segment-{i:02d}.mp4"

        make_slide(
            slide,
            i - 1,
            len(data["slides"]),
            config,
            image,
        )

        run_piper(
            slide["voice_hi"],
            audio,
            voice_model,
            voice_dir,
        )

        make_segment(image, audio, segment, config)

    concat_file = work / "segments.txt"

    with concat_file.open("w", encoding="utf-8") as f:
        for i in range(1, 5):
            segment = work / f"segment-{i:02d}.mp4"
            f.write(f"file '{segment.as_posix()}'\n")

    video = OUT / f"video-{today}-slot{slot}.mp4"

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-c:v",
            "libx264",
            "-preset",
            config.get("video_preset", "veryfast"),
            "-crf",
            str(config.get("video_crf", 23)),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(video),
        ],
        check=True,
    )

    duration = ffprobe_seconds(video)

    if duration > int(config["max_video_seconds"]):
        raise RuntimeError(f"Video too long: {duration:.1f}s")

    if not video.exists() or video.stat().st_size < 1000:
        raise RuntimeError("Video output is missing or invalid.")

    cover = OUT / f"cover-{today}-slot{slot}.jpg"

    Image.open(work / "slide-01.jpg").save(cover, quality=92)

    data["duration_seconds"] = round(duration, 1)
    data["video_filename"] = video.name
    data["cover_filename"] = cover.name
    data["slot"] = slot

    (OUT / f"post-{slot}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    MEDIA.mkdir(parents=True, exist_ok=True)

    (MEDIA / video.name).write_bytes(video.read_bytes())
    (MEDIA / cover.name).write_bytes(cover.read_bytes())

    media_bytes = sum(
        p.stat().st_size
        for p in MEDIA.glob("*")
        if p.is_file()
    )

    if media_bytes > 750 * 1024 * 1024:
        raise RuntimeError(
            "Media archive exceeds the 750 MiB safety ceiling."
        )

    PUBLIC.mkdir(parents=True, exist_ok=True)

    (PUBLIC / "index.html").write_text(
        "<!doctype html><meta charset='utf-8'>"
        "<title>Daily Social Manager media</title>"
        "<p>Public media files used by scheduled social posts.</p>",
        encoding="utf-8",
    )

    (OUT / "topic_index.txt").write_text(
        f"{index}\n{topic['topic']}\n",
        encoding="utf-8",
    )

    print(
        f"SUCCESS: Built slot {slot}: "
        f"{video.name}, duration {duration:.1f}s"
    )


if __name__ == "__main__":
    main()
or prefix, suffix in (("video", ".mp4"), ("cover", ".jpg")):
                name = f"{prefix}-{day}-slot{slot}{suffix}"
                destination = MEDIA / name
                # The current slot is being built now; retrieve the other slot and prior days.
                if day == today and slot == int(os.environ.get("SLOT", "1")):
                    continue
                url = f"{base_url.rstrip('/')}/media/{name}"
                try:
                    response = requests.get(url, timeout=45)
                    if response.status_code == 200 and len(response.content) > 1000:
                        destination.write_bytes(response.content)
                except requests.RequestException:
                    pass


def main() -> None:
    config = load_json(ROOT / "config.json")
    topics = load_json(ROOT / "topics" / "english_lessons.json")
    if not topics:
        raise RuntimeError("Topic bank is empty.")
    slot = int(os.environ.get("SLOT", "1"))
    index, topic, today = pick_topic(topics, slot)
    OUT.mkdir(parents=True, exist_ok=True)
    existing_post = OUT / f"post-{slot}.json"
    if existing_post.exists():
        try:
            previous = json.loads(existing_post.read_text(encoding="utf-8"))
            if previous.get("date") == today:
                raise RuntimeError(f"A post was already built for {today}; refusing to create a duplicate.")
        except json.JSONDecodeError:
            pass
    data = generate_script(topic, config, today)

    if sum(len(s["voice_hi"]) for s in data["slides"]) > 1000:
        raise RuntimeError("Generated narration is too long; reduce the script.")

    OUT.mkdir(parents=True, exist_ok=True)
    work = ROOT / "work"
    work.mkdir(exist_ok=True)
    voice_dir = ROOT / "models" / "voices"
    voice_model = config["voice_model"]
    for i, slide in enumerate(data["slides"], start=1):
        image = work / f"slide-{i:02d}.jpg"
        audio = work / f"audio-{i:02d}.wav"
        segment = work / f"segment-{i:02d}.mp4"
        make_slide(slide, i-1, len(data["slides"]), config, image)
        run_piper(slide["voice_hi"], audio, voice_model, voice_dir)
        make_segment(image, audio, segment, config)

    concat_file = work / "segments.txt"
    with concat_file.open("w", encoding="utf-8") as f:
        for i in range(1, 5):
            segment = work / f"segment-{i:02d}.mp4"
            f.write(f"file '{segment.as_posix()}'\n")
    date_name = today
    video = OUT / f"video-{date_name}-slot{slot}.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
        "-i", str(concat_file), "-c:v", "libx264", "-preset", config.get("video_preset", "veryfast"),
        "-crf", str(config.get("video_crf", 23)), "-c:a", "aac", "-b:a", "128k",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video)
    ], check=True)
    duration = ffprobe_seconds(video)
    if duration > int(config["max_video_seconds"]):
        raise RuntimeError(f"Video too long: {duration:.1f}s")

    cover = OUT / f"cover-{date_name}-slot{slot}.jpg"
    first_slide = work / "slide-01.jpg"
    Image.open(first_slide).save(cover, quality=92)
    data["duration_seconds"] = round(duration, 1)
    data["video_filename"] = video.name
    data["cover_filename"] = cover.name
    data["slot"] = slot
    (OUT / f"post-{slot}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    base_url = os.environ.get("PAGES_BASE_URL", "").strip()
    keep_days = int(config.get("keep_media_days", 14))
    pull_recent_media(base_url, today, keep_days)
    MEDIA.mkdir(parents=True, exist_ok=True)
    (MEDIA / video.name).write_bytes(video.read_bytes())
    (MEDIA / cover.name).write_bytes(cover.read_bytes())
    # Fail closed before Pages deployment rather than silently exceeding the free site-size ceiling.
    media_bytes = sum(p.stat().st_size for p in MEDIA.glob("*") if p.is_file())
    if media_bytes > 750 * 1024 * 1024:
        raise RuntimeError(f"Rolling media library is {media_bytes / (1024**2):.1f} MiB; refusing to deploy above the 750 MiB safety ceiling.")
    (PUBLIC / "index.html").write_text(
        "<!doctype html><meta charset='utf-8'><title>Daily Social Manager media</title>"
        "<p>Public media files used by the owner's schedul
