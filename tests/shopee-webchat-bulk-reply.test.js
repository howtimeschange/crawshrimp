import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'

const source = fs.readFileSync(new URL('../adapters/shopee-webchat-bulk-reply/bulk-send.js', import.meta.url), 'utf8')
const row = { 站点: 'VN', 店铺: 'Balabala Official Store', 买家ID: 'buyer42', 发送话术: 'hello, buyer!' }

function element({ text = '', x = 430, y = 80, width = 260, height = 40, attrs = {}, children = {}, value } = {}) {
  const rect = { x, y, left: x, top: y, width, height, right: x + width, bottom: y + height }
  return {
    textContent: text,
    value,
    getAttribute: name => attrs[name] ?? null,
    querySelector: selector => Object.entries(children).find(([key]) => selector.includes(key))?.[1] || null,
    querySelectorAll: () => [],
    getClientRects: () => [rect],
    getBoundingClientRect: () => rect,
    closest: () => null,
  }
}

function card(username, site = 'VN', shop = row.店铺, ids = {}) {
  return element({ x: 65, y: 180, attrs: ids, children: {
    'div.RWr1KSlda2': element({ text: username }),
    'div.VDgFLd0Nkb': element({ text: `(${site}) ${shop}` }),
  } })
}

function header(username = row.买家ID, site = 'VN', shop = row.店铺, ids = {}) {
  return element({ attrs: { 'data-site-code': site, 'data-shop-name': shop, ...ids }, children: {
    '[data-buyer-username]': element({ text: username }),
  } })
}

function message(id, { direction = 'outgoing', status = 'sent', text = row.发送话术 } = {}) {
  return element({ y: 400, attrs: { 'data-message-id': id, 'data-direction': direction, 'data-message-status': status }, children: {
    '[data-message-content]': element({ text }),
  } })
}

async function run(phase, { rows = [row], cards = [], headers = [], messages = [], composer = row.发送话术, input, mode = 'send', shared = {} } = {}) {
  const textarea = input || element({ y: 680, width: 400, value: composer })
  const sendIcon = element({ x: 790, y: 719, width: 30, height: 20 })
  sendIcon.__reactProps$fixture = { onClick() {} }
  const document = {
    elementFromPoint: () => sendIcon,
    querySelectorAll: selector => {
      if (selector === 'section.Cd1_lkQxa5') return cards
      if (selector.startsWith('[data-conversation-header]')) return headers
      if (selector.startsWith('[data-message-id]')) return messages
      if (selector === 'textarea') return [textarea]
      return []
    },
  }
  return vm.runInNewContext(source, {
    document,
    getComputedStyle: () => ({ visibility: 'visible', display: 'block' }),
    window: {
      innerHeight: 940,
      __CRAWSHRIMP_PARAMS__: { input_file: { rows }, run_mode: mode },
      __CRAWSHRIMP_PHASE__: phase,
      __CRAWSHRIMP_SHARED__: shared,
    },
  })
}

test('Shopee preview leaves both an existing draft and text typed while inspecting the composer intact', async () => {
  for (const initial of ['已有未发送草稿', '']) {
    const input = element({ y: 680, width: 400 })
    let current = initial
    let edits = 0
    Object.defineProperty(input, 'value', {
      get: () => current,
      set: value => { current = value; edits += 1 },
    })
    input.getClientRects = () => {
      if (!initial) current = '客服刚刚输入的新草稿'
      return [input.getBoundingClientRect()]
    }
    input.focus = () => { throw new Error('Preview must not focus the composer') }
    const result = await run('prepare_message', {
      mode: 'preview', headers: [header()], input,
      shared: { matched_conversation: { site_code: 'VN', store: row.店铺, name: row.买家ID } },
    })
    assert.equal(result.data[0].状态, 'success')
    assert.equal(input.value, initial || '客服刚刚输入的新草稿')
    assert.equal(edits, 0)
  }
})

test('Shopee card selection stops on prefixes, punctuation differences, wrong shop/site and duplicate exact cards', async () => {
  for (const cards of [
    [card('buyer420')],
    [card('buyer.42')],
    [card('buyer42', 'VN', 'Balabala Official Store 2')],
    [card('buyer42', 'MY')],
    [card('buyer42'), card('buyer42')],
  ]) {
    const result = await run('pick_buyer', { cards })
    assert.equal(result.meta.next_phase, 'advance_row')
    assert.equal(result.data[0].状态, 'failed')
    assert.equal(result.meta.clicks, undefined)
  }
})

test('Shopee selects exact names within the shop/site, prefers stable identifying fields and rechecks opened header', async () => {
  const named = { ...row, 买家ID: 'buyer.42' }
  const exact = await run('pick_buyer', {
    rows: [named],
    cards: [card('buyer42'), card('buyer.42', 'VN', 'Other Store'), card('buyer.42')],
  })
  assert.equal(exact.meta.next_phase, 'wait_conversation')
  const wrong = await run('send_message', { rows: [named], headers: [header('buyer42')], shared: exact.meta.shared })
  assert.equal(wrong.meta.next_phase, 'advance_row')
  assert.equal(wrong.data[0].状态, 'failed')
  const idResult = await run('pick_buyer', {
    rows: [{ ...row, 买家账号ID: '8642', 会话ID: 'chat2' }],
    cards: [card('buyer42'), card('renamed.42', 'VN', row.店铺, { 'data-buyer-id': '8642', 'data-conversation-id': 'chat2' })],
  })
  assert.equal(idResult.meta.shared.matched_conversation.conversationId, 'chat2')
  const ready = await run('send_message', {
    rows: [{ ...row, 买家账号ID: '8642', 会话ID: 'chat2' }],
    headers: [header('renamed.42', 'VN', row.店铺, { 'data-buyer-id': '8642', 'data-conversation-id': 'chat2' })],
    messages: [message('old')],
    shared: idResult.meta.shared,
  })
  assert.equal(ready.meta.next_phase, 'post_send')
  assert.equal(ready.meta.shared.send_readback.latestId, 'old')
})

test('Shopee readback counts only a new acknowledged outgoing message after the captured anchor', async () => {
  const selected = await run('pick_buyer', { cards: [card('buyer42')] })
  const headers = [header()]
  const sent = await run('send_message', { headers, messages: [message('original')], shared: selected.meta.shared })
  assert.equal(sent.meta.next_phase, 'post_send')
  for (const scenario of [
    { composer: '', messages: [] },
    { composer: row.发送话术, messages: [message('original')] },
    { composer: '', messages: [message('original'), message('new', { direction: 'buyer' })] },
    { composer: '', messages: [message('original'), message('new', { status: 'pending' })] },
    { composer: '', messages: [message('older-history'), message('original')] },
  ]) {
    const result = await run('post_send', { ...scenario, headers, shared: { ...sent.meta.shared, send_readback_retry: 4 } })
    assert.equal(result.data[0].状态, '待核对')
    assert.equal(result.meta.next_phase, 'advance_row')
    assert.equal(result.meta.clicks, undefined)
  }
  const success = await run('post_send', {
    headers, messages: [message('original'), message('new', { status: 'delivered' })], composer: '', shared: sent.meta.shared,
  })
  assert.equal(success.data[0].状态, 'success')
})
