#!/usr/bin/env bash
# Da permiso al usuario de la sesión para el controlador de luces.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RULE="/etc/udev/rules.d/70-hyperx-quadcast.rules"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Ejecuta: sudo bash $ROOT/scripts/install-udev.sh"
  exit 1
fi

rm -f /etc/udev/rules.d/99-hyperx-quadcast.rules
install -m 644 "$ROOT/packaging/70-hyperx-quadcast.rules" "$RULE"
udevadm control --reload-rules
udevadm trigger --subsystem-match=usb
udevadm trigger --subsystem-match=hidraw
echo "Regla instalada en $RULE."
echo "Desconecta el micrófono y vuelve a conectarlo."
