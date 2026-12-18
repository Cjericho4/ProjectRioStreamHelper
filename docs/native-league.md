# Broadcast a native draft

Use the Clone Maker Broadcast folder from the same matchup as the two Rio clients.
Select the active broadcast.hud.json in Connections. Enable the HUD source on scoreboard 1.

## Prepare the game

1. Select Prepare league on scoreboard 1 before the first pitch.
2. Select Broadcast/matchup.mssb.json and all referenced PNG files.
3. Wait for the next game. Check the club names on the scoreboard.
4. Check the current batter, pitcher and base runners.
5. Swap the display sides. Check the names and stats again.

For an active game, use the live import with the current game ID.
Use Prepare league to retain the artwork at Final.

## Check the data

An interactive draft has an empty starting HUD digest.
Match both team IDs and all 18 player IDs to the manifest.
Check the source character, club abbreviation, display name and jersey number.
Use Rio roster order for display. Map the players before you reverse the display sides.
Use the roster index for runners. Keep the captain marker separate from batting order.
Reject missing or duplicate bindings. Do not fall back to character name matching.
For Fast Reset, check the starting HUD digest.

Without the Broadcast folder the cards can show native names and live totals.
The standard character icons require an installed asset pack.
The public character history groups duplicate characters by user.
Exclude that history for each bound player.

Run python -m pytest tests/unit/rio with Node on PATH.
