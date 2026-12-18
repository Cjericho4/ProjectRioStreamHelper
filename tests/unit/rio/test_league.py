import hashlib
import io
import json
from uuid import uuid4

import pytest
from PIL import Image

from server.rio.league import League, PreparedMatchup, parse, thumbnail
from server.rio.pyrio.lookup import LookupDicts


def matchup():
    game = dict(game_id=21, event_num="0a", half_inning=0, runner_on_first=True,
                runner_on_first_roster=3)
    doc = dict(format="mssb-matchup-v1", isoSha256="a"*64, hudSha256="b"*64)
    for side, start in (("away", 0), ("home", 9)):
        players = []
        for i in range(9):
            players.append(dict(displayName="DK", number=f"{i:02}", playerId=str(uuid4()),
                                charId=i+start, sourceCharId=2, captain=i==1, star=False,
                                fieldingPosition=i, battingHand=1, fieldingHand=0))
            game[f"{side}_roster_{i}_char"] = LookupDicts.CHAR_NAME[i+start]
        doc[side] = dict(displayName=side, teamId=str(uuid4()), players=players,
                         primaryColor="#123456", secondaryColor="#abcdef",
                         abbreviation="ABC", uniformId=side)
    return doc, game


def test_hud_binding():
    doc, game = matchup()
    binding = League(21, parse(json.dumps(doc).encode()), {})
    game["away_roster_3_offensive"] = {"Hits": 2}
    out = binding.project(game, True)
    assert out["teams"][1]["players"][3]["batting"][1] == 2
    assert out["runners"][0] == doc["away"]["players"][3]["playerId"]
    assert binding.project(dict(game, game_id=22), False) is None
    assert binding.project(dict(game, home_roster_8_char="Mario"), False) is None
    assert binding.project(dict(game, event_num=None), False) is None
    del game["home_roster_8_char"]
    assert binding.project(game, False) is None


def test_invalid():
    doc, _ = matchup()
    doc["away"]["players"][2]["playerId"] = doc["home"]["players"][3]["playerId"]
    with pytest.raises(ValueError):
        parse(json.dumps(doc).encode())
    with pytest.raises(ValueError):
        parse(b'{"a":1,"a":2}')


def test_art():
    f = io.BytesIO()
    Image.new("RGBA", (512, 512)).save(f, "PNG")
    data = f.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    assert thumbnail(data, set()) is None
    assert Image.open(io.BytesIO(thumbnail(data, {digest})[1])).size == (256, 256)


async def test_import_to_hud_board_and_clear(monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from server.api.v1.rio import router
    from server.rio.provider import RioGameDataProvider as provider
    from server.state import State
    from server.league_logos import LeagueLogos
    monkeypatch.setattr(State, "hooks", [LeagueLogos.on_write])

    doc, game = matchup()
    app = FastAPI()
    app.include_router(router)
    monkeypatch.setattr(provider, "_league_frame", game)
    monkeypatch.setattr(provider, "league", None)
    monkeypatch.setattr(provider, "_hud_targets", [1])
    monkeypatch.setattr(provider, "_feed_released", False)
    monkeypatch.setattr(provider, "_raw_game", {"game_id": 21, "entrants": [[{}], [{}]]})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        upload = {"manifest": ("matchup.mssb.json", json.dumps(doc))}
        assert (await client.post("/rio/league?game_id=20", files=upload)).status_code == 409
        response = await client.post("/rio/league?game_id=21", files=upload)
        assert response.status_code == 200
        assert State.state["score"]["1"]["clone_matchup"]["gameId"] == "21"
        assert State.state["score"]["1"]["league"] == ""
        assert (await client.delete("/rio/league")).status_code == 200
        assert not State.state["score"]["1"].get("clone_matchup")


async def test_import_multiple_portraits(monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from server.api.v1.rio import router
    from server.rio.provider import RioGameDataProvider as provider

    app = FastAPI()
    app.include_router(router)
    doc, game = matchup()
    monkeypatch.setattr(provider, "_league_frame", game)
    monkeypatch.setattr(provider, "league", None)
    monkeypatch.setattr(provider, "_hud_targets", [1])
    monkeypatch.setattr(provider, "_feed_released", False)
    monkeypatch.setattr(provider, "_raw_game", {"game_id": 21, "entrants": [[{}], [{}]]})
    files = []
    for i, color in enumerate(("red", "green")):
        data = io.BytesIO()
        Image.new("RGBA", (64, 64), color).save(data, "PNG")
        png = data.getvalue()
        digest = hashlib.sha256(png).hexdigest()
        doc["away"]["players"][i]["portraitSha256"] = digest
        files.append(("artwork", (digest + ".png", png, "image/png")))
    files.append(("manifest", ("matchup.mssb.json", json.dumps(doc))))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/rio/league?game_id=21", files=files)
        assert response.status_code == 200
        assert response.json() == {"missing": 0}
        for i, color in enumerate(("red", "green")):
            digest = doc["away"]["players"][i]["portraitSha256"]
            response = await client.get("/rio/league/art/" + digest)
            assert Image.open(io.BytesIO(response.content)).getpixel((0, 0)) == Image.new("RGBA", (1, 1), color).getpixel((0, 0))
        await provider._invalidate_league()
        assert (await client.get("/rio/league/art/" + digest)).status_code == 404


def test_mac_game_id_and_position_change():
    doc, game = matchup()
    game["game_id"] = "2,790,079,319"
    binding = League(game["game_id"], parse(json.dumps(doc).encode()), {})
    game["pitcher"] = 7
    before = binding.project(game, False)["teams"][1]["players"][7]
    game.update(pitcher=4,
                home_roster_7_defensive={"Pitches Thrown": 4},
                home_roster_4_defensive={"Pitches Thrown": 1})
    players = binding.project(game, False)["teams"][1]["players"]
    assert players[7]["playerId"] == before["playerId"]
    assert players[7]["pitching"][0] == 4
    assert players[4]["pitching"][0] == 1
    assert binding.project(dict(game, game_id="2,790,079,320"), False) is None


def prepared_game():
    from server.rio.league import PreparedMatchup

    raw, game = matchup()
    doc = parse(json.dumps(raw).encode())
    game["starting_hud_sha256"] = doc.hudSha256
    return PreparedMatchup(doc, {}), game


def test_rematch_uses_the_original_package_and_new_stats():
    plan, game = prepared_game()
    first = plan.follow(game)
    assert first and plan.phase == "live"
    game["away_roster_1_offensive"] = {"Hits": 4}
    final = dict(game, event_num="50b", game_over=True)
    result = plan.follow(final)
    assert plan.phase == "final"
    assert result.project(final, True)["teams"][1]["players"][1]["batting"][1] == 4
    assert plan.closed(final)
    plan.invalidate("waiting")
    assert plan.follow(final) is None
    assert plan.phase == "waiting"
    second = dict(game, game_id="2,790,079,319", away_roster_1_offensive={})
    binding = plan.follow(second)
    assert binding.game_id == "2,790,079,319"
    assert binding.project(second, False)["teams"][0]["players"][1]["batting"][1] == 0
    assert plan.closed(game)
    assert not binding.project(game, False)


@pytest.mark.parametrize("change", [
    {"starting_hud_sha256": "a"*64},
    {"starting_hud_sha256": None},
    {"home_roster_8_char": 0},
    {"away_roster_0_char": 17},
])
def test_conflict_requires_a_new_game_or_explicit_selection(change):
    plan, game = prepared_game()
    assert plan.follow(game)
    assert plan.follow({**game, **change}) is None
    assert plan.phase == "mismatch"
    assert not plan.closed(game)
    assert plan.follow(game) is None
    assert plan.follow(dict(game, game_id=22)) is not None


@pytest.mark.parametrize("boundary", ["waiting", "disconnected"])
def test_late_frame_cannot_reopen_a_stopped_game(boundary):
    plan, game = prepared_game()
    assert plan.follow(game)
    plan.invalidate(None)
    assert plan.phase == "disconnected"
    assert plan.follow(game)
    plan.invalidate(boundary)
    assert plan.closed(game)
    assert plan.follow(game) is None
    assert plan.phase == boundary
    assert plan.follow(dict(game, game_id="fresh"))


def test_prepare_does_not_accept_a_cached_or_terminal_frame():
    from server.rio.league import PreparedMatchup

    package, game = prepared_game()
    plan = PreparedMatchup(package.doc, {}, game)
    assert plan.follow(game.copy()) is None
    assert plan.phase == "waiting"
    assert plan.follow(dict(game, event_num="0b"))
    assert package.follow(dict(game, game_over=True)) is None
    assert package.phase == "waiting"


async def test_watcher_boundaries_discard_the_cached_frame(tmp_path):
    from server.rio.hud_watcher import HudWatcher

    path = tmp_path / "broadcast.hud.json"
    watcher = HudWatcher(path, on_update=None)
    states = []

    async def invalidate(phase="invalid"):
        states.append(phase)

    watcher.on_boundary = watcher.on_invalid = invalidate
    for phase in ("waiting", "disconnected", "invalid"):
        watcher.latest_game_data = {"game_id": "previous"}
        path.write_text(json.dumps({"format": "rio-broadcast-v1", "phase": phase}))
        assert await watcher.reload() is None
        assert watcher.latest_game_data is None
        assert states[-1] == phase
        assert watcher.last_boundary == (None if phase == "invalid" else phase)
    path.write_text(json.dumps({"format": "unexpected", "phase": "waiting"}))
    assert await watcher.reload() is None
    assert watcher.last_error == "Unknown broadcast format"
    assert watcher.last_boundary is None


async def test_prepare_clear_and_artwork_rejection(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from server.api.v1.rio import router
    from server.rio.provider import RioGameDataProvider as provider
    from server.state import State

    doc, _ = matchup()
    app = FastAPI()
    app.include_router(router)
    watcher = SimpleNamespace(hud_file=tmp_path / "decoded.hud.json", latest_game_data=None)
    monkeypatch.setattr(provider, "hud_watcher", watcher)
    monkeypatch.setattr(provider, "prepared", None)
    monkeypatch.setattr(provider, "league", None)
    monkeypatch.setattr(provider, "_hud_targets", [1])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        path = "/rio/league?prepare=true"
        files = {"manifest": ("matchup.mssb.json", json.dumps(doc))}
        assert (await client.post(path, files=files)).status_code == 409
        watcher.hud_file = tmp_path / "broadcast.hud.json"
        assert (await client.post(path + "&game_id=21", files=files)).status_code == 422
        assert (await client.post(path, files=files)).status_code == 200
        plan = provider.prepared
        board = State.state["score"]["1"]
        assert board["clone_session"]["phase"] == "waiting"
        assert not board["clone_matchup"]
        doc["away"]["logoSha256"] = "a"*64
        bad = {"manifest": ("matchup.mssb.json", json.dumps(doc))}
        assert (await client.post(path, files=bad)).status_code == 422
        assert provider.prepared is plan
        assert (await client.delete("/rio/league")).status_code == 200
        assert not board["clone_session"] and not board["clone_matchup"]
        assert provider.prepared is None


def test_same_play_finishes_tie_once_and_cannot_end_rematch():
    plan, game = prepared_game()
    last = dict(game, event_num="147b", game_over=False)
    assert plan.follow(last) and plan.phase == "live"
    final = dict(last, game_over=True)
    assert plan.follow(final) and plan.phase == "final"
    assert plan.closed(last)
    assert plan.follow(dict(game, game_id=22))
    assert plan.follow(final) is None
    assert plan.phase == "live"


@pytest.mark.parametrize("change", [{"starting_hud_sha256": "f"*64}, {"away_roster_3_char": "Luigi"}])
def test_completion_rechecks_matchup(change):
    plan, game = prepared_game()
    assert plan.follow(game)
    assert plan.follow(dict(game, **change, game_over=True)) is None
    assert plan.phase == "mismatch"


def test_native_art_tracks_player_identity_across_side_and_lineup_swaps():
    doc, game = matchup()
    binding = League(21, parse(json.dumps(doc).encode()), {})
    for actual, scheduled in (("away", "home"), ("home", "away")):
        club = doc[scheduled]
        for i, p in enumerate(reversed(club["players"])):
            key = f"{actual}_roster_{i}_"
            game[key + "char"] = "DK"
            game[key + "native"] = dict(
                playerId=p["playerId"], number=p["number"], displayName=p["displayName"],
                teamId=club["teamId"], club=club["abbreviation"], sourceName="DK",
                batting=[2, i % 2, 0, 0], pitching=[i, 0, 0, 0],
            )
    out = binding.project(game, True)
    assert out["teams"][0]["teamId"] == doc["away"]["teamId"]
    assert out["teams"][1]["players"][3]["playerId"] == doc["home"]["players"][5]["playerId"]
    assert out["runners"][0] == out["teams"][1]["players"][3]["playerId"]
    assert binding.project(dict(game, game_over=True), False)["teams"][0]["players"][3] == out["teams"][1]["players"][3]
    assert not binding.project(dict(game, game_over=True, game_id=22), False)
    session = PreparedMatchup(binding.doc, {})
    draft = dict(game, starting_hud_sha256="")
    assert session.follow(draft) and session.phase == "live"
    assert session.follow(dict(draft, game_over=True)) and session.phase == "final"
    assert not session.follow(draft)
    for digest in ("c"*64, None):
        assert not PreparedMatchup(binding.doc, {}).follow(dict(game, starting_hud_sha256=digest))
    row = game["away_roster_0_native"]
    for key in ("playerId", "teamId", "sourceName", "number", "displayName", "club"):
        altered = dict(row, **{key: "unexpected"})
        assert binding.project(dict(game, away_roster_0_native=altered), False) is None
    del game["away_roster_0_native"]
    assert not PreparedMatchup(binding.doc, {}).follow(dict(game, starting_hud_sha256=""))
    assert binding.project(game, False) is None


@pytest.mark.parametrize("char", range(54))
def test_live_positions_follow_identical_characters_across_swaps(char):
    doc, game = matchup()
    art = {}
    for side in ("away", "home"):
        club = doc[side]
        game[f"{side}_fielding_positions"] = list(range(9))
        for i, player in enumerate(club["players"]):
            digest = hashlib.sha256(player["playerId"].encode()).hexdigest()
            art[digest] = b"portrait"
            player.update(sourceCharId=char, displayName=LookupDicts.CHAR_NAME[char], portraitSha256=digest)
            game[f"{side}_roster_{i}_native"] = dict(
                teamId=club["teamId"], club=club["abbreviation"], sourceName=LookupDicts.CHAR_NAME[char],
                displayName=player["displayName"], playerId=player["playerId"], number=player["number"],
                batting=[9, i, 0, 0], pitching=[i+10, 0, 0, 0])
    binding = League(21, parse(json.dumps(doc).encode()), art)
    before = binding.project(game, False)
    for side in ("away", "home"):
        first, last = (f"{side}_roster_{i}_native" for i in (0, 8))
        game[first], game[last] = game[last], game[first]
        game[f"{side}_fielding_positions"] = ["RF", "P", "1B", "2B", "3B", "SS", "LF", "CF", "C"]
    game.update(runner_on_first_roster=0, game_over=True, away_captain=8, home_captain=8)
    after = binding.project(game, True)
    ids = set()
    for old, new in zip(before["teams"], reversed(after["teams"])):
        assert [p["fieldingPosition"] for p in new["players"]] == [8, 0, 2, 3, 4, 5, 6, 7, 1]
        assert [p["captain"] for p in new["players"]] == [False]*8 + [True]
        for slot, original in enumerate([8, 1, 2, 3, 4, 5, 6, 7, 0]):
            player = new["players"][slot]
            assert player == {**old["players"][original], "fieldingPosition": player["fieldingPosition"],
                              "captain": slot == 8}
            ids.add(player["playerId"])
    assert len(ids) == 18
    assert after["runners"][0] == before["teams"][0]["players"][8]["playerId"]
    assert binding.doc.away.players[0].fieldingPosition == 0


def test_ambiguous_positions_never_reuse_the_starting_lineup():
    doc, game = matchup()
    binding = League(21, parse(json.dumps(doc).encode()), {})
    game["home_fielding_positions"] = [0, "P", 255, False, "SS", None, -1, "unknown"]
    rows = binding.project(game, False)["teams"][1]["players"]
    assert [p["fieldingPosition"] for p in rows] == [None]*4 + [5] + [None]*4
