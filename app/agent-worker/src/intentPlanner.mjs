const ITEM_CODE_RE = /\b[A-Za-z0-9][A-Za-z0-9-]{4,}\b/g

function asTextPart(part) {
  if (typeof part === 'string') return part
  if (part && typeof part === 'object') return String(part.text || '')
  return ''
}

export function collectUserText(messages) {
  if (typeof messages === 'string') return messages
  return (Array.isArray(messages) ? messages : [])
    .filter(message => String(message?.role || '').toLowerCase() === 'user')
    .map((message) => {
      if (typeof message.content === 'string') return message.content
      if (Array.isArray(message.content)) return message.content.map(asTextPart).filter(Boolean).join('\n')
      return String(message.content || '')
    })
    .filter(Boolean)
    .join('\n')
}

function collectSourceMessageIds(messages) {
  return (Array.isArray(messages) ? messages : [])
    .filter(message => String(message?.role || '').toLowerCase() === 'user')
    .map(message => String(message?.id || message?.message_id || '').trim())
    .filter(Boolean)
}

function unique(values) {
  return [...new Set(values.map(value => String(value || '').trim()).filter(Boolean))]
}

function extractItemCodes(text) {
  const codes = []
  const explicit = /(?:款号|款色(?:编码)?|货号|style\s*code|item\s*codes?)\s*[：:=是为]?\s*((?:[A-Za-z0-9][A-Za-z0-9-]{4,})(?:[\s,，、;；\n]+[A-Za-z0-9][A-Za-z0-9-]{4,}){0,30})/gi
  let match
  while ((match = explicit.exec(text))) {
    for (const token of String(match[1] || '').split(/[\s,，、;；\n]+/)) {
      if (/^[A-Za-z0-9][A-Za-z0-9-]{4,}$/.test(token)) codes.push(token)
    }
  }
  if (!codes.length) {
    for (const token of text.match(ITEM_CODE_RE) || []) {
      if (!/^(mode|new|current|http|https)$/i.test(token)) codes.push(token)
    }
  }
  return unique(codes)
}

function extractFolderTargets(text) {
  const targets = []
  if (/模拍原图|模特图|模拍/.test(text)) targets.push('模拍原图')
  if (/平拍原图|静物图|平拍/.test(text)) targets.push('平拍原图')
  return unique(targets)
}

function extractParams(text) {
  const params = {}
  const pairRe = /([a-zA-Z_][\w]*)\s*[=：:]\s*([^\s,，、;；。．.!！?？]+)/g
  let match
  while ((match = pairRe.exec(text))) params[match[1]] = match[2]
  if (/近\s*7\s*日|近7天/.test(text)) params.time_range = '近7日'
  if (/近\s*30\s*日|近30天/.test(text)) params.time_range = '近30日'
  if (/(mode\s*=\s*current|当前页面|已登录)/i.test(text)) params.mode = 'current'
  if (/(mode\s*=\s*new|全新页面)/i.test(text)) params.mode = 'new'
  return params
}

function classifyPlatform(text) {
  const platforms = []
  if (/\bmop\b/i.test(text)) platforms.push('mop-ops-assistant')
  if (/(唯品会|vipshop)/i.test(text)) platforms.push('vipshop-ops-assistant')
  if (/(抖音|tiktok|tik\s*tok)/i.test(text)) platforms.push('tiktok-ops-assistant')
  if (/(森马云盘|森马|semir|fmp\.semirapp)/i.test(text)) platforms.push('semir-cloud-drive')
  if (/(temu|特穆)/i.test(text)) platforms.push('temu')
  return unique(platforms)
}

function classifyActions(text) {
  const actions = []
  if (/(搜索|检索|查找|找款号|找款|查询|search)/i.test(text)) actions.push('search')
  if (/(下载|打包|保存|download)/i.test(text)) actions.push('download')
  if (/(导出|export|报表|excel|xlsx)/i.test(text)) actions.push('export')
  if (/(上传|发布|upload|publish)/i.test(text)) actions.push('upload')
  if (/(生图|生成图片|生成图像|ai\s*generate)/i.test(text)) actions.push('generate')
  if (/(分析|汇总|报告|诊断)/i.test(text)) actions.push('analyze')
  return unique(actions)
}

function buildGoal(platforms, actions) {
  if (platforms.includes('semir-cloud-drive') && actions.includes('download')) return '下载森马云盘中指定款号的图片文件夹'
  if (platforms.includes('temu') && actions.includes('export')) return '导出 Temu 商品数据'
  if (actions.includes('analyze')) return '分析脚本结果文件'
  return actions.length ? '执行用户描述的运营自动化任务' : '澄清款号的目标操作'
}

function negatesExecution(text) {
  return /(?:不要|别|不必|不用|无需|不再|不)\s*(?:继续|执行|开始|运行)/.test(String(text || ''))
}

export function parseTaskIntent(messages, options = {}) {
  const text = collectUserText(messages)
  const sessionId = String(options.sessionId || options.session_id || '').trim()
  const turnId = String(options.turnId || options.turn_id || '').trim()
  const sourceMessageIds = unique([
    ...(Array.isArray(options.sourceMessageIds) ? options.sourceMessageIds : []),
    ...(Array.isArray(options.source_message_ids) ? options.source_message_ids : []),
    ...collectSourceMessageIds(messages),
  ])
  const platforms = classifyPlatform(text)
  const actions = classifyActions(text)
  const itemCodes = extractItemCodes(text)
  const folderTargets = extractFolderTargets(text)
  const inputs = extractParams(text)
  if (itemCodes.length) inputs.item_codes = itemCodes
  if (folderTargets.length) inputs.folder_targets = folderTargets
  const hasTaskSignal = Boolean(
    String(text || '').trim()
    || platforms.length
    || actions.length
    || itemCodes.length
    || folderTargets.length
    || Object.keys(inputs).length,
  )

  const missing = []
  if (itemCodes.length && !actions.length) missing.push('action')
  if (platforms.includes('semir-cloud-drive') && actions.includes('download') && !inputs.cloud_path) missing.push('cloud_path')
  if (platforms.includes('semir-cloud-drive') && actions.includes('download') && !itemCodes.length) missing.push('item_codes')

  const outputs = actions.includes('download')
    ? [{ type: 'file_folder', delivery: 'chat_attachment' }]
    : actions.includes('export')
      ? [{ type: 'spreadsheet', delivery: 'chat_attachment' }]
      : actions.includes('analyze')
        ? [{ type: 'report', delivery: 'message' }]
        : []

  const entities = []
  if (itemCodes.length) entities.push({ type: 'item_code', values: itemCodes, confidence: 0.9 })
  if (folderTargets.length) entities.push({ type: 'folder_name', values: folderTargets, confidence: 0.8 })
  if (/(商品图|图片|图像|文件夹|目录|云盘)/i.test(text)) entities.push({ type: 'image_folder', values: [], confidence: 0.7 })
  if (/(商品|产品|\bsku\b)/i.test(text)) entities.push({ type: 'product', values: [], confidence: 0.7 })
  if (/(excel|xlsx|csv|表格|报表)/i.test(text)) entities.push({ type: 'spreadsheet', values: [], confidence: 0.7 })

  return {
    intent_id: turnId ? `intent-${turnId}` : '',
    session_id: sessionId,
    turn_id: turnId,
    goal: hasTaskSignal ? buildGoal(platforms, actions) : '',
    continuation: Boolean(options.pendingIntent && itemCodes.length),
    platforms,
    actions,
    entities,
    inputs,
    outputs,
    constraints: platforms.includes('semir-cloud-drive') ? ['使用当前已登录的森马云盘会话'] : [],
    missing_inputs: missing,
    risk: {
      side_effect: actions.includes('download') ? 'read_download' : actions.includes('export') ? 'read_download' : 'read_only',
      egress: actions.some(action => ['download', 'export'].includes(action)) ? 'local_file' : 'none',
    },
    requires_clarification: hasTaskSignal && (missing.includes('action') || (!platforms.length && !actions.length)),
    source_message_ids: sourceMessageIds,
    source_text: text,
  }
}

export function parseContinuationDecision(text, pendingIntent = {}) {
  const source = String(text || '')
  const state = String(pendingIntent?.state || '')
  if (!state) return { action: 'new_intent', reason: 'no pending intent' }
  if (negatesExecution(source)) return { action: 'decide_approval', decision: 'reject', reason: 'user negated pending execution' }
  if (/(取消|拒绝|不要了|停止)/.test(source)) return { action: 'decide_approval', decision: 'reject', reason: 'user rejected pending intent' }
  const params = extractParams(source)
  const itemCodes = extractItemCodes(source)
  if (itemCodes.length) params.item_codes = itemCodes.join('\n')
  if (state === 'awaiting_approval' && Object.keys(params).length) {
    return { action: 'update_params', params, reason: 'user changed pending approval params' }
  }
  if (state === 'awaiting_approval' && /(继续|确认|执行|开始|可以)/.test(source)) {
    return { action: 'decide_approval', decision: 'allow_once', reason: 'user allowed pending intent' }
  }
  if (state === 'awaiting_approval' && /(本会话|一直允许|都允许)/.test(source)) {
    return { action: 'decide_approval', decision: 'allow_session', reason: 'user allowed this session' }
  }
  if (state === 'awaiting_input') {
    if (Object.keys(params).length) return { action: 'update_params', params, reason: 'user supplied pending params' }
    if (/(默认|当前登录|当前页面)/.test(source)) return { action: 'update_params', params, reason: 'user accepted defaults' }
  }
  return { action: 'new_intent', reason: 'message changes or clarifies a different goal' }
}

export function mergeIntentParams(intent, params = {}) {
  return {
    ...(intent || {}),
    inputs: {
      ...((intent || {}).inputs || {}),
      ...(params || {}),
    },
  }
}
