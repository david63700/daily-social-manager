from __future__ import annotations

import 
def generate_script(llm, content: dict, config: dict) -> dict:
    brief = {
        "topic": content["topic"],
        "mode": content["mode"],
        "language": config.get(
            "script_language",
            "Hindi narration with simple English terms"
        ),
        "research_context": content.get("facts", [])[:6],
    }

    prompt = (
        "Write an engaging and accurate Hindi-English explainer "
        "for an Indian audience. Use natural conversational Hindi. "
        "Create exactly four scenes. Each scene needs heading, "
        "on-screen text, and spoken narration. Keep the video "
        "between 20 and 50 seconds. Do not invent facts, statistics, "
        "dates, or quotations. Use only supplied research context. "
        "Return one valid JSON object only, without markdown.\n\n"
        "Required JSON structure:\n"
        '{"title":"...","hook":"...","slides":['
        '{"heading":"...","text":"...","narration":"..."},'
        '{"heading":"...","text":"...","narration":"..."},'
        '{"heading":"...","text":"...","narration":"..."},'
        '{"heading":"...","text":"...","narration":"..."}],'
        '"caption":"...","hashtags":["#...","#..."]}\n\n'
        "CONTENT BRIEF:\n"
        + json.dumps(brief, ensure_ascii=False)
    )

    last_error = None

    for attempt in range(3):
        try:
            result = llm(
                prompt,
                max_tokens=1800,
                temperature=0.15 if attempt else 0.3,
                top_p=0.85,
                repeat_penalty=1.08,
                stop=["</s>"],
            )

            choices = result.get("choices", [])
            if not choices:
                raise ValueError("Model returned no choices.")

            raw = str(choices[0].get("text", "")).strip()
            if not raw:
                raise ValueError("Model returned empty output.")

            # Extract a complete JSON object, ignoring surrounding text.
            start = raw.find("{")
            if start < 0:
                raise ValueError("No JSON object found.")

            depth = 0
            in_string = False
            escaped = False
            end = -1

            for i in range(start, len(raw)):
                char = raw[i]

                if in_string:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        in_string = False
                    continue

                if char == '"':
                    in_string = True
                elif char == "{":
                    depth += 1
                elif char == "}":
                    depth -= 1
                    if depth == 0:
                        end = i
                        break

            if end < 0:
                raise ValueError("JSON output was incomplete.")

            payload = json.loads(raw[start:end + 1])
            validate_script(payload)
            return payload

        except Exception as exc:
            last_error = exc
            print(
                f"AI script attempt {attempt + 1}/3 failed: "
                f"{type(exc).__name__}: {exc}"
            )

    raise RuntimeError(
        "AI script generation failed after three attempts. "
        f"Last error: {last_error}"
    ) from last_error
                
import os
import re
import subprocess
import wave
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFont

from research import collect_trends

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
PUBLIC = ROOT / "public"
MEDIA = PUBLIC / "media"
WORK = ROOT / "work"
DATA = ROOT / "data"
MODEL_REPO = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
MODEL_FILE = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
TIMEZONE = ZoneInfo("Asia/Kolkata")
WIDTH, HEIGHT = 1080, 1920


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def today_india() -> date:
    return datetime.now(TIMEZONE).date()


def load_topics(path: Path) -> list[dict]:
    """Accept both the repository's JSON-list format and {topics:[...]} format."""
    data = load_json(path)
    if isinstance(data, list):
        raw = data
    elif isinstance(data, dict):
        raw = data.get("topics", [])
    else:
        raise RuntimeError("Topic bank must be a JSON list or an object containing 'topics'.")
    topics = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            topics.append({"topic": item.strip(), "meaning": "", "example": ""})
        elif isinstance(item, dict) and str(item.get("topic", "")).strip():
            topics.append(item)
    if not topics:
        raise RuntimeError("No usable entries exist in the evergreen topic bank.")
    return topics


def normalize_topic(topic: str) -> str:
    return re.sub(r"\W+", " ", topic.casefold()).strip()


def select_content(
    topics: list[dict], trends: list[dict], history: dict,
    today: date, slot: int, config: dict,
) -> dict:
    history_days = int(config.get("research", {}).get("history_days", 30))
    cutoff = today - timedelta(days=history_days)
    used: set[str] = set()
    for item in history.get("recent", []):
        try:
            item_date = date.fromisoformat(item.get("date", "2000-01-01"))
        except (TypeError, ValueError):
            continue
        if item_date >= cutoff:
            used.add(item.get("key") or normalize_topic(item.get("topic", "")))

    for trend in trends:
        query = str(trend.get("query", "")).strip()
        sources = trend.get("sources", [])[:4]
        publisher_names = {
            (source.get("publisher_url") or source.get("publisher") or source.get("url", "")).strip()
            for source in sources
        }
        publisher_names.discard("")
        if query and normalize_topic(query) not in used and len(publisher_names) >= 2:
            return {
                "topic": query,
                "mode": "trending",
                "facts": [
                    {
                        "publisher": source.get("publisher", "Source"),
                        "title": source.get("title", ""),
                        "description": source.get("description", ""),
                        "url": source.get("url", ""),
                        "published": source.get("published", ""),
                    }
                    for source in sources
                ],
                "sources": sources,
                "trend": {
                    "traffic": trend.get("traffic", ""),
                    "published": trend.get("trend_published", ""),
                    "research_source": trend.get("research_source", ""),
                },
            }

    # Rotate through the fallback bank by India-local day and slot; do not always
    # select the first two entries as the original pipeline did.
    start = (today.toordinal() * 2 + slot - 1) % len(topics)
    selected = None
    for offset in range(len(topics)):
        candidate = topics[(start + offset) % len(topics)]
        if normalize_topic(str(candidate["topic"])) not in used:
            selected = candidate
            break
    selected = selected or topics[start]
    facts = []
    if selected.get("meaning"):
        facts.append({"publisher": "Curated topic bank", "title": selected["meaning"], "description": selected["meaning"]})
    if selected.get("example"):
        facts.append({"publisher": "Curated topic bank", "title": selected["example"], "description": selected["example"]})
    return {"topic": selected["topic"], "mode": "evergreen_fallback", "facts": facts, "sources": [], "trend": {}}


def update_history(path: Path, history: dict, today: date, slot: int, content: dict) -> None:
    recent = list(history.get("recent", []))
    recent.append({
        "date": today.isoformat(), "slot": slot, "topic": content["topic"],
        "key": normalize_topic(content["topic"]), "mode": content["mode"],
    })
    cutoff = today - timedelta(days=45)
    kept = []
    for item in recent:
        try:
            if date.fromisoformat(item.get("date", "2000-01-01")) >= cutoff:
                kept.append(item)
        except (TypeError, ValueError):
            continue
    save_json(path, {"recent": kept[-120:]})


def find_font(patterns: list[str], fallback: str | None = None) -> str | None:
    roots = [Path("/usr/share/fonts/truetype"), Path("/usr/share/fonts/opentype")]
    for root in roots:
        if root.exists():
            for pattern in patterns:
                files = list(root.rglob(pattern))
                if files:
                    return str(files[0])
    return fallback if fallback and Path(fallback).exists() else None


LATIN_REGULAR = find_font(["DejaVuSans.ttf", "NotoSans-Regular.ttf"])
LATIN_BOLD = find_font(["DejaVuSans-Bold.ttf", "NotoSans-Bold.ttf"], LATIN_REGULAR)
HINDI_REGULAR = find_font(["NotoSansDevanagari-Regular.ttf", "NotoSansDevanagariUI-Regular.ttf"], LATIN_REGULAR)
HINDI_BOLD = find_font(["NotoSansDevanagari-Bold.ttf", "NotoSansDevanagariUI-Bold.ttf"], HINDI_REGULAR)


def get_font(size: int, text: str = "", bold: bool = False):
    is_hindi = bool(re.search(r"[\u0900-\u097f]", text))
    path = (HINDI_BOLD if bold else HINDI_REGULAR) if is_hindi else (LATIN_BOLD if bold else LATIN_REGULAR)
    return ImageFont.truetype(path, size=size) if path else ImageFont.load_default()


def wrap_text(draw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in str(text).split():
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


def draw_text_block(draw, text: str, font, y: int, fill, max_width: int, spacing: int) -> int:
    for line in wrap_text(draw, text, font, max_width):
        box = draw.textbbox((0, 0), line, font=font)
        width = box[2] - box[0]
        draw.text(((WIDTH - width) // 2, y), line, font=font, fill=fill)
        y += max(1, box[3] - box[1]) + spacing
    return y


def make_slide(heading: str, body: str, output: Path, number: int, total: int, brand: str) -> None:
    image = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    # Original gradient and geometric accents; no scraped clips or third-party images.
    top, bottom = (11, 19, 36), (35, 19, 54)
    for y in range(HEIGHT):
        t = y / (HEIGHT - 1)
        color = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        draw.line((0, y, WIDTH, y), fill=color)
    draw.ellipse((770, 120, 1260, 610), outline=(55, 91, 145), width=5)
    draw.ellipse((-230, 1260, 260, 1750), outline=(95, 62, 126), width=5)
    draw.rounded_rectangle((44, 44, WIDTH - 44, HEIGHT - 44), radius=42, outline=(67, 91, 130), width=3)
    draw.text((88, 100), brand[:44], font=get_font(27, brand, True), fill=(123, 190, 255))
    draw.rounded_rectangle((88, 168, WIDTH - 88, 180), radius=6, fill=(48, 60, 82))
    progress = int((WIDTH - 176) * number / total)
    draw.rounded_rectangle((88, 168, 88 + progress, 180), radius=6, fill=(107, 190, 255))
    y = draw_text_block(draw, heading, get_font(66, heading, True), 430, (250, 252, 255), 875, 22)
    y += 52
    draw.rounded_rectangle((160, y, WIDTH - 160, y + 5), radius=3, fill=(106, 175, 235))
    y += 50
    draw_text_block(draw, body, get_font(41, body), y, (215, 225, 240), 850, 23)
    footer = f"{number:02d} / {total:02d}"
    draw.text((88, HEIGHT - 132), footer, font=get_font(27, footer), fill=(163, 179, 202))
    image.save(output, quality=94, optimize=True)


def make_model():
    from huggingface_hub import hf_hub_download
    from llama_cpp import Llama
    model_path = hf_hub_download(repo_id=MODEL_REPO, filename=MODEL_FILE)
    return Llama(model_path=model_path, n_ctx=4096, n_threads=max(1, min(4, os.cpu_count() or 2)), verbose=False)


def validate_script(data: dict) -> None:
    for field in ("title", "hook", "slides", "caption", "hashtags"):
        if field not in data:
            raise RuntimeError(f"AI script is missing required field: {field}")
    if not isinstance(data["slides"], list) or len(data["slides"]) != 4:
        raise RuntimeError("AI script must contain exactly four scenes.")
    if not str(data["title"]).strip() or len(str(data["title"])) > 100:
        raise RuntimeError("AI title is empty or longer than 100 characters.")
    for scene in data["slides"]:
        if not isinstance(scene, dict) or not scene.get("heading") or not scene.get("text"):
            raise RuntimeError("A scene is missing its heading or on-screen text.")
        scene.setdefault("narration", f"{scene['heading']}. {scene['text']}")
        if len(str(scene["text"])) > 220 or len(str(scene["narration"])) > 420:
            raise RuntimeError("A scene exceeds the configured short-video text limit.")
    if not isinstance(data["hashtags"], list):
        data["hashtags"] = []
    data["hashtags"] = [str(tag).strip() for tag in data["hashtags"] if str(tag).strip()][:8]


def generate_script(llm, content: dict, config: dict) -> dict:
    brief = {
        "topic": content["topic"],
        "mode": content["mode"],
        "language": config.get("script_language", "Hindi narration with simple English terms"),
        "research_context": content.get("facts", [])[:6],
    }
    prompt = (
        "Write a clear, engaging Hindi-English explainer for an Indian audience. "
        "Use natural conversational Hindi narration, simple English technical terms, varied sentence rhythm, "
        "and a calm energetic delivery. Do not imitate a real person. Make exactly four scenes. Each scene "
        "needs a short heading, concise on-screen text, and spoken narration. Aim for a total runtime of "
        "20 to 50 seconds. Start with a strong but honest hook. No fake urgency, misinformation, fabricated "
        "statistics, unsupported dates, invented quotations, or sensational claims. Use only claims supported "
        "by the supplied context. If it is a current trend with thin evidence, explain only what can be "
        "supported and say what remains unclear. Return valid JSON only, no markdown fences. Shape: "
        '{"title":"...","hook":"...","slides":['
        '{"heading":"...","text":"...","narration":"..."},'
        '{"heading":"...","text":"...","narration":"..."},'
        '{"heading":"...","text":"...","narration":"..."},'
        '{"heading":"...","text":"...","narration":"..."}],'
        '"caption":"...","hashtags":["#...","#..."]}\n\n' +
        "CONTENT BRIEF:\n" + json.dumps(brief, ensure_ascii=False, indent=2)
    )
    result = llm(prompt, max_tokens=1350, temperature=0.52, stop=["</s>"])
    raw = result["choices"][0]["text"].strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError("Local AI model did not return JSON.")
    payload = json.loads(raw[start:end + 1])
    validate_script(payload)
    return payload


def make_voice():
    from piper_tts import PiperVoice
    voice_path = Path(os.environ.get("VOICE_MODEL_PATH", str(ROOT / "models/voices/hi_IN-rohan-medium.onnx")))
    if not voice_path.exists():
        raise RuntimeError(f"Hindi Piper voice model is missing: {voice_path}")
    return PiperVoice.load(str(voice_path))


def synthesize_audio(voice, text: str, output: Path) -> None:
    with wave.open(str(output), "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
    if output.stat().st_size < 2048:
        raise RuntimeError(f"TTS produced an empty or invalid audio file: {output}")


def render_scene(image_path: Path, audio_path: Path, output_path: Path, config: dict) -> None:
    fps = int(config.get("fps", 30))
    zoom_filter = (
        f"zoompan=z='min(zoom+0.00030,1.04)':d=1:s={WIDTH}x{HEIGHT}:fps={fps},"
        "format=yuv420p"
    )
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-loop", "1", "-framerate", str(fps), "-i", str(image_path),
        "-i", str(audio_path), "-vf", zoom_filter,
        "-c:v", "libx264", "-preset", str(config.get("video_preset", "veryfast")),
        "-crf", str(config.get("video_crf", 24)), "-r", str(fps),
        "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
        str(output_path),
    ], check=True)


def make_video(scenes: list[dict], output_path: Path, config: dict, voice) -> None:
    segments = []
    brand = str(config.get("slide_brand_line", "KNOW SOMETHING • EVERY DAY"))
    for index, scene in enumerate(scenes, 1):
        image_path = WORK / f"scene-{index:02d}.jpg"
        audio_path = WORK / f"narration-{index:02d}.wav"
        segment_path = WORK / f"scene-{index:02d}.mp4"
        make_slide(str(scene["heading"]), str(scene["text"]), image_path, index, len(scenes), brand)
        narration = str(scene.get("narration") or f"{scene['heading']}. {scene['text']}")
        synthesize_audio(voice, narration, audio_path)
        render_scene(image_path, audio_path, segment_path, config)
        segments.append(segment_path)

    concat_file = WORK / "segments.txt"
    concat_file.write_text("".join(f"file '{item.resolve().as_posix()}'\n" for item in segments), encoding="utf-8")
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-c", "copy", "-movflags", "+faststart", str(output_path),
    ], check=True)


def verify_video(path: Path) -> tuple[float, bool, bool]:
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height", "-of", "json", str(path),
    ], capture_output=True, text=True, check=True)
    details = json.loads(result.stdout)
    streams = details.get("streams", [])
    video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
    audio_ok = any(stream.get("codec_type") == "audio" for stream in streams)
    video_ok = bool(video_stream)
    if video_ok and (int(video_stream.get("width", 0)) != WIDTH or int(video_stream.get("height", 0)) != HEIGHT):
        raise RuntimeError("Rendered output is not 1080 × 1920 vertical video.")
    duration = float(details.get("format", {}).get("duration", 0))
    return duration, video_ok, audio_ok


def pull_recent_media(base_url: str, today: date, keep_days: int) -> None:
    if not base_url:
        print("PAGES_BASE_URL is not set; cannot retrieve the previous Pages media archive yet.")
        return
    MEDIA.mkdir(parents=True, exist_ok=True)
    for days_ago in range(keep_days):
        old_date = today - timedelta(days=days_ago)
        for slot in (1, 2):
            name = f"video-{old_date}-slot{slot}.mp4"
            destination = MEDIA / name
            if destination.exists():
                continue
            try:
                response = requests.get(f"{base_url.rstrip('/')}/media/{name}", timeout=30)
                if response.status_code == 200 and len(response.content) > 1024:
                    destination.write_bytes(response.content)
            except requests.RequestException as exc:
                print(f"Could not retrieve previous media {name}: {exc}")


def prune_media(today: date, keep_days: int) -> None:
    cutoff = today - timedelta(days=max(1, keep_days) - 1)
    pattern = re.compile(r"^(?:video|cover)-(?P<date>\d{4}-\d{2}-\d{2})-slot[12]\.\w+$")
    for path in MEDIA.iterdir() if MEDIA.exists() else []:
        match = pattern.match(path.name)
        if match:
            try:
                if date.fromisoformat(match.group("date")) < cutoff:
                    path.unlink()
            except ValueError:
                pass


def write_index() -> None:
    names = sorted(path.name for path in MEDIA.iterdir() if path.is_file())
    links = "\n".join(f'<li><a href="media/{name}">{name}</a></li>' for name in names)
    (PUBLIC / "index.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Daily Social Manager</title></head><body><h1>Generated media library</h1><ul>" + links + "</ul></body></html>",
        encoding="utf-8",
    )


def main() -> None:
    for directory in (OUT, PUBLIC, MEDIA, WORK, DATA):
        directory.mkdir(parents=True, exist_ok=True)
    config = load_json(ROOT / "config.json")
    topics = load_topics(ROOT / "topics" / "english_lessons.json")
    today = today_india()
    slot = int(os.environ.get("SLOT", "1"))
    if slot not in (1, 2):
        raise RuntimeError("SLOT must be 1 or 2.")

    history_path = DATA / "topic_history.json"
    history = load_json(history_path) if history_path.exists() else {"recent": []}
    research_config = config.get("research", {})
    trends = []
    if research_config.get("enabled", True):
        trends = collect_trends(
            country=str(research_config.get("country", "IN")),
            max_items=int(research_config.get("max_candidates", 8)),
        )
    content = select_content(topics, trends, history, today, slot, config)
    print(f"Selected {content['mode']} topic for slot {slot}: {content['topic']}")

    base_url = os.environ.get("PAGES_BASE_URL", "").strip()
    keep_days = int(config.get("keep_media_days", 7))
    pull_recent_media(base_url, today, keep_days)
    prune_media(today, keep_days)

    date_name = today.isoformat()
    video_name = f"video-{date_name}-slot{slot}.mp4"
    video_path = OUT / video_name
    if (MEDIA / video_name).exists():
        raise RuntimeError(f"Duplicate protection: {video_name} already exists in the archive.")

    llm = make_model()
    script = generate_script(llm, content, config)
    voice = make_voice()
    make_video(script["slides"], video_path, config, voice)
    duration, has_video, has_audio = verify_video(video_path)
    if not has_video or not has_audio:
        raise RuntimeError("Quality gate failed: MP4 must contain both video and narration audio.")
    if duration < float(config.get("min_video_seconds", 12)) or duration > float(config.get("max_video_seconds", 60)):
        raise RuntimeError(f"Video duration {duration:.1f}s is outside configured limits.")

    cover_path = OUT / f"cover-{date_name}-slot{slot}.jpg"
    Image.open(WORK / "scene-01.jpg").convert("RGB").save(cover_path, quality=94, optimize=True)

    caption = str(script.get("caption", "")).strip()
    cta = str(config.get("cta", "")).strip()
    if cta and cta.casefold() not in caption.casefold():
        caption += "\n\n" + cta
    sources = content.get("sources", [])
    if sources:
        caption += "\n\nSources (read before sharing):\n" + "\n".join(
            f"{source.get('publisher') or 'Publisher'}: {source.get('url', '')}"
            for source in sources[:4]
        )
    script.update({
        "caption": caption,
        "topic": content["topic"],
        "topic_mode": content["mode"],
        "research_sources": sources[:4],
        "trend_context": content.get("trend", {}),
        "duration_seconds": round(duration, 1),
        "video_filename": video_name,
        "cover_filename": cover_path.name,
        "slot": slot,
        "date": date_name,
    })
    save_json(OUT / f"post-{slot}.json", script)
    save_json(OUT / "research.json", {
        "topic": content["topic"], "mode": content["mode"], "sources": sources[:4],
        "trend": content.get("trend", {}), "researched_at": datetime.now(TIMEZONE).isoformat(),
    })

    (MEDIA / video_name).write_bytes(video_path.read_bytes())
    (MEDIA / cover_path.name).write_bytes(cover_path.read_bytes())
    media_size = sum(item.stat().st_size for item in MEDIA.iterdir() if item.is_file())
    if media_size > 750 * 1024 * 1024:
        raise RuntimeError(f"Media library reached {media_size / (1024 ** 2):.1f} MiB; refusing deployment above 750 MiB.")
    update_history(history_path, history, today, slot, content)
    write_index()
    print(f"Build passed: {video_path}; {duration:.1f}s; narration audio verified; {len(sources)} source links.")


if __name__ == "__main__":
    main()
