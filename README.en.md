# Mira: look, press, click

[Español](README.md)

> **Alpha.** Mira is used every day, but on few computers. Expect rough edges,
> changes without notice and bugs. If you try it, [tell us how it
> went](https://github.com/KlvinLopez/mira/issues/new/choose): every report helps.

Mira is a gaze mouse for Windows. An eye tracker tells where you look and a
wireless slide presenter does the clicking: look at a button, press, and the
click lands there. No trackpad, no mouse.

![Mira's wizard: your screens](assets/wizard-screens.png)

## Install

Open **PowerShell** (no administrator needed) and paste:

```powershell
irm https://raw.githubusercontent.com/KlvinLopez/mira/main/install.ps1 | iex
```

The installer:

1. Looks for a 64-bit Python 3.12 or newer. If you have none, it offers to
   install it with `winget`, for your user only.
2. Downloads Mira from its [GitHub release](https://github.com/KlvinLopez/mira/releases)
   and checks its SHA-256 against `SHA256SUMS` before installing anything.
3. Installs it in `%LOCALAPPDATA%\Programs\Mira`, in a Python environment of its
   own, and adds it to the Start menu and to Settings > Apps.
4. Opens the **wizard**, in English or Spanish.

Rather read it before you run it? It is [`install.ps1`](install.ps1), in this
repository. To update, run the same line again.

**What you need first:**

- **Windows 10 or 11**, 64-bit.
- **A Tobii eye tracker** with **Tobii Experience**, its app. Set up there the
  screen it is mounted on, and calibrate. Mira uses the library Tobii
  Experience installs; it ships no Tobii file.
- **A wireless slide presenter** for the clicks. You can add it later, and
  without one Mira already shows your gaze.

### Install with an AI agent

You can ask an AI coding agent (Claude Code, Codex, Cursor...) to install Mira.
The agent can download and install it; the setup is yours, because it takes
your eyes and your presenter.

Steps for the agent:

```powershell
irm https://raw.githubusercontent.com/KlvinLopez/mira/main/install.ps1 | iex
# or, from source, without installing:
git clone https://github.com/KlvinLopez/mira; cd mira; py -3.12 -m mira.setup
```

Steps for you, in the wizard that opens: pick your language, look at the middle
of your screen while it checks the tracker, click the screen the tracker is
mounted on, and press your presenter's buttons when it asks.

## The wizard

The wizard opens when the install ends, and later from the Start menu: **Set up
Mira**. Six steps, a few minutes:

1. **Language:** English or Spanish. All of Mira uses it afterwards.
2. **Eye tracker:** checks that Tobii Experience is installed, that the tracker
   is connected and that it sees your eyes. Without a tracker, you can try Mira
   with the mouse.
3. **Screens:** a map of your screens, with a dot where you look. Click the
   tracker's screen. The others can be calibrated with a map (each goes black
   and you look at 12 dots).
4. **Presenter:** the Baseus is ready to go; with another one, you press each
   button and the wizard learns what it sends. Then you choose what each does.
5. **Options:** the lupa (magnifier) on the edges, snap, the ring and Freefall's
   voice.
6. **Done:** saves your settings (if you had some, it keeps a copy of the old
   file) and opens Mira, as administrator or the guided test.

![Mira's wizard: your presenter](assets/wizard-presenter.png)

## Using it

Start menu > **Mira**. Look at the button you want and press the presenter's
main button. `Ctrl+C` in Mira's window closes it.

| In the Start menu | What it does |
|---|---|
| Mira | Your gaze points, the presenter clicks. |
| Mira (administrator) | The same, also in administrator windows (Task Manager, installers). Windows asks for permission each time. |
| Set up Mira | The wizard. |
| Mira guided test | Tries the buttons, calibrates each screen and tries Mira at work. |
| Uninstall Mira | Removes Mira; your settings stay. |

## What it does

- **A ring** shows where you look. It moves only once your gaze settles, and
  does not jump when you blink. It can be just a flash where each click lands.
- **Left and right click** with the presenter's buttons, where you look. Only
  the presenter's keys click: the same keys on your keyboard keep working as
  always.
- **Snap:** the click lands in the middle of the nearest small button, tab or
  icon (with Windows UI Automation). Many clicks that would miss by a few
  millimetres land right.
- **The lupa (magnifier):** enlarges what is around your gaze in the middle of
  the screen, where the tracker is most accurate; a click on the lupa lands on
  the real spot. It opens with a button, or by itself when you look steadily at
  an edge of the screen. A big X closes it.
- **Scrolling:** two buttons scroll the page you look at down and up; held,
  they keep going; tapped twice, to the end or the top.
- **Several screens:** the Tobii keeps reporting your gaze a bit beyond its
  screen. Mira calibrates a map for each nearby screen.
- **Turn your gaze off** with a button: the tracker stops sending it.
- **Optional: the voice of [Freefall](https://github.com/walidboulanouar/freefall)**
  (another project): a button turns it on and off. Mira does not need it.

## Tested with

| | |
|---|---|
| Eye tracker | Tobii Eye Tracker 5, with Tobii Experience |
| Presenter | Baseus (its USB receiver is named "Wireless Present") |
| System | Windows 11, Python 3.12 |

With the Tobii mounted on a 24" monitor, its typical error was about 16 px
(4 mm) in the middle and twice that or more at the edges: hence snap and the
lupa. Other presenters that send keys (nearly all: PageDown, PageUp...) should
work; the wizard learns theirs. Other eye trackers need a module of their own
(see [Other eye trackers](#other-eye-trackers)).

## Without an eye tracker

In the wizard, **"I have no tracker: try with the mouse"**, or
`tracker = "mouse"` in your settings: the mouse stands in for your gaze. It is
for trying the ring, snap, the lupa and the buttons, or for working on Mira
without a tracker. It is not a way to really use it.

## Settings by hand

Everything the wizard sets is in `%USERPROFILE%\.config\mira\mira.toml`, with
each option explained in the file, and there is more: timings, sizes, which
edges open the lupa. Edit it with any text editor; Mira reads it when it
starts.

There are command-line tools too. With the installer they are in
`%LOCALAPPDATA%\Programs\Mira\venv\Scripts\`; from source, replace `mira` with
`py -3.12 -m mira`:

```powershell
$mira = "$env:LOCALAPPDATA\Programs\Mira\venv\Scripts"
& "$mira\mira.exe" --learn
```

| Command | What it does |
|---|---|
| `mira --learn` | Shows which key each button of your presenter sends, and its `VID_xxxx&PID_xxxx`. Your keyboard's letters and digits are not shown. |
| `mira --init` | Writes the default settings to your folder, in your language (`language`). From source, `--init examples\tobii-et5-baseus.en.toml` starts from the example tried with the Baseus. |
| `mira --extend DISPLAY1` | Calibrates one screen's map. |
| `mira-test --screens` | The guided screen test (`mira-probar --pantallas` is the same). |
| `mira-edges` | Measures how far off the tracker is in the corners and along the edges (`mira-orillas`). |

If the Tobii does not show up, check that its service is running (for the Eye
Tracker 5 it is `TobiiIS5LEYETRACKER5`; if the tracker was not plugged in at
startup, start it as administrator with `Start-Service`).

## Privacy

- **Your gaze is never stored or sent.** Mira keeps the last few seconds in
  memory, to smooth the ring, and nothing more. Turning your gaze off clears
  that too. Mira opens no network connection.
- **What it does store,** in `%USERPROFILE%\.config\mira\`:
  - your settings (`mira.toml`);
  - the map of each calibrated screen (`screens.toml`). It is worked out from
    where you looked while calibrating, but only the result is kept: eight
    numbers per screen and its error, not the points you looked at;
  - `botones.log`: what each presenter button did, new at each start. Never
    where you look, nor what you type on your keyboard.
- **The lupa** copies a piece of your screen, only in memory, while it is open.
- **Freefall's voice,** if you turn it on, sends what it hears to the model you
  set up in Freefall. That is Freefall's, not Mira's.

## Tobii and its terms

Mira is not Tobii's and is not endorsed by Tobii. It uses your own Tobii
Experience and opens the tracker for **interactive use**: your gaze moves the
pointer, and nothing is stored or transmitted. That is what [Tobii's end user
license](https://gaming.tobii.com/tobii-eye-tracking-end-user-license-use-agreement/)
allows with consumer trackers. Storing or transmitting gaze (for research,
analytics or live streaming) takes a separate agreement with Tobii. If you make
your own version, do not store the gaze, do not send it anywhere and do not
offer it to other programs.

**Where the declarations in `mira/tobii.py` come from:** each function, struct,
callback type and constant is the one in Tobii's public Stream Engine 4.x
headers (`tobii.h`, `tobii_streams.h`, `tobii_config.h`), written again for
`ctypes`. Nothing was taken from the library (DLL) itself, and Mira includes no
Tobii header or file: it loads the library Tobii Experience installed.

Keep in mind:

- **It is not a medical device**, nor an augmentative and alternative
  communication (AAC) device.
- Tobii now says the Eye Tracker 5 is a gaming device, not a development one,
  and its public Stream Engine documents are no longer online. A Tobii update
  could break Mira or block it.

## Other eye trackers

Only `mira/tobii.py` talks to the tracker. Everything else reads the gaze
through a small interface, `GazeSource` in [`mira/gaze.py`](mira/gaze.py):
connect, pause, and samples with their time and their x, y point in the area of
the tracker's screen (from 0 to 1). To add another tracker, write a subclass
(see `mira/mouse.py`, the smallest example) and put it in your settings:

```toml
tracker = "my_package.my_module:MyTracker"
```

## Known limitations

- Windows only, and only tried with a Tobii Eye Tracker 5.
- The Baseus reports each button when it is released, so "hold to aim" does
  not work with it. Its long presses send other keys (B, Shift+F5, Alt+Tab),
  which Mira can use as separate buttons.
- With the Tobii lying under one screen, the screens next to it are reached
  through a map (less accurate); a vertical screen beside it, hardly. Turned 90°
  the Tobii does not see the eyes.
- If you move your head or the tracker a lot, calibrate again.
- As administrator, Windows asks for permission each time you open it.

## Uninstall

Settings > Apps > **Mira**, or Start menu > **Uninstall Mira**. Your settings
stay in `%USERPROFILE%\.config\mira`; to delete them too:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/KlvinLopez/mira/main/install.ps1))) -Uninstall -Purge
```

## Contributing

What helps most right now is knowing how Mira did on other computers: which
tracker, which presenter, how many screens and what failed. Open an
[issue](https://github.com/KlvinLopez/mira/issues/new/choose) with the "How it
went" template. Code changes are welcome, with their tests.

```powershell
git clone https://github.com/KlvinLopez/mira; cd mira
py -3.12 -m pip install pytest
py -3.12 -m pytest
```

The tests need no tracker, presenter or screen: they test Mira's decisions with
made-up data. Mira uses only Python's standard library (it reaches Windows with
`ctypes`). Texts come in pairs, `tr("español", "English")` (see
[`mira/i18n.py`](mira/i18n.py)).

A new version comes from a `vX.Y.Z` tag: GitHub Actions runs the tests, builds
the package, works out `SHA256SUMS` and publishes the release the installer
downloads.

## License

[MIT](LICENSE).
