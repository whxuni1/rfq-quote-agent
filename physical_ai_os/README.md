# Physical AI OS v1 — fenced robot cell

One fixed industrial robot, one safety fence, one bypass process. The process
suggests a goal pose, a hold, or a short notice. It does not command a joint,
a servo enable, a brake, or an emergency stop.

The key switch only stops new suggestions. It is not an emergency stop. The
emergency-stop circuit is wired to the safety controller and does not enter
this process.

Numbers in `kernel/budgets.py` are design budgets so timeouts can be tested.
They are not measurements and they are not a performance claim. This package
does not claim conformance with ISO 10218, ISO 13849, IEC 62061, IEC 61508,
or any SIL, PL, or ASIL.

Not in this tree: vehicle, industrial-equipment, and energy adapters; mobile
robots; fence-free collaboration; multi-robot yield; a plant cloud; a
natural-language command path; a vendor model API; fieldbus coils; OPC UA
control nodes; joint servos; a safety-PLC claim; automatic policy learning.

## Run the tests

From the repository root, with no network and no hosted model:

```bash
python -m pytest physical_ai_os/tests -q
```

`RECOMMENDATION` is used only when `run_expiry_experiment` reports that the
port drops an expired suggestion. Otherwise the cell stays on `DISPLAY_ONLY`.
The choice is that boolean, not a robot brand.
