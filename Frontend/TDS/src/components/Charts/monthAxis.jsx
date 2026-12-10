// Month-wise charts read better with month names ("Jan 2026") than mm-yyyy,
// so they label months from the "yyyy-mm" key with these helpers.
const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

export const monthName = (monthKey) => MONTH_NAMES[Number(String(monthKey).slice(5, 7)) - 1] || ''

// "2026-01" -> "Jan 2026"
export const chartMonthLabel = (monthKey) => {
  const key = String(monthKey || '')
  return monthName(key) ? `${monthName(key)} ${key.slice(0, 4)}` : key
}

// Axis label: month name, with its year in small text underneath.
// Use with <XAxis dataKey="monthKey" tick={<MonthTick />} height={34} interval={0} />.
export function MonthTick({ x, y, payload }) {
  const key = String(payload?.value || '')
  return (
    <g transform={`translate(${x},${y})`}>
      <text dy={12} textAnchor="middle" fontSize={11} fill="#64748B">{monthName(key)}</text>
      <text dy={25} textAnchor="middle" fontSize={9.5} fill="#94A3B8">{key.slice(0, 4)}</text>
    </g>
  )
}
