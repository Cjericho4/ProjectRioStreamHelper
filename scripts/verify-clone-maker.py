"""Exercise the built production console and browser sources on isolated replay data."""
import argparse
from hashlib import sha256
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from PIL import Image
from playwright.sync_api import sync_playwright, expect


ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


@contextmanager
def server(temp, log, first=None):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    data = temp / "user_data"
    data.mkdir()
    # The replay uses its own art. The two extra game icons need a licensed pack.
    (data / "settings.json").write_text(json.dumps({
        "server": {"allow_lan": False},
        "project_rio": {"hud_enabled": True},
        "overlays": {"roster": {"showSuperstars": False, "showRoleIcon": False}},
    }))
    hud = temp / ("decoded.hud.json" if first else "broadcast.hud.json")
    if first:
        hud.write_bytes(first.read_bytes())
    else:
        hud.write_text(json.dumps({"format": "rio-broadcast-v1", "phase": "waiting"}))
    env = dict(os.environ, PRSH_USER_DATA_DIR=str(data), PRSH_PORT=str(port),
               PRSH_NO_BROWSER="1", PRSH_HUD_FILE=str(hud), PRSH_DEV="0",
               PYTHONPATH=str(ROOT / "rio-visualizer"))
    with log.open("w") as stream:
        process = subprocess.Popen([sys.executable, "-u", "main.py"], cwd=ROOT,
                                   env=env, stdout=stream, stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                require(process.poll() is None, f"Startup failed. See {log}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except OSError:
                    time.sleep(.25)
            else:
                raise RuntimeError(f"Server did not start. See {log}")
            yield f"http://127.0.0.1:{port}", hud
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def exercise(browser, url, hud, package, output):
    frames = [(package / "Replay" / f"{n:02}.json").read_bytes() for n in range(1, 4)]
    art = package / "Broadcast"
    manifest = art / "matchup.mssb.json"
    doc = json.loads(manifest.read_bytes())
    images = sorted(art.glob("*.png"))
    require(len(images) == 20, "Expected 18 numbered jerseys and two logos.")
    context = browser.new_context(viewport={"width": 1600, "height": 1000})
    errors = []
    def page():
        view = context.new_page()
        view.on("pageerror", lambda e: errors.append(str(e)))
        return view

    def board():
        return context.request.get(url + "/api/v1/state").json().get("score", {}).get("1", {})

    def wait_for(predicate, description):
        for _ in range(100):
            if predicate(board()):
                return
            time.sleep(.1)
        raise RuntimeError(description)

    wait_for(lambda b: str(b.get("game_id")) == str(json.loads(frames[0])["GameID"]), "First HUD frame")
    desk = page()
    desk.goto(url)
    button = desk.locator("button").filter(has_text="Scoreboard 1").first
    expect(button).to_be_visible(timeout=15000)
    for _ in range(3):
        if desk.get_by_role("dialog").count():
            desk.keyboard.press("Escape")
        desk.wait_for_timeout(400)
    button.click()
    desk.on("dialog", lambda d: d.accept() if d.type == "confirm" and "unverified" in d.message else d.dismiss())

    def overlay(name, team, width, height):
        view = page()
        view.set_viewport_size({"width": width, "height": height})
        view.goto(f"{url}/layout/scoreboard1/{name}.html?scoreboard=1&team={team}&size=l")
        return view

    roster = overlay("roster", 1, 452, 140)
    batter = overlay("statscard", 1, 380, 240)
    pitcher = overlay("statscard", 2, 380, 240)
    score = overlay("scoreboard", 1, 800, 460)
    badges = roster.locator(".roster-number")
    def upload():
        with desk.expect_file_chooser() as chooser:
            desk.get_by_text("Import league", exact=True).click()
        chooser.value.set_files([manifest, *images])
        expect(desk.get_by_text("Clear league", exact=True)).to_be_visible()
        expect(badges).to_have_count(9)
    upload()
    expected_ids = {p["playerId"] for team in ("away", "home") for p in doc[team]["players"]}
    require(len(expected_ids) == 18, "Expected 18 distinct players.")
    for path in images:
        key = sha256(path.read_bytes()).hexdigest()
        result = context.request.get(f"{url}/api/v1/rio/league/art/{key}")
        require(result.ok, f"Missing art {key}")
        with Image.open(io.BytesIO(result.body())) as received, Image.open(path) as original:
            require(received.size == original.size and
                    received.convert("RGBA").tobytes() == original.convert("RGBA").tobytes(),
                    f"Changed artwork {key}")
    for i, raw in enumerate(frames):
        frame = json.loads(raw)
        if i:
            hud.write_bytes(raw)
        idx = frame["Away Batter Roster Loc"]
        throws = frame["Home Roster 7"]["Defensive Stats"]["Pitches Thrown"]
        require((idx, throws) == [(0, 1), (1, 3), (2, 6)][i], "Unexpected replay sequence")
        wait_for(lambda b: b.get("batter_roster_index") == idx and
                 (b.get("clone_matchup") or {}).get("teams") and
                 b["clone_matchup"]["teams"][1]["players"][7]["pitching"][0] == throws, "Live stat update")
        data = board()
        teams = data["clone_matchup"]["teams"]
        require(isinstance(data.get("league"), str), "Address book name replaced")
        require({p["playerId"] for t in teams for p in t["players"]} == expected_ids, "Identity mismatch")
        for view, player in [(batter, doc["away"]["players"][idx]), (pitcher, doc["home"]["players"][7])]:
            label = player["displayName"] + " #" + player["number"]
            expect(view.locator("body")).to_contain_text(label)
            view.wait_for_function(
                """digest => document.querySelector('[data-slot="char-icon"]')?.href.baseVal.endsWith(digest)""",
                arg=player["portraitSha256"])
        expect(pitcher.locator('[data-slot="stat-0-value"]')).to_have_text(str(throws))
        strikeouts = frame["Home Roster 7"]["Defensive Stats"]["Strikeouts"]
        expect(pitcher.locator('[data-slot="stat-1-value"]')).to_have_text(str(strikeouts))
        expect(score.locator("body")).to_contain_text("Summit")
        expect(score.locator("body")).to_contain_text("Harbor")
        roster.wait_for_function("Array.from(document.querySelectorAll('img')).every(x => x.complete && x.naturalWidth)")
        score.wait_for_function(
            """keys => keys.every(key => document.querySelector('image[*|href$="' + key + '"]'))""",
            arg=[path.stem for path in images])
        # Finish the theme's stat flash before capturing the broadcast graphics.
        score.wait_for_timeout(900)
        for name, view in (("batter", batter), ("pitcher", pitcher), ("score", score), ("roster", roster)):
            view.screenshot(path=output / f"{name}-{i+1}.png", omit_background=True)
        print(frame["Event Num"], "batter", idx, "pitches", throws, flush=True)
    change = json.loads(frames[-1])
    change["Pitcher Roster Loc"] = 4
    new = change["Home Roster 4"]
    old = change["Home Roster 7"]
    field = "Fielding Position"
    old[field], new[field] = new[field], old[field]
    new["Defensive Stats"]["Pitches Thrown"] = 1
    hud.write_text(json.dumps(change))
    player = doc["home"]["players"][4]
    expect(pitcher.locator("body")).to_contain_text(player["displayName"] + " #" + player["number"])
    expect(pitcher.locator('[data-slot="stat-0-value"]')).to_have_text("1")
    require(board()["clone_matchup"]["teams"][1]["players"][7]["pitching"][0] == 6,
            "Previous pitcher's record changed")
    hud.write_bytes(frames[-1])
    expect(pitcher.locator("body")).to_contain_text("Kai #07")
    expect(pitcher.locator('[data-slot="stat-0-value"]')).to_have_text("6")
    for expected in ("Harbor", "Summit"):
        require(context.request.post(url + "/api/v1/rio/swap").ok, "Side swap failed")
        wait_for(lambda b: b["clone_matchup"]["teams"][0]["displayName"] == expected, "Side orientation")
    desk.get_by_text("Clear league", exact=True).click()
    expect(badges).to_have_count(0)
    upload()
    mismatch = json.loads(frames[-1])
    mismatch["Away Roster 0"]["CharID"] = mismatch["Home Roster 0"]["CharID"]
    hud.write_text(json.dumps(mismatch))
    expect(badges).to_have_count(0)
    hud.write_bytes(frames[-1])
    wait_for(lambda b: b["player"]["1"]["character"]["0"]["name"] == json.loads(frames[-1])["Away Roster 0"]["CharID"], "Roster restored")
    upload()
    rematch = json.loads(frames[0])
    rematch["GameID"] = "123456789"
    hud.write_text(json.dumps(rematch))
    expect(badges).to_have_count(0)
    require(not errors, str(errors))
    print("PASS: upload, 18 IDs, 20 assets, live cards, relief pitcher, swaps, clear, mismatch and rematch")
    context.close()


def exercise_session(browser, url, hud, package):
    """Replay sanitized frames recorded from the fork in a fresh, isolated desk."""
    art = package / "Broadcast"
    manifest = art / "matchup.mssb.json"
    doc = json.loads(manifest.read_bytes())
    games = sorted(package.glob("game*.jsonl"))
    require(len(games) >= 2, "Provide at least two games.")
    ctx = browser.new_context(viewport={"width": 1600, "height": 1000})
    desk = ctx.new_page()
    desk.goto(url)
    desk.locator("button").filter(has_text="Scoreboard 1").first.wait_for(timeout=20000)
    for _ in range(3):
        if desk.get_by_role("dialog").count():
            desk.keyboard.press("Escape")
        desk.wait_for_timeout(400)
    desk.locator("button").filter(has_text="Scoreboard 1").first.click()
    desk.on("dialog", lambda d: d.accept() if d.type == "confirm" else d.dismiss())
    with desk.expect_file_chooser() as chooser:
        desk.get_by_text("Prepare league", exact=True).click()
    chooser.value.set_files([manifest, *art.glob("*.png")])
    expect(desk.get_by_text("Waiting for Rio", exact=True)).to_be_visible()

    def source(name, team):
        view = ctx.new_page()
        view.goto(f"{url}/layout/scoreboard1/{name}.html?scoreboard=1&team={team}&size=l&league=1")
        return view

    score = source("scoreboard", 1)
    cards = [source("statscard", side) for side in (1, 2)]

    def visible(pages, yes):
        for view in pages:
            expect(view.locator("html")).to_have_css("opacity", "1" if yes else "0")

    def send(data):
        tmp = hud.with_suffix(".tmp")
        tmp.write_bytes(json.dumps(data).encode())
        tmp.replace(hud)

    def wait(phase, key=None):
        score.wait_for_function("""([phase,key]) => {
          const b = OverlayBase.state.score?.[1];
          const m = b?.clone_matchup;
          return b?.clone_session?.phase === phase &&
            (key ? m?.gameId === key[0] && m?.eventNum === key[1] : !m);
        }""", arg=[phase, key], timeout=10000)

    def boundary(phase):
        send({"format": "rio-broadcast-v1", "phase": phase})
        wait(phase)
        visible([score, *cards], False)

    visible([score, *cards], False)
    ids = set()
    for game in games:
        frames = [json.loads(line) for line in game.read_bytes().splitlines()]
        gid = str(frames[0]["hud"]["GameID"])
        require(gid not in ids, "Repeated game ID")
        ids.add(gid)
        last = None
        turns = 0
        for i, data in enumerate(frames):
            frame = data["hud"]
            final = i == len(frames) - 1
            send(data)
            wait("final" if final else "live", [gid, frame["Event Num"]])
            visible([score], True)
            if final:
                visible(cards, False)
                expect(score.locator('[data-slot="final-badge"]')).to_have_attribute("opacity", "1")
                for slot, side in enumerate(("away", "home"), 1):
                    expect(score.locator("body")).to_contain_text(doc[side]["displayName"])
                    value = str(frame[side.title() + " Score"])
                    expect(score.locator(f'[data-slot="s{slot}-score"]')).to_have_text(value)
                break
            roles = [frame["Batter Roster Loc"], frame["Pitcher Roster Loc"]]
            if frame["Half Inning"]:
                roles.reverse()
            if roles == last:
                continue
            last = roles
            turns += 1
            visible(cards, True)
            for view, side, idx in zip(cards, ("away", "home"), roles):
                player = doc[side]["players"][idx]
                label = player["displayName"] + (" #" + player["number"] if player.get("number") else "")
                expect(view.locator("body")).to_contain_text(label)
                if player.get("portraitSha256"):
                    view.wait_for_function("""sha =>
                      document.querySelector('[data-slot="char-icon"]')?.href.baseVal.endsWith(sha)
                    """, arg=player["portraitSha256"])
        print(f"{game.name}: {len(frames)} frames, {turns} role pairs, final score shown", flush=True)
        boundary("waiting")

    sample = frames[0]
    sample["hud"]["GameID"] = "90001"
    send({**sample, "hudSha256": "0" * 64})
    wait("mismatch")
    visible([score, *cards], False)
    boundary("waiting")
    sample["hud"]["GameID"] = "90002"
    send(sample)
    wait("live", ["90002", sample["hud"]["Event Num"]])
    visible([score, *cards], True)
    for fault in ("malformed", "missing"):
        if fault == "malformed":
            send({"format": "rio-broadcast-v1", "phase": "frame"})
        else:
            hud.unlink()
        wait("disconnected")
        visible([score, *cards], False)
        send(sample)
        wait("live", ["90002", sample["hud"]["Event Num"]])
        visible([score, *cards], True)
    boundary("disconnected")
    desk.get_by_text("Clear league", exact=True).click()
    expect(desk.get_by_text("Prepare league", exact=True)).to_be_visible()
    visible([score, *cards], False)
    print("Wrong starting HUD, malformed file, deletion, recovery, disconnect and clear checks passed", flush=True)
    ctx.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("package", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--chromium")
    ap.add_argument("--session", action="store_true", help="Replay game*.jsonl through the automatic broadcast source")
    args = ap.parse_args()
    args.output.mkdir()
    first = None if args.session else args.package / "Replay" / "01.json"
    with TemporaryDirectory() as scratch, server(Path(scratch), args.output / "server.log", first) as env:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=args.chromium)
            if args.session:
                exercise_session(browser, *env, args.package)
            else:
                exercise(browser, *env, args.package, args.output)
