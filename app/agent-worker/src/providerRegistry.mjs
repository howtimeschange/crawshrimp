import { createModels, createProvider } from '@earendil-works/pi-ai'
import { openAICompletionsApi } from '@earendil-works/pi-ai/api/openai-completions.lazy'

function normalizeOrigin(value) {
  return new URL(String(value || '')).origin
}

function normalizeModel(providerConfig) {
  const modelId = providerConfig.model || providerConfig.modelId || providerConfig.id
  const baseUrl = providerConfig.baseUrl || providerConfig.base_url
  const inputCapabilities = providerConfig.input_capabilities || providerConfig.inputCapabilities || {}
  if (!modelId) throw new Error('Provider model is required')
  return {
    id: modelId,
    name: providerConfig.modelName || modelId,
    api: 'openai-completions',
    provider: providerConfig.id,
    baseUrl,
    reasoning: Boolean(providerConfig.reasoning),
    input: providerConfig.input || (inputCapabilities.images ? ['text', 'image'] : ['text']),
    cost: providerConfig.cost || { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
    contextWindow: providerConfig.contextWindow || 128000,
    maxTokens: providerConfig.maxTokens || 32000,
    compat: providerConfig.compat,
  }
}

function selectCredential(config) {
  const credentials = Array.isArray(config.credentials) ? config.credentials : []
  const inlineCredential = config.credential
  const credentialRef = config.credentialRef
  if (!credentialRef) {
    if (inlineCredential || credentials.length > 0) {
      throw new Error('Provider credentials require credentialRef')
    }
    return undefined
  }
  const supplied = inlineCredential ? [inlineCredential] : credentials
  if (supplied.length !== 1) {
    throw new Error('Provider credentialRef requires exactly one credential')
  }
  const [credential] = supplied
  if (credential?.id !== credentialRef) {
    throw new Error('Provider credentialRef must match the supplied credential id')
  }
  return credential
}

export function configureProviders(configs = []) {
  const models = createModels()
  for (const config of configs) {
    if (!config?.id) throw new Error('Provider id is required')
    const baseUrl = config.baseUrl || config.base_url
    const credential = selectCredential(config)
    const targetOrigin = config.networkRoute?.target_origin
    if (targetOrigin && normalizeOrigin(baseUrl) !== normalizeOrigin(targetOrigin)) {
      throw new Error('Provider baseUrl must match validated network route origin')
    }
    if (credential?.origin && targetOrigin && normalizeOrigin(credential.origin) !== normalizeOrigin(targetOrigin)) {
      throw new Error('Provider credential origin must match validated network route origin')
    }
    const provider = createProvider({
      id: config.id,
      name: config.name || config.id,
      baseUrl,
      headers: config.headers,
      auth: {
        apiKey: {
          name: `${config.name || config.id} API key`,
          resolve: async () => credential?.apiKey ? { auth: { apiKey: credential.apiKey } } : undefined,
        },
      },
      models: [normalizeModel(config)],
      api: openAICompletionsApi(),
    })
    models.setProvider(provider)
  }
  return models
}
