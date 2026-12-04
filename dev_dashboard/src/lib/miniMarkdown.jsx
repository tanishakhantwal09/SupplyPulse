import React from 'react';

// Minimal markdown for the agents' LLM texts: headings (**HEADING** or # Heading), bullet and numbered lists,
// **bold** and *italic*. It builds React elements only (no HTML injection) and leaves every number as written.
function inline(text, keyBase) {
  const parts = [];
  const re = /(\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g;
  let last = 0;
  let m;
  let i = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    const tok = m[0];
    parts.push(tok.startsWith('**')
      ? <strong key={`${keyBase}-${i++}`} className="text-neutral-100">{tok.slice(2, -2)}</strong>
      : <em key={`${keyBase}-${i++}`}>{tok.slice(1, -1)}</em>);
    last = m.index + tok.length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

export function Markdown({ text, className = '' }) {
  if (!text) return null;
  const blocks = [];
  let list = null;              // { type: 'ul' | 'ol', items: [] }
  const flush = () => { if (list) { blocks.push(list); list = null; } };
  for (const raw of String(text).split(/\r?\n/)) {
    const line = raw.trimEnd();
    if (!line.trim()) { flush(); continue; }
    const heading = line.match(/^\s*#{1,6}\s+(.+)$/) || line.match(/^\s*\*\*([^*]+)\*\*:?\s*$/);
    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    const ordered = line.match(/^\s*(\d+)[.)]\s+(.*)$/);
    if (heading) { flush(); blocks.push({ type: 'h', text: heading[1].replace(/\*\*/g, '').replace(/:$/, '') }); }
    else if (bullet) { if (!list || list.type !== 'ul') { flush(); list = { type: 'ul', items: [] }; } list.items.push(bullet[1]); }
    else if (ordered) { if (!list || list.type !== 'ol') { flush(); list = { type: 'ol', items: [] }; } list.items.push(ordered[2]); }
    else { flush(); blocks.push({ type: 'p', text: line.trim() }); }
  }
  flush();
  return (
    <div className={`space-y-2 text-[12px] leading-relaxed text-neutral-300 ${className}`}>
      {blocks.map((b, i) => {
        if (b.type === 'h') return <h4 key={i} className="pt-1 text-[11px] font-bold tracking-wider uppercase text-white">{inline(b.text, i)}</h4>;
        if (b.type === 'p') return <p key={i}>{inline(b.text, i)}</p>;
        const Tag = b.type === 'ul' ? 'ul' : 'ol';
        return <Tag key={i} className={`pl-5 space-y-1 ${b.type === 'ul' ? 'list-disc' : 'list-decimal'}`}>
          {b.items.map((it, j) => <li key={j}>{inline(it, `${i}-${j}`)}</li>)}</Tag>;
      })}
    </div>
  );
}
