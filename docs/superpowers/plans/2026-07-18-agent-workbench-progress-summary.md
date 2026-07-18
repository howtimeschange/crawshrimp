# Agent Workbench Compact Progress Summary Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace repetitive lifecycle cards in the Agent Workbench with a collapsed, one-line running summary while preserving action-required and result cards.

**Architecture:** `AgentThread.vue` groups adjacent low-signal lifecycle DTOs (`goal`, `plan`, and `trace`) into a `progress` row. `AgentProgressSummary.vue` derives a public, user-readable latest status and safely renders the grouped history only when expanded. Interactive and terminal-result rows remain in the existing timeline untouched.

**Tech Stack:** Vue 3 `<script setup>`, existing scoped CSS, Node built-in test runner.

## Global Constraints

- Never expose private reasoning or private runtime fields; `reasoning_summary` is a public progress label only.
- Default presentation is one collapsed, single-line summary with a horizontal marquee for overflowing status text.
- Preserve chronology and existing behavior for messages, approvals, permissions, Explore review, shell tasks, diffs, schedules, heartbeats, results, and attachments.
- Do not modify the two user-owned untracked handoff documents.

---

### Task 1: Progress-summary component

**Files:**
- Create: `app/src/renderer/components/AgentProgressSummary.vue`
- Create: `app/src/renderer/components/AgentProgressSummary.test.js`

**Interfaces:**
- Consumes: `items: Array<{ id: string, eventType: string, payload: { value?: object } }>` and `active: boolean`.
- Produces: a locally expandable `<section class="agent-progress-summary">` whose latest non-empty public `title`, `summary`, or detail is rendered in `.agent-progress-copy`.

- [x] **Step 1: Write the failing component-contract test**

```js
test('progress summary is collapsed by default and exposes a public live status', () => {
  assert.match(source, /const expanded = ref\(false\)/)
  assert.match(source, /class="agent-progress-copy"/)
  assert.match(source, /动画|animation|marquee/)
})

test('progress summary reads only public lifecycle DTO fields', () => {
  assert.doesNotMatch(source, /browser_binding_id|credential|token|websocket|runtime_generation/i)
})
```

- [x] **Step 2: Run the test to verify RED**

Run: `node --test app/src/renderer/components/AgentProgressSummary.test.js`

Expected: FAIL because `AgentProgressSummary.vue` does not exist.

- [x] **Step 3: Implement the minimal component**

```vue
<section class="agent-progress-summary" :class="{ active }">
  <button type="button" class="agent-progress-toggle" :aria-expanded="expanded" @click="expanded = !expanded">
    <span class="agent-progress-indicator"></span>
    <span class="agent-progress-copy">{{ latestStatus }}</span>
    <span class="agent-progress-meta">过程详情 {{ items.length }}</span>
  </button>
  <ol v-if="expanded" class="agent-progress-details">...</ol>
</section>
```

Derive `latestStatus` from the last non-empty public lifecycle title/summary/detail, clamp text to 600 characters, and animate only an overflowing copy element. Do not emit turn-control events.

- [x] **Step 4: Run the component test to verify GREEN**

Run: `node --test app/src/renderer/components/AgentProgressSummary.test.js`

Expected: PASS with 2 tests.

- [x] **Step 5: Commit**

```bash
git add app/src/renderer/components/AgentProgressSummary.vue app/src/renderer/components/AgentProgressSummary.test.js
git commit -m "feat(agent): add compact progress summary"
```

### Task 2: Timeline aggregation and key-card preservation

**Files:**
- Modify: `app/src/renderer/components/AgentThread.vue`
- Modify: `app/src/renderer/components/AgentThread.source.test.js`

**Interfaces:**
- Consumes: visible timeline rows from `timelineItems`.
- Produces: `progress` rows containing adjacent `goal`, `plan`, and `trace` items; all other visible item kinds retain their existing shape and order.

- [x] **Step 1: Write the failing aggregation contract test**

```js
test('AgentThread groups lifecycle rows into one compact progress summary', () => {
  assert.match(source, /AgentProgressSummary/)
  assert.match(source, /groupTimelineItems/)
  assert.match(source, /\['goal', 'plan', 'trace'\]/)
})

test('AgentThread keeps action-required rows out of progress summaries', () => {
  assert.match(source, /approval_required/)
  assert.match(source, /AgentInlineScheduleCard/)
  assert.match(source, /AgentInlineHeartbeatCard/)
})
```

- [x] **Step 2: Run the test to verify RED**

Run: `node --test app/src/renderer/components/AgentThread.source.test.js`

Expected: FAIL because the progress component and grouping helper are absent.

- [x] **Step 3: Implement minimal grouping**

```js
const timelineItems = computed(() => groupTimelineItems(rawTimelineItems.value))

function groupTimelineItems(items) {
  const rows = []
  let buffer = []
  const flush = () => {
    if (buffer.length) rows.push({ id: `progress-${buffer[0].id}`, kind: 'progress', eventType: 'progress', payload: { items: buffer } })
    buffer = []
  }
  for (const item of items) {
    if (['goal', 'plan', 'trace'].includes(item.kind)) buffer.push(item)
    else { flush(); rows.push(item) }
  }
  flush()
  return rows
}
```

Render `AgentProgressSummary` for `item.kind === 'progress'`; pass `active` when the session has a non-terminal run status. Remove the direct default renders/imports for goal, plan, and trace cards.

- [x] **Step 4: Run focused tests to verify GREEN**

Run: `node --test app/src/renderer/components/AgentProgressSummary.test.js app/src/renderer/components/AgentThread.source.test.js app/src/renderer/components/AgentThread.resultFiles.test.js`

Expected: PASS with no failed tests.

- [x] **Step 5: Commit**

```bash
git add app/src/renderer/components/AgentThread.vue app/src/renderer/components/AgentThread.source.test.js
git commit -m "feat(agent): collapse lifecycle timeline details"
```

### Task 3: Full regression and Electron validation

**Files:**
- Verify only: `app/src/renderer/components/AgentProgressSummary.vue`
- Verify only: `app/src/renderer/components/AgentThread.vue`

**Interfaces:**
- Uses the existing Vite hot-reload Electron session on port `5174` and source backend on port `18865`.

- [x] **Step 1: Run app regression suite**

Run: `npm --prefix app test`

Expected: exit 0 with no failed tests.

- [x] **Step 2: Build the renderer**

Run: `npm --prefix app run vite:build`

Expected: Vite build exits 0.

- [x] **Step 3: Verify Electron UI**

Open the existing Agent Workbench session. Confirm lifecycle output is one default-collapsed “过程详情” summary with a single-line status; expand it and confirm historical details appear. Confirm Task Center navigation and the composer still render.

- [x] **Step 4: Verify worktree**

Run: `git diff --check && git status --short --branch`

Expected: no whitespace errors; only the two protected user-owned untracked documents remain outside committed changes.

- [x] **Step 5: Commit implementation closeout**

```bash
git add app/src/renderer/components/AgentProgressSummary.vue app/src/renderer/components/AgentProgressSummary.test.js app/src/renderer/components/AgentThread.vue app/src/renderer/components/AgentThread.source.test.js
git commit -m "feat(agent): streamline workbench lifecycle display"
```
