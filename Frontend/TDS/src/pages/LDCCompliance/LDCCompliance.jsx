import { useEffect, useMemo, useRef, useState } from 'react'
import { useSelector } from 'react-redux'
import * as XLSX from 'xlsx'
import toast from 'react-hot-toast'
import {
  AlertTriangle, Download, FileSpreadsheet, IdCard, Upload,
  ShieldCheck, Search, RotateCcw,
} from 'lucide-react'
import DataTable from '@/components/Common/DataTable'
import StatusBadge from '@/components/Common/StatusBadge'
import { fetchLdcCertificates, uploadLdcCertificates } from '@/services/ldcService'
import { downloadCsv, downloadExcel } from '@/utils/csvExport'
import { formatDate } from '@/utils/utils'
import SearchInput from '@/components/Common/SearchInput'
import '@/components/Common/Common.css'
import './LDCCompliance.css'

const REQUIRED_COLUMNS = [
  'PAN',
  'Company_Code',
  'Exemption_Number',
  'Exemption_Percentage',
  'Exemption_From',
  'Exemption_To',
]

const PAN_RE = /^[A-Z]{5}[0-9]{4}[A-Z]$/
const LDC_TEMP_STORAGE_KEY = 'tds.ldcCompliance.tempRows'
const LDC_UPLOAD_META_KEY = 'tds.ldcCompliance.uploadMeta'
const ldcPageCache = {
  rows: null,
  fileName: '',
  search: '',
  supplierFilter: 'all',
  vendorCodeFilter: 'all',
  panFilter: 'all',
  quickFilter: 'all',
  uploadResult: null,
  uploadIssues: null,
  stats: null,
  loaded: false,
}
/** Reload certificates from the backend on the next visit (after an import elsewhere, e.g. the SAP data API). */
export function invalidateLdcPageCache() {
  ldcPageCache.rows = null
  ldcPageCache.loaded = false
  ldcPageCache.uploadResult = null
  ldcPageCache.uploadIssues = null
  ldcPageCache.stats = null
  try { window.localStorage.removeItem(LDC_UPLOAD_META_KEY) } catch { /* storage may be unavailable */ }
}

const TODAY = new Date()
TODAY.setHours(0, 0, 0, 0)
const EXPIRING_SOON_DAYS = 30
const ALLOWED_LDC_COMPANY_CODES = new Set(['1001', '1079', '1081'])
const amountDisplay = (value) => (
  value == null || value === '' ? '—' : Number(value).toLocaleString('en-IN')
)
const hasPositiveLimit = (row) => Number(row?.approvedLimit) > 0
const isAllowedLdcCompanyCode = (companyCode) => ALLOWED_LDC_COMPANY_CODES.has(String(companyCode || '').trim())
const NEW_SECTION_BY_OLD_SECTION = {
  '193': '393(1)5(i)',
  '194': '393(1)7',
  '194A': '393(1)5(ii)',
  '194C': '393(1)6(i)',
  '194H': '393(1)1(ii)',
  '194I': '393(1)2(ii)',
  '194IA': '393(1)3(i)',
  '194J': '393(1)6(iii)',
  '194K': '393(1)4(i)',
  '194LA': '393(1)3(iii)',
  '194O': '393(1)8(v)',
  '194Q': '393(1)8(ii)',
  '194R': '393(1)8(iv)',
  '195': '393(2)',
}
const OLD_SECTION_BY_NEW_CLAUSE = {
  '1(i)': '194D',
  '1(ii)': '194H',
  '2(i)': '194IB',
  '2(ii)': '194I',
  '3(i)': '194IA',
  '3(ii)': '194IC',
  '3(iii)': '194LA',
  '4(i)': '194K',
  '5(i)': '193',
  '5(ii)': '194A',
  '5(iii)': '194A',
  '6(i)': '194C',
  '6(ii)': '194M',
  '6(iii)(a)': '194J',
  '6(iii)(b)': '194J',
  '6(iii)(c)': '194J',
  '6(iii)(d)': '194J',
  '6(iii)(e)': '194J',
  '7': '194',
  '8(ii)': '194Q',
  '8(iv)': '194R',
  '8(v)': '194O',
}
const OLD_SECTION_BY_WTAX_CODE = {
  '8I': '194I',
  C1: '194C',
  C4: '194C',
  CP: '194C',
  JI: '194J',
  JP: '194J',
  HP: '194H',
  LP: '194Q',
  MI: '194R',
}
const SECTION_BY_WTAX_PAIR = {
  '8I/IA': { oldSection: '194I', newSection: '393(1)2(ii)' },
  'CI/C3': { oldSection: '194C', newSection: '393(1)6(i)' },
  'HI/H1': { oldSection: '194H', newSection: '393(1)1(ii)' },
  'II/I1': { oldSection: '194I', newSection: '393(1)2(ii)' },
  'II/I4': { oldSection: '194I', newSection: '393(1)2(ii)' },
  'IP/I1': { oldSection: '194I', newSection: '393(1)2(ii)' },
  'JI/J3': { oldSection: '194J', newSection: '393(1)6(iii)(a)' },
  'JP/J3': { oldSection: '194J', newSection: '393(1)6(iii)(b)' },
  'L1/L1': { oldSection: '194Q', newSection: '393(1)8(ii)' },
  'R1/I1': { oldSection: '194R', newSection: '393(1)8(iv)' },
}

function clean(value) {
  return String(value ?? '').trim()
}

function normalizeHeader(value) {
  return clean(value).replace(/\s+/g, '_')
}

function parseBool(value) {
  if (clean(value) === '') return false
  const text = clean(value).toLowerCase()
  return ['true', 'yes', 'y', '1', 'verified', 'x', 'active'].includes(text)
}

function parseDateValue(value) {
  if (!value) return null
  if (value instanceof Date && !Number.isNaN(value.getTime())) {
    const date = new Date(value)
    date.setHours(0, 0, 0, 0)
    return date
  }
  if (typeof value === 'number') {
    const parsed = XLSX.SSF.parse_date_code(value)
    if (!parsed) return null
    return new Date(parsed.y, parsed.m - 1, parsed.d)
  }
  const text = clean(value)
  if (/^\d{8}$/.test(text)) {
    const date = new Date(Number(text.slice(0, 4)), Number(text.slice(4, 6)) - 1, Number(text.slice(6, 8)))
    return Number.isNaN(date.getTime()) ? null : date
  }
  const date = new Date(text)
  if (Number.isNaN(date.getTime())) return null
  date.setHours(0, 0, 0, 0)
  return date
}

function normalizeNewClause(rawClause) {
  const parts = clean(rawClause).toLowerCase().match(/\d+|[a-z]+/g)
  if (!parts?.length) return ''
  return parts[0] + parts.slice(1).map((part) => `(${part})`).join('')
}

function formatSectionDisplay(value) {
  const text = clean(value).toUpperCase()
  if (!text) return ''

  const newSectionMatch = text.match(/393\s*\(\s*(\d+)\s*\)\s*(\d+(?:\s*\(\s*[A-Z]+\s*\)?){0,2})/i)
  const newSection = newSectionMatch
    ? `393(${newSectionMatch[1]})${normalizeNewClause(newSectionMatch[2])}`
    : ''
  const legacyMatch = text.match(/\b(19\d[A-Z]{0,3})\b/i)
  const oldFromNew = newSection.startsWith('393(1)')
    ? OLD_SECTION_BY_NEW_CLAUSE[newSection.replace('393(1)', '')]
    : ''
  const codeParts = text.split('/').map((part) => part.trim()).filter(Boolean)
  const pairSection = SECTION_BY_WTAX_PAIR[codeParts.join('/')]
  if (pairSection) return `${pairSection.oldSection} / ${pairSection.newSection}`
  const oldFromWtax = codeParts.map((part) => OLD_SECTION_BY_WTAX_CODE[part]).find(Boolean)
  const oldSection = legacyMatch?.[1]?.toUpperCase() || oldFromNew || oldFromWtax
  const fallbackNewSection = oldSection ? NEW_SECTION_BY_OLD_SECTION[oldSection] : ''

  if (oldSection && (newSection || fallbackNewSection)) return `${oldSection} / ${newSection || fallbackNewSection}`
  return oldSection || text
}

function dateStatus(row) {
  if (!row.validFrom || !row.validTo) return 'Unknown'
  if (TODAY < row.validFrom) return 'Future'
  if (TODAY > row.validTo) return 'Expired'
  return 'Active'
}

function certificateStatus(validFromValue, validToValue) {
  return dateStatus({
    validFrom: parseDateValue(validFromValue),
    validTo: parseDateValue(validToValue),
  })
}

function isActiveCertificate(row) {
  return row.status === 'ACTIVE' && dateStatus(row) === 'Active'
}

function isExpiringSoon(row) {
  if (!isActiveCertificate(row)) return false
  const daysUntilExpiry = (row.validTo.getTime() - TODAY.getTime()) / (1000 * 60 * 60 * 24)
  return daysUntilExpiry >= 0 && daysUntilExpiry <= EXPIRING_SOON_DAYS
}

function dateKey(date) {
  return date instanceof Date && !Number.isNaN(date.getTime()) ? date.toISOString().slice(0, 10) : ''
}

function certificateBaseKey(row) {
  return [
    row.certificateNumber,
    row.pan,
    row.vendorCode,
    row.companyCode,
    row.deductorTan,
    row.wtaxType,
    row.wtx,
    dateKey(row.validFrom),
    dateKey(row.validTo),
    row.approvedRate ?? '',
  ].map((value) => clean(value).toUpperCase()).join('|')
}

function isMappedSection(section) {
  return clean(section).includes(' / ')
}

function isSpecificMappedSection(section) {
  return /\(\s*[a-z]\s*\)/i.test(clean(section).replace(/^.*393\(1\)6\(iii\)/i, ''))
}

function isGenericMappedSection(section) {
  return clean(section).toUpperCase() === '194J / 393(1)6(III)'
}

function certificateIdentityKey(row) {
  const sectionKey = isMappedSection(row.section) ? clean(row.section).toUpperCase() : ''
  return `${certificateBaseKey(row)}|${sectionKey}`
}

function preferCertificateRow(current, candidate) {
  if (!current) return candidate
  if (hasPositiveLimit(candidate) && !hasPositiveLimit(current)) return candidate
  const currentHasMappedSection = isMappedSection(current.section)
  const candidateHasMappedSection = isMappedSection(candidate.section)
  if (candidateHasMappedSection && !currentHasMappedSection) return candidate
  if (!current.vendorName && candidate.vendorName) return candidate
  return current
}

function uniqueCertificateRows(sourceRows) {
  const mappedBaseKeys = new Set(
    sourceRows
      .filter((row) => isMappedSection(row.section))
      .map(certificateBaseKey)
  )
  const specificBaseKeys = new Set(
    sourceRows
      .filter((row) => isSpecificMappedSection(row.section))
      .map(certificateBaseKey)
  )
  const rowsByCertificate = new Map()
  sourceRows.forEach((row) => {
    if (!isMappedSection(row.section) && mappedBaseKeys.has(certificateBaseKey(row))) return
    if (isGenericMappedSection(row.section) && specificBaseKeys.has(certificateBaseKey(row))) return
    const key = certificateIdentityKey(row)
    rowsByCertificate.set(key, preferCertificateRow(rowsByCertificate.get(key), row))
  })
  return [...rowsByCertificate.values()]
}

// Normal (statutory) TDS rate per old section, mirroring the backend's
// config/tds_sections.yaml. 194I and 194J have two legitimate rates, each
// tagged with a short label; 194C depends on the PAN holder (4th letter
// P/H → 1%, else 2%).
const DUAL_RATE_SECTIONS = {
  '194J': [{ rate: 2, label: 'tech', name: 'technical' }, { rate: 10, label: 'prof', name: 'professional' }],
  '194I': [{ rate: 2, label: 'P&M', name: 'plant & machinery' }, { rate: 10, label: 'L&B', name: 'land & building' }],
}
const STATUTORY_RATES = {
  '193': 10, '194': 10, '194A': 10, '194H': 2, '194IA': 1, '194K': 10,
  '194LA': 10, '194N': 2, '194O': 0.1, '194Q': 0.1,
  '196A': 20, '196B': 10, '196C': 10, '196D': 20,
}

function statutoryRates(row) {
  const section = clean(row.section).toUpperCase().match(/\b(19\d[A-Z]{0,2})\b/)?.[1]
  if (!section) return []
  if (section === '194C') return [{ rate: ['P', 'H'].includes(clean(row.pan).toUpperCase()[3]) ? 1 : 2 }]
  if (DUAL_RATE_SECTIONS[section]) return DUAL_RATE_SECTIONS[section]
  return STATUTORY_RATES[section] != null ? [{ rate: STATUTORY_RATES[section] }] : []
}

// Rate TDS should be deducted at under the certificate:
// normal rate × (100 − exemption %) / 100. Empty when either is unknown.
function effectiveRates(row) {
  if (row.approvedRate == null) return []
  return statutoryRates(row).map((item) => ({
    ...item,
    effective: Math.round(item.rate * (100 - row.approvedRate)) / 100,
  }))
}

// "1.2%", or "0.2% (tech) / 1% (prof)" for two-rate sections. When both
// work out the same (e.g. 100% exemption → 0%), a single value is enough.
function formatEffectiveRates(row) {
  const rates = effectiveRates(row)
  if (!rates.length) return '—'
  if (new Set(rates.map((item) => item.effective)).size === 1) return `${rates[0].effective}%`
  return rates.map((item) => `${item.effective}% (${item.label})`).join(' / ')
}

// Tooltip in words, e.g. "Normal rate 2%, less 40% exemption = 1.2%".
function effectiveRateExplanation(row) {
  const rates = effectiveRates(row)
  if (!rates.length) return ''
  const normal = rates.map((item) => (item.name ? `${item.rate}% (${item.name})` : `${item.rate}%`)).join(' or ')
  return `Normal rate ${normal}, less ${row.approvedRate}% exemption = ${formatEffectiveRates(row)}`
}

function ldcSectionKey(normalized) {
  const explicitSection = clean(normalized.TDS_Section || normalized.Applicable_TDS_Section).toUpperCase()
  if (explicitSection) return explicitSection
  const wtaxType = clean(normalized.WTax_Type).toUpperCase()
  const wtx = clean(normalized.WTx).toUpperCase()
  if (wtaxType && wtx) return `${wtaxType}/${wtx}`
  return wtx || wtaxType
}

function restoreRowsFromStorage() {
  // The backend is the source of truth for saved certificates. Older builds
  // stored the complete upload here, which can exceed the browser quota.
  try { window.localStorage.removeItem(LDC_TEMP_STORAGE_KEY) } catch { /* storage may be unavailable */ }
  return []
}

function restoreUploadMeta() {
  try {
    return JSON.parse(window.localStorage.getItem(LDC_UPLOAD_META_KEY) || 'null')
  } catch {
    return null
  }
}

function compactIssueRow(row) {
  return {
    id: `issue-${row.rowNumber || row.id}`,
    rowNumber: row.rowNumber,
    certificateNumber: row.certificateNumber || '',
    pan: row.pan || '',
    vendorName: row.vendorName || '',
    vendorCode: row.vendorCode || '',
    companyCode: row.companyCode || '',
    section: row.section || '',
    approvedRate: row.approvedRate ?? null,
    validFrom: row.validFrom instanceof Date ? row.validFrom.toISOString() : row.validFrom || null,
    validTo: row.validTo instanceof Date ? row.validTo.toISOString() : row.validTo || null,
    issues: row.issues ?? [],
  }
}

function restoreIssueRows(rows) {
  return (rows ?? []).map((row, index) => ({
    ...row,
    id: row.id || `issue-${row.rowNumber || index}`,
    isIssueRow: true,
    validFrom: parseDateValue(row.validFrom),
    validTo: parseDateValue(row.validTo),
  }))
}

function restoreUploadResult(uploadMeta, issueRows = []) {
  if (!uploadMeta) return null
  return {
    inserted: uploadMeta.inserted ?? 0,
    updated: uploadMeta.updated ?? 0,
    issueRows: uploadMeta.issueRows ?? issueRows.length,
    totalRows: uploadMeta.totalRows,
  }
}

function saveUploadMeta(fileName, result, issueRows = []) {
  try {
    window.localStorage.setItem(LDC_UPLOAD_META_KEY, JSON.stringify({
      fileName,
      inserted: result.inserted ?? 0,
      updated: result.updated ?? 0,
      issueRows: result.issueRows ?? 0,
      totalRows: result.totalRows,
      issues: issueRows.map(compactIssueRow),
    }))
  } catch {
    // Summary metadata is helpful after refresh, but not required for upload.
  }
}

function uploadSummary(uploadResult, rowCount) {
  if (!uploadResult) return `Required columns: ${REQUIRED_COLUMNS.join(', ')}`
  const csvRows = uploadResult.totalRows ?? rowCount
  const uniqueSaved = uploadResult.inserted + uploadResult.updated
  return `${csvRows} CSV rows · ${uniqueSaved} unique saved · ${uploadResult.issueRows} issue rows`
}

function normalizeRow(row, index) {
  const normalized = {}
  Object.entries(row).forEach(([key, value]) => {
    normalized[normalizeHeader(key)] = value
  })

  const rawPan = clean(normalized.PAN || normalized.Tax_Number_3 || normalized.Tax_Number_1).toUpperCase()
  const pan = rawPan.length === 15 ? rawPan.slice(2, 12) : rawPan
  const validFrom = parseDateValue(normalized.Valid_From || normalized.Exemption_From)
  const validTo = parseDateValue(normalized.Valid_To || normalized.Exemption_To)
  const rate = Number(clean(normalized.Approved_TDS_Rate || normalized.Exemption_Percentage))
  const limit = Number(clean(normalized.Approved_Amount_Limit || normalized.Exemption_Threshold))

  return {
    id: `ldc-${index}`,
    rowNumber: index + 2,
    certificateNumber: clean(normalized.Certificate_Number || normalized.Exemption_Number),
    pan,
    vendorName: clean(normalized.Vendor_Name || normalized.Supplier_Name || normalized.Supplier),
    vendorCode: clean(normalized.Vendor_Code || normalized.Supplier),
    companyCode: clean(normalized.Company_Code),
    deductorTan: clean(normalized.Deductor_TAN).toUpperCase(),
    wtaxType: clean(normalized.WTax_Type).toUpperCase(),
    wtx: clean(normalized.WTx).toUpperCase(),
    section: formatSectionDisplay(ldcSectionKey(normalized)),
    approvedRate: Number.isFinite(rate) ? rate : null,
    validFrom,
    validTo,
    taxYear: clean(normalized.Tax_Year),
    approvedLimit: Number.isFinite(limit) ? limit : null,
    status: clean(normalized.Status || 'ACTIVE').toUpperCase(),
    isVerified: parseBool(normalized.Is_Verified || normalized.W_Tax || 'true'),
    lastVerifiedDate: parseDateValue(normalized.Last_Verified_Date),
    parentCertificateNumber: clean(normalized.Parent_Certificate_Number),
    isChildCertificate: parseBool(normalized.Is_Child_Certificate),
    remarks: clean(normalized.Remarks),
  }
}

function validateRows(rows) {
  const certificateCounts = new Map()
  rows.forEach((row) => {
    if (!row.certificateNumber) return
    const key = `${row.certificateNumber}|${row.pan}|${row.vendorCode}|${row.companyCode}|${row.deductorTan}|${row.wtaxType}|${row.wtx}|${row.section}`
    certificateCounts.set(key, (certificateCounts.get(key) ?? 0) + 1)
  })

  return rows.map((row) => {
    const issues = []
    if (!row.certificateNumber) issues.push('Certificate number missing')
    if (!PAN_RE.test(row.pan)) issues.push('PAN format invalid')
    if (!row.vendorName) issues.push('Vendor name missing')
    if (!row.companyCode) issues.push('Company code missing')
    if (!row.section) issues.push('TDS section missing')
    if (row.approvedRate == null) issues.push('Exemption percentage missing/invalid')
    if (row.approvedRate != null && (row.approvedRate < 0 || row.approvedRate > 100)) issues.push('Exemption percentage must be between 0 and 100')
    if (!row.validFrom) issues.push('Valid From date missing/invalid')
    if (!row.validTo) issues.push('Valid To date missing/invalid')
    if (row.validFrom && row.validTo && row.validFrom > row.validTo) issues.push('Valid From is after Valid To')
    if (row.status !== 'ACTIVE') issues.push('Certificate status is not ACTIVE')
    if (!row.isVerified) issues.push('Certificate not verified')
    if (row.isChildCertificate && !row.parentCertificateNumber) issues.push('Child certificate missing parent certificate')

    const duplicateKey = `${row.certificateNumber}|${row.pan}|${row.vendorCode}|${row.companyCode}|${row.deductorTan}|${row.wtaxType}|${row.wtx}|${row.section}`
    if (certificateCounts.get(duplicateKey) > 1) issues.push('Duplicate certificate scope in upload')

    return {
      ...row,
      vendorCodes: row.vendorCode ? [row.vendorCode] : [],
      validationStatus: validationStatusForIssues(issues),
      issues,
    }
  })
}

function validationStatusForIssues(issues = []) {
  if (issues.includes('PAN format invalid')) return 'Invalid PAN'
  if (issues.includes('PAN missing')) return 'PAN Missing'
  return issues.length ? 'Issue' : 'Valid'
}

export default function LDCCompliance() {
  const selectedCompanyCode = useSelector((state) => state.app.selectedCompanyCode)
  const isAdmin = useSelector((state) => state.auth.user?.role === 'admin')
  const [rows, setRows] = useState(() => ldcPageCache.rows ?? [])
  const [fileName, setFileName] = useState(() => ldcPageCache.fileName)
  const [search, setSearch] = useState(() => ldcPageCache.search)
  const [supplierFilter, setSupplierFilter] = useState(() => ldcPageCache.supplierFilter)
  const [vendorCodeFilter, setVendorCodeFilter] = useState(() => ldcPageCache.vendorCodeFilter)
  const [panFilter, setPanFilter] = useState(() => ldcPageCache.panFilter)
  const [quickFilter, setQuickFilter] = useState(() => ldcPageCache.quickFilter)
  const [uploadResult, setUploadResult] = useState(() => ldcPageCache.uploadResult)
  const [uploadIssues, setUploadIssues] = useState(() => ldcPageCache.uploadIssues ?? [])
  const [isLoadingCertificates, setIsLoadingCertificates] = useState(() => !(ldcPageCache.rows ?? []).some((row) => !row.isIssueRow))
  const [isUploading, setIsUploading] = useState(false)
  const inputRef = useRef(null)

  useEffect(() => {
    if (rows.length || !(ldcPageCache.rows ?? []).length) {
      ldcPageCache.rows = rows
    }
    ldcPageCache.fileName = fileName
    ldcPageCache.search = search
    ldcPageCache.supplierFilter = supplierFilter
    ldcPageCache.vendorCodeFilter = vendorCodeFilter
    ldcPageCache.panFilter = panFilter
    ldcPageCache.quickFilter = quickFilter
    ldcPageCache.uploadResult = uploadResult
    ldcPageCache.uploadIssues = uploadIssues
  }, [rows, fileName, search, supplierFilter, vendorCodeFilter, panFilter, quickFilter, uploadResult, uploadIssues])

  useEffect(() => {
    const cacheHasCertificateRows = (ldcPageCache.rows ?? []).some((row) => !row.isIssueRow)
    if (ldcPageCache.loaded && cacheHasCertificateRows) return
    ldcPageCache.loaded = true
    let isMounted = true
    setIsLoadingCertificates(!cacheHasCertificateRows)
    const tempRows = restoreRowsFromStorage()
    const uploadMeta = restoreUploadMeta()
    const restoredIssueRows = restoreIssueRows(uploadMeta?.issues)
    setUploadIssues(restoredIssueRows)
    const restoredUploadResult = restoreUploadResult(uploadMeta, restoredIssueRows)
    if (restoredUploadResult) {
      setUploadResult(restoredUploadResult)
      setFileName(uploadMeta?.fileName || 'Saved LDC certificate master')
    }
    if (tempRows.length) {
      setRows(tempRows)
      setIsLoadingCertificates(false)
      setFileName(uploadMeta?.fileName || 'Saved temporary LDC upload')
      setUploadResult({
        inserted: 0,
        updated: tempRows.length,
        issueRows: tempRows.filter((row) => row.issues.length).length,
        totalRows: uploadMeta?.totalRows ?? tempRows.length,
      })
    }
    fetchLdcCertificates()
      .then((result) => {
        if (!isMounted || tempRows.length) return
        const savedRows = (result.certificates ?? []).map((row, index) => {
          const issues = row.issues ?? []
          return {
            id: `saved-ldc-${index}`,
            rowNumber: row.rowNumber,
            certificateNumber: row.certificateNumber || '',
            pan: row.pan || '',
            vendorName: row.vendorName || '',
            vendorCode: row.vendorCode || '',
            companyCode: row.companyCode || '',
            deductorTan: row.deductorTan || '',
            wtaxType: row.wtaxType || '',
            wtx: row.wtx || '',
            section: formatSectionDisplay(row.section),
            approvedRate: row.approvedRate ?? null,
            validFrom: parseDateValue(row.validFrom),
            validTo: parseDateValue(row.validTo),
            taxYear: row.taxYear || '',
            approvedLimit: row.approvedLimit ?? null,
            status: row.status || '',
            isVerified: Boolean(row.isVerified),
            lastVerifiedDate: parseDateValue(row.lastVerifiedDate),
            parentCertificateNumber: row.parentCertificateNumber || '',
            isChildCertificate: Boolean(row.isChildCertificate),
            remarks: row.remarks || '',
            vendorCodes: [],
            validationStatus: validationStatusForIssues(issues),
            issues,
          }
        })
        const savedIssueRows = restoreIssueRows(result.issueRows)
        const unsavedIssueRows = savedIssueRows.filter((row) => !row.savedToMaster)
        setUploadIssues(savedIssueRows.length ? savedIssueRows : restoreIssueRows(uploadMeta?.issues))
        setRows([...savedRows, ...unsavedIssueRows])
        setIsLoadingCertificates(false)
        if (savedRows.length || unsavedIssueRows.length) {
          setFileName(uploadMeta?.fileName || 'Saved LDC certificate master')
          setUploadResult({
            inserted: 0,
            updated: savedRows.length,
            issueRows: savedIssueRows.length,
            totalRows: savedRows.length + unsavedIssueRows.length,
          })
        }
      })
      .catch(() => {
        if (isMounted) setIsLoadingCertificates(false)
        // The page can still be used for upload if the saved-list endpoint is temporarily unavailable.
      })
    return () => { isMounted = false }
  }, [])

  async function handleFile(file) {
    if (!file) return
    const extension = file.name.split('.').pop()?.toLowerCase()
    if (!['csv', 'xlsx', 'xls', 'xlsm'].includes(extension)) {
      toast.error('Upload a CSV, XLSX, XLSM, or XLS file.')
      return
    }

    try {
      setIsUploading(true)
      const buffer = await file.arrayBuffer()
      const workbook = XLSX.read(buffer, { type: 'array', cellDates: true })
      const sheet = workbook.Sheets[workbook.SheetNames[0]]
      const rawRows = XLSX.utils.sheet_to_json(sheet, { defval: '' })
      if (!rawRows.length) {
        toast.error('The uploaded file has no LDC rows.')
        return
      }

      const headers = Object.keys(rawRows[0]).map(normalizeHeader)
      const missing = REQUIRED_COLUMNS.filter((column) => !headers.includes(column))
      if (missing.length) {
        toast.error(`Missing columns: ${missing.join(', ')}`)
      }

      const localRows = validateRows(rawRows.map(normalizeRow))
      const result = await uploadLdcCertificates(file)
      const backendIssuesByRow = new Map((result.certificates ?? []).map((row) => [row.rowNumber, row.issues ?? []]))

      const mergedRows = localRows.map((row) => {
        const backendIssues = backendIssuesByRow.get(row.rowNumber)
        if (!backendIssues) return row
        return {
          ...row,
          issues: backendIssues,
          validationStatus: validationStatusForIssues(backendIssues),
        }
      })
      const issueDetails = mergedRows.filter((row) => row.issues.length)
      setRows(mergedRows)
      setUploadIssues(issueDetails)
      setIsLoadingCertificates(false)
      // Do not cache the full certificate master in localStorage. The backend
      // persists this upload and the saved-list endpoint restores it on load.
      try { window.localStorage.removeItem(LDC_TEMP_STORAGE_KEY) } catch { /* storage may be unavailable */ }
      setUploadResult(result)
      saveUploadMeta(file.name, result, issueDetails)
      setFileName(file.name)
      toast.success(`LDC file saved. ${result.inserted} inserted, ${result.updated} updated.`)
    } catch (error) {
      toast.error(error.message || 'Could not upload this file. Check the format and try again.')
    } finally {
      setIsUploading(false)
      if (inputRef.current) inputRef.current.value = ''
    }
  }

  const allowedRows = useMemo(
    () => rows.filter((row) => isAllowedLdcCompanyCode(row.companyCode)
      && (!selectedCompanyCode || row.companyCode === selectedCompanyCode)),
    [rows, selectedCompanyCode],
  )

  const stats = useMemo(() => {
    const allowedIssueCount = [
      ...uploadIssues.filter((row) => isAllowedLdcCompanyCode(row.companyCode)
        && (!selectedCompanyCode || row.companyCode === selectedCompanyCode)
        && (row.issues ?? []).length),
      ...allowedRows.filter((row) => (row.issues ?? []).length),
    ].reduce((seen, row) => {
      const key = row.id || `${row.rowNumber || ''}|${row.certificateNumber || ''}|${row.pan || ''}|${row.companyCode || ''}`
      seen.add(key)
      return seen
    }, new Set()).size
    const activeRows = uniqueCertificateRows(allowedRows.filter(isActiveCertificate))
    const uniquePans = new Set(allowedRows.map((row) => row.pan).filter(Boolean))
    const expiringSoon = activeRows.filter(isExpiringSoon)
    const nextStats = {
      total: allowedRows.length,
      valid: activeRows.length,
      issues: allowedIssueCount,
      uniquePans: uniquePans.size,
      active: activeRows.length,
      expiringSoon: expiringSoon.length,
    }
    if (rows.some((row) => !row.isIssueRow)) {
      ldcPageCache.stats = nextStats
    }
    return nextStats
  }, [rows, allowedRows, uploadResult, uploadIssues, selectedCompanyCode])

  const hasCertificateRows = rows.some((row) => !row.isIssueRow)
  const isCertificateDataPending = isLoadingCertificates && !hasCertificateRows
  const visibleStats = isCertificateDataPending && ldcPageCache.stats ? ldcPageCache.stats : stats
  const kpiValue = (value) => (
    isCertificateDataPending && !ldcPageCache.stats ? '...' : value
  )

  const allowedIssueRows = useMemo(() => {
    const byKey = new Map()
    const addRow = (row) => {
      if (!isAllowedLdcCompanyCode(row.companyCode)
        || (selectedCompanyCode && row.companyCode !== selectedCompanyCode)
        || !(row.issues ?? []).length) return
      const key = row.id || `${row.rowNumber || ''}|${row.certificateNumber || ''}|${row.pan || ''}|${row.companyCode || ''}`
      if (!byKey.has(key)) byKey.set(key, row)
    }
    uploadIssues.forEach(addRow)
    allowedRows.forEach(addRow)
    return [...byKey.values()]
  }, [allowedRows, uploadIssues, selectedCompanyCode])

  const filteredRows = useMemo(() => {
    const needle = search.toLowerCase()
    const activeRows = uniqueCertificateRows(allowedRows.filter(isActiveCertificate))
    const displayRows = quickFilter === 'issues'
      ? allowedIssueRows
      : quickFilter === 'all' || quickFilter === 'unique-pans'
        ? allowedRows
        : activeRows
    return displayRows.filter((row) => {
      if (quickFilter === 'unique-pans') {
        const firstPanRow = allowedRows.find((candidate) => candidate.pan && candidate.pan === row.pan)
        if (firstPanRow?.id !== row.id) return false
      }
      if (quickFilter === 'active' && !isActiveCertificate(row)) return false
      if (quickFilter === 'expiring' && !isExpiringSoon(row)) return false
      if (supplierFilter !== 'all' && row.vendorName !== supplierFilter) return false
      if (vendorCodeFilter !== 'all' && row.vendorCode !== vendorCodeFilter) return false
      if (panFilter !== 'all' && row.pan !== panFilter) return false

      return (
      row.certificateNumber.toLowerCase().includes(needle) ||
      row.pan.toLowerCase().includes(needle) ||
      row.vendorName.toLowerCase().includes(needle) ||
      row.vendorCode.toLowerCase().includes(needle) ||
      row.section.toLowerCase().includes(needle) ||
      (row.issues ?? []).join(' ').toLowerCase().includes(needle)
      )
    })
  }, [allowedRows, allowedIssueRows, search, supplierFilter, vendorCodeFilter, panFilter, quickFilter])

  // Each dropdown lists only values that still match the other two filters,
  // so picking a Supplier narrows Vendor Codes and PANs (and vice versa).
  const filterOptions = useMemo(() => {
    const sourceRows = quickFilter === 'issues' ? allowedIssueRows : allowedRows
    const selected = { vendorName: supplierFilter, vendorCode: vendorCodeFilter, pan: panFilter }
    const distinct = (key) => [...new Set(
      sourceRows
        .filter((row) => Object.entries(selected).every(([field, value]) => field === key || value === 'all' || row[field] === value))
        .map((row) => row[key])
        .filter(Boolean),
    )].sort((a, b) => a.localeCompare(b))
    return { suppliers: distinct('vendorName'), vendorCodes: distinct('vendorCode'), pans: distinct('pan') }
  }, [allowedRows, allowedIssueRows, quickFilter, supplierFilter, vendorCodeFilter, panFilter])

  const hasActiveFilters = Boolean(search) || supplierFilter !== 'all' || vendorCodeFilter !== 'all' || panFilter !== 'all'

  function handleResetFilters() {
    setSearch('')
    setSupplierFilter('all')
    setVendorCodeFilter('all')
    setPanFilter('all')
  }

  const exportColumns = useMemo(() => ([
    { label: 'Supplier', value: (row) => row.vendorName || '—' },
    { label: 'Vendor Code', value: (row) => row.vendorCode || '—' },
    { label: 'PAN', value: (row) => row.pan || '—' },
    { label: 'Certificate Number', value: (row) => row.certificateNumber || '—' },
    { label: 'Company Code', value: (row) => row.companyCode || '—' },
    { label: 'Deductor TAN', value: (row) => row.deductorTan || '—' },
    { label: 'Old Section / New Section', value: (row) => row.section || '—' },
    { label: 'Exemption %', value: (row) => row.approvedRate == null ? '—' : `${row.approvedRate}%` },
    { label: 'Effective Rate', value: formatEffectiveRates },
    { label: 'Threshold', value: (row) => amountDisplay(row.approvedLimit) },
    { label: 'Valid From', value: (row) => formatDate(row.validFrom) },
    { label: 'Valid Till', value: (row) => formatDate(row.validTo) },
    { label: 'Certificate Status', value: (row) => certificateStatus(row.validFrom, row.validTo) },
    { label: 'Validation Status', value: (row) => row.validationStatus || '—' },
    { label: 'Issue Details', value: (row) => (row.issues ?? []).join('; ') || '—' },
  ]), [])

  function handleExport(format) {
    if (!filteredRows.length) {
      toast('No LDC rows to export')
      return
    }
    const suffix = quickFilter === 'issues' ? 'issues' : 'certificates'
    const baseName = `ldc-compliance-${suffix}`
    if (format === 'excel') {
      downloadExcel(`${baseName}.xlsx`, exportColumns, filteredRows, 'LDC Compliance')
      return
    }
    downloadCsv(`${baseName}.csv`, exportColumns, filteredRows)
  }

  const quickFilterLabel = {
    all: 'Uploaded Rows',
    'unique-pans': 'Unique PANs',
    active: 'Active Certificates',
    issues: 'LDC Upload Issues',
    expiring: `Expiring in ${EXPIRING_SOON_DAYS} Days`,
  }[quickFilter]

  const columns = [
    { key: 'pan', header: 'PAN', render: (row) => <span className="font-mono ldc-strong">{row.pan || '—'}</span> },
    { key: 'vendorName', header: 'Supplier', render: (row) => (
      <div className="ldc-strong">{row.vendorName || '—'}</div>
    )},
    { key: 'vendorCode', header: 'Vendor Code', render: (row) => <span className="font-mono ldc-strong">{row.vendorCode || '—'}</span> },
    { key: 'certificateNumber', header: 'Certificate', render: (row) => (
      <div className="ldc-strong">{row.certificateNumber || '—'}</div>
    )},
    { key: 'companyCode', header: 'Company / TAN', render: (row) => (
      <div>
        <div className="font-mono">{row.companyCode || '—'}</div>
        <div className="ldc-muted">{row.deductorTan || 'TAN not supplied'}</div>
      </div>
    )},
    { key: 'section', header: 'Old Section / New Section', render: (row) => <span className="font-mono">{row.section || '—'}</span> },
    { key: 'approvedRate', header: 'Exemption %', render: (row) => <span className="font-mono">{row.approvedRate == null ? '—' : `${row.approvedRate}%`}</span> },
    { key: 'effectiveRate', header: 'Effective Rate', sortValue: (row) => effectiveRates(row)[0]?.effective ?? -1, render: (row) => {
      const rates = effectiveRates(row)
      if (!rates.length) return <span className="ldc-muted">—</span>
      // Two-rate sections that differ get one line each: tech, then prof.
      const lines = new Set(rates.map((item) => item.effective)).size === 1
        ? [formatEffectiveRates(row)]
        : rates.map((item) => `${item.effective}% (${item.label})`)
      return (
        <div className="font-mono" title={effectiveRateExplanation(row)}>
          {lines.map((line) => <div key={line} style={{ whiteSpace: 'nowrap' }}>{line}</div>)}
        </div>
      )
    }},
    { key: 'approvedLimit', header: 'Threshold', render: (row) => <span className="font-mono">{amountDisplay(row.approvedLimit)}</span> },
    { key: 'validTo', header: 'Valid Till', render: (row) => (
      <div>
        <div className="font-mono">{formatDate(row.validTo)}</div>
        <div className="ldc-muted">{dateStatus(row)} · from {formatDate(row.validFrom)}</div>
      </div>
    )},
    { key: 'validationStatus', header: 'Status', sortValue: (row) => row.validationStatus, render: (row) => (
      <StatusBadge label={row.validationStatus} tone={row.issues.length ? 'danger' : 'success'} />
    )},
  ]

  const issueColumns = columns

  return (
    <div>
      <div className="page-header">
        <div>
          <div className="breadcrumb">
            <span>Home</span><span className="breadcrumb-sep">›</span>
            <span className="breadcrumb-current">LDC Compliance</span>
          </div>
          <h1 className="page-title">LDC Compliance</h1>
        </div>
        {/* Excel upload is admin-only; accountants pull LDC master from Settings → SAP Data API. */}
        {isAdmin && (
          <>
            <button className="btn btn-primary" type="button" disabled={isUploading} onClick={() => inputRef.current?.click()}>
              <Upload size={14} />{isUploading ? 'Uploading…' : 'Upload LDC File'}
            </button>
            <input
              ref={inputRef}
              type="file"
              accept=".csv,.xlsx,.xls,.xlsm"
              className="ldc-file-input"
              onChange={(e) => handleFile(e.target.files?.[0])}
            />
          </>
        )}
      </div>

      <div className="ldc-upload-panel">
        <div className="ldc-upload-icon"><FileSpreadsheet size={22} /></div>
        <div className="ldc-upload-copy">
          <div className="ldc-upload-title">{fileName || (isAdmin ? 'Upload LDC certificate master' : 'LDC certificate master')}</div>
          <div className="ldc-upload-sub">
            {uploadResult
              ? uploadSummary({ ...uploadResult, issueRows: visibleStats.issues }, rows.length)
              : isAdmin
                ? `Required columns: ${REQUIRED_COLUMNS.join(', ')}`
                : 'Certificates of your company codes. Pull new ones from Settings → SAP Data API → Exemption / LDC master.'}
          </div>
        </div>
      </div>

      <div className="ldc-summary-grid">
        <button type="button" className={`kpi-card ldc-kpi-button ${quickFilter === 'all' ? 'is-active' : ''}`} onClick={() => setQuickFilter('all')}>
          <div className="kpi-icon-row"><span className="kpi-label">Uploaded Rows</span><div className="kpi-icon-box info"><FileSpreadsheet size={14} /></div></div>
          <span className="kpi-value">{kpiValue(visibleStats.total)}</span>
          <span className="ldc-muted">Rows from latest LDC CSV</span>
        </button>
        <button type="button" className={`kpi-card ldc-kpi-button ${quickFilter === 'unique-pans' ? 'is-active' : ''}`} onClick={() => setQuickFilter('unique-pans')}>
          <div className="kpi-icon-row"><span className="kpi-label">Unique PANs</span><div className="kpi-icon-box warning"><IdCard size={14} /></div></div>
          <span className="kpi-value">{kpiValue(visibleStats.uniquePans)}</span>
          <span className="ldc-muted">Distinct vendor PANs</span>
        </button>
        <button type="button" className={`kpi-card ldc-kpi-button ${quickFilter === 'active' ? 'is-active' : ''}`} onClick={() => setQuickFilter('active')}>
          <div className="kpi-icon-row"><span className="kpi-label">Active Certificates</span><div className="kpi-icon-box success"><ShieldCheck size={14} /></div></div>
          <span className="kpi-value">{kpiValue(visibleStats.active)}</span>
          <span className="ldc-muted">Currently valid certificates</span>
        </button>
        <button type="button" className={`kpi-card ldc-kpi-button ${quickFilter === 'issues' ? 'is-active' : ''}`} onClick={() => setQuickFilter('issues')}>
          <div className="kpi-icon-row"><span className="kpi-label">LDC Upload Issues</span><div className="kpi-icon-box danger"><AlertTriangle size={14} /></div></div>
          <span className="kpi-value">{kpiValue(visibleStats.issues)}</span>
          <span className="ldc-muted">Rows needing review</span>
        </button>
        <button type="button" className={`kpi-card ldc-kpi-button ${quickFilter === 'expiring' ? 'is-active' : ''}`} onClick={() => setQuickFilter('expiring')}>
          <div className="kpi-icon-row"><span className="kpi-label">Expiring in 30 Days</span><div className="kpi-icon-box danger"><AlertTriangle size={14} /></div></div>
          <span className="kpi-value">{kpiValue(visibleStats.expiringSoon)}</span>
          <span className="ldc-muted">Active certificates near expiry</span>
        </button>
      </div>

      <div className="ldc-master-grid">
        <div className="table-card">
          <div className="table-card-header">
            <div>
              <div className="table-card-title">{quickFilter === 'issues' ? 'LDC Upload Issues' : 'LDC Certificate Validation'}</div>
              <div className="ldc-muted">
                {isCertificateDataPending && quickFilter !== 'issues'
                  ? `${quickFilterLabel} · loading saved certificates...`
                  : `${quickFilterLabel} · ${filteredRows.length} rows shown`}
              </div>
            </div>
            <div className="ldc-toolbar">
              <div className="ldc-search-wrapper">
                <Search size={14} />
                <SearchInput
                  value={search}
                  onChange={setSearch}
                  placeholder="Search LDC, PAN, vendor..."
                />
              </div>
              <select className="filter-select ldc-filter-select" value={supplierFilter} onChange={(e) => setSupplierFilter(e.target.value)}>
                <option value="all">All Suppliers</option>
                {filterOptions.suppliers.map((value) => <option key={value} value={value}>{value}</option>)}
              </select>
              <select className="filter-select ldc-filter-select" value={vendorCodeFilter} onChange={(e) => setVendorCodeFilter(e.target.value)}>
                <option value="all">All Vendor Codes</option>
                {filterOptions.vendorCodes.map((value) => <option key={value} value={value}>{value}</option>)}
              </select>
              <select className="filter-select ldc-filter-select" value={panFilter} onChange={(e) => setPanFilter(e.target.value)}>
                <option value="all">All PANs</option>
                {filterOptions.pans.map((value) => <option key={value} value={value}>{value}</option>)}
              </select>
              {hasActiveFilters && (
                <button className="filter-reset-btn" type="button" onClick={handleResetFilters}>
                  <RotateCcw size={12} />Reset
                </button>
              )}
              <div className="ldc-toolbar-exports">
                <button className="btn btn-outline btn-sm" type="button" onClick={() => handleExport('csv')}>
                  <Download size={13} />CSV
                </button>
                <button className="btn btn-outline btn-sm" type="button" onClick={() => handleExport('excel')}>
                  <FileSpreadsheet size={13} />Excel
                </button>
              </div>
            </div>
          </div>
          <DataTable
            columns={quickFilter === 'issues' ? issueColumns : columns}
            data={filteredRows}
            pageSize={200}
            stateKey="ldc-certificate-validation"
            emptyState={
              isCertificateDataPending && quickFilter !== 'issues'
                ? <div className="data-table-empty">Loading saved LDC certificates...</div>
                : null
            }
          />
        </div>

      </div>
    </div>
  )
}
