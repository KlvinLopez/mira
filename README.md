# Mira: miras, presionas, clic

[English](README.en.md)

> **Alfa.** Mira se usa todos los días, pero en pocas computadoras. Espera cosas
> a medio pulir, cambios sin aviso y errores. Si lo pruebas, [cuéntanos cómo te
> fue](https://github.com/KlvinLopez/mira/issues/new/choose): cada reporte ayuda.

Mira es un mouse con la mirada para Windows. Un rastreador de mirada (eye
tracker) dice a dónde miras y un presentador inalámbrico de diapositivas da los
clics: miras un botón, presionas, y el clic cae ahí. Sin trackpad ni mouse.

![El asistente de Mira: tus pantallas](assets/asistente-pantallas.png)

## Instalar

Abre **PowerShell** (no hace falta administrador) y pega:

```powershell
irm https://raw.githubusercontent.com/KlvinLopez/mira/main/install.ps1 | iex
```

El instalador:

1. Busca Python 3.12 o más nuevo, de 64 bits. Si no lo tienes, te ofrece
   instalarlo con `winget`, sólo para tu usuario.
2. Descarga Mira de su [versión en GitHub](https://github.com/KlvinLopez/mira/releases)
   y revisa su SHA-256 contra `SHA256SUMS` antes de instalar nada.
3. Lo instala en `%LOCALAPPDATA%\Programs\Mira`, con su propio entorno de
   Python, y lo agrega al menú Inicio y a Configuración > Aplicaciones.
4. Abre el **asistente**, en español o inglés.

¿Prefieres leerlo antes de correrlo? Es [`install.ps1`](install.ps1), en este
repositorio. Para actualizar, corre la misma línea otra vez.

**Antes necesitas:**

- **Windows 10 u 11**, de 64 bits.
- **Un rastreador de mirada Tobii** con **Tobii Experience**, su app. Configura
  en ella la pantalla donde está montado y calibra. Mira usa la biblioteca que
  instala Tobii Experience; no trae ningún archivo de Tobii.
- **Un presentador inalámbrico de diapositivas** para los clics. Puedes
  agregarlo después, y sin él Mira ya muestra tu mirada.

### Instalar con un agente de IA

Puedes pedirle a un agente de programación (Claude Code, Codex, Cursor...) que
instale Mira. El agente puede descargarlo e instalarlo; la configuración es
tuya, porque se hace con tus ojos y tu presentador.

Pasos para el agente:

```powershell
irm https://raw.githubusercontent.com/KlvinLopez/mira/main/install.ps1 | iex
# o, desde el código, sin instalar:
git clone https://github.com/KlvinLopez/mira; cd mira; py -3.12 -m mira.setup
```

Pasos para ti, en el asistente que se abre: elige tu idioma, mira al centro de
tu pantalla mientras revisa el rastreador, haz clic en la pantalla donde está
montado y presiona los botones de tu presentador cuando te lo pida.

## El asistente

El asistente se abre al terminar de instalar, y después desde el menú Inicio:
**Configurar Mira**. Son seis pasos, de unos minutos:

1. **Idioma:** español o inglés. Mira entero lo usa después.
2. **Rastreador:** revisa que Tobii Experience esté instalado, que el
   rastreador esté conectado y que vea tus ojos. Sin rastreador, puedes probar
   Mira con el mouse.
3. **Pantallas:** un mapa de tus pantallas, con un punto donde miras. Haz clic
   en la del rastreador. Las otras se pueden calibrar con un mapa (cada una se
   pone negra y miras 12 puntos).
4. **Presentador:** el Baseus ya está listo; con otro, presionas cada botón y el
   asistente aprende qué manda. Luego eliges qué hace cada uno.
5. **Opciones:** la lupa en las orillas, el imán, el anillo y la voz de
   Freefall.
6. **Listo:** guarda tus ajustes (si ya tenías, guarda una copia del archivo
   anterior) y abre Mira, como administrador o la prueba guiada.

![El asistente de Mira: tu presentador](assets/asistente-presentador.png)

## Usarlo

Menú Inicio > **Mira**. Mira el botón que quieres y presiona el principal del
presentador. `Ctrl+C` en la ventana de Mira lo cierra.

| En el menú Inicio | Qué hace |
|---|---|
| Mira | Tu mirada apunta, el presentador hace clic. |
| Mira (administrador) | Igual, y también en ventanas de administrador (Administrador de tareas, instaladores). Windows pide permiso cada vez. |
| Configurar Mira | El asistente. |
| Prueba guiada de Mira | Prueba los botones, calibra cada pantalla y prueba Mira funcionando. |
| Desinstalar Mira | Quita Mira; tus ajustes se quedan. |

## Qué hace

- **Un anillo** muestra a dónde miras. Se mueve sólo cuando tu vista se asienta,
  y no salta cuando parpadeas. Puede ser sólo un destello donde cae cada clic.
- **Clic izquierdo y derecho** con los botones del presentador, donde miras.
  Sólo las teclas del presentador hacen clic: las mismas teclas en tu teclado
  siguen funcionando como siempre.
- **El imán:** el clic cae en el centro del botón, pestaña o ícono chico más
  cercano a tu mirada (con UI Automation de Windows). Buena parte de los clics
  que fallarían por unos milímetros caen bien.
- **La lupa:** amplía lo que rodea tu mirada en el centro de la pantalla, donde
  el rastreador atina mejor; el clic sobre la lupa cae en el punto real. Se abre
  con un botón, o sola si miras quieto una orilla de la pantalla. Una X grande
  la cierra.
- **Desplazar:** dos botones bajan y suben la página que miras; mantenidos,
  siguen; dos toques, hasta el final o el principio.
- **Varias pantallas:** el Tobii sigue reportando tu mirada un poco más allá de
  su pantalla. Mira calibra un mapa para cada pantalla cercana.
- **Apagar tu mirada** con un botón: el rastreador deja de mandarla.
- **Opcional, la voz de [Freefall](https://github.com/walidboulanouar/freefall)**
  (otro proyecto): un botón la enciende y la apaga. Mira no la necesita.

## Probado con

| | |
|---|---|
| Rastreador | Tobii Eye Tracker 5, con Tobii Experience |
| Presentador | Baseus (su receptor USB se llama "Wireless Present") |
| Sistema | Windows 11, Python 3.12 |

Con el Tobii montado en un monitor de 24", su error típico fue de unos 16 px
(4 mm) en el centro y del doble o más en las orillas: por eso el imán y la
lupa. Otros presentadores que mandan teclas (casi todos: AvPág, RePág...)
deberían servir; el asistente aprende las suyas. Otros rastreadores necesitan
su propio módulo (ver [Otros rastreadores](#otros-rastreadores)).

## Sin rastreador

En el asistente, **"No tengo rastreador: probar con el mouse"**, o
`tracker = "mouse"` en tus ajustes: el mouse hace de mirada. Sirve para probar
el anillo, el imán, la lupa y los botones, o para trabajar en Mira sin un
rastreador. No es una forma de usarlo de verdad.

## Ajustes a mano

Todo lo del asistente está en `%USERPROFILE%\.config\mira\mira.toml`, con cada
opción explicada en el archivo, y hay más: tiempos, tamaños, qué orillas abren
la lupa. Edítalo con cualquier editor de texto; Mira lo lee al arrancar.

También hay herramientas de línea de comandos. Con el instalador están en
`%LOCALAPPDATA%\Programs\Mira\venv\Scripts\`; desde el código, cambia `mira`
por `py -3.12 -m mira`:

```powershell
$mira = "$env:LOCALAPPDATA\Programs\Mira\venv\Scripts"
& "$mira\mira.exe" --learn
```

| Comando | Qué hace |
|---|---|
| `mira --learn` | Muestra qué tecla manda cada botón de tu presentador, y su `VID_xxxx&PID_xxxx`. Las letras y números de tu teclado no se muestran. |
| `mira --init` | Escribe los ajustes de fábrica en tu carpeta, en tu idioma (`language`). Desde el código, `--init examples\tobii-et5-baseus.toml` parte del ejemplo probado con el Baseus. |
| `mira --extend DISPLAY1` | Calibra el mapa de una pantalla. |
| `mira-probar --pantallas` | La prueba guiada de pantallas (`mira-test --screens` es lo mismo). |
| `mira-orillas` | Mide qué tanto falla el rastreador en las esquinas y bordes (`mira-edges`). |

Si el Tobii no aparece, revisa que su servicio esté corriendo (para el Eye
Tracker 5 se llama `TobiiIS5LEYETRACKER5`; si el rastreador no estaba
conectado al encender, inícialo como administrador con `Start-Service`).

## Privacidad

- **Tu mirada nunca se guarda ni se envía.** Mira guarda en memoria los últimos
  segundos, para suavizar el anillo, y nada más. Al apagar tu mirada, se borra
  también eso. Mira no abre ninguna conexión de red.
- **Lo que sí guarda,** en `%USERPROFILE%\.config\mira\`:
  - tus ajustes (`mira.toml`);
  - el mapa de cada pantalla calibrada (`screens.toml`). Se calcula con lo que
    miraste al calibrar, pero sólo guarda el resultado: ocho números por
    pantalla y su error, no los puntos que miraste;
  - `botones.log`: qué hizo cada botón del presentador, nuevo en cada arranque.
    Nunca dónde miras ni lo que escribes en tu teclado.
- **La lupa** copia un pedazo de tu pantalla sólo en memoria, mientras está
  abierta.
- **La voz de Freefall,** si la activas, manda lo que oye al modelo que
  configures en Freefall. Eso es de Freefall, no de Mira.

## Tobii y sus términos

Mira no es de Tobii ni está respaldado por Tobii. Usa tu propio Tobii
Experience y abre el rastreador para **uso interactivo**: tu mirada mueve el
puntero, y nada se guarda ni se transmite. Eso es lo que la [licencia de
usuario de Tobii](https://gaming.tobii.com/tobii-eye-tracking-end-user-license-use-agreement/)
permite con los rastreadores de consumo. Guardar o transmitir la mirada (para
investigación, análisis o transmitirla en vivo) requiere un acuerdo aparte con
Tobii. Si haces tu propia versión, no guardes la mirada, no la mandes a otro
lado y no la ofrezcas a otros programas.

**De dónde salen las declaraciones de `mira/tobii.py`:** cada función,
estructura, tipo de callback y constante es la de los encabezados públicos de
Stream Engine 4.x de Tobii (`tobii.h`, `tobii_streams.h`, `tobii_config.h`),
escrita otra vez para `ctypes`. No se sacó nada de la biblioteca (DLL) misma, y
Mira no incluye ningún encabezado ni archivo de Tobii: carga la biblioteca que
instaló Tobii Experience.

Ten en cuenta:

- **No es un dispositivo médico** ni de comunicación aumentativa (CAA).
- Tobii hoy dice que el Eye Tracker 5 es un dispositivo para juegos, no para
  desarrollo, y sus documentos públicos de Stream Engine ya no están en línea.
  Una actualización de Tobii podría romper Mira o bloquearlo.

## Otros rastreadores

Sólo `mira/tobii.py` habla con el rastreador. Lo demás lee la mirada por una
interfaz pequeña, `GazeSource` en [`mira/gaze.py`](mira/gaze.py): conectar,
pausar, y muestras con su hora y su punto x, y en el área de la pantalla del
rastreador (de 0 a 1). Para agregar otro rastreador, escribe una subclase (ver
`mira/mouse.py`, el ejemplo más chico) y ponla en tus ajustes:

```toml
tracker = "mi_paquete.mi_modulo:MiRastreador"
```

## Limitaciones conocidas

- Sólo Windows, y sólo probado con un Tobii Eye Tracker 5.
- El Baseus avisa de cada botón al soltarlo, así que "mantener para apuntar" no
  funciona con él. Sus pulsaciones largas mandan otras teclas (B, Shift+F5,
  Alt+Tab), que Mira puede usar como botones aparte.
- Con el Tobii acostado bajo una pantalla, las pantallas de al lado se alcanzan
  con un mapa (menos preciso); una pantalla vertical al lado casi no. Girado 90°
  el Tobii no ve los ojos.
- Si mueves mucho la cabeza o el rastreador, hay que volver a calibrar.
- Como administrador, Windows pide permiso cada vez que lo abres.

## Desinstalar

Configuración > Aplicaciones > **Mira**, o menú Inicio > **Desinstalar Mira**.
Tus ajustes se quedan en `%USERPROFILE%\.config\mira`; para borrarlos también:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/KlvinLopez/mira/main/install.ps1))) -Uninstall -Purge
```

## Contribuir

Lo que más ayuda ahora es saber cómo le fue a Mira en otras computadoras: qué
rastreador, qué presentador, cuántas pantallas y qué falló. Abre un
[issue](https://github.com/KlvinLopez/mira/issues/new/choose) con la plantilla
"Cómo te fue". Los cambios de código son bienvenidos con sus pruebas.

```powershell
git clone https://github.com/KlvinLopez/mira; cd mira
py -3.12 -m pip install pytest
py -3.12 -m pytest
```

Las pruebas no necesitan rastreador, presentador ni pantalla: prueban las
decisiones de Mira con datos falsos. Mira usa sólo la biblioteca estándar de
Python (llama a Windows con `ctypes`). Los textos van en pares
`tr("español", "English")` (ver [`mira/i18n.py`](mira/i18n.py)).

Una versión nueva sale de una etiqueta `vX.Y.Z`: GitHub Actions corre las
pruebas, construye el paquete, calcula `SHA256SUMS` y publica la versión que
descarga el instalador.

## Licencia

[MIT](LICENSE).
