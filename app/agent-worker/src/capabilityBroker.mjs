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

function profileFromHit(hit = {}) {
  return hit.capability_profile || hit.capabilityProfile || {}
}

function combinedCapability(hit = {}) {
  const atom = atomFromHit(hit)
  const profile = profileFromHit(hit)
  return {
    capability_id: String(profile.capability_id || atom.capability_id || ''),
    platform_atoms: [
      ...(Array.isArray(atom.platform_atoms) ? atom.platform_atoms : []),
      ...(Array.isArray(profile.platform_aliases) ? profile.platform_aliases : []),
    ],
    action_atoms: [
      ...(Array.isArray(atom.action_atoms) ? atom.action_atoms : []),
      ...(Array.isArray(profile.supported_actions) ? profile.supported_actions : []),
    ],
    object_atoms: [
      ...(Array.isArray(atom.object_atoms) ? atom.object_atoms : []),
      ...(Array.isArray(profile.supported_entities) ? profile.supported_entities : []),
    ],
    output_atoms: [
      ...(Array.isArray(atom.output_atoms) ? atom.output_atoms : []),
      ...(Array.isArray(profile.outputs) ? profile.outputs : []),
    ],
    input_atoms: [
      ...(Array.isArray(atom.input_atoms) ? atom.input_atoms : []),
      ...(Array.isArray(profile.required_inputs) ? profile.required_inputs : []),
      ...(Array.isArray(profile.optional_inputs) ? profile.optional_inputs : []),
    ],
    risk: profile.risk || atom.risk || 'L2',
    purpose_summary: profile.purpose_summary || '',
    hasProfile: Boolean(Object.keys(profile || {}).length),
  }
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
  const capability = combinedCapability(hit)
  const platformMatches = intersection(intent.platforms, capability.platform_atoms)
  const actionMatches = intersection(intent.actions, capability.action_atoms)
  const objectMatches = intersection((intent.entities || []).map(item => item.type), capability.object_atoms)
  const outputTypes = normalize((capability.output_atoms || []).map(item => item.type))
  let score = 0
  score += platformMatches.length * 45
  score += actionMatches.length * 25
  score += objectMatches.length * 15
  if ((intent.outputs || []).some(item => outputTypes.includes(String(item.type || '').toLowerCase()))) score += 10
  if (!platformMatches.length && normalize(intent.platforms).length) score -= 60
  if (!actionMatches.length && normalize(intent.actions).length) score -= 30
  const requestedActions = new Set(normalize(intent.actions))
  for (const action of ['generate', 'upload']) {
    if (normalize(capability.action_atoms).includes(action) && !requestedActions.has(action)) score -= 35
  }
  if (capability.hasProfile && (platformMatches.length || actionMatches.length || objectMatches.length)) score += 8
  return {
    score,
    platformMatches,
    actionMatches,
    objectMatches,
    missing: missingActions(intent.actions, capability.action_atoms),
    atom: capability,
  }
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
  if (!normalize(intent.platforms).length) {
    return {
      fit: 'no_match',
      capability_id: '',
      confidence: 0,
      matched_atoms: {},
      missing_inputs: intent.missing_inputs || [],
      missing_capabilities: intent.actions || [],
      requires_approval: false,
      reason: '当前页面的平台身份尚未确认，不能仅凭通用导出动作选择跨平台脚本；需要先观察页面并完成探查。',
      next_action: 'enter_observe_author_mode',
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
  const evidenceLabel = best.atom.hasProfile ? '能力画像' : '能力原子'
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
        ? `已通过${evidenceLabel}部分匹配 ${displayCapability}${missingText}，需要用户确认先执行可完成部分，或进入探查/编写补齐。`
        : `已通过${evidenceLabel}匹配 ${displayCapability}，平台和动作与用户目标一致。`,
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
    const capability = combinedCapability(hit)
    return String(capability.capability_id || '') === wanted
  }) || null
}
