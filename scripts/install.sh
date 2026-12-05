#!/usr/bin/env bash
# Instala el lanzador en el menú de KDE Plasma del usuario actual.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

missing=0
for required in \
  quadcast/__main__.py \
  quadcast/ui.py \
  quadcast/assets/icon.svg \
  packaging/70-hyperx-quadcast.rules \
  requirements.txt
do
  if [[ ! -f "$ROOT/$required" ]]; then
    echo "Falta $required"
    missing=1
  fi
done
if [[ "$missing" -eq 1 ]]; then
  echo "La carpeta $ROOT está incompleta. No alcanza con copiar solo los scripts."
  echo "Descomprime hyperx-quadcast.tar.gz entero y vuelve a ejecutar este archivo desde ahí."
  exit 1
fi

if python3 -c "import PySide6, hid" >/dev/null 2>&1; then
  PY="$(readlink -f "$(command -v python3)")"
elif command -v pacman >/dev/null 2>&1; then
  echo "Faltan dependencias. En CachyOS instálalas y vuelve a ejecutar este script:"
  echo "  sudo pacman -S pyside6 python-hidapi hidapi"
  exit 1
else
  python3 -m venv "$ROOT/.venv"
  "$ROOT/.venv/bin/pip" install -r "$ROOT/requirements.txt"
  PY="$ROOT/.venv/bin/python"
fi

mkdir -p \
  "$HOME/.local/bin" \
  "$HOME/.local/share/applications" \
  "$HOME/.local/share/icons/hicolor/scalable/apps"

cat > "$HOME/.local/bin/hyperx-quadcast" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="$ROOT\${PYTHONPATH:+:\$PYTHONPATH}"
cd "$ROOT"
exec "$PY" -m quadcast "\$@"
EOF
chmod 755 "$HOME/.local/bin/hyperx-quadcast"

install -m 644 "$ROOT/quadcast/assets/icon.svg" \
  "$HOME/.local/share/icons/hicolor/scalable/apps/hyperx-quadcast.svg"

cat > "$HOME/.local/share/applications/hyperx-quadcast.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=HyperX QuadCast
GenericName=Control del micrófono
Comment=Luces y volumen del HyperX QuadCast
Exec=$HOME/.local/bin/hyperx-quadcast
Icon=hyperx-quadcast
Terminal=false
Categories=AudioVideo;Audio;Mixer;Settings;
Keywords=hyperx;quadcast;microfono;micrófono;rgb;volumen;pipewire;kde;
StartupWMClass=hyperx-quadcast
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
fi

echo "Listo. Abre «HyperX QuadCast» desde el menú de aplicaciones de Plasma."
echo "Si las luces responden «sin permiso», instala la regla USB:"
echo "  sudo $ROOT/scripts/install-udev.sh"
echo "y vuelve a conectar el micrófono."
