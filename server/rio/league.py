"""Local lineup selection and game-scoped broadcast identities."""
import hashlib
import io
import json
from typing import Annotated, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from server.rio.pyrio.lookup import LookupDicts

ID = Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Color = Annotated[str, Field(pattern=r"^#[a-fA-F0-9]{6}$")]
Slot = Annotated[int, Field(ge=0, le=53)]
Hand = Annotated[int, Field(ge=0, le=1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Named(Record):
    displayName: str = Field(max_length=64, pattern=r"^[^\x00-\x1f\x7f]+$")


class Player(Named):
    playerId: ID
    number: str | None = Field(default=None, pattern=r"^[0-9]{1,3}$")
    charId: Slot
    sourceCharId: Slot
    fieldingPosition: int = Field(ge=0, le=8)
    battingHand: Hand
    fieldingHand: Hand
    captain: bool
    star: bool
    portraitSha256: Digest | None = None


class Team(Named):
    teamId: ID
    abbreviation: str = Field(pattern=r"^[A-Z0-9]{2,5}$")
    uniformId: str = Field(pattern=r"^[a-z0-9_-]{1,32}$")
    primaryColor: Color
    secondaryColor: Color
    logoSha256: Digest | None = None
    players: list[Player] = Field(min_length=9, max_length=9)


class Manifest(Record):
    format: Literal["mssb-matchup-v1"]
    isoSha256: Digest
    hudSha256: Digest
    away: Team
    home: Team


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs) or None in obj.values():
        raise ValueError("Duplicate key or null field.")
    return obj


def parse(raw: bytes) -> Manifest:
    if len(raw) > 65536:
        raise ValueError("Manifest exceeds 64 KiB.")
    try:
        doc = Manifest.model_validate(json.loads(raw.decode("utf8"), object_pairs_hook=unique))
    except (ValidationError, ValueError, RecursionError) as exc:
        raise ValueError("Choose a valid Clone Maker v1 manifest.") from exc
    teams = [doc.away, doc.home]
    players = doc.away.players + doc.home.players
    if doc.away.teamId == doc.home.teamId or any(not x.displayName.strip() for x in teams + players):
        raise ValueError("Check team IDs and public names.")
    if len({p.playerId for p in players}) != 18 or len({p.charId for p in players}) != 18:
        raise ValueError("The matchup requires 18 unique players and slots.")
    for team in teams:
        if sum(p.captain for p in team.players) != 1 or len({p.fieldingPosition for p in team.players}) != 9:
            raise ValueError("Each team needs one captain and nine positions.")
    return doc


def thumbnail(data, wanted):
    digest = hashlib.sha256(data).hexdigest()
    if len(data) > 2**21 or digest not in wanted:
        return None
    try:
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            if max(image.size) > 1024:
                return None
            image.thumbnail((256, 256))
            out = io.BytesIO()
            image.convert("RGBA").save(out, "PNG")
            return digest, out.getvalue()
    except (ValueError, OSError, Image.DecompressionBombError):
        return None


def position_name(value):
    if type(value) is int:
        value = LookupDicts.POSITION.get(value)
    return value if isinstance(value, str) and value in LookupDicts.POSITION_INDEX else ""


def live_positions(game, side):
    """Resolve each batting slot to one uncontested field position."""
    raw = game.get(f"{side}_fielding_positions")
    slots = [None] * 9
    if isinstance(raw, (list, tuple)) and raw:
        for i, value in enumerate(raw[:9]):
            slots[i] = LookupDicts.POSITION_INDEX.get(position_name(value))
    else:
        diamond = game.get(f"{side}_defensive_diamond")
        if isinstance(diamond, list):
            for pos, slot in enumerate(diamond[:9]):
                if type(slot) is int and 0 <= slot < 9 and diamond.count(slot) == 1:
                    slots[slot] = pos
    return [pos if slots.count(pos) == 1 else None for pos in slots]


def live_roles(game, side):
    captain = game.get(f"{side}_captain")
    roles = []
    for i, position in enumerate(live_positions(game, side)):
        role = {"fieldingPosition": position}
        if type(captain) is int and 0 <= captain < 9:
            role["captain"] = i == captain
        roles.append(role)
    return roles


def native_picks(game, side, roles):
    picks = []
    for i, role in enumerate(roles):
        pick = game.get(f"{side}_roster_{i}_native")
        picks.append({**pick, **role} if pick else None)
    return picks


def _native_rows(game, doc):
    clubs = {club.teamId: club for club in (doc.away, doc.home)}
    rows = []
    for side in ("away", "home"):
        picks = native_picks(game, side, live_roles(game, side))
        if not all(picks):
            return None
        club = clubs.pop(picks[0]["teamId"], None)
        if club is None:
            return None
        roster = {p.playerId: p for p in club.players}
        players = []
        for pick in picks:
            player = roster.pop(pick["playerId"], None)
            if (not player or pick["teamId"] != club.teamId or pick["club"] != club.abbreviation
                    or pick["displayName"] != player.displayName or pick["number"] != player.number
                    or pick["sourceName"] != LookupDicts.CHAR_NAME[player.sourceCharId]):
                return None
            players.append({**player.model_dump(exclude_none=True), **pick})
        rows.append({**club.model_dump(exclude={"players"}, exclude_none=True), "players": players})
    return rows


def live_rows(game, doc, *, allow_final=False):
    """Match in Rio order, before scoreboard orientation or captain promotion."""
    names = LookupDicts.CHAR_NAME
    if (not game or not game.get("game_id") or game.get("event_num") in (None, "") or (game.get("game_over") and not allow_final)
            or game.get("half_inning") not in (0, 1)):
        return None
    if any(k.endswith("_native") for k in game):
        return _native_rows(game, doc)
    rows = []
    for side, team in (("away", doc.away), ("home", doc.home)):
        players = []
        roles = live_roles(game, side)
        for i, player in enumerate(team.players):
            prefix = f"{side}_roster_{i}_"
            slot = game.get(prefix + "char")
            expected = names[player.charId]
            if not ((type(slot) is int and slot == player.charId) or
                    (slot == expected and list(names.values()).count(expected) == 1)):
                return None
            off = game.get(prefix + "offensive") or {}
            defense = game.get(prefix + "defensive") or {}
            players.append({
                **player.model_dump(exclude_none=True),
                "sourceName": names[player.sourceCharId],
                **roles[i],
                "batting": [off.get(k, 0) for k in ("At Bats", "Hits", "Homeruns", "RBI")],
                "pitching": [defense.get(k, 0) for k in ("Pitches Thrown", "Strikeouts", "Hits Allowed", "Earned Runs")],
            })
        rows.append({**team.model_dump(exclude={"players"}, exclude_none=True), "players": players})
    return rows


class League:
    def __init__(self, game_id, doc, art, *, automatic=False):
        self.automatic = automatic
        self.game_id = str(game_id)
        self.doc = doc
        self.art = art

    def project(self, game, swapped):
        if str((game or {}).get("game_id")) != self.game_id:
            return None
        native = any(k.endswith("_native") for k in game)
        if self.automatic:
            digest = game.get("starting_hud_sha256")
            # Interactive drafts have no starting HUD. They require all 18 native identities.
            if digest == "":
                if not native:
                    return None
            elif digest != self.doc.hudSha256:
                return None
        rows = live_rows(game, self.doc, allow_final=self.automatic or native)
        if not rows:
            return None
        for team in rows:
            for item in [team, *team["players"]]:
                for key in ("portraitSha256", "logoSha256"):
                    if item.get(key) not in self.art:
                        item.pop(key, None)
        batting = rows[game["half_inning"]]["players"]
        runners = []
        for base in ("first", "second", "third"):
            i = game.get(f"runner_on_{base}_roster")
            runners.append(batting[i]["playerId"] if game.get(f"runner_on_{base}") and
                           type(i) is int and 0 <= i < 9 else None)
        result = {"gameId": self.game_id, "teams": rows[::-1] if swapped else rows, "runners": runners}
        if self.automatic:
            result["eventNum"] = game["event_num"]
        return result


class PreparedMatchup:
    """One in-memory package. A final or a conflict closes that game ID."""

    def __init__(self, doc, art, current=None):
        self.doc = doc
        self.art = art
        self.phase = "waiting"
        self._initial = self._key(current)
        self._closed = set()
        self._rejected = None
        self._game_id = None

    @staticmethod
    def _key(frame):
        if frame:
            return str(frame.get("game_id")), frame.get("event_num")

    def status(self):
        return {"phase": self.phase, "away": self.doc.away.displayName,
                "home": self.doc.home.displayName}

    def invalidate(self, phase):
        if phase and self._game_id:
            self._closed.add(self._game_id)
            self._game_id = None
        self.phase = phase or "disconnected"

    def closed(self, game):
        return str(game.get("game_id")) in self._closed

    def follow(self, game):
        key = self._key(game)
        if key == self._initial:
            return None
        self._initial = None
        gid = str(game.get("game_id"))
        if gid in self._closed:
            return None
        if self._game_id != gid:
            if self._game_id:
                self._closed.add(self._game_id)
            self._game_id = gid
            self.phase = "waiting"
        if game.get("game_over") and self.phase != "live":
            self._closed.add(gid)
            self.phase = "waiting"
            return None
        binding = League(gid, self.doc, self.art, automatic=True)
        if gid == self._rejected or not binding.project(game, False):
            self._rejected = gid
            self.phase = "mismatch"
            return None
        self.phase = "final" if game.get("game_over") else "live"
        if self.phase == "final":
            self._closed.add(gid)
        return binding
