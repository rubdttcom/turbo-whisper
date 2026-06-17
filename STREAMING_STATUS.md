# Dictado en streaming (en vivo) — turbo-whisper + parakeet-server

Modo de dictado en tiempo real, **configurable** junto al modo batch clásico.
Rama turbo-whisper: `wayland-es-local`. Servidor: repo `parakeet-server` (rama `main`).

## Qué hace

- `mode: "batch"` → graba y teclea al soltar (POST, motor parakeet-cpp q8_0). Como siempre.
- `mode: "streaming"` → dicta en vivo: envía el audio por WebSocket y teclea el texto
  **confirmado** conforme llega (servidor cache-aware Nemotron). El texto es inmutable
  (solo se emite lo ya comprometido) → se teclea sin borrar ni corregir.

```
turbo-whisper                              parakeet-server (contenedor, iGPU/Vulkan)
  Ctrl+Shift+Space → /toggle
  ├─ batch     → POST /v1/audio/transcriptions → parakeet-cpp (q8_0)
  └─ streaming → WS   /v1/audio/stream          → Nemotron streaming
```

## Configuración

`~/.config/turbo-whisper/config.json`:
- `mode`: `"batch"` | `"streaming"`
- `stream_url`: `ws://localhost:8000/v1/audio/stream`

Servidor (quadlet `parakeet.container`):
- `PARAKEET_ENGINE=parakeet-cpp` (batch) — `sherpa` para volver a ONNX int8 CPU.
- `PARAKEET_STREAM_GGUF=/models/parakeet-cpp/nemotron-3.5-asr-streaming-0.6b-q8_0.gguf`
  (vacío = streaming desactivado).

Cambiar de modo = editar config + `systemctl --user restart turbo-whisper.service`.

## Notas de diseño (Wayland) — por qué está así

- **Sin ventana en streaming**: en este GNOME/Wayland cualquier toplevel Qt visible roba
  el foco del teclado y las pulsaciones inyectadas por evdev no llegarían al editor
  (`Qt.Tool` se ve pero roba foco; `Qt.ToolTip` no roba pero no se renderiza). Por eso el
  modo streaming no muestra el orbe.
- **Indicador = icono de bandeja** (se pone rojo al dictar; tooltip "🎙 dictando…").
  Requiere la extensión GNOME **AppIndicator** (`appindicatorsupport@rgcjonas.gmail.com`);
  sin ella GNOME no pinta iconos de bandeja de apps. Hay fallback a notificación solo si
  no se detecta bandeja.
- **Modificadores liberados antes de teclear** (`Typer._clear_modifiers`): evita que el
  Ctrl+Shift del atajo se combine con las letras inyectadas y dispare atajos (Ctrl+O…).
- **Streaming NO copia al portapapeles ni notifica al terminar**: el texto ya se tecleó.

## Caveat de precisión

El modelo streaming (Nemotron) es algo MENOS preciso que el batch (parakeet q8): en
frases largas pueden reaparecer errores tipo "ahogar"/"hogar". Para dictado crítico, batch.

## Ficheros

**turbo-whisper**: `config.py` (mode/stream_url), `recorder.py` (frame_callback),
`stream_client.py` (cliente WS), `main.py` (_start_streaming, branches, indicador de
bandeja), `typer.py` (_clear_modifiers), `pyproject.toml` (websocket-client).

**parakeet-server**: `server.py` (WS /v1/audio/stream + StreamingModel Nemotron),
`requirements.txt` (flask-sock), `Containerfile`/`parakeet.container`/`container.sh`
(PARAKEET_STREAM_GGUF), `download-model.sh` (baja el GGUF de Nemotron),
`prototype/` (servidor + clientes de prueba de streaming, standalone).
