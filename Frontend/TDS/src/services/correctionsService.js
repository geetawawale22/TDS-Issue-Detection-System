import api from './api'

/** Manual correction register (Match SAP Rows), saved in the backend. */
const correctionsService = {
  /** Every correction group the user may see, newest first. */
  async list({ background = false } = {}) {
    const { data } = await api.get('/corrections', { skipGlobalLoader: background })
    return data
  },

  /** Save matched SAP rows for one issue; the issue is resolved in the issue history too. */
  async create({ issue, method, remarks, entries }) {
    const { data } = await api.post('/corrections', { issue, method, remarks, entries })
    return data
  },

  /** The rules raised this issue wrongly: resolve it as Not an Issue (takes effect at once). */
  async markNotAnIssue({ issue, reason }) {
    const { data } = await api.post('/corrections/not-an-issue', { issue, reason })
    return data
  },

  async undo(groupId, note) {
    const { data } = await api.post(`/corrections/${groupId}/undo`, { note })
    return data
  },

  async approve(groupId, note) {
    const { data } = await api.post(`/corrections/${groupId}/approve`, { note })
    return data
  },

  async reject(groupId, note) {
    const { data } = await api.post(`/corrections/${groupId}/reject`, { note })
    return data
  },
}

export default correctionsService
