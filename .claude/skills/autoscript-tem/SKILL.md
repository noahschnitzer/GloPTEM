---
name: autoscript-tem
description: Write, review or debug Python code that talks to a Thermo Fisher TEM through AutoScript (autoscript_tem_microscope_client, TemMicroscopeClient), including reading stage or probe state, STEM and camera capture, 4D-STEM, and anything in src/gloptem/microscope/. Use before writing any AutoScript call.
---

# AutoScript TEM for GloPTEM

Read [docs/autoscript.md](../../../docs/autoscript.md) before writing any code. It has the checked call names, units, pitfalls and open questions. Start from [examples/autoscript_read_state.py](../../../examples/autoscript_read_state.py) for anything that reads state.

## Rules

- **This controls a real, expensive instrument.** Never connect to the microscope, trigger an exposure or run hardware code unless the user explicitly asks for that run and says that the operator is present.
- **Version 1 reads state and captures images only.** Do not write stage moves, or assign to lens, deflector, focus, voltage, vacuum or detector properties. If asked to, point to the safety section of PLAN.md and confirm first.
- **Never invent a call.** If it is not in the guide, look in the installed client's source (`autoscript_tem_microscope_client`) and check the signature, units and deprecation note. If the client is not installed, say that the call is unchecked.
- **Everything is SI:** metres, radians, seconds, volts. Convert only for display.
- **Say what is untested.** The guide was checked against client 1.17.0, not on the microscope. Do not present the open questions in its last table as settled.
- **Do not copy AutoScript source, manuals or packages into the repo**, and do not commit microscope addresses.

## Before finishing

1. Compare every AutoScript attribute path with the guide or the installed client.
2. Look for accidental writes: any `microscope.… = …`.
3. Check that any `unblank()` is paired with `blank()` in a `finally`.
4. Test against a fake client, including a value that raises an error.
5. List what still has to be checked on the microscope.

When the team learns something at the microscope, update `docs/autoscript.md`.
