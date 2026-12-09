# MPC CV Calibration

**Make an analog synth play in tune from an Akai MPC XL's CV outputs.**

An MPC XL can play a synth through its CV outputs: for each note it sends a voltage, and the synth turns that voltage into pitch. Few synths track that voltage perfectly. The further a note is from the one you tuned, the more out of tune it gets.

This adds a **CV Calibration** app to the MPC XL's own Menu. The app:

1. plays notes into your synth from CV 1;
2. listens to the synth through the MPC's audio input and measures what it actually plays;
3. saves the result as a **profile** for that synth.

With a profile turned on, the MPC corrects CV 1 as it plays, so that note C4 on the MPC sounds C4 on the synth.

> **Works only on the MPC XL with firmware 3.10.1.12.** On any other model or firmware version it refuses to load, and the MPC stays as it is. Read [Safety and limits](docs/SAFETY.md) before installing.

**Not affiliated with Akai Professional or inMusic.** "MPC" is a trademark of inMusic Brands, used here only to say which hardware this works with.

## What you need

- An **MPC XL** on firmware **3.10.1.12**.
- A synth with a **1 V/octave** pitch input and a gate input.
- Cables:
  - from MPC **CV 1** to the synth's pitch input;
  - from MPC **CV 2** to its gate input;
  - from the synth's audio output to an MPC **audio input**, at line level.
- A drive the MPC can see, to hold the files: for example an SSD in the MPC's drive bay, or a USB drive.
- A small USB stick, used to start them.

## How it works, in short

Nothing on the MPC's own system is changed. Its system files are read-only, and this never writes to them.

- The files live on a drive in a folder named `MPC-Apps/customizations`.
- After you switch the MPC on, you start them with one tap: the MPC's **Developer Mode** offers to run a script from the USB stick.
- They are loaded into memory, and the MPC restarts once with them. **Load your project after that restart**, because the restart closes the open project.
- Switching the MPC off and on again always brings it back to stock.

The full picture is in [How it works](docs/ARCHITECTURE.md).

## Install

See the [install guide](docs/INSTALL.md). It also covers removing everything again.

## Using the app

Open **Menu → CV Calibration**, then follow the screens:

1. **Setup:** name the synth and choose the **middle note**. The default is A4 (440 Hz).
2. **Reference tuning:** the MPC holds a reference voltage and measures what the synth plays. Leave the synth's own tuning alone: instead, tap **Reference CV** and turn the data wheel (**Fine** or **Coarse** steps), or tap **Auto find**, until the meter shows the middle note within ±5 cents. Any octave counts. Then tap **Calibrate**.
3. **Auto sweep:** the app plays notes up to two octaves either side of the middle note and measures each one.
4. **Results:** check the measured tracking and the verification notes, then save the profile.
5. **Profiles:** choose a profile and turn correction **on** (Enable) or **off** (Bypass).

### Screenshots

| | |
|---|---|
| ![Setup screen](docs/images/01-setup.png) **1. Setup** | ![Reference screen](docs/images/02-reference.png) **2. Reference** |
| ![Calibration in progress](docs/images/03-calibrate.png) **3. Calibrate** | ![Results screen](docs/images/04-results.png) **4. Results** |
| ![Profiles screen](docs/images/05-profiles.png) **5. Profiles** | ![Tuner screen](docs/images/06-tuner.png) **6. Tuner** |

These were drawn by the app's own rendering code on a computer, with example data, using [`tools/render_screenshots.py`](tools/render_screenshots.py). On the MPC the font is Liberation Sans, so text looks slightly different.

Leave the synth's tuning controls where they were during calibration. If you move them, redo the reference tuning.

The playback range is MIDI notes 25–78. Above note 78, the corrected voltage would need to go higher than the MPC's output can reach.

## Building and testing

You need Docker (for the aarch64 build) and Python 3.13 with Pillow.

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
tools/build.sh all                   # MPC binaries -> build/aarch64/, test tools -> build/host/
tools/run-tests.sh .venv/bin/python  # Python, native and loader test suites
tools/package.sh 1.0.0               # release zip -> build/release/ (needs network: Python image, Pillow)
tests/package/run.sh                 # checks the package: pins, the prepare step, tests on the bundled Python
```

- The MPC binaries are built in an arm64 Debian 11 container (`tools/Dockerfile.build`), so they run on the MPC's older system libraries.
- The tests run on a computer: no MPC is needed. They use stand-ins for the hardware, the display and the MPC's system services.
- Builds and packages are reproducible: building the same commit twice gives identical files. The bundled CPython and Pillow come from upstream releases and are pinned in `tools/third-party.env`.

| Folder | What's in it |
|---|---|
| `app/` | The app: screens, calibration, pitch measurement, profiles (Python) |
| `backend/` | The playback-correction service, which turns a profile into the correction table |
| `native/` | C sources for everything that runs inside or next to the MPC: the Menu tile, display bridge, touch, audio and wheel hooks, CV writers, and the correction hook |
| `loader/` | The loader that checks and loads everything at start, the USB-stick script, and their tests |
| `tests/` | Python and native tests, with example profiles |
| `tools/` | Build and test scripts |
| `docs/` | Install guide, safety notes, how it works, CV message format |

## Credits

The display and MIDI techniques here come from public work by the MPC community:

- [**force-shadow**](https://github.com/sd88me/force-shadow) by sd88me (MIT): showing your own screen on MPC and Force hardware, by interposing on the display from inside the MPC process.
- [**akai_standalone_remap**](https://github.com/mmiroshnikov/akai_standalone_remap) by mmiroshnikov (MIT): interposing on MPC's MIDI and Menu inside the running MPC.
- [**MPC-LiveXplore**](https://github.com/TheKikGen/MPC-LiveXplore) by TheKikGen: long-running public exploration of how MPC standalone hardware works.

No code was copied from these projects. They showed what was possible and how.

## Licence

MIT. See [`LICENSE`](LICENSE).

Release packages also contain CPython (PSF licence) and Pillow (MIT-CMU licence); their licence files are included in the packages.
