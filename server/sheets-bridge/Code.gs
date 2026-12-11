// Deploy as a separate project. This bridge never accepts a raw password.
const PROJECT_SPREADSHEET_ID = '1Z6H-1whyeoH0XNDzvY1u88dsOr2ltnVCLZQ_ukBHatc';
const USERS_COLUMNS = ['user_id', 'name', 'phone_normalized', 'category', 'password_hash', 'created_at'];
const USERS_CATEGORIES = ['nurse', 'pharmacy', 'hospital', 'service_center'];
const USERS_ID = /^[a-f0-9]{32}$/;
const USERS_PHONE = /^0[1-9][0-9]{9}$/;
const USERS_HASH = /^\$argon2id\$v=19\$m=65536,t=3,p=2\$[A-Za-z0-9+/]{22}\$[A-Za-z0-9+/]{43}$/;

function response_(status, account) {
  const body = account ? {status, account} : {status};
  return ContentService.createTextOutput(JSON.stringify(body)).setMimeType(ContentService.MimeType.JSON);
}

function authenticate_(event, key) {
  if (!key || !/^[a-f0-9]{64}$/.test(key) || !event.postData ||
      event.postData.contents.length > 8192) return null;
  const envelope = JSON.parse(event.postData.contents);
  if (typeof envelope.payload !== 'string' || !/^[a-f0-9]{64}$/.test(envelope.signature || '')) return null;
  const actual = Utilities.computeHmacSha256Signature(envelope.payload, key, Utilities.Charset.UTF_8)
    .map(byte => ((byte + 256) % 256).toString(16).padStart(2, '0')).join('');
  let mismatch = 0;
  for (let i = 0; i < actual.length; i++) mismatch |= actual.charCodeAt(i) ^ envelope.signature.charCodeAt(i);
  if (mismatch) return null;
  const request = JSON.parse(envelope.payload);
  if (!request || !Number.isInteger(request.sent_at) || Math.abs(Date.now() / 1000 - request.sent_at) > 60) return null;
  return request;
}

function privateBook_(id) {
  const file = Drive.Files.get(id, {
    fields: 'mimeType,trashed,shared,driveId,ownedByMe,capabilities(canShare),permissions(type,role,deleted)',
    supportsAllDrives: true
  });
  // Fail closed when permission metadata is missing or the file has any other viewer/editor.
  if (file.mimeType !== 'application/vnd.google-apps.spreadsheet' || file.trashed ||
      file.shared !== false || file.driveId || file.ownedByMe !== true || !file.capabilities?.canShare ||
      !Array.isArray(file.permissions)) throw new Error('Private owner-only workbook required');
  const permissions = file.permissions.filter(permission => !permission.deleted);
  if (permissions.length !== 1 || permissions[0].type !== 'user' || permissions[0].role !== 'owner') {
    throw new Error('Private owner-only workbook required');
  }
  return SpreadsheetApp.openById(id);
}

function usersSheet_(book) {
  const sheet = book.getSheetByName('Users');
  if (!sheet || sheet.getLastColumn() !== USERS_COLUMNS.length ||
      JSON.stringify(sheet.getRange(1, 1, 1, USERS_COLUMNS.length).getValues()[0]) !== JSON.stringify(USERS_COLUMNS)) {
    throw new Error('Users header mismatch');
  }
  return sheet;
}

function findRow_(sheet, column, key) {
  const rows = sheet.getLastRow() - 1;
  if (rows <= 0) return null;
  const matches = sheet.getRange(2, column, rows, 1).createTextFinder(key).matchCase(true)
    .matchEntireCell(true).useRegularExpression(false).findAll();
  if (matches.length > 1) throw new Error('Duplicate Users keys');
  if (matches.length === 0) return null;
  const row = matches[0].getRow();
  const range = sheet.getRange(row, 1, 1, USERS_COLUMNS.length);
  if (range.getFormulas()[0].some(Boolean)) throw new Error('Unexpected formula in Users');
  return range.getValues()[0];
}

function validNewAccount_(a) {
  return a && Object.keys(a).length === USERS_COLUMNS.length &&
    USERS_COLUMNS.every(column => typeof a[column] === 'string') &&
    USERS_ID.test(a.user_id) && USERS_PHONE.test(a.phone_normalized) &&
    USERS_HASH.test(a.password_hash) && USERS_CATEGORIES.includes(a.category) &&
    a.name.trim() === a.name && a.name.length > 0 && [...a.name].length <= 120 &&
    !/[\u0000-\u001f\u007f]/.test(a.name) &&
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(a.created_at);
}

function doPost(event) {
  let lock;
  try {
    const props = PropertiesService.getScriptProperties();
    const request = authenticate_(event, props.getProperty('USERS_BRIDGE_KEY'));
    if (!request) return response_('denied');
    const id = props.getProperty('USERS_SPREADSHEET_ID') || PROJECT_SPREADSHEET_ID;
    if (request.operation === 'create') {
      const account = request.account;
      if (!validNewAccount_(account)) return response_('invalid');
      // The deployed Apps Script project is the single writer, even with multiple Python workers.
      lock = LockService.getScriptLock();
      if (!lock.tryLock(4000)) return response_('busy');
      const sheet = usersSheet_(privateBook_(id));
      const old = findRow_(sheet, 3, account.phone_normalized);
      if (old) return response_(USERS_COLUMNS.every((column, i) => old[i] === account[column]) ? 'created' : 'duplicate');
      const values = [USERS_COLUMNS.map(column => account[column])];
      Sheets.Spreadsheets.Values.append({values}, id, 'Users!A:F',
        {valueInputOption: 'RAW', insertDataOption: 'INSERT_ROWS'});
      return response_('created');
    }
    const byPhone = request.operation === 'by_phone';
    if (!byPhone && request.operation !== 'by_id') return response_('invalid');
    if (typeof request.value !== 'string' || !(byPhone ? USERS_PHONE : USERS_ID).test(request.value)) {
      return response_('invalid');
    }
    const row = findRow_(usersSheet_(privateBook_(id)), byPhone ? 3 : 1, request.value);
    if (!row) return response_('missing');
    const account = {user_id: row[0], name: row[1], phone_normalized: row[2], category: row[3]};
    if (byPhone) account.password_hash = row[4];
    return response_('found', account);
  } catch {
    return response_('unavailable');
  } finally {
    if (lock?.hasLock()) lock.releaseLock();
  }
}
