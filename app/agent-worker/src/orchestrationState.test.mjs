import test from 'node:test'
import assert from 'node:assert/strict'

import {
  canAutoContinueExecute,
  createOrchestrationState,
  didInspect,
  didRun,
  hasSearchResult,
  reduceOrchestrationState,
  shouldForceToolChoice,
} from './orchestrationState.mjs'

test('orchestration reducer advances search inspect run without mutating prior states', () => {
  const initial = createOrchestrationState()
  const searchedTool = reduceOrchestrationState(initial, {
    type: 'tool_completed',
    toolCallId: 'search-1',
    name: 'scripts_search',
    result: { items: [] },
  })
  const searched = reduceOrchestrationState(searchedTool, {
    type: 'search_recorded',
    result: { search_token: 'token-1' },
    searchToken: 'token-1',
    capabilityFit: { fit: 'fully_satisfies' },
  })
  const inspected = reduceOrchestrationState(searched, {
    type: 'tool_completed',
    toolCallId: 'inspect-1',
    name: 'scripts_inspect',
    result: { capability_ref: 'cap-1' },
  })
  const ran = reduceOrchestrationState(inspected, {
    type: 'tool_completed',
    toolCallId: 'run-1',
    name: 'scripts_run',
    result: { status: 'completed' },
  })

  assert.equal(initial.phase, 'idle')
  assert.equal(initial.toolRounds, 0)
  assert.deepEqual(initial.toolResults, [])
  assert.equal(searched.phase, 'searched')
  assert.equal(searched.lastSearchToken, 'token-1')
  assert.equal(searched.lastCapabilityFit.fit, 'fully_satisfies')
  assert.equal(inspected.phase, 'inspected')
  assert.equal(didInspect(inspected), true)
  assert.equal(ran.phase, 'ran')
  assert.equal(ran.toolRounds, 3)
  assert.equal(ran.toolResults.length, 3)
  assert.equal(didRun(ran), true)
})

test('later search evidence updates without regressing a completed run phase', () => {
  let state = createOrchestrationState()
  state = reduceOrchestrationState(state, {
    type: 'tool_completed', toolCallId: 'run-1', name: 'scripts.run', result: {},
  })
  state = reduceOrchestrationState(state, {
    type: 'tool_completed', toolCallId: 'search-2', name: 'scripts.search', result: {},
  })
  state = reduceOrchestrationState(state, {
    type: 'search_recorded', result: { search_token: 'new-token' }, searchToken: 'new-token', capabilityFit: null,
  })

  assert.equal(state.phase, 'ran')
  assert.equal(state.lastSearchToken, 'new-token')
  assert.equal(didRun(state), true)
})

test('continuation selectors fail closed for incomplete prerequisites and limits', () => {
  const idle = createOrchestrationState()
  const searched = reduceOrchestrationState(idle, {
    type: 'search_recorded',
    result: { search_token: 'token-1' },
    searchToken: 'token-1',
    capabilityFit: { fit: 'fully_satisfies' },
  })

  assert.equal(hasSearchResult(idle), false)
  assert.equal(hasSearchResult(searched), true)
  assert.equal(canAutoContinueExecute(searched, { executeIntent: false }), false)
  assert.equal(canAutoContinueExecute(searched, { executeIntent: true, aborted: true }), false)
  assert.equal(canAutoContinueExecute(searched, { executeIntent: true }), true)
  assert.equal(shouldForceToolChoice(searched, { executeIntent: true, hasTools: false }), false)
  assert.equal(shouldForceToolChoice(searched, { executeIntent: true, hasTools: true }), true)

  const limited = { ...searched, toolRounds: 12 }
  assert.equal(canAutoContinueExecute(limited, { executeIntent: true, limit: 12 }), false)

  const ran = reduceOrchestrationState(searched, {
    type: 'tool_completed', toolCallId: 'run-1', name: 'scripts_run', result: {},
  })
  assert.equal(canAutoContinueExecute(ran, { executeIntent: true }), false)
})

test('unknown orchestration actions are rejected', () => {
  assert.throws(
    () => reduceOrchestrationState(createOrchestrationState(), { type: 'execute_nudge' }),
    /unknown orchestration action/,
  )
})

test('hydrated continuation state marks completed run and blocks implicit rerun', () => {
  const state = createOrchestrationState({
    parent_goal_id: 'goal:parent',
    completed_steps: ['scripts.run'],
    output_refs: ['outref-parent'],
  })

  assert.equal(didRun(state), true)
  assert.equal(canAutoContinueExecute(state, { executeIntent: true }), false)
  assert.deepEqual(state.outputRefs, ['outref-parent'])

  const reduced = reduceOrchestrationState(state, {
    type: 'search_recorded',
    result: { search_token: 'later' },
    searchToken: 'later',
    capabilityFit: null,
  })
  assert.equal(reduced.phase, 'ran')
  assert.equal(didRun(reduced), true)
})

test('malformed continuation state fails closed for auto execution', () => {
  const state = createOrchestrationState({
    parent_goal_id: 'goal:parent',
    completed_steps: 'scripts.run',
    output_refs: ['/Users/alice/export.xlsx'],
  })

  assert.equal(state.blockedResume, true)
  assert.equal(didRun(state), true)
  assert.deepEqual(state.outputRefs, [])
  assert.equal(canAutoContinueExecute(state, { executeIntent: true }), false)
})
