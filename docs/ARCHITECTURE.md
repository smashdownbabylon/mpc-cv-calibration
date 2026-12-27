# How it works

## Two halves

**The app** lives in a tile folder, `Launchers/cv-calibration`. Tapping the tile runs `start.sh`, which:

1. checks `payload.tar.gz` against its SHA-256 and unpacks it into memory (`/run/cvcal`), once per power-on;
2. writes the correction table from your saved profiles;
3. starts the app as its own service (`cvcal-ui`). It then stays in memory, so later taps only show it.

**The hooks** are three folders in `MPC-Apps/hooks`, loaded by [Hooky](https://github.com/smashdownbabylon/hooky) with one restart of the MPC software:

| Folder | Source | What it does |
|---|---|---|
| `05-cv-prepare` | `hooks/cv-prepare.sh` | Before the restart: finds the tile on any drive and runs `start.sh prepare`, which makes the correction table and the shared audio and wheel buffers |
| `10-cv-correct` | `native/correct/cv_correct_hook2.c` | Rewrites the MPC's CV pitch messages through the correction table, when correction is on |
| `11-cv-audio-tap` | `native/hardware/audio_tap.c` | While the app is measuring, copies the MPC's audio input into a shared buffer. It never changes the audio |

The data wheel comes from Hooky's own `00-input` hook: while the app is shown, its turns go to the app's buffer instead of the MPC.

## The app

`app/` is Python with Pillow. It draws its own screens and uses small helper programs:

- `overlay_owner` shows the picture on a spare display layer above the MPC's own. The MPC's layer is never touched. If the app crashes, the layer is switched off;
- `touch_helper` takes the touchscreen while the app is shown;
- `cv1_write` and `cv_notes` send the measurement notes (pitch on CV 1, gate on CV 2);
- `audio_control` arms and reads the audio buffer, and `pitch_native` measures pitch.

## Calibration

1. The MPC holds a reference CV and measures the synth's pitch. The synth's own tuning is left alone: the
   reference CV is moved instead, with the data wheel or by **Auto find**, until the synth plays the
   **middle note** (default A4, any octave) within tolerance and holds it steadily.
2. The app steps through the notes up to two octaves either side, measures the pitch the synth plays at each
   one, and fits the synth's tracking curve. A few notes are then checked again.
3. The profile stores the measured points and the fit (`app/real_profiles.py`).

## Playback correction

The correction table has a section for each CV output: its message format, an on/off switch, and one output code for each of the 16,384 possible CV codes. For each code, it holds the code that makes the synth sound the note the MPC intended. `backend/cv_playback_map.py` builds it (the inverse of the measured tracking curve), and `cv_correct_ctl2` loads it.

The hook looks each pitch message up in the table. It changes nothing when correction is off, while the table is being replaced, or if the table isn't valid. Measurement notes don't go through it. The message format is described in [CV message format](CV-FORMAT.md). Only CV 1's format is confirmed, so only CV 1 can be corrected.
