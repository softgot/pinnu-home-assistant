# Pinnu for Home Assistant

Shows the checklists in your [Pinnu](https://pinnu.app) notes as to-do lists in Home Assistant, for
example the shopping list on a kitchen tablet. Ticking, adding and removing items there changes the
note in Pinnu, and changes made on a phone show up in Home Assistant.

> Status: early. Tried in Home Assistant 2026.12.1 on 9 December 2026: sign-in, choosing a list,
> ticking, adding, renaming and clearing items, and changes from Pinnu arriving in Home Assistant.

## What you get

- One to-do list per checklist note. By default the checklists on the household board (**Us**, called
  **Vi** in Swedish and **Wir** in German), plus the ones you pick. "All checklists" is an option; it
  leaves out notes that came by e-mail or from a web page unless you also pick them.
- Tick, untick, add, rename and remove items, and "Remove completed items".
- Shared notes that you may only read are shown without checkboxes.
- Locked notes are never visible: Pinnu does not give connected apps access to them.

Changes made elsewhere show up within the fetch interval (60 seconds by default, 30 to 900). A newly
created list is found within five minutes. A list that is deleted, unshared or taken down from the
board shows as unavailable.

## Requirements

- Home Assistant 2026.3 or newer, with internet access.
- The [My Home Assistant](https://www.home-assistant.io/integrations/my/) integration (part of
  `default_config`). Sign-in returns through `https://my.home-assistant.io/redirect/oauth`. Without it,
  sign-in only works if you reach Home Assistant over HTTPS.
- A Pinnu account.

## Install

With [HACS](https://hacs.xyz): add `https://github.com/softgot/pinnu-home-assistant` as a custom repository of type *Integration*, install
**Pinnu**, and restart Home Assistant.

By hand: copy `custom_components/pinnu` into the `custom_components` folder of your Home Assistant
configuration, and restart.

## Set up

1. *Settings → Devices & services → Add integration → Pinnu*.
2. Sign in to Pinnu and press *Allow*. The approval page says that it does not recognise
   `my.home-assistant.io`. That is expected here, because you started the connection yourself.
3. Choose the lists. You can change this later under *Configure*.
4. Add a [To-do list card](https://www.home-assistant.io/dashboards/todo-list/) to your dashboard:

   ```yaml
   type: todo-list
   entity: todo.pinnu_shopping_list
   ```

## Privacy and security

- Sign-in uses OAuth 2.1 with PKCE. There is no client secret and your password never passes through
  Home Assistant. The tokens are kept in Home Assistant's configuration entry storage, like those of
  other integrations, so protect your Home Assistant and its backups.
- Pinnu has no narrower permission for connected apps: the token can read and change all your unlocked
  notes. This integration only lists and reads notes and edits the text of the lists you chose. It
  also reads other checklists while looking for lists to show.
- Everyone who can see your dashboard can see the chosen lists.
- **Assist can see them by default.** Home Assistant exposes new to-do lists to Assist, so an AI
  conversation agent that can control your home may also read them, including items written by others
  (shared notes, the household board). To turn it off, go to *Settings → Voice assistants*, select the
  number of exposed entities on the Assist card, and unexpose the Pinnu lists. Turn off *Expose new
  entities* on the same card so that lists found later are not exposed
  ([Home Assistant's guide](https://www.home-assistant.io/voice_control/voice_remote_expose_devices/)).
- Titles and items can be written by people you share notes with, or arrive by e-mail. The integration
  treats them as plain text only.
- The integration never writes tokens or note text to the log. Home Assistant's own debug logging of
  actions can include the text of an item you add or change.
- In Pinnu, changes from here are marked with the name *Home Assistant* and can be undone from the
  note's history.
- **To end the connection, disconnect it in Pinnu** under *Account → Connect AI*. The integration
  tries to sign out when you remove it or sign in again, but Pinnu's sign-in server currently refuses
  sign-out from connected apps, so the old connection stays valid until you disconnect it there.

## How changes are saved

Each change first reads the note again. A single line is then replaced by exactly that line, so other
edits made at the same moment stay. Where a line cannot be pointed out exactly (the first or last
line of a note, identical lines, or several removals at once), the text is written only if the note
has not changed since it was read. If the item itself was changed somewhere else, nothing is written
and you are asked to try again.

Markdown inside an item (such as `**bold**`) is shown as written. Headings and other text in the note
are not shown, and indented items appear as ordinary items.

## Development

The logic without Home Assistant is tested with the standard library:

```bash
python -m unittest discover -s tests
```

Inside Pinnu's repository `tests/test_contract.py` also runs the server's real formatting code with
Node, so that a change there is noticed here.
