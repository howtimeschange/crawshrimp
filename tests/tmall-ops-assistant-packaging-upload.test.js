import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'

function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    text: async () => JSON.stringify(payload),
  }
}

async function loadExports(fetchImpl = async () => jsonResponse({}), params = {}, overrides = {}) {
  const scriptPath = path.resolve('adapters/tmall-ops-assistant/tmall-packaging-upload.js')
  const source = fs.readFileSync(scriptPath, 'utf8')
  const exportsBox = {}
  const context = {
    window: {
      __CRAWSHRIMP_PARAMS__: params,
      __CRAWSHRIMP_PHASE__: '__exports__',
      __CRAWSHRIMP_SHARED__: {},
      __CRAWSHRIMP_EXPORTS__: exportsBox,
    },
    document: overrides.document || { cookie: '_tb_token_=test-token' },
    location: { href: 'https://fmp.semirapp.com/web/index#/home/file', hash: '#/home/file' },
    fetch: fetchImpl,
    FormData: globalThis.FormData,
    Blob: globalThis.Blob,
    File: globalThis.File,
    Image: overrides.Image || globalThis.Image,
    URL: overrides.URL || globalThis.URL,
    URLSearchParams,
    console,
    setTimeout,
    clearTimeout,
    Date,
    Math,
    JSON,
    String,
    Number,
    Boolean,
    Array,
    Object,
    RegExp,
    Set,
    Map,
    Promise,
  }
  context.globalThis = context
  await vm.runInNewContext(source, context, { filename: scriptPath })
  return exportsBox
}

async function runScript({ phase, shared = {}, params = {}, documentOverride = {}, locationOverride = {}, windowOverride = {}, fetchImpl = async () => jsonResponse({}) }) {
  const scriptPath = path.resolve('adapters/tmall-ops-assistant/tmall-packaging-upload.js')
  const source = fs.readFileSync(scriptPath, 'utf8')
  const location = {
    href: 'https://fmp.semirapp.com/web/index#/home/file',
    hash: '#/home/file',
    ...locationOverride,
  }
  const context = {
    window: {
      __CRAWSHRIMP_PARAMS__: params,
      __CRAWSHRIMP_PHASE__: phase,
      __CRAWSHRIMP_SHARED__: shared,
      __CRAWSHRIMP_EXPORTS__: null,
      ...windowOverride,
    },
    document: documentOverride,
    location,
    fetch: fetchImpl,
    FormData: globalThis.FormData,
    Blob: globalThis.Blob,
    File: globalThis.File,
    getComputedStyle: () => ({ display: 'block', visibility: 'visible' }),
    URLSearchParams,
    console,
    setTimeout,
    clearTimeout,
    Date,
    Math,
    JSON,
    String,
    Number,
    Boolean,
    Array,
    Object,
    RegExp,
    Set,
    Map,
    Promise,
  }
  context.globalThis = context
  const result = await vm.runInNewContext(source, context, { filename: scriptPath })
  return { result, location }
}

function loadedTmallForm(itemId, formValues = {}) {
  const models = { global: { itemId, catId: '50012487' }, formValues }
  return {
    __SELL_STATE__: {
      getState: () => ({ getGlobal: () => models.global, engine: { getModels: () => models } }),
    },
  }
}

function fakeElement(text, { left = 80, top = 120, scrollTop = top, className = '', onClick = () => {} } = {}) {
  let currentTop = top
  return {
    innerText: text,
    textContent: text,
    className,
    tagName: 'DIV',
    disabled: false,
    value: '',
    ownerDocument: {
      defaultView: {
        MouseEvent: class MouseEvent {},
        PointerEvent: class PointerEvent {},
      },
    },
    getAttribute(name) {
      if (name === 'aria-selected') return className.includes('selected') || className.includes('active') ? 'true' : ''
      return ''
    },
    getBoundingClientRect() {
      return { width: 180, height: 32, left, top: currentTop }
    },
    scrollIntoView() {
      currentTop = scrollTop
    },
    dispatchEvent() {},
    click() {
      onClick()
    },
  }
}

function fakeMobileEditorIframe({ left = 269, top = 0, width = 1190, height = 941 } = {}) {
  return {
    innerText: '',
    textContent: '',
    className: 'sell-detail-iframe',
    tagName: 'IFRAME',
    disabled: false,
    src: 'https://sell.xiangqing.taobao.com/sell/transit/gotoEdit.do?clientType=1&itemId=1004440515770&isV3=true&back2OldVersion=true',
    getAttribute(name) {
      if (name === 'src') return this.src
      if (name === 'class') return this.className
      if (name === 'title') return '手机详情编辑器'
      return ''
    },
    getBoundingClientRect() {
      return { width, height, left, top, right: left + width, bottom: top + height }
    },
  }
}

function fakeDialog(elements = [], text = '') {
  const dialog = {
    innerText: text || elements.map(element => element.innerText || element.textContent || '').join(' '),
    textContent: text || elements.map(element => element.innerText || element.textContent || '').join(' '),
    className: 'next-dialog',
    tagName: 'DIV',
    disabled: false,
    ownerDocument: {
      defaultView: {
        MouseEvent: class MouseEvent {},
        PointerEvent: class PointerEvent {},
      },
    },
    getAttribute(name) {
      if (name === 'role') return 'dialog'
      return ''
    },
    getBoundingClientRect() {
      return { width: 520, height: 240, left: 480, top: 260 }
    },
    querySelectorAll() {
      return elements
    },
  }
  elements.forEach(element => {
    element.parentElement = dialog
  })
  return dialog
}

function fakeDocument(elements = []) {
  return {
    querySelectorAll() {
      return elements
    },
  }
}

function image(filename, fullpath = filename) {
  return {
    dir: '0',
    ext: filename.split('.').pop(),
    filename,
    fullpath: `品牌视觉部/鞋品/208126140007/${fullpath}`,
  }
}

function plain(value) {
  return JSON.parse(JSON.stringify(value))
}

function newDescValueFromUrls(urls) {
  const groups = [
    {
      groupName: '品牌介绍',
      bizName: '品牌介绍',
      groupId: 'brand',
      type: 'group',
      boxStyle: { width: '620', height: '100' },
      components: [],
    },
    ...urls.map((url, index) => {
      const groupId = `group${index}`
      return {
        boxStyle: { 'background-color': '#fff', width: '620', height: '794' },
        components: [{
          componentType: 'pic',
          boxStyle: {
            rotate: '0',
            'z-index': '0',
            top: '0',
            left: '0',
            width: '620',
            height: '794',
            'background-image': url,
          },
          imgStyle: { top: '0', left: '0', width: '620', height: '794' },
          componentId: `component${index}`,
          sellerEditable: true,
          level: 2,
          groupId,
          componentName: '图片组件',
          type: 'component',
          clipType: 'rect',
        }],
        groupName: '图片模块',
        hide: false,
        bizName: '图文模块',
        level: 1,
        bizCode: 0,
        groupId,
        type: 'group',
      }
    }),
  ]
  return {
    descPageCommitParam: {
      itemId: '999412782684',
      catId: '124230010',
      templateContent: JSON.stringify({ groups, sellergroups: [] }),
    },
    descPageRenderParam: {},
    descPageRenderModel: {},
  }
}

function aggregateNewDescValueFromImgs(urls) {
  return {
    descPageCommitParam: {
      templateContent: JSON.stringify({
        groups: [{
          groupName: '模块',
          bizName: '商品图片',
          groupId: 'itemImages1',
          type: 'itemImages',
          imgList: urls.map((url, index) => ({
            img: url,
            width: index === 0 ? 620 : '620',
            height: '887',
            hotAreaList: [],
          })),
        }],
      }),
    },
  }
}

test('packaging assets are grouped into Tmall upload buckets from names and dimensions', async () => {
  const helpers = await loadExports()
  const plan = helpers.classifyPackagingAssets([
    image('1440_1440(天猫).jpg', '208126140007/主图/1440_1440(天猫).jpg'),
    image('1440_1440(天猫)1.jpg', '208126140007/主图/1440_1440(天猫)1.jpg'),
    image('1440_14401.jpg', '208126140007/微详情/1440_14401.jpg'),
    image('1440_14402.jpg', '208126140007/微详情/1440_14402.jpg'),
    image('1440_1920(天猫).jpg', '208126140007/主图/1440_1920(天猫).jpg'),
    image('1440_1920(天猫)1.jpg', '208126140007/主图/1440_1920(天猫)1.jpg'),
    image('1440_19201.jpg', '208126140007/微详情/1440_19201.jpg'),
    image('1440_19202.jpg', '208126140007/微详情/1440_19202.jpg'),
    image('1440_19203.jpg', '208126140007/微详情/1440_19203.jpg'),
    image('1440_2160(天猫).jpg', '208126140007/主图/1440_2160(天猫).jpg'),
    image('详情_001.jpg'),
    image('详情_002.jpg'),
  ])

  assert.equal(plan.byCategory.main_1x1.length, 2)
  assert.equal(plan.byCategory.micro_1x1.length, 2)
  assert.equal(plan.byCategory.main_3x4.length, 2)
  assert.equal(plan.byCategory.micro_3x4.length, 3)
  assert.equal(plan.byCategory.vertical.length, 1)
  assert.equal(plan.byCategory.pc_detail.length, 2)
  assert.equal(plan.missing.length, 0)
})

test('packaging classifier reads underscore dimensions from Semir packaging filenames', async () => {
  const helpers = await loadExports()
  const plan = helpers.classifyPackagingAssets([
    image('800_800(天猫).jpg', '208126140007/主图/800_800(天猫).jpg'),
    image('800_800(天猫)1.jpg', '208126140007/主图/800_800(天猫)1.jpg'),
    image('1440_14401.jpg', '208126140007/微详情/1440_14401.jpg'),
    image('1440_14402.jpg', '208126140007/微详情/1440_14402.jpg'),
    image('1440_1920(天猫).jpg', '208126140007/主图/1440_1920(天猫).jpg'),
    image('1440_1920(天猫)1.jpg', '208126140007/主图/1440_1920(天猫)1.jpg'),
    image('1440_19201.jpg', '208126140007/微详情/1440_19201.jpg'),
    image('1440_19202.jpg', '208126140007/微详情/1440_19202.jpg'),
    image('1440_19203.jpg', '208126140007/微详情/1440_19203.jpg'),
    image('1440_2160(天猫).jpg', '208126140007/主图/1440_2160(天猫).jpg'),
    image('208126140007_01.jpg', '208126140007/images/208126140007_01.jpg'),
  ])

  assert.equal(plan.byCategory.main_1x1.length, 2)
  assert.equal(plan.byCategory.micro_1x1.length, 2)
  assert.equal(plan.byCategory.main_3x4.length, 2)
  assert.equal(plan.byCategory.micro_3x4.length, 3)
  assert.equal(plan.byCategory.vertical.length, 1)
  assert.deepEqual(plain(plan.byCategory.main_1x1.map(item => item.filename)), ['800_800(天猫).jpg', '800_800(天猫)1.jpg'])
  assert.deepEqual(plain(plan.byCategory.micro_1x1.map(item => item.filename)), ['1440_14401.jpg', '1440_14402.jpg'])
  assert.deepEqual(plain(plan.byCategory.main_3x4.map(item => item.filename)), ['1440_1920(天猫).jpg', '1440_1920(天猫)1.jpg'])
  assert.deepEqual(plain(plan.byCategory.micro_3x4.map(item => item.filename)), ['1440_19201.jpg', '1440_19202.jpg', '1440_19203.jpg'])
  assert.equal(plan.byCategory.vertical[0].filename, '1440_2160(天猫).jpg')
  assert.equal(plan.missing.length, 0)
})

test('packaging classifier caps Tmall main and micro buckets by leading sequence', async () => {
  const helpers = await loadExports()
  const plan = helpers.classifyPackagingAssets([
    image('1440_1440(天猫)2.jpg', '208126140007/主图/1440_1440(天猫)2.jpg'),
    image('1440_1440(天猫).jpg', '208126140007/主图/1440_1440(天猫).jpg'),
    image('1440_1440(天猫)1.jpg', '208126140007/主图/1440_1440(天猫)1.jpg'),
    image('1440_14401.jpg', '208126140007/微详情/1440_14401.jpg'),
    image('1440_14402.jpg', '208126140007/微详情/1440_14402.jpg'),
    image('1440_14403.jpg', '208126140007/微详情/1440_14403.jpg'),
    image('1440_1920(天猫)2.jpg', '208126140007/主图/1440_1920(天猫)2.jpg'),
    image('1440_1920(天猫).jpg', '208126140007/主图/1440_1920(天猫).jpg'),
    image('1440_1920(天猫)1.jpg', '208126140007/主图/1440_1920(天猫)1.jpg'),
    image('1440_192014.jpg', '208126140007/微详情/1440_192014.jpg'),
    image('1440_192012.jpg', '208126140007/微详情/1440_192012.jpg'),
    image('1440_192013.jpg', '208126140007/微详情/1440_192013.jpg'),
    image('1440_19201.jpg', '208126140007/微详情/1440_19201.jpg'),
    image('1440_2160(天猫)1.jpg', '208126140007/主图/1440_2160(天猫)1.jpg'),
    image('1440_2160(天猫).jpg', '208126140007/主图/1440_2160(天猫).jpg'),
  ])

  assert.deepEqual(plain(plan.byCategory.main_1x1.map(item => item.filename)), ['1440_1440(天猫).jpg', '1440_1440(天猫)1.jpg'])
  assert.deepEqual(plain(plan.byCategory.micro_1x1.map(item => item.filename)), ['1440_14401.jpg', '1440_14402.jpg'])
  assert.deepEqual(plain(plan.byCategory.main_3x4.map(item => item.filename)), ['1440_1920(天猫).jpg', '1440_1920(天猫)1.jpg'])
  assert.deepEqual(plain(plan.byCategory.micro_3x4.map(item => item.filename)), ['1440_19201.jpg', '1440_192012.jpg', '1440_192013.jpg'])
  assert.deepEqual(plain(plan.byCategory.vertical.map(item => item.filename)), ['1440_2160(天猫).jpg'])
})

test('packaging classifier caps PC detail images and prefers detail folder assets', async () => {
  const helpers = await loadExports()
  const detailImages = Array.from({ length: 40 }, (_, index) => {
    const seq = String(index + 1).padStart(2, '0')
    return image(
      `208123140211_${seq}.jpg`,
      `2024Q1/2-产品包装/2-详情/轻户外系列/208123140211/jpg/208123140211_${seq}.jpg`,
    )
  })
  const noisyMainImages = Array.from({ length: 30 }, (_, index) => image(
    `750_1000（天猫）${index + 1}.jpg`,
    `2024Q1/2-产品包装/1-主图/创意拍切图/轻户外系列/208123140211/750_1000（天猫）${index + 1}.jpg`,
  ))
  const plan = helpers.classifyPackagingAssets([
    image('800_800(天猫).jpg', '2024Q1/1-主图/主图微详情/208123140211/800_800(天猫).jpg'),
    image('800_800(天猫)1.jpg', '2024Q1/1-主图/主图微详情/208123140211/800_800(天猫)1.jpg'),
    image('1440_14401.jpg', '2024Q1/1-主图/主图微详情/208123140211/1440_14401.jpg'),
    image('1440_14402.jpg', '2024Q1/1-主图/主图微详情/208123140211/1440_14402.jpg'),
    image('1440_1920(天猫).jpg', '2024Q1/1-主图/主图微详情/208123140211/1440_1920(天猫).jpg'),
    image('1440_1920(天猫)1.jpg', '2024Q1/1-主图/主图微详情/208123140211/1440_1920(天猫)1.jpg'),
    image('1440_19201.jpg', '2024Q1/1-主图/主图微详情/208123140211/1440_19201.jpg'),
    image('1440_19202.jpg', '2024Q1/1-主图/主图微详情/208123140211/1440_19202.jpg'),
    image('1440_19203.jpg', '2024Q1/1-主图/主图微详情/208123140211/1440_19203.jpg'),
    image('1440_2160(天猫).jpg', '2024Q1/1-主图/主图微详情/208123140211/1440_2160(天猫).jpg'),
    ...noisyMainImages,
    ...detailImages,
  ])

  assert.equal(plan.byCategory.pc_detail.length, 30)
  assert.equal(plan.byCategory.pc_detail.every(item => String(item.fullpath).includes('/2-详情/')), true)
})

test('packaging classifier dedupes PC detail template sequence and keeps style-code sequence', async () => {
  const helpers = await loadExports()
  const templateDetailImages = Array.from({ length: 11 }, (_, index) => {
    const seq = String(index + 1).padStart(2, '0')
    return image(
      `126新生儿模版_${seq}.jpg`,
      `2026Q1/2-详情/新生儿/images/126新生儿模版_${seq}.jpg`,
    )
  })
  const styleDetailImages = Array.from({ length: 11 }, (_, index) => {
    const seq = String(index + 1).padStart(2, '0')
    return image(
      `208126156202_${seq}.jpg`,
      `2026Q1/新生儿/images/208126156202_${seq}.jpg`,
    )
  })

  const plan = helpers.classifyPackagingAssets([
    ...templateDetailImages,
    ...styleDetailImages,
  ], {
    styleCode: '208126156202',
  })

  assert.equal(plan.byCategory.pc_detail.length, 11)
  assert.equal(plan.pcDetailDedupedCount, 11)
  assert.equal(plan.byCategory.pc_detail.every(item => String(item.filename).startsWith('208126156202_')), true)
  assert.match(plan.warnings[0], /源素材异常/)
  assert.match(plan.warnings[0], /保留款号序列/)
})

test('packaging classifier keeps optimized package assets eligible after latest-root selection', async () => {
  const helpers = await loadExports()
  const plan = helpers.classifyPackagingAssets([
    image('1440_1440(天猫).jpg', '2025Q4/羽绒优化/208425107212-优化/主图/1440_1440(天猫).jpg'),
    image('1440_1440(天猫)1.jpg', '2025Q4/羽绒优化/208425107212-优化/主图/1440_1440(天猫)1.jpg'),
    image('1440_14401.jpg', '2025Q4/羽绒优化/208425107212-优化/微详情/1440_14401.jpg'),
    image('1440_14402.jpg', '2025Q4/羽绒优化/208425107212-优化/微详情/1440_14402.jpg'),
    image('208425107212_01.jpg', '2025Q4/羽绒优化/208425107212-优化/images/208425107212_01.jpg'),
  ])

  assert.equal(plan.byCategory.main_1x1.every(item => String(item.fullpath || '').includes('208425107212-优化/主图/')), true)
  assert.deepEqual(plain(plan.byCategory.micro_1x1.map(item => item.filename)), ['1440_14401.jpg', '1440_14402.jpg'])
  assert.equal(plan.byCategory.pc_detail[0].fullpath, '品牌视觉部/鞋品/208126140007/2025Q4/羽绒优化/208425107212-优化/images/208425107212_01.jpg')
})

test('parseDimensionFromText accepts x, underscore, and sequence-suffixed dimensions', async () => {
  const helpers = await loadExports()

  assert.deepEqual(plain(helpers.parseDimensionFromText('800x800.jpg')), { width: 800, height: 800 })
  assert.deepEqual(plain(helpers.parseDimensionFromText('800_800(天猫).jpg')), { width: 800, height: 800 })
  assert.deepEqual(plain(helpers.parseDimensionFromText('800_8001.jpg')), { width: 800, height: 800 })
  assert.deepEqual(plain(helpers.parseDimensionFromText('1440_19201.jpg')), { width: 1440, height: 1920 })
})

test('normalizePackagingJobs expands one style row to multiple Tmall item jobs', async () => {
  const helpers = await loadExports()
  const normalized = helpers.normalizePackagingJobs({
    execute_mode: 'upload_draft',
    block_on_style_mismatch: true,
    folder_scan_depth: 4,
    cloud_path: '巴拉巴拉品牌事业部-市场系统//品牌视觉部/鞋品/208126140007/',
    input_file: {
      rows: [
        {
          __row_number: 5,
          款号: '208123140211',
          天猫商品ID: '693886015421, 693886015422',
        },
      ],
    },
  })

  assert.equal(normalized.jobs.length, 2)
  assert.equal(normalized.invalidRows.length, 0)
  assert.equal(normalized.jobs[0].row_no, 5)
  assert.equal(normalized.jobs[0].style_code, '208123140211')
  assert.equal(normalized.jobs[0].item_id, '693886015421')
  assert.equal(normalized.jobs[1].item_id, '693886015422')
  assert.equal(normalized.jobs[0].execute_mode, 'upload_draft')
  assert.equal(normalized.jobs[0].block_on_style_mismatch, true)
  assert.equal(normalized.jobs[0].folder_scan_depth, 4)
  assert.match(normalized.jobs[0].cloud_path, /208123140211\/$/)
})

test('normalizePackagingJobs defaults style mismatch guard to off', async () => {
  const helpers = await loadExports()
  const normalized = helpers.normalizePackagingJobs({
    execute_mode: 'publish_and_sync_mobile',
    cloud_path: '巴拉巴拉品牌事业部-市场系统//品牌视觉部/鞋品/208126140007/',
    input_file: {
      rows: [
        {
          款号: '208126105202',
          天猫商品ID: '1021441189830',
        },
      ],
    },
  })

  assert.equal(normalized.jobs[0].block_on_style_mismatch, false)
})

test('normalizeExecuteMode supports full publish and mobile sync mode', async () => {
  const helpers = await loadExports()

  assert.equal(helpers.normalizeExecuteMode('publish_and_sync_mobile'), 'publish_and_sync_mobile')
  assert.equal(helpers.normalizeExecuteMode('full_publish'), 'publish_and_sync_mobile')
  assert.equal(helpers.isTmallUploadMode('publish_and_sync_mobile'), true)
  assert.equal(helpers.isFullPublishMode('publish_and_sync_mobile'), true)
  assert.equal(helpers.isFullPublishMode('upload_draft'), false)
})

test('buildTmallSubmitPayload resolves category id from form category fallback', async () => {
  const helpers = await loadExports()
  const payload = helpers.buildTmallSubmitPayload({
    category: {
      categorySelect: {
        id: 124230010,
        submitId: 124230011,
      },
    },
  }, {
    id: '999412782684',
    _tb_token_: 'token',
  })

  assert.equal(payload.catId, '124230011')
  assert.equal(payload.itemId, '999412782684')
})

test('normalizePackagingJobs accepts common column aliases and records invalid rows', async () => {
  const helpers = await loadExports()
  const normalized = helpers.normalizePackagingJobs({
    cloud_path: '巴拉巴拉品牌事业部-市场系统//品牌视觉部/鞋品/208126140007/',
    input_file: {
      rows: [
        {
          __row_number: 2,
          编码: '208123140211',
          商品ID: 'https://item.taobao.com/item.htm?id=693886015421&skuId=999999999999',
        },
        {
          __row_number: 3,
          款号: '208123140212',
          天猫商品ID: '',
        },
      ],
    },
  })

  assert.equal(normalized.jobs.length, 1)
  assert.equal(normalized.jobs[0].style_code, '208123140211')
  assert.equal(normalized.jobs[0].item_id, '693886015421')
  assert.equal(normalized.jobs[0].row_no, 2)
  assert.equal(normalized.invalidRows.length, 1)
  assert.equal(normalized.invalidRows[0]['表格行号'], 3)
  assert.equal(normalized.invalidRows[0]['执行结果'], '参数错误')
  assert.match(normalized.invalidRows[0]['备注'], /天猫商品ID/)
})

test('deriveJobCloudPath replaces terminal style folder for each table row', async () => {
  const helpers = await loadExports()

  assert.equal(
    helpers.deriveJobCloudPath(
      '巴拉巴拉品牌事业部-市场系统//品牌视觉部/服饰包装组/鞋品/208126140007/',
      '208123140211',
    ),
    '巴拉巴拉品牌事业部-市场系统//品牌视觉部/服饰包装组/鞋品/208123140211/',
  )
  assert.equal(
    helpers.deriveJobCloudPath(
      '巴拉巴拉品牌事业部-市场系统//品牌视觉部/服饰包装组/鞋品/',
      '208123140211',
    ),
    '巴拉巴拉品牌事业部-市场系统//品牌视觉部/服饰包装组/鞋品/',
  )
  assert.equal(
    helpers.deriveJobCloudPath(
      '巴拉巴拉品牌事业部-市场系统//品牌视觉部/服饰包装组/鞋品/208126140007/',
      '208123140211',
      '森马视觉//单行覆盖/208123140211/',
    ),
    '森马视觉//单行覆盖/208123140211/',
  )
})

test('merchantCodeMatchesStyle allows Tmall color suffixes without allowing optimized folder suffixes', async () => {
  const helpers = await loadExports()

  assert.equal(helpers.merchantCodeMatchesStyle('208425107212', '208425107212'), true)
  assert.equal(helpers.merchantCodeMatchesStyle('208425107212-1', '208425107212'), true)
  assert.equal(helpers.merchantCodeMatchesStyle('208425107212-12345', '208425107212'), true)
  assert.equal(helpers.merchantCodeMatchesStyle('208425107212_A1', '208425107212'), true)
  assert.equal(helpers.merchantCodeMatchesStyle('208425107212-优化', '208425107212'), false)
  assert.equal(helpers.merchantCodeMatchesStyle('208425107213-1', '208425107212'), false)
})

test('wait_tmall_ready marks style mismatch as blocked even after downloads succeeded', async () => {
  const componentValues = {
    outerId: '208126102204',
    itemProp: { 'p-13021751': '208126102204' },
    mainImagesGroup: { images: [] },
    threeToFourImages: [],
    guideImageGroup: { verticalImage: [] },
    modularDesc: [],
    tmDescription: '',
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: componentValues }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: false },
    shared: {
      jobs: [{
        item_id: '1021441189830',
        style_code: '208126105202',
        execute_mode: 'publish_and_sync_mobile',
        block_on_style_mismatch: true,
      }],
      current_job: {
        item_id: '1021441189830',
        style_code: '208126105202',
        execute_mode: 'publish_and_sync_mobile',
        block_on_style_mismatch: true,
      },
      current_result_rows: [
        {
          '下载结果': '已下载',
          '上传结果': '',
          '执行结果': '已下载',
          __category: 'pc_detail',
          '本地文件': '/tmp/detail-01.jpg',
        },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1021441189830',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'complete')
  assert.equal(result.data[0]['上传结果'], '已阻止')
  assert.equal(result.data[0]['执行结果'], '商家编码不一致')
  assert.match(result.data[0]['备注'], /页面商家编码 208126102204 与云盘款号 208126105202 不一致/)
})

test('ensure_cloud_folder clicks the left Semir mount tab before API search even when hash is active', async () => {
  let sidebarClicks = 0
  let titleClicks = 0
  const mountName = '巴拉巴拉品牌事业部-市场系统'
  const { result, location } = await runScript({
    phase: 'ensure_cloud_folder',
    shared: {
      mount_id: '1863',
      mount_name: mountName,
      mount_hash: '#/home/file/mount/1863',
      search_hash: '#/home/file/mount/1863/search?keyword=208123140211&mount_id=1863&scope=%5B%22filename%22%2C+%22tag%22%5D',
      current_job: { style_code: '208123140211' },
    },
    locationOverride: {
      hash: '#/home/file/mount/1863',
    },
    documentOverride: fakeDocument([
      fakeElement(mountName, { left: 360, onClick: () => { titleClicks += 1 } }),
      fakeElement(mountName, { left: 90, onClick: () => { sidebarClicks += 1 } }),
    ]),
  })

  assert.equal(result.meta.next_phase, 'ensure_cloud_folder')
  assert.equal(result.meta.shared.cloud_mount_tab_clicked, true)
  assert.equal(sidebarClicks, 1)
  assert.equal(titleClicks, 0)
})

test('ensure_cloud_folder enters search route after the Semir mount tab is active', async () => {
  const mountName = '巴拉巴拉品牌事业部-市场系统'
  const searchHash = '#/home/file/mount/1863/search?keyword=208123140211&mount_id=1863&scope=%5B%22filename%22%2C+%22tag%22%5D'
  const { result } = await runScript({
    phase: 'ensure_cloud_folder',
    shared: {
      mount_id: '1863',
      mount_name: mountName,
      mount_hash: '#/home/file/mount/1863',
      search_hash: searchHash,
      current_job: { style_code: '208123140211' },
    },
    locationOverride: {
      hash: '#/home/file/mount/1863',
    },
    documentOverride: fakeDocument([
      fakeElement(mountName, { left: 90, className: 'active selected' }),
    ]),
  })

  assert.equal(result.meta.next_phase, 'ensure_cloud_search')
  const next = await runScript({
    phase: result.meta.next_phase,
    shared: result.meta.shared,
    locationOverride: {
      hash: '#/home/file/mount/1863',
    },
    documentOverride: fakeDocument([]),
  })

  assert.equal(next.result.meta.next_phase, 'collect_cloud_assets')
  assert.equal(next.location.hash, searchHash)
})

test('wait_tmall_ready clicks return-old-description switch before continuing on new detail editor', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    shared: {
      current_job: { item_id: '999412782684', style_code: '208425107212' },
      current_result_rows: [],
    },
    documentOverride: {
      title: '商家中心',
      body: { innerText: '图文描述 宝贝详情 返回旧版图文描述' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return {
            getComponentValue(name) {
              if (name === 'mainImagesGroup') return { images: [] }
              if (name === 'threeToFourImages') return []
              if (name === 'guideImageGroup') return { verticalImage: [] }
              if (name === 'modularDesc') return []
              return undefined
            },
            getComponentProps() {
              return {}
            },
            engine: null,
          }
        },
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'wait_tmall_ready')
  assert.equal(result.meta.shared.legacy_switch_attempts, 1)
  assert.match(result.meta.shared.current_store, /切回旧版图文描述 1\/5/)
  assert.equal(result.meta.clicks.length, 1)
})

test('wait_tmall_ready scrolls offscreen return-old switch before CDP click', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1438, top: 5586, scrollTop: 460 })
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    shared: {
      current_job: { item_id: '1010470516370', style_code: '208126156202' },
      current_result_rows: [],
    },
    documentOverride: {
      title: '商家中心',
      body: { innerText: '图文描述 宝贝详情 返回旧版图文描述' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return {
            getComponentValue(name) {
              if (name === 'mainImagesGroup') return { images: [] }
              if (name === 'threeToFourImages') return []
              if (name === 'guideImageGroup') return { verticalImage: [] }
              if (name === 'modularDesc') return []
              return undefined
            },
            getComponentProps() {
              return {}
            },
            engine: null,
          }
        },
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.clicks.length, 1)
  assert.equal(result.meta.clicks[0].y, 476)
})

test('mobile detail editor readiness clears old modules before import', async () => {
  const { result } = await runScript({
    phase: 'wait_mobile_editor_ready',
    shared: {
      current_job: { item_id: '736290773760', style_code: '208425107212' },
    },
    documentOverride: {
      body: { innerText: '手机详情 导入 完成编辑' },
      querySelectorAll() {
        return []
      },
    },
  })

  assert.equal(result.meta.next_phase, 'clear_mobile_editor_modules')
  assert.equal(result.meta.shared.current_store, '准备清空旧手机端详情模块')
})

test('cross-origin mobile detail iframe is accepted as editor ready', async () => {
  const iframe = fakeMobileEditorIframe()
  const { result } = await runScript({
    phase: 'wait_mobile_editor_ready',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
    },
    documentOverride: {
      body: { innerText: '手机端详情描述' },
      querySelectorAll(selector) {
        if (String(selector) === 'iframe') return [iframe]
        return []
      },
    },
  })

  assert.equal(result.meta.next_phase, 'clear_mobile_editor_modules')
  assert.equal(result.meta.shared.mobile_cross_origin_editor, true)
  assert.equal(result.meta.shared.current_store, '检测到跨域手机端详情编辑器，准备清空旧模块')
})

test('clear_mobile_editor_modules evaluates clear in matching iframe target', async () => {
  const { result } = await runScript({
    phase: 'clear_mobile_editor_modules',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
    },
  })

  assert.equal(result.meta.action, 'cdp_target_eval')
  assert.equal(result.meta.next_phase, 'verify_mobile_editor_modules_cleared')
  assert.equal(result.meta.shared_key, 'mobile_editor_clear_result')
  assert.equal(Array.from(result.meta.target_url_contains).join('|'), 'sell.xiangqing.taobao.com/new_user_panel.htm|itemId=1004440515770')
  assert.match(result.meta.expression, /props\.clear\(\)/)
  assert.equal(result.meta.shared.current_store, '清空旧手机端详情模块')
})

test('verified mobile editor clear starts target-verified PC detail import', async () => {
  const { result } = await runScript({
    phase: 'verify_mobile_editor_modules_cleared',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_editor_clear_result: {
        ok: true,
        value: {
          ok: true,
          after: { hasEmptyNotice: true, visibleImageCount: 0, moduleTextCount: 0 },
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'import_mobile_pc_detail_via_target')
  assert.equal(result.meta.shared.mobile_editor_cleared.ok, true)
  assert.equal(result.meta.shared.current_store, '旧手机端详情模块已清空，导入电脑端详情')
})

test('mobile PC detail import runs inside editor target and verifies generated images', async () => {
  const { result } = await runScript({
    phase: 'import_mobile_pc_detail_via_target',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      current_result_rows: Array.from({ length: 9 }, (_, idx) => ({
        __category: 'pc_detail',
        '下载结果': '已下载',
        '上传结果': '已上传',
        '本地文件': `/tmp/detail-${idx}.jpg`,
      })),
    },
  })

  assert.equal(result.meta.action, 'cdp_target_eval')
  assert.equal(result.meta.next_phase, 'verify_mobile_editor_imported')
  assert.equal(result.meta.shared_key, 'mobile_editor_import_result')
  assert.match(result.meta.expression, /const generateOp = 0/)
  assert.match(result.meta.expression, /select\(generateOp\)/)
  assert.match(result.meta.expression, /process\(\)/)
  assert.match(result.meta.expression, /导入电脑端详情/)
  assert.match(result.meta.expression, /minExpectedImages/)
})

test('mobile PC detail import can request image-text split in editor target', async () => {
  const { result } = await runScript({
    phase: 'import_mobile_pc_detail_via_target',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_import_generate_op: 1,
      uploaded_by_category: {
        pc_detail: [
          { url: 'https://img.alicdn.com/imgextra/i3/642320867/O1CN01gasuxe1IH8XZsRto1_!!642320867.jpg' },
        ],
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_target_eval')
  assert.equal(result.meta.next_phase, 'verify_mobile_editor_imported')
  assert.match(result.meta.expression, /select\(generateOp\)/)
  assert.match(result.meta.expression, /const generateOp = 1/)
  assert.match(result.meta.expression, /O1CN01gasuxe1IH8XZsRto1/)
  assert.equal(result.meta.shared.mobile_import_generate_op, 1)
  assert.equal(result.meta.shared.mobile_generate_mode, '图文分离')
  assert.equal(result.meta.shared.current_store, '手机端导入电脑端详情（图文分离）')
})

test('verified mobile editor import proceeds to save only after image count is confirmed', async () => {
  const { result } = await runScript({
    phase: 'verify_mobile_editor_imported',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_editor_import_result: {
        ok: true,
        value: {
          ok: true,
          after: { canvasImageCount: 12, groupCount: 12, hasEmptyNotice: false },
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'save_mobile_editor')
  assert.equal(result.meta.shared.mobile_editor_imported.ok, true)
  assert.match(result.meta.shared.current_store, /手机端已导入电脑端详情/)
})

test('full-image mobile import mismatch switches to image-text split instead of save', async () => {
  const { result } = await runScript({
    phase: 'verify_mobile_editor_imported',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_import_generate_op: 0,
      uploaded_by_category: {
        pc_detail: [
          { url: 'https://img.alicdn.com/imgextra/i3/642320867/O1CN01gasuxe1IH8XZsRto1_!!642320867.jpg' },
          { url: 'https://img.alicdn.com/imgextra/i2/642320867/O1CN01vMH8zV1IH8XZiUXt4_!!642320867.jpg' },
        ],
      },
      mobile_editor_import_result: {
        ok: true,
        value: {
          ok: false,
          generateOp: 0,
          reason: '导入后手机画布未命中本次PC详情图：0/2',
          after: {
            canvasImageCount: 19,
            groupCount: 19,
            hasEmptyNotice: false,
            expectedUrlCount: 2,
            canvasExpectedHitCount: 0,
          },
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'clear_mobile_editor_modules')
  assert.equal(result.meta.shared.mobile_import_generate_op, 1)
  assert.equal(result.meta.shared.mobile_import_attempts, 0)
  assert.equal(result.meta.shared.mobile_clear_attempts, 0)
  assert.equal(result.meta.shared.mobile_editor_import_full_image_mismatch.reason, '导入后手机画布未命中本次PC详情图：0/2')
  assert.match(result.meta.shared.current_store, /改用图文分离重试/)
})

test('image-text split mobile import success proceeds to save with split mode note', async () => {
  const { result } = await runScript({
    phase: 'verify_mobile_editor_imported',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_import_generate_op: 1,
      mobile_editor_import_result: {
        ok: true,
        value: {
          ok: true,
          generateOp: 1,
          after: {
            canvasImageCount: 21,
            groupCount: 11,
            hasEmptyNotice: false,
            expectedUrlCount: 2,
            canvasExpectedHitCount: 2,
          },
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'save_mobile_editor')
  assert.equal(result.meta.shared.mobile_generate_mode, '图文分离')
  assert.equal(result.meta.shared.mobile_full_image_disabled, true)
  assert.match(result.meta.shared.current_store, /图文分离/)
})

test('failed mobile editor import does not continue to save', async () => {
  const { result } = await runScript({
    phase: 'verify_mobile_editor_imported',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_import_attempts: 2,
      mobile_editor_import_result: {
        ok: true,
        value: { ok: false, reason: '导入后未出现新手机详情模块' },
      },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/a.jpg' },
      ],
    },
  })

  assert.notEqual(result.meta.next_phase, 'save_mobile_editor')
  assert.equal(result.data[0]['执行结果'], '手机端同步失败')
  assert.match(result.data[0]['备注'], /导入电脑端详情失败/)
})

test('failed mobile editor clear retries before import', async () => {
  const { result } = await runScript({
    phase: 'verify_mobile_editor_modules_cleared',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_clear_attempts: 1,
      mobile_editor_clear_result: {
        ok: true,
        value: { ok: false, reason: '未找到手机详情编辑器画布' },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'clear_mobile_editor_modules')
  assert.equal(result.meta.shared.mobile_clear_attempts, 2)
  assert.match(result.meta.shared.current_store, /清空旧手机端详情模块重试 2\/3/)
})

test('open_mobile_detail_editor uses exact mobile edit button via CDP click', async () => {
  let nativeClicked = 0
  const pcEdit = fakeElement('编辑详情', { left: 1180, top: 900 })
  pcEdit.tagName = 'BUTTON'
  pcEdit.className = 'next-btn next-medium'
  const mobileEdit = fakeElement('编辑详情', {
    left: 703,
    top: 452,
    onClick: () => { nativeClicked += 1 },
  })
  mobileEdit.tagName = 'BUTTON'
  mobileEdit.className = 'next-btn next-medium next-btn-primary sell-mobile-detail-header-edit-btn'
  const { result } = await runScript({
    phase: 'open_mobile_detail_editor',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
    },
    documentOverride: fakeDocument([pcEdit, mobileEdit]),
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'wait_mobile_editor_ready')
  assert.equal(nativeClicked, 0)
  assert.equal(Math.round(result.meta.clicks[0].x), 793)
  assert.equal(Math.round(result.meta.clicks[0].y), 468)
})

test('mobile detail import falls back to image-text split when full-image generation is absent', async () => {
  const { result } = await runScript({
    phase: 'select_mobile_full_image',
    shared: {
      current_job: { item_id: '736290773760', style_code: '208425107212' },
    },
    documentOverride: fakeDocument([
      fakeElement('图文分离'),
    ]),
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'confirm_mobile_import_pc_detail')
  assert.equal(result.meta.shared.mobile_generate_mode, '图文分离')
  assert.equal(result.meta.clicks.length, 1)
})

test('mobile detail import menu uses CDP hover before opening nested import detail menu', async () => {
  const { result } = await runScript({
    phase: 'open_mobile_import_menu',
    shared: {
      current_job: { item_id: '736290773760', style_code: '208425107212' },
    },
    documentOverride: fakeDocument([
      fakeElement('导入'),
    ]),
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'click_mobile_import_detail')
  assert.equal(result.meta.clicks[0].type, 'move')
})

test('cross-origin mobile detail import menu uses coordinates when DOM is unreadable', async () => {
  const iframe = fakeMobileEditorIframe()
  const { result } = await runScript({
    phase: 'open_mobile_import_menu',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
    },
    documentOverride: {
      body: { innerText: '' },
      querySelectorAll(selector) {
        if (String(selector) === 'iframe') return [iframe]
        return []
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'click_mobile_import_detail')
  assert.equal(Math.round(result.meta.clicks[0].x), 492)
  assert.equal(Math.round(result.meta.clicks[0].y), 38)
  assert.equal(result.meta.shared.current_store, '点击跨域手机端“导入”菜单')
})

test('cross-origin mobile detail nested import uses hover coordinate', async () => {
  const iframe = fakeMobileEditorIframe()
  const { result } = await runScript({
    phase: 'click_mobile_import_detail',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
    },
    documentOverride: {
      body: { innerText: '' },
      querySelectorAll(selector) {
        if (String(selector) === 'iframe') return [iframe]
        return []
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'click_mobile_import_pc_detail')
  assert.equal(result.meta.clicks[0].type, 'move')
  assert.equal(Math.round(result.meta.clicks[0].x), 500)
  assert.equal(Math.round(result.meta.clicks[0].y), 87)
})

test('cross-origin mobile detail PC import uses click coordinate', async () => {
  const iframe = fakeMobileEditorIframe()
  const { result } = await runScript({
    phase: 'click_mobile_import_pc_detail',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
    },
    documentOverride: {
      body: { innerText: '' },
      querySelectorAll(selector) {
        if (String(selector) === 'iframe') return [iframe]
        return []
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'select_mobile_full_image')
  assert.equal(Math.round(result.meta.clicks[0].x), 616)
  assert.equal(Math.round(result.meta.clicks[0].y), 130)
})

test('legacy PC detail uses visual mobile editor full flow before final submit', async () => {
  const { result } = await runScript({
    phase: 'sync_mobile_detail_api',
    shared: {
      current_job: { item_id: '736290773760', style_code: '208425107212' },
      pc_detail_target: 'tmDescription',
    },
  })

  assert.equal(result.meta.next_phase, 'open_mobile_detail_editor')
  assert.match(result.meta.shared.mobile_sync_note, /页面完整链路同步/)
})

test('force_mobile_editor_sync still skips mobile API sync', async () => {
  const { result } = await runScript({
    phase: 'sync_mobile_detail_api',
    params: {
      force_mobile_editor_sync: true,
    },
    shared: {
      current_job: { item_id: '736290773760', style_code: '208425107212' },
      pc_detail_target: 'tmDescription',
    },
  })

  assert.equal(result.meta.next_phase, 'open_mobile_detail_editor')
  assert.match(result.meta.shared.mobile_sync_note, /强制使用手机端详情编辑器/)
})

test('cross-origin mobile detail full-image and confirm use coordinates', async () => {
  const iframe = fakeMobileEditorIframe()
  const select = await runScript({
    phase: 'select_mobile_full_image',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
    },
    documentOverride: {
      body: { innerText: '' },
      querySelectorAll(selector) {
        if (String(selector) === 'iframe') return [iframe]
        return []
      },
    },
  })

  assert.equal(select.result.meta.action, 'cdp_clicks')
  assert.equal(select.result.meta.next_phase, 'confirm_mobile_import_pc_detail')
  assert.equal(select.result.meta.shared.mobile_generate_mode, '全图生成')
  assert.equal(Math.round(select.result.meta.clicks[0].x), 662)
  assert.equal(Math.round(select.result.meta.clicks[0].y), 463)

  const confirm = await runScript({
    phase: 'confirm_mobile_import_pc_detail',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_generate_mode: '全图生成',
    },
    documentOverride: {
      body: { innerText: '' },
      querySelectorAll(selector) {
        if (String(selector) === 'iframe') return [iframe]
        return []
      },
    },
  })

  assert.equal(confirm.result.meta.action, 'cdp_clicks')
  assert.equal(confirm.result.meta.next_phase, 'cleanup_mobile_editor_import')
  assert.equal(confirm.result.meta.shared.mobile_import_confirm_clicked, true)
  assert.equal(Math.round(confirm.result.meta.clicks[0].x), 1170)
  assert.equal(Math.round(confirm.result.meta.clicks[0].y), 644)
})

test('mobile detail save runs inside editor target and waits for success evidence', async () => {
  const { result } = await runScript({
    phase: 'save_mobile_editor',
    locationOverride: { href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=736290773760' },
    windowOverride: loadedTmallForm('736290773760'),
    shared: {
      current_job: { item_id: '736290773760', style_code: '208425107212' },
    },
  })

  assert.equal(result.meta.action, 'cdp_target_eval')
  assert.equal(result.meta.next_phase, 'verify_mobile_editor_saved')
  assert.equal(result.meta.shared_key, 'mobile_editor_save_result')
  assert.equal(Array.from(result.meta.target_url_contains).join('|'), 'sell.xiangqing.taobao.com/new_user_panel.htm|itemId=736290773760')
  assert.match(result.meta.expression, /保存/)
  assert.match(result.meta.expression, /保存成功/)
  assert.equal(result.meta.shared.current_store, '保存手机端详情编辑')
})

test('verified mobile detail save proceeds to finish edit', async () => {
  const { result } = await runScript({
    phase: 'verify_mobile_editor_saved',
    shared: {
      current_job: { item_id: '736290773760', style_code: '208425107212' },
      mobile_generate_mode: '全图生成',
      mobile_editor_save_result: {
        ok: true,
        value: { ok: true, after: { canvasImageCount: 12, dialogText: '保存成功' } },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'finish_mobile_editor')
  assert.match(result.meta.shared.mobile_sync_note, /已点击保存/)
  assert.equal(result.meta.shared.current_store, '手机端详情保存成功，准备完成编辑')
})

test('verified mobile editor import proceeds after success dialog is confirmed', async () => {
  const { result } = await runScript({
    phase: 'verify_mobile_editor_imported',
    shared: {
      current_job: { item_id: '1010470516370', style_code: '208126156202' },
      mobile_import_generate_op: 0,
      mobile_editor_import_result: {
        ok: true,
        value: {
          ok: true,
          importSuccessClosed: true,
          after: {
            importSuccessDialog: true,
            importSuccessDialogText: '导入电脑端详情成功!',
            canvasImageCount: 0,
            visibleImageCount: 0,
            groupCount: 0,
            expectedUrlCount: 22,
            canvasExpectedHitCount: 0,
            visibleExpectedHitCount: 0,
          },
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'save_mobile_editor')
  assert.match(result.meta.shared.current_store, /已确认成功弹窗/)
})

test('mobile detail finish runs inside editor target instead of top-toolbar coordinates', async () => {
  const save = await runScript({
    phase: 'save_mobile_editor',
    locationOverride: { href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1004440515770' },
    windowOverride: loadedTmallForm('1004440515770'),
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_generate_mode: '全图生成',
      mobile_cross_origin_import_success_closed: true,
    },
  })

  assert.equal(save.result.meta.action, 'cdp_target_eval')
  assert.equal(save.result.meta.next_phase, 'verify_mobile_editor_saved')
  assert.equal(save.result.meta.shared_key, 'mobile_editor_save_result')

  const finish = await runScript({
    phase: 'finish_mobile_editor',
    locationOverride: { href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1004440515770' },
    windowOverride: loadedTmallForm('1004440515770'),
    shared: {
      ...save.result.meta.shared,
      mobile_editor_save_result: { ok: true, value: { ok: true } },
      mobile_editor_saved: { ok: true },
    },
  })

  assert.equal(finish.result.meta.action, 'cdp_target_eval')
  assert.equal(finish.result.meta.next_phase, 'wait_after_mobile_finish')
  assert.equal(finish.result.meta.shared_key, 'mobile_editor_finish_result')
  assert.equal(Array.from(finish.result.meta.target_url_contains).join('|'), 'sell.xiangqing.taobao.com/new_user_panel.htm|itemId=1004440515770')
  assert.match(finish.result.meta.expression, /完成编辑/)
})

test('cleanDuplicateShenbiMobileImages removes only repeated mobile detail URLs', async () => {
  const helpers = await loadExports()
  const duplicate = 'https://img.alicdn.com/imgextra/i1/642320867/header.jpg'
  const detail = [
    '<wapDesc>',
    `<img size="899">${duplicate}</img>`,
    '<img size="1200">https://img.alicdn.com/imgextra/i1/642320867/detail-1.jpg</img>',
    `<img size="899">${duplicate}</img>`,
    '</wapDesc>',
  ].join('')
  const mobile = {
    descContainer: {
      detail,
      nativeDetail: JSON.stringify({
        data: {
          children: [
            { params: { picUrl: duplicate } },
            { params: { picUrl: 'https://img.alicdn.com/imgextra/i1/642320867/detail-1.jpg' } },
            { params: { picUrl: duplicate } },
          ],
        },
      }),
    },
  }

  const cleaned = helpers.cleanDuplicateShenbiMobileImages(mobile)

  assert.equal(cleaned.changed, true)
  assert.equal(cleaned.removedDetailCount, 1)
  assert.equal(cleaned.removedNativeCount, 1)
  assert.equal((cleaned.value.descContainer.detail.match(/header\.jpg/g) || []).length, 1)
  const native = JSON.parse(cleaned.value.descContainer.nativeDetail)
  assert.deepEqual(native.data.children.map(item => item.params.picUrl), [
    duplicate,
    'https://img.alicdn.com/imgextra/i1/642320867/detail-1.jpg',
  ])
})

test('cleanDuplicateShenbiMobileImages preserves distinct top images', async () => {
  const helpers = await loadExports()
  const mobile = {
    descContainer: {
      detail: [
        '<wapDesc>',
        '<img size="899">https://img.alicdn.com/imgextra/i1/642320867/header-1.jpg</img>',
        '<img size="899">https://img.alicdn.com/imgextra/i1/642320867/header-2.jpg</img>',
        '</wapDesc>',
      ].join(''),
      nativeDetail: JSON.stringify({
        data: {
          children: [
            { params: { picUrl: 'https://img.alicdn.com/imgextra/i1/642320867/header-1.jpg' } },
            { params: { picUrl: 'https://img.alicdn.com/imgextra/i1/642320867/header-2.jpg' } },
          ],
        },
      }),
    },
  }

  const cleaned = helpers.cleanDuplicateShenbiMobileImages(mobile)

  assert.equal(cleaned.changed, false)
  assert.equal(cleaned.removedDetailCount, 0)
  assert.equal(cleaned.removedNativeCount, 0)
})

test('buildAnchoredPcDetailModules count fallback replaces from first image when no fixed top exists', async () => {
  const helpers = await loadExports()
  const modules = [{
    id: 'tmDescription',
    name: '文本PC详情',
    content: [
      '<p><img src="https://img.example/top.jpg"/></p>',
      '<p><img src="https://img.example/detail-1-old.jpg"/></p>',
      '<p><img src="https://img.example/detail-2-old.jpg"/></p>',
    ].join(''),
    custom: true,
  }]

  const result = helpers.buildAnchoredPcDetailModules(modules, [], {
    probeOnly: true,
    allowLegacyCountImageReplace: true,
    legacyCountDetailImageCount: 2,
  })

  assert.equal(result.ok, true)
  assert.equal(result.mode, 'legacy_count_replace')
  assert.equal(result.preserveFirstImage, false)
  assert.equal(result.requiresAlreadyMatch, false)
  assert.deepEqual(plain(result.currentReplacementUrls), [
    'https://img.example/top.jpg',
    'https://img.example/detail-1-old.jpg',
  ])
})

test('buildAnchoredPcDetailModules cleans duplicated old package detail sequence into one sequence', async () => {
  const helpers = await loadExports()
  const modules = [{
    id: 'tmDescription',
    name: '文本PC详情',
    content: [
      '<p><img src="https://img.example/detail-1-old.jpg"/></p>',
      '<p><img src="https://img.example/detail-2-old.jpg"/></p>',
      '<p><img src="https://img.example/detail-1-old.jpg"/></p>',
      '<p><img src="https://img.example/detail-2-old.jpg"/></p>',
    ].join(''),
    custom: true,
  }]

  const result = helpers.buildAnchoredPcDetailModules(modules, [
    'https://img.example/detail-1-new.jpg',
    'https://img.example/detail-2-new.jpg',
  ], {
    allowLegacyCountImageReplace: true,
  })

  assert.equal(result.ok, true)
  assert.equal(result.mode, 'legacy_count_duplicate_cleanup')
  assert.equal(result.duplicateSequenceCount, 2)
  assert.equal(result.requiresAlreadyMatch, true)
  assert.deepEqual(plain(result.currentReplacementUrls), [
    'https://img.example/detail-1-old.jpg',
    'https://img.example/detail-2-old.jpg',
    'https://img.example/detail-1-old.jpg',
    'https://img.example/detail-2-old.jpg',
  ])
  assert.equal(result.preserveFirstImage, false)
  assert.equal((result.modules[0].content.match(/detail-1-new\.jpg/g) || []).length, 1)
  assert.equal((result.modules[0].content.match(/detail-2-new\.jpg/g) || []).length, 1)
  assert.doesNotMatch(result.modules[0].content, /detail-1-old\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /detail-2-old\.jpg/)
})

test('buildAnchoredPcDetailModules uses count fallback for multi-module image-only old detail', async () => {
  const helpers = await loadExports()
  const modules = [
    {
      id: -110,
      name: '抖音固定图',
      content: '',
      custom: true,
    },
    {
      id: -111,
      name: '宝贝产品',
      content: [
        '<p><img src="https://img.example/top.jpg"/></p>',
        '<p><img src="https://img.example/detail-1-old.jpg"/></p>',
        '<p><img src="https://img.example/detail-2-old.jpg"/></p>',
      ].join(''),
      custom: true,
    },
    {
      id: -112,
      name: '自定义',
      content: '<p><img src="https://img.example/tail.jpg"/></p>',
      custom: true,
    },
  ]

  const result = helpers.buildAnchoredPcDetailModules(modules, [
    'https://img.example/detail-1-new.jpg',
    'https://img.example/detail-2-new.jpg',
  ], {
    allowLegacyCountImageReplace: true,
  })

  assert.equal(result.ok, true)
  assert.equal(result.mode, 'legacy_count_replace')
  assert.equal(result.replaceStartIndex, 0)
  assert.deepEqual(plain(result.currentReplacementUrls), [
    'https://img.example/top.jpg',
    'https://img.example/detail-1-old.jpg',
  ])
  assert.equal(result.preserveFirstImage, false)
  assert.doesNotMatch(result.modules[1].content, /top\.jpg/)
  assert.match(result.modules[1].content, /detail-1-new\.jpg/)
  assert.match(result.modules[1].content, /detail-2-new\.jpg/)
  assert.match(result.modules[1].content, /detail-2-old\.jpg/)
  assert.match(result.modules[2].content, /tail\.jpg/)
  assert.doesNotMatch(result.modules[1].content, /detail-1-old\.jpg/)
})

test('detectPcDetailAlreadyMatchesUpload marks duplicated detail sequence for cleanup when first sequence matches upload', async () => {
  const helpers = await loadExports()
  const match = await helpers.detectPcDetailAlreadyMatchesUpload({
    ok: true,
    duplicateSequenceCount: 2,
    currentReplacementUrls: [
      'https://img.example/detail-1-new.jpg',
      'https://img.example/detail-2-new.jpg',
      'https://img.example/detail-1-new.jpg',
      'https://img.example/detail-2-new.jpg',
    ],
  }, [
    { url: 'https://img.example/detail-1-new.jpg' },
    { url: 'https://img.example/detail-2-new.jpg' },
  ])

  assert.equal(match.matched, false)
  assert.equal(match.duplicateCleanup, true)
  assert.equal(match.method, 'url_sequence_duplicate_cleanup')
})

test('wait_after_mobile_finish cleans duplicate mobile detail images before final submit', async () => {
  const duplicate = 'https://img.alicdn.com/imgextra/i1/642320867/header.jpg'
  const mobile = {
    descContainer: {
      detail: `<wapDesc><img size="899">${duplicate}</img><img size="899">${duplicate}</img></wapDesc>`,
      nativeDetail: JSON.stringify({
        data: {
          children: [
            { params: { picUrl: duplicate } },
            { params: { picUrl: duplicate } },
          ],
        },
      }),
    },
  }
  const models = { formValues: { descForShenbiMobile: mobile } }
  const submit = fakeElement('提交发布', { left: 1400, top: 900, className: 'next-btn-primary' })
  submit.tagName = 'BUTTON'
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'descForShenbiMobile') return models.formValues.descForShenbiMobile
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return models
      },
      updateModels(update) {
        if (update.formValues) models.formValues = update.formValues
      },
      getComponent() {
        return null
      },
    },
  }

  const { result } = await runScript({
    phase: 'wait_after_mobile_finish',
    shared: {
      current_job: { item_id: '1004440515770', style_code: '208126104202' },
      mobile_sync_note: '手机端详情已导入电脑端详情',
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1004440515770',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品编辑' },
      querySelectorAll() {
        return [submit]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'wait_after_mobile_finish')
  assert.equal(result.meta.shared.mobile_detail_duplicates_cleaned, true)
  assert.match(result.meta.shared.mobile_sync_note, /已清理手机端详情重复图片/)
  assert.equal((models.formValues.descForShenbiMobile.descContainer.detail.match(/header\.jpg/g) || []).length, 1)
})

test('mobile detail import cleanup removes deleted image placeholders before save', async () => {
  const removedGroups = []
  const removedComponents = []
  const badGroup = {
    id: 'group-bad',
    type: 'group',
    props: {
      groupId: 'group-bad',
      errorInfo: [{ errorMes: '图片在图片空间被删除，请先删除图片' }],
      components: [],
    },
  }
  const badComponent = {
    id: 'component-bad',
    type: 'pic',
    props: {
      componentId: 'component-bad',
      groupId: 'group-bad',
      boxStyle: {
        'background-image': 'https://assets.alicdn.com/kissy/1.0.0/build/imglazyload/spaceball.gif',
      },
    },
  }
  const realGroup = {
    id: 'group-real',
    type: 'group',
    props: {
      groupId: 'group-real',
      components: [],
    },
  }
  const realComponent = {
    id: 'component-real',
    type: 'pic',
    props: {
      componentId: 'component-real',
      groupId: 'group-real',
      boxStyle: {
        'background-image': 'https://img.alicdn.com/imgextra/i1/642320867/O1CN01RsZJPu1IH8XZCoJD2_!!642320867.jpg',
      },
    },
  }
  const orphanBadComponent = {
    id: 'component-orphan',
    type: 'pic',
    props: {
      componentId: 'component-orphan',
      groupId: 'group-deleted',
      boxStyle: {
        'background-image': 'https://assets.alicdn.com/kissy/1.0.0/build/imglazyload/spaceball.gif',
      },
    },
  }
  const canvasProps = {
    components: [badGroup, badComponent, realGroup, realComponent, orphanBadComponent],
    layout: [badGroup, badComponent, realGroup, realComponent, orphanBadComponent],
    addGroup() {},
    addComponent() {},
    removeGroup(id) {
      removedGroups.push(id)
    },
    removeComponent(id) {
      removedComponents.push(id)
    },
  }
  const reactElement = { tagName: 'DIV' }
  reactElement['__reactInternalInstance$test'] = {
    _currentElement: {
      _owner: {
        _instance: {
          props: canvasProps,
        },
      },
    },
  }

  const { result } = await runScript({
    phase: 'cleanup_mobile_editor_import',
    shared: {
      current_job: { item_id: '976685894832', style_code: '201424108107' },
    },
    documentOverride: fakeDocument([reactElement]),
  })

  assert.equal(result.meta.next_phase, 'save_mobile_editor')
  assert.deepEqual(removedGroups, ['group-bad'])
  assert.deepEqual(removedComponents.sort(), ['component-bad', 'component-orphan'])
  assert.equal(result.meta.shared.mobile_editor_cleanup.removedGroupCount, 1)
  assert.equal(result.meta.shared.mobile_editor_cleanup.removedComponentCount, 2)
  assert.match(result.meta.shared.current_store, /已清理手机端导入占位图/)
})

test('buildAnchoredPcDetailModules preserves first image and wanted-info bottom anchor while replacing middle detail images', async () => {
  const helpers = await loadExports()
  const modules = [
    {
      id: 30,
      name: '促销专区',
      content: [
        '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
        '<p><img src="https://img.example/old-product-1.jpg"/></p>',
        '<p><img src="https://img.example/old-product-2.jpg"/></p>',
        '<div data-title="想要的信息看这里"><p><img src="https://img.example/wanted-info.jpg"/></p></div>',
        '<h3>尺码表</h3>',
        '<p><img src="https://img.example/size.jpg"/></p>',
        '<p><img src="https://img.example/model.jpg"/></p>',
      ].join(''),
      custom: false,
    },
  ]

  const result = helpers.buildAnchoredPcDetailModules(modules, [
    'https://img.example/new-detail-1.jpg',
    'https://img.example/new-detail-2.jpg',
  ])

  assert.equal(result.ok, true)
  assert.equal(result.mode, 'anchored_replace')
  assert.equal(result.replacedImageCount, 2)
  assert.equal(result.stopAnchorKind, 'wanted_info')
  assert.match(result.modules[0].content, /top\.jpg/)
  assert.match(result.modules[0].content, /new-detail-1\.jpg/)
  assert.match(result.modules[0].content, /new-detail-2\.jpg/)
  assert.match(result.modules[0].content, /wanted-info\.jpg/)
  assert.match(result.modules[0].content, /尺码表/)
  assert.match(result.modules[0].content, /size\.jpg/)
  assert.match(result.modules[0].content, /model\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-product-1\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-product-2\.jpg/)
})

test('buildAnchoredPcDetailModules preserves images through non-first asia top anchor before wash fallback', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailModules([
    {
      id: 30,
      name: '促销专区',
      content: [
        '<p><img src="https://img.example/pre-brand.jpg"/></p>',
        '<p><img src="https://img.example/campaign.jpg"/></p>',
        '<p><img src="https://img.example/asia-first.jpg"/></p>',
        '<p><img src="https://img.example/old-product-1.jpg"/></p>',
        '<p><img src="https://img.example/old-product-2.jpg"/></p>',
        '<div data-title="不同材质这样洗"><p><img src="https://img.example/wash-anchor.jpg"/></p></div>',
        '<p><img src="https://img.example/brand-story.jpg"/></p>',
      ].join(''),
      custom: false,
    },
  ], [
    'https://img.example/new-detail-1.jpg',
    'https://img.example/new-detail-2.jpg',
  ], {
    visualAnchors: {
      fixedTopImageIndex: 2,
      fixedTopAnchorKind: 'fixed_top',
      fixedTopText: '童装销售额 全亚洲 第一',
      stopImageIndex: 5,
      stopAnchorKind: 'wash_fallback',
      source: 'tesseract_ocr',
    },
  })

  assert.equal(result.ok, true)
  assert.equal(result.fixedTopImageIndex, 2)
  assert.equal(result.replaceStartIndex, 3)
  assert.equal(result.replacedImageCount, 2)
  assert.equal(result.stopAnchorKind, 'wash_fallback')
  assert.match(result.modules[0].content, /pre-brand\.jpg/)
  assert.match(result.modules[0].content, /campaign\.jpg/)
  assert.match(result.modules[0].content, /asia-first\.jpg/)
  assert.match(result.modules[0].content, /new-detail-1\.jpg/)
  assert.match(result.modules[0].content, /new-detail-2\.jpg/)
  assert.match(result.modules[0].content, /不同材质这样洗/)
  assert.match(result.modules[0].content, /wash-anchor\.jpg/)
  assert.match(result.modules[0].content, /brand-story\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-product-1\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-product-2\.jpg/)
})

test('buildAnchoredPcDetailModules does not preserve first image from generic module name alone', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailModules([
    {
      id: 30,
      name: '促销专区',
      content: [
        '<p><img src="https://img.example/non-asia-top.jpg"/></p>',
        '<p><img src="https://img.example/old-middle.jpg"/></p>',
        '<div data-title="想要的信息看这里"><p><img src="https://img.example/wanted-info.jpg"/></p></div>',
      ].join(''),
      custom: false,
    },
  ], ['https://img.example/new-detail.jpg'])

  assert.equal(result.ok, true)
  assert.equal(result.preserveFirstImage, false)
  assert.equal(result.replacedImageCount, 2)
  assert.match(result.modules[0].content, /new-detail\.jpg/)
  assert.match(result.modules[0].content, /wanted-info\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /non-asia-top\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-middle\.jpg/)
})

test('buildAnchoredPcDetailModules blocks unstructured single legacy description', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailModules([
    {
      id: 88,
      name: '旧描述',
      content: '<p><img src="https://img.example/top.jpg"/></p><p><img src="https://img.example/unknown.jpg"/></p>',
      custom: true,
    },
  ], ['https://img.example/new-detail.jpg'])

  assert.equal(result.ok, false)
  assert.equal(result.mode, 'blocked_legacy_visual_anchor_missing')
  assert.match(result.note, /保守模式/)
})

test('buildAnchoredPcDetailModules uses module-level size anchors even when size module has no images', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailModules([
    {
      id: 30,
      name: '促销专区',
      content: '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
      custom: false,
    },
    {
      id: -110,
      name: '商品参数',
      content: '<p>参数文字</p>',
      custom: true,
    },
    {
      id: -111,
      name: '商品尺码表',
      content: '<p>尺码表文字</p>',
      custom: true,
    },
    {
      id: -112,
      name: '商品细节',
      content: '<p><img src="https://img.example/later-detail.jpg"/></p>',
      custom: true,
    },
  ], ['https://img.example/new-detail.jpg'])

  assert.equal(result.ok, true)
  assert.equal(result.stopBoundaryType, 'module')
  assert.equal(result.stopAnchorKind, 'size')
  assert.equal(result.preserveFirstImage, true)
  assert.match(result.modules[0].content, /top\.jpg/)
  assert.match(result.modules[0].content, /new-detail\.jpg/)
  assert.equal(result.modules.some(module => module.name === '商品参数'), false)
  assert.equal(result.modules.some(module => module.name === '商品尺码表'), true)
  assert.match(result.modules.find(module => module.name === '商品细节').content, /later-detail\.jpg/)
})

test('buildAnchoredPcDetailModules replaces from first image when no fixed top image is detected', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailModules([
    {
      id: -110,
      name: '商品参数',
      content: '<p><img src="https://img.example/old-param-1.jpg"/></p><p><img src="https://img.example/old-param-2.jpg"/></p>',
      custom: true,
    },
    {
      id: -111,
      name: '商品尺码表',
      content: '<p>尺码表文字</p>',
      custom: true,
    },
  ], ['https://img.example/new-detail.jpg'])

  assert.equal(result.ok, true)
  assert.equal(result.preserveFirstImage, false)
  assert.equal(result.replacedImageCount, 2)
  assert.match(result.modules[0].content, /new-detail\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-param-1\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-param-2\.jpg/)
  assert.equal(result.modules.some(module => module.name === '商品尺码表'), true)
})

test('buildAnchoredPcDetailModules preserves known award top image by URL even without surrounding text', async () => {
  const helpers = await loadExports()
  const awardUrl = 'https://img.alicdn.com/imgextra/i3/642320867/O1CN01UAicBE1IH8XX4tcs7_!!642320867.jpg'
  const result = helpers.buildAnchoredPcDetailModules([
    {
      id: 30,
      name: '商品描述',
      content: [
        `<p><img src="${awardUrl}"/></p>`,
        '<p><img src="https://img.example/old-middle.jpg"/></p>',
        '<p>想要的信息看这里<img src="https://img.example/info.jpg"/></p>',
      ].join(''),
      custom: false,
    },
  ], ['https://img.example/new-detail.jpg'])

  assert.equal(result.ok, true)
  assert.equal(result.preserveFirstImage, true)
  assert.match(result.modules[0].content, /O1CN01UAicBE1IH8XX4tcs7/)
  assert.match(result.modules[0].content, /new-detail\.jpg/)
  assert.match(result.modules[0].content, /info\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-middle\.jpg/)
})

test('buildAnchoredPcDetailModules falls back to lower preserve anchors when size table is absent', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailModules([
    {
      id: 30,
      name: '促销专区',
      content: '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
      custom: false,
    },
    {
      id: -110,
      name: '宝贝信息',
      content: '<p><img src="https://img.example/old-info.jpg"/></p>',
      custom: true,
    },
    {
      id: -111,
      name: '吊牌展示',
      content: '<p><img src="https://img.example/tag.jpg"/></p>',
      custom: true,
    },
  ], ['https://img.example/new-detail.jpg'])

  assert.equal(result.ok, true)
  assert.equal(result.stopAnchorKind, 'lower_preserve')
  assert.match(result.modules[0].content, /top\.jpg/)
  assert.match(result.modules[0].content, /new-detail\.jpg/)
  assert.equal(result.modules.some(module => module.name === '宝贝信息'), false)
  assert.match(result.modules.find(module => module.name === '吊牌展示').content, /tag\.jpg/)
})

test('buildAnchoredPcDetailModules preserves wanted-info anchor image inside the same module', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailModules([
    {
      id: 30,
      name: '促销专区',
      content: [
        '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
        '<p><img src="https://img.example/old-middle.jpg"/></p>',
        '<div data-title="想要的信息看这里"><p><img src="https://img.example/old-info.jpg"/></p></div>',
        '<div data-title="品牌故事"><p><img src="https://img.example/story.jpg"/></p></div>',
      ].join(''),
      custom: false,
    },
  ], ['https://img.example/new-detail.jpg'])

  assert.equal(result.ok, true)
  assert.equal(result.stopAnchorKind, 'wanted_info')
  assert.match(result.modules[0].content, /top\.jpg/)
  assert.match(result.modules[0].content, /new-detail\.jpg/)
  assert.match(result.modules[0].content, /old-info\.jpg/)
  assert.match(result.modules[0].content, /品牌故事/)
  assert.match(result.modules[0].content, /story\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-middle\.jpg/)
})

test('buildAnchoredPcDetailHtml preserves wanted-info and below when textual anchors are present', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailHtml([
    '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
    '<p><img src="https://img.example/old-middle.jpg"/></p>',
    '<p>想要的信息看这里<img src="https://img.example/old-info.jpg"/></p>',
    '<p>尺码表</p>',
    '<p><img src="https://img.example/size.jpg"/></p>',
  ].join(''), ['https://img.example/new-detail.jpg'])

  assert.equal(result.ok, true)
  assert.equal(result.target, 'tmDescription')
  assert.equal(result.stopAnchorKind, 'wanted_info')
  assert.match(result.html, /top\.jpg/)
  assert.match(result.html, /new-detail\.jpg/)
  assert.match(result.html, /old-info\.jpg/)
  assert.match(result.html, /尺码表/)
  assert.match(result.html, /size\.jpg/)
  assert.doesNotMatch(result.html, /old-middle\.jpg/)
})

test('buildAnchoredPcDetailHtml blocks image-only old text PC detail without textual anchors', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailHtml([
    '<p><img src="https://img.example/top.jpg"/></p>',
    '<p><img src="https://img.example/old-info.jpg"/></p>',
    '<p><img src="https://img.example/visual-size-table.jpg"/></p>',
  ].join(''), ['https://img.example/new-detail.jpg'])

  assert.equal(result.ok, false)
  assert.equal(result.target, 'tmDescription')
  assert.match(result.note, /旧版文本PC详情/)
  assert.equal(result.html.includes('old-info.jpg'), true)
})

test('buildAnchoredPcDetailHtml can replace legacy image-only middle range when explicitly allowed', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailHtml([
    '<p><img src="https://img.example/top.jpg"/></p>',
    '<p><img src="https://img.example/old-middle-1.jpg"/></p>',
    '<p><img src="https://img.example/old-middle-2.jpg"/></p>',
    '<p><img src="https://img.example/unknown-lower.jpg"/></p>',
  ].join(''), [
    'https://img.example/new-detail-01.jpg',
    'https://img.example/new-detail-02.jpg',
  ], {
    allowLegacyCountImageReplace: true,
  })

  assert.equal(result.ok, true)
  assert.equal(result.target, 'tmDescription')
  assert.equal(result.mode, 'legacy_count_replace')
  assert.match(result.note, /按产品包装PC详情图数量替换/)
  assert.doesNotMatch(result.html, /top\.jpg/)
  assert.match(result.html, /new-detail-01\.jpg/)
  assert.match(result.html, /new-detail-02\.jpg/)
  assert.match(result.html, /old-middle-2\.jpg/)
  assert.match(result.html, /unknown-lower\.jpg/)
  assert.doesNotMatch(result.html, /old-middle-1\.jpg/)
})

test('buildAnchoredPcDetailHtml blocks image-only old text detail even when image counts look plausible', async () => {
  const helpers = await loadExports()
  const oldDetailImages = Array.from({ length: 15 }, (_, index) => `<p><img src="https://img.example/old-${String(index + 1).padStart(2, '0')}.jpg"/></p>`)
  const newDetailUrls = Array.from({ length: 15 }, (_, index) => `https://img.example/new-${String(index + 1).padStart(2, '0')}.jpg`)
  const result = helpers.buildAnchoredPcDetailHtml([
    '<p><img src="https://img.example/unknown-top.jpg"/></p>',
    ...oldDetailImages,
    '<p><img src="https://img.example/lower-01.jpg"/></p>',
    '<p><img src="https://img.example/lower-02.jpg"/></p>',
  ].join(''), newDetailUrls)

  assert.equal(result.ok, false)
  assert.equal(result.target, 'tmDescription')
  assert.equal(result.mode, 'blocked_legacy_visual_anchor_missing')
  assert.match(result.html, /unknown-top\.jpg/)
  assert.match(result.html, /old-01\.jpg/)
})

test('buildAnchoredPcDetailHtml can use explicit legacy image count fallback when allowed', async () => {
  const helpers = await loadExports()
  const oldDetailImages = Array.from({ length: 15 }, (_, index) => `<p><img src="https://img.example/old-${String(index + 1).padStart(2, '0')}.jpg"/></p>`)
  const newDetailUrls = Array.from({ length: 15 }, (_, index) => `https://img.example/new-${String(index + 1).padStart(2, '0')}.jpg`)
  const result = helpers.buildAnchoredPcDetailHtml([
    '<p><img src="https://img.example/asia-first.jpg"/></p>',
    ...oldDetailImages,
    '<p><img src="https://img.example/size-recommend.jpg"/></p>',
    '<p><img src="https://img.example/material-wash.jpg"/></p>',
    '<p><img src="https://img.example/brand-story.jpg"/></p>',
  ].join(''), newDetailUrls, {
    allowLegacyImageCountFallback: true,
    visualAnchors: { preserveFirstImage: true, fixedTopImageIndex: 0, fixedTopAnchorKind: 'fixed_top' },
  })

  assert.equal(result.ok, true)
  assert.equal(result.target, 'tmDescription')
  assert.equal(result.preserveFirstImage, true)
  assert.equal(result.stopAnchorKind, 'legacy_image_count')
  assert.match(result.html, /asia-first\.jpg/)
  assert.match(result.html, /new-01\.jpg/)
  assert.match(result.html, /new-15\.jpg/)
  assert.match(result.html, /size-recommend\.jpg/)
  assert.match(result.html, /material-wash\.jpg/)
  assert.doesNotMatch(result.html, /old-01\.jpg/)
  assert.doesNotMatch(result.html, /old-15\.jpg/)
})

test('buildAnchoredPcDetailHtml accepts explicit visual stop image index for old text detail', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailHtml([
    '<p><img src="https://img.example/asia-first.jpg"/></p>',
    '<p><img src="https://img.example/old-01.jpg"/></p>',
    '<p><img src="https://img.example/old-02.jpg"/></p>',
    '<p><img src="https://img.example/material-wash.jpg"/></p>',
    '<p><img src="https://img.example/brand-story.jpg"/></p>',
  ].join(''), ['https://img.example/new-detail.jpg'], {
    visualAnchors: {
      preserveFirstImage: true,
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'fixed_top',
      stopImageIndex: 3,
      stopAnchorKind: 'lower_preserve',
      source: 'visual_ocr',
    },
  })

  assert.equal(result.ok, true)
  assert.equal(result.target, 'tmDescription')
  assert.equal(result.stopAnchorKind, 'visual_lower_preserve')
  assert.match(result.html, /asia-first\.jpg/)
  assert.match(result.html, /new-detail\.jpg/)
  assert.match(result.html, /material-wash\.jpg/)
  assert.match(result.html, /brand-story\.jpg/)
  assert.doesNotMatch(result.html, /old-01\.jpg/)
  assert.doesNotMatch(result.html, /old-02\.jpg/)
})

test('buildAnchoredPcDetailHtml replaces ordinary first package image before wash anchor', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailHtml([
    '<p><img src="https://img.example/208126107201_01.jpg"/></p>',
    '<p><img src="https://img.example/old-package-02.jpg"/></p>',
    '<p><img src="https://img.example/material-wash.jpg"/></p>',
    '<p><img src="https://img.example/brand-story.jpg"/></p>',
  ].join(''), [
    'https://img.example/new-package-01.jpg',
    'https://img.example/new-package-02.jpg',
  ], {
    visualAnchors: {
      stopImageIndex: 2,
      stopAnchorKind: 'wash_fallback',
      source: 'tesseract_ocr',
    },
    requireVisualAnchors: true,
  })

  assert.equal(result.ok, true)
  assert.equal(result.preserveFirstImage, false)
  assert.equal(result.replaceStartIndex, 0)
  assert.doesNotMatch(result.note, /保留首图/)
  assert.doesNotMatch(result.html, /208126107201_01\.jpg/)
  assert.doesNotMatch(result.html, /old-package-02\.jpg/)
  assert.match(result.html, /new-package-01\.jpg/)
  assert.match(result.html, /new-package-02\.jpg/)
  assert.match(result.html, /material-wash\.jpg/)
  assert.match(result.html, /brand-story\.jpg/)
})

test('buildPcDetailVisualAnchorsFromOcrResults detects fixed top and wanted-info anchor', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.example/top.jpg' },
    { globalIndex: 1, src: 'https://img.example/old-01.jpg' },
    { globalIndex: 2, src: 'https://img.example/wanted.jpg' },
  ], [
    { globalIndex: 0, text: '童装销售额 全亚洲 第一', confidence: 84 },
    { globalIndex: 2, text: '想要的信息看这里', confidence: 91 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, true)
  assert.equal(anchors.fixedTopImageIndex, 0)
  assert.equal(anchors.stopImageIndex, 2)
  assert.equal(anchors.stopAnchorKind, 'wanted_info')
  assert.equal(anchors.source, 'tesseract_ocr')
})

test('buildPcDetailVisualAnchorsFromOcrResults preserves multiple fixed top images before wanted-info anchor', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.example/global-awards.jpg' },
    { globalIndex: 1, src: 'https://img.example/asia-first.jpg' },
    { globalIndex: 2, src: 'https://img.example/old-01.jpg' },
    { globalIndex: 3, src: 'https://img.example/wanted.jpg' },
  ], [
    { globalIndex: 0, text: '斩获多项全球大奖 多项国际大奖 以专业定义童鞋标准', confidence: 87 },
    { globalIndex: 1, text: '童装销售额 全亚洲 第一', confidence: 84 },
    { globalIndex: 3, text: '想要的信息看这里 产品名称', confidence: 91 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, true)
  assert.equal(anchors.fixedTopImageIndex, 1)
  assert.equal(anchors.fixedTopAnchorKind, 'fixed_top')
  assert.equal(anchors.stopImageIndex, 3)
  assert.equal(anchors.stopAnchorKind, 'wanted_info')
})

test('buildPcDetailVisualAnchorsFromOcrResults treats global award image as fixed top anchor', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.example/award.jpg' },
    { globalIndex: 1, src: 'https://img.example/old-01.jpg' },
    { globalIndex: 2, src: 'https://img.example/wanted.jpg' },
  ], [
    { globalIndex: 0, text: '斩获多项全球大奖 多项国际大奖 以专业定义童鞋标准', confidence: 87 },
    { globalIndex: 2, text: '想要的信息看这里 产品名称', confidence: 91 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, true)
  assert.equal(anchors.fixedTopImageIndex, 0)
  assert.equal(anchors.fixedTopAnchorKind, 'fixed_top')
  assert.equal(anchors.stopImageIndex, 2)
  assert.equal(anchors.stopAnchorKind, 'wanted_info')
  assert.equal(anchors.source, 'tesseract_ocr')
})

test('buildPcDetailVisualAnchorsFromOcrResults treats professional international award image as fixed top anchor', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.alicdn.com/imgextra/i3/642320867/O1CN01UAicBE1IH8XX4tcs7_!!642320867.jpg' },
    { globalIndex: 1, src: 'https://img.example/detail.jpg' },
    { globalIndex: 2, src: 'https://img.example/wanted.jpg' },
  ], [
    { globalIndex: 0, text: '专业国际奖项 为每一次热爱护航 红点设计奖 美国IDA设计金奖 美国MUSE设计金奖 意大利A设计奖 DNA巴黎设计奖 Titan创新奖 纽约产品设计奖 香港设计奖 日本IDPA设计奖 沸腾质量奖', confidence: 89 },
    { globalIndex: 2, text: '想要的信息看这里 产品名称', confidence: 91 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, true)
  assert.equal(anchors.fixedTopImageIndex, 0)
  assert.equal(anchors.fixedTopAnchorKind, 'fixed_top')
  assert.equal(anchors.stopImageIndex, 2)
  assert.equal(anchors.stopAnchorKind, 'wanted_info')
})

test('buildPcDetailVisualAnchorsFromOcrResults treats known award image URL as fixed top when OCR misses it', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.alicdn.com/imgextra/i3/642320867/O1CN01UAicBE1IH8XX4tcs7_!!642320867.jpg' },
    { globalIndex: 1, src: 'https://img.example/detail.jpg' },
    { globalIndex: 2, src: 'https://img.example/wanted.jpg' },
  ], [
    { globalIndex: 2, text: '想要的信息看这里 产品名称', confidence: 91 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, true)
  assert.equal(anchors.fixedTopImageIndex, 0)
  assert.equal(anchors.fixedTopAnchorKind, 'fixed_top')
  assert.equal(anchors.stopImageIndex, 2)
  assert.equal(anchors.stopAnchorKind, 'wanted_info')
})

test('buildPcDetailVisualAnchorsFromOcrResults detects non-first fixed top anchor', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.example/pre-brand.jpg' },
    { globalIndex: 1, src: 'https://img.example/campaign.jpg' },
    { globalIndex: 2, src: 'https://img.example/asia-first.jpg' },
    { globalIndex: 3, src: 'https://img.example/old-01.jpg' },
    { globalIndex: 4, src: 'https://img.example/old-02.jpg' },
    { globalIndex: 5, src: 'https://img.example/wash.jpg' },
  ], [
    { globalIndex: 2, text: '童装销售额 全亚洲 第一', confidence: 84 },
    { globalIndex: 5, text: '不同材质这样洗 洗涤小知识', confidence: 88 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, true)
  assert.equal(anchors.fixedTopImageIndex, 2)
  assert.equal(anchors.stopImageIndex, 5)
  assert.equal(anchors.stopAnchorKind, 'wash_fallback')
})

test('buildPcDetailVisualAnchorsFromOcrResults does not preserve generic product promo before wanted-info anchor', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.example/member-gift.jpg' },
    { globalIndex: 1, src: 'https://img.example/old-product.jpg' },
    { globalIndex: 2, src: 'https://img.example/wanted-info.jpg' },
  ], [
    { globalIndex: 0, text: '新品活动 主推款 限时权益 热卖推荐', confidence: 79 },
    { globalIndex: 2, text: '想要的信息看这里 产品名称 渔夫帽 尺码表', confidence: 88 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, false)
  assert.equal(anchors.fixedTopImageIndex, undefined)
  assert.equal(anchors.fixedTopAnchorKind, undefined)
  assert.equal(anchors.stopImageIndex, 2)
  assert.equal(anchors.stopAnchorKind, 'wanted_info')
})

test('buildPcDetailVisualAnchorsFromOcrResults preserves marketing top before wanted-info anchor', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.example/member-gift.jpg' },
    { globalIndex: 1, src: 'https://img.example/old-product.jpg' },
    { globalIndex: 2, src: 'https://img.example/wanted-info.jpg' },
  ], [
    { globalIndex: 0, text: '会员专属礼赠 送IP周边礼盒 送T恤水杯 抢! 千款满300减120 淘金币补贴下单链路', confidence: 79 },
    { globalIndex: 2, text: '想要的信息看这里 产品名称 渔夫帽 尺码表', confidence: 88 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, true)
  assert.equal(anchors.fixedTopImageIndex, 0)
  assert.equal(anchors.fixedTopAnchorKind, 'marketing_top')
  assert.equal(anchors.stopImageIndex, 2)
  assert.equal(anchors.stopAnchorKind, 'wanted_info')
})

test('buildPcDetailVisualAnchorsFromOcrResults does not preserve new-arrival product top image', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.example/harry-potter-new-arrival.jpg' },
    { globalIndex: 1, src: 'https://img.example/old-product.jpg' },
    { globalIndex: 2, src: 'https://img.example/wanted-info.jpg' },
  ], [
    { globalIndex: 0, text: 'NEW ARRIVAL 始于颜值 忠于品质 Harry Potter × balabala', confidence: 84 },
    { globalIndex: 2, text: '想要的信息看这里 产品名称 儿童水杯', confidence: 90 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, false)
  assert.equal(anchors.fixedTopImageIndex, undefined)
  assert.equal(anchors.stopImageIndex, 2)
  assert.equal(anchors.stopAnchorKind, 'wanted_info')
})

test('buildAnchoredPcDetailModules ignores untrusted fixed top index for old detail', async () => {
  const helpers = await loadExports()
  const result = helpers.buildAnchoredPcDetailModules([{
    id: 1,
    name: '宝贝详情',
    content: [
      '<p>NEW ARRIVAL 始于颜值 忠于品质 Harry Potter × balabala<img src="https://img.example/old-top.jpg"/></p>',
      '<p><img src="https://img.example/old-1.jpg"/></p>',
      '<p><img src="https://img.example/old-2.jpg"/></p>',
      '<p>想要的信息看这里<img src="https://img.example/wanted-info.jpg"/></p>',
    ].join(''),
  }], ['https://img.example/new-1.jpg', 'https://img.example/new-2.jpg'], {
    requireVisualAnchors: true,
    visualAnchors: {
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'promo_top',
      fixedTopText: 'NEW ARRIVAL 始于颜值 忠于品质 Harry Potter × balabala',
      stopImageIndex: 3,
      stopAnchorKind: 'wanted_info',
    },
  })

  assert.equal(result.ok, true)
  assert.equal(result.preserveFirstImage, false)
  assert.equal(result.preserveTopImageCount, 0)
  assert.equal(result.replaceStartIndex, 0)
  assert.doesNotMatch(result.modules[0].content, /old-top\.jpg/)
  assert.doesNotMatch(result.modules[0].content, /old-1\.jpg/)
  assert.match(result.modules[0].content, /new-1\.jpg/)
  assert.match(result.modules[0].content, /new-2\.jpg/)
  assert.match(result.modules[0].content, /wanted-info\.jpg/)
})

test('buildPcDetailVisualAnchorsFromOcrResults ignores generic promo after wanted-info anchor', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.example/wanted-info.jpg' },
    { globalIndex: 1, src: 'https://img.example/detail.jpg' },
    { globalIndex: 2, src: 'https://img.example/member-gift.jpg' },
  ], [
    { globalIndex: 0, text: '想要的信息看这里 产品名称 渔夫帽 尺码表', confidence: 88 },
    { globalIndex: 2, text: '新品活动 主推款 限时权益 热卖推荐', confidence: 79 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, false)
  assert.equal(anchors.fixedTopImageIndex, undefined)
  assert.equal(anchors.stopImageIndex, 0)
  assert.equal(anchors.stopAnchorKind, 'wanted_info')
})

test('buildPcDetailVisualAnchorsFromOcrResults uses wash fallback when wanted-info is absent', async () => {
  const helpers = await loadExports()
  const anchors = helpers.buildPcDetailVisualAnchorsFromOcrResults([
    { globalIndex: 0, src: 'https://img.example/top.jpg' },
    { globalIndex: 1, src: 'https://img.example/old-01.jpg' },
    { globalIndex: 2, src: 'https://img.example/wash.jpg' },
  ], [
    { globalIndex: 2, text: '不同材质这样洗 机洗注意事项', confidence: 88 },
  ])

  assert.equal(anchors.ocrStatus, 'recognized')
  assert.equal(anchors.preserveFirstImage, false)
  assert.equal(anchors.stopImageIndex, 2)
  assert.equal(anchors.stopAnchorKind, 'wash_fallback')
})

test('mergePcDetailVisualFallbackAnchors prefers white-black visual fallback over OCR size anchors', async () => {
  const helpers = await loadExports()
  const anchors = helpers.mergePcDetailVisualFallbackAnchors({
    ocrStatus: 'recognized',
    preserveFirstImage: true,
    fixedTopImageIndex: 0,
    fixedTopAnchorKind: 'fixed_top',
    stopImageIndex: 8,
    stopAnchorKind: 'size',
    source: 'tesseract_ocr',
  }, {
    stopImageIndex: 5,
    stopAnchorKind: 'white_black_fallback',
    source: 'visual_canvas_white_black',
    confidence: 0.74,
  })

  assert.equal(anchors.stopImageIndex, 5)
  assert.equal(anchors.stopAnchorKind, 'white_black_fallback')
  assert.equal(anchors.fixedTopImageIndex, 0)
  assert.equal(anchors.source, 'visual_canvas_white_black')
})

test('tesseractRuntimeConfig defaults to OCR every original PC detail image', async () => {
  const helpers = await loadExports()
  const config = helpers.tesseractRuntimeConfig({})

  assert.equal(config.maxImages, Infinity)
})

test('tesseractRuntimeConfig defaults to bundled adapter asset URLs', async () => {
  const helpers = await loadExports()
  const config = helpers.tesseractRuntimeConfig({})

  assert.equal(config.scriptUrl, 'http://127.0.0.1:18765/adapter-assets/tmall-ops-assistant/vendor/tesseract/tesseract.min.js')
  assert.equal(config.workerPath, 'http://127.0.0.1:18765/adapter-assets/tmall-ops-assistant/vendor/tesseract/worker.min.js')
  assert.equal(config.corePath, 'http://127.0.0.1:18765/adapter-assets/tmall-ops-assistant/vendor/tesseract')
  assert.equal(config.langPath, 'http://127.0.0.1:18765/adapter-assets/tmall-ops-assistant/vendor/tesseract/lang')
  assert.equal(config.lang, 'chi_sim+eng')
})

test('tesseractRuntimeConfig uses backend injected API base for bundled assets', async () => {
  const helpers = await loadExports()
  const config = helpers.tesseractRuntimeConfig({
    __crawshrimp_api_base_url: 'http://127.0.0.1:18768/',
  })

  assert.equal(config.scriptUrl, 'http://127.0.0.1:18768/adapter-assets/tmall-ops-assistant/vendor/tesseract/tesseract.min.js')
  assert.equal(config.workerPath, 'http://127.0.0.1:18768/adapter-assets/tmall-ops-assistant/vendor/tesseract/worker.min.js')
  assert.equal(config.corePath, 'http://127.0.0.1:18768/adapter-assets/tmall-ops-assistant/vendor/tesseract')
  assert.equal(config.langPath, 'http://127.0.0.1:18768/adapter-assets/tmall-ops-assistant/vendor/tesseract/lang')
})

test('tesseractRuntimeConfig allows explicit runtime URL overrides', async () => {
  const helpers = await loadExports()
  const config = helpers.tesseractRuntimeConfig({
    tesseract_script_url: 'https://example.test/tesseract.js',
    tesseract_worker_url: 'https://example.test/worker.js',
    tesseract_core_path: 'https://example.test/core',
    tesseract_lang_path: 'https://example.test/lang',
    tesseract_lang: 'eng',
  })

  assert.equal(config.scriptUrl, 'https://example.test/tesseract.js')
  assert.equal(config.workerPath, 'https://example.test/worker.js')
  assert.equal(config.corePath, 'https://example.test/core')
  assert.equal(config.langPath, 'https://example.test/lang')
  assert.equal(config.lang, 'eng')
})

test('wait_tmall_ready routes blocked PC detail probe into OCR anchor detection when enabled', async () => {
  const modularDesc = [{
    id: 88,
    name: '旧描述',
    content: '<p><img src="https://img.example/top.jpg"/></p><p><img src="https://img.example/old.jpg"/></p>',
    custom: true,
  }]
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'modularDesc') return modularDesc
      if (name === 'tmDescription') return ''
      return undefined
    },
    getComponentProps() {
      return {}
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: true },
    shared: {
      current_job: { item_id: '1061946933829', style_code: '208425107212', execute_mode: 'upload_draft' },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1061946933829',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'detect_pc_detail_ocr_anchors')
  assert.equal(result.meta.shared.pc_detail_replacement_probe.mode, 'blocked_legacy_visual_anchor_missing')
})

test('wait_tmall_ready routes successful PC detail probes into mandatory OCR before upload', async () => {
  const modularDesc = [{
    id: 30,
    name: '促销专区',
    content: [
      '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
      '<p><img src="https://img.example/old-product.jpg"/></p>',
      '<p>不同材质这样洗<img src="https://img.example/wash.jpg"/></p>',
    ].join(''),
    custom: false,
  }]
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'modularDesc') return modularDesc
      if (name === 'tmDescription') return ''
      return undefined
    },
    getComponentProps() {
      return {}
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: false },
    shared: {
      current_job: { item_id: '617823532434', style_code: '208325103003', execute_mode: 'upload_draft' },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=617823532434',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'detect_pc_detail_ocr_anchors')
  assert.equal(result.meta.shared.pc_detail_replacement_probe.mode, 'anchored_replace')
  assert.equal(result.meta.shared.pc_detail_ocr_attempted, true)
})

test('wait_tmall_ready allows new-desc legacy count fallback before mandatory OCR when publishing product packaging detail rows', async () => {
  const newDesc = newDescValueFromUrls([
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/brand-tail.jpg',
  ])
  const componentValues = {
    outerId: '208926179211',
    mainImagesGroup: { images: [] },
    threeToFourImages: [],
    guideImageGroup: { verticalImage: [] },
    descRepublicOfSell: newDesc,
    tmDescription: '',
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descRepublicOfSell: newDesc, tmDescription: '' } }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    shared: {
      current_job: {
        item_id: '898434784795',
        style_code: '208926179211',
        execute_mode: 'publish_and_sync_mobile',
      },
      current_result_rows: [
        {
          '下载结果': '已下载',
          __category: 'pc_detail',
          '本地文件': '/tmp/detail-01.jpg',
          '云盘路径': '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q3/用品/208926179211/images/208926179211_01.jpg',
        },
        {
          '下载结果': '已下载',
          __category: 'pc_detail',
          '本地文件': '/tmp/detail-02.jpg',
          '云盘路径': '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q3/用品/208926179211/images/208926179211_02.jpg',
        },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=898434784795',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'detect_pc_detail_ocr_anchors')
  assert.equal(result.meta.shared.pc_detail_replacement_probe.ok, true)
  assert.equal(result.meta.shared.pc_detail_replacement_probe.mode, 'new_desc_legacy_count_replace')
  assert.equal(result.meta.shared.pc_detail_allow_legacy_count_replace, true)
})

test('wait_tmall_ready uses outerId instead of item property style number for mismatch guard', async () => {
  const modularDesc = [{
    id: 30,
    name: '促销专区',
    content: [
      '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
      '<p><img src="https://img.example/old-product.jpg"/></p>',
      '<p>不同材质这样洗<img src="https://img.example/wash.jpg"/></p>',
    ].join(''),
    custom: false,
  }]
  const componentValues = {
    outerId: '208425107212',
    itemProp: {
      'p-13021751': { value: '208425107237' },
    },
    mainImagesGroup: { images: [] },
    threeToFourImages: [],
    guideImageGroup: { verticalImage: [] },
    modularDesc,
    tmDescription: '',
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: false },
    shared: {
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
        execute_mode: 'upload_draft',
        block_on_style_mismatch: true,
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'detect_pc_detail_ocr_anchors')
  assert.equal(result.meta.shared.tmall_status.merchantCode, '208425107212')
  assert.equal(result.meta.shared.pc_detail_replacement_probe.mode, 'anchored_replace')
})

test('wait_tmall_ready skips return-old click when legacy tmDescription is already available', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const tmDescription = [
    '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
    '<p><img src="https://img.example/old-product.jpg"/></p>',
    '<p>不同材质这样洗<img src="https://img.example/wash.jpg"/></p>',
  ].join('')
  const componentValues = {
    outerId: '208425107212',
    mainImagesGroup: { images: [] },
    threeToFourImages: [],
    guideImageGroup: { verticalImage: [] },
    tmDescription,
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { tmDescription } }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: false },
    shared: {
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
        execute_mode: 'upload_draft',
        block_on_style_mismatch: true,
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '返回旧版图文描述' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'detect_pc_detail_ocr_anchors')
  assert.equal(result.meta.shared.pc_detail_replacement_probe.target, 'tmDescription')
})

test('wait_tmall_ready waits for sparse aggregate itemImages new desc to hydrate before legacy fallback', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const aggregateNewDesc = aggregateNewDescValueFromImgs([
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
  ])
  const modularDesc = [{
    id: 30,
    name: '宝贝详情',
    content: [
      '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
      '<p><img src="https://img.example/old-product.jpg"/></p>',
      '<p>不同材质这样洗<img src="https://img.example/wash.jpg"/></p>',
    ].join(''),
    custom: false,
  }]
  const componentValues = {
    outerId: '208926179201',
    mainImagesGroup: { images: [] },
    threeToFourImages: [],
    guideImageGroup: { verticalImage: [] },
    descRepublicOfSell: aggregateNewDesc,
    modularDesc,
    tmDescription: '',
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: componentValues }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: false },
    shared: {
      current_job: {
        item_id: '1012647077224',
        style_code: '208926179201',
        execute_mode: 'publish_and_sync_mobile',
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1012647077224',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '宝贝详情 返回旧版图文描述 商品图片 1' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'wait_tmall_ready')
  assert.equal(result.meta.shared.prefer_legacy_pc_detail, undefined)
  assert.equal(result.meta.shared.new_desc_aggregate_legacy_fallback, undefined)
  assert.equal(result.meta.shared.aggregate_new_desc_hydrate_wait_attempts, 1)
  assert.match(result.meta.shared.current_store, /等待新版详情图文模块完整加载 1\/6/)
})

test('wait_tmall_ready switches sparse aggregate itemImages new desc to legacy after hydration wait is exhausted', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const aggregateNewDesc = aggregateNewDescValueFromImgs([
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
  ])
  const modularDesc = [{
    id: 30,
    name: '宝贝详情',
    content: [
      '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
      '<p><img src="https://img.example/old-product.jpg"/></p>',
      '<p>不同材质这样洗<img src="https://img.example/wash.jpg"/></p>',
    ].join(''),
    custom: false,
  }]
  const componentValues = {
    outerId: '208926179201',
    mainImagesGroup: { images: [] },
    threeToFourImages: [],
    guideImageGroup: { verticalImage: [] },
    descRepublicOfSell: aggregateNewDesc,
    modularDesc,
    tmDescription: '',
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: componentValues }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: false },
    shared: {
      current_job: {
        item_id: '1012647077224',
        style_code: '208926179201',
        execute_mode: 'publish_and_sync_mobile',
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
      aggregate_new_desc_hydrate_wait_attempts: 6,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1012647077224',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '宝贝详情 返回旧版图文描述 商品图片 1' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'wait_tmall_ready')
  assert.equal(result.meta.shared.prefer_legacy_pc_detail, true)
  assert.equal(result.meta.shared.new_desc_aggregate_legacy_fallback, true)
  assert.equal(result.meta.shared.pc_detail_ocr_attempted, false)
  assert.match(result.meta.shared.current_store, /商品图片聚合模块/)
})

test('wait_tmall_ready keeps rich aggregate itemImages new desc on modularDesc path', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const aggregateNewDesc = aggregateNewDescValueFromImgs([
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/old-3.jpg',
  ])
  const modularDesc = [{
    id: 30,
    name: '宝贝详情',
    content: [
      '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
      '<p><img src="https://img.example/old-product.jpg"/></p>',
      '<p>不同材质这样洗<img src="https://img.example/wash.jpg"/></p>',
    ].join(''),
    custom: false,
  }]
  const componentValues = {
    outerId: '208126156202',
    mainImagesGroup: { images: [] },
    threeToFourImages: [],
    guideImageGroup: { verticalImage: [] },
    descRepublicOfSell: aggregateNewDesc,
    modularDesc,
    tmDescription: '',
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: componentValues }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: false },
    shared: {
      current_job: {
        item_id: '1010470516370',
        style_code: '208126156202',
        execute_mode: 'publish_and_sync_mobile',
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1010470516370',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '宝贝详情 返回旧版图文描述 商品图片 3' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'detect_pc_detail_ocr_anchors')
  assert.equal(result.meta.shared.prefer_legacy_pc_detail, undefined)
  assert.equal(result.meta.shared.new_desc_aggregate_legacy_fallback, undefined)
  assert.equal(result.meta.shared.pc_detail_replacement_probe.ok, true)
  assert.match(result.meta.shared.current_store, /OCR识别PC详情锚点/)
})

test('wait_tmall_ready keeps hydrated new detail modules on new-desc path even when hidden legacy desc exists', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const newDesc = newDescValueFromUrls(Array.from({ length: 30 }, (_, index) => `//img.alicdn.com/current-${index + 1}.jpg`))
  const modularDesc = [{
    id: 30,
    name: '旧描述',
    content: '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p><p><img src="https://img.example/old-product.jpg"/></p><p>不同材质这样洗<img src="https://img.example/wash.jpg"/></p>',
    custom: false,
  }]
  const componentValues = {
    outerId: '208326140201',
    mainImagesGroup: { images: [] },
    threeToFourImages: [],
    guideImageGroup: { verticalImage: [] },
    descRepublicOfSell: newDesc,
    modularDesc,
    descForShenbiPc: { detail: '<div>old</div>' },
    tmDescription: '',
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: componentValues }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: false },
    shared: {
      current_job: {
        item_id: '1065477260163',
        style_code: '208326140201',
        execute_mode: 'publish_and_sync_mobile',
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1065477260163',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '宝贝详情 返回旧版图文描述 图文模块 30' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'detect_pc_detail_ocr_anchors')
  assert.equal(result.meta.shared.prefer_legacy_pc_detail, undefined)
  assert.equal(result.meta.shared.new_desc_aggregate_legacy_fallback, undefined)
  assert.equal(result.meta.shared.aggregate_new_desc_hydrate_wait_attempts, undefined)
  assert.equal(result.meta.shared.pc_detail_replacement_probe.target, 'descRepublicOfSell')
})

test('wait_tmall_ready keeps clicking return-old while legacy fallback is pending', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const modularDesc = [{
    id: 30,
    name: '宝贝详情',
    content: '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p><p>不同材质这样洗<img src="https://img.example/wash.jpg"/></p>',
    custom: false,
  }]
  const componentValues = {
    outerId: '208926179201',
    mainImagesGroup: { images: [] },
    modularDesc,
    tmDescription: '',
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: componentValues }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    shared: {
      current_job: {
        item_id: '1012647077224',
        style_code: '208926179201',
        execute_mode: 'publish_and_sync_mobile',
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
      prefer_legacy_pc_detail: true,
      legacy_switch_attempts: 1,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1012647077224',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '宝贝详情 返回旧版图文描述 商品图片 1' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'wait_tmall_ready')
  assert.equal(result.meta.shared.legacy_switch_attempts, 2)
  assert.match(result.meta.shared.current_store, /切回旧版图文描述 2\/5/)
})

test('wait_tmall_ready confirms return-old dialog once during legacy fallback', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const ok = fakeElement('确定', { left: 990 })
  const cancel = fakeElement('取消', { left: 1070 })
  const dialog = fakeDialog([ok, cancel], '确认返回旧版吗? 返回旧版后无法切回新版，本次编辑的宝贝详情内容将被清空，请谨慎操作！ 确定取消')
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    shared: {
      current_job: {
        item_id: '1012647077224',
        style_code: '208926179201',
        execute_mode: 'publish_and_sync_mobile',
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
      prefer_legacy_pc_detail: true,
      legacy_switch_attempts: 1,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1012647077224',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '宝贝详情 返回旧版图文描述 确认返回旧版吗? 确定取消' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld, dialog, ok, cancel]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'wait_tmall_ready')
  assert.equal(result.meta.shared.return_old_confirm_attempts, 1)
  assert.equal(result.meta.shared.prefer_legacy_pc_detail, true)
  assert.match(result.meta.shared.current_store, /确认切回旧版图文描述/)
})

test('wait_tmall_ready waits instead of repeatedly confirming return-old dialog', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const ok = fakeElement('确定', { left: 990 })
  const cancel = fakeElement('取消', { left: 1070 })
  const dialog = fakeDialog([ok, cancel], '确认返回旧版吗? 返回旧版后无法切回新版，本次编辑的宝贝详情内容将被清空，请谨慎操作！ 确定取消')
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    shared: {
      current_job: {
        item_id: '1012647077224',
        style_code: '208926179201',
        execute_mode: 'publish_and_sync_mobile',
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
      prefer_legacy_pc_detail: true,
      legacy_switch_attempts: 1,
      return_old_confirm_attempts: 1,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1012647077224',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '宝贝详情 返回旧版图文描述 确认返回旧版吗? 确定取消' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld, dialog, ok, cancel]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'wait_tmall_ready')
  assert.equal(result.meta.shared.return_old_confirm_wait_attempts, 1)
  assert.match(result.meta.shared.current_store, /等待切回旧版确认弹窗关闭 1\/6/)
})

test('new desc template helpers flatten real pic components', async () => {
  const helpers = await loadExports()
  const newDesc = newDescValueFromUrls([
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/size.jpg',
  ])

  const parsed = helpers.parseNewDescTemplateContent(newDesc)
  const pics = helpers.flattenNewDescPicComponents(newDesc)

  assert.equal(parsed.ok, true)
  assert.equal(pics.length, 4)
  assert.deepEqual(plain(pics.map(pic => pic.src)), [
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/size.jpg',
  ])
  assert.equal(pics[0].groupIndex, 1)
  assert.equal(pics[0].componentId, 'component0')
})

test('buildTmallComponentValues replaces anchored range inside new desc template', async () => {
  const helpers = await loadExports()
  const currentNewDesc = newDescValueFromUrls([
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/size.jpg',
  ])
  const values = helpers.buildTmallComponentValues({
    pc_detail: [
      { url: '//img.alicdn.com/new-1.jpg', width: 1440, height: 1920 },
      { url: '//img.alicdn.com/new-2.jpg', width: 1440, height: 1920 },
    ],
  }, {
    descRepublicOfSell: currentNewDesc,
    pcDetailVisualAnchors: {
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'fixed_top',
      stopImageIndex: 3,
      stopAnchorKind: 'size',
    },
    requirePcDetailVisualAnchors: true,
  })

  const pics = helpers.flattenNewDescPicComponents(values.descRepublicOfSell)

  assert.equal(values.pcDetailReplacement.target, 'descRepublicOfSell')
  assert.equal(values.pcDetailReplacement.mode, 'anchored_replace')
  assert.equal(values.modularDesc, undefined)
  assert.equal(values.tmDescription, undefined)
  assert.deepEqual(plain(pics.map(pic => pic.src)), [
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/new-1.jpg',
    '//img.alicdn.com/new-2.jpg',
    '//img.alicdn.com/size.jpg',
  ])
  assert.equal(pics[1].height, 827)
})

test('buildTmallComponentValues preserves wanted-info and lower fixed modules in rich new desc template', async () => {
  const helpers = await loadExports()
  const currentUrls = Array.from(
    { length: 30 },
    (_, index) => `//img.alicdn.com/current-${String(index + 1).padStart(2, '0')}.jpg`,
  )
  const currentNewDesc = newDescValueFromUrls(currentUrls)
  const detailImages = Array.from(
    { length: 13 },
    (_, index) => ({
      url: `//img.alicdn.com/new-detail-${String(index + 1).padStart(2, '0')}.jpg`,
      width: 1440,
      height: 1920,
    }),
  )

  const values = helpers.buildTmallComponentValues({
    pc_detail: detailImages,
  }, {
    descRepublicOfSell: currentNewDesc,
    pcDetailVisualAnchors: {
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'fixed_top',
      fixedTopText: '童装销售额 全亚洲 第一',
      stopImageIndex: 14,
      stopAnchorKind: 'wanted_info',
      matchedText: '想要的信息看这里',
      source: 'tesseract_ocr',
    },
    requirePcDetailVisualAnchors: true,
  })

  const pics = helpers.flattenNewDescPicComponents(values.descRepublicOfSell)

  assert.equal(values.pcDetailReplacement.target, 'descRepublicOfSell')
  assert.equal(values.pcDetailReplacement.mode, 'anchored_replace')
  assert.equal(values.pcDetailReplacement.replaceStartIndex, 1)
  assert.equal(values.pcDetailReplacement.replaceEndIndex, 14)
  assert.equal(values.pcDetailReplacement.stopAnchorKind, 'wanted_info')
  assert.equal(values.pcDetailReplacement.replacedImageCount, 13)
  assert.deepEqual(plain(pics.map(pic => pic.src)), [
    currentUrls[0],
    ...detailImages.map(item => item.url),
    ...currentUrls.slice(14),
  ])
})

test('buildTmallComponentValues preserves two fixed top images before wanted-info in rich new desc template', async () => {
  const helpers = await loadExports()
  const currentUrls = Array.from(
    { length: 31 },
    (_, index) => `//img.alicdn.com/current-${String(index + 1).padStart(2, '0')}.jpg`,
  )
  const currentNewDesc = newDescValueFromUrls(currentUrls)
  const detailImages = Array.from(
    { length: 13 },
    (_, index) => ({
      url: `//img.alicdn.com/new-detail-${String(index + 1).padStart(2, '0')}.jpg`,
      width: 1440,
      height: 1920,
    }),
  )

  const values = helpers.buildTmallComponentValues({
    pc_detail: detailImages,
  }, {
    descRepublicOfSell: currentNewDesc,
    pcDetailVisualAnchors: {
      fixedTopImageIndex: 1,
      fixedTopAnchorKind: 'fixed_top',
      fixedTopText: '童装销售额 全亚洲 第一',
      stopImageIndex: 15,
      stopAnchorKind: 'wanted_info',
      matchedText: '想要的信息看这里',
      source: 'tesseract_ocr',
    },
    requirePcDetailVisualAnchors: true,
  })

  const pics = helpers.flattenNewDescPicComponents(values.descRepublicOfSell)

  assert.equal(values.pcDetailReplacement.target, 'descRepublicOfSell')
  assert.equal(values.pcDetailReplacement.mode, 'anchored_replace')
  assert.equal(values.pcDetailReplacement.replaceStartIndex, 2)
  assert.equal(values.pcDetailReplacement.replaceEndIndex, 15)
  assert.equal(values.pcDetailReplacement.preserveTopImageCount, 2)
  assert.deepEqual(plain(pics.map(pic => pic.src)), [
    currentUrls[0],
    currentUrls[1],
    ...detailImages.map(item => item.url),
    ...currentUrls.slice(15),
  ])
})

test('buildTmallComponentValues replaces image-only new desc from first image when no fixed top exists', async () => {
  const helpers = await loadExports()
  const currentNewDesc = newDescValueFromUrls([
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/old-3.jpg',
    '//img.alicdn.com/brand-tail.jpg',
  ])
  const values = helpers.buildTmallComponentValues({
    pc_detail: [
      { url: '//img.alicdn.com/new-1.jpg', width: 1440, height: 1920 },
      { url: '//img.alicdn.com/new-2.jpg', width: 1440, height: 1920 },
    ],
  }, {
    descRepublicOfSell: currentNewDesc,
    requirePcDetailVisualAnchors: true,
    allowLegacyCountPcDetailReplace: true,
  })

  const pics = helpers.flattenNewDescPicComponents(values.descRepublicOfSell)

  assert.equal(values.pcDetailReplacement.target, 'descRepublicOfSell')
  assert.equal(values.pcDetailReplacement.mode, 'new_desc_legacy_count_replace')
  assert.equal(values.pcDetailReplacement.preserveTopImageCount, 0)
  assert.deepEqual(plain(pics.map(pic => pic.src)), [
    '//img.alicdn.com/new-1.jpg',
    '//img.alicdn.com/new-2.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/old-3.jpg',
    '//img.alicdn.com/brand-tail.jpg',
  ])
  assert.match(values.pcDetailReplacement.note, /替换第1到第2张/)
  assert.doesNotMatch(values.pcDetailReplacement.note, /保留第1张头图|保留首图/)
})

test('buildTmallComponentValues does not preserve untrusted product top in new desc fallback', async () => {
  const helpers = await loadExports()
  const currentNewDesc = newDescValueFromUrls([
    '//img.alicdn.com/harry-potter-new-arrival.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/old-3.jpg',
    '//img.alicdn.com/brand-tail.jpg',
  ])
  const values = helpers.buildTmallComponentValues({
    pc_detail: [
      { url: '//img.alicdn.com/new-1.jpg', width: 750, height: 1300 },
      { url: '//img.alicdn.com/new-2.jpg', width: 750, height: 1115 },
    ],
  }, {
    descRepublicOfSell: currentNewDesc,
    requirePcDetailVisualAnchors: true,
    allowLegacyCountPcDetailReplace: true,
    pcDetailVisualAnchors: {
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'promo_top',
      fixedTopText: 'NEW ARRIVAL 始于颜值 忠于品质 Harry Potter × balabala',
    },
  })

  const pics = helpers.flattenNewDescPicComponents(values.descRepublicOfSell)

  assert.equal(values.pcDetailReplacement.target, 'descRepublicOfSell')
  assert.equal(values.pcDetailReplacement.mode, 'new_desc_legacy_count_replace')
  assert.equal(values.pcDetailReplacement.preserveTopImageCount, 0)
  assert.deepEqual(plain(values.pcDetailReplacement.currentReplacementUrls), [
    '//img.alicdn.com/harry-potter-new-arrival.jpg',
    '//img.alicdn.com/old-1.jpg',
  ])
  assert.deepEqual(plain(pics.map(pic => pic.src)), [
    '//img.alicdn.com/new-1.jpg',
    '//img.alicdn.com/new-2.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/old-3.jpg',
    '//img.alicdn.com/brand-tail.jpg',
  ])
  assert.match(values.pcDetailReplacement.note, /替换第1到第2张/)
  assert.doesNotMatch(values.pcDetailReplacement.note, /保留第1张头图|保留首图/)
})

test('buildTmallComponentValues preserves marketing top in new desc fallback', async () => {
  const helpers = await loadExports()
  const currentNewDesc = newDescValueFromUrls([
    '//img.alicdn.com/member-gift.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/old-3.jpg',
    '//img.alicdn.com/brand-tail.jpg',
  ])
  const values = helpers.buildTmallComponentValues({
    pc_detail: [
      { url: '//img.alicdn.com/new-1.jpg', width: 750, height: 1300 },
      { url: '//img.alicdn.com/new-2.jpg', width: 750, height: 1115 },
    ],
  }, {
    descRepublicOfSell: currentNewDesc,
    requirePcDetailVisualAnchors: true,
    allowLegacyCountPcDetailReplace: true,
    pcDetailVisualAnchors: {
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'marketing_top',
      fixedTopText: '会员专属礼赠 送IP周边礼盒 千款满300减120 淘金币补贴',
    },
  })

  const pics = helpers.flattenNewDescPicComponents(values.descRepublicOfSell)

  assert.equal(values.pcDetailReplacement.target, 'descRepublicOfSell')
  assert.equal(values.pcDetailReplacement.mode, 'new_desc_legacy_count_replace')
  assert.equal(values.pcDetailReplacement.preserveTopImageCount, 1)
  assert.deepEqual(plain(pics.map(pic => pic.src)), [
    '//img.alicdn.com/member-gift.jpg',
    '//img.alicdn.com/new-1.jpg',
    '//img.alicdn.com/new-2.jpg',
    '//img.alicdn.com/old-3.jpg',
    '//img.alicdn.com/brand-tail.jpg',
  ])
  assert.match(values.pcDetailReplacement.note, /保留首图/)
})

test('buildTmallComponentValues preserves fixed top in new desc count fallback only when indexed', async () => {
  const helpers = await loadExports()
  const currentNewDesc = newDescValueFromUrls([
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/old-3.jpg',
    '//img.alicdn.com/brand-tail.jpg',
  ])
  const values = helpers.buildTmallComponentValues({
    pc_detail: [
      { url: '//img.alicdn.com/new-1.jpg', width: 1440, height: 1920 },
      { url: '//img.alicdn.com/new-2.jpg', width: 1440, height: 1920 },
    ],
  }, {
    descRepublicOfSell: currentNewDesc,
    requirePcDetailVisualAnchors: true,
    allowLegacyCountPcDetailReplace: true,
    pcDetailVisualAnchors: {
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'fixed_top',
    },
  })

  const pics = helpers.flattenNewDescPicComponents(values.descRepublicOfSell)

  assert.equal(values.pcDetailReplacement.target, 'descRepublicOfSell')
  assert.equal(values.pcDetailReplacement.mode, 'new_desc_legacy_count_replace')
  assert.equal(values.pcDetailReplacement.preserveTopImageCount, 1)
  assert.deepEqual(plain(pics.map(pic => pic.src)), [
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/new-1.jpg',
    '//img.alicdn.com/new-2.jpg',
    '//img.alicdn.com/old-3.jpg',
    '//img.alicdn.com/brand-tail.jpg',
  ])
  assert.match(values.pcDetailReplacement.note, /保留首图/)
})

test('new desc count fallback is unsafe for rich detail pages with preserved lower modules', async () => {
  const helpers = await loadExports()
  const probe = {
    target: 'descRepublicOfSell',
    mode: 'new_desc_legacy_count_replace',
    pics: Array.from({ length: 30 }, (_, index) => ({ globalIndex: index, src: `https://img.example/current-${index + 1}.jpg` })),
    replacedImageCount: 13,
    preserveTopImageCount: 1,
  }
  assert.equal(helpers.isUnsafeNewDescCountFallbackProbe(probe), true)
  assert.equal(helpers.isUnsafeNewDescCountFallbackProbe({
    ...probe,
    pics: Array.from({ length: 4 }, (_, index) => ({ globalIndex: index })),
    replacedImageCount: 2,
    preserveTopImageCount: 1,
  }), false)
})

test('buildTmallComponentValues blocks rich new desc count fallback without reliable stop anchor', async () => {
  const helpers = await loadExports()
  const currentNewDesc = newDescValueFromUrls(Array.from(
    { length: 30 },
    (_, index) => `//img.alicdn.com/current-${String(index + 1).padStart(2, '0')}.jpg`,
  ))
  const detailImages = Array.from(
    { length: 13 },
    (_, index) => ({
      url: `//img.alicdn.com/new-detail-${String(index + 1).padStart(2, '0')}.jpg`,
      width: 1440,
      height: 1920,
    }),
  )

  const values = helpers.buildTmallComponentValues({
    pc_detail: detailImages,
  }, {
    descRepublicOfSell: currentNewDesc,
    requirePcDetailVisualAnchors: true,
    allowLegacyCountPcDetailReplace: true,
  })

  assert.equal(values.pcDetailReplacement.target, 'descRepublicOfSell')
  assert.equal(values.pcDetailReplacement.ok, false)
  assert.equal(values.pcDetailReplacement.mode, 'blocked_stop_anchor_missing')
  assert.equal(values.descRepublicOfSell, undefined)
})

test('apply_tmall_draft commits new desc template before full publish submit', async () => {
  const newDesc = newDescValueFromUrls([
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/size.jpg',
  ])
  const models = { global: { itemId: '999412782684' }, formValues: { descRepublicOfSell: newDesc } }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return {}
      if (name === 'descRepublicOfSell') return models.formValues.descRepublicOfSell
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return models
      },
      updateModels(update) {
        Object.assign(models, update)
      },
      getComponent() {
        return null
      },
    },
  }
  const fetchCalls = []
  const { result } = await runScript({
    phase: 'apply_tmall_draft',
    shared: {
      current_job: { item_id: '999412782684', style_code: '208425107212', execute_mode: 'publish_and_sync_mobile' },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
      uploaded_by_category: {
        pc_detail: [
          { url: '//img.alicdn.com/new-1.jpg', width: 1440, height: 1920 },
          { url: '//img.alicdn.com/new-2.jpg', width: 1440, height: 1920 },
        ],
      },
      pc_detail_visual_anchors: {
        fixedTopImageIndex: 0,
        fixedTopAnchorKind: 'fixed_top',
        stopImageIndex: 3,
        stopAnchorKind: 'size',
      },
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      cookie: '_tb_token_=test-token',
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
    fetchImpl: async (url, init = {}) => {
      fetchCalls.push({ url: String(url), method: init.method, headers: init.headers || {}, body: String(init.body || '') })
      return jsonResponse({ success: true })
    },
  })

  assert.equal(result.meta.next_phase, 'submit_final_publish')
  assert.equal(result.meta.shared.pc_detail_target, 'descRepublicOfSell')
  assert.equal(result.meta.shared.publish_stage, 'final')
  assert.equal(fetchCalls.length, 1)
  assert.match(fetchCalls[0].url, /commit_item_description\.do/)
  assert.match(fetchCalls[0].body, /templateContent=/)
  assert.equal(fetchCalls[0].headers?.['x-requested-with'], undefined)
  assert.equal(new URLSearchParams(fetchCalls[0].body).get('_tb_token_'), 'test-token')
})

test('apply_tmall_draft skips PC detail replacement when existing replacement range already matches upload', async () => {
  const detailUrls = [
    'https://img.example/new-1.jpg',
    'https://img.example/new-2.jpg',
  ]
  const componentValues = {
    mainImagesGroup: { images: [] },
    threeToFourImages: [],
    guideImageGroup: {},
    modularDesc: [{
      id: 30,
      name: '宝贝详情',
      content: [
        '<p><img src="https://img.example/top.jpg"/></p>',
        `<p><img src="${detailUrls[0]}"/></p>`,
        `<p><img src="${detailUrls[1]}"/></p>`,
        '<p><img src="https://img.example/size.jpg"/></p>',
      ].join(''),
      custom: false,
    }],
  }
  const models = { global: { itemId: '999412782684' }, formValues: {} }
  const emitted = []
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return models
      },
      updateModels(update) {
        if (update.formValues) models.formValues = update.formValues
      },
      getComponent(name) {
        return {
          emit(eventName, value) {
            emitted.push({ name, eventName, value })
            componentValues[name] = value
          },
        }
      },
    },
  }

  const { result } = await runScript({
    phase: 'apply_tmall_draft',
    shared: {
      current_job: { item_id: '999412782684', style_code: '208425107212', execute_mode: 'publish_and_sync_mobile' },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
      uploaded_by_category: {
        pc_detail: detailUrls.map(url => ({ url })),
      },
      pc_detail_visual_anchors: {
        fixedTopImageIndex: 0,
        fixedTopAnchorKind: 'fixed_top',
        stopImageIndex: 3,
        stopAnchorKind: 'size',
      },
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      cookie: '_tb_token_=test-token',
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'submit_pc_publish')
  assert.equal(result.meta.shared.pc_detail_skip_replacement, true)
  assert.equal(result.meta.shared.pc_detail_target, 'modularDesc')
  assert.equal(result.meta.shared.pc_detail_already_match.method, 'url_sequence')
  assert.equal(emitted.some(item => item.name === 'modularDesc'), false)
  assert.match(result.meta.shared.current_result_rows[0]['备注'], /跳过PC替换/)
})

test('wait_tmall_ready prefers new desc template over return-old switch', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  let clicked = 0
  returnOld.click = () => { clicked += 1 }
  const newDesc = newDescValueFromUrls([
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/size.jpg',
  ])
  const componentValues = {
    outerId: '208425107212',
    mainImagesGroup: { images: [] },
    descRepublicOfSell: newDesc,
    tmDescription: '',
  }
  const state = {
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descRepublicOfSell: newDesc, tmDescription: '' } }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_tmall_ready',
    params: { enable_ocr_anchor_detection: false },
    shared: {
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
        execute_mode: 'upload_draft',
        block_on_style_mismatch: true,
      },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '返回旧版图文描述' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(clicked, 0)
  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'detect_pc_detail_ocr_anchors')
  assert.equal(result.meta.shared.pc_detail_replacement_probe.target, 'descRepublicOfSell')
})

test('detect_pc_detail_ocr_anchors switches sparse new desc to legacy fallback after OCR failure', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const newDesc = newDescValueFromUrls([
    '//img.alicdn.com/new-desc-only-1.jpg',
    '//img.alicdn.com/new-desc-only-2.jpg',
  ])
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return {}
      if (name === 'descRepublicOfSell') return newDesc
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descRepublicOfSell: newDesc, tmDescription: '' } }
      },
    },
  }
  const { result } = await runScript({
    phase: 'detect_pc_detail_ocr_anchors',
    shared: {
      current_job: { item_id: '999412782684', style_code: '208425107212', execute_mode: 'upload_draft' },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
      pc_detail_ocr_attempted: true,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '返回旧版图文描述' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
    fetchImpl: async () => jsonResponse({ success: true }),
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'wait_tmall_ready')
  assert.equal(result.meta.shared.prefer_legacy_pc_detail, true)
  assert.equal(result.meta.shared.new_desc_sparse_ocr_fallback, true)
  assert.equal(result.meta.shared.pc_detail_ocr_attempted, false)
  assert.equal(result.meta.shared.legacy_switch_attempts, 1)
  assert.match(result.meta.shared.current_store, /新版详情仅2张图且OCR失败/)
})

test('detect_pc_detail_ocr_anchors does not switch dense new desc to legacy on OCR failure', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const newDesc = newDescValueFromUrls([
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-1.jpg',
    '//img.alicdn.com/old-2.jpg',
    '//img.alicdn.com/size.jpg',
  ])
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return {}
      if (name === 'descRepublicOfSell') return newDesc
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descRepublicOfSell: newDesc, tmDescription: '' } }
      },
    },
  }
  const { result } = await runScript({
    phase: 'detect_pc_detail_ocr_anchors',
    shared: {
      current_job: { item_id: '999412782684', style_code: '208425107212', execute_mode: 'upload_draft' },
      current_result_rows: [
        { '下载结果': '已下载', __category: 'pc_detail', '本地文件': '/tmp/detail-01.jpg' },
      ],
      pc_detail_ocr_attempted: true,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '返回旧版图文描述' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
    fetchImpl: async () => jsonResponse({ success: true }),
  })

  assert.notEqual(result.meta?.action, 'cdp_clicks')
  assert.equal(result.data[0]['执行结果'], '预检阻止')
  assert.match(result.data[0]['备注'], /OCR未识别到可靠PC详情锚点/)
})

test('wait_publish_result does not repeatedly confirm loading or hidden Tmall dialogs', async () => {
  let emitted = 0
  const components = {
    riskWarning: {
      getProps: () => ({ visible: true, loading: true }),
      emit: () => { emitted += 1 },
    },
    skuCheckDialog: {
      getProps: () => ({ visible: true, vis: false, loading: true }),
      emit: () => { emitted += 1 },
    },
  }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getComponent(name) {
        return components[name] || null
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      publish_wait_attempts: 0,
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(emitted, 0)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.publish_wait_attempts, 1)
  assert.match(result.meta.shared.current_store, /PC端提交发布等待 1\/12/)
})

test('wait_publish_result reopens new desc publish only for final readback', async () => {
  const currentRows = [{
    '款号': '208425107212',
    '商品ID': '999412782684',
    '下载结果': '已下载',
    '上传结果': '已上传',
    '本地文件': '/tmp/detail-01.jpg',
  }]
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      pc_detail_target: 'descRepublicOfSell',
      publish_wait_attempts: 0,
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: currentRows,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/success.htm?isSuccess=true&primaryId=999412782684',
    },
    documentOverride: {
      title: '商品提交成功',
      body: { innerText: '商品提交成功 商品ID：999412782684 继续发布 查看商品 编辑商品' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {},
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'reopen_after_final_publish')
  assert.match(result.meta.shared.pc_publish_note, /PC端新版详情已提交发布/)
  assert.match(result.meta.shared.pc_publish_note, /无需旧版手机端导入/)
  assert.match(result.meta.shared.current_store, /读回校验/)
})

test('wait_publish_result keeps legacy PC publish on mobile sync path', async () => {
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      pc_detail_target: 'tmDescription',
      publish_wait_attempts: 0,
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/success.htm?isSuccess=true&primaryId=999412782684',
    },
    documentOverride: {
      title: '商品提交成功',
      body: { innerText: '商品提交成功 商品ID：999412782684 继续发布 查看商品 编辑商品' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {},
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'reopen_after_pc_publish')
  assert.match(result.meta.shared.current_store, /同步手机端详情/)
})

test('wait_publish_result reopens after final success when PC detail images need readback verification', async () => {
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'final',
      publish_wait_attempts: 0,
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/detail-01.jpg', __category: 'pc_detail' },
      ],
      uploaded_by_category: {
        pc_detail: [
          { url: 'https://img.alicdn.com/new-detail-1.jpg' },
        ],
      },
      pc_publish_note: 'PC端详情已提交发布',
      mobile_sync_note: '手机端详情API同步完成',
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/success.htm?isSuccess=true&primaryId=999412782684',
    },
    documentOverride: {
      title: '商品提交成功',
      body: { innerText: '商品提交成功 商品ID：999412782684' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {},
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'reopen_after_final_publish')
  assert.match(result.meta.shared.current_store, /读回校验详情/)
})

test('wait_final_readback_tmall_ready completes only after PC and mobile detail contain uploaded detail images', async () => {
  const pcUrls = [
    'https://img.alicdn.com/new-detail-1.jpg',
    'https://img.alicdn.com/new-detail-2.jpg',
  ]
  const modularDesc = [{
    id: 'detail',
    name: '旧版详情',
    content: `<p><img src="${pcUrls[0]}"/></p><p><img src="${pcUrls[1]}"/></p>`,
  }]
  const mobile = {
    descContainer: {
      detail: `<wapDesc><img>${pcUrls[0]}</img><img>${pcUrls[1]}</img></wapDesc>`,
      nativeDetail: JSON.stringify({
        data: {
          children: pcUrls.map(url => ({ params: { picUrl: url } })),
        },
      }),
    },
  }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return modularDesc
      if (name === 'descForShenbiMobile') return mobile
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descForShenbiMobile: mobile } }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_final_readback_tmall_ready',
    shared: {
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/detail-01.jpg', __category: 'pc_detail' },
      ],
      uploaded_by_category: {
        pc_detail: pcUrls.map(url => ({ url })),
      },
      pc_publish_note: 'PC端详情已提交发布',
      mobile_sync_note: '手机端详情API同步完成',
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品编辑' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'complete')
  assert.equal(result.data[0]['执行结果'], '更新完成')
  assert.match(result.data[0]['备注'], /发布后读回校验通过/)
})

test('wait_final_readback_tmall_ready accepts new desc same component without old mobile detail', async () => {
  const pcUrls = [
    'https://img.alicdn.com/new-detail-1.jpg',
    'https://img.alicdn.com/new-detail-2.jpg',
  ]
  const newDesc = newDescValueFromUrls(pcUrls)
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'descRepublicOfSell') return newDesc
      if (name === 'descForShenbiMobile') return undefined
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descRepublicOfSell: newDesc } }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_final_readback_tmall_ready',
    shared: {
      current_job: {
        item_id: '1065477260163',
        style_code: '208326140201',
      },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/detail-01.jpg', __category: 'pc_detail' },
      ],
      uploaded_by_category: {
        pc_detail: pcUrls.map(url => ({ url })),
      },
      pc_detail_target: 'descRepublicOfSell',
      pc_publish_note: '新版详情已提交发布',
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1065477260163',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品编辑' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'complete')
  assert.equal(result.data[0]['执行结果'], '更新完成')
  assert.match(result.data[0]['备注'], /新版详情同组件发布/)
  assert.doesNotMatch(result.data[0]['备注'], /手机缺失/)
})

test('wait_final_readback_tmall_ready submits once before moving from editor to next job', async () => {
  const pcUrls = [
    'https://img.alicdn.com/new-detail-1.jpg',
    'https://img.alicdn.com/new-detail-2.jpg',
  ]
  const newDesc = newDescValueFromUrls(pcUrls)
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'descRepublicOfSell') return newDesc
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descRepublicOfSell: newDesc } }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_final_readback_tmall_ready',
    shared: {
      jobs: [
        { item_id: '1065477260163', style_code: '208326140201', cloud_path: 'cloud-a' },
        { item_id: '1065506128863', style_code: '204326140101', cloud_path: 'cloud-b' },
      ],
      job_index: 0,
      current_job: {
        item_id: '1065477260163',
        style_code: '208326140201',
      },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/detail-01.jpg', __category: 'pc_detail' },
      ],
      uploaded_by_category: {
        pc_detail: pcUrls.map(url => ({ url })),
      },
      pc_detail_target: 'descRepublicOfSell',
      pc_publish_note: '新版详情已提交发布',
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1065477260163',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品编辑 提交' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'submit_after_final_readback_exit')
  assert.equal(result.meta.shared.final_detail_readback_verified, true)
  assert.equal(result.meta.shared.final_readback_completed_rows[0]['执行结果'], '更新完成')
  assert.match(result.meta.shared.current_store, /提交一次退出天猫编辑页/)
})

test('submit_after_final_readback_exit clicks submit before waiting for next-job handoff', async () => {
  let clicked = 0
  const submit = fakeElement('提交', {
    left: 790,
    className: 'next-btn next-large next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  submit.tagName = 'BUTTON'
  const { result } = await runScript({
    phase: 'submit_after_final_readback_exit',
    shared: {
      current_job: {
        item_id: '1065477260163',
        style_code: '208326140201',
      },
      final_readback_completed_rows: [
        { '执行结果': '更新完成', '备注': '发布后读回校验通过' },
      ],
    },
    windowOverride: loadedTmallForm('1065477260163'),
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1065477260163',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品编辑 提交' },
      querySelectorAll() {
        return [submit]
      },
    },
  })

  assert.equal(clicked, 1)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.after_final_readback_exit_submit, true)
  assert.equal(result.meta.shared.last_submit_method, 'dom_click_exit_after_readback')
})

test('wait_publish_result advances to next job after exit submit succeeds', async () => {
  const completedRows = [
    { '执行结果': '更新完成', '备注': '发布后读回校验通过', __category: 'pc_detail' },
  ]
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      jobs: [
        { item_id: '1065477260163', style_code: '208326140201', cloud_path: 'cloud-a' },
        { item_id: '1065506128863', style_code: '204326140101', cloud_path: 'cloud-b' },
      ],
      job_index: 0,
      current_job: {
        item_id: '1065477260163',
        style_code: '208326140201',
      },
      current_result_rows: completedRows,
      final_readback_completed_rows: completedRows,
      after_final_readback_exit_submit: true,
      publish_stage: 'final',
      publish_wait_attempts: 0,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/success.htm?id=1065477260163',
    },
    documentOverride: {
      title: '商品提交成功',
      body: { innerText: '商品提交成功' },
      querySelectorAll() {
        return []
      },
    },
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'prepare_job')
  assert.equal(result.meta.shared.job_index, 1)
  assert.equal(result.meta.shared.current_buyer_id, '1065506128863')
  assert.equal(result.meta.shared.current_store, 'cloud-b')
  assert.equal(result.meta.shared.result_rows[0]['执行结果'], '更新完成')
})

test('wait_final_readback_tmall_ready accepts transformed mobile URLs after verified old editor save', async () => {
  const pcUrls = [
    'https://img.alicdn.com/new-detail-1.jpg',
    'https://img.alicdn.com/new-detail-2.jpg',
  ]
  const modularDesc = [{
    id: 'detail',
    name: '旧版详情',
    content: `<p><img src="${pcUrls[0]}"/></p><p><img src="${pcUrls[1]}"/></p>`,
  }]
  const mobile = {
    descContainer: {
      detail: '<wapDesc><img>https://img.alicdn.com/mobile-generated-1.jpg</img><img>https://img.alicdn.com/mobile-generated-2.jpg</img></wapDesc>',
      nativeDetail: JSON.stringify({
        data: {
          children: [
            { params: { picUrl: 'https://img.alicdn.com/mobile-generated-1.jpg' } },
            { params: { picUrl: 'https://img.alicdn.com/mobile-generated-2.jpg' } },
          ],
        },
      }),
    },
  }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return modularDesc
      if (name === 'descForShenbiMobile') return mobile
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descForShenbiMobile: mobile } }
      },
    },
  }

  const { result } = await runScript({
    phase: 'wait_final_readback_tmall_ready',
    shared: {
      current_job: { item_id: '999412782684', style_code: '208425107212' },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/detail-01.jpg', __category: 'pc_detail' },
      ],
      uploaded_by_category: {
        pc_detail: pcUrls.map(url => ({ url })),
      },
      mobile_editor_imported: { ok: true },
      mobile_editor_saved: { ok: true },
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品编辑' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'complete')
  assert.equal(result.data[0]['执行结果'], '更新完成')
  assert.match(result.data[0]['备注'], /天猫已重生成手机图URL/)
})

test('wait_final_readback_tmall_ready accepts PC detail skip when pre-apply visual match proved equality', async () => {
  const uploadedUrls = [
    'https://img.alicdn.com/uploaded-detail-1.jpg',
    'https://img.alicdn.com/uploaded-detail-2.jpg',
  ]
  const existingUrls = [
    'https://img.alicdn.com/existing-detail-1.jpg',
    'https://img.alicdn.com/existing-detail-2.jpg',
  ]
  const modularDesc = [{
    id: 'detail',
    name: '旧版详情',
    content: existingUrls.map(url => `<p><img src="${url}"/></p>`).join(''),
  }]
  const mobile = {
    descContainer: {
      detail: '<wapDesc><img>https://img.alicdn.com/mobile-generated-1.jpg</img><img>https://img.alicdn.com/mobile-generated-2.jpg</img></wapDesc>',
      nativeDetail: JSON.stringify({
        data: {
          children: [
            { params: { picUrl: 'https://img.alicdn.com/mobile-generated-1.jpg' } },
            { params: { picUrl: 'https://img.alicdn.com/mobile-generated-2.jpg' } },
          ],
        },
      }),
    },
  }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return modularDesc
      if (name === 'descForShenbiMobile') return mobile
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descForShenbiMobile: mobile } }
      },
    },
  }

  const { result } = await runScript({
    phase: 'wait_final_readback_tmall_ready',
    shared: {
      current_job: { item_id: '1010470516370', style_code: '208126156202' },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/detail-01.jpg', __category: 'pc_detail' },
      ],
      uploaded_by_category: {
        pc_detail: uploadedUrls.map(url => ({ url })),
      },
      pc_detail_skip_replacement: true,
      pc_detail_already_match: {
        matched: true,
        method: 'visual_hash',
        currentUrls: existingUrls,
        expectedUrls: uploadedUrls,
      },
      mobile_editor_imported: { ok: true },
      mobile_editor_saved: { ok: true },
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1010470516370',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品编辑' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'complete')
  assert.equal(result.data[0]['执行结果'], '更新完成')
  assert.match(result.data[0]['备注'], /PC详情本轮跳过替换/)
  assert.match(result.data[0]['备注'], /天猫已重生成手机图URL/)
})

test('wait_final_readback_tmall_ready verifies mobile against current PC urls after skip replacement', async () => {
  const uploadedUrls = [
    'https://img.alicdn.com/uploaded-detail-1.jpg',
    'https://img.alicdn.com/uploaded-detail-2.jpg',
  ]
  const existingUrls = [
    'https://img.alicdn.com/existing-detail-1.jpg',
    'https://img.alicdn.com/existing-detail-2.jpg',
  ]
  const modularDesc = [{
    id: 'detail',
    name: '旧版详情',
    content: existingUrls.map(url => `<p><img src="${url}"/></p>`).join(''),
  }]
  const mobile = {
    descContainer: {
      detail: `<wapDesc>${existingUrls.map(url => `<img>${url}</img>`).join('')}</wapDesc>`,
      nativeDetail: JSON.stringify({
        data: {
          children: existingUrls.map(url => ({ params: { picUrl: url } })),
        },
      }),
    },
  }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return modularDesc
      if (name === 'descForShenbiMobile') return mobile
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descForShenbiMobile: mobile } }
      },
    },
  }

  const { result } = await runScript({
    phase: 'wait_final_readback_tmall_ready',
    shared: {
      current_job: { item_id: '1065477260163', style_code: '208326140201' },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/detail-01.jpg', __category: 'pc_detail' },
      ],
      uploaded_by_category: {
        pc_detail: uploadedUrls.map(url => ({ url })),
      },
      pc_detail_skip_replacement: true,
      pc_detail_already_match: {
        matched: true,
        method: 'visual_hash',
        currentUrls: existingUrls,
        expectedUrls: uploadedUrls,
      },
      mobile_sync_note: '已通过API导入电脑端详情',
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1065477260163',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品编辑' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'complete')
  assert.equal(result.data[0]['执行结果'], '更新完成')
  assert.match(result.data[0]['备注'], /PC详情本轮跳过替换/)
  assert.match(result.data[0]['备注'], /手机详情 2 张/)
  assert.doesNotMatch(result.data[0]['备注'], /手机缺失/)
})

test('wait_final_readback_tmall_ready switches to old description before failing missing detail readback', async () => {
  const returnOld = fakeElement('返回旧版图文描述', { left: 1680 })
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return []
      if (name === 'descForShenbiMobile') return { descContainer: { detail: '<wapDesc></wapDesc>' } }
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return { formValues: { descForShenbiMobile: { descContainer: { detail: '<wapDesc></wapDesc>' } } } }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_final_readback_tmall_ready',
    shared: {
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/detail-01.jpg', __category: 'pc_detail' },
      ],
      uploaded_by_category: {
        pc_detail: [{ url: 'https://img.alicdn.com/new-detail-1.jpg' }],
      },
      pc_detail_target: 'tmDescription',
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品编辑 返回旧版图文描述' },
      querySelectorAll(selector) {
        if (String(selector).includes('input')) return []
        return [returnOld]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'cdp_clicks')
  assert.equal(result.meta.next_phase, 'wait_final_readback_tmall_ready')
  assert.equal(result.meta.shared.final_readback_returned_old, true)
  assert.match(result.meta.shared.current_store, /切回旧版图文描述/)
})

test('wait_publish_result does not reopen mobile editor when new desc submit is pending confirmation', async () => {
  const currentRows = [{
    '款号': '208425107212',
    '商品ID': '999412782684',
    '下载结果': '已下载',
    '上传结果': '已上传',
    '本地文件': '/tmp/detail-01.jpg',
  }]
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      pc_detail_target: 'descRepublicOfSell',
      publish_wait_attempts: 12,
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: currentRows,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品发布 提交' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {},
  })

  assert.equal(result.meta.action, 'complete')
  assert.equal(result.meta.next_phase, undefined)
  assert.equal(result.data[0]['执行结果'], '提交待确认')
  assert.match(result.data[0]['备注'], /无需旧版手机端导入/)
})

test('wait_publish_result cools down after Taobao operation-speed warning', async () => {
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getComponent() {
        return null
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      publish_wait_attempts: 0,
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '警告 亲，您的操作速度太快了，请您稍等一会儿再试 确定' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.sleep_ms, 90000)
  assert.equal(result.meta.shared.publish_speed_limit_count, 1)
  assert.match(result.meta.shared.current_store, /淘宝操作频率限制/)
})

test('wait_reopened_tmall_ready sends new desc directly to final readback without mobile sync', async () => {
  const newDesc = {
    descPageCommitParam: {
      templateContent: JSON.stringify({ groups: [], sellergroups: [] }),
    },
  }
  const models = { global: { _tb_token_: 'global-token' }, formValues: {} }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'outerId') return '208425107212'
      return models.formValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return models
      },
      updateModels(update) {
        Object.assign(models, update)
      },
      getComponent() {
        return null
      },
    },
  }
  const fetchCalls = []
  const { result } = await runScript({
    phase: 'wait_reopened_tmall_ready',
    shared: {
      publish_stage: 'pc',
      pc_detail_target: 'descRepublicOfSell',
      pc_publish_note: 'PC端新版详情已提交发布',
      applied_desc_republic_of_sell: newDesc,
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      cookie: '',
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
    fetchImpl: async (url, init = {}) => {
      fetchCalls.push({ url: String(url), body: String(init.body || '') })
      return jsonResponse({ success: true })
    },
  })

  assert.equal(result.meta.next_phase, 'wait_final_readback_tmall_ready')
  assert.equal(models.formValues.descRepublicOfSell, undefined)
  assert.equal(fetchCalls.length, 0)
  assert.match(result.meta.shared.pc_publish_note, /无需旧版手机端详情同步/)
  assert.match(result.meta.shared.current_store, /最终读回校验/)
})

test('wait_reopened_tmall_ready reapplies modular PC detail before mobile sync', async () => {
  const oldModules = [{
    id: 1,
    name: '宝贝详情',
    content: '<p><img src="https://img.alicdn.com/old-detail.jpg"/></p>',
  }]
  const appliedModules = [{
    id: 1,
    name: '宝贝详情',
    content: '<p><img src="https://img.alicdn.com/new-detail.jpg"/></p>',
  }]
  const models = { formValues: { modularDesc: oldModules, descType: { value: 1 } } }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'outerId') return '208926179201'
      return models.formValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return models
      },
      updateModels(update) {
        Object.assign(models, update)
      },
      getComponent() {
        return null
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_reopened_tmall_ready',
    shared: {
      publish_stage: 'pc',
      pc_detail_target: 'modularDesc',
      pc_publish_note: 'PC端详情已提交发布',
      applied_modular_desc: appliedModules,
      applied_desc_type: { text: '使用文本编辑', value: 0 },
      current_job: {
        item_id: '1012647077224',
        style_code: '208926179201',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1012647077224',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'sync_mobile_detail_api')
  assert.equal(result.meta.shared.modular_desc_reapplied_after_reopen, true)
  assert.deepEqual(models.formValues.descType, { text: '使用文本编辑', value: 0 })
  assert.equal(models.formValues.modularDesc, appliedModules)
  assert.match(result.meta.shared.pc_publish_note, /已切换文本PC详情并回写PC详情模块/)
})

test('wait_reopened_tmall_ready reapplies legacy html PC detail after switching text editor', async () => {
  const oldHtml = '<p><img src="https://img.alicdn.com/old-detail.jpg"/></p>'
  const appliedHtml = '<p><img src="https://img.alicdn.com/new-detail.jpg"/></p>'
  const models = {
    formValues: {
      tmDescription: oldHtml,
      descType: { text: '使用旺铺详情编辑器', value: 1 },
    },
  }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'outerId') return '208926179201'
      return models.formValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return models
      },
      updateModels(update) {
        Object.assign(models, update)
      },
      getComponent() {
        return null
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_reopened_tmall_ready',
    shared: {
      publish_stage: 'pc',
      pc_detail_target: 'tmDescription',
      pc_publish_note: 'PC端详情已提交发布',
      applied_pc_detail_html: appliedHtml,
      applied_desc_type: { text: '使用文本编辑', value: 0 },
      current_job: {
        item_id: '1012647077224',
        style_code: '208926179201',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1012647077224',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'sync_mobile_detail_api')
  assert.equal(result.meta.shared.legacy_html_reapplied_after_reopen, true)
  assert.deepEqual(models.formValues.descType, { text: '使用文本编辑', value: 0 })
  assert.equal(models.formValues.tmDescription, appliedHtml)
  assert.match(result.meta.shared.pc_publish_note, /已切换文本PC详情并回写旧版PC详情/)
})

test('wait_reopened_tmall_ready reapplies Shenbi PC detail before mobile sync', async () => {
  const shenbiPcValue = {
    detail: '<div><img src="https://img.alicdn.com/new-detail.jpg"/></div>',
  }
  const models = { formValues: { descForShenbiPc: { detail: '' } } }
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'outerId') return '208926179201'
      return models.formValues[name]
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getModels() {
        return models
      },
      updateModels(update) {
        Object.assign(models, update)
      },
      getComponent() {
        return null
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_reopened_tmall_ready',
    shared: {
      publish_stage: 'pc',
      pc_detail_target: 'descForShenbiPc',
      pc_publish_note: 'PC端详情已提交发布',
      applied_desc_for_shenbi_pc: shenbiPcValue,
      current_job: {
        item_id: '1012647077224',
        style_code: '208926179201',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1012647077224',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.next_phase, 'sync_mobile_detail_api')
  assert.equal(result.meta.shared.shenbi_pc_reapplied_after_reopen, true)
  assert.equal(models.formValues.descForShenbiPc, shenbiPcValue)
  assert.match(result.meta.shared.pc_publish_note, /已回写神笔PC详情/)
})

test('wait_reopened_tmall_ready re-enters editor from Tmall success page', async () => {
  const edit = fakeElement('编辑商品', { left: 766 })
  edit.tagName = 'A'
  edit.href = 'https://upload.taobao.com/auction/publish/edit.htm?item_num_id=999412782684&auto=false'
  const { result, location } = await runScript({
    phase: 'wait_reopened_tmall_ready',
    shared: {
      tmall_wait_attempts: 0,
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/success.htm?isSuccess=true&primaryId=999412782684',
    },
    documentOverride: {
      title: '商品提交成功',
      body: { innerText: '商品提交成功 商品ID：999412782684 继续发布 查看商品 编辑商品' },
      querySelectorAll() {
        return [edit]
      },
    },
    windowOverride: {},
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'wait_reopened_tmall_ready')
  assert.equal(location.href, 'https://upload.taobao.com/auction/publish/edit.htm?item_num_id=999412782684&auto=false')
  assert.equal(result.meta.shared.reopened_after_pc_publish, true)
  assert.match(result.meta.shared.current_store, /从成功页进入编辑商品/)
})

test('submit_pc_publish clicks DOM submit before trying API submit', async () => {
  let fetchCalls = 0
  let clicked = 0
  const submit = fakeElement('提交', {
    left: 790,
    className: 'next-btn next-large next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  submit.tagName = 'BUTTON'
  const { result } = await runScript({
    phase: 'submit_pc_publish',
    shared: {
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
    },
    windowOverride: loadedTmallForm('999412782684'),
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品发布 提交' },
      querySelectorAll() {
        return [submit]
      },
    },
    fetchImpl: async () => {
      fetchCalls += 1
      return jsonResponse({ success: true })
    },
  })

  assert.equal(clicked, 1)
  assert.equal(fetchCalls, 0)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.last_submit_method, 'dom_click')
})

test('submit_pc_publish does not force raw payload submit for legacy PC detail mobile-editor flow', async () => {
  const fetchCalls = []
  let clicked = 0
  const submit = fakeElement('提交', {
    left: 790,
    className: 'next-btn next-large next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  submit.tagName = 'BUTTON'
  const models = {
    global: { itemId: '999412782684', catId: '50012487' },
    formValues: {
      modularDesc: [{
        id: 'detail',
        content: '<p><img src="https://img.alicdn.com/new-detail-1.jpg"/></p>',
      }],
    },
  }
  const { result } = await runScript({
    phase: 'submit_pc_publish',
    shared: {
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
      uploaded_by_category: {
        pc_detail: [{ url: 'https://img.alicdn.com/new-detail-1.jpg' }],
      },
      pc_detail_target: 'modularDesc',
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品发布 提交' },
      querySelectorAll() {
        return [submit]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return {
            getGlobal() {
              return models.global
            },
            engine: {
              getModels() {
                return models
              },
            },
          }
        },
      },
    },
    fetchImpl: async (url, options = {}) => {
      fetchCalls.push({ url, body: String(options.body || '') })
      return jsonResponse({ success: true })
    },
  })

  assert.equal(clicked, 1)
  assert.equal(fetchCalls.length, 0)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.last_submit_method, 'dom_click')
})

test('submit_pc_publish api_first still avoids raw submit.htm for legacy PC first publish', async () => {
  const fetchCalls = []
  let clicked = 0
  const submit = fakeElement('提交', {
    left: 790,
    className: 'next-btn next-large next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  submit.tagName = 'BUTTON'
  const { result } = await runScript({
    phase: 'submit_pc_publish',
    params: {
      tmall_submit_mode: 'api_first',
    },
    shared: {
      current_job: {
        item_id: '1004440515770',
        style_code: '208126104202',
      },
      current_result_rows: [],
      uploaded_by_category: {
        pc_detail: [{ url: 'https://img.alicdn.com/new-detail-1.jpg' }],
      },
      pc_detail_target: 'modularDesc',
    },
    windowOverride: loadedTmallForm('1004440515770'),
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1004440515770',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品发布 提交' },
      querySelectorAll() {
        return [submit]
      },
    },
    fetchImpl: async (url, options = {}) => {
      fetchCalls.push({ url, body: String(options.body || '') })
      return jsonResponse({ success: true })
    },
  })

  assert.equal(clicked, 1)
  assert.equal(fetchCalls.length, 0)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.last_submit_method, 'dom_click')
})

test('submit_pc_publish posts raw payload only when API submit mode is explicit', async () => {
  const fetchCalls = []
  let clicked = 0
  const submit = fakeElement('提交', {
    left: 790,
    className: 'next-btn next-large next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  submit.tagName = 'BUTTON'
  const models = {
    global: { itemId: '999412782684', catId: '50012487' },
    formValues: {
      modularDesc: [{
        id: 'detail',
        content: '<p><img src="https://img.alicdn.com/new-detail-1.jpg"/></p>',
      }],
    },
  }
  const { result } = await runScript({
    phase: 'submit_pc_publish',
    params: {
      tmall_submit_mode: 'api',
    },
    shared: {
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
      uploaded_by_category: {
        pc_detail: [{ url: 'https://img.alicdn.com/new-detail-1.jpg' }],
      },
      pc_detail_target: 'modularDesc',
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品发布 提交' },
      querySelectorAll() {
        return [submit]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return {
            getGlobal() {
              return models.global
            },
            engine: {
              getModels() {
                return models
              },
            },
          }
        },
      },
    },
    fetchImpl: async (url, options = {}) => {
      fetchCalls.push({ url, body: String(options.body || '') })
      return jsonResponse({ success: true })
    },
  })

  assert.equal(clicked, 0)
  assert.equal(fetchCalls.length, 1)
  assert.match(fetchCalls[0].url, /submit\.htm/)
  assert.match(decodeURIComponent(fetchCalls[0].body), /new-detail-1\.jpg/)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.last_submit_method, 'http_post')
})

test('submit_final_publish posts raw payload for new desc before DOM click', async () => {
  const fetchCalls = []
  let clicked = 0
  const submit = fakeElement('提交', {
    left: 790,
    className: 'next-btn next-large next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  submit.tagName = 'BUTTON'
  const models = {
    global: { itemId: '1065477260163', catId: '50012487' },
    formValues: {
      descRepublicOfSell: {
        descPageCommitParam: {
          templateContent: '{"groups":[]}',
          changed: true,
        },
      },
    },
  }
  const { result } = await runScript({
    phase: 'submit_final_publish',
    shared: {
      current_job: {
        item_id: '1065477260163',
        style_code: '208326140201',
      },
      current_result_rows: [],
      uploaded_by_category: {
        pc_detail: [{ url: 'https://img.alicdn.com/new-detail-1.jpg' }],
      },
      pc_detail_target: 'descRepublicOfSell',
      applied_desc_republic_of_sell: true,
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1065477260163',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品发布 提交' },
      querySelectorAll() {
        return [submit]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return {
            getGlobal() {
              return models.global
            },
            engine: {
              getModels() {
                return models
              },
              getComponent() {
                return null
              },
            },
          }
        },
      },
    },
    fetchImpl: async (url, options = {}) => {
      fetchCalls.push({ url, body: String(options.body || '') })
      return jsonResponse({ success: true })
    },
  })

  assert.equal(clicked, 0)
  assert.equal(fetchCalls.length, 1)
  assert.match(fetchCalls[0].url, /submit\.htm/)
  assert.match(decodeURIComponent(fetchCalls[0].body), /descRepublicOfSell/)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.publish_stage, 'final')
  assert.equal(result.meta.shared.last_submit_method, 'http_post')
})

test('Tmall blocks saving and publishing when task, URL and loaded form identify different products', async () => {
  const itemId = '1065477260163'
  const href = `https://sell.publish.tmall.com/tmall/publish.htm?id=${itemId}`
  const model = { descRepublicOfSell: { descPageCommitParam: { templateContent: '{"groups":[]}' } } }
  let clicks = 0
  let writes = 0
  let modelUpdates = 0
  const submit = fakeElement('提交发布', { onClick: () => { clicks += 1 } })
  submit.tagName = 'BUTTON'
  for (const [badHref, modelId] of [
    [href, '999412782684'],
    [href, ''],
    [`${href}9`, itemId],
    [`https://sell.publish.tmall.com/tmall/publish.htm?ref=${itemId}`, itemId],
  ]) {
    const windowOverride = loadedTmallForm(modelId, model)
    const state = windowOverride.__SELL_STATE__.getState()
    state.engine.updateModels = () => { modelUpdates += 1 }
    windowOverride.__SELL_STATE__.getState = () => state
    for (const phase of ['apply_tmall_draft', 'submit_pc_publish', 'submit_final_publish', 'submit_after_final_readback_exit']) {
      const { result } = await runScript({
        phase,
        shared: {
          current_job: { item_id: itemId, execute_mode: 'publish_and_sync_mobile' },
          current_result_rows: [{}],
          uploaded_by_category: { main_1x1: [{ url: 'https://img.alicdn.com/new.jpg' }] },
        },
        locationOverride: { href: badHref },
        documentOverride: { body: { innerText: '商品编辑' }, querySelectorAll: () => [submit] },
        windowOverride,
        fetchImpl: async () => { writes += 1; return jsonResponse({ success: true }) },
      })
      assert.match(result.data[0].备注, /表单商品 ID 未一致/)
    }
  }
  assert.equal(writes, 0)
  assert.equal(clicks, 0)
  assert.equal(modelUpdates, 0)
})

test('Tmall reads the original product after losing an accepted POST without clicking or retrying submit', async () => {
  const itemId = '1065477260163'
  const href = `https://sell.publish.tmall.com/tmall/publish.htm?id=${itemId}`
  const templateContent = '{"groups":[{"images":["https://img.alicdn.com/new.jpg"]}]}'
  const values = { descRepublicOfSell: { descPageCommitParam: { templateContent } } }
  let clicks = 0
  const submit = fakeElement('提交发布', { onClick: () => { clicks += 1 } })
  submit.tagName = 'BUTTON'
  const writes = []
  let persistedValues
  const doc = { body: { innerText: '商品编辑' }, querySelectorAll: () => [submit] }
  const fetchImpl = async (url, init) => {
    writes.push([url, init.body.get('itemId')])
    persistedValues = JSON.parse(init.body.get('jsonBody'))
    throw new Error('response lost after acceptance')
  }
  const { result: lost } = await runScript({
    phase: 'submit_final_publish',
    shared: {
      current_job: { item_id: itemId },
      current_result_rows: [{}],
      pc_detail_target: 'descRepublicOfSell',
    },
    locationOverride: { href },
    documentOverride: doc,
    windowOverride: loadedTmallForm(itemId, values),
    fetchImpl,
  })
  assert.equal(lost.meta.next_phase, 'reopen_after_final_publish')
  assert.equal(lost.meta.shared.unknown_publish.itemId, itemId)
  assert.equal(lost.meta.shared.unknown_publish.fields.descRepublicOfSell, templateContent)
  const { result: reopened, location } = await runScript({
    phase: lost.meta.next_phase,
    shared: lost.meta.shared,
    locationOverride: { href: `${href}9` }, documentOverride: doc, fetchImpl,
  })
  assert.equal(location.href, href)
  const { result: readback } = await runScript({
    phase: reopened.meta.next_phase,
    shared: reopened.meta.shared,
    locationOverride: { href }, documentOverride: doc,
    windowOverride: loadedTmallForm(itemId, persistedValues), fetchImpl,
  })
  assert.equal(readback.data[0].执行结果, '提交待确认')
  assert.match(readback.data[0].备注, /表单内容已回读一致/)
  assert.deepEqual(writes, [['submit.htm', itemId]])
  assert.equal(clicks, 0)
  const { result: resumed } = await runScript({
    phase: 'submit_final_publish',
    shared: lost.meta.shared,
    locationOverride: { href },
    documentOverride: { body: { innerText: '商品编辑' }, querySelectorAll: () => [] },
    windowOverride: loadedTmallForm(itemId, values),
    fetchImpl,
  })
  assert.equal(resumed.meta.next_phase, 'reopen_after_final_publish')
  assert.deepEqual(writes, [['submit.htm', itemId]])
})

test('submit_final_publish keeps API-first when new desc replacement was skipped as already matching', async () => {
  const fetchCalls = []
  let clicked = 0
  const submit = fakeElement('提交', {
    left: 790,
    className: 'next-btn next-large next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  submit.tagName = 'BUTTON'
  const models = {
    global: { itemId: '1065478568738', catId: '50012487' },
    formValues: {
      descRepublicOfSell: {
        descPageCommitParam: {
          templateContent: '{"groups":[{"components":[]}]}',
          changed: false,
        },
      },
    },
  }
  const { result } = await runScript({
    phase: 'submit_final_publish',
    shared: {
      current_job: {
        item_id: '1065478568738',
        style_code: '204326140101',
      },
      current_result_rows: [],
      uploaded_by_category: {
        pc_detail: [{ url: 'https://img.alicdn.com/current-detail-1.jpg' }],
      },
      pc_detail_target: 'descRepublicOfSell',
      pc_detail_skip_replacement: true,
      pc_detail_already_match: {
        matched: true,
        method: 'visual_hash',
        currentUrls: ['https://img.alicdn.com/current-detail-1.jpg'],
      },
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=1065478568738',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品发布 提交' },
      querySelectorAll() {
        return [submit]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return {
            getGlobal() {
              return models.global
            },
            engine: {
              getModels() {
                return models
              },
              getComponent() {
                return null
              },
            },
          }
        },
      },
    },
    fetchImpl: async (url, options = {}) => {
      fetchCalls.push({ url, body: String(options.body || '') })
      return jsonResponse({ success: true })
    },
  })

  assert.equal(clicked, 0)
  assert.equal(fetchCalls.length, 1)
  assert.match(fetchCalls[0].url, /submit\.htm/)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.publish_stage, 'final')
  assert.equal(result.meta.shared.last_submit_method, 'http_post')
})

test('wait_publish_result clicks visible DOM risk confirmation before API confirm', async () => {
  let emitted = 0
  let clicked = 0
  const confirm = fakeElement('确认提交', {
    left: 820,
    className: 'next-btn next-medium next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  confirm.tagName = 'BUTTON'
  const dialog = fakeDialog([confirm], '图文详情编辑器升级提示 确认提交 返回修改')
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getComponent(name) {
        if (name !== 'riskWarning') return null
        return {
          getProps: () => ({ visible: true, loading: false }),
          emit: () => { emitted += 1 },
        }
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      publish_wait_attempts: 0,
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '图文详情编辑器升级提示 确认提交 返回修改' },
      querySelectorAll() {
        return [dialog]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(clicked, 1)
  assert.equal(emitted, 0)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.last_confirm_method, 'dom_click')
  assert.deepEqual(plain(result.meta.shared.tmall_upgrade_prompt_confirmed_tokens), ['pc:999412782684'])
})

test('wait_publish_result clicks Tmall attribute update confirmation whenever dialog is present', async () => {
  let clicked = 0
  const confirm = fakeElement('确定', {
    left: 820,
    className: 'next-btn next-medium next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  confirm.tagName = 'BUTTON'
  const dialog = fakeDialog(
    [confirm],
    '商品属性信息更新确定 平台识别到以下2个商品属性信息存在更新，请您判断 属性项 属性原值 属性推荐 操作 采纳 不采纳 确定 取消',
  )
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getComponent() {
        return null
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      publish_wait_attempts: 0,
      current_job: {
        item_id: '976163223767',
        style_code: '208126107201',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=976163223767',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品属性信息更新确定 平台识别到以下2个商品属性信息存在更新，请您判断 确定 取消' },
      querySelectorAll() {
        return [dialog]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(clicked, 1)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.last_confirm_method, 'dom_click_attribute_update')
  assert.deepEqual(plain(result.meta.shared.tmall_attribute_update_confirmed_tokens), ['pc:976163223767'])
  assert.match(result.meta.shared.current_store, /商品属性信息更新确认/)

  const second = await runScript({
    phase: 'wait_publish_result',
    shared: {
      ...result.meta.shared,
      publish_stage: 'pc',
      current_job: {
        item_id: '976163223767',
        style_code: '208126107201',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=976163223767',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品属性信息更新确定 平台识别到以下2个商品属性信息存在更新，请您判断 确定 取消' },
      querySelectorAll() {
        return [dialog]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(clicked, 2)
  assert.equal(second.result.meta.next_phase, 'wait_publish_result')
  assert.equal(second.result.meta.shared.last_confirm_method, 'dom_click_attribute_update')
  assert.match(second.result.meta.shared.current_store, /商品属性信息更新确认/)
})

test('wait_publish_result does not treat the page submit button as a publish confirmation', async () => {
  let clicked = 0
  const submit = fakeElement('提交', {
    left: 790,
    className: 'next-btn next-large next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  submit.tagName = 'BUTTON'
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getComponent() {
        return null
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      publish_wait_attempts: 1,
      current_job: {
        item_id: '898434784795',
        style_code: '208926179211',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=898434784795',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品发布 提交' },
      querySelectorAll() {
        return [submit]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(clicked, 0)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.publish_wait_attempts, 2)
  assert.notEqual(result.meta.shared.last_confirm_method, 'dom_click')
})

test('wait_publish_result does not fail fast when Tmall only suggests product video', async () => {
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getComponent() {
        return null
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      publish_wait_attempts: 1,
      current_job: {
        item_id: '898434784795',
        style_code: '208926179211',
      },
      current_result_rows: [
        { '下载结果': '已下载', '上传结果': '已上传', __category: 'pc_detail', '本地文件': '/tmp/detail.jpg' },
      ],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=898434784795',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '商品发布 错误 (1) 商品属性 填写错误 请至少维护1个商品视频 提交' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'next_phase')
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.publish_wait_attempts, 2)
  assert.match(result.meta.shared.current_store, /提交发布等待 2\/12/)
})

test('wait_publish_result does not click Tmall upgrade prompt confirmation twice', async () => {
  let clicked = 0
  const confirm = fakeElement('确认提交', {
    left: 820,
    className: 'next-btn next-medium next-btn-primary',
    onClick: () => { clicked += 1 },
  })
  confirm.tagName = 'BUTTON'
  const state = {
    getComponentValue(name) {
      if (name === 'mainImagesGroup') return { images: [] }
      if (name === 'threeToFourImages') return []
      if (name === 'guideImageGroup') return { verticalImage: [] }
      if (name === 'modularDesc') return []
      return undefined
    },
    getComponentProps() {
      return {}
    },
    engine: {
      getComponent() {
        return null
      },
    },
  }
  const { result } = await runScript({
    phase: 'wait_publish_result',
    shared: {
      publish_stage: 'pc',
      publish_wait_attempts: 1,
      tmall_upgrade_prompt_confirmed_tokens: ['pc:999412782684'],
      current_job: {
        item_id: '999412782684',
        style_code: '208425107212',
      },
      current_result_rows: [],
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=999412782684',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '图文详情编辑器升级提示 确认提交 返回修改' },
      querySelectorAll() {
        return [confirm]
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(clicked, 0)
  assert.equal(result.meta.next_phase, 'wait_publish_result')
  assert.equal(result.meta.shared.publish_wait_attempts, 2)
  assert.deepEqual(plain(result.meta.shared.tmall_upgrade_prompt_confirmed_tokens), ['pc:999412782684'])
})

test('tmall upload pacing defaults to no per-file delay', async () => {
  const helpers = await loadExports()
  assert.equal(helpers.tmallTimingConfig().uploadBetweenFilesMs, 0)
  const throttled = await loadExports(undefined, { tmall_upload_between_files_ms: 500 })
  assert.equal(throttled.tmallTimingConfig().uploadBetweenFilesMs, 500)
})

test('buildTmallComponentValues creates main images, vertical image, and anchored PC detail replacement', async () => {
  const helpers = await loadExports()
  const values = helpers.buildTmallComponentValues({
    main_1x1: [
      { url: 'https://img.example/1.jpg', width: 800, height: 800, pix: '800x800' },
      { url: 'https://img.example/2.jpg', width: 800, height: 800, pix: '800x800' },
    ],
    micro_1x1: [
      { url: 'https://img.example/3.jpg', width: 800, height: 800, pix: '800x800' },
      { url: 'https://img.example/4.jpg', width: 800, height: 800, pix: '800x800' },
    ],
    main_3x4: [{ url: 'https://img.example/5.jpg' }, { url: 'https://img.example/6.jpg' }],
    micro_3x4: [{ url: 'https://img.example/7.jpg' }, { url: 'https://img.example/8.jpg' }, { url: 'https://img.example/9.jpg' }],
    vertical: [{ url: 'https://img.example/10.jpg' }],
    pc_detail: [{ url: 'https://img.example/detail-1.jpg' }, { url: 'https://img.example/detail-2.jpg' }],
  }, {
    guideImageGroup: { whiteBgImage: [{ url: 'https://img.example/white.jpg' }] },
    modularDesc: [{
      id: 30,
      name: '促销专区',
      content: '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p><p>产品信息</p><p><img src="https://img.example/old.jpg"/></p><p>尺码表</p><p><img src="https://img.example/size.jpg"/></p>',
      custom: false,
    }],
  })

  assert.equal(values.mainImagesGroup.images.length, 4)
  assert.equal(values.threeToFourImages.length, 5)
  assert.deepEqual(plain(values.guideImageGroup.verticalImage), [{ url: 'https://img.example/10.jpg' }])
  assert.deepEqual(plain(values.guideImageGroup.whiteBgImage), [{ url: 'https://img.example/white.jpg' }])
  assert.equal(values.modularDesc.length, 1)
  assert.equal(values.pcDetailReplacement.mode, 'anchored_replace')
  assert.equal(values.pcDetailReplacement.target, 'modularDesc')
  assert.match(values.modularDesc[0].content, /top\.jpg/)
  assert.match(values.modularDesc[0].content, /detail-1\.jpg/)
  assert.match(values.modularDesc[0].content, /detail-2\.jpg/)
  assert.match(values.modularDesc[0].content, /尺码表/)
  assert.match(values.modularDesc[0].content, /size\.jpg/)
  assert.doesNotMatch(values.modularDesc[0].content, /old\.jpg/)
})

test('buildTmallComponentValues replaces image slots from left and preserves trailing originals', async () => {
  const helpers = await loadExports()
  const values = helpers.buildTmallComponentValues({
    main_1x1: [
      { url: 'https://img.example/new-main-1.jpg', width: 1440, height: 1440, pix: '1440x1440' },
      { url: 'https://img.example/new-main-2.jpg', width: 1440, height: 1440, pix: '1440x1440' },
    ],
    micro_1x1: [
      { url: 'https://img.example/new-main-3.jpg', width: 1440, height: 1440, pix: '1440x1440' },
    ],
    main_3x4: [{ url: 'https://img.example/new-3x4-1.jpg' }],
    micro_3x4: [{ url: 'https://img.example/new-3x4-2.jpg' }],
    pc_detail: [],
  }, {
    mainImagesGroup: {
      images: [
        { url: 'https://img.example/old-main-1.jpg' },
        { url: 'https://img.example/old-main-2.jpg' },
        { url: 'https://img.example/old-main-3.jpg' },
        { url: 'https://img.example/old-main-4.jpg' },
        { url: 'https://img.example/old-main-5.jpg' },
      ],
      keep: true,
    },
    threeToFourImages: [
      { url: 'https://img.example/old-3x4-1.jpg' },
      { url: 'https://img.example/old-3x4-2.jpg' },
      { url: 'https://img.example/old-3x4-3.jpg' },
    ],
    modularDesc: [{
      id: 1,
      content: '<p><img src="https://img.example/top.jpg"/></p><p>想要的信息看这里</p>',
    }],
  })

  assert.equal(values.mainImagesGroup.keep, true)
  assert.deepEqual(values.mainImagesGroup.images.map(item => item.url), [
    'https://img.example/new-main-1.jpg',
    'https://img.example/new-main-2.jpg',
    'https://img.example/new-main-3.jpg',
    'https://img.example/old-main-4.jpg',
    'https://img.example/old-main-5.jpg',
  ])
  assert.deepEqual(values.threeToFourImages.map(item => item.url), [
    'https://img.example/new-3x4-1.jpg',
    'https://img.example/new-3x4-2.jpg',
    'https://img.example/old-3x4-3.jpg',
  ])
})

test('apply_tmall_draft mirrors component replacements into Tmall formValues model', async () => {
  const componentValues = {
    mainImagesGroup: { images: [{ url: 'https://img.example/old-main.jpg' }] },
    threeToFourImages: [{ url: 'https://img.example/old-3x4.jpg' }],
    guideImageGroup: { whiteBgImage: [{ url: 'https://img.example/white.jpg' }] },
    modularDesc: [{
      id: 1,
      content: '<p><img src="https://img.example/top.jpg"/></p><p>想要的信息看这里</p>',
    }],
  }
  const models = {
    global: { itemId: '736290773760' },
    formValues: {
      title: '保留原字段',
    },
  }
  const engine = {
    getModels() {
      return models
    },
    updateModels(patch) {
      if (patch.formValues) models.formValues = patch.formValues
    },
    getComponent(name) {
      return {
        emit(eventName, value) {
          assert.equal(eventName, 'change')
          componentValues[name] = value
        },
      }
    },
  }
  const state = {
    engine,
    getComponentValue(name) {
      return componentValues[name]
    },
    getComponentProps() {
      return {}
    },
  }

  const { result } = await runScript({
    phase: 'apply_tmall_draft',
    shared: {
      jobs: [{ item_id: '736290773760', style_code: '208425107212' }],
      current_job: { item_id: '736290773760', style_code: '208425107212', execute_mode: 'upload_draft' },
      current_result_rows: [{ '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/main.jpg' }],
      uploaded_by_category: {
        main_1x1: [{ url: 'https://img.example/new-main.jpg', width: 1440, height: 1440, pix: '1440x1440' }],
        main_3x4: [{ url: 'https://img.example/new-3x4.jpg' }],
        vertical: [{ url: 'https://img.example/new-vertical.jpg' }],
        pc_detail: [],
      },
    },
    locationOverride: {
      href: 'https://sell.publish.tmall.com/tmall/publish.htm?id=736290773760',
    },
    documentOverride: {
      title: '商品编辑',
      body: { innerText: '' },
      querySelectorAll() {
        return []
      },
    },
    windowOverride: {
      __SELL_STATE__: {
        getState() {
          return state
        },
      },
    },
  })

  assert.equal(result.meta.action, 'complete')
  assert.equal(models.formValues.title, '保留原字段')
  assert.equal(models.formValues.mainImagesGroup.images[0].url, 'https://img.example/new-main.jpg')
  assert.equal(models.formValues.threeToFourImages[0].url, 'https://img.example/new-3x4.jpg')
  assert.equal(models.formValues.guideImageGroup.verticalImage[0].url, 'https://img.example/new-vertical.jpg')
  assert.equal(componentValues.mainImagesGroup.images[0].url, 'https://img.example/new-main.jpg')
  assert.match(result.meta.shared.applied_components.mainImagesGroup.method, /form_model/)
})

test('buildTmallComponentValues applies visual anchors to modularDesc replacements', async () => {
  const helpers = await loadExports()
  const values = helpers.buildTmallComponentValues({
    pc_detail: [{ url: 'https://img.example/detail-1.jpg' }],
  }, {
    modularDesc: [{
      id: 30,
      name: '促销专区',
      content: [
        '<p><img src="https://img.example/asia-first.jpg"/></p>',
        '<p><img src="https://img.example/old-middle.jpg"/></p>',
        '<p><img src="https://img.example/white-black-anchor.jpg"/></p>',
        '<p><img src="https://img.example/brand-story.jpg"/></p>',
      ].join(''),
      custom: false,
    }],
    pcDetailVisualAnchors: {
      preserveFirstImage: true,
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'fixed_top',
      stopImageIndex: 2,
      stopAnchorKind: 'white_black_fallback',
      source: 'visual_similarity',
    },
  })

  assert.equal(values.pcDetailReplacement.ok, true)
  assert.equal(values.pcDetailReplacement.target, 'modularDesc')
  assert.equal(values.pcDetailReplacement.stopAnchorKind, 'white_black_fallback')
  assert.equal(values.pcDetailReplacement.preserveFirstImage, true)
  assert.match(values.modularDesc[0].content, /asia-first\.jpg/)
  assert.match(values.modularDesc[0].content, /detail-1\.jpg/)
  assert.match(values.modularDesc[0].content, /white-black-anchor\.jpg/)
  assert.match(values.modularDesc[0].content, /brand-story\.jpg/)
  assert.doesNotMatch(values.modularDesc[0].content, /old-middle\.jpg/)
})

test('buildTmallComponentValues switches visible Shenbi PC detail to text modularDesc mode', async () => {
  const helpers = await loadExports()
  const values = helpers.buildTmallComponentValues({
    pc_detail: [{ url: 'https://img.example/detail-1.jpg' }],
  }, {
    descForShenbiPcVisible: true,
    descForShenbiPc: {
      detail: '<div style="width: 750.0px;height: auto;overflow: hidden;"></div>',
    },
    modularDescVisible: false,
    modularDesc: [{
      id: 30,
      name: '宝贝详情',
      content: [
        '<p><img src="https://img.example/top.jpg"/></p>',
        '<p><img src="https://img.example/old-middle.jpg"/></p>',
        '<p><img src="https://img.example/white-black-anchor.jpg"/></p>',
      ].join(''),
      custom: false,
    }],
    pcDetailVisualAnchors: {
      preserveFirstImage: true,
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'fixed_top',
      stopImageIndex: 2,
      stopAnchorKind: 'white_black_fallback',
    },
  })

  assert.equal(values.pcDetailReplacement.target, 'modularDesc')
  assert.equal(values.pcDetailReplacement.textPcDetailMode, true)
  assert.equal(values.descType.value, 0)
  assert.equal(values.descType.text, '使用文本编辑')
  assert.equal(values.descForShenbiPc, undefined)
  assert.match(values.modularDesc[0].content, /top\.jpg/)
  assert.match(values.modularDesc[0].content, /detail-1\.jpg/)
  assert.match(values.modularDesc[0].content, /white-black-anchor\.jpg/)
})

test('buildTmallComponentValues writes aggregate new desc imgList when modularDesc is hidden', async () => {
  const helpers = await loadExports()
  const aggregateNewDesc = aggregateNewDescValueFromImgs([
    '//img.alicdn.com/top.jpg',
    '//img.alicdn.com/old-middle.jpg',
    '//img.alicdn.com/tail.jpg',
  ])
  const values = helpers.buildTmallComponentValues({
    pc_detail: [{ url: 'https://img.example/detail-1.jpg', width: 1440, height: 1920 }],
  }, {
    descRepublicOfSell: aggregateNewDesc,
    modularDescVisible: false,
    descForShenbiPcVisible: false,
    modularDesc: [{
      id: 30,
      name: '宝贝详情',
      content: [
        '<p><img src="//img.alicdn.com/top.jpg"/></p>',
        '<p><img src="//img.alicdn.com/old-middle.jpg"/></p>',
        '<p><img src="//img.alicdn.com/tail.jpg"/></p>',
      ].join(''),
      custom: false,
    }],
    pcDetailVisualAnchors: {
      preserveFirstImage: true,
      fixedTopImageIndex: 0,
      fixedTopAnchorKind: 'fixed_top',
      stopImageIndex: 2,
      stopAnchorKind: 'white_black_fallback',
    },
  })
  const content = values.descRepublicOfSell.descPageCommitParam.templateContent
  const template = JSON.parse(content)
  const imgList = template.groups[0].imgList

  assert.equal(values.pcDetailReplacement.target, 'descRepublicOfSell')
  assert.equal(values.modularDesc, undefined)
  assert.deepEqual(imgList.map(item => item.img), [
    '//img.alicdn.com/top.jpg',
    'https://img.example/detail-1.jpg',
    '//img.alicdn.com/tail.jpg',
  ])
  assert.equal(imgList[1].width, 1440)
  assert.equal(imgList[1].height, 1920)
})

test('buildTmallComponentValues writes old text PC detail through tmDescription fallback', async () => {
  const helpers = await loadExports()
  const values = helpers.buildTmallComponentValues({
    pc_detail: [{ url: 'https://img.example/detail-1.jpg' }],
  }, {
    descType: { text: '使用旺铺详情编辑器', value: 1 },
    tmDescription: [
      '<p>童装销售额全亚洲第一<img src="https://img.example/top.jpg"/></p>',
      '<p>产品信息</p>',
      '<p><img src="https://img.example/old.jpg"/></p>',
      '<p>尺码表</p>',
      '<p><img src="https://img.example/size.jpg"/></p>',
    ].join(''),
  })

  assert.equal(values.modularDesc, undefined)
  assert.match(values.tmDescription, /detail-1\.jpg/)
  assert.doesNotMatch(values.tmDescription, /old\.jpg/)
  assert.equal(values.pcDetailReplacement.target, 'tmDescription')
  assert.equal(values.descType.value, 0)
  assert.equal(values.descType.text, '使用文本编辑')
})

test('buildTmallSubmitPayload mirrors Tmall submit.htm form fields', async () => {
  const helpers = await loadExports()
  const payload = helpers.buildTmallSubmitPayload({
    title: '测试商品',
    modularDesc: [{ name: '商品参数', content: '<p>PC</p>' }],
  }, {
    id: 693886015421,
    catId: 50012341,
    scUrlDataComp: 'submit-key',
    roleType: 'seller',
    tmSpuPublishType: null,
    scmExtendInfo: { a: 1 },
    _tb_token_: 'token',
  })

  assert.equal(payload.itemId, '693886015421')
  assert.equal(payload.catId, '50012341')
  assert.equal(payload.submitUrlDataKey, 'submit-key')
  assert.equal(payload.roleType, 'seller')
  assert.equal(payload.globalScmExtendInfo, '{"a":1}')
  assert.equal(payload._tb_token_, 'token')
  assert.deepEqual(JSON.parse(payload.jsonBody).modularDesc[0].name, '商品参数')
})

test('apiResponseLooksSuccessful rejects Tmall business errors hidden behind ok true', async () => {
  const helpers = await loadExports()
  const payload = {
    code: 2,
    error: true,
    msg: 'token错误',
    ok: true,
  }

  assert.deepEqual(Array.from(helpers.apiResponseHasErrors(payload)), ['token错误'])
  assert.equal(helpers.apiResponseLooksSuccessful(payload), false)
})

test('buildShenbiMobileValueFromPcModules creates full-image mobile detail from PC modules', async () => {
  const helpers = await loadExports()
  const value = helpers.buildShenbiMobileValueFromPcModules([
    {
      name: '促销专区',
      content: '<p><img src="https://img.example/top.jpg"/></p><p><img src="https://img.example/detail.jpg"/></p>',
    },
    {
      name: '商品尺码表',
      content: '<p><img src="https://img.example/size.jpg"/></p>',
    },
  ], {
    cid: 8,
    descContainer: {
      detail: '<wapDesc></wapDesc>',
      nativeDetail: JSON.stringify({
        data: {
          ID: 'detail_layout_existing',
          type: 'native',
          key: 'sys_list',
          params: { requestMap: '{"see_more":true}' },
          putID: -1,
          children: [{
            ID: 'old',
            type: 'native',
            key: 'detail_container_style7',
            params: {
              childrenStyle: 'sequence',
              picUrl: 'https://img.example/old-mobile-promo.jpg',
            },
            putID: -1,
          }],
        },
      }),
      other: 'keep',
    },
    empty: true,
  }, {
    'https://img.example/detail.jpg': 12345,
  })

  assert.equal(value.cid, 8)
  assert.equal(value.empty, false)
  assert.equal(value.descContainer.other, 'keep')
  assert.match(value.descContainer.detail, /^<wapDesc>/)
  assert.match(value.descContainer.detail, /top\.jpg/)
  assert.match(value.descContainer.detail, /detail\.jpg/)
  assert.match(value.descContainer.detail, /size\.jpg/)
  assert.match(value.descContainer.detail, /size="12345">https:\/\/img\.example\/detail\.jpg/)
  assert.equal(value.descContainer.other, 'keep')
  assert.doesNotMatch(value.descContainer.nativeDetail, /old-mobile-promo\.jpg/)
  assert.match(value.descContainer.nativeDetail, /top\.jpg/)
  assert.match(value.descContainer.nativeDetail, /detail\.jpg/)
  assert.match(value.descContainer.nativeDetail, /size\.jpg/)
})

test('legacy tmDescription urls can rebuild Shenbi mobile native detail', async () => {
  const helpers = await loadExports()
  const html = [
    '<p><img src="https://img.example/top.jpg"/></p>',
    '<p><img src="https://img.example/new-detail.jpg"/></p>',
    '<p><img src="https://img.example/tail.jpg"/></p>',
  ].join('')
  const urls = helpers.pcDetailUrlsFromSource(null, html)
  const value = helpers.buildShenbiMobileValueFromPcUrls(urls, {
    descContainer: {
      detail: '<wapDesc></wapDesc>',
      nativeDetail: JSON.stringify({
        data: {
          ID: 'old-layout',
          type: 'native',
          key: 'sys_list',
          params: { requestMap: '{"see_more":true}' },
          children: [{
            ID: 'old-promo',
            type: 'native',
            key: 'detail_container_style7',
            params: {
              childrenStyle: 'sequence',
              picUrl: 'https://img.example/old-mobile-promo.jpg',
            },
            putID: -1,
          }],
        },
      }),
    },
    empty: true,
  })

  assert.deepEqual(Array.from(urls), [
    'https://img.example/top.jpg',
    'https://img.example/new-detail.jpg',
    'https://img.example/tail.jpg',
  ])
  assert.equal(value.empty, false)
  assert.match(value.descContainer.detail, /top\.jpg/)
  assert.match(value.descContainer.detail, /new-detail\.jpg/)
  assert.match(value.descContainer.detail, /tail\.jpg/)
  assert.doesNotMatch(value.descContainer.nativeDetail, /old-mobile-promo\.jpg/)
  assert.match(value.descContainer.nativeDetail, /top\.jpg/)
  assert.match(value.descContainer.nativeDetail, /new-detail\.jpg/)
  assert.match(value.descContainer.nativeDetail, /tail\.jpg/)
})

test('validateInjectedAsset guards obvious ratio mismatches before upload', async () => {
  const helpers = await loadExports()

  assert.equal(helpers.validateInjectedAsset({ __category: 'main_1x1' }, { width: 800, height: 800 }), '')
  assert.match(
    helpers.validateInjectedAsset({ __category: 'main_1x1' }, { width: 750, height: 1000 }),
    /不是1:1/,
  )
  assert.equal(helpers.validateInjectedAsset({ __category: 'vertical' }, { width: 800, height: 1200 }), '')
})

test('blockingUploadFailureRows detects downloaded images that did not upload cleanly', async () => {
  const helpers = await loadExports()
  const rows = [
    { '下载结果': '已下载', '上传结果': '已上传', '本地文件': '/tmp/ok.jpg' },
    { '下载结果': '已下载', '上传结果': '上传失败', '本地文件': '/tmp/fail.jpg' },
    { '下载结果': '已跳过', '上传结果': '', '本地文件': '' },
  ]

  const failures = helpers.blockingUploadFailureRows(rows)

  assert.equal(failures.length, 1)
  assert.equal(failures[0]['本地文件'], '/tmp/fail.jpg')
})

test('shouldAllowLegacyCountPcDetailReplace only trusts PC detail rows under 01 product packaging', async () => {
  const helpers = await loadExports()
  const productRows = [
    {
      __category: 'pc_detail',
      '下载结果': '已下载',
      '本地文件': '/tmp/detail-01.jpg',
      '云盘路径': '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2025Q4/羽绒优化/208425107212-优化/images/208425107212_01.jpg',
    },
  ]
  const auditRows = [
    {
      __category: 'pc_detail',
      '下载结果': '已下载',
      '本地文件': '/tmp/detail-01.jpg',
      '云盘路径': '品牌视觉部/服饰包装组/巴拉服饰产品包装/04-驻场设计/刘遥/婴幼/425婴幼包装/审核中/208425107212/images/208425107212_01.jpg',
    },
  ]

  assert.equal(helpers.shouldAllowLegacyCountPcDetailReplace(productRows, { execute_mode: 'publish_and_sync_mobile' }), true)
  assert.equal(helpers.shouldAllowLegacyCountPcDetailReplace(auditRows, { execute_mode: 'publish_and_sync_mobile' }), false)
  assert.equal(helpers.shouldAllowLegacyCountPcDetailReplace(productRows, { execute_mode: 'upload_draft' }), false)
})

test('uploadFileToTmall uses Tmall picture-center stream upload endpoint', async () => {
  let seenUrl = ''
  let seenBody = null
  const helpers = await loadExports(async (url, init = {}) => {
    seenUrl = String(url)
    seenBody = init.body
    return jsonResponse({
      success: true,
      object: {
        url: '//img.alicdn.com/imgextra/i1/test/O1CN.jpg',
        fileId: '123',
        pix: '1440x1440',
        size: 1336788,
      },
    })
  })
  const file = new File(['image-bytes'], '1440_1440(天猫).jpg', { type: 'image/jpeg' })

  const url = await helpers.uploadFileToTmall(file, 'main_1x1')

  assert.match(seenUrl, /^https:\/\/stream-upload\.taobao\.com\/api\/upload\.api\?/)
  assert.match(seenUrl, /picCompress=true/)
  assert.equal(seenBody.get('name'), '1440_1440(天猫).jpg')
  assert.equal(seenBody.get('_tb_token_'), 'test-token')
  assert.equal(seenBody.get('water'), 'false')
  assert.equal(seenBody.get('file').name, '1440_1440(天猫).jpg')
  assert.equal(url, 'https://img.alicdn.com/imgextra/i1/test/O1CN.jpg')
})

test('uploadFileToTmall reencodes once for Tmall safety upload rejection', async () => {
  const calls = []
  const documentOverride = {
    cookie: '_tb_token_=test-token',
    createElement(tag) {
      assert.equal(tag, 'canvas')
      return {
        width: 0,
        height: 0,
        getContext() {
          return {
            fillStyle: '',
            fillRect() {},
            drawImage() {},
          }
        },
        toBlob(resolve, type, quality) {
          assert.equal(type, 'image/jpeg')
          assert.equal(quality, 0.92)
          resolve(new Blob(['reencoded-image'], { type: 'image/jpeg' }))
        },
      }
    },
  }
  class FakeImage {
    set src(value) {
      this._src = value
      this.naturalWidth = 620
      this.naturalHeight = 1240
      setTimeout(() => this.onload?.(), 0)
    }
  }
  const helpers = await loadExports(async (url, init = {}) => {
    calls.push({ url: String(url), body: init.body })
    if (calls.length === 1) {
      return jsonResponse({ success: false, message: '图片存在安全问题' })
    }
    return jsonResponse({
      success: true,
      object: {
        url: '//img.alicdn.com/imgextra/i1/test/reencoded.jpg',
      },
    })
  }, {}, {
    document: documentOverride,
    Image: FakeImage,
    URL: {
      createObjectURL(file) {
        assert.equal(file.name, 'unsafe.jpg')
        return 'blob:unsafe'
      },
      revokeObjectURL() {},
    },
  })
  const file = new File(['unsafe-image'], 'unsafe.jpg', { type: 'image/jpeg' })

  const url = await helpers.uploadFileToTmall(file, 'pc_detail')

  assert.equal(calls.length, 2)
  assert.equal(calls[0].body.get('file').name, 'unsafe.jpg')
  assert.equal(calls[1].body.get('file').name, 'unsafe_reencoded.jpg')
  assert.equal(calls[1].body.get('file').type, 'image/jpeg')
  assert.equal(calls[1].body.get('name'), 'unsafe_reencoded.jpg')
  assert.equal(url, 'https://img.alicdn.com/imgextra/i1/test/reencoded.jpg')
})

test('source resolver does not fall back to other Semir mounts unless candidates are configured', async () => {
  const helpers = await loadExports(async (url, init = {}) => {
    if (String(url) === '/fengcloud/1/account/mount') {
      return jsonResponse({
        list: [
          { mount_id: 2023, org_name: '巴拉营运BU-商品' },
          { mount_id: 3283, org_name: '森马视觉' },
        ],
      })
    }
    if (String(url) === '/fengcloud/2/file/search') {
      assert.equal(init.method, 'POST')
      assert.match(String(init.body), /208126140007/)
      return jsonResponse({
        total: 2,
        list: [
          {
            dir: '1',
            filename: '208126140007',
            fullpath: '巴拉货控/02 产品上新模块/2-2 巴拉产品上新/2026年巴拉春/126包装图/鞋品/12.8/208126140007',
          },
          {
            dir: '0',
            ext: 'jpg',
            filename: '208126140007_01.jpg',
            fullpath: '巴拉货控/02 产品上新模块/2-2 巴拉产品上新/2026年巴拉春/126包装图/鞋品/12.8/208126140007/images/208126140007_01.jpg',
          },
        ],
      })
    }
    return jsonResponse({})
  })

  await assert.rejects(() => helpers.resolvePackagingSourceConfig({
    mountName: '巴拉巴拉品牌事业部-市场系统',
    relativePath: '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/208126140007',
    raw: '巴拉巴拉品牌事业部-市场系统//品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/208126140007/',
  }, {
    style_code: '208126140007',
  }), /未找到挂载点/)
})

test('source resolver accepts explicit candidate Semir cloud paths', async () => {
  const helpers = await loadExports(async url => {
    if (String(url) === '/fengcloud/1/account/mount') {
      return jsonResponse({
        list: [
          { mount_id: 1863, org_name: '巴拉巴拉品牌事业部-市场系统' },
          { mount_id: 2023, org_name: '巴拉营运BU-商品' },
        ],
      })
    }
    return jsonResponse({})
  })

  const source = await helpers.resolvePackagingSourceConfig({
    mountName: '巴拉巴拉品牌事业部-市场系统',
    relativePath: '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/208126140007',
    raw: '巴拉巴拉品牌事业部-市场系统//品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/208126140007/',
  }, {
    style_code: '208126140007',
    candidate_cloud_paths: [
      '巴拉营运BU-商品//巴拉货控/02 产品上新模块/2-2 巴拉产品上新/2026年巴拉春/126包装图/鞋品',
    ],
  })

  assert.equal(source.mountId, '1863')
  assert.equal(source.candidateSources.length, 1)
  assert.equal(source.candidateSources[0].mountId, '2023')
  assert.equal(source.candidateSources[0].searchOnly, true)
  assert.match(source.candidateSources[0].relativePath, /126包装图\/鞋品$/)
})

test('prepare_job waits for Semir cloud login timeout instead of failing immediately', async () => {
  const { result } = await runScript({
    phase: 'prepare_job',
    shared: {
      jobs: [{
        style_code: '208126120201',
        item_id: '1026606791165',
        cloud_path: '巴拉巴拉品牌事业部-市场系统//品牌视觉部/鞋品/208126120201/',
      }],
      job_index: 0,
    },
    fetchImpl: async () => jsonResponse({ error_code: 40106, error_msg: '登录超时' }, 401),
  })

  assert.equal(result.success, true)
  assert.equal(result.meta.next_phase, 'prepare_job')
  assert.equal(result.meta.sleep_ms, 5000)
  assert.equal(result.meta.shared.semir_login_wait_attempts, 1)
  assert.match(result.meta.shared.current_store, /等待森马云盘登录/)
})

test('prepare_job stops waiting after the Semir cloud login timeout window', async () => {
  const { result } = await runScript({
    phase: 'prepare_job',
    shared: {
      jobs: [{
        style_code: '208126120201',
        item_id: '1026606791165',
        cloud_path: '巴拉巴拉品牌事业部-市场系统//品牌视觉部/鞋品/208126120201/',
      }],
      job_index: 0,
      semir_login_wait_attempts: 12,
    },
    fetchImpl: async () => jsonResponse({ error_code: 40106, error_msg: '登录超时' }, 401),
  })

  assert.equal(result.success, false)
  assert.match(result.error, /等待森马云盘登录超过60秒/)
})

test('collectPackagingAssets falls back to mount-wide packaging search when configured folder misses', async () => {
  const configuredPath = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/208123140211'
  const mainFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2024Q1/产品包装/男中/鞋品产品线/2-产品包装/2023Q1/2-产品包装/1-主图/主图微详情/轻户外系列/208123140211'
  const detailFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2024Q1/产品包装/男中/鞋品产品线/2-产品包装/2023Q1/2-产品包装/2-详情/轻户外系列/208123140211'
  const creativeFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2024Q1/产品包装/男中/鞋品产品线/2-产品包装/2023Q1/1-企划拍摄/2-导购平面/鞋品轻户外/208123140211-00311'
  const colorFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2024Q1/产品包装/男中/鞋品产品线/2-产品包装/2023Q1/2-产品包装/1-主图/导购切图/鞋品轻户外/208123140211-00311'
  const helpers = await loadExports(async (url, init = {}) => {
    const requestUrl = new URL(String(url), 'https://fmp.semirapp.com')
    if (requestUrl.pathname === '/fengcloud/2/file/search') {
      assert.equal(init.method, 'POST')
      assert.match(String(init.body), /size=100/)
      return jsonResponse({
        total: 4,
        count: 4,
        list: [
          { dir: '1', filename: '208123140211', fullpath: mainFolder },
          { dir: '1', filename: '208123140211', fullpath: detailFolder },
          { dir: '1', filename: '208123140211-00311', fullpath: creativeFolder },
          { dir: '1', filename: '208123140211-00311', fullpath: colorFolder },
        ],
      })
    }
    if (requestUrl.pathname === '/fengcloud/1/file/ls') {
      const fullpath = requestUrl.searchParams.get('fullpath') || ''
      if (fullpath === configuredPath) return jsonResponse({ total: 0, list: [] })
      if (fullpath === mainFolder) {
        return jsonResponse({
          total: 10,
          list: [
            { dir: '0', filename: '1440_1440(天猫).jpg' },
            { dir: '0', filename: '1440_1440(天猫)1.jpg' },
            { dir: '0', filename: '1440_14401.jpg' },
            { dir: '0', filename: '1440_14402.jpg' },
            { dir: '0', filename: '1440_1920(天猫).jpg' },
            { dir: '0', filename: '1440_1920(天猫)1.jpg' },
            { dir: '0', filename: '1440_19201.jpg' },
            { dir: '0', filename: '1440_19202.jpg' },
            { dir: '0', filename: '1440_19203.jpg' },
            { dir: '0', filename: '1440_2160(天猫).jpg' },
          ],
        })
      }
      if (fullpath === detailFolder) {
        return jsonResponse({
          total: 2,
          list: [
            { dir: '0', filename: '208123140211_01.gif' },
            { dir: '0', filename: '208123140211_02.gif' },
          ],
        })
      }
      if (fullpath === creativeFolder) {
        throw new Error('creative source folder should not be listed when packaging folders are available')
      }
      if (fullpath === colorFolder) {
        throw new Error('style-color folder should not be listed for style-level packaging upload')
      }
    }
    return jsonResponse({ total: 0, list: [] })
  })

  const plan = await helpers.collectPackagingAssets({
    style_code: '208123140211',
    folder_scan_depth: 1,
  }, {
    mountId: '1863',
    relativePath: configuredPath,
  })

  assert.equal(plan.searchCount, 4)
  assert.equal(plan.folderCount, 2)
  assert.equal(plan.searchScope, 'mount_packaging_search')
  assert.equal(plan.byCategory.main_1x1.length, 2)
  assert.equal(plan.byCategory.micro_1x1.length, 2)
  assert.equal(plan.byCategory.main_3x4.length, 2)
  assert.equal(plan.byCategory.micro_3x4.length, 3)
  assert.equal(plan.byCategory.vertical.length, 1)
  assert.equal(plan.byCategory.pc_detail.length, 2)
  assert.equal(plan.items.some(item => String(item.fullpath || '').includes('1-企划拍摄')), false)
})

test('collectPackagingAssets passes style code when deduping duplicate PC detail sequences', async () => {
  const detailFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/新生儿/208126156202/images'
  const templateDetailImages = Array.from({ length: 11 }, (_, index) => {
    const seq = String(index + 1).padStart(2, '0')
    return { dir: '0', filename: `126新生儿模版_${seq}.jpg` }
  })
  const styleDetailImages = Array.from({ length: 11 }, (_, index) => {
    const seq = String(index + 1).padStart(2, '0')
    return { dir: '0', filename: `208126156202_${seq}.jpg` }
  })
  const helpers = await loadExports(async (url, init = {}) => {
    const requestUrl = new URL(String(url), 'https://fmp.semirapp.com')
    if (requestUrl.pathname === '/fengcloud/2/file/search') {
      assert.equal(init.method, 'POST')
      return jsonResponse({ total: 0, list: [] })
    }
    if (requestUrl.pathname.startsWith('/fengcloud/') && /\/file\/(?:ls|list)$/.test(requestUrl.pathname)) {
      const fullpath = requestUrl.searchParams.get('fullpath') || ''
      if (fullpath === detailFolder) {
        return jsonResponse({
          total: 22,
          list: [...templateDetailImages, ...styleDetailImages],
        })
      }
    }
    return jsonResponse({ total: 0, list: [] })
  })

  const plan = await helpers.collectPackagingAssets({
    style_code: '208126156202',
    folder_scan_depth: 1,
  }, {
    mountId: '1863',
    relativePath: detailFolder,
  })

  assert.equal(plan.byCategory.pc_detail.length, 11)
  assert.equal(plan.pcDetailDedupedCount, 11)
  assert.equal(plan.byCategory.pc_detail.every(item => String(item.filename).startsWith('208126156202_')), true)
  assert.match(plan.warnings[0], /保留款号序列/)
})

test('collectPackagingAssets keeps trying search folders after configured path 404 and sparse latest root', async () => {
  const configuredPath = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/208126120201'
  const sparseLatestRoot = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/主图优化/婴童AI需求-返修交付/208126120201'
  const realRoot = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/新年季/婴幼/208126120201'
  const mainFolder = `${realRoot}/主图`
  const microFolder = `${realRoot}/微详情`
  const detailFolder = `${realRoot}/images`
  const helpers = await loadExports(async (url, init = {}) => {
    const requestUrl = new URL(String(url), 'https://fmp.semirapp.com')
    if (requestUrl.pathname === '/fengcloud/2/file/search') {
      assert.equal(init.method, 'POST')
      return jsonResponse({
        total: 5,
        count: 5,
        list: [
          { dir: '1', filename: '208126120201', fullpath: sparseLatestRoot, last_dateline: '1769668939' },
          { dir: '0', ext: 'jpg', filename: '208126120201.jpg', fullpath: `${sparseLatestRoot}/208126120201.jpg`, last_dateline: '1769668956' },
          { dir: '1', filename: '208126120201', fullpath: realRoot, last_dateline: '1760694694' },
          { dir: '0', ext: 'jpg', filename: '208126120201_01.jpg', fullpath: `${detailFolder}/208126120201_01.jpg`, last_dateline: '1760694059' },
          { dir: '0', ext: 'jpg', filename: '208126120201_02.jpg', fullpath: `${detailFolder}/208126120201_02.jpg`, last_dateline: '1760694061' },
        ],
      })
    }
    if (requestUrl.pathname.startsWith('/fengcloud/') && /\/file\/(?:ls|list)$/.test(requestUrl.pathname)) {
      const fullpath = requestUrl.searchParams.get('fullpath') || ''
      if (fullpath === configuredPath) return jsonResponse({ error_code: 40402, error_msg: '文件(夹)不存在或已删除' }, 404)
      if (fullpath === sparseLatestRoot) {
        return jsonResponse({
          total: 1,
          list: [
            { dir: '0', filename: '208126120201.jpg' },
          ],
        })
      }
      if (fullpath === realRoot) {
        return jsonResponse({
          total: 3,
          list: [
            { dir: '1', filename: '主图' },
            { dir: '1', filename: '微详情' },
            { dir: '1', filename: 'images' },
          ],
        })
      }
      if (fullpath === mainFolder) {
        return jsonResponse({
          total: 5,
          list: [
            { dir: '0', filename: '1440_1440(天猫).jpg' },
            { dir: '0', filename: '1440_1440(天猫)1.jpg' },
            { dir: '0', filename: '1440_1920(天猫).jpg' },
            { dir: '0', filename: '1440_1920(天猫)1.jpg' },
            { dir: '0', filename: '1440_2160(天猫).jpg' },
          ],
        })
      }
      if (fullpath === microFolder) {
        return jsonResponse({
          total: 5,
          list: [
            { dir: '0', filename: '1440_14401.jpg' },
            { dir: '0', filename: '1440_14402.jpg' },
            { dir: '0', filename: '1440_19201.jpg' },
            { dir: '0', filename: '1440_19202.jpg' },
            { dir: '0', filename: '1440_19203.jpg' },
          ],
        })
      }
      if (fullpath === detailFolder) {
        return jsonResponse({
          total: 2,
          list: [
            { dir: '0', filename: '208126120201_01.jpg' },
            { dir: '0', filename: '208126120201_02.jpg' },
          ],
        })
      }
    }
    return jsonResponse({ total: 0, list: [] })
  })

  const plan = await helpers.collectPackagingAssets({
    style_code: '208126120201',
    folder_scan_depth: 2,
  }, {
    mountId: '1863',
    relativePath: configuredPath,
  })

  assert.equal(plan.searchScope, 'mount_packaging_search')
  assert.equal(plan.byCategory.main_1x1.length, 2)
  assert.equal(plan.byCategory.main_3x4.length, 2)
  assert.equal(plan.byCategory.micro_3x4.length, 3)
  assert.equal(plan.byCategory.pc_detail.length, 2)
  assert.equal(plan.errors.length, 0)
})

test('collectPackagingAssets uses explicit candidate directory only when primary source is sparse', async () => {
  const primaryPath = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/209126145208'
  const sparseRoot = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/主图优化/209126145208'
  const candidateRoot = '巴拉货控/02 产品上新模块/2-2 巴拉产品上新/2026年巴拉春/126包装图/鞋品/10.21/209126145208'
  const candidateBase = '巴拉货控/02 产品上新模块/2-2 巴拉产品上新/2026年巴拉春/126包装图/鞋品'
  const candidateMain = `${candidateRoot}/主图`
  const candidateMicro = `${candidateRoot}/微详情`
  const candidateDetail = `${candidateRoot}/images`
  const helpers = await loadExports(async (url, init = {}) => {
    const requestUrl = new URL(String(url), 'https://fmp.semirapp.com')
    if (requestUrl.pathname === '/fengcloud/2/file/search') {
      const body = new URLSearchParams(String(init.body || ''))
      const mountId = body.get('mount_id')
      if (mountId === '1863') {
        return jsonResponse({
          total: 2,
          list: [
            { dir: '1', filename: '209126145208', fullpath: sparseRoot, last_dateline: '1768979471' },
            { dir: '0', ext: 'jpg', filename: '1440_2160(天猫).jpg', fullpath: `${sparseRoot}/1440_2160(天猫).jpg`, last_dateline: '1768979463' },
          ],
        })
      }
      if (mountId === '2023') {
        return jsonResponse({
          total: 1,
          list: [
            { dir: '1', filename: '209126145208', fullpath: candidateRoot, last_dateline: '1762744618' },
          ],
        })
      }
    }
    if (requestUrl.pathname.startsWith('/fengcloud/') && /\/file\/(?:ls|list)$/.test(requestUrl.pathname)) {
      const fullpath = requestUrl.searchParams.get('fullpath') || ''
      if (fullpath === primaryPath) return jsonResponse({ error_code: 40402, error_msg: '文件(夹)不存在或已删除' }, 404)
      if (fullpath === sparseRoot) {
        return jsonResponse({ total: 1, list: [{ dir: '0', filename: '1440_2160(天猫).jpg' }] })
      }
      if (fullpath === candidateRoot) {
        return jsonResponse({
          total: 3,
          list: [
            { dir: '1', filename: '主图' },
            { dir: '1', filename: '微详情' },
            { dir: '1', filename: 'images' },
          ],
        })
      }
      if (fullpath === candidateMain) {
        return jsonResponse({
          total: 5,
          list: [
            { dir: '0', filename: '1440_1440(天猫).jpg' },
            { dir: '0', filename: '1440_1440(天猫)1.jpg' },
            { dir: '0', filename: '1440_1920(天猫).jpg' },
            { dir: '0', filename: '1440_1920(天猫)1.jpg' },
            { dir: '0', filename: '1440_2160(天猫).jpg' },
          ],
        })
      }
      if (fullpath === candidateMicro) {
        return jsonResponse({
          total: 5,
          list: [
            { dir: '0', filename: '1440_14401.jpg' },
            { dir: '0', filename: '1440_14402.jpg' },
            { dir: '0', filename: '1440_19201.jpg' },
            { dir: '0', filename: '1440_19202.jpg' },
            { dir: '0', filename: '1440_19203.jpg' },
          ],
        })
      }
      if (fullpath === candidateDetail) {
        return jsonResponse({
          total: 2,
          list: [
            { dir: '0', filename: '209126145208_01.jpg' },
            { dir: '0', filename: '209126145208_02.jpg' },
          ],
        })
      }
    }
    return jsonResponse({ total: 0, list: [] })
  })

  const withoutCandidate = await helpers.collectPackagingAssets({
    style_code: '209126145208',
    folder_scan_depth: 2,
  }, {
    mountId: '1863',
    mountName: '巴拉巴拉品牌事业部-市场系统',
    relativePath: primaryPath,
  })

  assert.equal(withoutCandidate.selected, 0)
  assert.equal(withoutCandidate.byCategory.vertical.length, 0)

  const withCandidate = await helpers.collectPackagingAssets({
    style_code: '209126145208',
    folder_scan_depth: 2,
  }, {
    mountId: '1863',
    mountName: '巴拉巴拉品牌事业部-市场系统',
    relativePath: primaryPath,
    candidateSources: [{
      mountId: '2023',
      mountName: '巴拉营运BU-商品',
      relativePath: candidateBase,
      restrictSearchToRelativePath: true,
      searchOnly: true,
    }],
  })

  assert.equal(withCandidate.sourceMountId, '2023')
  assert.equal(withCandidate.searchScope, 'candidate_search')
  assert.equal(withCandidate.byCategory.main_1x1.length, 2)
  assert.equal(withCandidate.byCategory.main_3x4.length, 2)
  assert.equal(withCandidate.byCategory.pc_detail.length, 2)
  assert.match(withCandidate.warnings[0], /主目录素材不足/)
})

test('collect_cloud_assets uses explicit candidate sources stored during prepare_job', async () => {
  const primaryPath = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/209126145208'
  const sparseRoot = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/主图优化/209126145208'
  const candidateRoot = '巴拉货控/02 产品上新模块/2-2 巴拉产品上新/2026年巴拉春/126包装图/鞋品/10.21/209126145208'
  const candidateBase = '巴拉货控/02 产品上新模块/2-2 巴拉产品上新/2026年巴拉春/126包装图/鞋品'
  const candidateMain = `${candidateRoot}/主图`
  const candidateMicro = `${candidateRoot}/微详情`
  const candidateDetail = `${candidateRoot}/images`
  const job = {
    style_code: '209126145208',
    item_id: '1009107190556',
    execute_mode: 'publish_and_sync_mobile',
    folder_scan_depth: 2,
  }
  const { result } = await runScript({
    phase: 'collect_cloud_assets',
    shared: {
      jobs: [job],
      job_index: 0,
      current_job: job,
      mount_id: '1863',
      mount_name: '巴拉巴拉品牌事业部-市场系统',
      relative_path: primaryPath,
      candidate_sources: [{
        mountId: '2023',
        mountName: '巴拉营运BU-商品',
        relativePath: candidateBase,
        restrictSearchToRelativePath: true,
        searchOnly: true,
      }],
    },
    params: {
      export_folder: '/tmp/tmall-packaging-export',
      __crawshrimp_runtime_artifact_dir: '/tmp/crawshrimp-data/tmall-ops-assistant/tmall_packaging_upload/runtime/88',
    },
    fetchImpl: async (url, init = {}) => {
      const requestUrl = new URL(String(url), 'https://fmp.semirapp.com')
      if (requestUrl.pathname === '/fengcloud/2/file/search') {
        const body = new URLSearchParams(String(init.body || ''))
        const mountId = body.get('mount_id')
        if (mountId === '1863') {
          return jsonResponse({
            total: 2,
            list: [
              { dir: '1', filename: '209126145208', fullpath: sparseRoot, last_dateline: '1768979471' },
              { dir: '0', ext: 'jpg', filename: '1440_2160(天猫).jpg', fullpath: `${sparseRoot}/1440_2160(天猫).jpg`, last_dateline: '1768979463' },
            ],
          })
        }
        if (mountId === '2023') {
          return jsonResponse({
            total: 1,
            list: [
              { dir: '1', filename: '209126145208', fullpath: candidateRoot, last_dateline: '1762744618' },
            ],
          })
        }
      }
      if (requestUrl.pathname.startsWith('/fengcloud/') && /\/file\/(?:ls|list)$/.test(requestUrl.pathname)) {
        const fullpath = requestUrl.searchParams.get('fullpath') || ''
        if (fullpath === primaryPath) return jsonResponse({ error_code: 40402, error_msg: '文件(夹)不存在或已删除' }, 404)
        if (fullpath === sparseRoot) return jsonResponse({ total: 1, list: [{ dir: '0', filename: '1440_2160(天猫).jpg' }] })
        if (fullpath === candidateRoot) {
          return jsonResponse({
            total: 3,
            list: [
              { dir: '1', filename: '主图' },
              { dir: '1', filename: '微详情' },
              { dir: '1', filename: 'images' },
            ],
          })
        }
        if (fullpath === candidateMain) {
          return jsonResponse({
            total: 5,
            list: [
              { dir: '0', filename: '1440_1440(天猫).jpg' },
              { dir: '0', filename: '1440_1440(天猫)1.jpg' },
              { dir: '0', filename: '1440_1920(天猫).jpg' },
              { dir: '0', filename: '1440_1920(天猫)1.jpg' },
              { dir: '0', filename: '1440_2160(天猫).jpg' },
            ],
          })
        }
        if (fullpath === candidateMicro) {
          return jsonResponse({
            total: 5,
            list: [
              { dir: '0', filename: '1440_14401.jpg' },
              { dir: '0', filename: '1440_14402.jpg' },
              { dir: '0', filename: '1440_19201.jpg' },
              { dir: '0', filename: '1440_19202.jpg' },
              { dir: '0', filename: '1440_19203.jpg' },
            ],
          })
        }
        if (fullpath === candidateDetail) {
          return jsonResponse({
            total: 2,
            list: [
              { dir: '0', filename: '209126145208_01.jpg' },
              { dir: '0', filename: '209126145208_02.jpg' },
            ],
          })
        }
      }
      if (requestUrl.pathname === '/fengcloud/2/file/info') {
        const fullpath = requestUrl.searchParams.get('fullpath') || ''
        return jsonResponse({ uri: `https://download.example/${encodeURIComponent(fullpath)}` })
      }
      return jsonResponse({ total: 0, list: [] })
    },
  })

  assert.equal(result.meta.action, 'download_urls')
  assert.ok(result.meta.shared.pending_download_items.length > 0)
  assert.equal(
    result.meta.items[0].target_dir,
    '/tmp/tmall-packaging-export/下载素材/88/209126145208_1009107190556',
  )
  assert.match(result.meta.items[0].target_relative_path, /^01_1比1主图\//)
  assert.ok(!result.meta.items[0].target_dir.includes('/runtime/88'))
  assert.ok(result.meta.shared.current_result_rows.some(row => String(row['云盘路径'] || '').includes(candidateRoot)))
  assert.equal(result.meta.shared.plan_summary.selectedStyleRoot, candidateRoot)
})

test('collectPackagingAssets uses 1440x2160 Tmall main-folder image for product vertical slot', async () => {
  const configuredPath = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/208123140211'
  const mainFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2024Q1/产品包装/男中/鞋品产品线/2-产品包装/2023Q1/2-产品包装/1-主图/创意拍切图/轻户外系列/208123140211'
  const verticalFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2024Q1/产品包装/男中/鞋品产品线/2-产品包装/2023Q1/2-产品包装/导购素材/商品竖图/轻户外系列/208123140211'
  const helpers = await loadExports(async (url, init = {}) => {
    const requestUrl = new URL(String(url), 'https://fmp.semirapp.com')
    if (requestUrl.pathname === '/fengcloud/2/file/search') {
      assert.equal(init.method, 'POST')
      return jsonResponse({
        total: 2,
        count: 2,
        list: [
          { dir: '1', filename: '208123140211', fullpath: mainFolder },
          { dir: '1', filename: '208123140211', fullpath: verticalFolder },
        ],
      })
    }
    if (requestUrl.pathname === '/fengcloud/1/file/ls') {
      const fullpath = requestUrl.searchParams.get('fullpath') || ''
      if (fullpath === configuredPath) return jsonResponse({ total: 0, list: [] })
      if (fullpath === mainFolder) {
        return jsonResponse({
          total: 2,
          list: [
            { dir: '0', filename: '800_800(天猫)1.jpg' },
            { dir: '0', filename: '1440_2160(天猫).jpg' },
          ],
        })
      }
      if (fullpath === verticalFolder) {
        return jsonResponse({
          total: 1,
          list: [
            { dir: '0', filename: '208123140211_800x1200_商品竖图.jpg' },
          ],
        })
      }
    }
    return jsonResponse({ total: 0, list: [] })
  })

  const plan = await helpers.collectPackagingAssets({
    style_code: '208123140211',
    folder_scan_depth: 1,
  }, {
    mountId: '1863',
    relativePath: configuredPath,
  })

  assert.equal(plan.folderCount, 2)
  assert.equal(plan.byCategory.vertical.length, 1)
  assert.match(plan.byCategory.vertical[0].fullpath, /1-主图\/创意拍切图/)
  assert.equal(plan.byCategory.vertical[0].filename, '1440_2160(天猫).jpg')
})

test('collectPackagingAssets accepts flat season style folders under 01 product packaging', async () => {
  const configuredPath = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/208425107212'
  const rootFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2025Q4/婴幼童/208425107212'
  const mainFolder = `${rootFolder}/主图`
  const microFolder = `${rootFolder}/微详情`
  const detailFolder = `${rootFolder}/images`
  const optimizedFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2025Q4/羽绒优化/208425107212-优化'
  const optimizedMainFolder = `${optimizedFolder}/主图`
  const optimizedMicroFolder = `${optimizedFolder}/微详情`
  const optimizedDetailFolder = `${optimizedFolder}/images`
  const auditFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/04-驻场设计/刘遥/婴幼/425婴幼包装/审核中/208425107212'
  const helpers = await loadExports(async (url, init = {}) => {
    const requestUrl = new URL(String(url), 'https://fmp.semirapp.com')
    if (requestUrl.pathname === '/fengcloud/2/file/search') {
      assert.equal(init.method, 'POST')
      return jsonResponse({
        total: 4,
        count: 4,
        list: [
          { dir: '1', filename: '208425107212', fullpath: rootFolder, last_dateline: '2025-11-05 15:18:26' },
          { dir: '1', filename: '208425107212', fullpath: auditFolder, last_dateline: '2025-11-08 16:46:44' },
          { dir: '1', filename: '208425107212-优化', fullpath: optimizedFolder, last_dateline: '2025-11-05 13:58:26' },
          { dir: '0', ext: 'jpg', filename: '208425107212_15.jpg', fullpath: `${optimizedDetailFolder}/208425107212_15.jpg`, last_dateline: '2025-11-07 09:25:37' },
        ],
      })
    }
    if (requestUrl.pathname === '/fengcloud/1/file/ls') {
      const fullpath = requestUrl.searchParams.get('fullpath') || ''
      if (fullpath === configuredPath) return jsonResponse({ total: 0, list: [] })
      if (fullpath === auditFolder) throw new Error('审核中目录不应作为产品包装图包列目录')
      if (fullpath === rootFolder) {
        return jsonResponse({
          total: 5,
          list: [
            { dir: '1', filename: '主图' },
            { dir: '1', filename: '微详情' },
            { dir: '1', filename: 'images' },
            { dir: '1', filename: '源文件' },
            { dir: '0', filename: '208425107212.jpg' },
          ],
        })
      }
      if (fullpath === mainFolder) {
        return jsonResponse({
          total: 13,
          list: [
            { dir: '0', filename: '800_800(天猫).jpg' },
            { dir: '0', filename: '800_800(天猫)1.jpg' },
            { dir: '0', filename: '750_1000(天猫）.jpg' },
            { dir: '0', filename: '750_1000(天猫）1.jpg' },
            { dir: '0', filename: '800_1200(天猫).jpg' },
            { dir: '0', filename: '800_1200(天猫)1.jpg' },
            { dir: '0', filename: '1440_1440(天猫).jpg' },
            { dir: '0', filename: '1440_1440(天猫)1.jpg' },
            { dir: '0', filename: '1440_1920(天猫).jpg' },
            { dir: '0', filename: '1440_1920(天猫)1.jpg' },
            { dir: '0', filename: '1440_2160(天猫).jpg' },
            { dir: '0', filename: '950_1200(唯品).jpg' },
            { dir: '0', filename: '1200_1200(唯品).jpg' },
          ],
        })
      }
      if (fullpath === microFolder) {
        return jsonResponse({
          total: 5,
          list: [
            { dir: '0', filename: '800_8001.jpg' },
            { dir: '0', filename: '800_8002.jpg' },
            { dir: '0', filename: '1440_19201.jpg' },
            { dir: '0', filename: '1440_19202.jpg' },
            { dir: '0', filename: '1440_19203.jpg' },
          ],
        })
      }
      if (fullpath === detailFolder) {
        return jsonResponse({
          total: 2,
          list: [
            { dir: '0', filename: '208425107212_01.jpg' },
            { dir: '0', filename: '208425107212_02.jpg' },
          ],
        })
      }
      if (fullpath === `${rootFolder}/源文件`) {
        return jsonResponse({
          total: 1,
          list: [
            { dir: '0', filename: '208425107212.psd' },
          ],
        })
      }
      if (fullpath === optimizedFolder) {
        return jsonResponse({
          total: 3,
          list: [
            { dir: '1', filename: '主图' },
            { dir: '1', filename: '微详情' },
            { dir: '1', filename: 'images' },
          ],
        })
      }
      if (fullpath === optimizedMainFolder) {
        return jsonResponse({
          total: 3,
          list: [
            { dir: '0', filename: '1440_1440(天猫).jpg' },
            { dir: '0', filename: '1440_1440(天猫)1.jpg' },
            { dir: '0', filename: '1440_1920(天猫).jpg' },
          ],
        })
      }
      if (fullpath === optimizedMicroFolder) {
        return jsonResponse({
          total: 5,
          list: [
            { dir: '0', filename: '1440_14401.jpg' },
            { dir: '0', filename: '1440_14402.jpg' },
            { dir: '0', filename: '1440_19201.jpg' },
            { dir: '0', filename: '1440_19202.jpg' },
            { dir: '0', filename: '1440_19203.jpg' },
          ],
        })
      }
      if (fullpath === optimizedDetailFolder) {
        return jsonResponse({
          total: 3,
          list: [
            { dir: '0', filename: '208425107212_01.jpg' },
            { dir: '0', filename: '208425107212_02.jpg' },
            { dir: '0', filename: '208425107212_03.jpg' },
          ],
        })
      }
    }
    return jsonResponse({ total: 0, list: [] })
  })

  const plan = await helpers.collectPackagingAssets({
    style_code: '208425107212',
    folder_scan_depth: 2,
  }, {
    mountId: '1863',
    relativePath: configuredPath,
  })

  assert.equal(plan.folderCount, 2)
  assert.equal(plan.searchScope, 'mount_latest_root')
  assert.equal(plan.selectedStyleRoot, optimizedFolder)
  assert.equal(plan.byCategory.main_1x1.length, 2)
  assert.equal(plan.byCategory.micro_1x1.length, 2)
  assert.equal(plan.byCategory.main_3x4.length, 1)
  assert.equal(plan.byCategory.micro_3x4.length, 3)
  assert.equal(plan.byCategory.vertical.length, 0)
  assert.equal(plan.byCategory.pc_detail.length, 3)
  assert.equal(plan.byCategory.main_1x1.every(item => String(item.fullpath || '').includes('/208425107212-优化/')), true)
  assert.equal(plan.byCategory.pc_detail.every(item => String(item.fullpath || '').includes('/images/')), true)
  assert.equal(plan.byCategory.pc_detail.every(item => String(item.fullpath || '').includes('208425107212-优化')), true)
})

test('collectPackagingAssets prefers explicit optimized packaging folder for PC detail images', async () => {
  const configuredPath = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2026Q1/正春包装/鞋品/208425107212'
  const rootFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2025Q4/婴幼童/208425107212'
  const optimizedFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2025Q4/羽绒优化/208425107212-优化'
  const colorFolder = '品牌视觉部/服饰包装组/巴拉服饰产品包装/01-产品包装/2025Q4/婴幼童/208425107212-00311'
  const helpers = await loadExports(async (url, init = {}) => {
    const requestUrl = new URL(String(url), 'https://fmp.semirapp.com')
    if (requestUrl.pathname === '/fengcloud/2/file/search') {
      assert.equal(init.method, 'POST')
      return jsonResponse({
        total: 3,
        count: 3,
        list: [
          { dir: '1', filename: '208425107212', fullpath: rootFolder, dateline: '2025-08-22 16:57:03' },
          { dir: '1', filename: '208425107212-优化', fullpath: optimizedFolder, dateline: '2025-11-05 15:18:26' },
          { dir: '1', filename: '208425107212-00311', fullpath: colorFolder },
        ],
      })
    }
    if (requestUrl.pathname === '/fengcloud/1/file/ls') {
      const fullpath = requestUrl.searchParams.get('fullpath') || ''
      if (fullpath === configuredPath) return jsonResponse({ total: 0, list: [] })
      if (fullpath === rootFolder) {
        return jsonResponse({
          total: 3,
          list: [
            { dir: '1', filename: '主图' },
            { dir: '1', filename: '微详情' },
            { dir: '1', filename: 'images' },
          ],
        })
      }
      if (fullpath === `${rootFolder}/主图`) {
        return jsonResponse({
          total: 5,
          list: [
            { dir: '0', filename: '800_800(天猫).jpg' },
            { dir: '0', filename: '800_800(天猫)1.jpg' },
            { dir: '0', filename: '750_1000(天猫）.jpg' },
            { dir: '0', filename: '750_1000(天猫）1.jpg' },
            { dir: '0', filename: '800_1200(天猫).jpg' },
          ],
        })
      }
      if (fullpath === `${rootFolder}/微详情`) {
        return jsonResponse({
          total: 5,
          list: [
            { dir: '0', filename: '800_8001.jpg' },
            { dir: '0', filename: '800_8002.jpg' },
            { dir: '0', filename: '750_10001.jpg' },
            { dir: '0', filename: '750_10002.jpg' },
            { dir: '0', filename: '750_10003.jpg' },
          ],
        })
      }
      if (fullpath === `${rootFolder}/images`) {
        return jsonResponse({
          total: 2,
          list: [
            { dir: '0', filename: '208425107212_01.jpg' },
            { dir: '0', filename: '208425107212_02.jpg' },
          ],
        })
      }
      if (fullpath === optimizedFolder) {
        return jsonResponse({
          total: 1,
          list: [
            { dir: '1', filename: 'images' },
          ],
        })
      }
      if (fullpath === `${optimizedFolder}/images`) {
        return jsonResponse({
          total: 3,
          list: [
            { dir: '0', filename: '208425107212_01.jpg' },
            { dir: '0', filename: '208425107212_02.jpg' },
            { dir: '0', filename: '208425107212_03.jpg' },
          ],
        })
      }
      if (fullpath === colorFolder) {
        throw new Error('color-suffix folder should not be listed')
      }
    }
    return jsonResponse({ total: 0, list: [] })
  })

  const plan = await helpers.collectPackagingAssets({
    style_code: '208425107212',
    folder_scan_depth: 2,
  }, {
    mountId: '1863',
    relativePath: configuredPath,
  })

  assert.equal(plan.selectedStyleRoot, optimizedFolder)
  assert.equal(plan.byCategory.pc_detail.length, 3)
  assert.equal(plan.byCategory.pc_detail.every(item => String(item.fullpath || '').includes('/羽绒优化/208425107212-优化/images/')), true)
  assert.equal(plan.items.some(item => String(item.fullpath || '').includes('208425107212-00311')), false)
})
