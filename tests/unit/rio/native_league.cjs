const assert = require('node:assert/strict');
const state = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
global.window = {};
global.OverlayBase = {
  settings: {project_rio: {hud_enabled: true}},
  charId: name => name === 'DK' ? 2 : 0, BASE_URL: '',
  deepGet: (obj, path, d) => path.split('.').reduce((v, k) => v?.[k], obj) ?? d,
};
require('../../../public/layout/lib/rio-data.js');
const rio = window.RioData;
const board = state.score[1];
const team = board.native_players[1].length ? 1 : 2;
const rows = board.native_players[team];
for (const [i, row] of rows.entries()) {
  if (!row) continue;
  for (const role of ['batting', 'pitching']) {
    const line = rio.getStatsLineForChar(state, 1, team, i, role);
    assert.equal(line.playerId, row.playerId);
    assert.equal(line.charName, row.displayName + ' #' + row.number);
    assert.deepEqual(line.stats.map(s => s.value), row[role]);
  }
}
const names = rio.getRosterSlots(state, 1, team, {includeRole:false})
  .filter(s => s.playerId).map(s => s.name);
assert.deepEqual(names.sort(), ['Away0 #42', 'Away1 #07', 'Away2 #105']);
const line = rio.getStatsLine(state, 1, team);
assert.equal(line.role, 'batting');
assert.equal(line.playerId, 'aba833ca-259e-46b8-a70e-55ce53e21301');
assert.equal(line.charName, 'Away1 #07');
assert.deepEqual(line.stats.slice(0, 2).map(s => s.value), [3, 1]);
const other = rio.getStatsLineForChar(state, 1, 2, 1);
assert.equal(other.charName, 'Home1 #07');
assert.notEqual(other.playerId, line.playerId);
board.restored = true;
assert.equal(rio.leaguePlayer(state, 1, team, 0), null);
board.restored = false;
board.game_id = 'different';
assert.equal(rio.leaguePlayer(state, 1, team, 0), null);

for (const rawCaptain of [1, '1']) {
  board.game_id = board.native_players.gameId;
  board.player[team].rio_captainIndex = rawCaptain;
  const slots = rio.getRosterSlots(state, 1, team, {includeRole:false});
  assert.equal(slots.length, 9);
  assert.equal(slots[0].playerId, rows[1].playerId);
  assert.equal(new Set(slots.filter(s => s.playerId).map(s => s.playerId)).size, 3);
}
