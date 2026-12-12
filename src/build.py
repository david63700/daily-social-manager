
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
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
