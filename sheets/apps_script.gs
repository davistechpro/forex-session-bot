/**
 * OPT Bot -> Google Sheet (Dec 2).
 * Paste this into the sheet: Extensions > Apps Script. Set SECRET to the same
 * value as SHEET_SECRET in the bot's .env, then Deploy > New deployment >
 * Web app (Execute as: Me, Who has access: Anyone). Put the web app URL in
 * .env as SHEET_WEBHOOK_URL.
 *
 * The bot sends every trade row it has for a day; rows are matched on "Key"
 * and updated in place, so re-sends never duplicate. The Weekly tab is
 * rewritten from the bot's numbers each time.
 */
const SECRET = 'CHANGE-ME';

function doPost(e) {
  const body = JSON.parse(e.postData.contents);
  if (body.secret !== SECRET) return out({ ok: false, error: 'bad secret' });
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const n = upsert(sheet(ss, 'Trades', body.headers), body.headers, body.rows || []);
    if (body.weekly) {
      const w = sheet(ss, 'Weekly', body.weekly.headers);
      w.getRange(2, 1, Math.max(w.getMaxRows() - 1, 1), w.getMaxColumns()).clearContent();
      if (body.weekly.rows.length)
        w.getRange(2, 1, body.weekly.rows.length, body.weekly.headers.length).setValues(body.weekly.rows);
    }
    return out({ ok: true, rows: n });
  } finally {
    lock.releaseLock();
  }
}

function sheet(ss, name, headers) {
  let sh = ss.getSheetByName(name);
  if (!sh) sh = ss.insertSheet(name);
  if (sh.getLastRow() === 0 || sh.getRange(1, 1).getValue() !== headers[0]) {
    sh.getRange(1, 1, 1, headers.length).setValues([headers]).setFontWeight('bold');
    sh.setFrozenRows(1);
  }
  return sh;
}

function upsert(sh, headers, rows) {
  const keyCol = headers.indexOf('Key');
  const last = sh.getLastRow();
  const keys = last > 1 ? sh.getRange(2, keyCol + 1, last - 1, 1).getValues().map(r => String(r[0])) : [];
  rows.forEach(r => {
    const i = keys.indexOf(String(r[keyCol]));
    if (i >= 0) {
      sh.getRange(i + 2, 1, 1, r.length).setValues([r]);
    } else {
      sh.appendRow(r);
      keys.push(String(r[keyCol]));
    }
  });
  return rows.length;
}

function out(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}
