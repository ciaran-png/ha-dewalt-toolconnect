# Changelog

## 0.3.5, 2026-12-26

- **Temperature stays in your own unit after a restart.** With Home Assistant set to °C, the temperature came back in °F after each restart of Home Assistant.
- The setup screens no longer promise temperature and cell health for models that do not report them, or for a new tag that is only added for its sensors. They stay unknown until such a tag is set up.
- README: the notes on Identify through a local Bluetooth adapter agree with each other.

Checked with the test suite, and the restart against Home Assistant 2026.12.3 with made-up advertisements. Not on a tag.

## 0.3.4, 2026-12-25

- **Find it no longer blames the password for a Bluetooth error.** Before, any error while the link was up, even one before the password was sent, said the tag did not accept the saved password and asked for it again. Now that happens only when the tag refuses the password write, or the Identify write after it, with GATT error 8 (insufficient authorization), the only refusal seen from a tag so far. Everything else after connecting has its own message, which says that this alone does not mean the password is wrong. What the tag really answers to a wrong password is still not known.
- If a part of the tag's service list is missing, during Find it or setup, the cached list is cleared so that the next try reads it again.
- Setup no longer takes an old button hold for a new one. A hold heard more than 12 seconds ago does not count. A new hold that sends the same frame as the old one is still seen.
- The last screen of a setup says that the tag accepted the settings, and that the **Commissioned** sensor turns on once the tag is heard saying that it is set up. Before, it said the tag was set up, which Home Assistant did not know yet.
- Stopping or restarting Home Assistant while it writes to a tag, or on the **Setup did not finish** screen after that, no longer loses the new password. The device is added with it before Home Assistant stops, unless a write failed and the tag has said since then that it is not set up.
- **Just show its sensors** after a setup that failed during the writes no longer says the tag is set up. The password is still saved and shown, and the screen says it is not known if the tag took it.
- After Find it, the card says that it asked the tag to blink and that the tag acknowledged it. Before, it said the tag was blinking, which Home Assistant cannot see. The message goes away after 10 seconds, an error after 30.
- Find it logs a warning when the tag's authentication result is anything other than the `01` seen with a correct password. The press does not fail, because the meaning of other values is not known.
- The card shows the date with the out-of-range time when it was not today.
- **Button held** no longer turns on for up to 30 seconds from an old cached advertisement when a tag is loaded.
- Debug logging now follows Find it and setup from start to end: which receiver heard the tag, which one connected and how long it took, each write the tag acknowledged, the full Bluetooth error, and how it ended. The password is never logged, but the error text can contain the tag's Bluetooth address, so check a log before you post it.

Checked with the test suite, the card in Node.js with a stand-in for the browser, and the button hold wait, **Button held**, and stopping Home Assistant during setup against Home Assistant 2026.12.2's own code with made-up advertisements and a pretend Bluetooth connection. On one real tag, through a local adapter: the update and Find it, which the tag acknowledged. The setup changes and the error cases were not run on a real tag.

## 0.3.3, 2026-12-17

Changed after review in the HACS store submission.

- The card is added to the dashboard resources only when you add a tag. Before, a tag shown in Discovered, the Add integration dialog opening, or pressing Ignore on a discovered tag already added it, so an ignored or unfinished setup left a resource behind that nothing removed. Removing the last tag still removes it.
- A tag you ignored no longer keeps the card resource after the last real tag is removed.
- If an earlier version showed a tag in Discovered and you never added it, **Settings > Dashboards > Resources** may hold an entry for `/dewalt_toolconnect/frontend/dewalt-tag-card.js` with no tag set up. It is safe to delete by hand (open the entry, then **Delete**); with no tag there is nothing the integration can run to clean it up.

## 0.3.2, 2026-12-17

Changed after review in the HACS store submission.

- Adding the card to a dashboard during setup now only ever appends it. If the dashboard already has this tag's card, nothing is added. Otherwise the card goes at the end of the dashboard's first view that can hold cards, and every card already there is left exactly as it was. Before, a card left behind by a removed tag was pointed at the new one, which changed a card the setup screen had not mentioned. The setup screen now says what happens.
- The card's style had one closing brace too many, so browsers skipped the rule that hides the chip in the card's header when the card is very narrow. Fixed.

## 0.3.1, 2026-12-17

- The room lookup no longer uses a Home Assistant call that is being retired, so it stops putting a warning in the log. Nothing else changes.

## 0.3.0, 2026-12-17

- **Guided setup.** Home Assistant now walks you through it: it waits while you hold the tag's button, then sets the tag up and shows its password once. Add a tag that is already set up by typing its password, or add it for its sensors only.
- **A password is no longer lost.** In 0.2.2, closing the setup window at the wrong moment could leave the tag expecting a password Home Assistant had not kept. It is now saved whenever it was sent to the tag.
- **Wrong password?** Find it now asks you to type it again instead of failing quietly.
- **A dashboard card comes with the integration.** It shows which room the tag is in, when it was heard, the battery, and a Find it button. Setup can put it on a dashboard for you.
- **Rooms.** Nearest scanner now has a `room` attribute: the area of the adapter or proxy that heard the tag. Give each proxy a room in Home Assistant and the card shows it.
- **Last seen** is a new sensor.
- Existing tags keep working with the same entity ids.

Checked on one real tag: the sensors, the room and the card after the update. The new setup screens were tested with a pretend tag in a private Home Assistant, not yet on a tag fresh from the box.

## 0.2.2 and earlier

See the [releases page](https://github.com/ciaran-png/ha-dewalt-toolconnect/releases).
