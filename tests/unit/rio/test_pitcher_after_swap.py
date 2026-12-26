"""The first frame after a swap in the pause menu: a new pitcher, but the old positions.

The slots and positions are from a real Rio 2.3.0 game, events 22b to 24b. The
away team is in the field, with two DKs and two red Toads in its first four slots.
"""
from pathlib import Path

import orjson
import pytest

from server.rio.apply import apply_parsed_game_to_state
from server.rio.hud_watcher import read_frame
from server.rio.provider import RioGameDataProvider as Provider
from server.state import State
from server.utils.deep_dict import deep_get

SOURCE = Path(__file__).resolve().parents[2] / "data/hud/game1_start.json"
REST = ("3B", "SS", "LF", "CF", "RF")
BEFORE = ("1B", "C", "P", "2B")
AFTER = ("P", "C", "1B", "2B")


def frame(event, pitcher, positions):
    raw = orjson.loads(SOURCE.read_bytes())
    raw.update({"Event Num": event, "Inning": 1, "Half Inning": 1,
                "Batter Roster Loc": 0, "Pitcher Roster Loc": pitcher})
    for slot, position in enumerate((*positions, *REST)):
        raw[f"Away Roster {slot}"]["Fielding Position"] = position
    for slot, position in enumerate(("C", "P", "1B", "2B", *REST)):
        raw[f"Home Roster {slot}"]["Fielding Position"] = position
    for slot, (character, hand) in enumerate(
        (("DK", "Left"), ("Toad(R)", "Right"), ("DK", "Right"), ("Toad(R)", "Right"))
    ):
        raw[f"Away Roster {slot}"].update({"CharID": character, "Fielding Hand": hand})
    raw["Runner Batter"]["Runner Roster Loc"] = 0
    return read_frame(raw, "2.3.0")[1]


@pytest.mark.parametrize("event,pitcher,sent,shown", [
    ("22b", 2, ("1B", "2B", "P", "C"), ("1B", "2B", "P", "C")),
    # Slots 1 and 3 were swapped. The frame agrees with itself, so it's shown as it is
    ("23a", 2, ("1B", "2B", "P", "C"), ("1B", "2B", "P", "C")),
    ("23b", 2, BEFORE, BEFORE),
    # Slots 0 and 2 were swapped
    ("24a", 0, BEFORE, AFTER),
    ("24b", 0, AFTER, AFTER),
])
async def test_the_board_has_the_pitcher_that_rio_names(mock_socket, event, pitcher, sent, shown):
    game = frame(event, pitcher, sent)
    diamond = list(game["away_defensive_diamond"])
    parsed = Provider.parse_game_data(game)
    await apply_parsed_game_to_state(parsed, 1)
    board = deep_get(State.state, "score.1")
    assert board["pitcher"] == "DK"
    assert board["pitcher_roster_index"] == pitcher
    assert board["pitcher_hand"] == (1 if pitcher == 0 else 0)
    away, home = (parsed["entrants"][side][0] for side in (0, 1))
    assert away["positions"] == [*shown, *REST]
    assert home["positions"] == ["C", "P", "1B", "2B", *REST]
    names = ("DK", "Toad(R)", "DK", "Toad(R)")
    assert {place: board["field"][place] for place in shown} == dict(zip(shown, names, strict=True))
    assert sorted(away["diamond"]) == list(range(9))
    assert game["away_defensive_diamond"] == diamond


@pytest.mark.parametrize("pitcher", [None, -1, 9, "0", True, 0.0])
def test_the_positions_decide_without_a_valid_slot(pitcher):
    game = frame("24a", 0, BEFORE)
    game["pitcher"] = pitcher
    assert Provider.parse_game_data(game)["pitcher_roster_index"] == 2
    del game["pitcher"]
    assert Provider.parse_game_data(game)["pitcher_roster_index"] == 2


def test_the_positions_decide_if_the_slot_has_no_character():
    game = frame("24a", 0, BEFORE)
    game["away_roster_0_char"] = None
    assert Provider.parse_game_data(game)["pitcher_roster_index"] == 2


def test_a_pitcher_without_any_positions():
    game = frame("24a", 0, BEFORE)
    game.update(away_defensive_diamond=[None] * 9, away_fielding_positions=[""] * 9)
    parsed = Provider.parse_game_data(game)
    assert parsed["pitcher_roster_index"] == 0
    assert parsed["field"]["P"] == "DK"
    assert parsed["entrants"][0][0]["positions"] == ["P"] + [""] * 8
    assert parsed["inning"] == 1
