"""Three runners with the same native character on both board orientations."""
from pathlib import Path

import orjson
import pytest

from server.boards import mark_restored
from server.rio.apply import apply_parsed_game_to_state, clear_game_entries
from server.rio.hud_watcher import read_frame
from server.rio.provider import RioGameDataProvider as Provider
from server.state import State
from server.utils.deep_dict import deep_get

SOURCE = Path(__file__).resolve().parents[2] / "data/hud/game1_start.json"


def frame(event, runners):
    raw = orjson.loads(SOURCE.read_bytes())
    raw.update({"Event Num": event, "Inning": 3, "Half Inning": 1,
                "First Batting Team": 1, "Home Port": 0, "Away Port": 1,
                "Batter Roster Loc": 3, "Home Batter Roster Loc": 3,
                "Pitcher Roster Loc": 4})
    for i, pos in enumerate(("3B", "1B", "CF", "P", "SS", "2B", "C", "LF", "RF")):
        row = raw[f"Home Roster {i}"]
        row["Fielding Position"] = pos
        if i < 3:
            row["CharID"] = "DK"
        if i == 3:
            row["CharID"] = "Toad(R)"
    for i, pos in enumerate(("1B", "3B", "SS", "2B", "P", "C", "LF", "CF", "RF")):
        raw[f"Away Roster {i}"]["Fielding Position"] = pos
    raw["Runner Batter"].update({"Runner Roster Loc": 3, "Runner Char Id": "Toad(R)"})
    for base, slot in enumerate(runners, 1):
        raw[f"Runner {base}B"] = {
            "Runner Roster Loc": slot, "Runner Char Id": "DK",
            "Runner Initial Base": base, "Out Type": "None", "Out Location": 0,
            "Steal": "None", "Runner Result Base": 0,
        }
    return read_frame(raw, "2.2.0")[1]


@pytest.mark.parametrize("swapped", [False, True])
async def test_three_dks_on_base_keep_zero_based_slots(mock_socket, swapped):
    Provider._hud_targets = [1]
    await Provider._on_hud_game_update(frame("53b", ()))
    if swapped:
        Provider._sides_swapped = Provider._user_overridden = True
    full = frame("54a", (2, 1, 0))
    assert [full[f"runner_on_{base}_roster"] for base in ("first", "second", "third")] == [2, 1, 0]
    await Provider._on_hud_game_update(full)
    board = deep_get(State.state, "score.1")
    assert board["home_team"] == (1 if swapped else 2)
    assert [board[f"runner{n}Name"] for n in (1, 2, 3)] == ["DK"] * 3
    assert [board.get(f"runner{n}_roster_index") for n in (1, 2, 3)] == [2, 1, 0]
    await mark_restored()
    assert slots() == [-1, -1, -1]
    await Provider._on_hud_game_update(frame("54b", ()))
    board = deep_get(State.state, "score.1")
    assert [board[f"runner{n}_roster_index"] for n in (1, 2, 3)] == [-1] * 3


def slots():
    return [deep_get(State.state, f"score.1.runner{base}_roster_index") for base in (1, 2, 3)]


async def test_runner_moves_scores_and_leaves_no_slot_after_clear_or_finish(mock_socket):
    live = frame("54a", (0,))
    await apply_parsed_game_to_state(Provider.parse_game_data(live), 1)
    assert slots() == [0, -1, -1]
    live.update(runner_on_first=False, runner_on_second=True, runner_on_second_roster=0)
    await apply_parsed_game_to_state(Provider.parse_game_data(live), 1)
    assert slots() == [-1, 0, -1]
    live.update(runner_on_second=False, home_score=1)
    await apply_parsed_game_to_state(Provider.parse_game_data(live), 1)
    assert slots() == [-1, -1, -1]
    parsed = Provider.parse_game_data(frame("57a", (2, 1, 0)))
    await apply_parsed_game_to_state(parsed, 1)
    assert slots() == [2, 1, 0]
    await State.SetBatch(clear_game_entries(1))
    assert slots() == [-1, -1, -1]
    await apply_parsed_game_to_state(dict(parsed, game_over=True), 1)
    assert slots() == [-1, -1, -1]
