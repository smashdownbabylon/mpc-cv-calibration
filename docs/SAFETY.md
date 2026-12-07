# Safety and limits

Please read this before installing.

## What it does to your MPC

- **It runs code inside the MPC software.** The Menu tile, display bridge, input hooks and correction hook
  are loaded into the MPC process (with `LD_PRELOAD`), and they run as root, like the MPC itself.
- **It never changes the MPC's system.** The system files are read-only, and nothing is written to them. All
  files are copied into memory (`/run`) at each start. The only things written to the MPC's storage are your
  calibration profiles and the on/off setting for correction, in `/data/cv-calibration/`.
- **Switching off always returns to stock.** After power-on, the MPC is stock until you run the trigger.
- **A crash returns to stock.** Each start is allowed once. If the MPC software crashes and restarts, it
  comes back without any of this loaded, so a fault cannot cause a crash loop.
- **The MPC restarts once when you load it.** Save your work first. Load your project after the restart.

## Firmware lock

It works only on the **MPC XL, firmware 3.10.1.12**.

- The loader checks the MPC program's SHA-256 before loading anything, and stops if it differs.
- The Menu tile also checks the program's build ID and the SHA-256 of each of the 6 places it hooks. If
  anything differs, it installs nothing.
- **After a firmware update the app will not load.** Your MPC still works normally. A new version of the
  tile, built for the new firmware, is needed.

## Electrical

- Check that your synth's pitch input accepts the MPC's CV range (0–5 V). Measure it with a multimeter if
  you are unsure.
- Keep phantom power **off** on the input the synth is connected to. Start with the input gain low.
- Modular synths often have very hot audio outputs. Use an attenuator or mixer between the synth and the
  MPC if needed.

## While the app is open

- The MPC is really in **Main** mode behind the app: pads, banks, transport and Q-Links still act on Main.
- During a measurement, the app plays notes on CV 1 and CV 2. Disconnect anything else from those outputs.
- Correction applies to **CV 1 pitch** only, and only while a profile is turned on. With correction off,
  or if anything is wrong with the profile, the MPC's CV passes through unchanged.

## No warranty

This is unofficial software, provided as is (see the MIT licence). It is not made, supported or endorsed
by Akai Professional or inMusic. Akai's own terms for your MPC still apply.
