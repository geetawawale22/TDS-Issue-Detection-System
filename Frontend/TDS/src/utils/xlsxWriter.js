import { strToU8, Zip, ZipDeflate } from 'fflate'

/**
 * Writes an .xlsx a piece at a time: rows are turned into sheet XML and
 * compressed as they are added, so a file of several lakh rows never sits in
 * memory whole (SheetJS builds the entire workbook first and fails there).
 *
 *   const book = createWorkbook()
 *   const sheet = book.sheet('Open', columns)   // tabs keep this order
 *   sheet.add(rows)                             // as often as needed, sheets in any order
 *   const blob = book.finish()
 *
 * columns: [{ label, value(row), excelValue?(row), group?, tone? }]. Columns
 * sharing a `group` get a merged band above their headers.
 */

// Colours of a column's `tone`, the same as on screen (Common.css, .data-table-tone-*).
const TONES = {
  slate: { band: 'CBD5E1', header: 'E2E8F0', cell: 'F1F5F9' },
  rose: { band: 'FDB4BE', header: 'FFDBDF', cell: 'FFF1F2' },
}

const XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
const MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
const REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
const PACKAGE = 'http://schemas.openxmlformats.org/package/2006'

const ROWS_PER_PIECE = 1000
const MAX_CELL_TEXT = 32767 // Excel's limit

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }
function escapeXml(text) {
  return text
    // Characters XML does not allow: Excel would call the file damaged.
    // eslint-disable-next-line no-control-regex
    .replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\uFFFE\uFFFF]|[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g, '')
    .replace(/[&<>"]/g, (c) => ESCAPES[c])
}

/** 0 -> A, 26 -> AA */
function columnLetter(index) {
  let name = ''
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) name = String.fromCharCode(65 + ((n - 1) % 26)) + name
  return name
}

// Cell styles: 0 is plain; each tone has a band, a header and a cell style.
const STYLE_IDS = Object.fromEntries(
  Object.keys(TONES).map((tone, i) => [tone, { band: 3 * i + 1, header: 3 * i + 2, cell: 3 * i + 3 }]),
)

function stylesXml() {
  const fills = Object.values(TONES).flatMap((tone) => [tone.band, tone.header, tone.cell])
  const side = (name) => `<${name} style="thin"><color rgb="FFD9D9D9"/></${name}>`
  const formats = fills.map((_, i) => {
    const bold = i % 3 < 2
    const centred = i % 3 === 0
    return `<xf numFmtId="0" fontId="${bold ? 1 : 0}" fillId="${i + 2}" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"${centred ? ' applyAlignment="1"><alignment horizontal="center"/></xf>' : '/>'}`
  })
  return `${XML}<styleSheet xmlns="${MAIN}">`
    + '<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>'
    + `<fills count="${fills.length + 2}"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>`
    + `${fills.map((rgb) => `<fill><patternFill patternType="solid"><fgColor rgb="FF${rgb}"/><bgColor indexed="64"/></patternFill></fill>`).join('')}</fills>`
    // A fill hides Excel's own gridlines, so coloured cells have a border.
    + `<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border>${['left', 'right', 'top', 'bottom'].map(side).join('')}<diagonal/></border></borders>`
    + '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    + `<cellXfs count="${formats.length + 1}"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>${formats.join('')}</cellXfs>`
    + '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
}

// Excel forbids these in sheet names and caps them at 31 characters.
function safeSheetName(name, used) {
  const base = String(name || 'Sheet').replace(/[\\/?*[\]:]/g, '-').slice(0, 31) || 'Sheet'
  let candidate = base
  for (let n = 2; used.has(candidate.toLowerCase()); n += 1) {
    candidate = `${base.slice(0, 31 - String(n).length - 1)} ${n}`
  }
  used.add(candidate.toLowerCase())
  return candidate
}

function cellXml(ref, value, style) {
  const s = style ? ` s="${style}"` : ''
  if (value == null || value === '') return style ? `<c r="${ref}"${s}/>` : ''
  if (typeof value === 'number') return Number.isFinite(value) ? `<c r="${ref}"${s}><v>${value}</v></c>` : ''
  return `<c r="${ref}"${s} t="inlineStr"><is><t xml:space="preserve">${escapeXml(String(value).slice(0, MAX_CELL_TEXT))}</t></is></c>`
}

function createSheet(columns, openEntry) {
  const letters = columns.map((_, i) => columnLetter(i))
  const styleOf = columns.map((column) => STYLE_IDS[column.tone] ?? {})
  const startsGroup = (i) => columns[i].group && columns[i - 1]?.group !== columns[i].group
  const headerRow = columns.some((column) => column.group) ? 2 : 1
  let entry = null
  let lastRow = headerRow

  const write = (xml, done = false) => entry.push(strToU8(xml), done)

  // The first rows give the column widths, which come before the rows in the file.
  function start(rows) {
    entry = openEntry()
    const widths = columns.map((column) => (
      Math.min(60, Math.max(column.label.length, ...rows.slice(0, 200).map((row) => String(column.value(row) ?? '').length)) + 2)
    ))
    let xml = `${XML}<worksheet xmlns="${MAIN}"><cols>${widths.map((width, i) => `<col min="${i + 1}" max="${i + 1}" width="${width}" customWidth="1"/>`).join('')}</cols><sheetData>`
    if (headerRow === 2) {
      xml += `<row r="1">${columns.map((column, i) => cellXml(`${letters[i]}1`, startsGroup(i) ? column.group : null, styleOf[i].band)).join('')}</row>`
    }
    xml += `<row r="${headerRow}">${columns.map((column, i) => cellXml(`${letters[i]}${headerRow}`, column.label, styleOf[i].header)).join('')}</row>`
    write(xml)
  }

  return {
    add(rows) {
      if (!rows.length) return
      if (!entry) start(rows)
      for (let from = 0; from < rows.length; from += ROWS_PER_PIECE) {
        let xml = ''
        for (const row of rows.slice(from, from + ROWS_PER_PIECE)) {
          lastRow += 1
          xml += `<row r="${lastRow}">`
          for (let c = 0; c < columns.length; c += 1) {
            const column = columns[c]
            xml += cellXml(letters[c] + lastRow, column.excelValue ? column.excelValue(row) : column.value(row), styleOf[c].cell)
          }
          xml += '</row>'
        }
        write(xml)
      }
    },
    finish() {
      if (!entry) start([])
      const merges = []
      columns.forEach((column, i) => {
        if (!startsGroup(i)) return
        let end = i
        while (columns[end + 1]?.group === column.group) end += 1
        if (end > i) merges.push(`<mergeCell ref="${letters[i]}1:${letters[end]}1"/>`)
      })
      write(
        `</sheetData><autoFilter ref="A${headerRow}:${letters[letters.length - 1]}${lastRow}"/>`
        + `${merges.length ? `<mergeCells count="${merges.length}">${merges.join('')}</mergeCells>` : ''}</worksheet>`,
        true,
      )
    },
  }
}

export function createWorkbook() {
  const parts = []
  let failure = null
  const zip = new Zip((error, chunk) => {
    if (error) failure = error
    else parts.push(chunk)
  })
  const names = []
  const used = new Set()
  const sheets = []

  function openEntry(path) {
    const entry = new ZipDeflate(path, { level: 3 })
    zip.add(entry)
    return entry
  }
  const addFile = (path, xml) => openEntry(path).push(strToU8(xml), true)

  return {
    sheet(name, columns) {
      names.push(safeSheetName(name, used))
      const path = `xl/worksheets/sheet${names.length}.xml`
      const sheet = createSheet(columns, () => openEntry(path))
      sheets.push(sheet)
      return sheet
    },
    /** The finished file. */
    finish() {
      sheets.forEach((sheet) => sheet.finish())
      const type = (part, kind) => `<Override PartName="${part}" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.${kind}+xml"/>`
      addFile('[Content_Types].xml', `${XML}<Types xmlns="${PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>${type('/xl/workbook.xml', 'sheet.main')}${type('/xl/styles.xml', 'styles')}${names.map((_, i) => type(`/xl/worksheets/sheet${i + 1}.xml`, 'worksheet')).join('')}</Types>`)
      addFile('_rels/.rels', `${XML}<Relationships xmlns="${PACKAGE}/relationships"><Relationship Id="rId1" Type="${REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>`)
      addFile('xl/workbook.xml', `${XML}<workbook xmlns="${MAIN}" xmlns:r="${REL}"><sheets>${names.map((name, i) => `<sheet name="${escapeXml(name)}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join('')}</sheets></workbook>`)
      addFile('xl/_rels/workbook.xml.rels', `${XML}<Relationships xmlns="${PACKAGE}/relationships">${names.map((_, i) => `<Relationship Id="rId${i + 1}" Type="${REL}/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join('')}<Relationship Id="rId${names.length + 1}" Type="${REL}/styles" Target="styles.xml"/></Relationships>`)
      addFile('xl/styles.xml', stylesXml())
      zip.end()
      if (failure) throw failure
      return new Blob(parts, { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
    },
  }
}
