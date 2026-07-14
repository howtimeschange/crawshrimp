'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')

// App tests load this via dynamic import; keep dual export shape for Node test.
async function load() {
  return import('./agentMessageMarkdown.js')
}

test('renderAgentMessageMarkdown escapes raw HTML and supports common inline marks', async () => {
  const { renderAgentMessageMarkdown } = await load()
  const html = renderAgentMessageMarkdown('Hello <script>alert(1)</script> and **bold** plus `code`')
  assert.match(html, /&lt;script&gt;/)
  assert.doesNotMatch(html, /<script>/i)
  assert.match(html, /<strong>bold<\/strong>/)
  assert.match(html, /<code>code<\/code>/)
})

test('renderAgentMessageMarkdown supports paragraphs, lists, code fences and safe links', async () => {
  const { renderAgentMessageMarkdown } = await load()
  const source = [
    'Title line',
    '',
    '- item one',
    '- item **two**',
    '',
    '1. first',
    '2. second',
    '',
    '```js',
    'const x = 1',
    '```',
    '',
    'See [docs](https://example.com/path) and [bad](javascript:alert(1))',
  ].join('\n')
  const html = renderAgentMessageMarkdown(source)
  assert.match(html, /<p>Title line<\/p>/)
  assert.match(html, /<ul>.*item one.*<strong>two<\/strong>.*<\/ul>/s)
  assert.match(html, /<ol>.*first.*second.*<\/ol>/s)
  assert.match(html, /<pre class="agent-md-code"><code[^>]*>const x = 1<\/code><\/pre>/)
  assert.match(html, /href="https:\/\/example\.com\/path"/)
  assert.doesNotMatch(html, /href=["']javascript:/i)
  assert.match(html, /\[bad\]\(javascript:alert\(1\)\)/)
})

test('renderAgentMessageMarkdown keeps multi-line soft breaks inside a paragraph', async () => {
  const { renderAgentMessageMarkdown } = await load()
  const html = renderAgentMessageMarkdown('line one\nline two')
  assert.match(html, /<p>line one<br>line two<\/p>/)
})

test('plainTextFromMarkdown strips marks for accessibility fallbacks', async () => {
  const { plainTextFromMarkdown } = await load()
  assert.equal(plainTextFromMarkdown('**hello** `x` [a](https://x.test)'), 'hello x a')
})
