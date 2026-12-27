# Safety and limits

Please read this before installing.

## What it does to your MPC

- **It runs code inside the MPC software.** Hooky loads three small libraries into it: one shares the data wheel, one corrects CV 1, and one copies the audio input while you measure. They run as root, like the MPC software itself. The app and its helper programs also run as root, next to it.
- **It doesn't change the MPC's system.** Everything runs from memory (`/run`). On the MPC's own storage it writes only your profiles and settings, in `/data/cv-calibration/`. The tile keeps a log in its own folder.
- **Switching off always returns to stock.** After power-on nothing is loaded until you tap Hooky.
- **After a crash the hooks are off.** Hooky takes them out before the MPC software starts again. See [Hooky's safety page](https://github.com/smashdownbabylon/hooky/blob/main/docs/SAFETY.md).
- **Tapping Hooky restarts the MPC software.** Save first, and load your project after. The CV Calibration tile itself never restarts it.

## Versions

- It's made for the **MPC XL with MPC 3.11.0.12**. The correction and audio hooks are tied to that exact version: Hooky skips them on any other, so the app opens but can't measure or correct.
- **After an MPC update** you need a new version of this. The MPC works normally without it.

## Electrical

- Check that your synth's pitch input accepts the MPC's CV range (0–5 V). Measure it with a multimeter if
  you are unsure.
- Keep phantom power **off** on the input the synth is connected to. Start with the input gain low.
- Modular synths often have very hot audio outputs. Use an attenuator or mixer between the synth and the
  MPC if needed.

## While the app is open

- The MPC software keeps running underneath. The touchscreen and the data wheel belong to the app until you close it; pads, buttons, transport and Q-Links still act on the MPC.
- The app closes itself after 15 minutes without a touch.
- During a measurement, the app plays notes on CV 1 and CV 2. Disconnect anything else from those outputs.
- Correction applies to **CV 1 pitch** only, and only while a profile is turned on. With correction off,
  or if anything is wrong with the profile, the MPC's CV passes through unchanged.

## No warranty

This is unofficial software, provided as is (see the MIT licence). It is not made, supported or endorsed
by Akai Professional or inMusic. Akai's own terms for your MPC still apply.
