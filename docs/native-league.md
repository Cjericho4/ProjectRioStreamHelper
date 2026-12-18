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

## Check a lineup change

1. Draft two copies of a character on each team. Give each player a unique ID.
2. Exchange the two batting slots. Exchange the pitcher and right fielder.
3. Check the position at the top right of each roster portrait. Check the jersey number at the bottom left.
4. Check the active cards. Only the new pitcher must receive credit for the next pitch.
5. Check each runner after a hit. Check both teams again at Final.

The package supplies identity and artwork. Rio supplies the current roster slot, field position and captain.
The roster shows the captain first. This display order does not change the batting order.
The live field uses indexes 0 through 8 for P, C, 1B, 2B, 3B, SS, LF, CF and RF.
A missing or disputed position has no badge. Do not infer it from the starting lineup.
Clubs can share a number. Use the player ID to match a portrait or a stat line.
