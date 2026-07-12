import { createModels, createProvider } from '@earendil-works/pi-ai'
import { openAICompletionsApi } from '@earendil-works/pi-ai/api/openai-completions.lazy'

function normalizeModel(providerConfig) {
  const modelId = providerConfig.model || providerConfig.modelId || providerConfig.id
  if (!modelId) throw new Error('Provider model is required')
  return {
    id: modelId,
    name: providerConfig.modelName || modelId,
    api: 'openai-completions',
    provider: providerConfig.id,
    baseUrl: providerConfig.baseUrl,
    reasoning: Boolean(providerConfig.reasoning),
    input: providerConfig.input || ['text'],
    cost: providerConfig.cost || { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
    contextWindow: providerConfig.contextWindow || 128000,
    maxTokens: providerConfig.maxTokens || 32000,
    compat: providerConfig.compat,
  }
}

export function configureProviders(configs = []) {
  const models = createModels()
  for (const config of configs) {
    if (!config?.id) throw new Error('Provider id is required')
    const credential = config.credential || config.credentials?.[0]
    const provider = createProvider({
      id: config.id,
      name: config.name || config.id,
      baseUrl: config.baseUrl,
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
