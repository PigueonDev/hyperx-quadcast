# HyperX QuadCast en Linux

Programa para CachyOS y KDE Plasma que controla un HyperX QuadCast 2: el anillo de luz, el volumen del micrófono y el volumen de salida.

## Qué puede hacer cada modelo

El nombre comercial a veces se usa para los dos. El programa mira el identificador USB y muestra los controles que ese aparato acepta.

| Modelo | USB | Luces |
| --- | --- | --- |
| QuadCast S / DuoCast | `0951:171f`, `03f0:0f8b`, `028c`, `048c`, `068c`, `0294`, `0d8b`, `098c` | Color de arriba y de abajo, efectos y brillo. No guarda el color: se mantiene mientras el programa está abierto. |
| QuadCast 2 | `03f0:09af` | Brillo del anillo. El color lo fija el micrófono. |
| QuadCast 2 S | `03f0:02b5` | Color, dos mitades, efectos y guardar el color en el micrófono. |

La perilla del micrófono sigue siendo la ganancia analógica. Los controles de volumen mueven el nivel digital de PipeWire, el mismo que usa el mezclador de Plasma.

En el QuadCast 2 S el color se mantiene mientras el programa sigue abierto, también si lo cierras a la bandeja del sistema. «Guardar en el micrófono» lo deja puesto después de salir.

## Instalar en CachyOS

El QuadCast no necesita un driver aparte: el kernel lo reconoce como micrófono USB (`snd-usb-audio`). Lo que falta es Python con Qt, el acceso USB para las luces y el lanzador. Un solo comando lo instala todo y pide la contraseña cuando hace falta:

```bash
bash scripts/setup-cachyos.sh
```

Hace lo mismo que estos pasos por separado:

```bash
sudo pacman -S --needed pyside6 python-hidapi hidapi libusb usbutils alsa-utils
bash scripts/install.sh
sudo bash scripts/install-udev.sh
```

Desconecta el micrófono y vuelve a conectarlo. Abre **HyperX QuadCast** desde el menú de aplicaciones.

El paquete correcto es `python-hidapi`. `python-hid` es otra biblioteca y este programa no la usa.

La ventana tiene su propio tema oscuro y azul, al estilo de HyperX NGENUITY. Los diálogos del sistema, como el selector de color, usan Breeze si `pyside6` viene de los repositorios.

Si `pactl` no existe, instala la compatibilidad de Pulse que trae PipeWire:

```bash
sudo pacman -S pipewire-pulse libpulse
```

## Uso

Arriba está el micrófono en 3D con el color que tiene puesto. Gira solo; arrástralo para verlo desde otro lado y haz doble clic para volver al frente. Debajo, tres pestañas:

- **Audio** (altavoz). Volumen digital y silencio del micrófono, volumen de la salida del sistema y, si existe, el de los auriculares conectados al micrófono. **Monitoreo del micrófono** es lo que el QuadCast mezcla en esos auriculares (voz, teclado, ruido). En 0% se apaga, y el programa lo vuelve a dejar en el nivel guardado cada vez que el micrófono aparece.
- **Iluminación** (sol). Color, presets, otro color para la mitad de abajo, efecto y brillo. En el QuadCast 2 solo aparece el brillo. En el 2 S, además, «Guardar en el micrófono».
- **Ajustes** (engranaje). Iniciar con la sesión, ocultar en la bandeja, salir y ayuda sobre modelos.

Al cerrar la ventana el programa se queda en la bandeja para no soltar el color. **Ajustes → Salir** o el menú de la bandeja lo cierran de verdad.

Desde una terminal:

```bash
hyperx-quadcast --status
hyperx-quadcast --brightness 40
hyperx-quadcast --mic-volume 80
hyperx-quadcast --audio-volume 50
hyperx-quadcast --mute-mic
hyperx-quadcast --color ff2d3a --save
```

`--color` y `--save` valen para el QuadCast 2 S. En el QuadCast 2 el programa avisa que ese modelo solo acepta brillo.

`--demo s`, `--demo 2` y `--demo 2s` abren la ventana sin enviar nada por USB.

## Permisos

No hace falta ejecutarlo como root. La regla de `scripts/install-udev.sh` deja el `hidraw` del controlador al usuario que tiene la sesión abierta. Si otro programa tiene el micrófono tomado (OpenRGB, por ejemplo), ciérralo antes.

## Si al encender el PC aparece un error

Al iniciar la sesión el programa espera hasta 45 segundos a que el micrófono termine de arrancar y muestra «Conectando» mientras reintenta. Si el QuadCast S no responde, el programa reinicia su conexión USB, que equivale a desconectarlo y volver a conectarlo. Lo hace como mucho dos veces seguidas.

Si queda en «Sin permiso», pulsa **Reparar permiso** en la pestaña de iluminación. Pide tu contraseña y vuelve a aplicar la regla USB sin desconectar nada.

Los errores quedan en `~/.local/state/hyperx-quadcast/hyperx-quadcast.log`.

## Desarrollo

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m pytest
.venv/bin/python -m quadcast
```
