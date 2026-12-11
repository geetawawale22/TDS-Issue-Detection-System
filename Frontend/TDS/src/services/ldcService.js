import api from './api'

export async function fetchLdcCertificates() {
  const response = await api.get('/ldc/certificates')
  return response.data
}

/** LDC limit used per certificate over every saved ledger line, for when the analysed rows are not in the browser. */
export async function fetchLdcUtilization({ companyCode = '' } = {}) {
  const response = await api.get('/ldc/utilization', { params: { company_code: companyCode } })
  return response.data
}
