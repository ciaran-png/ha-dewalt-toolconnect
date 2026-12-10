# 02: BLE advertisement and GATT protocol notes (DEWALT Tool Connect)

> **Interoperability note:** This document records functional facts only (field offsets, model codes and GATT UUIDs) so Home Assistant can work with tags the user owns. No vendor source code, firmware or app binaries are stored in this repository. Only the `DCE041` Rev 1 rows below were verified on hardware.

---

## 1. Discovery Fingerprints

DEWALT Tool Connect devices are expected to advertise the following. Only the `DCE041` Rev 1 was checked:
- **Advertised 16-bit Service UUID:** **`0000face-0000-1000-8000-00805f9b34fb`** (`0xFACE`)
- **Bluetooth SIG Company ID:** **`0x00FE`** (`254` decimal: *Stanley Black and Decker*)
- **Model code:** each frame carries a 3-byte Product Type Index (`PTI`) that identifies the model.

---

## 2. Passive BLE Advertisement Frame (verified on `DCE041` Rev 1)

Empirically verified over-the-air on `DCE041` (`HW: V1`, `FW 01.05.0120`). When `bleak` strips the 2-byte little-endian Company ID (`fe 00`), `payload` is **20 bytes** (`buf = b"\xfe\x00" + payload` = **22 bytes**):

- **Uncommissioned idle (`payload`, 20 B):** `fe aa bb cc dd ee fe 01 02 00 00 00 00 00 00 00 00 00 00 00` *(tx every ~9.6 s; returns to warehouse sleep after ~20 s)*
- **Button currently held (`payload`, 20 B):** `fe aa bb cc dd ee fe 01 02 40 00 00 00 00 00 00 00 00 00 00` *(`0x40` while held; holding >10 s powers tag back off, ~5–6 s pairs cleanly)*
- **Commissioned steady (`payload`, 20 B):** `fe aa bb cc dd ee fe 01 02 80 00 00 a9 00 00 00 00 01 75 14` *(steady every ~6 s interleaved with an Apple iBeacon `0x004C` frame on `beacon_uuid`)*

### Tag / Chip Variants & PTI Codes

| Model | PTI Code (`buf[2, 10, 9]`) | Voltage Byte | Status | Notes |
|---|---|---|---|---|
| **`DCE041` (Rev 1)** | `FE 02 01` | `buf[14]` (`payload[12]`) | **Verified on hardware** | `cell_health` in `buf[13]` bits `1..2` (`0` = Excellent); ambient temp at `buf[20]` (`payload[18]`, `raw - 40 ≈ °F`); `c374034f-…` pair + `18ea0000-…` tag service |
| `DCE041` (Rev 2) | `FE 02 02` | `buf[12]` (`payload[10]`) | Not verified | Expected to use a different pairing service |
| `DCE041` (Rev 3) | `FE 02 03` | `buf[12]` (`payload[10]`) | Not verified | May add a pairing-mode bit (`buf[11]` bit `5`) |
| `DCE042` Chip | `FD 03 01` | `buf[12]` (`payload[10]`) | Not verified | Tool pocket chip (`CR2032`) |
| `DCE045` Tag | `FE 02 04` | `buf[12]` (`payload[10]`) | Not verified | |

The integration treats every row except `DCE041` Rev 1 as passive only: it reads the commissioned flag, the button flag and the raw voltage byte, and offers no commissioning or Identify.

### Verified `buf` Field & Bit Map (`buf = fe 00 + payload`)

| `buf` Byte(s) | `payload` Byte(s) | Bit(s) | Field | Home Assistant Entity Mapping |
|---|---|---|---|---|
| `0..1` | - | - | `company_id` | `fe 00` (`0x00FE`, Stanley Black & Decker) |
| `2, 10, 9` | `0, 8, 7` | - | `pti` (3 bytes) | Auto-selects exact DEWALT model (`FE0201` = `DCE041` Rev 1) |
| `3..8` | `1..6` | - | `mac_address` (6 B, **little-endian**) | **The tag's real MAC, unencrypted** (`reversed(payload[1:7])`) |
| `11` | `9` | **`bit 6` (`0x40`)** | **`is_button_pressed`** | **`event` / `binary_sensor`: live while physically held** |
| `11` | `9` | **`bit 7` (`0x80`)** | **`is_commissioned`** | `1` when active, `0` when factory shelf-sleep |
| `13` (`FE0201`) | `11` | `bits 1..2` | `cell_health` | `0` = Excellent (`sensor` / diagnostic) |
| **`14`** (`FE0201`) | **`12`** | - | **`current_voltage`** | **Live `CR2450` voltage byte** (e.g. `0xA6`–`0xA9` on fresh cell) |
| **`20`** (`FE0201`) | **`18`** | - | **`temperature`** | **Live ambient temperature** (`raw - 40 ≈ °F`, verified at `0x75 = 77°F / 25°C` and `0x74 = 76°F`) |

---

## 3. Verified GATT Services & Zero-Cloud Control Sequences (`DCE041` Rev 1)

### Services & Characteristics (`DCE041` `HW: V1`, `FW 01.05.0120`)
- **Pairing / Commissioning (`c374034f-4c74-bebe-8d47-76c39307c400`):**
  - `…c401`: `pairing_control` (`read, write`)
  - `…c402`: `commission_uuid` (`read, write`: `01` commissioned, `00` unpaired)
  - `…c403`: `first_pairing_date` (`read, write`: 4-byte uint32 LE Unix epoch)
  - `…c404`: `auth_password` (`write`: 8-byte ASCII `[A-Z0-9]{8}` owner password)
  - `…c405`: `authentication_result` (`read`: read `01` after an Identify with the correct password, twice on 2026-12-10; the value for a wrong password is not known)
  - `…c408`: `beacon_uuid` (`read, write`: 16-byte iBeacon UUID)
  - `…c40b`: `beacon_control` (`read, write`: `01 ff 01` enables steady dual beaconing)
- **Tag Service (`18ea0000-5b42-11e6-bdf4-0800200c9a66` on Rev 1; `18ea8290-…` on Rev 2+, not verified):**
  - **`18ea0001-5b42-11e6-bdf4-0800200c9a66`** *(Rev 1)* / **`18ea82ba-…`** *(Rev 2+, not verified)*: **`identify`**: uint16 LE blink duration in seconds (`0a 00` = 10 s blue LED blink).

### A. Local Zero-Cloud Commissioning Sequence (Unpaired Tag)
Before step 2, the integration and `tools/dewalt_ble_probe.py` read `c402` and write nothing if it reads `01` or any value other than `00`. Writing a new password over an existing owner password is never attempted.

Through an ESPHome Bluetooth proxy, a factory tag refuses this `c402` read with GATT error 8 (insufficient authorization), seen on all three attempts on 2026-12-10 that connected through a proxy. When the read is refused and the link is still up, the integration relies on the advertisement that opened the session, which reported the button held and the tag not commissioned, and goes on to step 2. A lost link, a timeout or a missing `c402` still means nothing is written.

1. Hold tag button for **5–6 seconds** so `payload[9]` advertises `0x40` (`is_button_pressed = 1`), connect, and complete OS BLE bonding. Verified from a computer. Through Home Assistant the integration connects with `pair=True`. Through an ESPHome proxy the connection succeeded and every write in steps 2 to 6 was acknowledged, but the logs do not show whether a bond formed, and the `c402` read on that connection was refused for insufficient authorization. Through Home Assistant's local adapter (BlueZ), `pair=True` failed with `org.bluez.Error.AuthenticationFailed`, so commissioning there is not verified.
2. Write **`c404` (`auth_password`)** = 8-byte ASCII `[A-Z0-9]{8}` owner-generated password.
3. Read **`c403` (`first_pairing_date`)**; if zero, write `<uint32_le unix_timestamp>`.
4. Write **`c408` (`beacon_uuid`)** = 16-byte UUID.
5. Write **`c40b` (`beacon_control`)** = `01 ff 01`.
6. Write **`c402` (`commission_uuid`)** = `01` → disconnect.

### B. Authenticated `Identify` (10-Second Blue LED Blink)
1. Connect on next advertisement (`~6 s` interval) and write **`c401` (`pairing_control`)** = `01`.
2. Write **`c404` (`auth_password`)** = `<8-byte ASCII owner password>`.
3. Write **`18ea0001-…` (`identify`)** = `0a 00` (`uint16_le = 10` seconds) → disconnect.

Verified from a computer, and on 2026-12-10 through Home Assistant 2026.11.3 and an ESPHome Bluetooth proxy, twice: once with an existing password and once with the password from a commissioning run through Home Assistant. Identify connects without asking for bonding, every write was acknowledged, `c405` read `01` afterwards, and on the second run the blue LED blink was seen. Not run through Home Assistant's own local Bluetooth adapter.

### C. Clean Factory Unpair (Return to Warehouse Sleep)
1. Connect and write **`c404` (`auth_password`)** = `<8-byte ASCII owner password>`.
2. Write **`c402` (`commission_uuid`)** = `00` → disconnect (tag immediately stops steady beaconing and returns to shelf-sleep).
