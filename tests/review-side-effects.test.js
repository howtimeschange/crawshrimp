'use strict'

const assert = require('node:assert/strict')
const fs = require('node:fs')
const { tmpdir } = require('node:os')
const path = require('node:path')
const { spawnSync } = require('node:child_process')
const test = require('node:test')

const root = path.resolve(__dirname, '..')
for (const [tool, example] of [['bailian', 'happyhorse-t2v'], ['seedance', 'seedance2-tea']]) {
  test(tool + ' validates all waits before POST and identifies already created jobs', () => {
    const base = path.join(root, 'integrations', tool + 'CLI')
    const mock = `
      globalThis.fetch = async (url, init) => {
        console.log("MOCK", init.method)
        if (init.method !== 'POST') return new Response('{"error":"poll failed"}', {status:400})
        return new Response(JSON.stringify({id:'test-id',output:{task_id:'test-id'}}))
      }
      const script = process.argv[1]
      process.argv = [process.execPath, script, "submit", process.argv[2], "--wait", ...process.argv.slice(3)]
      await import(require('node:url').pathToFileURL(script))
    `
    const run = (...args) => spawnSync(process.execPath,
      ['-e', '(async()=>{' + mock + '})()', path.join(base, 'bin', tool + '.js'), path.join(base, 'examples', example + '.json'), ...args],
      { cwd: tmpdir(), timeout: 12000, env: { SEEDANCE_BASE_URL: 'https://example.invalid', BAILIAN_BASE_URL: 'https://example.invalid', SEEDANCE_API_KEY: 'test', DASHSCOPE_API_KEY: 'test' }, encoding: 'utf8' })
    for (const invalid of ['oops', '0', '-1', 'Infinity', '1e308']) {
      for (const option of ['--interval', '--timeout']) {
        const result = run(option, invalid)
        assert.equal(result.status, 1, result.stderr)
        assert.match(result.stderr, /positive numbers/)
        assert.doesNotMatch(result.stdout, /MOCK/)
      }
    }
    const created = run('--timeout', '2', '--interval', '0.01')
    assert.equal(created.status, 1, created.stderr)
    assert.equal(created.stdout.match(/MOCK POST/g)?.length, 1)
    assert.match(created.stderr, /get test-id before resubmitting/)
  })
}

test('rolling publication keeps the previous installer usable through interrupted uploads and retries', {skip: process.platform === 'win32'}, () => {
  const workflow = fs.readFileSync(path.join(root, '.github/workflows/build-desktop.yml'), 'utf8')
  const start = workflow.indexOf('          if gh release view desktop-latest')
  const end = workflow.indexOf('          previous_tag_sha=', start)
  assert.ok(start > 0 && end > start)
  const publish = workflow.slice(start, end).replace(/^ {10}/gm, '')
  const bash = `
set -euo pipefail
shopt -s nullglob
APP_VERSION=2
bridge_assets=(new.zip latest.yml latest-mac.yml)
printf '%s\\n' "\${bridge_assets[@]}" | sort > expected-bridge-assets.txt
check_pointers() { :; }
gh() {
  local action=$2
  shift 3
  case "$action" in
    view) ls remote ;;
    upload)
      for file in "$@"; do
        [[ "$file" != --clobber ]] || continue
        if [[ "$file" == "$FAIL" ]]; then rm -f "remote/$file"; return 1; fi
        cp "$file" remote/
      done ;;
    download)
      [[ "$1" == --pattern ]]
      if [[ "$3" == --dir ]]; then cp "remote/$2" "$4/"; else cat "remote/$2"; fi ;;
    edit) : ;;
    delete-asset) rm "remote/$1" ;;
    *) return 42 ;;
  esac
}
` + publish
  for (const fail of ['new.zip', 'latest.yml', 'latest-mac.yml', 'corrupt', '']) {
    const cwd = fs.mkdtempSync(path.join(tmpdir(), 'cs-release-test-'))
    try {
      const remote = path.join(cwd, 'remote')
      fs.mkdirSync(remote)
      fs.writeFileSync(path.join(cwd, 'new.zip'), 'new')
      fs.writeFileSync(path.join(remote, 'old.zip'), 'old')
      if (fail === 'corrupt') fs.writeFileSync(path.join(remote, 'new.zip'), 'truncated')
      for (const name of ['latest.yml', 'latest-mac.yml']) {
        fs.writeFileSync(path.join(cwd, name), 'new.zip')
        fs.writeFileSync(path.join(remote, name), 'old.zip')
      }
      const run = spawnSync('bash', ['-c', bash], { cwd, env: { PATH: process.env.PATH, FAIL: fail }, encoding: 'utf8' })
      assert.equal(run.status === 0, !fail, fail + run.stderr)
      for (const name of ['latest.yml', 'latest-mac.yml']) {
        const target = fs.readFileSync(path.join(remote, name), 'utf8')
        assert.equal(target, fail ? 'old.zip' : 'new.zip')
        assert.equal(fs.readFileSync(path.join(remote, target), 'utf8'), fail ? 'old' : 'new')
      }
      assert.equal(fs.existsSync(path.join(remote, 'old.zip')), Boolean(fail))
    } finally { fs.rmSync(cwd, { recursive: true, force: true }) }
  }
})
