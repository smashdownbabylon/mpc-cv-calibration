# Install and remove

> Before you start, read [Safety and limits](SAFETY.md). This is made for an **MPC XL with MPC 3.11.0.12**.

## 1. Install Hooky

Follow [Hooky's install steps](https://github.com/smashdownbabylon/hooky#install). They include switching on **Enable Enhancements**, which shows tiles in the MPC's menu.

## 2. Copy the files

1. Download `mpc-cv-calibration-<version>.zip` from the Releases page and unzip it.
2. Copy `Launchers` and `MPC-Apps` to the **top level** of the drive that has Hooky. Those folders are already there: **add to them, don't replace them**. (On a Mac, copy the folders *inside* them: `cv-calibration` into `Launchers`, and the three `..-cv-...` folders into `MPC-Apps/hooks`.)

## 3. Add the hooks to Hooky's list

Open `MPC-Apps/hooks/hooks.env` in a text editor and add the three names, in this order:

```sh
ORDER="00-input 05-cv-prepare 10-cv-correct 11-cv-audio-tap"
```

Keep any other hooks you have in the list. `00-input` comes with Hooky; the app needs it for the data wheel.

## 4. Load it

1. Save your project, then tap **Hooky**. The MPC software restarts once.
2. Load your project.
3. Open the **CV Calibration** tile. The top right says **Live reference** when everything is loaded.

Do step 1 once after each power-on. Your profiles and settings are kept.

The first time, the app takes a few seconds to unpack. If touches land in the wrong place, make an empty file `/data/cv-calibration/touch.recalibrate` over SSH and open the app again: it asks you to touch four targets.

## Coming from v0.1.0

Your profiles are found automatically, and so is the one you had turned on. Delete `MPC-Apps/customizations` from the drive, and stop using the USB trigger stick.

## Remove

- **For now:** switch the MPC off and on again. It's stock until you tap Hooky.
- **For good:** take the three names out of `hooks.env`, then delete `Launchers/cv-calibration` and the three folders in `MPC-Apps/hooks`. Your profiles stay in `/data/cv-calibration/` on the MPC; delete that folder over SSH if you want them gone too.
