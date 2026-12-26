"""A frame of a finished game doesn't take its final off the board again.

Project Rio writes the last HUD frame and the stat file within milliseconds and
two watchers read them, so the frame can land after the capture. The same frame
also comes back later: a restart, a swap of the sides, a re-read.
"""
import pyrio
import pytest

from server.postgame import PostGame
from server.postgame.watch import StatFileWatcher
from server.rio.frame import frame_from_hud
from server.rio.provider import RioGameDataProvider as Provider
from server.state import State
from server.utils.deep_dict import deep_get
from tests.stat_file import FIXTURE, write_stat_file

GAME = "3896251267"


@pytest.fixture
def stat_dir(tmp_path, set_setting):
    set_setting("project_rio.hud_path", str(tmp_path / "HudFiles" / "decoded.hud.json"))
    folder = tmp_path / "StatFiles" / "MarioSuperstarBaseball"
    folder.mkdir(parents=True)
    StatFileWatcher._done.clear()
    Provider._hud_targets = [1]
    return folder


def last_frame(**over):
    """The last frame of the stat file's game, as one that doesn't know the winning run yet."""
    frame = frame_from_hud(pyrio.read_hud(FIXTURE.parent / "hud.json", version="2.2.0"))
    frame.update(home_score=11, game_over=False, half_inning=1)
    frame.update(over)
    return frame


def report(folder, game=GAME, **fields):
    return write_stat_file(folder / f"decoded.Game_{game}.json", GameID=game, **fields)


def result(sb=1):
    board = deep_get(State.state, f"score.{sb}")
    return (board["score_left"], board["score_right"], board["half_inning"], board["game_over"])


def lines(sb=1):
    board = deep_get(State.state, f"score.{sb}")
    return board["away_linescore"], board["home_linescore"]


async def test_the_frame_before_or_after_the_report(mock_socket, stat_dir):
    path = report(stat_dir)
    await Provider._on_hud_game_update(last_frame())
    assert result() == (9, 11, "Bottom", False)
    await StatFileWatcher._on_file(path)
    assert result() == (9, 12, "Final", True)
    before = lines()
    mock_socket.reset_mock()
    await Provider._on_hud_game_update(last_frame())
    assert result() == (9, 12, "Final", True)
    assert lines() == before
    # Not even for a moment: no frame that goes out has another state of the game
    sent = [item for call in mock_socket.call_args_list if call.args[0] == "v1.state.set_batch"
            for item in call.args[1]["items"] if item["key"] == "score.1.half_inning"]
    assert sent and sent[-1]["value"] == "Final"


async def test_the_final_follows_a_swap_after_the_capture(mock_socket, stat_dir):
    await Provider._on_hud_game_update(last_frame())
    await StatFileWatcher._on_file(report(stat_dir))
    away_line, home_line = lines()
    Provider._sides_swapped = Provider._user_overridden = True
    await Provider._on_hud_game_update(last_frame())
    assert deep_get(State.state, "score.1.home_team") == 1
    assert result() == (12, 9, "Final", True)
    assert lines() == (home_line, away_line)


async def test_a_capture_on_a_swapped_board_follows_a_swap_back(mock_socket, stat_dir):
    await Provider._on_hud_game_update(last_frame())
    Provider._sides_swapped = Provider._user_overridden = True
    await Provider._on_hud_game_update(last_frame())
    await StatFileWatcher._on_file(report(stat_dir))
    assert result() == (12, 9, "Final", True)
    Provider._sides_swapped = False
    await Provider._on_hud_game_update(last_frame())
    assert deep_get(State.state, "score.1.home_team") == 2
    assert result() == (9, 12, "Final", True)


async def test_after_a_restart_the_state_file_is_enough(mock_socket, stat_dir):
    await Provider._on_hud_game_update(last_frame())
    await StatFileWatcher._on_file(report(stat_dir))
    PostGame._captured.clear()
    PostGame._games.clear()
    await Provider._on_hud_game_update(last_frame())
    assert result() == (9, 12, "Final", True)


async def test_the_next_game_is_live(mock_socket, stat_dir):
    await Provider._on_hud_game_update(last_frame())
    await StatFileWatcher._on_file(report(stat_dir))
    await Provider._on_hud_game_update(last_frame(game_id="77", home_score=0, away_score=0, inning=1))
    assert result() == (0, 0, "Bottom", False)


async def test_another_games_report_and_a_cleared_capture_leave_the_frame_alone(mock_socket, stat_dir):
    await Provider._on_hud_game_update(last_frame(game_id="77"))
    report(stat_dir)
    assert (await PostGame.capture(1, file=f"decoded.Game_{GAME}.json"))["success"]
    await Provider._on_hud_game_update(last_frame(game_id="77"))
    assert result() == (9, 11, "Bottom", False)

    await Provider._on_hud_game_update(last_frame())
    assert result() == (9, 12, "Final", True)
    await PostGame.clear(1)
    await Provider._on_hud_game_update(last_frame())
    assert result() == (9, 11, "Bottom", False)


async def test_a_report_that_is_still_being_written(mock_socket, stat_dir):
    await Provider._on_hud_game_update(last_frame())
    path = report(stat_dir)
    whole = path.read_bytes()
    path.write_bytes(whole[: len(whole) // 2])
    await StatFileWatcher._on_file(path)
    await Provider._on_hud_game_update(last_frame())
    assert result() == (9, 11, "Bottom", False)
    path.write_bytes(whole)
    await StatFileWatcher._on_file(path)
    await Provider._on_hud_game_update(last_frame())
    assert result() == (9, 12, "Final", True)


async def test_the_other_board_keeps_its_own_game(mock_socket, stat_dir, set_setting):
    set_setting("scoreboards.active", [1, 2])
    await Provider._on_hud_game_update(last_frame())
    await State.SetBatch([("score.2.game_id", 77), ("score.2.half_inning", "Top"),
                          ("score.2.score_left", 3)])
    await StatFileWatcher._on_file(report(stat_dir))
    await Provider._on_hud_game_update(last_frame())
    assert result() == (9, 12, "Final", True)
    assert deep_get(State.state, "score.2") == {"game_id": 77, "half_inning": "Top", "score_left": 3}
