# Install and remove

> Before you start, read [Safety and limits](SAFETY.md). This works only on an **MPC XL with firmware 3.10.1.12**.

## 1. Turn on Developer Mode

Turn on the MPC's own **Developer Mode** (and, if you want to run the loader from a computer, **SSH**). With
Developer Mode on, the MPC offers to run a script named `autorun.sh` when you connect a drive that has one.
You can switch it off again at any time.

## 2. Copy the files to a drive

1. Download `mpc-cv-calibration-<version>.zip` from the project's GitHub Releases page, and unzip it. You
   can check the download against the `.sha256` file next to it.
2. Copy the `MPC-Apps` folder from inside it to the **top level** of a drive the MPC can see: for example an SSD in the
   drive bay, or a USB drive. You should end up with `MPC-Apps/customizations/` on that drive.
3. Copy `usb-trigger/autorun.sh` to the **top level** of a separate small USB stick. This is the **trigger
   stick**.

Only one connected drive may hold `MPC-Apps/customizations`. If you need more than one, open `autorun.sh`
and set `SSD_UUID=` to the filesystem UUID of the drive to use.

## 3. Start it

Do this after each power-on, whenever you want the app:

1. Switch the MPC on and wait for it to start normally.
2. Insert the trigger stick. The MPC offers to run `autorun.sh`: tap to run it.
3. The MPC restarts **once**, now with the CV Calibration app.
4. **Now** load your project. (The restart closes whatever project was open.)

The trigger writes what happened to `mpc-custom-result.txt` on the stick. Running it again before the next
power-off does nothing.

From a computer, with SSH on: `ssh root@<mpc-ip>`, then
`cd "/media/<drive name>/MPC-Apps/customizations" && sh mpc-custom-load.sh apply --yes`.

## 4. Find the app

Open **Menu** and find the **CV Calibration** tile (you can move it like any other tile). Tap it to open the app; press
**Main** to leave it. Then follow the screens (see the [README](../README.md#using-the-app)).

## Remove

- **For now:** switch the MPC off and on again. It starts stock, and stays stock until you run the trigger.
- **Undo a load without powering off:** over SSH, run `sh mpc-custom-load.sh revert`, then
  `systemctl restart acvs` (this restarts the MPC software).
- **For good:** delete the `MPC-Apps/customizations` folder from the drive, and the `autorun.sh` from the
  stick. Your calibration profiles are kept in `/data/cv-calibration/` on the MPC. Remove that folder over
  SSH if you want them gone too.

**After removing,** you may see **Main** in the Menu slot where the CV Calibration tile was. The MPC remembers
the slot but no longer knows the tile, so it shows Main there. Move or reset that Menu slot if it bothers you.
