const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const vm = require('node:vm');

const key = crypto.randomBytes(32).toString('hex');
const sheetId = 'synthetic-workbook';
const header = ['user_id', 'name', 'phone_normalized', 'category', 'password_hash', 'created_at'];
const rows = [header];
const permissions = [{ type: 'user', role: 'owner' }];
const lock = {
  held: false, available: true,
  tryLock() { return this.available && (this.held = true); },
  hasLock() { return this.held; },
  releaseLock() { this.held = false; }
};
let blockFormula = false;
let writes = 0;
const sheet = {
  getLastColumn: () => 6,
  getLastRow: () => rows.length,
  getRange(row, column, height) {
    return {
      getValues: () => [rows[row - 1]],
      getFormulas: () => [[blockFormula ? '=1' : '', '', '', '', '', '']],
      createTextFinder(key) {
        return {
          matchCase(yes) { assert(yes); return this; },
          matchEntireCell(yes) { assert(yes); return this; },
          useRegularExpression(yes) { assert(!yes); return this; },
          findAll() {
            return rows.slice(row - 1, row - 1 + height).flatMap((item, i) =>
              item[column - 1] === key ? [{getRow: () => row + i}] : []);
          },
        };
      },
    };
  },
};
const ctx = vm.createContext({
  ContentService: {createTextOutput: text => ({setMimeType: () => ({text})}), MimeType: {JSON: 'json'}},
  Utilities: {Charset: {UTF_8: 'utf8'}, computeHmacSha256Signature: (text, secret) =>
    [...crypto.createHmac('sha256', secret).update(text).digest()].map(v => v > 127 ? v - 256 : v)},
  PropertiesService: {getScriptProperties: () => ({getProperty: name =>
    ({USERS_BRIDGE_KEY: key, USERS_SPREADSHEET_ID: sheetId})[name]})},
  Drive: {Files: {get(id) {
    assert.equal(id, sheetId);
    return {mimeType: 'application/vnd.google-apps.spreadsheet', ownedByMe: true,
      shared: permissions.length > 1, capabilities: {canShare: true}, permissions};
  }}},
  SpreadsheetApp: {openById: id => {
    assert.equal(id, sheetId);
    return {getSheetByName: name => {assert.equal(name, 'Users'); return sheet;}};
  }},
  Sheets: {Spreadsheets: {Values: {append(body, id, range, options) {
    assert(lock.held, 'registration must hold the shared script lock');
    assert.equal(id, sheetId);
    assert.equal(range, 'Users!A:F');
    assert.equal(options.valueInputOption, 'RAW');
    rows.push([...body.values[0]]);
    writes++;
  }}}},
  LockService: {getScriptLock: () => lock}
});
vm.runInContext(fs.readFileSync('server/sheets-bridge/Code.gs', 'utf8'), ctx);
function call(operation, values, delta = 0, secret = key) {
  const payload = JSON.stringify({operation, ...values, sent_at: Math.floor(Date.now() / 1000) + delta});
  const signature = crypto.createHmac('sha256', secret).update(payload).digest('hex');
  return JSON.parse(ctx.doPost({postData:{contents: JSON.stringify({payload, signature})}}).text);
}
const first = {
  user_id: crypto.randomBytes(16).toString('hex'),
  name: '=آزمایش خام', phone_normalized: '05112345678', category: 'hospital',
  password_hash: '$argon2id$v=19$m=65536,t=3,p=2$' + 'A'.repeat(22) + '$' + 'B'.repeat(43),
  created_at: '2026-12-11T12:00:00Z'
};
assert.equal(call('create', {account:first}, -120).status, 'denied');
assert.equal(call('create', {account:first}, 0, 'wrong-key').status, 'denied');
assert.equal(call('create', {account:{...first, password_hash:'not-an-argon2-hash'}}).status, 'invalid');
assert.equal(call('create', {account:first}).status, 'created');
assert.equal(call('create', {account:first}).status, 'created'); // idempotent replay
assert.equal(call('create', {account:{...first, user_id:crypto.randomBytes(16).toString('hex')}}).status, 'duplicate');
assert.equal(writes, 1);
assert.deepEqual(rows[1], header.map(key => first[key]));
const byPhone = call('by_phone', {value:first.phone_normalized});
assert.equal(byPhone.account.password_hash, first.password_hash);
const byId = call('by_id', {value:first.user_id});
assert(!('password_hash' in byId.account));
assert.equal(byId.account.name, first.name);
lock.available = false;
assert.equal(call('create', {account:first}).status, 'busy');
lock.available = true;
permissions.push({type:'anyone',role:'writer'});
assert.equal(call('create', {account:first}).status, 'unavailable');
assert.equal(call('by_phone', {value:first.phone_normalized}).status, 'unavailable');
assert(!lock.held);
permissions.pop();
blockFormula = true;
assert.equal(call('by_id', {value:first.user_id}).status, 'unavailable');
assert.equal(writes, 1);
console.log('PASS Users bridge: verifies HMAC and timestamp; locked RAW write; idempotence; owner-only guard; no hash in profile reads.');
