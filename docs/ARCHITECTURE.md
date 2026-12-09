# How it works

## Loading

```
power on ──> stock MPC
trigger stick: autorun.sh ──> loader: mpc-custom-load.sh apply --yes
   1. finds the drive with MPC-Apps/customizations
   2. checks the MPC program's SHA-256, and every file against its pinned SHA-256
   3. copies everything into memory (/run/mpc-custom/)
   4. runs the "prepare" step (unpacks the app, creates shared memory areas)
   5. adds a temporary systemd drop-in to the MPC service (acvs) that preloads the hooks
   6. restarts the MPC software once
```

Every part is a folder under `loader/custom.d/` with a `meta.env` describing it. `loader/manifest.env` lists
the enabled parts in load order. See [`loader/README.md`](../loader/README.md).

## Parts

**Inside the MPC process** (preloaded libraries, in load order):

| Part | Source | What it does |
|---|---|---|
| `10-cv-tile` | `native/tile/` | Adds the **CV Calibration** tile to the Menu, and reports when the app is entered and left |
| `15-cv-shadow-bridge` | `native/display/shadow_bridge.c` | While the app is shown, puts the app's picture on the screen in place of MPC's (interposes `drmIoctl`) |
| `16-cv-audio-tap` | `native/hardware/audio_tap.c` | While the app is measuring, copies the MPC's own audio input into a shared buffer. It never changes the audio. |
| `17-cv-wheel-hook` | `native/hardware/wheel_hook.c` | While the app is shown, passes the data wheel to the app |
| `18-cv-correct-hook` | `native/correct/cv_correct_hook.c` | Rewrites the MPC's CV 1 pitch messages through the correction table, when correction is on |

**Next to the MPC process:**

| Part | Source | What it does |
|---|---|---|
| `25-cv-prepare` | `loader/prepare/` | Before the restart: unpacks the app into `/run/cv-shadow-c2.boot`, and creates the audio and wheel buffers, the correction table and the display state |
| `30-cv-app` | `loader/controller/` | Starts the app hidden, shows it when the tile is tapped, hides it when you leave |
| `20-cv-backend` | `backend/` | Builds the correction table from the selected profile and loads it. Pauses correction while a measurement runs. |

**The app** (`app/`) is Python with Pillow. It draws its own screens into a frame buffer (`frame_ipc`,
`framebuffer`), reads touch through `touch_helper` and the wheel through the wheel buffer, and talks to the
hardware through small helper programs:

- `cv1_write` and `cv_notes` send the measurement notes (pitch on CV 1, gate on CV 2);
- `audio_control` arms and reads the audio buffer;
- `pitch_native` measures pitch.

## Calibration

1. The MPC holds a reference CV and measures the synth's pitch. The synth's own tuning is left alone: the
   reference CV is moved instead, with the data wheel or by **Auto find**, until the synth plays the
   **middle note** (default A4, any octave) within tolerance and holds it steadily.
2. The app steps through the notes up to two octaves either side, measures the pitch the synth plays at each
   one, and fits the synth's tracking curve. A few notes are then checked again.
3. The profile stores the measured points and the fit (`app/real_profiles.py`, `backend/cv_playback_map.py`).

## Playback correction

The correction table holds one output code for each of the MPC's 16,384 possible CV codes. For each code, it
stores the code that makes the synth sound the note the MPC intended. The table is built by
`backend/cv_playback_map.py` (the inverse of the measured tracking curve), and loaded by `cv_correct_ctl`.

The hook in the MPC process looks each pitch message up in the table. It changes nothing when correction is
off, while the table is being replaced, or if the table is not valid. The message format is described in
[CV message format](CV-FORMAT.md).

## Safety design

- Each preload's start is allowed once (`ARM_BUDGET=1`): a crash brings the MPC back stock.
- The tile checks the MPC build ID and a SHA-256 of each hook site, and installs nothing on any mismatch.
- The hooks only act while the app arms them (audio, wheel) or while correction is on (CV 1).
