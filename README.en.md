# Mira: look, press, click

[Español](README.md)

> **Alpha.** Mira is used every day on exactly one computer, its author's.
> Expect rough edges, changes without notice and bugs. If you try it, tell us
> how it went in an issue.

Mira is a gaze mouse for Windows. An eye tracker tells where you look and a
wireless slide presenter does the clicking: look at a button, press, and the
click lands there. No trackpad, no mouse.

It is written in Python using only the standard library (it calls Windows
through `ctypes`): there is nothing else to install.

Mira's own messages are in English; its settings file and the guided tests are
in Spanish for now.

## What it does

- **A ring** shows where you look. It moves only once your gaze settles, and
  does not jump when you blink.
- **Left and right click** with the presenter's buttons, where you look. Only
  the presenter's keys click: the same keys on your keyboard keep working as
  usual.
- **The magnet (imán):** a click lands in the middle of the small button, tab
  or icon nearest your gaze (through Windows UI Automation). Many clicks that
  would miss by a few millimetres land right.
- **The lupa (magnifier):** enlarges the area around your gaze in the middle of
  the screen, where the tracker is most accurate; a click on the lupa lands on
  the real spot. It opens with a button, or by itself when you look steadily at
  a screen edge. A big X closes it.
- **Scrolling:** two buttons scroll the page you look at; held, they keep
  going; tapped twice, to the end or the top.
- **Several screens:** the Tobii keeps reporting your gaze a little past its
  own screen. Mira calibrates a map for each nearby screen (`--extend`).
- **Gaze off** with a button: the tracker stops sending it.
- **Optional, [Freefall](https://github.com/walidboulanouar/freefall)'s voice**
  (a separate project): a button turns it on and off. Mira does not need it.

## Tested with

| | |
|---|---|
| Eye tracker | Tobii Eye Tracker 5, with Tobii Experience |
| Presenter | Baseus (its USB receiver is named "Wireless Present") |
| System | Windows 11, Python 3.12 |
| Screens | a 17" laptop and two 24" monitors, about 85 cm away |

With the Tobii on a 24" monitor, its typical error was about 16 px (4 mm) in
the middle and twice that or more at the edges: hence the magnet and the lupa.
Other presenters that send keys (nearly all do: Page Down, Page Up...) should
work. Other eye trackers need a module of their own (see [Other eye
trackers](#other-eye-trackers)).

## Install

1. **Tobii Experience**, Tobii's app for your tracker. Set up the screen the
   tracker is mounted on and calibrate there. Mira uses the library Tobii
   installs (`C:\Program Files\Tobii\Tobii EyeX\tobii_stream_engine.dll`); it
   does not ship it.
2. **Python 3.12** from [python.org](https://www.python.org/downloads/) (with
   the `py` launcher).
3. **Mira:** download this repository (Code → Download ZIP, or `git clone`).
   Nothing else to install. If you want a `mira` command:

   ```powershell
   py -3.12 -m pip install .
   ```

Run the commands below from Mira's folder.

## First time

1. **What does your presenter send?** Run this and press each button, also
   holding it down:

   ```powershell
   py -3.12 -m mira --learn
   ```

   Note the `VID_xxxx&PID_xxxx` shown next to its keys, and which key each
   button sends. Letters and digits from your keyboard are not shown.
2. **Your settings.** Copy the settings to your own folder,
   `%USERPROFILE%\.config\mira\mira.toml`, and edit them there. Start from the
   defaults or from the example tested with the Baseus:

   ```powershell
   py -3.12 -m mira --init examples\tobii-et5-baseus.toml
   ```

   Set `presenter` (your receiver's `VID_xxxx&PID_xxxx`) and, under
   `[buttons]`, what each key it sends does. Every option is explained in the
   file (in Spanish).
3. **Try it:**

   ```powershell
   py -3.12 -m mira
   ```

   `Ctrl+C` in its window quits. To reach administrator windows too (Task
   Manager, installers), start it with `mira.cmd`: Windows asks for permission
   each time.
4. **Other screens (optional).** A guided test, in Spanish, calibrates each
   screen as you look at dots:

   ```powershell
   py -3.12 -m mira.probar --pantallas
   ```

   Or one at a time: `py -3.12 -m mira --extend DISPLAY1`. On the Tobii's own
   screen it measures the tracker's error and keeps a correction only if it
   helps. To see how far off it is at corners and edges:
   `py -3.12 -m mira.orillas`.

If the Tobii is not found, check that its service is running (for the Eye
Tracker 5 it is `TobiiIS5LEYETRACKER5`; if the tracker was not plugged in at
boot, start it as administrator with `Start-Service`).

## Without an eye tracker

`tracker = "mouse"` in your settings makes the mouse stand in for your gaze. It
is for trying the ring, the magnet, the lupa and the buttons, or for working on
Mira without a tracker. It is not a way to use Mira for real.

## Privacy

- **Your gaze is never stored or sent anywhere.** Mira keeps the last few
  seconds in memory, to steady the ring, and nothing else. Turning your gaze
  off drops those too.
- **What it does keep,** in `%USERPROFILE%\.config\mira\`: your settings
  (`mira.toml`), the map of each calibrated screen (`screens.toml`: eight
  numbers per screen and its error, not the points you looked at) and
  `botones.log`, what each presenter button did, new at each start. Never what
  you type on your keyboard.
- **The lupa** copies a piece of your screen in memory only, while it is open.
- **Freefall's voice,** if you turn it on, sends what it hears to the model you
  set up in Freefall. That is Freefall's doing, not Mira's.

## Tobii and its terms

Mira is not made or endorsed by Tobii. It uses your own Tobii Experience and
opens the tracker for **interactive use**: your gaze moves the pointer, and
nothing is stored or transmitted. That is what Tobii's [end-user
license](https://gaming.tobii.com/tobii-eye-tracking-end-user-license-use-agreement/)
allows with consumer trackers. Storing or transmitting gaze (for research,
analysis or streaming) needs a separate agreement with Tobii. If you make your
own version, do not store gaze, do not send it elsewhere and do not offer it to
other programs.

Keep in mind:

- **It is not a medical device**, nor an augmentative and alternative
  communication (AAC) device.
- Tobii now says the Eye Tracker 5 is a gaming device, not one for
  development, and its public Stream Engine documentation is no longer online.
  Mira only reads gaze from the library Tobii Experience installs. A Tobii
  update could break or block it.
- Mira includes no Tobii files.

## Other eye trackers

Only `mira/tobii.py` talks to the tracker. Everything else reads gaze through a
small interface, `GazeSource` in [`mira/gaze.py`](mira/gaze.py): connect,
pause, and samples with their time and an x, y point on the tracker's display
area (0 to 1). To add another tracker, write a subclass (see `mira/mouse.py`,
the smallest example) and name it in your settings:

```toml
tracker = "my_package.my_module:MyTracker"
```

## Known limits

- Windows only, and tested only with a Tobii Eye Tracker 5.
- The Baseus reports each button when it is released, so "hold to aim" does not
  work with it. Its long presses send other keys (B, Shift+F5, Alt+Tab), which
  Mira can use as extra buttons.
- With the Tobii lying under one screen, neighbouring screens are reached
  through a map (less accurate); a vertical screen beside it, hardly at all.
  Turned 90°, the Tobii does not see your eyes.
- Moving your head a lot, or the tracker, means calibrating again.
- As administrator, Windows asks for permission each time it starts.

## Development

```powershell
py -3.12 -m pip install pytest
py -3.12 -m pytest
```

The tests need no tracker, presenter or screen: they check Mira's decisions
with made-up input.

## License

[MIT](LICENSE).
