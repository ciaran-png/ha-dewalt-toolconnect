# DEWALT Tool Connect for Home Assistant

A local Bluetooth Low Energy (BLE) integration for DEWALT Tool Connect tags. It reads the tag's advertisements passively, so you get temperature, a battery reading, a button flag and rough room presence in Home Assistant. With the tag's owner password it can also blink the tag's blue Identify LED. Everything stays on your network. There is no cloud account and no cloud call.

Built by Ciarán Trevino ([@ciaran-png](https://github.com/ciaran-png)).

<p align="center">
  <img alt="The DEWALT tag card: Impact driver, Garage, heard just now, battery excellent, Find it" src="docs/images/card.png" width="520"><br>
  <sub>The card that comes with the integration. Names are placeholders.</sub>
</p>

<!-- ha-marketplace:exclude-start -->
[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ciaran-png&repository=ha-dewalt-toolconnect&category=integration)
[![Open your Home Assistant instance and start setting up DEWALT Tool Connect.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=dewalt_toolconnect)
<!-- ha-marketplace:exclude-end -->

## Supported hardware

| Device | Status |
|---|---|
| DEWALT `DCE041` Tool Connect Tag, hardware V1, firmware 01.05.0120 (PTI `FE0201`) | Verified on one real tag. Passive sensors. Identify and local commissioning through Home Assistant and an ESPHome Bluetooth proxy. Commissioning is not verified through Home Assistant's own local Bluetooth adapter; Identify was acknowledged there. |
| Other Tool Connect devices that send the same advertisement (`DCE041` Rev 2 and 3, `DCE045`, the `DCE042` chip) | Untested. They get passive sensors only: the commissioned flag, the button flag and the raw voltage byte. Those offsets have not been checked on real hardware. |

You need Home Assistant 2026.11 or newer, the Bluetooth integration, and at least one Bluetooth adapter or ESPHome Bluetooth proxy in range of the tag. Identify and commissioning also need a scanner that can open connections (a local adapter, or an ESPHome proxy with active connections turned on).

<!-- ha-marketplace:exclude-start -->
## Install

### Marketplace

DEWALT Tool Connect is in the catalog, so the Marketplace finds it by name.

1. Go to **Settings > Marketplace**, search for **DEWALT Tool Connect**, and open it. Or click this button, which opens it in the Marketplace:

   [![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ciaran-png&repository=ha-dewalt-toolconnect&category=integration)

2. Choose **Install**, check the version, and choose **Install** again. A first install needs no restart. Installing from the catalog does not need a GitHub connection.
3. When the install finishes, Home Assistant opens the setup page. To have the tag found instead, hold its button for 3 to 5 seconds until the blue LED blinks. It shows up under **Settings > Devices & services > Discovered**; click **Add** and pick one of the setup options below. You can also start it yourself:

   [![Open your Home Assistant instance and start setting up DEWALT Tool Connect.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=dewalt_toolconnect)

Home Assistant before 2026.11, with HACS, can't install this release. It needs 2026.11 or newer, and from 2026.11 the Marketplace replaces HACS.

### Manual

1. Copy `custom_components/dewalt_toolconnect/` into `/config/custom_components/` on your Home Assistant host.
2. Restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Set up a tag

1. Open **Settings > Devices & services**. A tag Home Assistant has heard shows up under **Discovered** with its name, for example "DEWALT tag 0A1B". Choose **Add**. If it is not there, choose **Add integration > DEWALT Tool Connect**: with one tag in range it goes straight to that tag, and with none it listens for 30 seconds while you wake the tag with a 3 second button hold.
2. Home Assistant offers only what fits the tag:
   - **A new tag:** **Set it up now (recommended)** or **Just show its sensors**. Temperature and cell health stay unknown until the tag is set up. To set it up later, delete the device and add the tag again.
   - **A tag that was set up before** (for example in the DEWALT app): **Enter its password** or **Just show its sensors**.
   - **Models without a verified setup** get one confirm screen and their sensors.
3. Home Assistant asks once whether to put the tag's card on a dashboard. Pick one, or **Not now**. When you set the tag up now, this comes before the button hold, so nothing waits between writing the password and saving it. Only dashboards you have edited yourself are offered, so a dashboard Home Assistant builds for you is never replaced. The card is added at the end of that dashboard's first view that can hold cards, and nothing else on the dashboard is changed. If the dashboard already has this tag's card, nothing is added. The done screen says where.
4. On the last screen, name the device and pick its area. If the tag was heard by a Bluetooth proxy that already has an area, Home Assistant suggests that area.

**The password.** Every set-up tag has a password of 8 letters and numbers. Home Assistant needs it only for **Find it**, which blinks the tag's light. Without it you still get every sensor. Change or remove it later under the device's **Configure**, or with **Reconfigure** on the integration entry. If the tag refuses a request after the saved password was sent, Home Assistant asks for the right one under **Settings > Devices & services**. A dropped link or any other Bluetooth error does not do that.

### Set it up now

No DEWALT app or account is needed.

1. Choose **Set it up now**, answer the card question, read the one-line instruction, and press **Submit**.
2. A countdown appears. Hold the tag's button for 5 seconds, then let go. Do not hold it for 10 seconds or more: that turns the tag off.
3. As soon as Home Assistant sees the hold, the screen changes to **Setting up the tag**. That takes up to 20 seconds. A button hold heard more than 12 seconds ago does not count, so hold the button again on each try.
4. **The password is shown once,** on the last screen, after the device already exists, so closing the dialog cannot lose it. Write it down. Home Assistant keeps a copy until you delete the device, but nothing can read it back from the tag. The screen says that the tag accepted the settings. That is not yet the tag saying that it is set up: the **Commissioned** sensor turns on once Home Assistant hears the tag say so.

If something goes wrong, the screen says what happened and offers **Try again** (the same password is used every time) or **Just show its sensors**. After a try that began writing, that second choice still saves and shows the password, because the tag may have taken it, and the screen says that this is not known. If the dialog is closed while the tag is being written, the writes still finish and the device is still added with its password. If Home Assistant is stopped or restarted after it began writing, the writes may be cut short, but the device is added with that password before it stops. In both cases nothing is added if a write failed and the tag has said since then that it is not set up. A crash or a power cut after the writes began and before the device is added can still lose the password.

What happens under the hood: Home Assistant connects and reads the tag's set-up state first. If the tag reports it is set up, or the state is unknown, nothing is written. If the tag refuses that read while the link is up, which a factory tag does through an ESPHome proxy, Home Assistant relies on the advertisement that started the session, which reported "not set up" with the button held. It then writes a new random password, the first pairing date if it is empty, a new beacon UUID, turns on steady beaconing, and marks the tag set up. The session is capped at 15 seconds and always ends with a disconnect.

If a write fails, a retry in the same setup reuses the same password. If the final write's reply is lost but the tag then advertises that it is commissioned, the entry is created with that password.

Commissioning through Home Assistant was verified on 2026-12-10, on Home Assistant 2026.11.3, through an ESPHome Bluetooth proxy: every write was acknowledged, the tag then advertised that it was commissioned, and temperature and cell health came back. Commissioning through Home Assistant's own local Bluetooth adapter is not verified: the one attempt failed to connect with a BlueZ authentication error. Home Assistant picks the scanner itself.

The connection through a proxy took 6 to 22 seconds. If the setup says it could not connect or saw no button press, choose **Try again** and hold the button again. The same password is reused.

## Dashboard card

The integration brings its own card, **DEWALT tag**. Nothing to download. When you add a tag, the integration adds the card to **Settings > Dashboards > Resources** by itself (one entry, updated on each version, removed with the last tag). A tag that is only shown in Discovered, ignored, or not finished in the setup dialog changes nothing there. If your resources are set in YAML, it loads the card another way instead.

If you chose a dashboard during setup, the card is already on it. To add it yourself, open a dashboard and choose **Edit**, then **Add card**. It opens on **By entity**: pick any of the tag's sensors, then scroll the cards on the right past **Suggestions** to **DEWALT tag** under **Community**, and choose it. Or choose **By card** and search for **DEWALT tag**. The only setting you need is the tag.

**When to refresh.** A browser tab reads the card list once, the first time it shows a dashboard. If the tab showed a dashboard (or was opened at the main address, which starts on one) before the tag was set up, refresh it once. A tab that stayed in Settings until setup finished needs no refresh. With resources set in YAML, a tab opened before the first tag was added needs one refresh.

It shows when and where the tag was last heard ("Seen 2 min ago, near Garage proxy"), its battery health, a **Button held** chip while the button is down, and a **Find it** button when a password is saved. An out-of-range tag turns grey with the time since when it is out of range, and the date when that was not today. After **Find it** the card says whether the tag acknowledged the request, for 10 seconds, or shows the error for 30. It cannot tell whether the light blinked. In YAML:

```yaml
type: custom:dewalt-tag-card
device: <device id>   # the visual editor fills this in
show_temperature: false
```

"Configuration error" where the card should be means the page was open before the first tag was added; refresh it, or in the phone app close the app fully and open it again.

Give each Bluetooth proxy and adapter a room under Settings, Devices and services, so the card can say which room the tag is in.

Limits: the card is added for you only to a dashboard you have edited yourself, the automatic suggestion needs Home Assistant 2026.6 or later, and Google Cast gets the card only through dashboard resources (the default; not tried here).

## Entities

| Entity | What it is |
|---|---|
| Temperature | Ambient temperature, raw byte minus 40, in °F (Home Assistant converts to your units). `DCE041` Rev 1 only. Unknown while the tag is not commissioned. |
| Coin cell raw voltage (diagnostic) | The raw voltage byte from the advertisement. No conversion to volts has been verified, so it has no unit. Unknown while the tag is not commissioned. |
| Cell health (diagnostic) | Excellent, Good, Low or Critical from a 2-bit code. `DCE041` Rev 1 only. Unknown while the tag is not commissioned. Only Excellent has been seen on real hardware. |
| Signal strength (diagnostic) | RSSI of the best recent advertisement, in dBm. |
| Nearest scanner | The adapter or proxy that heard the tag best. Useful for rough room presence. |
| Last seen (diagnostic) | When an adapter or proxy last heard the tag, to the minute. |
| Button held | On while the tag's button is held down. See below. |
| Commissioned (diagnostic) | On when the tag reports that it is set up. |
| Identify (button) | Asks the tag to blink its blue LED for 10 seconds. The card calls it **Find it**. `DCE041` Rev 1 only, and only while a password is saved. |

Identify was verified through Home Assistant on 2026-12-10, on Home Assistant 2026.11.3, through an ESPHome Bluetooth proxy that Home Assistant chose itself. It worked twice: once with the old password, and once with the password from a commissioning run through Home Assistant. Both times the tag acknowledged every write and the authentication result read back afterwards was `01`, and on the second run the owner watched the blue LED blink. On 2026-12-25 the tag also acknowledged Identify through Home Assistant's own local Bluetooth adapter, with `01` read back. Nobody was there to see the LED.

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
- How the tag answers a wrong password is not known. The writes may still be acknowledged. Identify reads the tag's authentication result after the password write and logs it (never the password): `01` at debug level, anything else as a warning. A test with a wrong password can settle this. Until then, enter the password exactly. Home Assistant asks for the password again only when the tag answers the password write, or the Identify write after it, with GATT error 8 (insufficient authorization), the only refusal seen from a tag so far.
- Verified through Home Assistant (2026-12-10, Home Assistant 2026.11.3): Identify and local commissioning, both through an ESPHome Bluetooth proxy, with the LED blink seen after commissioning.
- Through Home Assistant's own local Bluetooth adapter, the tag acknowledged Identify (2026-12-25), with nobody there to see the LED. Commissioning is not verified there: the one attempt failed with a BlueZ authentication error.
- The authentication result read after Identify was `01` with the correct password. What a wrong password returns is unknown, so `01` is not proof of a password match on its own.
- No conversion from the raw voltage byte to volts.
- Deleting the integration entry does not unpair the tag.
- What was checked on a real tag for each release, and what was not, is in `CHANGELOG.md`.

## Development

```bash
pip install -r requirements_test.txt
DEWALT_HA_PYTHON="$(which python)" PYTHONPATH=.:tests python -m unittest discover -s tests
PYTHONPATH=.:tests pytest -q tests/test_card_setup.py
```

These are the commands CI runs, on Python 3.14. The tests use light stand-ins in `tests/ha_stubs.py` instead of Home Assistant itself, except `tests/test_real_ha.py`, which imports the integration's main modules on the Home Assistant version pinned in `requirements_test.txt` and checks that the Home Assistant Bluetooth and config entry APIs they use exist and that two small form schemas accept sample values. It uses the Python named in `DEWALT_HA_PYTHON` and is skipped when that is not set. `tests/test_card_js.py` runs the card in Node.js and is skipped when `node` is not installed.

Please do not commit real tag MAC addresses, serial numbers or passwords.

`scripts/audit_no_secrets.py` checks every file for hardware addresses (also inside an advertisement frame), device UUIDs, home paths, private network addresses, host names and image metadata. The tests run it, and so does CI. Before you publish a change, run it once more with your own values (the tag's address, your network names), one per line, in a file kept outside the repository:

```bash
python scripts/audit_no_secrets.py --private-values ../my-private-values.txt
```

The audit skips `.local-tag.json`, the probe's password file, which git ignores. It fails on any other `.local-*` file and on capture or log files (`.jsonl`, `.log`, `.pcap` and similar) in the repository folder, so keep those elsewhere.

## Licence

MIT. See `LICENSE`. DEWALT and Tool Connect are trademarks of their owners. This project is not affiliated with or endorsed by DeWalt or Stanley Black & Decker.
