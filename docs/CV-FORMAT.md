# CV message format (MPC XL, 3.10.1.12 and 3.11.0.12)

This is how the MPC software sends CV values to the XL's CV hardware, as seen from inside the MPC process.
It was worked out by observation on the device, and the correction hook depends on it.

## Transport

The MPC writes CV messages as MIDI bytes to the ALSA raw MIDI device **`/dev/snd/midiC0D0`**, on
**MIDI channel 16**.

## CV 1 pitch

One pitch value is a **14-bit code** (0–16383), sent as two Control Change messages in a single write:

| Bytes | Meaning |
|---|---|
| `BF 00 mm` | CC 0 on channel 16: the high 7 bits of the code |
| `BF 01 ll` | CC 1 on channel 16: the low 7 bits of the code |

`code = mm × 128 + ll`

## Codes and notes

The code range covers the CV output's full voltage range (about 0–5 V, so the middle code 8192 is about
2.5 V). Notes are spaced by **273 codes per semitone**, which is about 1 V per octave. For MPC notes:

```
note(code) = 60 + (code − 6553) / 273      # code 6553 = MIDI note 60 (C4)
```

## Other messages

The gate (CC 2 and CC 3) and all other messages are passed through unchanged by the correction hook.
The hook only touches writes to the MIDI device that contain the exact `BF 00 mm BF 01 ll` pattern.
