const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const crypto = require('node:crypto')
const vm = require('node:vm')

const mainSource = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8')
const viewSource = fs.readFileSync(path.join(__dirname, 'renderer/views/LocalPromptLibrary.vue'), 'utf8')
const libraryStoreSource = mainSource.slice(
  mainSource.indexOf('const LOCAL_PROMPT_LIBRARY_STORE_NAME'),
  mainSource.indexOf('async function cloudApprovalCookieHeader'),
)
const cloudSyncSource = mainSource.slice(
  mainSource.indexOf('async function syncLocalPromptLibraryToCloud'),
  mainSource.indexOf('async function cloudApprovalBaseUrlForDesktop'),
)

for (const cloudSucceeds of [true, false]) {
  test(`local prompt edits and a new library survive a delayed ${cloudSucceeds ? 'successful' : 'failed'} upload`, async t => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-prompt-sync-'))
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
    const receipt = Promise.withResolvers()
    const sent = Promise.withResolvers()
    const cloudCall = async (_, method, route, payload) => {
      assert.equal(method, 'POST')
      assert.equal(route, '/api/prompt-libraries/import')
      sent.resolve(payload)
      return receipt.promise
    }
    const context = {
      fs, path, crypto,
      getCrawshrimpDataDir: () => dir,
      apiCall: async () => ({ base_url: 'https://approval.invalid' }),
      cloudApprovalUserApiCall: cloudCall,
    }
    const store = vm.runInNewContext(libraryStoreSource + cloudSyncSource + `
      ({ createLocalPromptLibrary, saveLocalPromptLibrary, listLocalPromptLibraries, syncLocalPromptLibraryToCloud })
    `, context)
    const original = store.createLocalPromptLibrary({ name: 'Original' }).library
    const upload = store.syncLocalPromptLibraryToCloud(original.library_uid)
    assert.equal((await sent.promise).name, 'Original')
    store.saveLocalPromptLibrary(original.library_uid, {
      name: 'Edited locally',
      templates: [{ group_name: '裂变图', field_name: 'Updated', prompt_text: 'New local text' }],
    })
    const newLibrary = store.createLocalPromptLibrary({ name: 'Created while waiting' }).library
    if (cloudSucceeds) {
      receipt.resolve({ library: { id: 42 } })
      assert.equal((await upload).pending_local_changes, true)
    } else {
      receipt.reject(new Error('simulated network failure'))
      await assert.rejects(upload, /simulated network failure/)
    }

    const libraries = store.listLocalPromptLibraries().libraries
    assert.equal(libraries.length, 2)
    const latest = libraries.find(library => library.library_uid === original.library_uid)
    assert.equal(latest.name, 'Edited locally')
    assert.equal(latest.templates[0].prompt_text, 'New local text')
    assert.equal(latest.status, 'draft')
    assert.equal(libraries.find(library => library.library_uid === newLibrary.library_uid).name, 'Created while waiting')
    if (cloudSucceeds) {
      const synced = await store.syncLocalPromptLibraryToCloud(original.library_uid)
      assert.equal(synced.library.status, 'synced')
      assert.equal(synced.library.cloud_library_id, 42)
      assert.ok(synced.library.cloud_synced_at)
    }
  })
}

test('the prompt editor keeps the draft and makes zero uploads when a local write fails', async () => {
  const ref = value => ({ value })
  const draft = { name: 'Unsaved edits', scenario: '裂变图' }
  const row = { prompt_text: 'Unsaved prompt' }
  let uploads = 0
  let shouldFail = true
  const context = {
    selectedLocalLibrary: ref({ library_uid: 'local-a' }),
    libraryDraft: ref(draft),
    templates: ref([row]),
    saving: ref(false),
    syncing: ref(false),
    error: ref(''),
    message: ref(''),
    DEFAULT_PROMPT_LIBRARY_NAME: 'Local prompt library',
    PROMPT_SCENARIOS: ['裂变图'],
    localEditorDrafts: new Map(),
    normalizePromptTemplate: template => ({ ...template }),
    loadLocalLibraries: async () => {},
    loadCloudLibraries: async () => {},
    window: { cs: {
      saveLocalPromptLibrary: async () => {
        if (shouldFail) throw new Error('disk write denied')
        return { ok: true }
      },
      syncLocalPromptLibraryToCloud: async () => {
        uploads++
        return { ok: true, cloud: { library: { id: 42 } } }
      },
    } },
  }
  const source = viewSource.slice(viewSource.indexOf('function localEditorSnapshot'), viewSource.indexOf('function syncLibraryDraft'))
  const sync = vm.runInNewContext(source + '\nsyncSelectedLibrary', context)
  await sync()
  assert.equal(uploads, 0)
  assert.equal(context.error.value, 'disk write denied')
  assert.equal(context.libraryDraft.value, draft)
  assert.equal(context.templates.value[0], row)

  shouldFail = false
  await sync()
  assert.equal(uploads, 1)
  assert.match(context.message.value, /已同步到云端提示词库 #42/)
})

test('refreshing the local library list keeps a newer unsaved editor draft while the saved list adds another library', async () => {
  const a = { library_uid: 'a', name: 'A', scenario: '裂变图', status: 'draft', templates: [{ prompt_text: 'first' }] }
  const b = { library_uid: 'b', name: 'B', scenario: '裂变图', status: 'draft', templates: [] }
  const context = {
    localLibraries: { value: [] },
    savedLocalEditorKeys: new Map(),
    localEditorDrafts: new Map(),
    selectedLocalLibrary: { value: null },
    libraryDraft: { value: { name: a.name, scenario: a.scenario } },
    templates: { value: a.templates },
    DEFAULT_PROMPT_LIBRARY_NAME: 'Local prompt library',
    PROMPT_SCENARIOS: ['裂变图'],
    normalizePromptTemplate: value => ({ ...value }),
    syncLibraryDraft() {},
  }
  const replaceSource = viewSource.slice(viewSource.indexOf('function replaceLocalLibraries'), viewSource.indexOf('async function refreshCloudApprovalStatus'))
  const snapshotSource = viewSource.slice(viewSource.indexOf('function localEditorSnapshot'), viewSource.indexOf('async function saveLocalEdits'))
  const methods = vm.runInNewContext(replaceSource + snapshotSource + '\n({ replaceLocalLibraries, rememberSelectedLocalDraft })', context)

  methods.replaceLocalLibraries([a])
  context.selectedLocalLibrary.value = a
  context.libraryDraft.value.name = 'A edited'
  context.templates.value = [{ prompt_text: 'updated while waiting' }]
  methods.rememberSelectedLocalDraft()
  context.selectedLocalLibrary.value = null
  methods.replaceLocalLibraries([{ ...a, status: 'synced', cloud_library_id: 42 }, b])
  assert.equal(context.localLibraries.value.length, 2)
  assert.equal(context.localLibraries.value[0].status, 'draft')
  assert.equal(context.localLibraries.value[0].name, 'A edited')
  assert.equal(context.localLibraries.value[0].templates[0].prompt_text, 'updated while waiting')
  assert.equal(context.localLibraries.value[1].name, 'B')
})
