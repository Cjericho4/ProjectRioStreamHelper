import hashlib
import io
import json
from uuid import uuid4

import pytest
from PIL import Image

from server.rio.league import League, parse, thumbnail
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
