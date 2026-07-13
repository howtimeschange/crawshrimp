export function selectedCombinedModelValue(providerId = '', modelId = '') {
  return `${String(providerId || '1xm')}::${String(modelId || 'gpt-5.6-terra')}`
}

export function parseCombinedModelValue(value = '') {
  const [providerId, ...modelParts] = String(value || '').split('::')
  return {
    providerId: String(providerId || '').trim(),
    modelId: modelParts.join('::').trim(),
  }
}

export function buildCombinedModelOptions(providers = [], providerId = '', modelId = '', providerLabel = '1XM', fallbackLabel = '') {
  const options = []
  for (const provider of Array.isArray(providers) ? providers : []) {
    const label = provider.display_name || provider.id
    for (const model of provider.models || []) {
      options.push({ value: selectedCombinedModelValue(provider.id, model.id), label: `${label} · ${model.id}` })
    }
  }
  return options.length ? options : [{
    value: selectedCombinedModelValue(providerId, modelId),
    label: fallbackLabel || `${providerLabel} · ${modelId}`,
  }]
}
