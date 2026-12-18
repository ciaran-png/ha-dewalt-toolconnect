# Changelog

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
