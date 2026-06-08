#!/usr/bin/env bash
# Bootstrap del CLIENTE turbo-whisper en Fedora (Wayland/GNOME).
#
# Codifica el tuneo que en Linux normalmente descubres a base de errores:
#  - deps de SISTEMA para compilar extensiones C (PyAudio, evdev) y para el
#    micrófono / teclado virtual / integración de escritorio.
#  - venv sobre el Python del SISTEMA (3.14) con --system-site-packages, para
#    que se vean dbus/gi (no se pueden aislar limpiamente; son del SO).
#  - usa `uv` si está instalado (más rápido); si no, cae a python -m venv.
#
# NO instala la transcripción: eso vive en el contenedor ~/parakeet-server.
# Este script es solo la app que graba, lanza el atajo y teclea.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

echo "==> [1/4] Dependencias de sistema (requiere sudo)"
# python3-devel + gcc: compilar PyAudio/evdev (extensiones C).
# portaudio-devel: cabeceras para PyAudio (grabar micro).
# python3-gobject + dbus: integración con GNOME/Wayland (portal, atajos).
# ffmpeg: por si se usa fuera del contenedor.
sudo dnf install -y \
    python3-devel gcc \
    portaudio-devel \
    python3-gobject python3-dbus \
    ffmpeg

echo "==> [2/4] Grupo 'input' + regla udev para /dev/uinput (auto-tecleo)"
if ! id -nG | tr ' ' '\n' | grep -qx input; then
    sudo usermod -aG input "$USER"
    echo "    Te he añadido al grupo 'input'. DEBES cerrar sesión y volver a entrar."
fi
UDEV=/etc/udev/rules.d/99-uinput.rules
if [[ ! -f "$UDEV" ]]; then
    echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' \
        | sudo tee "$UDEV" >/dev/null
    sudo udevadm control --reload-rules && sudo udevadm trigger
    echo "    Regla udev creada."
fi

echo "==> [3/4] Entorno Python (venv sobre el Python del sistema, con system-site-packages)"
# IMPRESCINDIBLE usar /usr/bin/python3.14: es el que tiene dbus/gi del sistema.
# Un Python descargado por uv NO los vería -> por eso fijamos el intérprete.
if command -v uv >/dev/null 2>&1; then
    echo "    Usando uv."
    uv venv --python /usr/bin/python3.14 --system-site-packages .venv
    uv pip install --python .venv/bin/python -e .
else
    echo "    uv no encontrado; usando python -m venv."
    /usr/bin/python3.14 -m venv --system-site-packages .venv
    .venv/bin/pip install -e .
fi

echo "==> [4/4] Comprobación"
.venv/bin/python -c "import dbus, gi, pyaudio, evdev, PyQt6; print('  Imports OK: dbus, gi, pyaudio, evdev, PyQt6')"

cat <<'EOF'

==> Hecho. Siguientes pasos:
    1. Arranca el motor de IA:   cd ~/parakeet-server && ./container.sh up
    2. Si te acabo de añadir al grupo 'input', cierra sesión y vuelve a entrar.
    3. Lanza el cliente:         ~/.local/bin/turbo-whisper-local
    4. Atajo Ctrl+Shift+Space (configurado en GNOME) para dictar.
EOF
