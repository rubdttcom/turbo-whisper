#!/usr/bin/env bash
# Bootstrap COMPLETO del cliente turbo-whisper en Fedora (Wayland/GNOME).
#
# Deja el dictado local en español listo de una pasada. Codifica todo lo que
# normalmente se monta a mano y se descubre a base de errores:
#  - deps de SISTEMA para compilar extensiones C (PyAudio, evdev) y para el
#    micrófono / teclado virtual / integración de escritorio.
#  - venv sobre el Python del SISTEMA (3.14) con --system-site-packages (dbus/gi
#    son del SO y no se aíslan limpiamente). Usa `uv` si está, si no `venv`.
#  - config.json apuntando al motor local.
#  - atajo de reserva de GNOME (Ctrl+Shift+Space -> /toggle por HTTP);
#    el push-to-talk (Ctrl derecho) lo gestiona la app leyendo /dev/input.
#  - lanzador + servicio systemd de usuario (arranque automático).
#
# NO instala la transcripción: eso vive en https://github.com/rubdttcom/parakeet-server
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

echo "==> [1/6] Dependencias de sistema (requiere sudo)"
# python3-devel + gcc: compilar PyAudio/evdev (extensiones C).
# portaudio-devel: cabeceras para PyAudio (grabar micro).
# python3-gobject + dbus: integración con GNOME/Wayland (portal, atajos).
# ffmpeg + curl: audio y el toggle del atajo.
sudo dnf install -y \
    python3-devel gcc \
    portaudio-devel \
    python3-gobject python3-dbus \
    ffmpeg curl

echo "==> [2/6] Grupo 'input' + regla udev para /dev/uinput (auto-tecleo)"
RELOGIN=0
if ! id -nG | tr ' ' '\n' | grep -qx input; then
    sudo usermod -aG input "$USER"
    RELOGIN=1
    echo "    Añadido al grupo 'input'. DEBES cerrar sesión y volver a entrar."
fi
UDEV=/etc/udev/rules.d/99-uinput.rules
if [[ ! -f "$UDEV" ]]; then
    echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' \
        | sudo tee "$UDEV" >/dev/null
    sudo udevadm control --reload-rules && sudo udevadm trigger
    echo "    Regla udev creada."
fi

echo "==> [3/6] Entorno Python (venv sobre el Python del sistema, system-site-packages)"
# IMPRESCINDIBLE /usr/bin/python3.14: es el que tiene dbus/gi del sistema.
if command -v uv >/dev/null 2>&1; then
    echo "    Usando uv."
    uv venv --python /usr/bin/python3.14 --system-site-packages .venv
    uv pip install --python .venv/bin/python -e .
else
    echo "    uv no encontrado; usando python -m venv."
    /usr/bin/python3.14 -m venv --system-site-packages .venv
    .venv/bin/pip install -e .
fi
.venv/bin/python -c "import dbus, gi, pyaudio, evdev, PyQt6; print('    Imports OK')"

echo "==> [4/6] Configuración (~/.config/turbo-whisper/config.json)"
CFG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/turbo-whisper"
CFG="$CFG_DIR/config.json"
mkdir -p "$CFG_DIR"
if [[ -f "$CFG" ]]; then
    echo "    Ya existe, no lo toco: $CFG"
else
    cat > "$CFG" <<'JSON'
{
  "api_url": "http://localhost:8000/v1/audio/transcriptions",
  "language": "es",
  "claude_integration": false,
  "hotkey": ["ctrl_r"],
  "push_to_talk": true
}
JSON
    echo "    Creado $CFG (motor local en :8000, idioma es, push-to-talk con Ctrl derecho)."
fi

echo "==> [5/6] Lanzador + atajo de reserva de GNOME"
# Lanzador en ~/.local/bin
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/turbo-whisper-local" <<EOF
#!/usr/bin/env bash
exec "$DIR/.venv/bin/turbo-whisper" "\$@"
EOF
chmod +x "$HOME/.local/bin/turbo-whisper-local"

# Atajo nativo de GNOME -> dispara /toggle por HTTP. Reserva de pulsar-para-
# arrancar/parar: el push-to-talk lo gestiona la app leyendo /dev/input.
if command -v gsettings >/dev/null 2>&1; then
    S=org.gnome.settings-daemon.plugins.media-keys
    P=/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/turbo-whisper/
    existing=$(gsettings get $S custom-keybindings 2>/dev/null || echo "@as []")
    if [[ "$existing" != *"$P"* ]]; then
        if [[ "$existing" == "@as []" || "$existing" == "[]" ]]; then
            new="['$P']"
        else
            new="${existing%]}, '$P']"   # añade sin pisar tus otros atajos
        fi
        gsettings set $S custom-keybindings "$new"
    fi
    gsettings set $S.custom-keybinding:$P name "Turbo Whisper" 2>/dev/null || true
    gsettings set $S.custom-keybinding:$P command "curl -s -X POST http://localhost:7878/toggle" 2>/dev/null || true
    gsettings set $S.custom-keybinding:$P binding "<Control><Shift>space" 2>/dev/null || true
    echo "    Atajo de reserva Ctrl+Shift+Space configurado en GNOME."
else
    echo "    gsettings no disponible (¿no es GNOME?); configura el atajo a mano:"
    echo "      Ctrl+Shift+Space -> curl -s -X POST http://localhost:7878/toggle"
fi

echo "==> [6/6] Servicio systemd de usuario (arranque automático)"
UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/turbo-whisper.service" <<EOF
[Unit]
Description=Turbo Whisper voice dictation client
After=graphical-session.target
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart=$DIR/.venv/bin/turbo-whisper
Restart=on-failure
RestartSec=3
Environment=WAYLAND_DISPLAY=wayland-0
Environment=DISPLAY=:0

[Install]
WantedBy=graphical-session.target
EOF
systemctl --user daemon-reload
systemctl --user enable turbo-whisper.service >/dev/null 2>&1 || true
echo "    Servicio habilitado (arranca al iniciar sesión)."

echo
echo "==> ¡Hecho! Para usarlo:"
echo "    1. Arranca el motor:  git clone https://github.com/rubdttcom/parakeet-server"
echo "                          cd parakeet-server && ./download-model.sh && ./container.sh up"
if [[ "$RELOGIN" == "1" ]]; then
    echo "    2. Cierra sesión y vuelve a entrar (grupo 'input' para el auto-tecleo)."
    echo "       El cliente arrancará solo; o lánzalo ya con: turbo-whisper-local"
else
    echo "    2. Lanza el cliente:  systemctl --user start turbo-whisper   (o: turbo-whisper-local)"
fi
echo "    3. Pulsa Ctrl+Shift+Space y dicta."
