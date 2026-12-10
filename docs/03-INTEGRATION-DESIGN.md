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
3. **No password overwrite.** Commissioning writes only when the newest advert shows the button held and the tag not commissioned, and the tag's commissioned characteristic (`c402`) reads exactly `00` inside the session. Any other value, an empty read or a read error means nothing is written.
4. **No Identify on a factory tag.** Identify is refused when the newest Tool Connect advert says the tag is not commissioned.
5. **Unique per tag.** Entries are keyed by the MAC inside the advert, so random or platform-specific addresses and several proxies still give one device.
6. **The password stays private.** It is stored in the config entry, shown once after local commissioning, and never logged or put in an error message. Tests check this.
7. **Verified paths only.** Commissioning and Identify are offered only for `DCE041` Rev 1 (PTI `FE0201`). Other models are passive only. Through Home Assistant, Identify is verified through an ESPHome Bluetooth proxy (2026-12-10, Home Assistant 2026.11.3, no bonding needed). Identify through a local adapter and commissioning through either path, including bonding with `pair=True`, are not yet verified.

## Testing without hardware

`tests/` runs without Home Assistant installed, using light stand-ins in `tests/ha_stubs.py`. Fake Bluetooth clients record every read and write, so the tests check the exact order of GATT operations, that sessions always disconnect, and that the password never reaches a log line. Set `DEWALT_HA_PYTHON` to a Python that has Home Assistant installed to also run `tests/test_real_ha.py`, which imports every module against the real install.
