"""Audio recording functionality."""

import io
import subprocess
import sys
import threading
import wave
from collections import deque

import numpy as np
import pyaudio

from .config import Config

# El campo de tamaño de la cabecera RIFF es de 32 bits: por encima de 4 GiB de
# PCM el WAV ya no se puede serializar y wave.close() revienta con struct.error,
# dejando el buffer retenido para siempre. Cortamos muy por debajo de ese límite
# (una hora de dictado a 16 kHz/16 bit mono son ~115 MB) para que una grabación
# que se quede colgada no se coma la RAM ni rompa stop().
_MAX_BUFFERED_SECONDS = 3600


def get_pipewire_sources() -> list[dict]:
    """Get PipeWire audio input sources with friendly names."""
    try:
        result = subprocess.run(
            ["pactl", "list", "sources"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            return []

        sources = []
        current = {}

        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith("Source #"):
                if current and current.get("is_input"):
                    sources.append(current)
                current = {"id": line.split("#")[1]}
            elif line.startswith("Name:"):
                current["name"] = line.split(":", 1)[1].strip()
            elif line.startswith("Description:"):
                desc = line.split(":", 1)[1].strip()
                current["description"] = desc
                current["is_input"] = (
                    "alsa_input" in current.get("name", "") and "Monitor" not in desc
                )

        if current and current.get("is_input"):
            sources.append(current)

        return sources
    except Exception:
        return []


class AudioRecorder:
    """Records audio from microphone with level monitoring."""

    def __init__(self, config: Config):
        self.config = config
        self.audio = pyaudio.PyAudio()
        self.stream = None
        self.frames: list[bytes] = []
        self.is_recording = False
        self.level_callback = None
        self.frame_callback = None
        self._actual_sample_rate = config.sample_rate
        self.waveform_buffer = deque(maxlen=100)
        self._record_thread = None
        self._keep_frames = True
        self._frames_bytes = 0
        self._buffer_full = False

    def get_input_devices(self) -> list[dict]:
        """Get list of available input devices."""
        # Try PipeWire first (Linux)
        if sys.platform.startswith("linux"):
            pw_sources = get_pipewire_sources()
            if pw_sources:
                return [
                    {
                        "index": src["id"],
                        "name": src["description"],
                        "pipewire_name": src["name"],
                        "channels": 2,
                        "sample_rate": 48000,
                    }
                    for src in pw_sources
                ]

        # Fallback to PyAudio
        devices = []
        for i in range(self.audio.get_device_count()):
            try:
                info = self.audio.get_device_info_by_index(i)
                if info["maxInputChannels"] > 0:
                    devices.append(
                        {
                            "index": i,
                            "name": info["name"],
                            "channels": info["maxInputChannels"],
                            "sample_rate": int(info["defaultSampleRate"]),
                        }
                    )
            except Exception:
                pass
        return devices

    def start(self, level_callback=None, frame_callback=None, keep_frames: bool = True) -> None:
        """Start recording audio.

        level_callback(level, waveform_buffer): para la animación del orbe.
        frame_callback(data: bytes): se llama con cada chunk crudo (int16 mono
            16 kHz) según se captura — usado por el modo streaming para enviar
            el audio en vivo. El batch lo ignora (None).
        keep_frames: acumular el PCM para devolverlo como WAV en stop(). El
            streaming ya despacha el audio por frame_callback y nunca lee ese
            buffer, así que no debe pagar su memoria.
        """
        if self.is_recording:
            return

        self.level_callback = level_callback
        self.frame_callback = frame_callback
        self.frames = []
        self._frames_bytes = 0
        self._keep_frames = keep_frames
        self._buffer_full = False
        self.is_recording = True

        # Use simple defaults - let PyAudio/PipeWire handle device routing
        self.stream = self.audio.open(
            format=pyaudio.paInt16,
            channels=self.config.channels,
            rate=self.config.sample_rate,
            input=True,
            frames_per_buffer=self.config.chunk_size,
        )

        self._record_thread = threading.Thread(target=self._record_loop, daemon=True)
        self._record_thread.start()

    def _record_loop(self) -> None:
        """Recording loop."""
        frame_count = 0
        while self.is_recording and self.stream:
            try:
                data = self.stream.read(self.config.chunk_size, exception_on_overflow=False)
                if self._keep_frames:
                    self._buffer_frame(data)
                frame_count += 1

                if self.frame_callback:
                    self.frame_callback(data)

                audio_data = np.frombuffer(data, dtype=np.int16)
                level = np.abs(audio_data).mean() / 32768.0

                self.waveform_buffer.append(level)

                if self.level_callback:
                    self.level_callback(level, list(self.waveform_buffer))

            except Exception as e:
                print(f"Recording error: {e}")
                break

    def _max_buffer_bytes(self) -> int:
        sample_width = self.audio.get_sample_size(pyaudio.paInt16)
        return _MAX_BUFFERED_SECONDS * self._actual_sample_rate * self.config.channels * sample_width

    def _buffer_frame(self, data: bytes) -> None:
        """Acumula el PCM del modo batch con un techo duro de memoria."""
        if self._frames_bytes + len(data) > self._max_buffer_bytes():
            if not self._buffer_full:
                self._buffer_full = True
                print(
                    f"Recording buffer full ({_MAX_BUFFERED_SECONDS}s): "
                    "el audio posterior se descarta",
                    flush=True,
                )
            return
        self.frames.append(data)
        self._frames_bytes += len(data)

    def stop(self, encode: bool = True) -> bytes:
        """Para la captura y devuelve el WAV; b"" si encode=False.

        encode=False es para los caminos que descartan el audio (streaming, que
        ya lo ha enviado en vivo, y la cancelación): serializar allí el WAV solo
        gastaba memoria y era el único paso capaz de fallar.
        """
        self.is_recording = False

        if self._record_thread:
            self._record_thread.join(timeout=1.0)

        if self.stream:
            self.stream.stop_stream()
            self.stream.close()
            self.stream = None

        try:
            if not encode:
                return b""

            wav_buffer = io.BytesIO()
            with wave.open(wav_buffer, "wb") as wf:
                wf.setnchannels(self.config.channels)
                wf.setsampwidth(self.audio.get_sample_size(pyaudio.paInt16))
                wf.setframerate(self._actual_sample_rate)
                wf.writeframes(b"".join(self.frames))

            return wav_buffer.getvalue()
        finally:
            # Liberar siempre: un buffer que sobrevive a un stop() fallido se
            # queda retenido hasta reiniciar el proceso.
            self.frames = []
            self._frames_bytes = 0

    def cleanup(self) -> None:
        """Clean up audio resources."""
        self.is_recording = False
        if self.stream:
            self.stream.close()
        self.frames = []
        self._frames_bytes = 0
        self.audio.terminate()
