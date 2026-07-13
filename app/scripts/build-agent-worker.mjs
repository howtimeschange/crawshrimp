import { stat } from 'node:fs/promises'
import { resolve } from 'node:path'
import { build } from 'esbuild'

await build({
  entryPoints: ['agent-worker/src/index.mjs'],
  outfile: 'dist/agent-worker/index.cjs',
  bundle: true,
  minify: true,
  platform: 'node',
  format: 'cjs',
  target: 'node22',
  banner: { js: '/* Pi packages are MIT licensed; see THIRD_PARTY_NOTICES.txt */' },
  plugins: [{
    name: 'resolve-pi-ai-entrypoint',
    setup(build) {
      build.onResolve({ filter: /^@earendil-works\/pi-ai$/ }, () => ({
        path: resolve('node_modules/@earendil-works/pi-ai/dist/index.js'),
      }))
    },
  }],
})

const output = await stat('dist/agent-worker/index.cjs')
console.log(`Built dist/agent-worker/index.cjs (${output.size} bytes)`)
