# Show a Clone Maker league game

Use Scoreboard 1 and a local HUD file. Keep the game image and starting HUD private.
Use **Prepare league** for automatic games. Use **Import league** for one manually confirmed game.

## Prepare once for several games

1. Use the [Rio fork with the broadcast feed](https://github.com/Cjericho4/ProjectRio/blob/codex/netplay-hud-fielding/docs/BaseballBroadcast.md). Start baseball once.
2. In **Connections**, select `HudFiles/broadcast.hud.json`. Enable **Follow on Scoreboard 1**.
3. Open **Scoreboard 1**. Select **Prepare league**. Select the manifest and all referenced PNGs from one Broadcast folder together.
4. Check the two team names. Confirm the selection. Check for **Waiting for Rio**.
5. Load a fresh copy of the original starting HUD with Fast Reset. Check for **Live** at the first pitch. If you prepared during a game, wait for the next event.
6. Check both player cards. At **Final**, check the score. Only the scoreboard stays visible.
7. To play again, use Fast Reset with a fresh copy of the same starting HUD. Use a new game ID. Leave the files selected.
8. Select **Clear league** after the series. Prepare again after a server restart, a feed change or a board reset.

The server keeps one package in memory. It ignores the frame present at selection.
It checks the SHA-256 of the starting HUD and all 18 game slots on each live frame.
It cannot distinguish two game images with the same starting HUD and slots. Check the image separately.
Rio confirms a normal finish with `gameOver: true` on the last play.
The play can have the same event number as the previous update.
A tied game stays live until Rio confirms the end.
A quit or desync hides the sources.
Older feeds omit this field. They use score rules and can miss a tied finish.

Each new game has separate player totals. A late frame cannot reopen a finished game.

## Add automatic browser sources to OBS

Use the Stream Helper server address with these paths. Keep `league=1` on each source.
Use a transparent background. Preview the sources before you go on air.

| Source | Browser size | Path |
| --- | --- | --- |
| Scoreboard | 800 × 460 | `/layout/scoreboard1/scoreboard.html?scoreboard=1&team=1&size=l&league=1` |
| First card | 380 × 240 | `/layout/scoreboard1/statscard.html?scoreboard=1&team=1&size=l&league=1` |
| Second card | 380 × 240 | `/layout/scoreboard1/statscard.html?scoreboard=1&team=2&size=l&league=1` |
| First roster | 452 × 140 | `/layout/scoreboard1/roster.html?scoreboard=1&team=1&size=l&league=1` |
| Second roster | 452 × 140 | `/layout/scoreboard1/roster.html?scoreboard=1&team=2&size=l&league=1` |

- **Waiting for Rio** hides all sources. Check the file path and start the game.
- **Matchup mismatch** hides all sources for that game. Check the original HUD and all slots. Clear the selection before you select a corrected package.
- **Feed disconnected** hides all sources. Restore a missing or damaged file with a valid update. After a Rio stop or desync, start a new game.
- A lost browser connection hides the source until it receives fresh server state.
- A hard crash can leave the last frame on disk. Select **Clear league** if Rio stops without a signal.

## Confirm a single game manually

Use this mode with the standard decoded HUD and the standard browser paths below.

1. Get the broadcast manifest and optional PNG files from the organizer. Keep the game image on the player's computer.
2. In **Connections**, select Rio's live `HudFiles/decoded.hud.json`. Enable **Follow on Scoreboard 1**.
3. Wait for a pitch. Confirm that the file changes. Open **Scoreboard 1**.
4. Select **Import league**. In a single selection, include `matchup.mssb.json` and the PNG files. Use up to 20 images. The demo uses 21 files in total.
5. Check the club names and current game ID. Confirm only if they match. The importer checks the roster. It cannot verify the game image or the starting HUD.
6. Check both club logos and all numbers. Check the batter and pitcher after a change.
7. Select **Clear league** to remove the numbers and cards. For a rematch, wait for the next game's first pitch. Import again.

Use the normal Stream Helper image pack for standard game icons.
The test kit supplies only team logos and jersey icons. Its replay hides the optional role and star icons.

## Check the manual browser sources

Use the base address of the running Stream Helper server. Append one path per browser source.
Team 1 is the away side before a swap. Roles change each half inning.

| Source | Browser size | Path |
| --- | --- | --- |
| Scoreboard | 800 × 460 | `/layout/scoreboard1/scoreboard.html?scoreboard=1&team=1&size=l` |
| First card | 380 × 240 | `/layout/scoreboard1/statscard.html?scoreboard=1&team=1&size=l` |
| Second card | 380 × 240 | `/layout/scoreboard1/statscard.html?scoreboard=1&team=2&size=l` |
| First roster | 452 × 140 | `/layout/scoreboard1/roster.html?scoreboard=1&team=1&size=l` |

Use a transparent background. Check the preview before a broadcast.
The browser pages can load external scripts. Use the saved demonstration for an offline presentation.

## Diagnose a failed import

| Symptom | Check |
| --- | --- |
| Import is disabled | Select Board 1. Enable the local HUD. Wait for a current game. |
| The import reports a conflict | Check the game ID and all 18 roster entries. Use the manifest from this build. |
| A jersey is missing | Check the SHA-256 of the original PNG. Select it with the manifest. Use a PNG of at most 2 MiB and 1024 × 1024 pixels. |
| A number disappears | Check for a new game, a roster change or a lost feed. Confirm the current game before you import again. |
| The browser shows stock icons | Check the local build and board number. Check the import warning. Install the regular image pack for fallback icons. |

## Run the regression

Use Node 24 and Python 3.12. Run these commands in the prepared source checkout.
Use a new virtual environment. Set `KIT` to the demonstration folder with `Replay` and `Broadcast`.
Use an empty parent with a new output name. The test creates the output directory.

```sh
git submodule update --init server/rio/pyrio rio-visualizer
npm ci
npm run build
npm run vite:lint
npm run test:run
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r pyproject.toml pytest pytest-asyncio playwright
export PYTHONPATH="$PWD/rio-visualizer"
.venv/bin/python -m pytest -q -rs
.venv/bin/python -m playwright install chromium
KIT="/path/to/League Showcase"
.venv/bin/python scripts/verify-clone-maker.py "$KIT" "$KIT/check-01"
```

For a local Chromium executable, append `--chromium "/path/to/browser"` to the last command.
To start the console for live play, run `.venv/bin/python main.py` with the same Python path.

The regression starts a temporary local server and browser profile.
It copies three recorded frames to a temporary HUD. It leaves the original files intact.
It selects the files in the console. It checks the 18 IDs and the pixels of all 20 graphics.
It verifies the three batters, the pitch counts and the strikeouts.
It then simulates a relief pitcher and restores the original pitcher.
It swaps the sides twice. It clears the league without reloading the roster.
It tests a changed slot and a new game ID. Check the 12 PNG captures and the server log.
Keep the server log private. It can contain local file paths.

## Replay automatic games

Use the same environment as the manual regression. Give the test one directory with `Broadcast/` and at least two `game*.jsonl` files.
Use one complete `rio-broadcast-v1` frame per line. Give each game a distinct ID.
Start with a live event. End with the final play. Remove private account data before sharing any recording.

```sh
SESSION="/path/to/Automatic binding/Replay"
.venv/bin/python scripts/verify-clone-maker.py "$SESSION" "$SESSION/../check-01" --session
```

The test prepares the package once. It checks every recorded event on the scoreboard.
It checks both names and portrait references when the active pair changes.
It checks the rendered final scores and badge. It tests a wrong hash, a malformed file, file deletion, recovery, a disconnect and a manual clear.
This test uses Chromium. Run a live NetPlay and OBS rehearsal separately.

## Interpret the data

Use the game ID as an opaque string. Keep punctuation from Rio.
Check each decoded slot before team swaps or captain promotion.
Resolve a player by team and Rio roster index. Use the player UUID for identity.
The same DK source can occupy many slots. A position change must retain the original totals.
Use `score.1.clone_matchup` for custom data. Keep `score.1.league` for the address book.
The cards show current game statistics. The test build does not store season statistics.
