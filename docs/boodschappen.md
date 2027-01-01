# Groceries (plugin `boodschappen`)

State: 7-12-2026. Request ("other things to move over"): a real shopping list,
separate from the simple list in Home → Recipes.

## What it does

Page **/boodschappen** (menu **Home → Groceries**), like Bring! or OurGroceries:

- Several lists (e.g. "Week", "Colruyt", "Party"). The owner shares a list with other users of
  the platform; what one adds or ticks off, the other sees at once (live through the event
  `boodschappen.changed`, plus a refresh every 30 s for the cluster).
- Adding: "2 kg apples", "milk x3" or "apples 2 kg" → quantity + name. Pasting several lines adds
  them all. If an item is already there (not ticked off), the quantity is added ("2 kg + 1 kg")
  instead of a second line.
- Per **aisle** in the order of an average Belgian supermarket (fruit and vegetables, bread, meat
  and fish, cheese and spreads, dairy, breakfast, pasta and rice, tins, biscuits and sweets,
  drinks, frozen, baby, personal care, household, pets, other). The server guesses the aisle from
  the name (`app/boodschappen.py`); if you pick another one, the list remembers it.
- Ticking off in the shop: ticked items go to "In the cart"; **Clear ticked** tidies up.
- **Often bought**: buttons with what the list often had and is not on it now (also while you
  type).
- Editing an item: quantity, name, note, aisle, or remove.

## Together with Home → Recipes

- "To the shopping list" on a recipe puts the ingredients on your first own list (hook
  `shopping_add`, with the recipe's name). With the plugin off, Recipes uses its own simple list
  again.
- The Groceries tab in Recipes points to /boodschappen.
- The first time you open /boodschappen without a list, the groceries of the old list
  (home_item, kind grocery) move to a list "Groceries".

## Together with Home → Loyalty cards

With the plugin `thuis-winkelkaarten` the card of the shop is above the list, one tap from the
checkout: by the name of the list ("Testmarkt week 12" shows the card "Testmarkt Plus"), or the
card you pick for that list. See `docs/winkelkaarten.md`.

## How

- Migration **0052**: `shop_list`, `shop_member`, `shop_item`, `shop_known` (suggestions and the
  chosen aisle per name). Everything goes with the list, the list goes with its owner.
- API: `api/app/routers/boodschappen.py` (see the docstring). Guests: 403.
- Web: `web/src/boodschappen/`.

## Off

Plugin off: the routes are gone (404), so is the menu item, and Recipes uses its own list. The
tables and your lists are kept.
