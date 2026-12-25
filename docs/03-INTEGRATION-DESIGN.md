# 03: Integration design

How the Home Assistant integration in `custom_components/dewalt_toolconnect/` is put together, and the rules it keeps. The protocol facts it relies on are in `02-PROTOCOL-SPEC.md`.

## Modules

- `parser.py`: decodes the `0x00FE` manufacturer data. It extracts the 3-byte PTI model code, the tag MAC carried in the frame, the button-held bit (`0x40`), the commissioned bit (`0x80`), and for `DCE041` Rev 1 the cell health code, the raw voltage byte and the temperature byte.
- `models.py`: turns a decoded advert into entity values. Values the tag does not send are reported as unknown, not left at an old value.
- `coordinator.py`: a passive Bluetooth coordinator. It listens on every adapter and proxy and never connects. Every 30 seconds it re-reads signal strength and the nearest scanner from Home Assistant's own cache, which uses no radio time.
- `config_flow.py`: discovery, setup, local commissioning, and the options flow for the owner password.
- `gatt.py`: the three GATT sequences from `02-PROTOCOL-SPEC.md` section 3 (commission, Identify, unpair). The integration uses commission and Identify. It never calls unpair.
- `sensor.py`, `binary_sensor.py`, `button.py`: the entities listed in the README.

## Rules the code keeps

1. **Passive first.** Sensors come from advertisements only. Nothing connects unless the user presses Identify or runs commissioning.
2. **Short sessions.** Each GATT session is one connection, capped at 15 seconds, and always ends with a disconnect, even on error. One session at a time per tag.
3. **No password overwrite.** Commissioning writes only when the newest advert shows the button held and the tag not commissioned, and the tag's commissioned characteristic (`c402`) does not read `01` or an unknown value inside the session. `00` goes on. A refused read on a live link also goes on, because the advert that opened the session already reported "not commissioned" with the button held; a factory tag refuses this read through an ESPHome proxy (GATT error 8). `01`, any other value, an empty read, a lost link, a timeout or a missing `c402` means nothing is written.
4. **No Identify on a factory tag.** Identify is refused when the newest Tool Connect advert says the tag is not commissioned.
   A Bluetooth error is not a wrong password: reauth starts only when the link is up and the tag answers the password write (`c404`), or the Identify write after it, with GATT error 8 (insufficient authorization). Error 5 is about pairing the link and does not count. A missing characteristic clears the cached service list.
5. **Unique per tag.** Entries are keyed by the MAC inside the advert, so random or platform-specific addresses and several proxies still give one device.
6. **The password stays private.** It is stored in the config entry, shown once after local commissioning, and never logged or put in an error message. Tests check this.
   Acknowledged is not confirmed: once every commissioning write is acknowledged, the entry is added with the password at once, with no wait for an advert in between. The done screen says that the tag accepted the settings, and the Commissioned sensor shows when the tag itself says it is set up. After a failed write the adverts are watched for up to 15 seconds, because the last write may have landed with its reply lost. If Home Assistant stops after the first write and before the entry exists, a stop listener adds the entry with the password, unless a write failed and an advert heard since then says the tag is not set up.
7. **Verified paths only.** Commissioning and Identify are offered only for `DCE041` Rev 1 (PTI `FE0201`). Other models are passive only. Through Home Assistant (2026-12-10, Home Assistant 2026.11.3), Identify and local commissioning are verified through an ESPHome Bluetooth proxy, and the LED blink was seen on an Identify after that commissioning. Identify and commissioning through Home Assistant's own local Bluetooth adapter are not verified: commissioning failed there with a BlueZ authentication error on `pair=True`. Other hardware revisions and the `c405` value for a wrong password are not verified.

## Testing without hardware

`tests/` runs without Home Assistant installed, using light stand-ins in `tests/ha_stubs.py`. Fake Bluetooth clients record every read and write, so the tests check the exact order of GATT operations, that sessions always disconnect, and that the password never reaches a log line. Set `DEWALT_HA_PYTHON` to a Python that has Home Assistant installed to also run `tests/test_real_ha.py`, which imports every module against the real install.
