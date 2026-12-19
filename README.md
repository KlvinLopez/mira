# Mira: miras, presionas, clic

[English](README.en.md)

> **Alfa.** Mira funciona todos los días en una sola computadora, la de quien lo
> escribió. Espera cosas a medio pulir, cambios sin aviso y errores. Si lo
> pruebas, cuéntanos cómo te fue en un issue.

Mira es un mouse con la mirada para Windows. Un rastreador de mirada (eye
tracker) dice a dónde miras y un presentador inalámbrico de diapositivas da los
clics: miras un botón, presionas, y el clic cae ahí. Sin trackpad ni mouse.

Está hecho en Python, sólo con la biblioteca estándar (llama a Windows con
`ctypes`): no instala nada más.

## Qué hace

- **Un anillo** muestra a dónde miras. Se mueve sólo cuando tu vista se asienta,
  y no salta cuando parpadeas.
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
  su pantalla. Mira calibra un mapa para cada pantalla cercana (`--extend`).
- **Apagar tu mirada** con un botón: el rastreador deja de mandarla.
- **Opcional, la voz de [Freefall](https://github.com/walidboulanouar/freefall)**
  (otro proyecto): un botón la enciende y la apaga. Mira no la necesita.

## Probado con

| | |
|---|---|
| Rastreador | Tobii Eye Tracker 5, con Tobii Experience |
| Presentador | Baseus (su receptor USB se llama "Wireless Present") |
| Sistema | Windows 11, Python 3.12 |
| Pantallas | laptop de 17" y dos monitores de 24", a unos 85 cm |

Con el Tobii en un monitor de 24", su error típico fue de unos 16 px (4 mm) en
el centro y del doble o más en las orillas: por eso el imán y la lupa. Otros
presentadores que mandan teclas (casi todos: AvPág, RePág...) deberían servir.
Otros rastreadores necesitan su propio módulo (ver [Otros
rastreadores](#otros-rastreadores)).

## Instalar

1. **Tobii Experience**, la app de Tobii para tu rastreador. Configura en ella
   la pantalla donde está montado y calibra. Mira usa la biblioteca que Tobii
   instala (`C:\Program Files\Tobii\Tobii EyeX\tobii_stream_engine.dll`); no la
   trae consigo.
2. **Python 3.12** de [python.org](https://www.python.org/downloads/) (con el
   lanzador `py`).
3. **Mira:** descarga este repositorio (Code → Download ZIP, o `git clone`).
   No hace falta instalar nada más. Si prefieres el comando `mira`:

   ```powershell
   py -3.12 -m pip install .
   ```

Todos los comandos de abajo se corren desde la carpeta de Mira.

## La primera vez

1. **¿Qué manda tu presentador?** Corre esto y presiona cada botón, también
   manteniéndolo presionado:

   ```powershell
   py -3.12 -m mira --learn
   ```

   Anota el `VID_xxxx&PID_xxxx` que aparece junto a sus teclas y qué tecla manda
   cada botón. Las letras y números de tu teclado no se muestran.
2. **Tus ajustes.** Copia los ajustes a tu carpeta,
   `%USERPROFILE%\.config\mira\mira.toml`, y edítalos ahí. Puedes partir de los
   de fábrica o del ejemplo probado con el Baseus:

   ```powershell
   py -3.12 -m mira --init examples\tobii-et5-baseus.toml
   ```

   Pon `presenter` (el `VID_xxxx&PID_xxxx` de tu receptor) y, en `[buttons]`, qué
   hace cada tecla que manda. Cada opción está explicada en el archivo.
3. **Pruébalo:**

   ```powershell
   py -3.12 -m mira
   ```

   `Ctrl+C` en su ventana lo cierra. Para que también llegue a las ventanas de
   administrador (Administrador de tareas, instaladores), ábrelo con
   `mira.cmd`: Windows pide permiso cada vez.
4. **Otras pantallas (opcional).** Una prueba guiada, en español, calibra cada
   pantalla mirando puntos:

   ```powershell
   py -3.12 -m mira.probar --pantallas
   ```

   O una por una: `py -3.12 -m mira --extend DISPLAY1`. En la pantalla del
   Tobii, mide su error y guarda una corrección sólo si ayuda. Para ver qué
   tanto falla en las esquinas y bordes: `py -3.12 -m mira.orillas`.

Si el Tobii no aparece, revisa que su servicio esté corriendo (para el Eye
Tracker 5 se llama `TobiiIS5LEYETRACKER5`; si el rastreador no estaba
conectado al encender, inícialo como administrador con `Start-Service`).

## Sin rastreador

`tracker = "mouse"` en tus ajustes hace que el mouse haga de mirada. Sirve para
probar el anillo, el imán, la lupa y los botones, o para trabajar en Mira sin
un rastreador. No es una forma de usarlo de verdad.

## Privacidad

- **Tu mirada nunca se guarda ni se envía.** Mira guarda en memoria los últimos
  segundos, para suavizar el anillo, y nada más. Al apagar tu mirada, se borra
  también eso.
- **Lo que sí guarda,** en `%USERPROFILE%\.config\mira\`: tus ajustes
  (`mira.toml`), el mapa de cada pantalla calibrada (`screens.toml`: ocho
  números por pantalla y su error, no los puntos que miraste) y `botones.log`,
  qué hizo cada botón del presentador, nuevo en cada arranque. Nunca lo que
  escribes en tu teclado.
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

Ten en cuenta:

- **No es un dispositivo médico** ni de comunicación aumentativa (CAA).
- Tobii hoy dice que el Eye Tracker 5 es un dispositivo para juegos, no para
  desarrollo, y sus documentos públicos de Stream Engine ya no están en línea.
  Mira sólo lee la mirada de la biblioteca que instala Tobii Experience. Una
  actualización de Tobii podría romperlo o bloquearlo.
- Mira no incluye ningún archivo de Tobii.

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

## Desarrollo

```powershell
py -3.12 -m pip install pytest
py -3.12 -m pytest
```

Las pruebas no necesitan rastreador, presentador ni pantalla: prueban las
decisiones de Mira con datos falsos.

## Licencia

[MIT](LICENSE).
