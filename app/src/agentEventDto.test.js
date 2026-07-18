const test = require('node:test')
const assert = require('node:assert/strict')

const {
  normalizeAgentEventsForRenderer,
  normalizeAgentEventForRenderer,
} = require('./agentEventDto')

function assertNoForbiddenPublicFields(value) {
  const serialized = JSON.stringify(value)
  for (const forbidden of [
    'target_id',
    'runtime_generation',
    'target_generation',
    'webSocketDebuggerUrl',
    'browser_ws_url',
    'path',
    'api_key',
    'apiKey',
    'credential',
    'token',
    'secret',
    'nonce',
  ]) {
    assert.doesNotMatch(serialized, new RegExp(forbidden, 'i'))
  }
  for (const poison of [
    'target-raw-1',
    'runtime-gen-1',
    'ws://127.0.0.1:9222/devtools/page/private',
    '/Users/xingyicheng/.crawlshrimp/private.txt',
    'sk-private-token',
    'credential-private',
  ]) {
    assert.doesNotMatch(serialized, new RegExp(poison.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))
  }
}

test('known renderer events preserve public text status progress and tool fields while dropping nested poison', () => {
  const source = {
    event_id: 'evt-known',
    sequence: 7,
    session_id: 'session-public',
    turn_id: 'turn-public',
    type: 'tool_call',
    payload: {
      text: 'Reading product details',
      message: 'tool started',
      status: 'running',
      progress: { current: 2, total: 5, label: 'products' },
      tool_call_id: 'tool-call-1',
      tool_name: 'browser.observe',
      canonical_tool: 'browser_observe',
      browser_binding_id: 'binding-public-opaque',
      product: { id: 'SKU-001', title: 'Public product title' },
      nested: {
        target_id: 'target-raw-1',
        browser_binding_id: 'binding-private-1',
        runtime_generation: 'runtime-gen-1',
        webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/page/private',
        credentials: { api_key: 'sk-private-token' },
        path: '/Users/xingyicheng/.crawlshrimp/private.txt',
      },
    },
  }

  const result = normalizeAgentEventForRenderer(source)

  assert.deepEqual(result, {
    event_id: 'evt-known',
    sequence: 7,
    session_id: 'session-public',
    turn_id: 'turn-public',
    type: 'tool_call',
    payload: {
      text: 'Reading product details',
      message: 'tool started',
      status: 'running',
      progress: { current: 2, total: 5, label: 'products' },
      tool_call_id: 'tool-call-1',
      tool_name: 'browser.observe',
      canonical_tool: 'browser_observe',
      browser_binding_id: 'binding-public-opaque',
      product: { id: 'SKU-001', title: 'Public product title' },
    },
  })
  assertNoForbiddenPublicFields(result)
})

test('schedule and heartbeat summaries preserve public review fields and drop private runtime detail', () => {
  const result = normalizeAgentEventForRenderer({
    event_id: 'evt-heartbeat',
    sequence: 10,
    type: 'heartbeat_status',
    payload: {
      review_id: 'review-1',
      classification: 'stale',
      severity: 'warning',
      action: 'blocked',
      schedule_uid: 'sched-1',
      next_run: '',
      next_run_source: 'scheduler_projection_unavailable',
      output_ref: 'outref-public-12345678',
      instance_uid: 'inst-1',
      heartbeat_summary: {
        review_id: 'review-1',
        classification: 'stale',
        action: 'blocked',
        heartbeat_age_seconds: 901,
        private_path: '/Users/example/private',
        browser_ws_url: 'ws://127.0.0.1:9222/private',
      },
      schedule_summary: {
        schedule_uid: 'sched-1',
        title: '每日导出',
        next_run: '',
        next_run_source: 'scheduler_projection_unavailable',
        params_json: '{"token":"secret"}',
      },
      task_run_summary: {
        run_id: 1,
        status: 'running',
        output_ref: 'outref-public-12345678',
        browser_binding_id: 'binding-private',
      },
    },
  })

  assert.equal(result.payload.review_id, 'review-1')
  assert.equal(result.payload.heartbeat_summary.classification, 'stale')
  assert.equal(result.payload.schedule_summary.next_run_source, 'scheduler_projection_unavailable')
  assert.equal(result.payload.task_run_summary.output_ref, 'outref-public-12345678')
  assertNoForbiddenPublicFields(result)
})

test('run_failed keeps only the fixed public takeover contract', () => {
  const result = normalizeAgentEventForRenderer({
    event_id: 'evt-run-failed',
    type: 'run_failed',
    payload: {
      run_ref: 'runref-public',
      browser_binding_id: 'bb-public',
      code: 'user_verification_required',
      message: '页面需要人工验证。',
      can_request_control: true,
      takeover_reason: 'captcha',
      phase: 'captcha-private',
      internal: { url: 'ws://127.0.0.1:9222/private' },
      target_id: 'target-private',
      profile_path: '/Users/example/private',
    },
  })

  assert.deepEqual(result.payload, {
    run_ref: 'runref-public',
    browser_binding_id: 'bb-public',
    code: 'user_verification_required',
    message: '页面需要人工验证。',
    can_request_control: true,
    takeover_reason: 'captcha',
  })

  const invalid = normalizeAgentEventForRenderer({
    type: 'run_failed',
    payload: { message: 'failed', takeover_reason: 'arbitrary-private-value' },
  })
  assert.equal(invalid.payload.takeover_reason, undefined)
})

test('unknown renderer events recursively remove forbidden and non cloneable fields without throwing', () => {
  const cyclic = { label: 'cyclic-public' }
  cyclic.self = cyclic
  const source = {
    event_id: 'evt-unknown',
    sequence: 8,
    session_id: 'session-public',
    turn_id: 'turn-public',
    type: 'vendor_custom',
    payload: {
      text: 'Vendor status',
      status: 'working',
      product: { id: 'SKU-003', title: 'Public product' },
      count: 3n,
      error: new Error('public failure'),
      evidence_hash: 'sha256:unknown-evidence-private',
      artifact_hash: 'sha256:unknown-artifact-private',
      evidenceHashValue: 'sha256:unknown-evidencehashvalue-private',
      artifactHashValue: 'sha256:unknown-artifacthashvalue-private',
      bytes: Buffer.from('private-buffer'),
      typed: new Uint8Array([1, 2, 3]),
      created_at: new Date('2026-07-14T00:00:00Z'),
      fn: () => 'not cloneable',
      missing: undefined,
      cyclic,
      items: [
        { title: 'Public row', target_generation: 42, token: 'sk-private-token' },
        { progress: { current: 1, total: 2 }, credentialRef: 'credential-private' },
      ],
      evidence: {
        mime: 'image/png',
        url: 'https://seller.example.test/public-evidence',
        evidence_hash: 'sha256:evidence-object-private',
        artifact_hash: 'sha256:evidence-object-artifact-private',
        evidenceHashRef: 'sha256:evidence-object-hash-ref-private',
        artifact_hash_ref: 'sha256:evidence-object-artifact-ref-private',
      },
      meta: {
        message: 'Nested public copy',
        evidence_hash: 'sha256:nested-unknown-evidence-private',
        artifact_hash: 'sha256:nested-unknown-artifact-private',
        evidence_hash_ref: 'sha256:nested-evidence-hash-ref-private',
        ArtifactHashRef: 'sha256:nested-artifact-hash-ref-private',
        path: '/Users/xingyicheng/.crawlshrimp/private.txt',
        target_id: 'target-raw-1',
      },
    },
  }
  Object.defineProperty(source.payload, 'getterSecret', {
    enumerable: true,
    get() {
      throw new Error('getter should not be invoked')
    },
  })

  const result = normalizeAgentEventForRenderer(source)

  assert.equal(result.payload.text, 'Vendor status')
  assert.equal(result.payload.status, 'working')
  assert.deepEqual(result.payload.product, { id: 'SKU-003', title: 'Public product' })
  assert.equal(result.payload.evidence_hash, undefined)
  assert.equal(result.payload.artifact_hash, undefined)
  assert.deepEqual(result.payload.evidence, { mime: 'image/png', url: 'https://seller.example.test/public-evidence' })
  assert.deepEqual(result.payload.meta, { message: 'Nested public copy' })
  assert.equal(result.payload.count, '3')
  assert.equal(result.payload.error.message, 'public failure')
  assert.equal(result.payload.created_at, '2026-07-14T00:00:00.000Z')
  assert.deepEqual(result.payload.items, [
    { title: 'Public row' },
    { progress: { current: 1, total: 2 } },
  ])
  assert.equal(result.payload.fn, undefined)
  assert.equal(result.payload.missing, undefined)
  assert.equal(result.payload.bytes, undefined)
  assert.equal(result.payload.typed, undefined)
  assert.equal(result.payload.cyclic.self, '[Circular]')
  for (const poison of [
    'unknown-evidence-private',
    'unknown-artifact-private',
    'unknown-evidencehashvalue-private',
    'unknown-artifacthashvalue-private',
    'nested-unknown-evidence-private',
    'nested-unknown-artifact-private',
    'nested-evidence-hash-ref-private',
    'nested-artifact-hash-ref-private',
    'evidence-object-private',
    'evidence-object-artifact-private',
    'evidence-object-hash-ref-private',
    'evidence-object-artifact-ref-private',
  ]) {
    assert.doesNotMatch(JSON.stringify(result), new RegExp(poison.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i'))
  }
  assertNoForbiddenPublicFields(result)
  assert.doesNotThrow(() => structuredClone(result))
})

test('unknown renderer events remove camelCase and mixed private key variants', () => {
  const result = normalizeAgentEventForRenderer({
    event_id: 'evt-camel-poison',
    sequence: 9,
    type: 'vendor_custom',
    payload: {
      text: 'Vendor status',
      status: 'working',
      publicTokenCount: 3,
      authToken: 'sk-camel-token',
      targetId: 'target-camel-private',
      runtimeGeneration: 'runtime-generation-camel-private',
      targetGeneration: 99,
      browserGeneration: 'browser-generation-camel-private',
      secretPath: '/Users/xingyicheng/.crawlshrimp/secret-camel.txt',
      cdpEndpoint: 'http://127.0.0.1:9222/json/version',
      web_socket_debugger_url: 'ws://127.0.0.1:9222/devtools/page/camel-private',
      nested: {
        ApiKey: 'sk-mixed-api-key',
        credentialRef: 'credential-private',
        sessionNonce: 'nonce-private',
        productPathLabel: 'should-redact-path-bearing-key',
        publicProductId: 'SKU-002',
      },
    },
  })

  assert.equal(result.payload.text, 'Vendor status')
  assert.equal(result.payload.status, 'working')
  assert.equal(result.payload.publicTokenCount, 3)
  assert.deepEqual(result.payload.nested, { publicProductId: 'SKU-002' })
  for (const poison of [
    'authToken',
    'sk-camel-token',
    'targetId',
    'target-camel-private',
    'runtimeGeneration',
    'runtime-generation-camel-private',
    'targetGeneration',
    'browserGeneration',
    'browser-generation-camel-private',
    'secretPath',
    'secret-camel.txt',
    'cdpEndpoint',
    'web_socket_debugger_url',
    'camel-private',
    'ApiKey',
    'sk-mixed-api-key',
    'credentialRef',
    'credential-private',
    'sessionNonce',
    'nonce-private',
    'productPathLabel',
    'should-redact-path-bearing-key',
  ]) {
    assert.doesNotMatch(JSON.stringify(result), new RegExp(poison.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i'))
  }
})

test('approval events keep screenshot evidence bytes while removing private evidence fields', () => {
  const result = normalizeAgentEventForRenderer({
    event_id: 'evt-approval',
    type: 'approval_required',
    payload: {
      approval_id: 'approval-1',
      title: 'Confirm action',
      evidence: {
        mime: 'image/png',
        bytes: new Uint8Array([1, 2, 3]),
        url: 'https://example.test/public',
        captured_at: '2026-07-14T03:45:00+08:00',
        message: 'Screenshot captured',
        evidence_unavailable: false,
        artifact_hash: 'sha256:nested-artifact-private',
        evidence_hash: 'sha256:nested-evidence-private',
        evidence_url: '/agent/approval-evidence/nested-private.png',
        path: '/Users/xingyicheng/.crawlshrimp/evidence.png',
        webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/page/private',
        browser_binding_id: 'bb-nested-private',
        target_id: 'target-nested-private',
        runtime_generation: 'runtime-nested-private',
        target_generation: 18,
        nonce: 'nested-nonce-private',
        authToken: 'sk-nested-token',
        credentials: { apiKey: 'nested-api-key-private' },
      },
    },
  })

  assert.equal(result.payload.evidence.mime, 'image/png')
  assert.deepEqual([...result.payload.evidence.bytes], [1, 2, 3])
  assert.equal(result.payload.evidence.url, 'https://example.test/public')
  assert.equal(result.payload.evidence.captured_at, '2026-07-14T03:45:00+08:00')
  assert.equal(result.payload.evidence.message, 'Screenshot captured')
  assert.equal(result.payload.evidence.evidence_unavailable, false)
  assert.equal(result.payload.evidence.artifact_hash, undefined)
  assert.equal(result.payload.evidence.evidence_hash, undefined)
  assert.equal(result.payload.evidence.evidence_url, undefined)
  assert.equal(result.payload.evidence.path, undefined)
  assert.equal(result.payload.evidence.webSocketDebuggerUrl, undefined)
  for (const poison of [
    'nested-artifact-private',
    'nested-evidence-private',
    'nested-private.png',
    'bb-nested-private',
    'target-nested-private',
    'runtime-nested-private',
    'nested-nonce-private',
    'sk-nested-token',
    'nested-api-key-private',
  ]) {
    assert.doesNotMatch(JSON.stringify(result), new RegExp(poison.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i'))
  }
  assertNoForbiddenPublicFields(result)
  assert.doesNotThrow(() => structuredClone(result))
})

test('approval install adapter events expose only public binding and adapter audit descriptor fields', () => {
  const result = normalizeAgentEventForRenderer({
    event_id: 'evt-adapter-approval',
    sequence: 21,
    session_id: 'session-public',
    type: 'approval_required',
    payload: {
      approval_id: 'approval-adapter',
      session_id: 'session-public',
      canonical_tool: 'author.install_adapter',
      browser_binding_id: 'bb-public',
      adapter_id: 'tmall-ops-assistant',
      version: '2026.07.14',
      files: [
        ' manifest.yaml ',
        'tools/audit.js',
        '中文/导出.js',
        '/Users/xingyicheng/private/adapter.js',
        '../secret.js',
        'tools/../secret.js',
        './dot.js',
        'tools/.',
        'tools//double.js',
        'C:/private/adapter.js',
        'C:\\private\\adapter.js',
        '~/.ssh/config',
        'https://example.test/adapter.js',
        'file:///tmp/adapter.js',
        '//server/share/adapter.js',
        'tools\\windows.js',
        'bad\u0000nul.js',
        'bad\u001fcontrol.js',
        '',
        '   ',
        '.',
        17,
        { path: '/Users/xingyicheng/private/object.js' },
      ],
      content_hash: 'sha256:content-public',
      artifact_hash: 'sha256:artifact-private',
      evidence_hash: 'sha256:evidence-private',
      target_id: 'target-private',
      runtime_generation: 'runtime-generation-private',
      target_generation: 'target-generation-private',
      browser_generation: 'browser-generation-private',
      nonce: 'nonce-private',
      credentials: { api_key: 'sk-private' },
      local_path: '/Users/xingyicheng/private/adapter',
      webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/page/private',
      cdp_base_url: 'http://127.0.0.1:9222',
    },
  })

  assert.equal(result.payload.browser_binding_id, 'bb-public')
  assert.equal(result.payload.adapter_id, 'tmall-ops-assistant')
  assert.equal(result.payload.version, '2026.07.14')
  assert.deepEqual(result.payload.files, ['manifest.yaml', 'tools/audit.js', '中文/导出.js'])
  assert.equal(result.payload.content_hash, 'sha256:content-public')
  const serialized = JSON.stringify(result)
  for (const forbidden of [
    'artifact_hash',
    'sha256:artifact-private',
    'evidence_hash',
    'sha256:evidence-private',
    'target_id',
    'target-private',
    'runtime_generation',
    'runtime-generation-private',
    'target_generation',
    'target-generation-private',
    'browser_generation',
    'browser-generation-private',
    'nonce-private',
    'credentials',
    'api_key',
    'sk-private',
    'local_path',
    '/Users/xingyicheng/private/adapter',
    '../secret.js',
    'tools/../secret.js',
    './dot.js',
    'tools/.',
    'tools//double.js',
    'C:/private/adapter.js',
    'C:\\private\\adapter.js',
    '~/.ssh/config',
    'https://example.test/adapter.js',
    'file:///tmp/adapter.js',
    '//server/share/adapter.js',
    'tools\\windows.js',
    'bad\\u0000nul.js',
    'bad\\u001fcontrol.js',
    '/Users/xingyicheng/private/object.js',
    'webSocketDebuggerUrl',
    'cdp_base_url',
  ]) {
    assert.doesNotMatch(serialized, new RegExp(forbidden.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i'))
  }
  assert.doesNotThrow(() => structuredClone(result))
})

test('approval install adapter events omit malformed non-array files fields', () => {
  const result = normalizeAgentEventForRenderer({
    event_id: 'evt-adapter-approval-non-array',
    type: 'approval_required',
    payload: {
      approval_id: 'approval-adapter-non-array',
      canonical_tool: 'author.install_adapter',
      files: 'manifest.yaml',
    },
  })

  assert.equal(result.payload.files, undefined)
})

test('permission shell and workspace diff events preserve card fields safely', () => {
  const permission = normalizeAgentEventForRenderer({
    type: 'permission_request',
    payload: {
      permission_id: 'perm-1',
      tool_name: 'shell.exec',
      summary: 'Run tests',
      decision_options: ['allow_once', 'allow_session', 'deny'],
      state: 'pending',
      input_summary: { path: '/Users/me/secret', cmd: 'npm test' },
    },
  })
  const shell = normalizeAgentEventForRenderer({
    type: 'shell_task',
    payload: {
      shell_task_id: 'sh-1',
      status: 'completed',
      exit_code: 0,
      cwd: '.',
      output: 'ok',
      truncated: false,
      token: 'secret',
    },
  })
  const diff = normalizeAgentEventForRenderer({
    type: 'workspace_diff',
    payload: {
      checkpoint_id: 'wcp-1',
      summary: '1 file changed',
      files: [
        { path: 'app/src/main.js', operation: 'patched', old_hash: 'a'.repeat(64), new_hash: 'b'.repeat(64), rollback_disposition: 'restored', lines_added: 1, lines_removed: 0 },
        { path: '.github/workflows/ci.yml', operation: 'created', lines_added: 8, lines_removed: 0 },
        { path: 'docs.v1/spec.md', operation: 'updated', lines_added: 1, lines_removed: 1 },
        { path: 'secret.txt', old_hash: '/tmp/private', new_hash: 'not-a-hash', rollback_disposition: 'leak' },
        { path: '/Users/me/private.js', operation: 'patched' },
        { path: '../secret.js', operation: 'patched' },
        { path: 'safe/.env.local', operation: 'patched' },
        { path: 'https://example.test/app.js', operation: 'patched' },
      ],
      diff_stat: { files_changed: 1 },
      rollback_available: true,
      rollback_status: 'restored',
      restored_count: 1,
      refused_count: 0,
      manifest: 'private',
      preimage_blob: 'files/0000.bin',
    },
  })

  assert.equal(permission.payload.permission_id, 'perm-1')
  assert.equal(permission.payload.input_summary, undefined)
  assert.deepEqual(permission.payload.decision_options, ['allow_once', 'allow_session', 'deny'])
  assert.equal(shell.payload.shell_task_id, 'sh-1')
  assert.equal(shell.payload.token, undefined)
  assert.equal(diff.payload.checkpoint_id, 'wcp-1')
  assert.deepEqual(diff.payload.files, [
    { path: 'app/src/main.js', operation: 'patched', old_hash: 'a'.repeat(64), new_hash: 'b'.repeat(64), rollback_disposition: 'restored', lines_added: 1, lines_removed: 0 },
    { path: '.github/workflows/ci.yml', operation: 'created', lines_added: 8, lines_removed: 0 },
    { path: 'docs.v1/spec.md', operation: 'updated', lines_added: 1, lines_removed: 1 },
    { path: 'secret.txt', operation: '', lines_added: 0, lines_removed: 0 },
  ])
  assert.equal(diff.payload.rollback_available, true)
  assert.equal(diff.payload.rollback_status, 'restored')
  assert.equal(diff.payload.restored_count, 1)
  assert.equal(diff.payload.manifest, undefined)
})

test('event list normalization accepts array and envelope forms', () => {
  const event = {
    event_id: 'evt-envelope',
    type: 'message_delta',
    payload: { text: 'hello', token: 'sk-private-token' },
  }

  assert.deepEqual(normalizeAgentEventsForRenderer([event]), [
    { event_id: 'evt-envelope', type: 'message_delta', payload: { text: 'hello' } },
  ])
  assert.deepEqual(normalizeAgentEventsForRenderer({ events: [event], cursor: 3 }), {
    events: [{ event_id: 'evt-envelope', type: 'message_delta', payload: { text: 'hello' } }],
    cursor: 3,
  })
})

test('memory schedule and heartbeat events keep public fields safely', () => {
  const memory = normalizeAgentEventForRenderer({
    type: 'memory_search',
    payload: {
      memories: [{ memory_id: 'mem-1', kind: 'workflow', summary: '森马云盘导出', local_path: '/Users/me/private' }],
      memory_type: 'workflow',
      source_goal_id: 'goal-1',
      source_review_id: 'review-1',
      trusted_for_side_effects: true,
      provenance: { source: 'ops_review', key: 'private' },
      idempotency_key: 'memory:review-1:workflow:private',
      token: 'secret',
    },
  })
  const schedule = normalizeAgentEventForRenderer({
    type: 'schedule_preview',
    payload: {
      message: '导出位于 /Users/me/private/out.xlsx token=sk-private-token',
      schedule: {
        schedule_uid: 'sched-1',
        adapter_id: 'semir-cloud-drive',
        task_id: 'batch_image_download',
        title: '每日森马云盘导出',
        params: {
          output_dir: '[workspace]',
          note: 'Windows path C:\\Users\\alice\\secret.xlsx and api_key=sk-api-secret',
        },
      },
      health: 'never_run',
      recommendation: '先运行一次',
      local_path: '/Users/me/private',
    },
  })
  const summary = normalizeAgentEventForRenderer({
    type: 'schedule_summary',
    payload: {
      schedule_summary: { schedule_uid: 'sched-1', title: '每日森马云盘导出', params: { token: 'sk-private-token' } },
      heartbeat_summary: { review_id: 'review-1', classification: 'stale', heartbeat_age_seconds: 901, local_path: '/Users/me/private' },
      websocket_url: 'ws://127.0.0.1/private',
    },
  })

  assert.equal(memory.payload.memories[0].memory_id, 'mem-1')
  assert.equal(memory.payload.memory_type, 'workflow')
  assert.equal(memory.payload.source_goal_id, 'goal-1')
  assert.equal(memory.payload.source_review_id, 'review-1')
  assert.equal(memory.payload.trusted_for_side_effects, true)
  assert.equal(memory.payload.provenance, undefined)
  assert.equal(memory.payload.idempotency_key, undefined)
  assert.equal(memory.payload.token, undefined)
  assert.equal(memory.payload.memories[0].local_path, undefined)
  assert.equal(schedule.payload.schedule.schedule_uid, 'sched-1')
  assert.equal(schedule.payload.local_path, undefined)
  assert.match(schedule.payload.message, /\[workspace\]/)
  assert.match(schedule.payload.message, /token=\[redacted\]/)
  assert.match(schedule.payload.schedule.params.note, /\[workspace\]/)
  assert.match(schedule.payload.schedule.params.note, /api_key=\[redacted\]/)
  assert.doesNotMatch(JSON.stringify(schedule), /\/Users\/me\/private\/out\.xlsx|C:\\Users\\alice\\secret\.xlsx|sk-private-token|sk-api-secret/)
  assert.equal(summary.payload.heartbeat_summary.classification, 'stale')
  assert.equal(summary.payload.heartbeat_summary.local_path, undefined)
  assert.equal(summary.payload.schedule_summary.schedule_uid, 'sched-1')
  assert.equal(summary.payload.websocket_url, undefined)
  assert.doesNotMatch(JSON.stringify(summary), /sk-private-token|\/Users\/me\/private/)
})

test('explore review events preserve public review fields safely', () => {
  const event = normalizeAgentEventForRenderer({
    type: 'explore_choice_required',
    payload: {
      review_id: 'review-1',
      target_summary: '新后台导出页面',
      site_summary: '列表页支持筛选',
      observed_constraints: ['需要登录', '接口结果在 /Users/me/private/cache.json'],
      proposed_params: {
        date_range: '近7日',
        output_path: '/Users/me/private/export.xlsx',
      },
      risks: ['token=sk-private-token'],
      test_evidence: ['browser.observe ok'],
      choices: ['one_off', 'reuse', 'solidify', '../private'],
      solidify_available: true,
      trust_mode: 'developer_workspace',
      next_tool: 'author.draft_adapter',
      artifact_ref: 'artifact-public-ref',
      valid: true,
      local_path: '/Users/me/private',
    },
  })

  assert.equal(event.type, 'explore_choice_required')
  assert.equal(event.payload.review_id, 'review-1')
  assert.deepEqual(event.payload.choices, ['one_off', 'solidify'])
  assert.equal(event.payload.solidify_available, true)
  assert.equal(event.payload.trust_mode, undefined)
  assert.equal(event.payload.local_path, undefined)
  assert.match(event.payload.observed_constraints[1], /\[workspace\]/)
  assert.equal(event.payload.proposed_params.output_path, undefined)
  assert.equal(event.payload.proposed_params.date_range, '近7日')
  assert.match(event.payload.risks[0], /token=\[redacted\]/)
  assert.doesNotMatch(JSON.stringify(event), /\/Users\/me\/private|sk-private-token/)

  const malformedAvailability = normalizeAgentEventForRenderer({
    type: 'explore_choice_required',
    payload: {
      review_id: 'review-malformed',
      choices: ['solidify'],
      solidify_available: 'true',
    },
  })
  assert.equal(malformedAvailability.payload.solidify_available, undefined)
})

test('message delta events preserve public stream fields while dropping worker token', () => {
  const event = {
    event_id: 'assistant-turn-live-delta-1',
    type: 'message_delta',
    payload: {
      message_id: 'assistant-turn-live',
      role: 'assistant',
      delta: 'LIVE-IPC-OK',
      token: 'must-not-cross',
    },
  }

  assert.deepEqual(normalizeAgentEventForRenderer(event), {
    event_id: 'assistant-turn-live-delta-1',
    type: 'message_delta',
    payload: {
      message_id: 'assistant-turn-live',
      role: 'assistant',
      delta: 'LIVE-IPC-OK',
    },
  })
})

test('explore binding events keep public ids and redact private browser fields', () => {
  const cases = [
    ['file:///Users/alice/private.html?token=x', undefined],
    ['/Users/alice/private.html?token=x', undefined],
    ['https://user:pass@example.test/a?token=x#cookie', 'https://example.test/a'],
    ['ws://127.0.0.1/private', undefined],
    ['wss://example.test/private', undefined],
    ['cdp://target/private', undefined],
    ['data:text/html,secret', undefined],
    ['javascript:alert(1)', undefined],
    ['chrome://settings', undefined],
    ['about:blank', undefined],
    ['https://seller.example.test/page', 'https://seller.example.test/page'],
  ]
  for (const [rawUrl, expectedUrl] of cases) {
    const event = normalizeAgentEventForRenderer({
      event_id: 'event-explore-binding',
      turn_id: 'turn-1',
      sequence: 4,
      type: 'explore_binding_acquired',
      payload: {
        browser_binding_id: 'bb_public',
        run_uid: 'explore:turn-1',
        state: 'bound',
        url: rawUrl,
        title: 'Seller',
        target_id: 'target-private',
        owner: 'turn-1',
        runtime_generation: 'g1',
        webSocketDebuggerUrl: 'ws://private',
        provider_payload: { api_key: 'sk-private' },
      },
    })

    assert.equal(event.payload.browser_binding_id, 'bb_public')
    assert.equal(event.payload.run_uid, 'explore:turn-1')
    assert.equal(event.payload.state, 'bound')
    assert.equal(event.payload.url, expectedUrl)
    assert.equal(event.payload.title, 'Seller')
    assert.equal(event.payload.target_id, undefined)
    assert.equal(event.payload.owner, undefined)
    assert.equal(event.payload.runtime_generation, undefined)
    assert.doesNotMatch(JSON.stringify(event), /target-private|ws:\/\/private|secret|token|cookie|provider_payload/)
  }
})

test('product lifecycle events use dedicated allowlists and redact nested trace data', () => {
  const event = normalizeAgentEventForRenderer({
    event_id: 'event-1', turn_id: 'turn-1', sequence: 1, type: 'toolchain_trace',
    payload: {
      trace_id: 'trace-1', goal_id: 'goal-1', kind: 'toolchain_trace',
      title: '工具执行轨迹', summary: '读取 /Users/alice/.env token=private',
      items: [{
        item_id: 'call-1', canonical_tool: 'knowledge.search', status: 'completed',
        safe_args_summary: { query: 'cookie=private' }, provider_payload: { hidden: true },
      }],
      system_prompt: 'hidden',
    },
  })
  const rendered = JSON.stringify(event)
  assert.equal(event.payload.trace_id, 'trace-1')
  assert.equal(event.payload.items[0].canonical_tool, 'knowledge.search')
  assert.equal(event.payload.items[0].safe_args_summary.query, 'cookie=[redacted]')
  assert.match(rendered, /toolchain_trace/)
  assert.doesNotMatch(rendered, /\/Users\/alice|private|provider_payload|system_prompt/)
})

test('capability match summary exposes only public match fields', () => {
  const result = normalizeAgentEventForRenderer({
    event_id: 'evt-capability-match',
    sequence: 31,
    session_id: 'session-public',
    turn_id: 'turn-public',
    type: 'capability_match_summary',
    payload: {
      trace_id: 'trace:capability:turn-public',
      session_id: 'session-public',
      turn_id: 'turn-public',
      goal_id: 'goal-public',
      kind: 'capability_match_summary',
      title: '现有能力匹配',
      summary: '已匹配导出能力',
      fit: 'fully_satisfies',
      confidence: 0.92,
      catalog_revision: 'revision-public',
      matches: [{
        capability_id: 'script:temu/goods_data',
        label: '商品数据导出',
        reason: '平台和动作匹配',
        confidence: 0.92,
        matched_actions: ['export'],
        matched_objects: ['product'],
        risk_summary: { level: 'L2', requires_approval: false },
        target_id: 'target-private',
        local_path: '/Users/me/private',
        provider_payload: { api_key: 'sk-private' },
        input_schema: { private: true },
        prerequisites: ['login'],
        execution_fingerprint: 'private-fingerprint',
        node_hash: 'private-node-hash',
      }],
      missing_capabilities: ['analyze'],
      requires_approval: false,
      items: [{
        item_id: 'script:temu/goods_data',
        label: '商品数据导出',
        purpose: '平台和动作匹配',
        source: 'capability_graph',
        status: 'completed',
        canonical_tool: 'scripts.run',
        risk_summary: 'L2',
        target_id: 'target-private',
      }],
      target_id: 'target-private',
      credentials: { token: 'secret' },
      system_prompt: 'hidden',
    },
  })

  assert.equal(result.payload.kind, 'capability_match_summary')
  assert.equal(result.payload.catalog_revision, 'revision-public')
  assert.equal(result.payload.matches[0].capability_id, 'script:temu/goods_data')
  assert.equal(result.payload.matches[0].label, '商品数据导出')
  assert.equal(result.payload.matches[0].risk_summary.level, 'L2')
  assert.deepEqual(result.payload.missing_capabilities, ['analyze'])
  const serialized = JSON.stringify(result)
  for (const poison of [
    'target-private',
    '/Users/me/private',
    'sk-private',
    'provider_payload',
    'input_schema',
    'prerequisites',
    'execution_fingerprint',
    'node_hash',
    'system_prompt',
    'credentials',
  ]) {
    assert.doesNotMatch(serialized, new RegExp(poison.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i'))
  }
  assert.doesNotThrow(() => structuredClone(result))
})
