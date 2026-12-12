const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const root = path.resolve(__dirname, '..')
const workbench = fs.readFileSync(path.join(root, 'app/src/renderer/views/AiImageWorkbench.vue'), 'utf8')

function functionBody(name, nextName) {
  const start = workbench.indexOf(`function ${name}`)
  const end = workbench.indexOf(`function ${nextName}`, start + 1)
  assert.ok(start >= 0, `${name} missing`)
  assert.ok(end > start, `${nextName} missing after ${name}`)
  return workbench.slice(start, end)
}

test('batch dialog caps Prompt cards at 20', () => {
  assert.match(workbench, /const MAX_BATCH_PROMPTS = 20/)
  assert.match(workbench, /batchPromptCards\.value\.length >= MAX_BATCH_PROMPTS/)
  assert.match(workbench, /最多添加 20 条 Prompt/)
  assert.match(workbench, /:disabled="batchGenerationDialog\.submitting \|\| batchPromptCards\.length >= MAX_BATCH_PROMPTS"/)
})

test('batch submission reuses current job and calls the async endpoint once', () => {
  const body = functionBody('submitBatchGeneration', 'generate')
  assert.match(body, /ensureCurrentTask\(\{ saveDraft: false \}\)/)
  assert.doesNotMatch(body, /window\.cs\.updateAiImageJob|status: 'running'/)
  assert.equal((body.match(/window\.cs\.batchRunAiImageJob\(/g) || []).length, 1)
  assert.match(body, /request_uid: requestUid,[\s\S]*input_snapshot: sharedPayload,[\s\S]*prompts: promptCards\.map/)
  assert.match(body, /savePendingBatchSubmission\(intent\)\s*await sendBatchSubmission\(intent\)/)
  assert.match(body, /batchGenerationDialog\.open = false/)
  assert.match(body, /startJobPolling\(intent\.jobUid\)/)
  assert.doesNotMatch(body, /for \(const \[index, card\]/)
  assert.doesNotMatch(body, /window\.cs\.createAiImageJob/)
  assert.doesNotMatch(body, /window\.cs\.runAiImageJob/)
})

test('workbench polls only the local job while active runs exist', () => {
  assert.match(workbench, /function hasActiveRuns\(job\)/)
  assert.match(workbench, /function startJobPolling\(jobUid\)/)
  assert.match(workbench, /window\.cs\.getAiImageJob\(uid\)/)
  assert.match(workbench, /setTimeout\([^,]+, 1000\)/)
  assert.match(workbench, /function stopJobPolling\(\)/)
  assert.match(workbench, /clearTimeout\(jobPollingTimer\)/)
  assert.match(workbench, /onBeforeUnmount\([\s\S]*stopJobPolling\(\)/)
})

test('stale batch polling updates history without replacing a newly selected task', () => {
  const body = functionBody('pollActiveJob', 'parseAdvancedJsonValue')
  assert.match(body, /upsertJob\(latest\)/)
  assert.match(body, /if \(currentJob\.value\?\.job_uid === uid\) \{[\s\S]*currentJob\.value = latest[\s\S]*refreshResultPreviewCandidates/)
  assert.doesNotMatch(body, /mergeResultCacheFromJob\(latest\)\s*currentJob\.value = latest/)
})

test('queued, running, and failed persisted runs remain visible as queue cards', () => {
  const body = functionBody('collectResultQueues', 'collectResultCardsFromRun')
  assert.match(body, /workbenchRunPlaceholders\(job, run, index\)/)
  assert.match(workbench, /\['queued', 'running'\]\.includes\(status\)/)
  assert.match(workbench, /if \(status === 'failed'\)/)
  assert.match(workbench, /item\.failed/)
  assert.match(workbench, /生成失败/)
})

test('Nano Banana controls use resolution tiers and hide unsupported fields', () => {
  assert.match(workbench, /isNanoBananaModel/)
  assert.match(workbench, /sizeOptionsForModel\(form\.modelId, form\.ratio\)/)
  assert.match(workbench, /qualityOptionsForModel\(form\.modelId\)/)
  assert.match(workbench, /v-if="!activeNanoBanana"[\s\S]*>质量</)
  assert.match(workbench, /v-if="!activeNanoBanana"[\s\S]*>格式</)
  assert.match(workbench, /:disabled="activeNanoBanana"/)
})

test('preview falls back to remote URL while local cache data is loading', () => {
  const body = functionBody('resultPreviewSrc', 'lightboxThumbnailSrc')
  assert.match(body, /for \(const key of resultPreviewCandidates\(item\)\)/)
  assert.doesNotMatch(body, /!isRemoteOrDataImage\(key\)[^\n]+return ''/)
  assert.match(body, /continue/)
})

test('new remote result URLs are cached without waiting for image load', () => {
  assert.match(workbench, /watch\(resultCards, \(cards\) => \{[\s\S]*cards\.forEach\(\(card\) => queueResultCache\(card\)\)/)
  assert.match(workbench, /function queueResultCache\(item\)/)
  assert.match(workbench, /resultCachePending\.has\(url\)/)
})

test('generation surface uses real queue status and preserves unknown submission protection', () => {
  assert.match(workbench, /<ImageGeneration/)
  assert.match(workbench, /generationStatus: status === 'queued' \? 'queued' : 'generating'/)
  assert.match(workbench, /item\.error_code !== 'UNKNOWN_SUBMIT_RESULT'/)
  assert.doesNotMatch(workbench, /loadingMessageTimer = setInterval/)
})

test('batch dialog owns independent model settings and per-Prompt counts', () => {
  assert.match(workbench, /本次批量生成参数/)
  assert.match(workbench, /v-model="batchGenerationDialog\.modelId"/)
  assert.match(workbench, /v-model="batchGenerationDialog\.ratio"/)
  assert.match(workbench, /v-model="batchGenerationDialog\.size"/)
  assert.match(workbench, /v-model="batchGenerationDialog\.quality"/)
  assert.match(workbench, /v-model="batchGenerationDialog\.format"/)
  assert.match(workbench, /v-model\.number="card\.count"/)
  assert.match(workbench, /:max="batchNanoBanana \? 1 : 8"/)
  assert.match(workbench, /:disabled="batchGenerationDialog\.submitting \|\| batchNanoBanana"/)
  assert.match(workbench, /batchSettingsFromForm\(snapshot\)/)
})

test('batch dialog keeps the settings column visible at desktop workbench widths', () => {
  const mediumStart = workbench.indexOf('@media (max-width: 1060px)')
  const compactStart = workbench.indexOf('@media (max-width: 760px)', mediumStart)
  const compactEnd = workbench.indexOf('@media (prefers-reduced-motion: reduce)', compactStart)
  assert.ok(mediumStart >= 0)
  assert.ok(compactStart > mediumStart)
  assert.ok(compactEnd > compactStart)

  const mediumStyles = workbench.slice(mediumStart, compactStart)
  assert.doesNotMatch(mediumStyles, /\.aiw-batch-board\s*\{[\s\S]*grid-template-columns:\s*1fr/)

  const compactStyles = workbench.slice(compactStart, compactEnd)
  assert.match(compactStyles, /\.aiw-batch-board\s*\{[\s\S]*grid-template-columns:\s*1fr;[\s\S]*grid-template-rows:\s*max-content minmax\(340px, auto\);[\s\S]*overflow:\s*auto;/)
  assert.match(compactStyles, /\.aiw-batch-source-column\s*\{[\s\S]*min-height:\s*auto;[\s\S]*overflow:\s*visible;/)
})

test('batch summary and submission carry per-Prompt image counts', () => {
  assert.match(workbench, /summarizeBatchPrompts/)
  assert.match(workbench, /预计生成 \{\{ batchPromptStats\.totalImages \}\} 张图/)
  const body = functionBody('submitBatchGeneration', 'generate')
  assert.match(body, /count: normalizeBatchPromptCount\(card\.count/)
  assert.match(body, /modelId: batchGenerationDialog\.modelId/)
  assert.doesNotMatch(body, /count: 1,\n\s*}/)
})

test('persisted batch runs render requested loading slots', () => {
  assert.match(workbench, /loadingSlotIndexes\(run\)/)
  assert.match(workbench, /loadingSlotIndexes\(run\)\.map/)
  assert.match(workbench, /requested_count/)
})
