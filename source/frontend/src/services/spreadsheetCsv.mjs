const dangerousPrefix = /^[\p{White_Space}\p{Cc}\p{Cf}]*[=+\-@＝＋－＠\t\r\n]/u

function quoteCell(value) {
  const text = String(value ?? '')
  const safe = typeof value === 'string' && dangerousPrefix.test(text) ? "'" + text : text
  return '"' + safe.replace(/"/g, '""') + '"'
}

export function reportSpreadsheetCsv(columns, rows) {
  return [
    columns.map(quoteCell).join(','),
    ...rows.map(row => columns.map(column => quoteCell(row[column])).join(',')),
  ].join('\r\n')
}
