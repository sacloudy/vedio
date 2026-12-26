/** Cover text is plain text. A single author-supplied newline marks a phrase boundary. */
export const coverFont = '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif'
let context: CanvasRenderingContext2D | null | undefined

function width(text: string, weight: number) {
  if (context === undefined && typeof CanvasRenderingContext2D !== 'undefined')
    context = document.createElement('canvas').getContext('2d')
  if (context) {
    context.font = weight + ' 100px ' + coverFont
    return context.measureText(text).width / 100
  }
  return Array.from(text).reduce((w, c) => w + (c.charCodeAt(0) < 128 ? 0.56 : 1), 0)
}

export function fitText(text: string, space: number, maximum: number, weight: number) {
  return Math.min(maximum, Math.floor(space / Math.max(1, width(text, weight))))
}

export function joinHeadline(title: string) {
  const parts = title.split(/[\r\n]+/).map(s => s.trim()).filter(Boolean)
  let out = ''
  for (const part of parts) {
    if (!out) out = part
    else out += /[，,。？！?!：:；;、]$/.test(out) ? part : ' ' + part
  }
  return out
}

export function coverLines(title: string, limit = 8) {
  const parts = title.split(/[\r\n]+/).map(s => s.trim()).filter(Boolean)
  if (parts.length === 2 && parts.every(s => width(s, 750) <= limit + 2)) return parts
  const text = parts.join(' ') || '未命名视频'
  if (width(text, 750) <= limit) return [text]
  const chars = Array.from(text)
  if (chars.length > 80) return coverLines(chars.slice(0, 40).join('') + '…', limit)
  let best = Infinity, lines = [text]
  for (let i = 1; i < chars.length; i++) {
    const a = chars.slice(0, i).join('').trim(), b = chars.slice(i).join('').trim()
    if (!a || !b) continue
    const left = width(a, 750), right = width(b, 750)
    const insideWord = /[a-z0-9]/i.test(chars[i - 1]) && /[a-z0-9]/i.test(chars[i])
    const badBreak = /^[、，,。？！?!：:·）》」]/.test(b) || /[（《「]$/.test(a)
    const score = Math.abs(left - right) + (insideWord ? 7 : 0) + (badBreak ? 8 : 0)
      - (/[，,。？！?!]/.test(chars[i - 1]) ? 3 : /\s/.test(chars[i - 1]) ? 1.5 : 0)
    if (score < best) {
      lines = [a, b]
      best = score
    }
  }
  return lines
}

export function fitCaption(text: string, space: number, maximum: number, minimum: number, weight: number) {
  const size = fitText(text, space, maximum, weight)
  if (size >= minimum) return { text, size }
  const chars = Array.from(text)
  let lo = 0, hi = chars.length
  while (lo < hi) {
    const n = Math.ceil((lo + hi) / 2)
    if (width(chars.slice(0, n).join('') + '…', weight) * minimum <= space) lo = n
    else hi = n - 1
  }
  return { text: chars.slice(0, lo).join('').trimEnd() + '…', size: minimum }
}
