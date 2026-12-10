import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useSelector } from 'react-redux'
import { selectIssuesByType } from '@/redux/slices/issuesSlice'
import { WrappedXTick, WrappedYTick } from './wrappedTick'
import './Charts.css'

const BAR_DARK = [224, 19, 48]
const BAR_LIGHT = [255, 214, 219]

function barColor(ratio) {
  const [r, g, b] = BAR_DARK.map((c, i) => Math.round(c + (BAR_LIGHT[i] - c) * (1 - ratio)))
  return `rgb(${r}, ${g}, ${b})`
}

// Short x-axis labels: one distinct label per issue type (the full name shows
// in the tooltip). Keys use " — "; " - " variants are normalised before lookup.
const ISSUE_TYPE_LABELS = {
  'TDS Not Deducted as per LDC': 'Not Ded · LDC',
  'TDS Deducted as per LDC — Mismatch': 'Not Ded · LDC',
  'TDS Deducted as per LDC': 'Ded · LDC',
  'TDS Not Deducted — Advance Payment': 'Not Ded · Adv',
  'TDS Not Deducted — Amount Zero': 'Not Ded · Zero',
  'TDS Not Deducted — Provision Entry': 'Not Ded · Prov',
  'TDS Not Deducted — Threshold Crossed': 'Not Ded · Thr',
  'Short TDS Deducted — Amount Mismatch': 'Short TDS',
  'Short TDS Deducted — Advance Adjusted Invoice': 'Short · Adv',
  'Short TDS Deducted — Non-Filer (206AB)': 'Short · 206AB',
  'TDS Short Deducted — Threshold Crossed': 'Short · Thr',
  'Excess TDS Deducted — Amount Mismatch': 'Excess TDS',
  'Excess TDS Deducted — Advance Adjusted Invoice': 'Excess · Adv',
  'Excess TDS Deducted — Exceeds Invoice Amount': 'Excess · Inv',
  'Short/Excess TDS Deducted': 'Short/Excess',
  'Short/Excess TDS Deducted — Amount Mismatch': 'Short/Excess',
  'Correction Entry — TDS Mismatch': 'Correction',
  'Wrong TDS Rate': 'Wrong Rate',
  'Wrong Section Applied': 'Wrong Sec',
  'Wrong Section Applied — Non-Resident': 'Wrong Sec · NR',
  'Wrong Section Applied — Resident': 'Wrong Sec · Res',
  'TDS Section Missing': 'No Section',
  'Possible Missed TDS Deduction': 'Missed TDS',
  'PAN Missing/Invalid — TDS Not Deducted': 'PAN · Not Ded',
  'PAN Missing/Invalid — Short TDS Deducted': 'PAN · Short',
  'PAN Missing/Invalid — Correctly Handled': 'PAN · OK',
  'TDS Not Applicable': 'Not Applic.',
  'TDS Not Applicable — Violation': 'Exempt Viol.',
  'TDS Not Applicable — Violation (Form 15G/15H)': '15G/H Viol.',
  'TDS Not Applicable — Violation (Transporter Exemption)': 'Transp. Viol.',
  'LDC Not Yet Valid': 'LDC Not Valid',
  'LDC Expired': 'LDC Expired',
  'LDC Out of Date': 'LDC Date',
}

function shortIssueType(type) {
  const name = String(type || 'Other').replace(/\s+[—-]\s+/g, ' — ')
  return ISSUE_TYPE_LABELS[name] || name.replace(/ — /g, ' · ').slice(0, 14)
}

export default function IssuesByTypeChart({ onBarClick, height = 200, expanded = false }) {
  const rawData = useSelector(selectIssuesByType)
  const data = rawData.map((row) => ({
    ...row,
    shortType: shortIssueType(row.type),
  }))
  const max = Math.max(...data.map((d) => d.count), 1)

  // Expanded view: one row per issue type with its full name and count, so
  // every type is readable and visible even when its count is tiny next to
  // the largest one. The modal body scrolls when there are many types.
  if (expanded) {
    return (
      <ResponsiveContainer width="100%" height={Math.max(height, data.length * 34 + 30)}>
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 56, left: 8, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#E5E7EB" />
          <XAxis type="number" tick={{ fontSize: 11, fill: '#64748B' }} axisLine={false} tickLine={false} allowDecimals={false} />
          <YAxis
            type="category"
            dataKey="type"
            width={300}
            interval={0}
            tick={(props) => (
              <WrappedYTick {...props} fontSize={12} color="#334155" onClick={onBarClick ? (_, index) => onBarClick(data[index]) : undefined} />
            )}
            axisLine={{ stroke: '#E5E7EB' }}
            tickLine={false}
          />
          <Tooltip
            contentStyle={{ borderRadius: 8, border: '1px solid #E5E7EB', fontSize: 12, padding: '6px 10px' }}
            cursor={{ fill: '#F8FAFC' }}
          />
          <Bar
            dataKey="count"
            radius={[0, 4, 4, 0]}
            maxBarSize={22}
            minPointSize={3}
            cursor={onBarClick ? 'pointer' : 'default'}
            onClick={(row) => onBarClick?.(row)}
            label={{ position: 'right', fontSize: 11, fill: '#334155', formatter: (v) => Number(v).toLocaleString('en-IN') }}
          >
            {data.map((row) => (
              <Cell key={row.type} fill={barColor(Math.max(row.count / max, 0.4))} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    )
  }

  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 2, right: 8, left: -20, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#E5E7EB" />
        <XAxis
          dataKey="shortType"
          tick={(props) => (
            <WrappedXTick {...props} maxLines={3} onClick={onBarClick ? (_, index) => onBarClick(data[index]) : undefined} />
          )}
          axisLine={{ stroke: '#E5E7EB' }}
          tickLine={false}
          interval={0}
          height={46}
        />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} axisLine={false} tickLine={false} allowDecimals={false} />
        <Tooltip
          contentStyle={{ borderRadius: 8, border: '1px solid #E5E7EB', fontSize: 12, padding: '6px 10px' }}
          cursor={{ fill: '#F8FAFC' }}
          labelFormatter={(_, payload) => payload?.[0]?.payload?.type || ''}
        />
        <Bar
          dataKey="count"
          radius={[4, 4, 0, 0]}
          maxBarSize={26}
          cursor={onBarClick ? 'pointer' : 'default'}
          onClick={(row) => onBarClick?.(row)}
        >
          {data.map((row) => (
            <Cell key={row.type} fill={barColor(row.count / max)} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}
