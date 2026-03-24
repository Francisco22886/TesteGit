#!/usr/bin/env python3
"""
App MVP para criar cortes virais de lives/VODs da Twitch para TikTok/Reels/Shorts.

Recursos:
- Aceita arquivo local ou URL (Twitch/YouTube) via yt-dlp.
- Seleciona automaticamente momentos com maior energia de áudio.
- Exporta em formato vertical 9:16 (1080x1920).
- Aplica efeitos simples (zoom punch, color boost, sharpen).
- Gera e queima legendas automaticamente via Whisper (opcional).

Requisitos externos:
- ffmpeg + ffprobe instalados no sistema.
- yt-dlp (opcional, para URLs).
- whisper (opcional, para legendas automáticas).
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional


@dataclass
class ClipSegment:
    start: float
    end: float
    score: float


class ViralCutterError(RuntimeError):
    pass


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=check, text=True, capture_output=True)


def ensure_binary(binary: str, required_for: str) -> None:
    if shutil.which(binary) is None:
        raise ViralCutterError(
            f"'{binary}' não encontrado no PATH. Necessário para: {required_for}."
        )


def download_video_if_needed(input_ref: str, workdir: Path) -> Path:
    if input_ref.startswith("http://") or input_ref.startswith("https://"):
        ensure_binary("yt-dlp", "download de VOD/clip por URL")
        outtmpl = str(workdir / "source.%(ext)s")
        cmd = ["yt-dlp", "-f", "bv*+ba/b", "-o", outtmpl, input_ref]
        result = run(cmd)
        if result.returncode != 0:
            raise ViralCutterError(result.stderr)

        files = sorted(workdir.glob("source.*"))
        if not files:
            raise ViralCutterError("Falha no download: arquivo não encontrado.")
        return files[0]

    path = Path(input_ref)
    if not path.exists():
        raise ViralCutterError(f"Arquivo de entrada não existe: {input_ref}")
    return path


def get_duration_seconds(video_path: Path) -> float:
    ensure_binary("ffprobe", "análise de duração")
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    output = run(cmd)
    data = json.loads(output.stdout)
    return float(data["format"]["duration"])


def window_volume_score(video_path: Path, start: float, duration: float) -> float:
    """
    Score heurístico baseado em volume médio + pico.
    Quanto maior, maior chance de momento "viral" (gritos, reação, hype).
    """
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-ss",
        f"{start}",
        "-t",
        f"{duration}",
        "-i",
        str(video_path),
        "-af",
        "volumedetect",
        "-vn",
        "-sn",
        "-dn",
        "-f",
        "null",
        "-",
    ]
    proc = run(cmd, check=False)
    text = (proc.stderr or "") + "\n" + (proc.stdout or "")

    mean_db = -60.0
    max_db = -60.0

    for line in text.splitlines():
        line = line.strip().lower()
        if "mean_volume:" in line:
            # ex: mean_volume: -18.3 dB
            try:
                mean_db = float(line.split("mean_volume:")[1].split("db")[0].strip())
            except Exception:
                pass
        if "max_volume:" in line:
            try:
                max_db = float(line.split("max_volume:")[1].split("db")[0].strip())
            except Exception:
                pass

    # converte dB para escala positiva simples
    mean_score = max(0.0, 60 + mean_db)
    peak_score = max(0.0, 60 + max_db)
    return mean_score * 0.7 + peak_score * 0.3


def pick_best_segments(
    video_path: Path,
    clip_count: int,
    clip_duration: int,
    stride: int,
) -> List[ClipSegment]:
    total = get_duration_seconds(video_path)
    if total <= clip_duration:
        return [ClipSegment(0, total, 1.0)]

    candidates: list[ClipSegment] = []
    t = 0.0
    while t + clip_duration <= total:
        score = window_volume_score(video_path, t, clip_duration)
        candidates.append(ClipSegment(start=t, end=t + clip_duration, score=score))
        t += stride

    candidates.sort(key=lambda x: x.score, reverse=True)

    selected: list[ClipSegment] = []
    for c in candidates:
        overlap = False
        for s in selected:
            if not (c.end <= s.start or c.start >= s.end):
                overlap = True
                break
        if not overlap:
            selected.append(c)
        if len(selected) >= clip_count:
            break

    selected.sort(key=lambda x: x.start)
    return selected


def generate_subtitles(video_clip: Path, output_dir: Path, language: str) -> Optional[Path]:
    whisper_bin = shutil.which("whisper")
    if whisper_bin is None:
        return None

    cmd = [
        whisper_bin,
        str(video_clip),
        "--model",
        "small",
        "--language",
        language,
        "--output_dir",
        str(output_dir),
        "--output_format",
        "srt",
    ]
    run(cmd)
    candidate = output_dir / f"{video_clip.stem}.srt"
    return candidate if candidate.exists() else None


def render_clip(
    src: Path,
    segment: ClipSegment,
    out_path: Path,
    effect: str,
    subtitle_path: Optional[Path],
) -> None:
    base_video_filter = (
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        "eq=saturation=1.22:contrast=1.08:brightness=0.02,"
        "unsharp=5:5:0.8"
    )

    effect_filter = ""
    if effect == "zoom_punch":
        effect_filter = ",zoompan=z='if(lte(mod(on,30),15),1.0,1.04)':d=1:s=1080x1920"
    elif effect == "shake_light":
        effect_filter = ",rotate='0.003*sin(2*PI*t*2)':ow=1080:oh=1920"

    vf = base_video_filter + effect_filter
    if subtitle_path is not None:
        safe_sub_path = str(subtitle_path).replace("'", r"\'")
        vf += f",subtitles='{safe_sub_path}'"

    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-ss",
        f"{segment.start}",
        "-to",
        f"{segment.end}",
        "-i",
        str(src),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        str(out_path),
    ]
    run(cmd)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Cria cortes virais automáticos para TikTok/Reels/Shorts."
    )
    parser.add_argument("--input", required=True, help="Arquivo local ou URL da Twitch/YouTube")
    parser.add_argument("--output-dir", default="output", help="Pasta de saída")
    parser.add_argument("--clips", type=int, default=3, help="Quantidade de cortes")
    parser.add_argument("--clip-duration", type=int, default=35, help="Duração de cada corte (s)")
    parser.add_argument("--stride", type=int, default=15, help="Passo entre janelas de análise (s)")
    parser.add_argument(
        "--effect",
        choices=["none", "zoom_punch", "shake_light"],
        default="zoom_punch",
        help="Efeito visual aplicado ao vídeo final",
    )
    parser.add_argument(
        "--captions",
        action="store_true",
        help="Gerar legenda automática com Whisper e embutir no vídeo",
    )
    parser.add_argument("--language", default="pt", help="Idioma para transcrição (pt, en, etc.)")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    ensure_binary("ffmpeg", "corte e renderização")
    ensure_binary("ffprobe", "análise de vídeo")

    out_dir = Path(args.output_dir)
    work_dir = out_dir / "_work"
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    src = download_video_if_needed(args.input, work_dir)
    segments = pick_best_segments(
        video_path=src,
        clip_count=max(1, args.clips),
        clip_duration=max(10, args.clip_duration),
        stride=max(5, min(args.stride, args.clip_duration)),
    )

    for i, seg in enumerate(segments, start=1):
        temp_clip = work_dir / f"clip_{i}.mp4"
        # Primeiro renderizamos sem legenda para gerar áudio limpo para transcrição.
        render_clip(src, seg, temp_clip, args.effect, subtitle_path=None)

        final_path = out_dir / f"viral_clip_{i:02d}.mp4"
        subtitle_path: Optional[Path] = None
        if args.captions:
            subtitle_path = generate_subtitles(temp_clip, work_dir, args.language)

        if subtitle_path is not None:
            render_clip(temp_clip, ClipSegment(0, get_duration_seconds(temp_clip), 0), final_path, "none", subtitle_path)
            temp_clip.unlink(missing_ok=True)
        else:
            temp_clip.replace(final_path)

        print(
            f"[OK] Corte {i} salvo em {final_path} | "
            f"janela: {math.floor(seg.start)}s-{math.floor(seg.end)}s | score={seg.score:.2f}"
        )


if __name__ == "__main__":
    main()
