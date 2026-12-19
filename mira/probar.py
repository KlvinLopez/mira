"""Prueba guiada de Mira, en español: botones, calibración de cada pantalla y tu teclado.

Corre:  python -m mira.probar
        python -m mira.probar --pantallas   (sólo calibrar)
Antes de cada paso explica qué hacer y espera tu Enter. Sirve con el rastreador en cualquier
pantalla: empieza por la suya y al final compara hasta dónde llegó en cada una.
Lo medido sólo se muestra en esta ventana; de cada pantalla se guarda su mapa (extend.py), nunca tu mirada.
"""

from __future__ import annotations

import argparse
import msvcrt
import sys
import time
from . import app, calibrate, keys, paths, rawkeys, screens, win
from .gaze import GazeError, GazeSource, open_source

BOTONES = ("PRINCIPAL", "RETROCESO", "CASA", "SUBIR VOLUMEN", "BAJAR VOLUMEN")
QUIET_S = 1.5  # sin teclas por este tiempo después de un botón: pasa al siguiente
WAIT_S = 15.0  # si un botón no manda nada en este tiempo, pasa al siguiente
VER_S = 4.0  # «¿te ve?»: cuánto mide en cada pantalla

COMO_CALIBRAR = """   Esa pantalla se pone negra con un marco verde, para que la ubiques.
   Luego aparecen los puntos, uno por uno, como un anillo naranja:
     - mira el centro del punto; el anillo se llena de verde mientras tu vista está quieta;
     - si se vacía, tu vista se movió o el rastreador te perdió; parpadear no lo vacía;
     - lleno, se pone todo verde y pasa solo al siguiente. El primero te da más tiempo.
   Son 12 puntos. Si uno no se llena en unos segundos, queda perdido y sigue."""


def nombre(s: screens.Screen) -> str:
    """"la pantalla principal (DISPLAY1)", "la pantalla vertical (DISPLAY3)"..."""
    como = "principal" if s.primary else ("vertical" if s.height > s.width else "")
    return f"la pantalla {como} ({s.name})".replace("  ", " ")


def pausa(texto: str) -> None:
    print()
    print(texto)
    while msvcrt.kbhit():  # lo que los botones escribieron en esta ventana no cuenta como tu Enter
        msvcrt.getwch()
    input("   Presiona Enter para empezar... ")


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
        for i, boton in enumerate(BOTONES, 1):
            print(f"   Botón {i} de {len(BOTONES)}: {boton}. Mantenlo presionado unos 2 segundos y suéltalo.")
            events.clear()
            start = time.monotonic()
            while True:
                calibrate.pump(0.05)
                now = time.monotonic()
                if (events and now - events[-1][0] > QUIET_S) or now - start > WAIT_S:
                    break
            if not events:
                print("      no llegó nada de este botón")
                resumen.append((boton, "nada", 0.0))
                continue
            downs = []
            for _, vk, up in events:
                if not up and keys.name(vk) not in downs:
                    downs.append(keys.name(vk))
            held = events[-1][0] - events[0][0]
            enviado = " + ".join(downs) or keys.name(events[0][1])
            print(f"      mandó: {enviado}  (registrado {held:.1f} s presionado)")
            resumen.append((boton, enviado, held))
    finally:
        raw.close()
    print()
    print("   Resumen de tu presentador:")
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
        visto = min(vistos / (VER_S * calibrate.SAMPLE_HZ), 1.0)
        lejos = f", tu cabeza a {head.position[2] / 10:.0f} cm del rastreador" if head else ""
        print(f"   {nombre(s)}: te vio el {visto:.0%} del tiempo{lejos}")


def calibrar_todas(cfg: dict, paso: int, total: int) -> int:
    free = not cfg.get("trust_tobii", True)
    pausa(f"PASO {paso} de {total}. ¿El rastreador te ve? (unos 15 segundos)\n"
          "   Revisa que el rastreador esté donde lo quieres probar, con su frente hacia tu cara.\n"
          "   Cada pantalla se pone negra con un punto al centro: míralo. El anillo se llena\n"
          "   mientras el rastreador ve tus ojos; lleno en 4 segundos = te vio todo el tiempo.")
    try:
        gaze = open_source(cfg)
    except GazeError as exc:
        print(f"Rastreador: {exc}")
        return 2
    try:
        try:
            gaze.start()
        except GazeError as exc:
            print(f"Rastreador: {exc}")
            return 2
        all_screens = screens.list_screens()
        try:
            tracker, _ = app.tracker_screen(cfg, all_screens, gaze)
        except ValueError as exc:
            print(f"No sé en qué pantalla está el rastreador: {exc}")
            return 2
        # La del rastreador primero, luego las demás de izquierda a derecha y de arriba abajo.
        orden = [tracker] + sorted((s for s in all_screens if s is not tracker), key=lambda s: (s.left, s.top))
        libre = " (modo libre: Mira hace su propio mapa de cada pantalla)" if free else ""
        print(f"\nEl rastreador está en {nombre(tracker)}{libre}.")
        ver(gaze, orden)
        for n, s in enumerate(orden, start=paso + 1):
            if s is tracker and free:
                nota = "   Aquí está el Tobii. Tobii Experience no sabe que está aquí: Mira hace su propio mapa."
            elif s is tracker:
                nota = "   Aquí está el rastreador: mide su propio error y, si conviene, guarda una corrección."
            else:
                nota = "   Mírala como siempre; si el rastreador no te ve en una parte, esos puntos salen perdidos."
            pausa(f"PASO {n} de {total}. Calibrar {nombre(s)}.\n{COMO_CALIBRAR}\n{nota}")
            app.calibrate_screen(gaze, tracker, s, free)
    finally:
        gaze.stop()
    print()
    print(f"Hasta dónde llega el rastreador desde {nombre(tracker)}{' (modo libre)' if free else ''}:")
    for r in calibrate.summary:
        err = f", error típico {r['error_px']:.0f} px" if "error_px" in r else ""
        print(f"   {r['screen']:<9} {r['reached']:>2} de {r['total']} puntos{err}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m mira.probar", description="Prueba guiada de Mira")
    parser.add_argument("--pantallas", action="store_true", help="sólo calibrar las pantallas")
    args = parser.parse_args()
    screens.make_dpi_aware()
    cfg = app.load_config(paths.config_file())
    n_pantallas = len(screens.list_screens())
    total = n_pantallas + 1 if args.pantallas else n_pantallas + 3
    print("Prueba guiada de Mira.")
    print(f"Son {total} pasos. Antes de cada uno te explico qué hacer y espero tu Enter.")

    paso = 1
    if not args.pantallas and not cfg["presenter"]:
        print("\nFalta presenter en mira.toml: el receptor USB de tu presentador. Para saber cuál es, corre")
        print("   python -m mira --learn")
        print("presiona los botones del presentador y copia su VID_xxxx&PID_xxxx a mira.toml.")
        print("Mientras, puedes calibrar las pantallas:  python -m mira.probar --pantallas")
        return 2
    if not args.pantallas:

        pausa(f"PASO 1 de {total}. Los {len(BOTONES)} botones del presentador, uno por uno.\n"
              "   Te digo cuál presionar; mantenlo unos 2 segundos y suéltalo. Pasa solo al siguiente.\n"
              "   Tu teclado no cuenta aquí. Si un botón te cambia de ventana, regresa a esta terminal al final.")
        botones(cfg["presenter"])
        paso = 2

    code = calibrar_todas(cfg, paso, total)
    if code or args.pantallas:
        return code

    pausa(f"PASO {total} de {total}. Mira funcionando: tu teclado, el presentador y el parpadeo.\n"
          "   1. Abre el Bloc de notas y escribe una palabra con tu TECLADO. Si tu presentador manda\n"
          "      una tecla que también tiene tu teclado (Tab, AvPág), presiónala en tu TECLADO:\n"
          "      debe hacer lo de siempre. Llega al soltar la tecla.\n"
          "   2. Presiona Alt+Tab en tu teclado: debe cambiar de ventana como siempre.\n"
          "   3. Mira un botón y presiona el botón principal del presentador: debe hacer clic ahí.\n"
          "   4. Fíjate si el anillo sigue moviéndose cuando parpadeas.\n"
          "   Cuando termines, presiona Ctrl+C aquí.")
    sys.argv = [sys.argv[0]]
    return app.main()



if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nPrueba detenida.")
