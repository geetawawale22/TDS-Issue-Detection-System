import api from './api'

export async function fetchLdcCertificates() {
  const response = await api.get('/ldc/certificates')
  return response.data
}
