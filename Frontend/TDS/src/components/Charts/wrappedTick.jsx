// Axis labels that wrap onto several lines instead of running into each other.
// Recharts draws each tick as one SVG <text> line, so long labels overlap;
// these split the label into lines that fit the space each tick has.
//
// onClick(value, index) makes the label clickable like its bar.
// Use as a function so the extra settings win over Recharts' own props:
//   <XAxis tick={(props) => <WrappedXTick {...props} maxLines={3} />} interval={0} height={44} />
//   <YAxis type="category" tick={(props) => <WrappedYTick {...props} />} width={130} />

const AVG_CHAR_WIDTH = { sans: 0.56, mono: 0.62 } // of the font size
const MONO_FONT = 'JetBrains Mono'

function maxCharsFor(space, fontSize, mono) {
  return Math.max(3, Math.floor(space / (fontSize * (mono ? AVG_CHAR_WIDTH.mono : AVG_CHAR_WIDTH.sans))))
}

// Greedy word wrap. A separator (· or —) stays with the word before it, a word
// longer than a line is cut into pieces, and past maxLines the last line ends in "…".
export function wrapLabel(text, maxChars, maxLines) {
  const words = String(text ?? '')
    .trim()
    .replace(/\s+([·—])/g, ' $1')
    .split(/ +/)
    .filter(Boolean)
    // No room for "word ·" on a line: drop the separator, the line break shows it.
    .map((word) => (word.length > maxChars && word.includes(' ') ? word.split(' ')[0] : word))
    .flatMap((word) => (word.length <= maxChars ? [word] : word.match(new RegExp(`.{1,${maxChars}}`, 'g'))))
  const lines = []
  for (const word of words) {
    const last = lines[lines.length - 1]
    if (last && `${last} ${word}`.length <= maxChars) lines[lines.length - 1] = `${last} ${word}`
    else lines.push(word)
  }
  if (lines.length <= maxLines) return lines
  const kept = lines.slice(0, maxLines)
  kept[maxLines - 1] = `${kept[maxLines - 1].slice(0, Math.max(1, maxChars - 1))}…`
  return kept
}

function tickLabel(payload, formatter) {
  const value = payload?.value
  return formatter ? formatter(value) : value
}

// Category labels under the bars (vertical bars).
export function WrappedXTick({
  x, y, payload, index, width, visibleTicksCount,
  fontSize = 10, maxLines = 3, color = '#64748B', mono = false, labelFormatter, onClick,
}) {
  const label = tickLabel(payload, labelFormatter)
  const band = visibleTicksCount ? width / visibleTicksCount : 60
  const lines = wrapLabel(label, maxCharsFor(band - 4, fontSize, mono), maxLines)
  const lineHeight = fontSize + 2
  return (
    <g
      transform={`translate(${x},${y})`}
      style={onClick ? { cursor: 'pointer' } : undefined}
      onClick={onClick ? () => onClick(payload?.value, index) : undefined}
    >
      <title>{String(label ?? '')}</title>
      <text textAnchor="middle" fontSize={fontSize} fill={color} fontFamily={mono ? MONO_FONT : undefined}>
        {lines.map((line, index) => (
          <tspan key={index} x={0} dy={lineHeight}>{line}</tspan>
        ))}
      </text>
    </g>
  )
}

// Category labels beside the bars (horizontal bars), centred on each bar.
export function WrappedYTick({
  x, y, payload, index, width, height, visibleTicksCount,
  fontSize = 10.5, maxLines = 2, color = '#64748B', mono = false, labelFormatter, onClick,
}) {
  const label = tickLabel(payload, labelFormatter)
  const lineHeight = fontSize + 2
  const band = visibleTicksCount ? height / visibleTicksCount : lineHeight * maxLines
  const fitLines = Math.max(1, Math.min(maxLines, Math.floor(band / lineHeight)))
  const lines = wrapLabel(label, maxCharsFor((width || 90) - 10, fontSize, mono), fitLines)
  const firstDy = -((lines.length - 1) * lineHeight) / 2 + fontSize * 0.35
  return (
    <g
      transform={`translate(${x},${y})`}
      style={onClick ? { cursor: 'pointer' } : undefined}
      onClick={onClick ? () => onClick(payload?.value, index) : undefined}
    >
      <title>{String(label ?? '')}</title>
      <text textAnchor="end" fontSize={fontSize} fill={color} fontFamily={mono ? MONO_FONT : undefined}>
        {lines.map((line, index) => (
          <tspan key={index} x={-4} dy={index === 0 ? firstDy : lineHeight}>{line}</tspan>
        ))}
      </text>
    </g>
  )
}
