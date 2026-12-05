#!/usr/bin/env bash
# Instalación completa en CachyOS / Arch: dependencias, permiso USB y lanzador.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ "${EUID}" -eq 0 ]]; then
  echo "Ejecútalo como tu usuario normal, sin sudo:"
  echo "  bash $ROOT/scripts/setup-cachyos.sh"
  echo "El script pide la contraseña cuando la necesita."
  exit 1
fi

if ! command -v pacman >/dev/null 2>&1; then
  echo "No encontré pacman. Este script es para CachyOS o Arch."
  exit 1
fi

packages=(pyside6 python-hidapi hidapi libusb usbutils alsa-utils)
if ! command -v pactl >/dev/null 2>&1; then
  packages+=(pipewire-pulse libpulse)
fi

echo "==> 1/3 Instalando dependencias: ${packages[*]}"
sudo pacman -S --needed "${packages[@]}"

echo
echo "==> 2/3 Instalando el permiso USB para las luces"
sudo bash "$ROOT/scripts/install-udev.sh"

echo
echo "==> 3/3 Instalando el programa en el menú de Plasma"
bash "$ROOT/scripts/install.sh"

echo
echo "==> Comprobando el micrófono"
if lsusb | grep -i -E "hyperx|kingston|0951:|03f0:" ; then
  echo "El sistema ve el micrófono por USB."
else
  echo "No veo el QuadCast por USB. Revisa el cable y prueba otro puerto."
fi
if pactl list short sources 2>/dev/null | grep -i quadcast >/dev/null; then
  echo "PipeWire tiene el micrófono como entrada de audio."
else
  echo "PipeWire todavía no muestra el QuadCast como entrada."
fi

echo
echo "Listo. Desconecta el micrófono, vuelve a conectarlo y abre «HyperX QuadCast» desde el menú."
