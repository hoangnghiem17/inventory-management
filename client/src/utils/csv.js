// CSV helpers. Free of Vue so any view can reuse them.

// Spreadsheet apps treat a text cell that starts with one of these as a formula, so
// untrusted text such as an item name could run one when the file is opened (CSV
// injection). Prefixing a single quote forces the cell to plain text.
// Numbers are exempt: a negative number legitimately starts with '-'.
const FORMULA_START = /^[=+\-@\t\r]/

export function escapeCsvCell(value) {
  if (value === null || value === undefined) return ''
  let text = String(value)
  if (typeof value === 'string' && FORMULA_START.test(text)) {
    text = `'${text}`
  }
  // RFC 4180: quote cells containing a comma, quote or line break, and double any quotes.
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

// headers: string[]; rows: any[][] in the same column order. CRLF line endings per RFC 4180.
export function toCsv(headers, rows) {
  return [headers, ...rows].map((row) => row.map(escapeCsvCell).join(',')).join('\r\n')
}

export function downloadCsv(filename, csvText) {
  // The BOM makes Excel read the file as UTF-8; without it Japanese text and the yen sign
  // show up garbled.
  const blob = new Blob(['﻿', csvText], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  // Revoke on the next tick so the browser has started the download.
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
