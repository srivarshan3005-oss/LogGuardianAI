"""Milestone 7 helpers: capability declarations, safe names and file serialization."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path


def vision_capability(provider: str, model: str) -> bool:
    """Conservative allow-list: unknown model names are never assumed vision-capable."""
    m = (model or "").lower()
    if provider == "openai":
        return m.startswith(("gpt-4o", "gpt-4.1", "gpt-5", "chatgpt-4o"))
    if provider == "claude":
        return m.startswith(("claude-3", "claude-4"))
    if provider == "gemini":
        return m.startswith(("gemini-1.5", "gemini-2", "gemini-3"))
    # OpenAI-compatible and Ollama models need explicit operator-side model verification.
    return False


def safe_filename(value: str, extension: str) -> str:
    stem = Path(value or "export").name.rsplit(".", 1)[0]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:80] or "export"
    return f"{stem}.{extension}"


def render_file(fmt: str, content: str, title: str = "LogGuardianAI export") -> tuple[bytes, str, str]:
    """Create a real document; caller enforces content and output limits."""
    fmt = fmt.lower()
    if fmt == "txt":
        return content.encode("utf-8"), "text/plain; charset=utf-8", "txt"
    if fmt == "md":
        return content.encode("utf-8"), "text/markdown; charset=utf-8", "md"
    if fmt == "json":
        parsed = json.loads(content)
        return json.dumps(parsed, ensure_ascii=False, indent=2).encode(), "application/json", "json"
    if fmt == "csv":
        rows = list(csv.reader(io.StringIO(content)))
        if not rows:
            raise ValueError("CSV content is empty")
        # Prevent spreadsheet formula execution when users open exported CSV in Excel-like tools.
        rows = [[("'" + cell) if cell.startswith(("=", "+", "-", "@", "\t", "\r")) else cell for cell in row] for row in rows]
        out = io.StringIO(newline="")
        csv.writer(out).writerows(rows)
        return out.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", "csv"
    if fmt == "pdf":
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from xml.sax.saxutils import escape
        out = io.BytesIO()
        doc = SimpleDocTemplate(out, pagesize=A4)
        styles = getSampleStyleSheet()
        story = [Paragraph(escape(title), styles["Title"]), Spacer(1, 12)]
        for line in content.splitlines()[:20000]:
            story.append(Paragraph(escape(line) or "&nbsp;", styles["BodyText"]))
        doc.build(story)
        return out.getvalue(), "application/pdf", "pdf"
    if fmt == "docx":
        from docx import Document
        doc = Document()
        doc.add_heading(title[:200], 0)
        for line in content.splitlines()[:20000]:
            doc.add_paragraph(line[:10000])
        out = io.BytesIO(); doc.save(out)
        return out.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active; ws.title = "Export"
        for row_idx, row in enumerate(csv.reader(io.StringIO(content)), start=1):
            for col, value in enumerate(row[:100], start=1):
                cell = ws.cell(row=row_idx, column=col, value=value[:32000])
                if isinstance(value, str):
                    cell.data_type = "s"  # force literal text; do not create formulas from user data
        out = io.BytesIO(); wb.save(out)
        return out.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    if fmt == "pptx":
        from pptx import Presentation
        prs = Presentation()
        for chunk in [content[i:i+2500] for i in range(0, min(len(content), 50000), 2500)] or [""]:
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = title[:200]
            slide.placeholders[1].text = chunk
        out = io.BytesIO(); prs.save(out)
        return out.getvalue(), "application/vnd.openxmlformats-officedocument.presentationml.presentation", "pptx"
    raise ValueError("Unsupported export format")


class AudioInspectionError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _measure_decoded_seconds(path: str, max_seconds: int) -> float:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AudioInspectionError(503, "ffmpeg is required to verify this audio format; install FFmpeg or upload WAV.")
    try:
        r = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-i", path, "-vn", "-sn", "-dn",
                            "-t", str(max_seconds + 1), "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
                           capture_output=True, timeout=20, check=False)
    except subprocess.TimeoutExpired:
        raise AudioInspectionError(408, "Audio duration inspection timed out.") from None
    if r.returncode != 0 or not r.stdout:
        raise AudioInspectionError(415, "The audio duration could not be verified.")
    return len(r.stdout) / 32000.0


def inspect_audio_duration(raw: bytes, mime: str, max_seconds: int = 60) -> float:
    """Inspect duration without trusting client metadata; non-WAV needs ffprobe."""
    if mime in {"audio/wav", "audio/x-wav"}:
        try:
            with wave.open(io.BytesIO(raw), "rb") as audio:
                duration = audio.getnframes() / float(audio.getframerate())
        except (wave.Error, EOFError, ZeroDivisionError):
            raise AudioInspectionError(415, "The WAV audio file is malformed.") from None
    else:
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            raise AudioInspectionError(503, "ffprobe is required to verify this audio format; install FFmpeg/ffprobe or upload WAV.")
        suffix = {"audio/webm": ".webm", "audio/mpeg": ".mp3", "audio/mp4": ".mp4", "audio/m4a": ".m4a", "audio/ogg": ".ogg", "audio/flac": ".flac"}.get(mime, ".audio")
        name = None
        try:
            with tempfile.NamedTemporaryFile(prefix="lg-m7-audio-", suffix=suffix, delete=False) as temp:
                name = temp.name
                os.chmod(name, 0o600)
                temp.write(raw)
            result = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                                     "-of", "default=noprint_wrappers=1:nokey=1", name],
                                    capture_output=True, text=True, timeout=8, check=False)
            if result.returncode != 0:
                raise AudioInspectionError(415, "The audio container could not be parsed.")
            try:
                duration = float(result.stdout.strip())
            except ValueError:
                # Browser MediaRecorder WebM/Ogg has no duration in its header ("N/A"). Measure the decoded length
                # instead of trusting (or rejecting on) container metadata; decoding is capped at max_seconds + 1.
                duration = _measure_decoded_seconds(name, max_seconds)
        except subprocess.TimeoutExpired:
            raise AudioInspectionError(408, "Audio duration inspection timed out.") from None
        finally:
            if name:
                Path(name).unlink(missing_ok=True)
    if duration <= 0:
        raise AudioInspectionError(415, "The audio duration is invalid.")
    if duration > max_seconds:
        raise AudioInspectionError(413, f"Audio exceeds the {max_seconds}-second limit.")
    return duration
