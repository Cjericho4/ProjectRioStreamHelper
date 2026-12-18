from pathlib import Path
import json
import shutil
import subprocess

import pandas as pd
import pytest

from server.rio.apply import apply_parsed_game_to_state
from server.rio.hud_watcher import HudWatcher
from server.rio.provider import RioGameDataProvider as Provider
from server.rio.stats_tracker import StatsTracker
from server.state import State
from server.utils.deep_dict import deep_get

ROOT = Path(__file__).resolve().parents[3]


def hud():
    data = json.loads((ROOT / "tests/data/hud/game1_start.json").read_bytes())
    for team, side in enumerate(("Away", "Home")):
        for i, number in enumerate(("42", "07", "105")):
            row = data[f"{side} Roster {i}"]
            row.update(CharID="DK", RosterID=i, LeagueCharID=2, LeagueClub=side.upper(),
                       LeagueTeamID=f"dd034d7e-9dc9-457e-a16f-b88d5ca2b65{team}",
                       LeaguePlayerID=f"aba833ca-259e-46b8-a70e-55ce53e213{team}{i}",
                       LeaguePlayerName=side + str(i), JerseyNumber=number)
            row["Offensive Stats"].update({"At Bats": 3, "Hits": i})
            row["Defensive Stats"]["Pitches Thrown"] = 8 + i
    data["Batter Roster Loc"] = 1
    return data


def read_frame(tmp_path, frame):
    path = tmp_path / "broadcast.hud.json"
    path.write_text(json.dumps({"format": "rio-broadcast-v1", "phase": "frame", "hud": frame}))
    return HudWatcher(path, None)._read_and_parse()


@pytest.mark.parametrize("change", [
    {"RosterID": 0}, {"CharID": "Mario"}, {"JerseyNumber": "1234"}, {"LeagueCharID": 1}, {"LeaguePlayerID": "bad"},
    {"LeaguePlayerID": "aba833ca-259e-46b8-a70e-55ce53e21300", "JerseyNumber": "42"},
])
def test_reject_wrong_binding(tmp_path, change):
    data = hud()
    data["Away Roster 1"].update(change)
    with pytest.raises(ValueError, match="native league"):
        read_frame(tmp_path, data)


async def test_swaps_and_unbound_game(tmp_path, mock_socket):
    game = read_frame(tmp_path, hud())
    parsed = Provider.parse_game_data(game)
    await apply_parsed_game_to_state(Provider._orient_copy(parsed), 1, home_team=1)
    assert deep_get(State.state, "score.1.native_players.2")[1]["number"] == "07"
    await Provider._swap_current_state_sides(1)
    players = deep_get(State.state, "score.1.native_players.1")
    assert [p["batting"][1] for p in players[:3]] == [0, 1, 2]
    assert [p["pitching"][0] for p in players[:3]] == [8, 9, 10]
    plain = {k: v for k, v in game.items() if not k.endswith("_native")}
    await apply_parsed_game_to_state(Provider.parse_game_data(plain), 1)
    assert deep_get(State.state, "score.1.native_players") is None


async def test_no_shared_character_history(tmp_path, mock_socket):
    game = read_frame(tmp_path, hud())
    game.update(away_player="", home_player="", away_roster_3_char="DK")
    await StatsTracker.on_new_game(game, 1)
    await State.Set("score.1.player.2.rioName", "Pinned")
    StatsTracker._slots[1].api_index[("Pinned", "DK")] = pd.Series({"Batting_summary_hits": 21})
    await StatsTracker.push_stats_to_state(1, sides_swapped=True)
    hits = [deep_get(State.state, f"score.1.stats.2.character.{i}.api.batting")["hits"]
            for i in range(4)]
    assert hits == [0, 0, 0, 21]


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node for overlay JS")
async def test_overlay(tmp_path, mock_socket):
    game = read_frame(tmp_path, hud())
    await apply_parsed_game_to_state(Provider.parse_game_data(game), 1)
    subprocess.run(["node", str(Path(__file__).with_name("native_league.cjs"))],
                   input=json.dumps({"score": State.state["score"]}), text=True, check=True)


async def test_disconnect_clears_both_live_and_cached_bindings(tmp_path, mock_socket, monkeypatch):
    game = read_frame(tmp_path, hud())
    monkeypatch.setattr(Provider, "_hud_targets", [1])
    monkeypatch.setattr("server.rio.stats_tracker._resolve_stats_tag", lambda sb: None)
    await Provider._on_hud_game_update(game)
    assert deep_get(State.state, "score.1.native_players.1")[1]["number"] == "07"
    await Provider._invalidate_league("disconnected")
    assert deep_get(State.state, "score.1.native_players") is None
    assert Provider.current_game is None
    assert Provider._raw_game is None


@pytest.mark.parametrize("numeric", [True, False])
async def test_native_pitcher_switch_keeps_separate_lines(tmp_path, mock_socket, numeric):
    data = hud()
    for i, name in enumerate(("P", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF")):
        data[f"Home Roster {i}"]["Fielding Position"] = i if numeric else name
    for slot in (0, 2):
        if slot:
            data["Home Roster 0"]["Fielding Position"] = 2 if numeric else "1B"
            data["Home Roster 2"]["Fielding Position"] = 0 if numeric else "P"
        game = read_frame(tmp_path, data)
        parsed = Provider.parse_game_data(game)
        await apply_parsed_game_to_state(parsed, 1)
        board = deep_get(State.state, "score.1")
        players = board["native_players"]["2"]
        assert board["pitcher_roster_index"] == slot
        assert [p["fieldingPosition"] for p in players[:3]] == ([0, 1, 2] if not slot else [2, 1, 0])
        assert [p["pitching"][0] for p in players[:3]] == [8, 9, 10]
        assert players[slot]["number"] == ("105" if slot else "42")


async def test_public_history_does_not_follow_the_old_slot(tmp_path, mock_socket):
    game = read_frame(tmp_path, hud())
    game.update(away_player="", home_player="", away_roster_3_char="DK")
    await StatsTracker.on_new_game(game, 1)
    await State.Set("score.1.player.1.rioName", "Pinned")
    StatsTracker._slots[1].api_index[("Pinned", "DK")] = pd.Series({"Batting_summary_hits": 21})
    for field in ("native", "offensive", "defensive"):
        left, right = f"away_roster_1_{field}", f"away_roster_3_{field}"
        game[right], game[left] = game[left], game.get(right)
    StatsTracker.on_hud_update(game, 1)
    await StatsTracker.push_stats_to_state(1, sides_swapped=False)
    hits = [deep_get(State.state, f"score.1.stats.1.character.{i}.api.batting")["hits"] for i in range(4)]
    assert hits == [0, 21, 0, 0]
