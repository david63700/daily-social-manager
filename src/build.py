
from __future__ import annotations

import json
import os
import re
import subprocess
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
WORK = ROOT / "work"

MODEL_REPO = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
MODEL_FILE = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
TIMEZONE = ZoneInfo("Asia/Kolkata")

WIDTH = 1080
HEIGHT = 1920


def today_india():
    return datetime.now(TIMEZONE).date()


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def find_font(patterns, fallback):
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


def get_font(size, bold=False):
    path = LATIN_BOLD if bold else LATIN_FONT
    return ImageFont.truetype(path, size=size)


def wrap_by_width(draw, text, font, max_width):
    words = str(text).split()
    lines = []
    current = ""

    for word in words:
        candidate = f"{current} {word}".strip()

        if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word

    if current:
        lines.append(current)

    return lines or [""]


def draw_centered_block(draw, text, font, y, fill, max_width=900, spacing=20):
    lines = wrap_by_width(draw, text, font, max_width)

    for line in lines:
        box = draw.textbbox((0, 0), line, font=font)
        line_width = box[2] - box[0]
        x = (WIDTH - line_width) // 2
        draw.text((x, y), line, font=font, fill=fill)
        y += box[3] - box[1] + spacing

    return y


def make_model():
    from huggingface_hub import hf_hub_download

    model_path = hf_hub_download(
        repo_id=MODEL_REPO,
        filename=MODEL_FILE,
    )

    return Llama(
        model_path=model_path,
        n_ctx=4096,
        n_threads=max(1, min(4, os.cpu_count() or 2)),
        verbose=False,
    )


def generate_script(llm, topic, language):
    prompt = f"""
Create a short educational social media video script.

Topic: {topic}
Language: {language}

Requirements:
- Accurate, useful and understandable.
- Strong opening hook.
- Four short sections.
- Each section should be suitable for a vertical video.
- Avoid unsupported statistics and fabricated facts.
- End with a concise takeaway.
- Return valid JSON only.

Format:
{{
  "title": "Short title",
  "hook": "Opening hook",
  "slides": [
    {{"heading": "Heading", "text": "Explanation"}},
    {{"heading": "Heading", "text": "Explanation"}},
    {{"heading": "Heading", "text": "Explanation"}},
    {{"heading": "Takeaway", "text": "Final message"}}
  ],
  "caption": "Social caption",
  "hashtags": ["#learning", "#education"]
}}
"""

    result = llm(
        prompt,
        max_tokens=900,
        temperature=0.65,
        stop=["</s>"],
    )

    raw = result["choices"][0]["text"].strip()

    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        raise RuntimeError("AI did not return valid JSON.")

    data = json.loads(match.group(0))

    if not isinstance(data.get("slides"), list) or len(data["slides"]) < 4:
        raise RuntimeError("AI generated an incomplete slide list.")

    data["slides"] = data["slides"][:4]

    return data


def validate_script(data):
    required = ["title", "hook", "slides", "caption", "hashtags"]

    for key in required:
        if key not in data:
            raise RuntimeError(f"Missing script field: {key}")

    for slide in data["slides"]:
        if not slide.get("heading") or not slide.get("text"):
            raise RuntimeError("A slide is missing its heading or text.")

    if len(data["title"]) > 120:
        raise RuntimeError("Generated title is too long.")

    if len(data["slides"]) != 4:
        raise RuntimeError("Expected exactly four slides.")


def make_slide(heading, body, output, number):
    image = Image.new("RGB", (WIDTH, HEIGHT), (14, 19, 29))
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle(
        (55, 55, WIDTH - 55, HEIGHT - 55),
        radius=40,
        outline=(62, 81, 110),
        width=4,
    )

    draw.text(
        (100, 120),
        "DAILY KNOWLEDGE",
        font=get_font(32, True),
        fill=(112, 180, 255),
    )

    draw.text(
        (100, HEIGHT - 150),
        f"{number:02d} / 04",
        font=get_font(28),
        fill=(170, 180, 195),
    )

    y = 450
    y = draw_centered_block(
        draw,
        heading,
        get_font(68, True),
        y,
        (255, 255, 255),
    )

    y += 65

    draw_centered_block(
        draw,
        body,
        get_font(43),
        y,
        (210, 220, 235),
        max_width=850,
        spacing=25,
    )

    image.save(output, quality=94)


def make_video(slides, output, config):
    duration = int(config.get("slide_seconds", 5))

    for i, slide in enumerate(slides, start=1):
        make_slide(
            slide["heading"],
            slide["text"],
            WORK / f"slide-{i:02d}.jpg",
            i,
        )

    concat_file = WORK / "slides.txt"

    with concat_file.open("w", encoding="utf-8") as f:
        for i in range(1, 5):
            f.write(f"file 'slide-{i:02d}.jpg'\n")
            f.write(f"duration {duration}\n")

        f.write("file 'slide-04.jpg'\n")

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_file),
            "-vf",
            f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
            "-r", "30",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", str(config.get("video_crf", 23)),
            "-an",
            "-movflags", "+faststart",
            str(output),
        ],
        cwd=WORK,
        check=True,
    )


def ffprobe_seconds(video):
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    return float(result.stdout.strip())


def pull_recent_media(base_url, today, keep_days):
    if not base_url:
        print("PAGES_BASE_URL is not configured; archive retrieval skipped.")
        return

    MEDIA.mkdir(parents=True, exist_ok=True)

    for days_ago in range(keep_days):
        date = today - timedelta(days=days_ago)

        for slot in (1, 2):
            filename = f"video-{date}-slot{slot}.mp4"
            destination = MEDIA / filename

            if destination.exists():
                continue

            url = f"{base_url.rstrip('/')}/media/{filename}"

            try:
                response = requests.get(url, timeout=30)

                if response.status_code == 200:
                    destination.write_bytes(response.content)
                    print(f"Retrieved archived video: {filename}")

            except requests.RequestException as exc:
                print(f"Archive retrieval failed for {filename}: {exc}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    MEDIA.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)

    config_path = ROOT / "config.json"
    topics_path = ROOT / "topics" / "english_lessons.json"

    config = load_json(config_path)
    topics_data = load_json(topics_path)

    topics = topics_data.get("topics", topics_data)
    if not isinstance(topics, list) or not topics:
        raise RuntimeError("No topics found in topic file.")

    today = today_india()
    date_name = today.isoformat()

    slot = int(os.environ.get("SLOT", "1"))
    if slot not in (1, 2):
        raise RuntimeError("SLOT must be 1 or 2.")

    video_name = f"video-{date_name}-slot{slot}.mp4"
    video = OUT / video_name

    base_url = os.environ.get("PAGES_BASE_URL", "").strip()
    keep_days = int(config.get("keep_media_days", 14))

    pull_recent_media(base_url, today, keep_days)

    archived_video = MEDIA / video_name
    if archived_video.exists():
        raise RuntimeError(
            f"Duplicate prevention: a video already exists for {date_name}, slot {slot}."
        )

    topic_entry = topics[(slot - 1) % len(topics)]

    if isinstance(topic_entry, dict):
        topic = topic_entry.get("topic", topic_entry.get("title", "General knowledge"))
        language = topic_entry.get("language", "English")
    else:
        topic = str(topic_entry)
        language = "English"

    print(f"Generating slot {slot}: {topic} ({language})")

    llm = make_model()
    data = generate_script(llm, topic, language)
    validate_script(data)

    make_video(data["slides"], video, config)

    duration = ffprobe_seconds(video)

    if duration > int(config.get("max_video_seconds", 60)):
        raise RuntimeError(f"Video too long: {duration:.1f}s")

    cover = OUT / f"cover-{date_name}-slot{slot}.jpg"
    Image.open(WORK / "slide-01.jpg").save(cover, quality=92)

    data["duration_seconds"] = round(duration, 1)
    data["video_filename"] = video.name
    data["cover_filename"] = cover.name
    data["slot"] = slot
    data["date"] = date_name

    post_file = OUT / f"post-{slot}.json"
    post_file.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    (MEDIA / video.name).write_bytes(video.read_bytes())
    (MEDIA / cover.name).write_bytes(cover.read_bytes())

    media_bytes = sum(
        p.stat().st_size
        for p in MEDIA.iterdir()
        if p.is_file()
    )

    if media_bytes > 750 * 1024 * 1024:
        raise RuntimeError(
            f"Media library is {media_bytes / (1024 ** 2):.1f} MiB; "
            "refusing to deploy above the 750 MiB safety ceiling."
        )

    files = sorted(p.name for p in MEDIA.iterdir() if p.is_file())

    links = "\n".join(
        f'<li><a href="media/{name}">{name}</a></li>'
        for name in files
    )

    page = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>Daily Social Manager Media</title></head><body>"
        "<h1>Generated media</h1><ul>"
        + links
        + "</ul></body></html>"
    )

    (PUBLIC / "index.html").write_text(page, encoding="utf-8")

    print(f"Build complete: {video}")
    print(f"Post metadata: {post_file}")
    print(f"Video duration: {duration:.1f} seconds")


if __name__ == "__main__":
    main()
