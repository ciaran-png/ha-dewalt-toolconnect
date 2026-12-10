# DEWALT Tool Connect for Home Assistant

A local Bluetooth Low Energy (BLE) integration for DEWALT Tool Connect tags. It reads the tag's advertisements passively, so you get temperature, a battery reading, a button flag and rough room presence in Home Assistant. With the tag's owner password it can also blink the tag's blue Identify LED. Everything stays on your network. There is no cloud account and no cloud call.

Built by Ciarán Trevino ([@ciaran-png](https://github.com/ciaran-png)).

<!-- ha-marketplace:exclude-start -->
[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ciaran-png&repository=ha-dewalt-toolconnect&category=integration)
[![Open your Home Assistant instance and start setting up DEWALT Tool Connect.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=dewalt_toolconnect)
<!-- ha-marketplace:exclude-end -->

## Supported hardware

| Device | Status |
|---|---|
| DEWALT `DCE041` Tool Connect Tag, hardware V1, firmware 01.05.0120 (PTI `FE0201`) | Verified on one real tag. Passive sensors. Identify and local commissioning through Home Assistant and an ESPHome Bluetooth proxy. Neither is verified through Home Assistant's own local Bluetooth adapter. |
| Other Tool Connect devices that send the same advertisement (`DCE041` Rev 2 and 3, `DCE045`, the `DCE042` chip) | Untested. They get passive sensors only: the commissioned flag, the button flag and the raw voltage byte. Those offsets have not been checked on real hardware. |

You need Home Assistant 2026.11 or newer, the Bluetooth integration, and at least one Bluetooth adapter or ESPHome Bluetooth proxy in range of the tag. Identify and commissioning also need a scanner that can open connections (a local adapter, or an ESPHome proxy with active connections turned on).

<!-- ha-marketplace:exclude-start -->
## Install

### Marketplace, one click

1. Click this button. Home Assistant opens the repository in the Marketplace. Until the catalog lists it, the Marketplace first offers to add it, and the first time it asks you to connect GitHub. Say yes. Choose **Install**, check the version, and choose **Install** again. A first install needs no restart.

   [![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ciaran-png&repository=ha-dewalt-toolconnect&category=integration)

2. When the install finishes, Home Assistant opens the setup page. To have the tag found instead, hold its button for 3 to 5 seconds until the blue LED blinks. It shows up under **Settings > Devices & services > Discovered**; click **Add** and pick one of the setup options below. You can also start it yourself:

   [![Open your Home Assistant instance and start setting up DEWALT Tool Connect.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=dewalt_toolconnect)

### Marketplace, by hand

1. Go to **Settings > Marketplace**.
2. In the upper-right corner, choose **Add from link**.
3. Enter `ciaran-png/ha-dewalt-toolconnect` and choose **Add**. The first time, the Marketplace asks you to connect GitHub.
4. Open **DEWALT Tool Connect**, choose **Install**, then **Install** again.

Home Assistant before 2026.11, with HACS, can't install this release. It needs 2026.11 or newer, and from 2026.11 the Marketplace replaces HACS.

### Manual

1. Copy `custom_components/dewalt_toolconnect/` into `/config/custom_components/` on your Home Assistant host.
2. Restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Set up a tag

1. Wake the tag if it is asleep: hold its button for 3 to 5 seconds until the blue LED blinks.
2. Home Assistant discovers it by manufacturer ID `254` (`0x00FE`) or service UUID `0xFACE`. Open the discovered card under **Settings > Devices & services**. You can also add it from **Add integration > DEWALT Tool Connect**.
3. Pick one of three options:
   - **Enter the existing owner password.** For a tag that is already set up. The password is 8 characters, A-Z and 0-9.
   - **Commission locally (no cloud).** Only for a factory `DCE041` Rev 1 tag that has never been set up. See below.
   - **Passive sensors only, no password.** You get the sensors but no Identify button. You can add a password later under **Configure**.

Each tag is keyed by the MAC address carried inside its advertisement, so a tag heard by several proxies is added once.

### Local commissioning

This sets up a factory tag without the DeWalt app or account.

1. Choose **Commission locally** and press **Submit**.
2. Hold the tag's button for 5 to 6 seconds, then let go. Do not hold it for more than 10 seconds: that powers the tag off. Home Assistant waits up to 30 seconds.
3. Home Assistant connects and reads the tag's commissioned state. If the tag reports commissioned or an unknown value, nothing is written. If the tag refuses the read while the link is up, which a factory tag does through an ESPHome proxy, Home Assistant relies on the advertisement that started the session, which reported "not commissioned" with the button held. It then writes a new random owner password, the first pairing date if it is empty, a new beacon UUID, turns on steady beaconing, and marks the tag commissioned. The session is capped at 15 seconds and always ends with a disconnect.
4. **The new owner password is shown once,** on the screen that confirms the new entry. Write it down. Home Assistant keeps a copy in the config entry, but deleting the entry or clearing the password removes that copy, and the tag cannot be unpaired or set up again without it.

If a write fails, a retry in the same setup reuses the same password. If the final write's reply is lost but the tag then advertises that it is commissioned, the entry is created with that password.

Commissioning through Home Assistant was verified on 2026-12-10, on Home Assistant 2026.11.3, through an ESPHome Bluetooth proxy: every write was acknowledged, the tag then advertised that it was commissioned, and temperature and cell health came back. Commissioning through Home Assistant's own local Bluetooth adapter is not verified: the one attempt failed to connect with a BlueZ authentication error. Home Assistant picks the scanner itself.

The connection through a proxy took 6 to 22 seconds. If the setup says it could not connect or saw no button press, press **Submit** again in the same setup and hold the button again. The same password is reused.

## Entities

| Entity | What it is |
|---|---|
| Temperature | Ambient temperature, raw byte minus 40, in °F (Home Assistant converts to your units). `DCE041` Rev 1 only. Unknown while the tag is not commissioned. |
| Coin cell raw voltage (diagnostic) | The raw voltage byte from the advertisement. No conversion to volts has been verified, so it has no unit. Unknown while the tag is not commissioned. |
| Cell health (diagnostic) | Excellent, Good, Low or Critical from a 2-bit code. `DCE041` Rev 1 only. Unknown while the tag is not commissioned. Only Excellent has been seen on real hardware. |
| Signal strength (diagnostic) | RSSI of the best recent advertisement, in dBm. |
| Nearest scanner | The adapter or proxy that heard the tag best. Useful for rough room presence. |
| Button held | On while the tag's button is held down. See below. |
| Commissioned (diagnostic) | On when the tag reports that it is set up. |
| Identify (button) | Blinks the blue LED for 10 seconds. `DCE041` Rev 1 only, and only while an owner password is stored. |

Identify was verified through Home Assistant on 2026-12-10, on Home Assistant 2026.11.3, through an ESPHome Bluetooth proxy that Home Assistant chose itself. It worked twice: once with the old password, and once with the password from a commissioning run through Home Assistant. Both times the tag acknowledged every write and the authentication result read back afterwards was `01`, and on the second run the owner watched the blue LED blink. Identify through Home Assistant's own local Bluetooth adapter has not been run.

Home Assistant only processes an advertisement when its payload changes. The integration re-reads signal strength and the nearest scanner from Home Assistant's own cache every 30 seconds. That uses no radio time and does not wake the tag.

### The button is a hold, not a tap

**Button held** follows the advertisements, and the tag only advertises every few seconds (about every 6 seconds when commissioned, about every 10 seconds when not). A quick tap will usually be missed. Hold the button for several seconds and let go before 10 seconds, because a hold of 10 seconds or more powers the tag off. After a power-off the last frame can still say "held", so the integration turns the sensor off once the newest advertisement is more than 12 seconds old, at the next 30 second cache check.

A held button has so far only been captured on an uncommissioned tag. Whether a commissioned tag reports a hold the same way is not yet confirmed.

## Battery

The tag has a sealed CR2450 coin cell that cannot be replaced. The integration is built around that:

- All sensors are passive. Listening costs the tag nothing.
- Nothing connects to the tag unless you press Identify or run commissioning.
- Each of those is one short connection, capped at 15 seconds, with a disconnect at the end even on error. There is no polling and no reconnect loop.

## Privacy and local operation

- No cloud. Everything runs on your Home Assistant host, its Bluetooth adapters and your proxies.
- The owner password lives only in the Home Assistant config entry. It is never logged and never put in an error message. The tests check this.
- Identify is refused if the tag's newest advertisement says it is not commissioned, so nothing is written to a factory tag by mistake.
- Anyone in Bluetooth range can hear a tag's advertisements, including its MAC address. That is how the tag works, not something this integration adds.

## How it was built

This is an interoperability project. The `DCE041` Rev 1 advertisement layout and the commission, Identify and unpair sequences were verified over the air on the maintainer's own tag. The notes are in `docs/`:

- `docs/01-PRE-ARRIVAL-RECON.md`: public hardware facts and the capture plan.
- `docs/02-PROTOCOL-SPEC.md`: the advertisement layout and the GATT sequences. Only the `DCE041` Rev 1 parts are verified.
- `docs/03-INTEGRATION-DESIGN.md`: how the integration is put together and the rules it keeps.

The repository holds no DeWalt source code, firmware or app binaries. DeWalt's own manuals and FCC filings are public: search grantee code `YJ7` at https://www.fcc.gov/oet/ea/fccid.

`tools/dewalt_ble_probe.py` is a command-line helper for a computer with Bluetooth. `scan` and `gatt` only listen and read a short list of non-secret values. `commission`, `identify` and `unpair` write to a tag. They never take the password on the command line. `commission` saves the new password to a file (by default `.local-tag.json`, which git ignores), refuses to overwrite an existing file, and never prints the password.

## Limits and open items

- Only one tag model and firmware has been tested.
- How the tag answers a wrong password is not known. The writes may still be acknowledged. Identify reads the tag's authentication result after the password write and logs it at debug level (never the password), so a test with a wrong password can settle this. Until then, enter the password exactly.
- Verified through Home Assistant (2026-12-10, Home Assistant 2026.11.3): Identify and local commissioning, both through an ESPHome Bluetooth proxy, with the LED blink seen after commissioning.
- Not verified: Identify and commissioning through Home Assistant's own local Bluetooth adapter. Commissioning failed there with a BlueZ authentication error.
- The authentication result read after Identify was `01` with the correct password. What a wrong password returns is unknown, so `01` is not proof of a password match on its own.
- No conversion from the raw voltage byte to volts.
- Deleting the integration entry does not unpair the tag.

## Development

```bash
pip install bleak bleak-retry-connector voluptuous
python -m unittest discover -s tests -p "test_*.py" -v
```

The tests run without Home Assistant installed, using light stand-ins in `tests/ha_stubs.py`. Set `DEWALT_HA_PYTHON` to a Python that has Home Assistant installed to also run `tests/test_real_ha.py`.

Please do not commit real tag MAC addresses, serial numbers or passwords.

## Licence

MIT. See `LICENSE`. DEWALT and Tool Connect are trademarks of their owners. This project is not affiliated with or endorsed by DeWalt or Stanley Black & Decker.
