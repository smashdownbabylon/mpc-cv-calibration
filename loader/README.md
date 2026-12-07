# Customizations loader

`mpc-custom-load.sh` loads in-memory customizations into the MPC XL software from a folder on a drive,
without changing the MPC's system. The CV Calibration app is delivered this way.

## Commands

`sh mpc-custom-load.sh {plan|stage|install|apply --yes|status|revert}`

| Command | What it does |
|---|---|
| `plan` | Read-only: lists the enabled parts and checks their hashes |
| `stage` | Copies or unpacks every part into `/run/mpc-custom/<id>`, and runs the `prepare` parts |
| `install` | `stage`, then writes the drop-in and starts the services. Does **not** restart the MPC. |
| `apply --yes` | `install`, then restarts the MPC software once |
| `status` | Shows the drop-in, the staged parts and the services |
| `revert` | Removes the drop-in, the staged files and the services. The MPC is stock at its next start. |

Don't use `install` to refresh a running session: it reruns `prepare`, which recreates the shared buffers
that the hooks opened when the MPC started.

## Finding the drive

In this order:

1. `MPC_SSD_UUID`, if set: the drive with that filesystem UUID;
2. the drive the loader itself is on;
3. a search of `/media`, `/run/media` and `/mnt` for `MPC-Apps/customizations/manifest.env`.

If the search finds more than one, the loader stops and asks you to set `MPC_SSD_UUID`.

## Layout

```
MPC-Apps/customizations/
  mpc-custom-load.sh
  manifest.env              ENABLED="10-cv-tile 15-cv-shadow-bridge ..." (load order)
  custom.d/<NN-name>/
    meta.env                what the part is, and the SHA-256 of its file
    <file>                  the .so, or a .tar.gz for services and prepare steps
```

`meta.env` fields:

| Field | Meaning |
|---|---|
| `TYPE` | `preload` (added to the MPC's `LD_PRELOAD`), `service` (a helper started with `systemd-run`), or `prepare` (run once before the restart) |
| `NAME`, `ENABLED` | Display name; `0` disables the part |
| `SO` or `RUNTIME_TAR` + `EXEC` | The file, and for archives the program to run |
| `SHA256` | Required. A part whose file does not match is not loaded. |
| `ARM_BUDGET`, `ARM_FILE` | For preloads: how many MPC starts the part may run for (1 = this start only) |
| `ENV` | Environment variables for the MPC (preloads) or the service |

The drive may be mounted `noexec`. That's why every file is copied into memory and run from there.

## Tests

`sh tests/run-all.sh` runs the loader against a fake drive and a fake `/run`, with stand-ins for
`systemctl`, `systemd-run` and `pidof`. It needs no device.

## USB trigger

`usb-trigger/autorun.sh` goes at the top level of a USB stick. With the MPC's Developer Mode on, the MPC
offers to run it when the stick is inserted. It finds the drive, starts `apply --yes` as its own systemd unit
(so the MPC restart cannot cut it off), and writes the result to `mpc-custom-result.txt` on the stick. If
the running MPC already has the customizations, it does nothing.
