# First microscope session: step by step

**Aim:** find out how our microscope's stage and scan really behave, and record one good session. GloPTEM places images using guesses until we have this.

**Safety**
- GloPTEM only reads. It does not move the stage, change a lens or take an image. **The operator does all of that.**
- The responsible operator is present from connecting to disconnecting, and can stop GloPTEM at any time with Ctrl+C. The microscope carries on without it.
- Use a robust sample, not anything precious or sensitive to the beam.

**If time is short,** do parts 1 to 4 first. They matter most. Skip from the bottom.

**Roles:** one person operates, one runs GloPTEM, one writes notes.

## Before the day

- [ ] AutoScript is licensed on our microscope. Server version: `________`
- [ ] Ask the microscope's administrator whether AutoScript needs a key approved for our computer
- [ ] Choose the computer that will run GloPTEM. It must reach the microscope over the network **and** the folders where Velox and GMS save
- [ ] Install GloPTEM and the AutoScript client on it, and run `gloptem simulate test` and `gloptem open test`. **Check that the map appears.** It needs to be built first (see the README), and the microscope computer may have no internet
- [ ] Choose a FIB lamella or similar, with landmarks that can be recognised at every magnification
- [ ] Ask the operator to save every image, or turn on automatic saving. GloPTEM sees only saved files
- [ ] Find out where files are saved. Velox: `________________` GMS: `________________`
- [ ] Check the free disk space. One 4D-STEM scan can be over 10 GB

## 1. Connect and check (nothing moves)

- [ ] **Compare the clocks.** Show the time with seconds on each computer, side by side. Work out how many seconds to *add* to that computer's time to get the GloPTEM computer's time

  | | Start | End |
  |---|---|---|
  | Microscope computer (Velox) | | |
  | Gatan computer (GMS) | | |

- [ ] With the operator ready, read the state once:

  ```bash
  gloptem check --host <address>
  ```
- [ ] `is_simulator` says `False`
- [ ] Compare with the microscope's own screen. GloPTEM shows metres and radians

  | | GloPTEM | Microscope's screen | Same? |
  |---|---|---|---|
  | Stage x, y (1e-6 = 1 µm) | | | |
  | Alpha, beta (0.01745 = 1°) | | | |
  | Scan rotation | | | |
  | Field of view | | | |
  | STEM defocus | | | |
  | High tension | | | |

- [ ] Note anything listed under `unavailable`: `________________`
- [ ] Ask: is there a piezo stage, and is it used? `____` **If so, leave it off today.** Its moves do not show in the stage reading
- [ ] Ask: can the holder tilt on a second axis by hand? `____`

**If it does not connect,** do not spend the session on it. Leave out `--host` in part 2 and carry on: the saved files still hold the stage position.

## 2. Start recording

- [ ] Run `gloptem` and open the printed address. Browse to the Velox and GMS folders.
  Enter the clock differences from part 1 in **Advanced settings**. Enable **Microscope logging**
  only if the connection check succeeded and the operator is present. Select **Start session**.
  Leave it running until the end. Use **Resume** if you restart.

  Alternatively, use the command line with the same settings.

  ```bash
  gloptem live ./2027-01-20_lamella_01 --host <address> \
      --watch <Velox folder> --watch <GMS folder> \
      --velox-clock <seconds> --gms-clock <seconds> \
      --operator "<name>" --specimen "<sample>"
  ```
- [ ] Open the address it prints
- [ ] Save one image. It should be listed within about 10 seconds
- [ ] **Watch the microscope for a minute.** Does anything flicker, slow down or beep? `____` If so, stop, and start again with `--interval 5`
- [ ] While Velox scans a slow image, does GloPTEM report "No readings"? `____`

**If it stops,** run the same command again. It continues the same session and picks up files it missed.

## 3. A nested set

Keep scan rotation at 0 and do not move the stage between these. Write down each file name.

- [ ] **Overview,** wide enough to show the edges of the lamella. This becomes the map, so take it first
- [ ] **Intermediate,** about a third of the overview's width. A much narrower one is hard to find in a noisy overview
- [ ] **Close,** about a tenth of the intermediate's width, with something other than lattice in view
- [ ] Check the map. Do they land in the right places? `____`

**Reference feature:** choose one thing that is easy to recognise at the intermediate magnification. You will return to it. Describe it: `________________`

## 4. Which way things move

This is the most valuable part. Use the intermediate magnification, and save an image at each step. Move by about a quarter of the field, so that the reference feature stays in view.

| | Do this | Feature moved on screen (left, right, up, down) | File |
|---|---|---|---|
| a | Starting position, scan rotation 0 | | |
| b | Stage **x** + one step | | |
| c | Back to start | | |
| d | Stage **y** + one step | | |
| e | Back to start | | |
| f | Scan rotation **+30°** | turned clockwise / anticlockwise | |
| g | Still at +30°: stage **x** + one step | | |
| h | Back to start, scan rotation 0 | | |
| i | Beam shift to one side, stage still | | |
| j | Beam shift back | | |

- [ ] Take the same view in GMS as well, if we will use it. Is it turned or mirrored compared with Velox? `____`

## 5. How far the stage slips

- [ ] Centre the reference feature and save an image. Write down stage x and y: `________________`
- [ ] Move at least 20 µm away, then type in the **same x and y** to come back. Save an image
- [ ] Repeat, approaching from the opposite side. Save an image
- [ ] Repeat twice more, if there is time

Do not re-centre the feature between these. How far it misses by is the answer.

## 6. Tilt

- [ ] At alpha 0, save an overview-sized image and an intermediate one
- [ ] Do the same at about 1, 2, 3, 4 and 5 degrees, then -2 and -5. Keep the reference feature in view, moving the stage if needed
- [ ] Return to 0 and save both again
- [ ] Repeat with beta, if the holder has it
- [ ] Does GloPTEM list each tilt? `____`

## 7. Drift

- [ ] Move about 20 µm, then come back to the reference feature
- [ ] Straight away, save the same image every 30 seconds for 5 minutes, touching nothing

## 8. 4D-STEM and spectra

- [ ] In GMS: take a survey image, draw the scan region on it, and run a small 4D-STEM scan. **Save the survey image as well as the scan.** It holds the position
- [ ] The same for a small EELS or EDS map, if wanted
- [ ] Do not move the stage between the survey and the scan
- [ ] Check the map. Is each scan inside its survey, where it was drawn? `____`

## 9. If there is time

- [ ] Cryo or biasing: the reference feature before and after cooling, refilling or each voltage step. Write down the times
- [ ] One area in focus, then at a few known defocus steps, at lattice resolution

## Before leaving

- [ ] Save the reference feature one last time
- [ ] Compare the clocks again, and fill in the table in part 1
- [ ] Stop GloPTEM with Ctrl+C. **Tell the operator that it has disconnected**
- [ ] Copy away the session folder **and** the original Velox and GMS files. The session only points to them
- [ ] On another computer, check that it opens with `gloptem open`

## Notes

Write the time beside each. Include anything odd: a jump, a refocus, an image to ignore, something bumped. None of this can be worked out later.

| Time | What happened |
|---|---|
| | |
| | |
| | |

## Afterwards

- [ ] Fill in the answers at the end of [autoscript.md](autoscript.md)
- [ ] Give parts 4 to 7 to whoever is working on the geometry, to replace the guesses in `Assumptions`
- [ ] Never commit the microscope's address or raw data to the repository
