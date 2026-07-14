'use strict'

/**
 * Lightweight, fail-closed Markdown → HTML for agent chat bubbles.
 * Only emits a small allowlist of tags; no raw HTML pass-through.
 */

function escapeHtml(value) {
  return String(value || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function escapeAttribute(value) {
  return escapeHtml(value).replace(/`/g, '&#96;')
}

function isSafeHttpUrl(value) {
  try {
    const parsed = new URL(String(value || '').trim())
    return parsed.protocol === 'http:' || parsed.protocol === 'https:'
  } catch {
    return false
  }
}

function renderInline(text) {
  let source = String(text || '')
  const slots = []

  const pushSlot = (html) => {
    const token = `\u0000MD${slots.length}\u0000`
    slots.push(html)
    return token
  }

  // Inline code first so emphasis does not rewrite code bodies.
  source = source.replace(/`([^`\n]+)`/g, (_, code) => pushSlot(`<code>${escapeHtml(code)}</code>`))

  // Links: [label](https://...)
  source = source.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, href) => {
    if (!isSafeHttpUrl(href)) return escapeHtml(`[${label}](${href})`)
    return pushSlot(
      `<a href="${escapeAttribute(href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`,
    )
  })

  // Bold then italic.
  source = source.replace(/\*\*([^*\n]+)\*\*/g, (_, body) => pushSlot(`<strong>${escapeHtml(body)}</strong>`))
  source = source.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, (_, prefix, body) => `${prefix}${pushSlot(`<em>${escapeHtml(body)}</em>`)}`)
  source = source.replace(/(^|[^_])_([^_\n]+)_(?!_)/g, (_, prefix, body) => `${prefix}${pushSlot(`<em>${escapeHtml(body)}</em>`)}`)

  // Escape remaining plain text, then restore slots.
  let escaped = escapeHtml(source)
  escaped = escaped.replace(/\u0000MD(\d+)\u0000/g, (_, index) => slots[Number(index)] || '')
  return escaped
}

function flushParagraph(lines, html) {
  if (!lines.length) return
  html.push(`<p>${lines.map(renderInline).join('<br>')}</p>`)
  lines.length = 0
}

function flushList(items, ordered, html) {
  if (!items.length) return
  const tag = ordered ? 'ol' : 'ul'
  html.push(`<${tag}>${items.map(item => `<li>${renderInline(item)}</li>`).join('')}</${tag}>`)
  items.length = 0
}

/**
 * @param {string} markdown
 * @returns {string} safe HTML string
 */
export function renderAgentMessageMarkdown(markdown) {
  const text = String(markdown || '').replace(/\r\n/g, '\n').trim()
  if (!text) return ''

  const html = []
  const paragraph = []
  const listItems = []
  let listOrdered = false
  let inCodeBlock = false
  let codeLang = ''
  let codeLines = []

  const lines = text.split('\n')
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i]
    const fence = line.match(/^```([\w-]*)\s*$/)
    if (fence) {
      if (inCodeBlock) {
        html.push(
          `<pre class="agent-md-code"><code${codeLang ? ` data-lang="${escapeAttribute(codeLang)}"` : ''}>${escapeHtml(codeLines.join('\n'))}</code></pre>`,
        )
        codeLines = []
        codeLang = ''
        inCodeBlock = false
      } else {
        flushParagraph(paragraph, html)
        flushList(listItems, listOrdered, html)
        inCodeBlock = true
        codeLang = fence[1] || ''
      }
      continue
    }

    if (inCodeBlock) {
      codeLines.push(line)
      continue
    }

    if (/^\s*$/.test(line)) {
      flushParagraph(paragraph, html)
      flushList(listItems, listOrdered, html)
      continue
    }

    const heading = line.match(/^(#{1,3})\s+(.+)$/)
    if (heading) {
      flushParagraph(paragraph, html)
      flushList(listItems, listOrdered, html)
      const level = heading[1].length
      html.push(`<h${level + 2}>${renderInline(heading[2])}</h${level + 2}>`)
      continue
    }

    const unordered = line.match(/^\s*[-*+]\s+(.+)$/)
    if (unordered) {
      flushParagraph(paragraph, html)
      if (listItems.length && listOrdered) flushList(listItems, listOrdered, html)
      listOrdered = false
      listItems.push(unordered[1])
      continue
    }

    const ordered = line.match(/^\s*\d+\.\s+(.+)$/)
    if (ordered) {
      flushParagraph(paragraph, html)
      if (listItems.length && !listOrdered) flushList(listItems, listOrdered, html)
      listOrdered = true
      listItems.push(ordered[1])
      continue
    }

    if (listItems.length) flushList(listItems, listOrdered, html)
    paragraph.push(line)
  }

  if (inCodeBlock) {
    // Unclosed fence: still render as code, never as raw HTML.
    html.push(`<pre class="agent-md-code"><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`)
  }
  flushParagraph(paragraph, html)
  flushList(listItems, listOrdered, html)

  return html.join('') || `<p>${escapeHtml(text)}</p>`
}

export function plainTextFromMarkdown(markdown) {
  return String(markdown || '')
    .replace(/\r\n/g, '\n')
    .replace(/```[\s\S]*?```/g, block => block.replace(/```/g, ''))
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/\*([^*]+)\*/g, '$1')
    .replace(/_([^_]+)_/g, '$1')
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1')
    .trim()
}
