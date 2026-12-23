# 01: Pre-arrival hardware and BLE recon (DEWALT DCE041, FCC ID YJ7DCE041)

These are the notes written before the tag arrived, plus the capture plan that was then followed. The verified results are in `02-PROTOCOL-SPEC.md`.

## 1. Hardware facts from public sources

- Manufacturer: Stanley Black & Decker, Inc. FCC grantee code `YJ7`. FCC records can be searched at https://www.fcc.gov/oet/ea/fccid.
- Bluetooth SIG company identifier: `0x00FE` (254 decimal, Stanley Black and Decker).
- RF test lab: Laird Connectivity, report `TR316161`, in the public FCC filing.
- Battery: sealed 3.0 V CR2450 coin cell. Rule for testing and for the integration: never hold a GATT connection open in the background. Rely on passive advertisements and short connect, write, disconnect sessions for Identify.
- Activation: out of the box the tag may be asleep. Hold the front button for 3 to 5 seconds until the blue LED blinks to wake it.

## 2. First-hour capture plan

### Step 1: passive 0x00FE capture while unpaired

1. Start the filtered scanner before pressing the button:
   ```bash
   python3 tools/dewalt_ble_probe.py scan --duration 120 --out ../captures_unpaired.jsonl
   ```
2. Hold the DCE041 button for 3 to 5 seconds until the blue LED blinks.
3. Record the `manufacturer_data[0x00FE]` payload bytes while the tag is unpaired and idle, while the button is held, and while it is still or moving.
4. macOS reports a CoreBluetooth UUID instead of the radio address. A Home Assistant adapter or ESPHome proxy shows the real address. The integration does not depend on it, because the advert carries the tag's MAC.

### Step 2: read-only GATT listing while unpaired

```bash
python3 tools/dewalt_ble_probe.py gatt <ADDRESS_OR_UUID>
```

This lists services and characteristics and reads only a short allowlist of non-secret values (commissioned state, battery level, model, firmware and hardware revision). It subscribes to nothing.

### Step 3: compare with the official app

Some Tool Connect devices only start their normal beacon schedule after setup in the official app. A capture of the app's own pairing and Identify traffic from your own phone (for example an iOS PacketLogger or Android HCI snoop log) shows which characteristics are written. Then rerun the scanner to record the beacon interval and payload after activation.
