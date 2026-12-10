import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useSelector } from 'react-redux'
import { selectTopVendors } from '@/redux/slices/issuesSlice'
import { WrappedYTick } from './wrappedTick'
import './Charts.css'

// Same red theme as Issues by Type: the more issues, the darker the bar.
const BAR_DARK = [224, 19, 48]
const BAR_LIGHT = [255, 214, 219]

function barColor(ratio) {
  const [r, g, b] = BAR_DARK.map((c, i) => Math.round(c + (BAR_LIGHT[i] - c) * (1 - ratio)))
  return `rgb(${r}, ${g}, ${b})`
}

export default function TopVendorsChart({ onBarClick, height = 200 }) {
  const data = useSelector(selectTopVendors)
  const max = Math.max(...data.map((d) => d.issues), 1)

  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout="vertical" margin={{ top: 2, right: 12, left: 4, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#E5E7EB" />
        <XAxis type="number" tick={{ fontSize: 11, fill: '#64748B' }} axisLine={false} tickLine={false} allowDecimals={false} />
        {/* Full vendor name, wrapped onto two lines; clicking it opens that vendor's issues like its bar. */}
        <YAxis
          type="category"
          dataKey="vendor"
          interval={0}
          width={130}
          axisLine={false}
          tickLine={false}
          tick={(props) => (
            <WrappedYTick {...props} onClick={onBarClick ? (vendor) => onBarClick({ vendor }) : undefined} />
          )}
        />
        <Tooltip contentStyle={{ borderRadius: 8, border: '1px solid #E5E7EB', fontSize: 12, padding: '6px 10px' }} cursor={{ fill: '#F8FAFC' }} />
        <Bar
          dataKey="issues"
          radius={[0, 4, 4, 0]}
          maxBarSize={18}
          name="Issues"
          cursor={onBarClick ? 'pointer' : 'default'}
          onClick={(row) => onBarClick?.(row)}
        >
          {data.map((row) => (
            <Cell key={row.vendor} fill={barColor(Math.max(row.issues / max, 0.35))} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}
