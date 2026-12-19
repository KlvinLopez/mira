"""Mira's guided test: the presenter's buttons, calibrating each screen, and your keyboard.

Run:  python -m mira.probar
      python -m mira.probar --screens   (only calibrate; --pantallas works too)
Before each step it says what to do and waits for your Enter. It works with the tracker on any
screen: it starts with that one and, at the end, compares how far it reached on each.
What it measures is only shown in this window; each screen's map is saved (extend.py), never your gaze.
It speaks the language set in mira.toml (language = "auto", "es" or "en").
"""

from __future__ import annotations

import argparse
import msvcrt
import sys
import time
from . import app, calibrate, i18n, keys, paths, rawkeys, screens, win
from .gaze import GazeError, GazeSource, open_source
from .i18n import tr

# Los botones del presentador, en el orden en que se prueban: (español, inglés).
BOTONES = (("PRINCIPAL", "MAIN"), ("RETROCESO", "BACK"), ("CASA", "HOME"), ("SUBIR VOLUMEN", "VOLUME UP"),
           ("BAJAR VOLUMEN", "VOLUME DOWN"))
QUIET_S = 1.5  # sin teclas por este tiempo después de un botón: pasa al siguiente
WAIT_S = 15.0  # si un botón no manda nada en este tiempo, pasa al siguiente
VER_S = 4.0  # «¿te ve?»: cuánto mide en cada pantalla


def como_calibrar() -> str:
    """How a calibration goes, told before each screen."""
    return tr("""   Esa pantalla se pone negra con un marco verde, para que la ubiques.
   Luego aparecen los puntos, uno por uno, como un anillo naranja:
     - mira el centro del punto; el anillo se llena de verde mientras tu vista está quieta;
     - si se vacía, tu vista se movió o el rastreador te perdió; parpadear no lo vacía;
     - lleno, se pone todo verde y pasa solo al siguiente. El primero te da más tiempo.
   Son 12 puntos. Si uno no se llena en unos segundos, queda perdido y sigue.""",
              """   That screen turns black with a green frame, so you can find it.
   Then the dots appear one by one, as an amber ring:
     - look at the middle of the dot; the ring fills with green while your eyes hold still;
     - if it empties, your eyes moved or the tracker lost you; blinking does not empty it;
     - once full, it turns all green and the next one comes. The first one gives you more time.
   There are 12 dots. If one does not fill in a few seconds, it is lost and the test goes on.""")


def nombre(s: screens.Screen) -> str:
    """"la pantalla principal (DISPLAY1)", "the vertical screen (DISPLAY3)"..."""
    if s.primary:
        return tr(f"la pantalla principal ({s.name})", f"the main screen ({s.name})")
    if s.height > s.width:
        return tr(f"la pantalla vertical ({s.name})", f"the vertical screen ({s.name})")
    return tr(f"la pantalla ({s.name})", f"screen {s.name}")


def pausa(texto: str) -> None:
    print()
    print(texto)
    while msvcrt.kbhit():  # lo que los botones escribieron en esta ventana no cuenta como tu Enter
        msvcrt.getwch()
    input(tr("   Presiona Enter para empezar... ", "   Press Enter to start... "))


def botones(presenter: str) -> None:
    """Uno por uno: qué manda cada botón del presentador al mantenerlo presionado."""
    events: list[tuple[float, int, bool]] = []

    def on_key(vk: int, up: bool, device: str) -> None:
        # Del presentador, o sin dispositivo (las teclas de volumen llegan así). Tu teclado no cuenta.
        if rawkeys.is_device(device, presenter) or not device:
            events.append((time.monotonic(), vk, up))

    raw = rawkeys.RawKeys(on_key)
    resumen = []
    try:
        for i, (es, en) in enumerate(BOTONES, 1):
            boton = tr(es, en)
            print(tr(f"   Botón {i} de {len(BOTONES)}: {boton}. Mantenlo presionado unos 2 segundos y suéltalo.",
                     f"   Button {i} of {len(BOTONES)}: {boton}. Hold it down for about 2 seconds, then let go."))
            events.clear()
            start = time.monotonic()
            while True:
                calibrate.pump(0.05)
                now = time.monotonic()
                if (events and now - events[-1][0] > QUIET_S) or now - start > WAIT_S:
                    break
            if not events:
                print(tr("      no llegó nada de este botón", "      nothing came from this button"))
                resumen.append((boton, tr("nada", "nothing"), 0.0))
                continue
            downs = []
            for _, vk, up in events:
                if not up and keys.name(vk) not in downs:
                    downs.append(keys.name(vk))
            held = events[-1][0] - events[0][0]
            enviado = " + ".join(downs) or keys.name(events[0][1])
            print(tr(f"      mandó: {enviado}  (registrado {held:.1f} s presionado)",
                     f"      sent: {enviado}  (held for {held:.1f} s)"))
            resumen.append((boton, enviado, held))
    finally:
        raw.close()
    print()
    print(tr("   Resumen de tu presentador:", "   What your presenter sends:"))
    for boton, enviado, _ in resumen:
        print(f"     {boton:<14} -> {enviado}")


def ver(gaze: GazeSource, orden: list[screens.Screen]) -> None:
    """Antes de calibrar: en cada pantalla, qué tanto ve el rastreador tus ojos. El anillo se llena
    mientras te ve; en 4 segundos se llena del todo si te vio todo el tiempo."""
    for s in orden:
        curtain = win.Curtain(s.left, s.top, s.width, s.height)
        dot = win.Target()
        try:
            curtain.show()
            dot.show_at(s.left + s.width // 2, s.top + s.height // 2)
            calibrate.pump(1.2)  # tiempo para llevar la vista ahí
            start = time.monotonic()
            vistos = 0
            while time.monotonic() - start < VER_S:
                calibrate.pump(0.05)
                vistos = sum(1 for _, xy in gaze.since(start) if xy is not None)
                dot.set_progress(vistos / (VER_S * calibrate.SAMPLE_HZ))
            head = gaze.head(max_age_s=1.0)
        finally:
            dot.close()
            curtain.close()
        print(visto_linea(s, min(vistos / (VER_S * calibrate.SAMPLE_HZ), 1.0),
                          head.position[2] / 10 if head else None))


def visto_linea(s: screens.Screen, visto: float, cm: float | None) -> str:
    """The line ver() prints for one screen: how much of the time the tracker saw you, and how far."""
    if cm is None:
        return tr(f"   {nombre(s)}: te vio el {visto:.0%} del tiempo",
                  f"   {nombre(s)}: it saw you {visto:.0%} of the time")
    return tr(f"   {nombre(s)}: te vio el {visto:.0%} del tiempo, tu cabeza a {cm:.0f} cm del rastreador",
              f"   {nombre(s)}: it saw you {visto:.0%} of the time, your head {cm:.0f} cm from the tracker")


def calibrar_todas(cfg: dict, paso: int, total: int) -> int:
    free = not cfg.get("trust_tobii", True)
    pausa(tr(f"PASO {paso} de {total}. ¿El rastreador te ve? (unos 15 segundos)\n"
             "   Revisa que el rastreador esté donde lo quieres probar, con su frente hacia tu cara.\n"
             "   Cada pantalla se pone negra con un punto al centro: míralo. El anillo se llena\n"
             "   mientras el rastreador ve tus ojos; lleno en 4 segundos = te vio todo el tiempo.",
             f"STEP {paso} of {total}. Does the tracker see you? (about 15 seconds)\n"
             "   Check that the tracker is where you want to test it, with its front facing you.\n"
             "   Each screen turns black with a dot in the middle: look at it. The ring fills\n"
             "   while the tracker sees your eyes; full in 4 seconds = it saw you the whole time."))
    try:
        gaze = open_source(cfg)
    except GazeError as exc:
        print(tr(f"Rastreador: {exc}", f"Tracker: {exc}"))
        return 2
    try:
        try:
            gaze.start()
        except GazeError as exc:
            print(tr(f"Rastreador: {exc}", f"Tracker: {exc}"))
            return 2
        all_screens = screens.list_screens()
        try:
            tracker, _ = app.tracker_screen(cfg, all_screens, gaze)
        except ValueError as exc:
            print(tr(f"No sé en qué pantalla está el rastreador: {exc}",
                     f"Mira cannot tell which screen the tracker is on: {exc}"))
            return 2
        # La del rastreador primero, luego las demás de izquierda a derecha y de arriba abajo.
        orden = [tracker] + sorted((s for s in all_screens if s is not tracker), key=lambda s: (s.left, s.top))
        libre = tr(" (modo libre: Mira hace su propio mapa de cada pantalla)",
                   " (free mode: Mira makes its own map of each screen)") if free else ""
        print(tr(f"\nEl rastreador está en {nombre(tracker)}{libre}.",
                 f"\nThe tracker is on {nombre(tracker)}{libre}."))
        ver(gaze, orden)
        for n, s in enumerate(orden, start=paso + 1):
            if s is tracker and free:
                nota = tr("   Aquí está el Tobii. Tobii Experience no sabe que está aquí: Mira hace su propio mapa.",
                          "   The Tobii is here. Tobii Experience does not know it is here: Mira makes its own map.")
            elif s is tracker:
                nota = tr("   Aquí está el rastreador: mide su propio error y, si conviene, guarda una corrección.",
                          "   The tracker is here: this measures its own error and, if it helps, saves a correction.")
            else:
                nota = tr("   Mírala como siempre; si el rastreador no te ve en una parte, esos puntos salen perdidos.",
                          "   Look at it as you always do; where the tracker cannot see you, those dots are lost.")
            pausa(tr(f"PASO {n} de {total}. Calibrar {nombre(s)}.\n{como_calibrar()}\n{nota}",
                     f"STEP {n} of {total}. Calibrate {nombre(s)}.\n{como_calibrar()}\n{nota}"))
            app.calibrate_screen(gaze, tracker, s, free)
    finally:
        gaze.stop()
    print()
    modo = tr(" (modo libre)", " (free mode)") if free else ""
    print(tr(f"Hasta dónde llega el rastreador desde {nombre(tracker)}{modo}:",
             f"How far the tracker reaches from {nombre(tracker)}{modo}:"))
    for r in calibrate.summary:
        print(alcance_linea(r))
    return 0


def alcance_linea(r: dict) -> str:
    """One screen of the final comparison: dots reached and, if measured, the typical error."""
    if "error_px" in r:
        return tr(f"   {r['screen']:<9} {r['reached']:>2} de {r['total']} puntos, error típico {r['error_px']:.0f} px",
                  f"   {r['screen']:<9} {r['reached']:>2} of {r['total']} dots, typical error {r['error_px']:.0f} px")
    return tr(f"   {r['screen']:<9} {r['reached']:>2} de {r['total']} puntos",
              f"   {r['screen']:<9} {r['reached']:>2} of {r['total']} dots")


def main() -> int:
    i18n.use(i18n.language_of(paths.config_file()))  # --help already speaks your language
    parser = argparse.ArgumentParser(prog="python -m mira.probar",
                                     description=tr("Prueba guiada de Mira", "Mira's guided test"))
    parser.add_argument("--pantallas", "--screens", dest="pantallas", action="store_true",
                        help=tr("sólo calibrar las pantallas", "only calibrate the screens"))
    args = parser.parse_args()
    screens.make_dpi_aware()
    cfg = app.load_config(paths.config_file())
    i18n.use(cfg["language"])
    n_pantallas = len(screens.list_screens())
    total = n_pantallas + 1 if args.pantallas else n_pantallas + 3
    print(tr("Prueba guiada de Mira.", "Mira's guided test."))
    print(tr(f"Son {total} pasos. Antes de cada uno te explico qué hacer y espero tu Enter.",
             f"There are {total} steps. Before each one, it tells you what to do and waits for your Enter."))

    paso = 1
    if not args.pantallas and not cfg["presenter"]:
        print(tr("\nFalta presenter en mira.toml: el receptor USB de tu presentador. Para saber cuál es, corre",
                 "\npresenter is missing in mira.toml: your presenter's USB receiver. To find it, run"))
        print("   python -m mira --learn")
        print(tr("presiona los botones del presentador y copia su VID_xxxx&PID_xxxx a mira.toml.",
                 "press the presenter's buttons and copy its VID_xxxx&PID_xxxx into mira.toml."))
        print(tr("Mientras, puedes calibrar las pantallas:  python -m mira.probar --pantallas",
                 "Meanwhile, you can calibrate the screens:  python -m mira.probar --screens"))
        return 2
    if not args.pantallas:

        pausa(tr(f"PASO 1 de {total}. Los {len(BOTONES)} botones del presentador, uno por uno.\n"
                 "   Te digo cuál presionar; mantenlo unos 2 segundos y suéltalo. Pasa solo al siguiente.\n"
                 "   Tu teclado no cuenta aquí. Si un botón te cambia de ventana, regresa a esta terminal al final.",
                 f"STEP 1 of {total}. The presenter's {len(BOTONES)} buttons, one by one.\n"
                 "   It tells you which one to press; hold it about 2 seconds, then let go. The next one comes by "
                 "itself.\n"
                 "   Your keyboard does not count here. If a button switches windows, come back to this terminal "
                 "at the end."))
        botones(cfg["presenter"])
        paso = 2

    code = calibrar_todas(cfg, paso, total)
    if code or args.pantallas:
        return code

    pausa(tr(f"PASO {total} de {total}. Mira funcionando: tu teclado, el presentador y el parpadeo.\n"
             "   1. Abre el Bloc de notas y escribe una palabra con tu TECLADO. Si tu presentador manda\n"
             "      una tecla que también tiene tu teclado (Tab, AvPág), presiónala en tu TECLADO:\n"
             "      debe hacer lo de siempre. Llega al soltar la tecla.\n"
             "   2. Presiona Alt+Tab en tu teclado: debe cambiar de ventana como siempre.\n"
             "   3. Mira un botón y presiona el botón principal del presentador: debe hacer clic ahí.\n"
             "   4. Fíjate si el anillo sigue moviéndose cuando parpadeas.\n"
             "   Cuando termines, presiona Ctrl+C aquí.",
             f"STEP {total} of {total}. Mira at work: your keyboard, the presenter and blinking.\n"
             "   1. Open Notepad and type a word on your KEYBOARD. If your presenter sends\n"
             "      a key your keyboard also has (Tab, Page Down), press it on your KEYBOARD:\n"
             "      it must do what it always does. It arrives when you let go of the key.\n"
             "   2. Press Alt+Tab on your keyboard: it must switch windows as always.\n"
             "   3. Look at a button and press the presenter's main button: it must click there.\n"
             "   4. Check whether the ring keeps moving when you blink.\n"
             "   When you are done, press Ctrl+C here."))
    sys.argv = [sys.argv[0]]
    return app.main()



if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print(tr("\nPrueba detenida.", "\nTest stopped."))
