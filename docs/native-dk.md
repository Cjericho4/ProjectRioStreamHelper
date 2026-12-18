# Check the native draft overlay

Use the native draft build of the Rio fork.
Set the HUD path to HudFiles/broadcast.hud.json in the active Rio profile.
Enable the HUD source for scoreboard 1.
Use a fresh exhibition draft. Select three DKs on team 0.
Change the batting order and defensive positions before the game.

Check the roster and the current batter card.
Expect DK #07, DK #42 and DK #99 in the order from the live roster.
The roster can show the captain first.
Use the batter roster index to check the card. Do not use the first DK in the list.
Swap the display sides. Check that each card still shows the same player.

Read LeaguePlayerID and JerseyNumber from each bound row.
Check that RosterID matches the row and that CharID identifies DK.
A duplicate or invalid binding invalidates the frame.
The card uses the offensive and defensive totals on that row.
The historical API groups DKs by user and character.
Exclude that aggregate from each bound player.
The overlay uses the standard DK icon. These local IDs apply to this prototype only.

Run python -m pytest tests/unit/rio with Node on PATH.
The overlay test passes the scoreboard state to rio-data.js in Node.
It checks roster labels, current batter, individual totals and stale game IDs.
