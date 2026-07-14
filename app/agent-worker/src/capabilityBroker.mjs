function listHits(searchResult = {}) {
  const nested = searchResult.output && typeof searchResult.output === 'object' ? searchResult.output : searchResult
  return Array.isArray(nested.top_hits)
    ? nested.top_hits
    : (Array.isArray(nested.results) ? nested.results : [])
}

function normalize(values) {
  return (Array.isArray(values) ? values : [])
    .map(value => String(value || '').trim().toLowerCase())
    .filter(Boolean)
}

function atomFromHit(hit = {}) {
  return hit.capability_atom || hit.capabilityAtom || {}
}

function intersection(left, right) {
  const rightSet = new Set(normalize(right))
  return normalize(left).filter(value => rightSet.has(value))
}

function missingActions(intentActions, atomActions) {
  const available = new Set(normalize(atomActions))
  return normalize(intentActions).filter(action => !available.has(action))
}

function scoreHit(intent = {}, hit = {}) {
  const atom = atomFromHit(hit)
  const platformMatches = intersection(intent.platforms, atom.platform_atoms)
  const actionMatches = intersection(intent.actions, atom.action_atoms)
  const objectMatches = intersection((intent.entities || []).map(item => item.type), atom.object_atoms)
  const outputTypes = normalize((atom.output_atoms || []).map(item => item.type))
  let score = 0
  score += platformMatches.length * 45
  score += actionMatches.length * 25
  score += objectMatches.length * 15
  if ((intent.outputs || []).some(item => outputTypes.includes(String(item.type || '').toLowerCase()))) score += 10
  if (!platformMatches.length && normalize(intent.platforms).length) score -= 60
  if (!actionMatches.length && normalize(intent.actions).length) score -= 30
  return { score, platformMatches, actionMatches, objectMatches, missing: missingActions(intent.actions, atom.action_atoms), atom }
}

export function resolveCapabilityFit(intent = {}, searchResult = {}) {
  const hits = listHits(searchResult)
  if (!hits.length || intent.requires_clarification) {
    return {
      fit: 'no_match',
      capability_id: '',
      confidence: 0,
      matched_atoms: {},
      missing_inputs: intent.missing_inputs || [],
      missing_capabilities: intent.actions || [],
      requires_approval: false,
      reason: '需要先澄清目标操作，暂不选择脚本。',
      next_action: 'ask_user',
    }
  }
  const ranked = hits
    .map(hit => ({ hit, ...scoreHit(intent, hit) }))
    .sort((a, b) => b.score - a.score)
  const best = ranked[0]
  const capabilityId = String(best.atom.capability_id || '')
  const confidence = Math.max(0, Math.min(0.99, best.score / 100))
  const hasPlatform = best.platformMatches.length > 0 || !normalize(intent.platforms).length
  const hasAction = best.actionMatches.length >= normalize(intent.actions).filter(action => action !== 'analyze').length
  const fit = hasPlatform && hasAction && best.missing.length === 0
    ? 'fully_satisfies'
    : hasPlatform && best.actionMatches.length > 0
      ? 'partially_satisfies'
      : 'no_match'
  const displayCapability = capabilityId || `${best.hit.adapter_id}/${best.hit.task_id}`
  const missingText = best.missing.length ? `，但缺少 ${best.missing.join('、')} 能力` : ''
  return {
    fit,
    capability_id: fit === 'no_match' ? '' : capabilityId,
    confidence,
    matched_atoms: {
      platform: best.platformMatches,
      actions: best.actionMatches,
      objects: best.objectMatches,
    },
    missing_inputs: intent.missing_inputs || [],
    missing_capabilities: best.missing,
    requires_approval: String(best.atom.risk || 'L2') !== 'L0',
    reason: fit === 'no_match'
      ? '现有搜索命中与任务平台或动作不匹配。'
      : fit === 'partially_satisfies'
        ? `已部分匹配 ${displayCapability}${missingText}，需要用户确认先执行可完成部分，或进入探查/编写补齐。`
        : `已匹配 ${displayCapability}，平台和动作与用户目标一致。`,
    next_action: fit === 'no_match'
      ? 'enter_observe_author_mode'
      : fit === 'partially_satisfies'
        ? 'ask_user'
        : 'inspect_script',
  }
}

export function pickHitFromFit(searchResult = {}, fit = {}) {
  const wanted = String(fit.capability_id || '')
  if (!wanted) return null
  return listHits(searchResult).find((hit) => {
    const atom = atomFromHit(hit)
    return String(atom.capability_id || '') === wanted
  }) || null
}
