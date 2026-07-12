const test = require('node:test')
const assert = require('node:assert/strict')

const { createLifecycleController } = require('./lifecycleController')

test('macOS window-all-closed keeps backend running for dock reactivation', () => {
  const events = []
  const controller = createLifecycleController({
    platform: 'darwin',
    stopBackend: () => events.push('stop-backend'),
    quitApp: () => events.push('quit'),
  })

  controller.handleWindowAllClosed()

  assert.deepEqual(events, [])
})

test('non-mac window-all-closed starts app quit instead of directly killing backend', () => {
  const events = []
  const controller = createLifecycleController({
    platform: 'win32',
    stopBackend: () => events.push('stop-backend'),
    quitApp: () => events.push('quit'),
  })

  controller.handleWindowAllClosed()

  assert.deepEqual(events, ['quit'])
})

test('before-quit cancels quit when active tasks exist and user chooses to continue running', async () => {
  const events = []
  const prevented = []
  const controller = createLifecycleController({
    getActiveTasks: async () => ({
      active: true,
      tasks: [{ jid: 'demo::task', status: 'running', records: 3 }],
    }),
    confirmQuitWithActiveTasks: async () => false,
    onQuitCanceled: async () => events.push('restore-window'),
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  await controller.handleBeforeQuit({
    preventDefault: () => prevented.push(true),
  })

  assert.deepEqual(prevented, [true])
  assert.deepEqual(events, ['restore-window'])
})

test('before-quit keeps running when active task query fails and user does not force quit', async () => {
  const events = []
  const prevented = []
  const controller = createLifecycleController({
    getActiveTasks: async () => {
      events.push('get-active')
      throw new Error('backend unavailable')
    },
    confirmQuitWithActiveTasks: async (tasks, state) => {
      events.push(`confirm:${tasks.length}:${state?.reason || 'known'}`)
      return false
    },
    onQuitCanceled: async () => events.push('restore-window'),
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  const result = await controller.handleBeforeQuit({
    preventDefault: () => prevented.push(true),
  })

  assert.equal(result, false)
  assert.deepEqual(prevented, [true])
  assert.deepEqual(events, ['get-active', 'confirm:0:query-failed', 'restore-window'])
})

test('before-quit treats unknown active task state as requiring explicit force quit', async () => {
  const events = []
  const controller = createLifecycleController({
    getActiveTasks: async () => {
      events.push('get-active')
      return { active: 'unknown', tasks: [], reason: 'backend-not-ready' }
    },
    confirmQuitWithActiveTasks: async (tasks, state) => {
      events.push(`confirm:${tasks.length}:${state.reason}`)
      return true
    },
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  const result = await controller.handleBeforeQuit()

  assert.equal(result, true)
  assert.deepEqual(events, ['get-active', 'confirm:0:backend-not-ready', 'stop-backend', 'stop-chrome', 'quit'])
})

test('before-quit waits for graceful shutdown when user confirms active task stop', async () => {
  const events = []
  const prevented = []
  const controller = createLifecycleController({
    getActiveTasks: async () => ({
      active: true,
      tasks: [{ jid: 'demo::task', status: 'running', records: 3 }],
    }),
    confirmQuitWithActiveTasks: async (tasks) => {
      events.push(`confirm:${tasks.length}`)
      return true
    },
    requestStopActiveTasks: async (tasks) => events.push(`request-stop:${tasks.length}`),
    waitForNoActiveTasks: async () => events.push('wait-no-active'),
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  await controller.handleBeforeQuit({
    preventDefault: () => prevented.push(true),
  })

  assert.deepEqual(prevented, [true])
  assert.deepEqual(events, [
    'confirm:1',
    'request-stop:1',
    'wait-no-active',
    'stop-backend',
    'stop-chrome',
    'quit',
  ])
})

test('before-quit keeps running when confirmed active task drain cannot be verified', async () => {
  const events = []
  const controller = createLifecycleController({
    getActiveTasks: async () => ({
      active: true,
      tasks: [{ jid: 'demo::task', status: 'running', records: 3 }],
    }),
    confirmQuitWithActiveTasks: async (tasks, state) => {
      events.push(`confirm:${tasks.length}:${state?.reason || 'active'}`)
      return state?.reason !== 'drain-unknown'
    },
    requestStopActiveTasks: async (tasks) => events.push(`request-stop:${tasks.length}`),
    waitForNoActiveTasks: async () => {
      events.push('wait-no-active')
      return { active: 'unknown', tasks: [], reason: 'drain-unknown' }
    },
    onQuitCanceled: async () => events.push('restore-window'),
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  const result = await controller.handleBeforeQuit()

  assert.equal(result, false)
  assert.deepEqual(events, [
    'confirm:1:active',
    'request-stop:1',
    'wait-no-active',
    'confirm:1:drain-unknown',
    'restore-window',
  ])
})

test('before-quit stops managed processes without prompting when no tasks are active', async () => {
  const events = []
  const prevented = []
  const controller = createLifecycleController({
    getActiveTasks: async () => ({ active: false, tasks: [] }),
    confirmQuitWithActiveTasks: async () => events.push('confirm'),
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  await controller.handleBeforeQuit({
    preventDefault: () => prevented.push(true),
  })

  assert.deepEqual(prevented, [true])
  assert.deepEqual(events, ['stop-backend', 'stop-chrome', 'quit'])
})

test('before-quit allows the confirmed second quit event through', async () => {
  const events = []
  const prevented = []
  const controller = createLifecycleController({
    getActiveTasks: async () => ({ active: false, tasks: [] }),
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  await controller.handleBeforeQuit({
    preventDefault: () => prevented.push('first'),
  })
  const second = await controller.handleBeforeQuit({
    preventDefault: () => prevented.push('second'),
  })

  assert.equal(second, true)
  assert.deepEqual(prevented, ['first'])
  assert.deepEqual(events, ['stop-backend', 'stop-chrome', 'quit'])
})

test('before-quit waits for quit-cancel recovery hooks to settle', async () => {
  const events = []
  let releaseRecovery
  const recovery = new Promise(resolve => { releaseRecovery = resolve })
  const controller = createLifecycleController({
    getActiveTasks: async () => ({
      active: true,
      tasks: [{ jid: 'demo::task', status: 'running', records: 3 }],
    }),
    confirmQuitWithActiveTasks: async () => false,
    onQuitCanceled: async () => {
      events.push('recovery-started')
      await recovery
      events.push('recovery-finished')
    },
    quitApp: () => events.push('quit'),
  })

  const beforeQuit = controller.handleBeforeQuit({
    preventDefault: () => events.push('prevented'),
  })

  for (let i = 0; i < 5 && !events.includes('recovery-started'); i++) {
    await Promise.resolve()
  }
  assert.deepEqual(events, ['prevented', 'recovery-started'])
  releaseRecovery()
  await beforeQuit

  assert.deepEqual(events, ['prevented', 'recovery-started', 'recovery-finished'])
})

test('updater cleanup never asks to stop active tasks', async () => {
  const events = []
  const controller = createLifecycleController({
    getActiveTasks: async () => { events.push('get-active'); return { active: true, tasks: [{}] } },
    confirmQuitWithActiveTasks: async () => events.push('confirm'),
    requestStopActiveTasks: async () => events.push('stop-tasks'),
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
  })

  await controller.prepareForUpdateInstall()

  assert.deepEqual(events, ['stop-chrome', 'stop-backend'])
})

test('updater cleanup acquires install drain before stopping managed runtimes', async () => {
  const events = []
  const controller = createLifecycleController({
    prepareInstallRuntime: async () => {
      events.push('prepare-drain')
      return 'drain-token'
    },
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
  })

  const prepared = await controller.prepareForUpdateInstall()

  assert.equal(prepared, true)
  assert.deepEqual(events, ['prepare-drain', 'stop-chrome', 'stop-backend'])
})

test('updater cleanup releases install drain when managed runtime stop fails', async () => {
  const events = []
  const controller = createLifecycleController({
    prepareInstallRuntime: async () => {
      events.push('prepare-drain')
      return 'drain-token'
    },
    releaseInstallRuntime: async token => events.push(`release-drain:${token}`),
    stopManagedChrome: async () => {
      events.push('stop-chrome')
      return { stopped: false, reason: 'kill-failed' }
    },
    stopBackend: async () => events.push('stop-backend'),
  })

  await assert.rejects(
    () => controller.prepareForUpdateInstall(),
    /kill-failed/
  )

  assert.deepEqual(events, ['prepare-drain', 'stop-chrome', 'release-drain:drain-token'])
})

test('updater cleanup lets the next before-quit pass without duplicate cleanup', async () => {
  const events = []
  const prevented = []
  const controller = createLifecycleController({
    getActiveTasks: async () => { events.push('get-active'); return { active: true, tasks: [{}] } },
    confirmQuitWithActiveTasks: async () => events.push('confirm'),
    requestStopActiveTasks: async () => events.push('stop-tasks'),
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  const prepared = await controller.prepareForUpdateInstall()
  const beforeQuit = await controller.handleBeforeQuit({
    preventDefault: () => prevented.push('prevented'),
  })

  assert.equal(prepared, true)
  assert.equal(beforeQuit, true)
  assert.deepEqual(prevented, [])
  assert.deepEqual(events, ['stop-chrome', 'stop-backend'])
})

for (const reason of ['kill-failed', 'exit-timeout']) {
  test(`updater cleanup rejects when managed Chrome stop reports ${reason}`, async () => {
    const events = []
    const controller = createLifecycleController({
      stopBackend: async () => events.push('stop-backend'),
      stopManagedChrome: async () => {
        events.push(`stop-chrome:${reason}`)
        return { stopped: false, reason }
      },
      quitApp: () => events.push('quit'),
    })

    await assert.rejects(
      () => controller.prepareForUpdateInstall(),
      new RegExp(reason)
    )
    const beforeQuit = await controller.handleBeforeQuit()

    assert.equal(beforeQuit, true)
    assert.deepEqual(events, [
      `stop-chrome:${reason}`,
      'stop-backend',
      `stop-chrome:${reason}`,
      'quit',
    ])
  })
}

for (const reason of ['already-exited', 'pid-identity-mismatch']) {
  test(`updater cleanup treats managed Chrome ${reason} as safe`, async () => {
    const events = []
    const controller = createLifecycleController({
      stopBackend: async () => events.push('stop-backend'),
      stopManagedChrome: async () => {
        events.push(`stop-chrome:${reason}`)
        return { stopped: false, reason }
      },
      quitApp: () => events.push('quit'),
    })

    const prepared = await controller.prepareForUpdateInstall()
    const beforeQuit = await controller.handleBeforeQuit()

    assert.equal(prepared, true)
    assert.equal(beforeQuit, true)
    assert.deepEqual(events, [`stop-chrome:${reason}`, 'stop-backend'])
  })
}

test('updater cleanup failure resets shutdown state for a later normal quit', async () => {
  const events = []
  let backendStops = 0
  const controller = createLifecycleController({
    getActiveTasks: async () => { events.push('get-active'); return { active: false, tasks: [] } },
    stopBackend: async () => {
      backendStops += 1
      events.push('stop-backend')
      if (backendStops === 1) throw new Error('backend stop failed')
    },
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  await assert.rejects(
    () => controller.prepareForUpdateInstall(),
    /backend stop failed/
  )
  await controller.handleBeforeQuit()

  assert.deepEqual(events, ['stop-chrome', 'stop-backend', 'get-active', 'stop-backend', 'stop-chrome', 'quit'])
})

test('update-install recovery reset does not reopen a normal confirmed quit', async () => {
  const events = []
  const prevented = []
  const controller = createLifecycleController({
    getActiveTasks: async () => ({ active: false, tasks: [] }),
    stopBackend: async () => events.push('stop-backend'),
    stopManagedChrome: async () => events.push('stop-chrome'),
    quitApp: () => events.push('quit'),
  })

  await controller.handleBeforeQuit({
    preventDefault: () => prevented.push('first'),
  })
  const reset = controller.recoverFromUpdateInstallFailure()
  const second = await controller.handleBeforeQuit({
    preventDefault: () => prevented.push('second'),
  })

  assert.equal(reset, false)
  assert.equal(second, true)
  assert.deepEqual(prevented, ['first'])
  assert.deepEqual(events, ['stop-backend', 'stop-chrome', 'quit'])
})
