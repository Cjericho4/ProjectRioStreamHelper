"""PRSH can be running before Project Rio has made its folders and files.

Rio makes HudFiles when it starts for the first time, and decoded.hud.json at the
first pitch. The feed has to start then by itself, with what was written before
the watch was up. The real watchers run here, on a temp folder.
"""
import asyncio
import shutil
from pathlib import Path

import pytest
from loguru import logger

from server.postgame import watch
from server.postgame.watch import StatFileWatcher
from server.rio import hud_watcher, provider
from server.rio.hud_watcher import HudWatcher
from server.rio.provider import RioGameDataProvider as Provider
from server.state import State
from server.utils.deep_dict import deep_get
from tests.stat_file import write_stat_file

FRAMES = Path(__file__).resolve().parents[2] / "data" / "hud"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(hud_watcher, "FOLDER_RETRY", 0.05, raising=False)
    monkeypatch.setattr(hud_watcher, "FOLDER_CHECK", 100, raising=False)
    monkeypatch.setattr(watch, "FOLDER_CHECK", 100, raising=False)
    monkeypatch.setattr(watch, "DIR_RETRY", 0.05)


@pytest.fixture
def log():
    lines = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="INFO")
    yield lines
    logger.remove(sink)


@pytest.fixture
async def watcher(tmp_path):
    """A HudWatcher on a folder that doesn't exist, and the frames it reported."""
    seen = []

    async def on_update(game):
        seen.append(game["inning"])

    w = HudWatcher(tmp_path / "Project Rio" / "HudFiles" / "decoded.hud.json", on_update)
    w.seen = seen
    yield w
    await w.stop()


@pytest.fixture
async def rio(tmp_path, monkeypatch, mock_socket):
    """The provider on a machine where the default HUD file doesn't exist yet."""
    default = tmp_path / "Project Rio" / "HudFiles" / "decoded.hud.json"
    monkeypatch.delenv("PRSH_HUD_FILE", raising=False)
    monkeypatch.setattr(provider, "get_default_hud_file_path", lambda: default)
    monkeypatch.setattr(provider, "_read_hud_targets", lambda: [1])
    yield default
    await Provider.Stop()


def write(path, frame="game1_start"):
    """The file complete at once, however early a watcher looks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    shutil.copyfile(FRAMES / f"{frame}.json", temp)
    temp.replace(path)


async def until(condition, timeout=4.0):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.02)


def inning():
    return deep_get(State.state, "score.1.inning")


# --- the watcher ---

async def test_folder_and_file_appear_together(watcher):
    watcher.start()
    await asyncio.sleep(0.2)
    write(watcher.hud_file)
    await until(lambda: watcher.seen)
    write(watcher.hud_file, "game1_mid")
    await until(lambda: watcher.seen[-1] == 9)


async def test_empty_folder_first(watcher):
    watcher.start()
    await asyncio.sleep(0.1)
    watcher.hud_file.parent.mkdir(parents=True)
    await asyncio.sleep(0.3)
    assert watcher.seen == []
    write(watcher.hud_file)
    await until(lambda: watcher.seen == [1])


async def test_a_file_written_before_the_watch_is_up(watcher, monkeypatch):
    """No event for it, only the file: the watch started just after the write."""
    async def silent(*args, yield_on_timeout=False, **kwargs):
        while True:
            await asyncio.sleep(0.05)
            if yield_on_timeout:
                yield set()

    monkeypatch.setattr(hud_watcher, "awatch", silent)
    watcher.hud_file.parent.mkdir(parents=True)
    watcher.start()
    await asyncio.sleep(0.1)
    write(watcher.hud_file)
    await until(lambda: watcher.seen == [1])
    await asyncio.sleep(0.3)
    assert watcher.seen == [1]


async def test_folder_deleted_and_made_again(watcher):
    write(watcher.hud_file)
    watcher.start()
    await watcher.reload()
    await asyncio.sleep(0.3)
    shutil.rmtree(watcher.hud_file.parent)
    await asyncio.sleep(0.4)
    write(watcher.hud_file, "game1_mid")
    await until(lambda: watcher.seen and watcher.seen[-1] == 9)
    write(watcher.hud_file, "game2_start")
    await until(lambda: watcher.seen[-1] == 1)


async def test_waiting_is_one_line_and_ends_with_stop(watcher, log):
    watcher.start()
    task = watcher._task
    await asyncio.sleep(0.4)
    assert not task.done()
    await asyncio.wait_for(watcher.stop(), 1)
    assert task.done()
    assert len([line for line in log if "Waiting for" in line]) == 1
    assert not [line for line in log if "Watching" in line or "rror" in line]


async def test_the_first_read_belongs_to_the_provider(watcher):
    """A file that was there from the start isn't reported again as a new event."""
    write(watcher.hud_file)
    watcher.start()
    assert await watcher.reload()
    await asyncio.sleep(0.4)
    assert watcher.seen == []


# --- the provider ---

async def test_no_hud_file_at_startup(rio):
    await Provider.Start()
    assert inning() is None
    write(rio)
    await until(lambda: inning() == 1)
    write(rio, "game1_mid")
    await until(lambda: inning() == 9)


async def test_updates_keep_coming_without_a_reread(rio, monkeypatch):
    """PRSH_HUD_FILE in a folder that doesn't exist yet: every update arrives by itself."""
    monkeypatch.setenv("PRSH_HUD_FILE", str(rio))
    await Provider.Start()
    await asyncio.sleep(0.2)
    for frame, expected in (("game1_start", 1), ("game1_mid", 9)) * 3:
        write(rio, frame)
        await until(lambda: inning() == expected)


async def test_updates_keep_coming_after_a_reread(rio, monkeypatch):
    """A re-read shows one frame; the watcher has to bring the next ones."""
    monkeypatch.setenv("PRSH_HUD_FILE", str(rio))
    await Provider.Start()
    assert await Provider.ReloadHudPath() is False
    write(rio)
    assert await Provider.ReloadHudPath() is True
    assert inning() == 1
    for frame, expected in (("game1_mid", 9), ("game1_start", 1), ("game1_mid", 9)):
        write(rio, frame)
        await until(lambda: inning() == expected)


async def test_an_empty_folder_at_startup(rio):
    rio.parent.mkdir(parents=True)
    await Provider.Start()
    write(rio)
    await until(lambda: inning() == 1)


async def test_a_configured_path_is_waited_for_and_the_default_does_not_replace_it(
        rio, tmp_path, set_setting):
    configured = tmp_path / "Other" / "HudFiles" / "decoded.hud.json"
    set_setting("project_rio.hud_path", str(configured))
    await Provider.Start()
    write(rio)
    await asyncio.sleep(0.4)
    assert inning() is None
    write(configured, "game1_mid")
    await until(lambda: inning() == 9)


async def test_a_path_that_is_no_json_file_starts_nothing(rio, tmp_path, set_setting):
    set_setting("project_rio.hud_path", str(tmp_path / "HudFiles"))
    await Provider.Start()
    assert Provider.hud_watcher is None


async def test_a_reread_while_waiting_still_says_there_is_no_file(rio, tmp_path, set_setting):
    await Provider.Start()
    with pytest.raises(FileNotFoundError):
        await Provider.ReloadHudPath()
    configured = tmp_path / "Other" / "HudFiles" / "decoded.hud.json"
    set_setting("project_rio.hud_path", str(configured))
    with pytest.raises(FileNotFoundError):
        await Provider.ReloadHudPath()
    write(rio)
    await asyncio.sleep(0.4)
    assert inning() is None
    write(configured)
    await until(lambda: inning() == 1)


async def test_stop_while_waiting(rio):
    await Provider.Start()
    task = Provider.hud_watcher._task
    await asyncio.wait_for(Provider.Stop(), 1)
    assert task.done() and Provider.hud_watcher is None


# --- the stat files ---

@pytest.fixture
async def captures(tmp_path, monkeypatch, set_setting):
    calls = []

    async def capture(sb, by="manual"):
        calls.append(sb)
        return {"success": True}

    monkeypatch.setattr(watch.PostGame, "capture", capture)
    set_setting("project_rio.hud_path", str(tmp_path / "HudFiles" / "decoded.hud.json"))
    State.state["score"] = {"1": {"game_id": "100"}}
    yield calls
    await StatFileWatcher.Stop()


def report(tmp_path, game):
    folder = tmp_path / "StatFiles" / "MarioSuperstarBaseball"
    folder.mkdir(parents=True, exist_ok=True)
    write_stat_file(folder / f"decoded.Game_{game}.json", GameID=str(game), **{"Loaded from HUD": 0})
    return folder


async def test_the_reports_folder_made_again(tmp_path, captures):
    folder = report(tmp_path, 99)
    await StatFileWatcher.Start()
    await asyncio.sleep(0.4)
    shutil.rmtree(folder)
    await asyncio.sleep(0.4)
    folder.mkdir()
    await asyncio.sleep(0.4)
    report(tmp_path, 100)
    await until(lambda: captures == [1])
