# Twitch Viral Cutter

App em Python para transformar vídeos da Twitch em cortes verticais para TikTok/Reels/Shorts com:

- seleção automática de trechos mais “quentes” (heurística por energia de áudio);
- formato 9:16 (1080x1920);
- efeitos visuais simples;
- legenda automática (opcional) com Whisper.

## Requisitos

- Python 3.10+
- `ffmpeg` e `ffprobe` no PATH
- `yt-dlp` (opcional, apenas para baixar vídeos por URL)
- `whisper` (opcional, para gerar legendas)

## Uso rápido

```bash
python viral_cutter.py \
  --input "https://www.twitch.tv/videos/SEU_VIDEO_ID" \
  --output-dir output \
  --clips 3 \
  --clip-duration 35 \
  --stride 15 \
  --effect zoom_punch \
  --captions \
  --language pt
```

### Entrada local

```bash
python viral_cutter.py --input ./minha_live.mp4 --captions --language pt
```

## Como funciona

1. Faz download do vídeo se a entrada for URL.
2. Divide o vídeo em janelas e mede volume médio/pico via `volumedetect`.
3. Seleciona janelas com maior score e sem sobreposição.
4. Renderiza cada corte no formato vertical com efeitos.
5. (Opcional) Transcreve com Whisper e incorpora legenda.

## Observações

- O método de “viralidade” é heurístico e simples (áudio + dinâmica). Para um produto avançado, recomendo adicionar detecção de kills/highlights por visão computacional, análise de chat e ranking por LLM.
- O script gera uma pasta `output/` com os vídeos finais e `_work/` com artefatos temporários.
