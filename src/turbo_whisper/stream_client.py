"""Cliente de transcripción en streaming (WebSocket).

Abre una conexión con el endpoint WS del servidor (parakeet-server,
/v1/audio/stream), envía audio PCM en vivo y entrega el texto CONFIRMADO
conforme llega. Como el servidor cache-aware solo emite texto ya comprometido
(no hipótesis volátiles), el texto se puede teclear según llega sin tener que
corregir/borrar nada.

Uso:
    sess = StreamingSession(stream_url, language="es",
                            on_text=lambda t, eou: ...,   # fragmento confirmado
                            on_final=lambda t: ...,       # cola final tras EOS
                            on_error=lambda msg: ...)
    sess.start()
    sess.feed_int16(pcm_bytes)   # por cada chunk del micro (int16 mono 16k)
    ...
    sess.stop()                  # envía EOS, espera el final y cierra
"""
import json
import threading

import numpy as np
import websocket  # websocket-client (sync)


class StreamingSession:
    def __init__(self, url: str, language: str = "es",
                 on_text=None, on_final=None, on_error=None):
        # idioma como query (?lang=es) si no viene ya en la URL
        if "lang=" not in url:
            url = url + ("&" if "?" in url else "?") + f"lang={language}"
        self.url = url
        self.on_text = on_text
        self.on_final = on_final
        self.on_error = on_error
        self._ws = None
        self._reader = None
        self._final = threading.Event()
        self._full = []
        self._failed = False  # se marca al primer fallo de envío (pipe roto)

    def start(self) -> None:
        self._ws = websocket.create_connection(self.url, max_size=None, timeout=10)
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        while True:
            try:
                raw = self._ws.recv()
            except Exception:
                break
            if not raw:
                break
            try:
                m = json.loads(raw)
            except (ValueError, TypeError):
                continue
            kind = m.get("type")
            if kind == "chunk":
                text = m.get("text", "")
                if text:
                    self._full.append(text)
                    if self.on_text:
                        self.on_text(text, bool(m.get("eou")))
            elif kind == "final":
                text = m.get("text", "")
                if text:
                    self._full.append(text)
                if self.on_final:
                    self.on_final(text)
                self._final.set()
                break
            elif kind == "error":
                if self.on_error:
                    self.on_error(m.get("msg", "error"))
                self._final.set()
                break

    def feed_int16(self, data: bytes) -> None:
        """Envía un chunk de audio int16 mono 16k como PCM float32."""
        # Si la sesión ya falló (pipe roto), no seguimos alimentando un socket
        # muerto ni re-notificamos: el error se reporta UNA sola vez.
        if not self._ws or self._failed:
            return
        samples = (np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0)
        try:
            self._ws.send_binary(samples.tobytes())
        except Exception as e:
            self._failed = True
            if self.on_error:
                self.on_error(str(e))

    def is_alive(self) -> bool:
        """False una vez que un envío ha fallado (sesión inutilizable)."""
        return self._ws is not None and not self._failed

    def stop(self, wait: float = 2.0) -> str:
        """Envía EOS, espera la cola final y cierra. Devuelve el texto completo."""
        if self._ws:
            try:
                self._ws.send("EOS")
            except Exception:
                pass
            self._final.wait(timeout=wait)
            try:
                self._ws.close()
            except Exception:
                pass
        return self.full_text()

    def full_text(self) -> str:
        return "".join(self._full).strip()
