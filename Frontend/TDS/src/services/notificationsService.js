import api from './api'

// The bell polls in the background: no page spinner, and always fresh (never the 5-minute GET cache).
const BACKGROUND = { skipGlobalLoader: true, cache: false }

const notificationsService = {
  async list(limit = 30) {
    const { data } = await api.get('/notifications', { ...BACKGROUND, params: { limit } })
    return data
  },

  async unreadCount() {
    const { data } = await api.get('/notifications/unread-count', BACKGROUND)
    return data.unreadCount
  },

  async markRead(id) {
    const { data } = await api.post(`/notifications/${id}/read`, null, BACKGROUND)
    return data.unreadCount
  },

  async markAllRead() {
    const { data } = await api.post('/notifications/read-all', null, BACKGROUND)
    return data.unreadCount
  },
}

export default notificationsService
