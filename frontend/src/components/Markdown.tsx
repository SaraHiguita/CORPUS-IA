import { Fragment, type ReactNode } from 'react'

/**
 * Minimal Markdown for assistant answers: headings, lists, tables, code blocks, bold, italics,
 * inline code and citation markers [n]. It builds React elements only — no HTML strings,
 * no dangerouslySetInnerHTML, no links — so model output can never inject markup or script.
 */

function inline(text: string, onCite?: (n: number) => void): ReactNode[] {
  const out: ReactNode[] = []
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|\[\d+\])/g
  let last = 0
  let m: RegExpExecArray | null
  let k = 0
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const tok = m[0]
    if (tok.startsWith('**')) out.push(<strong key={k++} className="font-semibold">{tok.slice(2, -2)}</strong>)
    else if (tok.startsWith('`')) out.push(<code key={k++} className="rounded bg-soft px-1 py-0.5 font-mono text-[0.9em]">{tok.slice(1, -1)}</code>)
    else if (tok.startsWith('[')) {
      const n = Number(tok.slice(1, -1))
      out.push(
        <button key={k++} type="button" onClick={() => onCite?.(n)} aria-label={`Ver fuente ${n}`}
          className="mx-0.5 inline-grid h-[18px] min-w-[18px] place-items-center rounded-full bg-coral-soft px-1 align-[2px] text-[11px] font-semibold text-coral-ink hover:brightness-95">
          {n}
        </button>,
      )
    } else out.push(<em key={k++}>{tok.slice(1, -1)}</em>)
    last = m.index + tok.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

const TABLE_ROW = /^\s*\|.*\|\s*$/
const TABLE_SEP = /^\s*\|(\s*:?-{3,}:?\s*\|)+\s*$/

function cells(row: string): string[] {
  return row.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim())
}

function isTableStart(lines: string[], i: number): boolean {
  return TABLE_ROW.test(lines[i]) && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1])
}

export default function Markdown({ text, onCite }: { text: string; onCite?: (n: number) => void }) {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  let i = 0
  let key = 0
  while (i < lines.length) {
    const line = lines[i]
    if (line.startsWith('```')) {
      const code: string[] = []
      i++
      while (i < lines.length && !lines[i].startsWith('```')) code.push(lines[i++])
      i++
      blocks.push(<pre key={key++} className="overflow-x-auto rounded-xl bg-soft p-3 font-mono text-[13px] leading-relaxed">{code.join('\n')}</pre>)
      continue
    }
    if (isTableStart(lines, i)) {
      const head = cells(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && TABLE_ROW.test(lines[i])) rows.push(cells(lines[i++]))
      blocks.push(
        <div key={key++} className="overflow-x-auto rounded-xl border border-line">
          <table className="w-full border-collapse text-left text-[13.5px]">
            <thead className="bg-soft">
              <tr>{head.map((c, j) => <th key={j} scope="col" className="px-3 py-2 font-semibold">{inline(c, onCite)}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r, j) => (
                <tr key={j} className="border-t border-line">
                  {head.map((_, k2) => <td key={k2} className="num px-3 py-2 align-top">{inline(r[k2] ?? '', onCite)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      )
      continue
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(line)
    if (h) {
      blocks.push(<p key={key++} className="mt-1 font-display text-[16px] font-semibold">{inline(h[2], onCite)}</p>)
      i++
      continue
    }
    if (/^\s*([-*•]|\d+[.)])\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]/.test(line)
      const items: string[] = []
      while (i < lines.length && /^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*([-*•]|\d+[.)])\s+/, ''))
        i++
      }
      const List = ordered ? 'ol' : 'ul'
      blocks.push(
        <List key={key++} className={`${ordered ? 'list-decimal' : 'list-disc'} space-y-1 pl-5`}>
          {items.map((it, j) => <li key={j}>{inline(it, onCite)}</li>)}
        </List>,
      )
      continue
    }
    if (!line.trim()) {
      i++
      continue
    }
    const para: string[] = []
    while (i < lines.length && lines[i].trim() && !lines[i].startsWith('```') && !/^(#{1,4})\s/.test(lines[i]) && !isTableStart(lines, i)
      && !/^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) para.push(lines[i++])
    blocks.push(
      <p key={key++}>
        {para.map((p, j) => <Fragment key={j}>{j > 0 && <br />}{inline(p, onCite)}</Fragment>)}
      </p>,
    )
  }
  return <div className="flex flex-col gap-2.5 leading-relaxed">{blocks}</div>
}
