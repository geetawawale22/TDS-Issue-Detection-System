import correctionsService from '@/services/correctionsService'
import { setCorrectionGroups } from '@/redux/slices/issuesSlice'

/** Load the correction register from the backend into the store. */
export async function loadCorrectionRegister(dispatch, { background = true } = {}) {
  const data = await correctionsService.list({ background })
  dispatch(setCorrectionGroups(data.items || []))
  return data
}
