<template>
  <div :class="['runner', { 'ai-chain-runner': isTmallAiImageChainTask }]">
    <!-- 页头 -->
    <header v-if="!isTmallAiImageChainTask" class="runner-header">
      <h2>{{ task?.task_name }}</h2>
      <p v-if="task?.description" class="desc">{{ task.description }}</p>
    </header>

    <nav v-if="isTmallAiImageChainTask" class="ai-chain-tabs" role="tablist" aria-label="巴拉-AI测图全链路步骤">
      <button
        v-for="step in aiChainSteps"
        :key="step.id"
        type="button"
        role="tab"
        :aria-selected="aiChainActiveStep === step.id"
        :class="['ai-chain-tab', step.state, { selected: aiChainActiveStep === step.id }]"
        @click="setAiChainActiveStep(step.id)"
      >
        <span class="ai-chain-tab-index">{{ step.index }}</span>
        <div>
          <strong>{{ step.title }}</strong>
          <span>{{ step.detail }}</span>
        </div>
      </button>
    </nav>

    <div class="runner-body">
      <div class="runner-main-scroll">
      <!-- 参数面板 -->
      <div
        v-if="(!isTmallAiImageChainTask || aiChainActiveStep === 'config') && visibleParams.length"
        :class="['params-panel', { 'ai-chain-step-panel': isTmallAiImageChainTask }]"
      >
        <div v-if="hasParamProbeScript && (dynamicParamProbeLoading || dynamicParamProbeError)" class="probe-note">
          <span v-if="dynamicParamProbeLoading">正在探测页面筛选项…</span>
          <span v-else>{{ dynamicParamProbeError }}</span>
        </div>
        <div :class="['params-grid', paramsGridClass]">
          <div v-for="param in visibleParams" :key="param.id" :class="['param-group', paramLayoutClass(param)]">
            <label class="param-label">
              {{ param.label }}
              <span v-if="param.required" class="required">*</span>
            </label>

            <!-- 文本输入 -->
            <template v-if="isCloudPromptLibraryParam(param)">
              <div class="cloud-prompt-library-control">
                <button type="button" class="cloud-prompt-library-trigger" @click="openCloudPromptLibraryDialog">
                  <strong>{{ cloudPromptLibrarySelectionLabel }}</strong>
                  <span>{{ cloudPromptLibrarySelectionMeta }}</span>
                </button>
                <button
                  v-if="values.cloud_prompt_library_id"
                  type="button"
                  class="cloud-prompt-library-clear"
                  @click="clearCloudPromptLibrary"
                >
                  清空
                </button>
              </div>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <template v-else-if="param.type === 'text'">
              <input
                v-model="values[param.id]"
                :placeholder="param.placeholder || ''"
                class="input"
              />
              <div v-if="getQuickFillOptions(param).length" class="param-quick-fill-list">
                <button
                  v-for="option in getQuickFillOptions(param)"
                  :key="option"
                  type="button"
                  class="param-quick-fill-chip"
                  @click="applyQuickFill(param, option)"
                >
                  {{ option }}
                </button>
              </div>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <template v-else-if="param.type === 'directory'">
              <div class="file-picker">
                <div class="file-chosen" :class="{ empty: !values[param.id] }" @click="pickDirectory(param)">
                  <span class="f-ico">📁</span>
                  <span class="f-label">{{ values[param.id] ? fileName(values[param.id]) : (param.placeholder || '点击选择目录…') }}</span>
                  <span v-if="values[param.id]" class="f-clear" @click.stop="clearDirectory(param.id)">✕</span>
                </div>
                <div class="file-picker-actions">
                  <button class="btn-pick" @click="pickDirectory(param)">选择目录</button>
                </div>
              </div>
              <p v-if="param.include_file_listing && directoryListingLoading[param.id]" class="hint">正在扫描目录文件…</p>
              <p v-else-if="param.include_file_listing && directoryListingError[param.id]" class="hint">{{ directoryListingError[param.id] }}</p>
              <p v-else-if="param.include_file_listing && (values[param.id + '_files'] || []).length" class="hint">已扫描 {{ values[param.id + '_files'].length }} 个文件</p>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <template v-else-if="param.type === 'textarea' && !isLineListParam(param)">
              <textarea
                v-model="values[param.id]"
                :placeholder="param.placeholder || ''"
                :class="['textarea', { 'textarea-compact': getTextareaRows(param) <= 3 }]"
                :rows="getTextareaRows(param)"
              ></textarea>
              <div v-if="getQuickFillOptions(param).length" class="param-quick-fill-list">
                <button
                  v-for="option in getQuickFillOptions(param)"
                  :key="option"
                  type="button"
                  class="param-quick-fill-chip"
                  @click="applyQuickFill(param, option)"
                >
                  {{ option }}
                </button>
              </div>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <template v-else-if="isLineListParam(param)">
              <div class="line-list">
                <div
                  v-for="(line, index) in getLineListRows(param.id)"
                  :key="`${param.id}-${index}`"
                  class="line-list-row"
                >
                  <input
                    :value="line"
                    :placeholder="param.placeholder || ''"
                    class="input line-list-input"
                    @input="event => updateLineListRow(param.id, index, event.target.value)"
                  />
                  <button
                    type="button"
                    class="line-list-remove"
                    :disabled="getLineListRows(param.id).length <= 1"
                    title="删除这一行"
                    aria-label="删除这一行"
                    @click="removeLineListRow(param.id, index)"
                  >
                    ×
                  </button>
                </div>
                <button type="button" class="line-list-add" @click="addLineListRow(param.id)">
                  + {{ param.add_label || '新增一行' }}
                </button>
              </div>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <!-- 单选框 -->
            <template v-else-if="param.type === 'radio'">
              <div class="radio-group">
                <label v-for="opt in param.options" :key="opt.value" class="radio-item">
                  <input
                    type="radio"
                    :name="param.id"
                    :value="opt.value"
                    v-model="values[param.id]"
                  />
                  <span class="radio-label">{{ opt.label }}</span>
                </label>
              </div>
            </template>

            <!-- 下拉选择 -->
            <template v-else-if="isTmallAiImageModelParam(param)">
              <select
                :value="values[param.id]"
                class="select"
                @change="event => updateTmallAiImageModel(event.target.value)"
              >
                <option v-for="model in AI_IMAGE_MODELS" :key="model.id" :value="model.id">
                  {{ model.label }}
                </option>
              </select>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <template v-else-if="isTmallAiImageRatioParam(param)">
              <select
                :value="values[param.id]"
                class="select"
                @change="event => updateTmallAiImageRatio(event.target.value)"
              >
                <option v-for="ratio in AI_IMAGE_RATIOS" :key="ratio" :value="ratio">
                  {{ ratio }}
                </option>
              </select>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <template v-else-if="isTmallAiImageSizeParam(param)">
              <select
                :value="values[param.id]"
                class="select"
                @change="event => updateTmallAiImageSize(event.target.value)"
              >
                <option v-for="opt in tmallAiImageSizeOptions" :key="opt.value" :value="opt.value">
                  {{ opt.label }}
                </option>
              </select>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <template v-else-if="isModelChainParam(param)">
              <div class="model-chain">
                <div class="model-chain-primary">
                  <label class="model-chain-field">
                    <span>{{ modelChainDefaultModel(param).label || '默认模型' }}</span>
                    <select v-model="values[modelChainDefaultModel(param).id]" class="select">
                      <option
                        v-for="opt in modelChainDefaultModel(param).options || []"
                        :key="opt.value"
                        :value="opt.value"
                      >
                        {{ opt.label }}
                      </option>
                    </select>
                  </label>
                </div>
                <div v-if="modelChainFallbackModels(param).length" class="model-chain-backups">
                  <span class="model-chain-section-label">备选模型</span>
                  <div class="model-chain-fallbacks" :style="modelChainFallbackGridStyle(param)">
                    <label
                      v-for="(fallback, index) in modelChainFallbackModels(param)"
                      :key="fallback.id"
                      class="model-chain-fallback"
                    >
                      <span class="model-chain-order">{{ index + 1 }}</span>
                      <select
                        v-model="values[fallback.id]"
                        class="select"
                        :aria-label="fallback.label || `备选模型 ${index + 1}`"
                      >
                        <option
                          v-for="opt in fallback.options || []"
                          :key="opt.value"
                          :value="opt.value"
                        >
                          {{ opt.label }}
                        </option>
                      </select>
                    </label>
                  </div>
                </div>
              </div>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <template v-else-if="param.type === 'select'">
              <select v-model="values[param.id]" class="select">
                <option v-for="opt in imageAwareParamOptions(param)" :key="opt.value" :value="opt.value">
                  {{ opt.label }}
                </option>
              </select>
              <template v-if="shouldShowInlineCustomDate(param)">
                <div class="custom-date-hint">自定义范围</div>
                <div class="date-range" style="margin-top:6px">
                  <input type="date" v-model="values['_custom_start_' + param.id]" class="input" />
                  <span class="date-sep">~</span>
                  <input type="date" v-model="values['_custom_end_' + param.id]" class="input" />
                </div>
              </template>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <!-- 复选框组 -->
            <template v-else-if="param.type === 'checkbox'">
              <div v-if="isBooleanCheckboxParam(param)" class="boolean-checkbox">
                <label class="boolean-switch">
                  <input
                    type="checkbox"
                    v-model="values[param.id]"
                    :aria-label="param.label"
                  />
                  <span class="boolean-switch-track" aria-hidden="true"></span>
                  <span class="boolean-switch-text">{{ values[param.id] ? (param.toggle_on_label || '开启') : (param.toggle_off_label || '关闭') }}</span>
                </label>
              </div>
              <div v-else-if="isCheckboxDropdown(param)" class="multi-select" data-multi-select-root>
                <button
                  type="button"
                  :class="['multi-select-trigger', { open: isMultiSelectOpen(param.id), empty: !(values[param.id] || []).length }]"
                  @click="toggleMultiSelect(param.id)"
                >
                  <span class="multi-select-trigger-text">{{ getCheckboxSelectionSummary(param) }}</span>
                  <span class="multi-select-trigger-icon">{{ isMultiSelectOpen(param.id) ? '▴' : '▾' }}</span>
                </button>
                <div v-if="isMultiSelectOpen(param.id)" class="multi-select-panel">
                  <div class="multi-select-head">
                    <span>支持复选</span>
                    <button
                      v-if="(values[param.id] || []).length"
                      type="button"
                      class="multi-select-clear"
                      @click.stop="clearCheckboxSelection(param.id)"
                    >
                      清空
                    </button>
                  </div>
                  <div class="multi-select-options">
                    <label v-for="opt in param.options" :key="opt.value" class="multi-select-option">
                      <input
                        type="checkbox"
                        :value="opt.value"
                        v-model="values[param.id]"
                      />
                      <span class="multi-select-option-label">{{ opt.label }}</span>
                    </label>
                  </div>
                </div>
              </div>
              <div v-else class="checkbox-group">
                <label v-for="opt in param.options" :key="opt.value" class="checkbox-item">
                  <input
                    type="checkbox"
                    :value="opt.value"
                    v-model="values[param.id]"
                  />
                  <span class="checkbox-label">{{ opt.label }}</span>
                </label>
              </div>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <!-- 日期区间 -->
            <template v-else-if="isRangeParamType(param.type)">
              <div v-if="shouldShowDateRangeParam(param)" class="date-range-panel">
                <div class="date-range">
                  <div
                    class="date-card"
                    role="button"
                    tabindex="0"
                    @click="openDatePicker(param.id + '_start')"
                    @keydown.enter.prevent="openDatePicker(param.id + '_start')"
                    @keydown.space.prevent="openDatePicker(param.id + '_start')"
                  >
                    <input
                      :ref="el => setDateInputRef(param.id + '_start', el)"
                      :type="getTemporalInputType(param.type)"
                      v-model="values[param.id + '_start']"
                      class="date-card-input"
                    />
                    <span :class="['date-card-value', { placeholder: !values[param.id + '_start'] }]">
                      {{ formatTemporalDisplay(values[param.id + '_start'], param.type) }}
                    </span>
                    <span class="date-card-icon" aria-hidden="true">选择</span>
                  </div>
                  <span class="date-sep">至</span>
                  <div
                    class="date-card"
                    role="button"
                    tabindex="0"
                    @click="openDatePicker(param.id + '_end')"
                    @keydown.enter.prevent="openDatePicker(param.id + '_end')"
                    @keydown.space.prevent="openDatePicker(param.id + '_end')"
                  >
                    <input
                      :ref="el => setDateInputRef(param.id + '_end', el)"
                      :type="getTemporalInputType(param.type)"
                      v-model="values[param.id + '_end']"
                      class="date-card-input"
                    />
                    <span :class="['date-card-value', { placeholder: !values[param.id + '_end'] }]">
                      {{ formatTemporalDisplay(values[param.id + '_end'], param.type) }}
                    </span>
                    <span class="date-card-icon" aria-hidden="true">选择</span>
                  </div>
                </div>
              </div>
            </template>

            <template v-else-if="isSingleTemporalParamType(param.type)">
              <div class="date-range-panel">
                <div class="date-range">
                  <div
                    class="date-card"
                    role="button"
                    tabindex="0"
                    @click="openDatePicker(param.id)"
                    @keydown.enter.prevent="openDatePicker(param.id)"
                    @keydown.space.prevent="openDatePicker(param.id)"
                  >
                    <input
                      :ref="el => setDateInputRef(param.id, el)"
                      :type="getTemporalInputType(param.type)"
                      v-model="values[param.id]"
                      class="date-card-input"
                    />
                    <span :class="['date-card-value', { placeholder: !values[param.id] }]">
                      {{ formatTemporalDisplay(values[param.id], param.type) }}
                    </span>
                    <span class="date-card-icon" aria-hidden="true">选择</span>
                  </div>
                </div>
                <p v-if="param.hint" class="hint">{{ param.hint }}</p>
              </div>
            </template>

            <!-- 数字 -->
            <template v-else-if="param.type === 'number'">
              <input
                type="number"
                v-model.number="values[param.id]"
                :min="param.min" :max="param.max" :step="param.step || 1"
                class="input input-number"
              />
            </template>

            <!-- Excel / CSV 文件上传 -->
            <template v-else-if="param.type === 'file_excel'">
              <div class="file-picker">
                <div class="file-chosen" :class="{ empty: !values[param.id + '_path'] }" @click="pickExcel(param.id)">
                  <span class="f-ico">📊</span>
                  <span class="f-label">{{ values[param.id + '_path'] ? fileName(values[param.id + '_path']) : '点击选择 Excel / CSV 文件…' }}</span>
                  <span v-if="values[param.id + '_path']" class="f-clear" @click.stop="clearExcel(param.id)">✕</span>
                </div>
                <div class="file-picker-actions">
                  <button class="btn-pick" @click="pickExcel(param.id)">选择文件</button>
                </div>
              </div>
              <div v-if="getParamTemplates(param).length" class="template-list">
                <div
                  v-for="(template, index) in getParamTemplates(param)"
                  :key="template.file || index"
                  class="template-card"
                >
                  <div class="template-main">
                    <div class="template-title-row">
                      <span class="template-name">{{ template.label || fileName(template.file || '') }}</span>
                      <span class="template-ext">{{ templateExtension(template) }}</span>
                      <span v-if="template.version" class="template-version">v{{ template.version }}</span>
                    </div>
                    <p v-if="template.description" class="template-desc">{{ template.description }}</p>
                  </div>
                  <button
                    class="btn-template"
                    :disabled="!canDownloadTemplate(template)"
                    @click="downloadTemplate(task, param, template)"
                  >
                    下载
                  </button>
                </div>
              </div>
              <div
                v-if="templateFeedback[param.id]"
                :class="['template-feedback', templateFeedback[param.id].ok ? 'ok' : 'err']"
              >
                {{ templateFeedback[param.id].msg }}
              </div>
              <div v-if="values[param.id + '_rows']?.length" class="excel-preview">
                <span class="preview-count">已读取 {{ values[param.id + '_rows'].length }} 行</span>
                <span class="preview-cols">列：{{ values[param.id + '_headers']?.join(' / ') }}</span>
              </div>
              <div v-if="excelLoading[param.id]" class="excel-loading">读取文件中…</div>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <!-- 多图上传 -->
            <template v-else-if="param.type === 'file_images'">
              <div class="file-picker">
                <div class="file-chosen" :class="{ empty: !(values[param.id + '_paths'] || []).length }" @click="pickImages(param)">
                  <span class="f-ico">🖼</span>
                  <span class="f-label">
                    {{ imageSummary(param) }}
                  </span>
                  <span v-if="(values[param.id + '_paths'] || []).length" class="f-clear" @click.stop="clearImages(param.id)">✕</span>
                </div>
                <div class="file-picker-actions">
                  <button class="btn-pick" @click="pickImages(param)">选择图片</button>
                </div>
              </div>
              <div v-if="(values[param.id + '_paths'] || []).length" class="image-file-list">
                <span
                  v-for="path in values[param.id + '_paths']"
                  :key="path"
                  class="image-file-chip"
                >
                  {{ fileName(path) }}
                </span>
              </div>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>

            <template v-else-if="param.type === 'file_zip' || param.type === 'file_pdf'">
              <div class="file-picker">
                <div class="file-chosen" :class="{ empty: !(values[param.id + '_paths'] || []).length }" @click="pickFilePaths(param)">
                  <span class="f-ico">{{ filePickerIcon(param) }}</span>
                  <span class="f-label">
                    {{ filePathsSummary(param) }}
                  </span>
                  <span v-if="(values[param.id + '_paths'] || []).length" class="f-clear" @click.stop="clearFilePaths(param.id)">✕</span>
                </div>
                <div class="file-picker-actions">
                  <button class="btn-pick" @click="pickFilePaths(param)">{{ filePickerButtonLabel(param) }}</button>
                </div>
              </div>
              <div v-if="(values[param.id + '_paths'] || []).length" class="image-file-list">
                <span
                  v-for="path in values[param.id + '_paths']"
                  :key="path"
                  class="image-file-chip"
                >
                  {{ fileName(path) }}
                </span>
              </div>
              <div v-if="pdfCropTypeForFilesParam(param)" class="pdf-crop-actions">
                <button type="button" class="btn-pick" @click="openPdfCropModal(pdfCropTypeForFilesParam(param))">{{ pdfCropButtonLabel(pdfCropTypeForFilesParam(param)) }}</button>
                <span class="pdf-crop-status">{{ pdfCropTemplateSummaryForType(pdfCropTypeForFilesParam(param)) }}</span>
              </div>
              <p v-if="param.hint" class="hint">{{ param.hint }}</p>
            </template>
          </div>
        </div>

      </div>

      <section
        v-if="isTmallAiImageChainTask && (aiChainActiveStep === 'confirm' || aiChainActiveStep === 'approval')"
        class="ai-chain-step-panel ai-chain-approval-panel"
      >
        <TmallAiApprovalDrawer
          v-if="tmallClientApprovalBoardUrl"
          :model-value="true"
          :board-url="tmallClientApprovalBoardUrl"
          embedded
          :show-submit-results="false"
          @batch-updated="handleApprovalBatchUpdated"
          @generation-started="handleApprovalGenerationStarted"
          @submit-started="handleApprovalSubmitStarted"
          @committed="handleApprovalCommitted"
        />
        <div v-else class="ai-chain-empty-panel">
          <strong>{{ aiChainActiveStep === 'confirm' ? '等待确认批次' : '等待生图批次' }}</strong>
          <span>{{ aiChainActiveStep === 'confirm' ? '执行第一步后，这里会展示森马云盘找到的图片和匹配 Prompt。' : '确认提交并生图完成后，这里会展示原图、AI 图、Prompt 和确认/舍弃状态。' }}</span>
        </div>
      </section>

      <section
        v-if="isTmallAiImageChainTask && aiChainActiveStep === 'create'"
        class="ai-chain-step-panel ai-chain-result-panel"
      >
        <div v-if="aiChainShowSubmitProgress" class="ai-chain-submit-progress">
          <div class="ai-chain-submit-progress-head">
            <strong>提交测图任务</strong>
            <span>{{ aiChainSubmitProgressText }}</span>
          </div>
          <div class="ai-chain-submit-progress-bar" role="progressbar" :aria-valuenow="aiChainSubmitProgressPercent" aria-valuemin="0" aria-valuemax="100">
            <span :style="{ width: `${aiChainSubmitProgressPercent}%` }"></span>
          </div>
          <div class="ai-chain-submit-progress-meta">
            <span>已处理 {{ aiChainSubmitProgressCompleted }} / {{ aiChainSubmitProgressTotal }} 个提交项</span>
            <span>本次AI图 {{ aiChainSubmitProgressImageCount }} 张</span>
            <span>成功 {{ aiChainCreateCounts.succeeded }} / 失败 {{ aiChainCreateCounts.failed }}</span>
            <span v-if="aiChainSubmitProgress.current_style">当前 {{ aiChainSubmitProgress.current_style }}</span>
          </div>
        </div>
        <div v-if="aiChainCreateRows.length" class="ai-chain-result-list">
          <div
            v-for="row in aiChainCreateRows"
            :key="`${row.款号 || ''}-${row.任务ID || row.备注 || ''}`"
            :class="['ai-chain-result-row', String(row.执行结果 || '').includes('失败') ? 'error' : 'ok']"
          >
            <div class="ai-chain-result-main">
              <strong>{{ row.款号 || '-' }}</strong>
              <span>商品ID {{ row.商品ID || '-' }}</span>
            </div>
            <div>
              <span>任务ID</span>
              <strong>{{ row.任务ID || '-' }}</strong>
            </div>
            <div>
              <span>上传图</span>
              <strong>{{ row.上传图数量 ?? '-' }}</strong>
            </div>
            <div>
              <span>页面回读</span>
              <strong>{{ row.页面回读 || '-' }}</strong>
            </div>
            <div class="ai-chain-result-note">
              <span>{{ row.执行结果 || '-' }}</span>
              <button
                v-if="row.测图详情URL"
                type="button"
                class="tmall-detail-link"
                @click="openTmallDetailUrl(row.测图详情URL)"
              >
                查看详情
              </button>
              <small v-if="row.备注">{{ row.备注 }}</small>
            </div>
          </div>
        </div>
        <div v-else class="ai-chain-empty-panel compact">
          <strong>尚未创建测图任务</strong>
          <span>第二步提交后，这里会显示任务 ID、上传数量、页面回读和失败原因。</span>
        </div>
      </section>

      </div>

      <section v-if="!isTmallAiImageChainTask || aiChainActiveStep === 'config'" class="action-row runner-action-bar" aria-label="任务操作">
        <button
          class="run-btn"
          :class="{ running: isRunning }"
          :disabled="isRunning || missingRequired"
          @click="runTask"
        >
          <span v-if="isRunning">{{ runningLabel }}</span>
          <span v-else>▶ 立即执行</span>
        </button>
        <button
          v-if="isTaskOdpsSyncable"
          class="run-sub-btn run-sync-btn"
          :disabled="isRunning || missingRequired"
          @click="runTaskAndSyncOdps"
        >
          立即执行并同步DataWorks
        </button>
        <button
          v-if="autoPrecheckFlow"
          class="run-sub-btn"
          :disabled="isRunning || missingRequired"
          @click="runValidationOnly"
        >
          {{ validationOnlyLabel }}
        </button>
        <button
          v-if="isRunning && liveStatus === 'running'"
          class="run-sub-btn"
          @click="pauseCurrentTask"
        >
          暂停
        </button>
        <button
          v-if="isRunning && (liveStatus === 'paused' || liveStatus === 'pausing')"
          class="run-sub-btn"
          @click="resumeCurrentTask"
        >
          继续
        </button>
        <button
          v-if="isRunning"
          class="run-sub-btn run-sub-btn-stop"
          :disabled="liveStatus === 'stopping'"
          @click="stopCurrentTask"
        >
          停止
        </button>
        <span v-if="autoPrecheckFlow" class="action-note">{{ autoPrecheckNote }}</span>
        <span v-if="isRunning" class="reset-link" @click="forceReset">重置</span>
        <span v-if="missingRequired && !isRunning" class="missing-hint">请填写必填项</span>
        <span v-if="lastResult" :class="['result-badge', lastResult.ok ? 'ok' : 'err']">
          {{ lastResult.msg }}
        </span>
        <button
          v-if="approvalBoardUrl && !isTmallAiImageChainTask"
          type="button"
          class="run-sub-btn"
          @click="openApprovalDrawer"
        >
          审图看板
        </button>
      </section>

      <div class="runner-bottom-stack">
        <div v-if="labelTileProgressTracks" class="progress-strip progress-strip-stack" aria-live="polite">
          <div v-for="track in labelTileProgressTracks" :key="track.title" class="progress-track">
            <div v-if="track.active" class="progress-strip-main">
              <span class="progress-strip-title">{{ track.title }}</span>
              <span class="progress-strip-value">{{ track.main }}</span>
              <span v-if="track.percent !== null" class="progress-strip-percent">{{ track.percent }}%</span>
              <span v-if="track.meta" class="progress-track-label">{{ track.meta }}</span>
            </div>
            <div v-else class="progress-track-label">
              <span><strong>{{ track.title }}</strong> · {{ track.main }}</span>
              <span v-if="track.percent === 100">已完成</span>
            </div>
            <div
              v-if="track.active"
              class="progress-strip-bar"
              role="progressbar"
              :aria-label="track.title"
              :aria-valuenow="track.percent"
              :aria-valuetext="[track.main, track.meta].filter(Boolean).join('，')"
            >
              <div class="progress-strip-bar-fill" :style="{ width: `${track.percent ?? 0}%` }"></div>
            </div>
          </div>
        </div>

        <div v-else-if="progressSummary && useEnhancedProgressUi" class="progress-strip progress-strip-enhanced" aria-live="polite">
          <div class="progress-strip-head">
            <div class="progress-strip-main">
              <span class="progress-strip-title">{{ progressSummary.title }}</span>
              <span class="progress-strip-value">{{ progressSummary.main }}</span>
              <span class="progress-strip-percent">{{ progressSummary.percentLabel }}</span>
            </div>
            <div class="progress-strip-meta">
              <span
                v-for="metaItem in (progressSummary.metaItems || []).filter(Boolean)"
                :key="metaItem"
              >{{ metaItem }}</span>
            </div>
          </div>
          <div class="runner-stage-statuses">
            <div v-for="track in (progressSummary.tracks || [])" :key="track.id || track.title" class="runner-stage-status">
              <strong>{{ track.title }}</strong>
              <span>{{ [track.status, track.main, track.percentLabel].filter(Boolean).join(' · ') }}</span>
              <small v-if="track.caption || track.detail">{{ [track.caption, track.detail].filter(Boolean).join(' · ') }}</small>
            </div>
          </div>
          <div class="progress-strip-sub">{{ progressSummary.sub }}</div>
        </div>

        <div v-else-if="progressSummary" class="progress-strip" aria-live="polite">
          <div class="progress-strip-head">
            <div class="progress-strip-main">
              <span class="progress-strip-title">{{ progressSummary.title }}</span>
              <span class="progress-strip-value">{{ progressSummary.main }}</span>
              <span class="progress-strip-percent">{{ progressSummary.percentLabel }}</span>
            </div>
            <div class="progress-strip-meta">
              <span v-if="progressSummary.completedText">{{ progressSummary.completedText }}</span>
              <span v-if="progressSummary.batchText">{{ progressSummary.batchText }}</span>
              <span v-if="progressSummary.rowText">{{ progressSummary.rowText }}</span>
              <span v-if="progressSummary.targetText">{{ progressSummary.targetText }}</span>
            </div>
          </div>
          <div
            class="progress-strip-bar"
            role="progressbar"
            :aria-label="progressSummary.ariaLabel"
            :aria-valuenow="progressSummary.percentValue"
            aria-valuemin="0"
            aria-valuemax="100"
            :aria-valuetext="progressSummary.ariaText"
          >
            <div
              :class="['progress-strip-bar-fill', { indeterminate: progressSummary.percentValue === null }]"
              :style="{ width: `${progressSummary.percentValue ?? 24}%` }"
            ></div>
          </div>
          <div class="progress-strip-sub">{{ progressSummary.sub }}</div>
        </div>

        <TaskOutputDrawer
          :logs="logs"
          :files="outputFiles"
          :log-class="logClass"
          :auto-open-on-first-log="false"
          @clear-logs="clearLogs"
          @open-file="openFile"
        >
          <template #actions>
            <button
              v-if="canSyncOdps && latestExcelOutput"
              type="button"
              class="task-output-sync-btn"
              :disabled="syncingOdps"
              @click="syncLatestOdps"
            >
              {{ syncingOdps ? '同步中…' : '同步至数仓' }}
            </button>
          </template>
          <template #file-actions="{ file }">
            <button
              v-if="canSyncOdps && isExcelFile(file)"
              type="button"
              class="task-output-file-sync"
              :disabled="syncingOdps"
              @click.stop="syncOdpsFiles([file])"
            >
              同步
            </button>
          </template>
        </TaskOutputDrawer>
      </div>
    </div>

    <div v-if="pdfCropModal.open" class="pdf-crop-modal" @click.self="closePdfCropModal">
      <div class="pdf-crop-dialog">
        <div class="pdf-crop-head">
          <div>
            <div class="pdf-crop-title">{{ pdfCropModal.type === 'wash_label' ? '洗唛截图框模板' : '吊牌截图框模板' }}</div>
            <div class="pdf-crop-subtitle">拖动矩形移动位置，拖动边角或边线调整宽高；保存后同类型 PDF 的每一页都会套用该模板。</div>
          </div>
          <button type="button" class="pdf-crop-close" @click="closePdfCropModal">×</button>
        </div>

        <div class="pdf-crop-toolbar">
          <select v-model="pdfCropModal.previewPath" class="select" @change="event => loadPdfCropPreview(event.target.value)">
            <option
              v-for="path in pdfCropSourcePaths"
              :key="path"
              :value="path"
            >
              {{ fileName(path) }}
            </option>
          </select>
          <div class="pdf-crop-page-controls">
            <button type="button" class="pdf-crop-page-step" :disabled="!canGoPrevPdfCropPage" @click="setPdfCropPage(pdfCropModal.pageIndex - 1)">上一页</button>
            <span class="pdf-crop-page-current">{{ currentPdfCropPageText }}</span>
            <button type="button" class="pdf-crop-page-step" :disabled="!canGoNextPdfCropPage" @click="setPdfCropPage(pdfCropModal.pageIndex + 1)">下一页</button>
          </div>
          <div class="pdf-crop-zoom-controls">
            <button type="button" class="pdf-crop-page-step" @click="adjustPdfCropZoom(-0.25)">缩小</button>
            <input
              class="pdf-crop-zoom-range"
              type="range"
              min="0.5"
              max="4"
              step="0.05"
              v-model.number="pdfCropModal.zoom"
            />
            <button type="button" class="pdf-crop-page-step" @click="adjustPdfCropZoom(0.25)">放大</button>
            <button type="button" class="pdf-crop-page-step" @click="resetPdfCropZoom">适合</button>
            <span class="pdf-crop-zoom-value">{{ pdfCropZoomText }}</span>
          </div>
          <span class="pdf-crop-template-current">{{ currentPdfCropTemplateText }}</span>
        </div>

        <div class="pdf-crop-template-manager">
          <select
            v-model="pdfCropModal.activeTemplateId"
            class="select"
            @change="event => applySavedPdfCropTemplate(event.target.value)"
          >
            <option value="">本地模板：未选择</option>
            <option
              v-for="template in currentPdfCropSavedTemplates"
              :key="template.id"
              :value="template.id"
            >
              {{ template.name }}
            </option>
          </select>
          <input
            v-model="pdfCropModal.templateNameDraft"
            class="input pdf-crop-template-name"
            type="text"
            placeholder="本地模板名称"
          />
          <button type="button" class="run-sub-btn" @click="saveCurrentPdfCropAsLocalTemplate">保存为本地模板</button>
          <button type="button" class="run-sub-btn" :disabled="!pdfCropModal.activeTemplateId" @click="updateCurrentPdfCropLocalTemplate">更新选中模板</button>
          <button type="button" class="run-sub-btn danger" :disabled="!pdfCropModal.activeTemplateId" @click="deleteCurrentPdfCropLocalTemplate">删除选中模板</button>
        </div>

        <div v-if="pdfCropModal.error" :class="['pdf-crop-error', { compact: hasPdfCropPreview }]">{{ pdfCropModal.error }}</div>
        <div v-if="pdfCropModal.loading" class="pdf-crop-loading">正在生成 PDF 预览…</div>
        <div
          v-else-if="currentPdfCropPage"
          :class="['pdf-crop-workspace', { 'no-pages': pdfCropModal.pages.length <= 1 }]"
        >
          <div v-if="pdfCropModal.pages.length > 1" class="pdf-crop-page-list" aria-label="PDF 页缩略图">
            <button
              v-for="(page, index) in pdfCropModal.pages"
              :key="`${pdfCropModal.previewPath}-${page.page || index}`"
              type="button"
              :class="['pdf-crop-page-button', { active: index === pdfCropModal.pageIndex }]"
              @click="setPdfCropPage(index)"
            >
              <img :src="page.data_url" draggable="false" alt="" />
              <span>第{{ page.page || index + 1 }}页</span>
            </button>
          </div>
          <div class="pdf-crop-stage">
            <div class="pdf-crop-canvas" :style="pdfCropCanvasStyle" @pointerdown="startPdfCropSelection">
              <img
                ref="pdfCropImageRef"
                class="pdf-crop-preview"
                :style="pdfCropCanvasStyle"
                :src="currentPdfCropPage.data_url"
                draggable="false"
                alt="PDF preview"
              />
              <div
                v-if="pdfCropModal.selection"
                class="pdf-crop-selection"
                :style="pdfCropSelectionStyle"
                @pointerdown.stop="startPdfCropMove"
              >
                <span
                  v-for="handle in pdfCropResizeHandles"
                  :key="handle"
                  :class="['pdf-crop-handle', `handle-${handle}`]"
                  @pointerdown.stop="event => startPdfCropResize(event, handle)"
                ></span>
              </div>
            </div>
          </div>
        </div>

        <div class="pdf-crop-foot">
          <span class="pdf-crop-selection-text">{{ pdfCropSelectionText }}</span>
          <div class="pdf-crop-buttons">
            <button type="button" class="run-sub-btn" @click="clearPdfCropSelection">清除选区</button>
            <button type="button" class="run-sub-btn" @click="savePdfCropSelection('append')">追加到模板</button>
            <button type="button" class="run-btn mini" @click="savePdfCropSelection('replace')">替换模板</button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="cloudPromptLibraryDialog.open" class="cloud-prompt-library-modal" @click.self="closeCloudPromptLibraryDialog">
      <section class="cloud-prompt-library-dialog">
        <header class="cloud-prompt-library-head">
          <div>
            <strong>选择 Prompt 库</strong>
            <span>本地 Prompt 库无需登录即可使用；登录云端审批后会同时显示线上库。</span>
          </div>
          <button type="button" class="pdf-crop-close" @click="closeCloudPromptLibraryDialog">×</button>
        </header>

        <div class="cloud-prompt-library-filters">
          <input v-model="cloudPromptLibrarySearch" class="input" placeholder="搜索 Prompt 库 / 模板" />
          <select v-model="cloudPromptLibraryScenario" class="select">
            <option value="">全部分类</option>
            <option v-for="scenario in cloudPromptLibraryScenarios" :key="scenario" :value="scenario">{{ scenario }}</option>
          </select>
          <button type="button" class="run-sub-btn" :disabled="cloudPromptLibraryDialog.loading" @click="loadCloudPromptLibraries">
            {{ cloudPromptLibraryDialog.loading ? '刷新中' : '刷新' }}
          </button>
        </div>

        <div v-if="cloudPromptLibraryDialog.error" class="cloud-prompt-library-error">{{ cloudPromptLibraryDialog.error }}</div>
        <div v-else-if="cloudPromptLibraryDialog.loading" class="cloud-prompt-library-empty">正在读取 Prompt 库…</div>
        <div v-else class="cloud-prompt-library-body">
          <div class="cloud-prompt-library-list">
            <button
              v-for="library in filteredCloudPromptLibraries"
              :key="library.id"
              type="button"
              :class="['cloud-prompt-library-row', { selected: String(library.id) === String(cloudPromptLibraryDialog.previewLibraryId || '') }]"
              @click="previewCloudPromptLibrary(library)"
            >
              <strong>{{ library.name || `Prompt 库 ${library.id}` }}（{{ library.source_label || '本地' }}）</strong>
              <span>{{ library.scenario || '未分类' }} · {{ library.status || 'unknown' }} · {{ (library.templates || []).length }} 条</span>
            </button>
            <div v-if="!filteredCloudPromptLibraries.length" class="cloud-prompt-library-empty">没有匹配的 Prompt 库</div>
          </div>

          <aside class="cloud-prompt-library-preview">
            <div class="cloud-prompt-preview-head">
              <strong>{{ previewCloudPromptLibraryTitle }}</strong>
              <button
                type="button"
                class="run-btn mini"
                :disabled="!selectedCloudPromptLibrary"
                @click="chooseCloudPromptLibrary(selectedCloudPromptLibrary)"
              >
                选用这个库
              </button>
            </div>
            <div v-if="cloudPromptLibraryTemplatesLoading" class="cloud-prompt-library-empty">正在读取模板…</div>
            <div v-else class="cloud-prompt-template-preview-list">
              <div
                v-for="template in cloudPromptLibraryPreviewTemplates"
                :key="template.template_id || template.id || `${template.group_name}-${template.field_name}`"
                class="cloud-prompt-template-preview"
              >
                <span>{{ template.group_name || '未分组' }}</span>
                <strong>{{ template.field_name || '未命名 Prompt' }}</strong>
                <p>{{ template.prompt_text || template.prompt || '' }}</p>
              </div>
              <div v-if="!cloudPromptLibraryPreviewTemplates.length" class="cloud-prompt-library-empty">选择左侧库后预览模板</div>
            </div>
          </aside>
        </div>
      </section>
    </div>

    <TmallAiApprovalDrawer
      v-if="!isTmallAiImageChainTask"
      v-model="approvalDrawerOpen"
      :board-url="approvalBoardUrl"
      @batch-updated="handleApprovalBatchUpdated"
      @generation-started="handleApprovalGenerationStarted"
      @submit-started="handleApprovalSubmitStarted"
      @committed="handleApprovalCommitted"
    />
    <BalaAiMaterialSelectionDrawer
      v-model="balaMaterialDrawerOpen"
      :board-url="balaMaterialBoardUrl"
      @start-ai-stage="handleBalaStartAiStage"
    />
    <BalaAiImageReviewDrawer
      v-model="balaReviewDrawerOpen"
      :board-url="balaReviewBoardUrl"
      @start-video-stage="handleBalaStartVideoStage"
    />
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from 'vue'
import BalaAiImageReviewDrawer from './BalaAiImageReviewDrawer.vue'
import BalaAiMaterialSelectionDrawer from './BalaAiMaterialSelectionDrawer.vue'
import TmallAiApprovalDrawer from './TmallAiApprovalDrawer.vue'
import TaskOutputDrawer from './TaskOutputDrawer.vue'
import { summarizePrecheckRows } from '../utils/precheckSummary'
import { buildLabelTileProgressTracks, buildTaskRunnerProgressSummary, resolveTaskProgressConfig, sampleLabelTileProgress } from '../utils/taskProgress'
import { buildOdpsSyncFile, isOdpsSyncableFile, isOdpsSyncableTask } from '../utils/odpsSyncTasks'
import { shouldResetTaskValues, taskIdentityKey, stoppedTaskResultMessage } from '../utils/taskRunnerState'
import { buildEmbeddedCloudApprovalUrl, isTrustedCloudApprovalBoardUrl } from '../utils/cloudApprovalUrl'
import { collectDownloadedMaterialRows } from '../utils/balaAiVideoWorkflow'
import {
  buildPromptLibraryPickerLibraries,
  buildPromptLibraryTaskSelection,
  loadPromptLibraryPickerSources,
} from '../utils/localPromptLibrary'
import {
  AI_IMAGE_MODELS,
  AI_IMAGE_RATIOS,
  defaultSizeForRatio,
  getAiImageModel,
  ratioForSize,
  sizeForRatio,
  sizesForRatio,
} from '../utils/aiImageModels.js'

const props = defineProps({
  adapterId: String,
  task: Object,
  instanceUid: { type: String, default: '' },
  initialParams: { type: Object, default: () => ({}) },
  initialStep: { type: String, default: '' },
})
const emit = defineEmits(['status-change', 'instance-updated', 'open-task'])

const AI_CHAIN_STEP_IDS = new Set(['config', 'confirm', 'approval', 'create'])

function normalizeAiChainStep(stepId) {
  const step = String(stepId || '').trim()
  return AI_CHAIN_STEP_IDS.has(step) ? step : ''
}

function isTmallAiImageChainIdentity(adapterId, task) {
  return adapterId === 'tmall-ops-assistant' && task?.task_id === 'tmall_ai_image_test_chain'
}

function initialAiChainActiveStep(adapterId = props.adapterId, task = props.task) {
  if (!isTmallAiImageChainIdentity(adapterId, task)) return 'config'
  return normalizeAiChainStep(props.initialStep) || 'config'
}

const values = ref({})
const logs = ref([])
const isRunning = ref(false)
const lastResult = ref(null)
const localLiveSnapshot = ref(null)
const labelTileRateSamples = ref([])
const outputFiles = ref([])
const approvalBoardUrl = ref('')
const localApprovalBoardUrl = ref('')
const cloudApprovalBaseUrl = ref('')
const approvalBatch = ref(null)
const approvalDrawerOpen = ref(false)
const balaMaterialBoardUrl = ref('')
const balaMaterialDrawerOpen = ref(false)
const balaReviewBoardUrl = ref('')
const balaReviewDrawerOpen = ref(false)
const aiChainActiveStep = ref('config')
const syncingOdps = ref(false)
const excelLoading = ref({})
const directoryListingLoading = ref({})
const directoryListingError = ref({})
const templateFeedback = ref({})
const runStage = ref('')
const ownedInstanceUid = ref('')
const dynamicParamPatches = ref({})
const dynamicParamProbeLoading = ref(false)
const dynamicParamProbeError = ref('')
const multiSelectOpenId = ref('')
const pdfCropImageRef = ref(null)
const pdfCropResizeHandles = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']
const PDF_CROP_MIN_SIZE = 0.005
const PDF_CROP_TEMPLATE_STORAGE_KEY = 'crawshrimp:shenhui-pdf-crop-templates:v1'
const pdfCropModal = ref({
  open: false,
  type: 'wash_label',
  previewPath: '',
  dataUrl: '',
  pages: [],
  pageIndex: 0,
  activeTemplateId: '',
  templateNameDraft: '',
  zoom: 1,
  loading: false,
  error: '',
  selection: null,
  interaction: null,
})
const pdfCropSavedTemplates = ref({
  wash_label: [],
  hang_tag: [],
})
const pdfCropSavedTemplatesLoaded = ref(false)
const cloudPromptLibrarySearch = ref('')
const cloudPromptLibraryScenario = ref('')
const cloudPromptLibraryTemplatesLoading = ref(false)
const cloudPromptLibraryDialog = ref({
  open: false,
  loading: false,
  error: '',
  libraries: [],
  previewLibraryId: '',
  previewTemplates: [],
})
const AI_CHAIN_PROMPT_LIBRARY_STATE_KEYS = [
  'cloud_prompt_library_name',
  'cloud_prompt_library_source',
  'cloud_prompt_templates_json',
]
const pdfCropManifestDefaultValues = {
  wash_crop_boxes: {
    '[{"x":0.0892,"y":0.2084,"width":0.4189,"height":0.7546}]': true,
  },
  tag_crop_boxes: {
    '[{"x":0.0113,"y":0.2352,"width":0.1535,"height":0.5058}]': true,
  },
}
const dateInputRefs = new Map()
let aiChainBatchPollTimer = null
let aiChainTerminalInstanceUpdateEmitted = false
let currentRunId = null   // 当前触发的任务 run_id，用于轮询匹配
let runAbortToken = 0
let dynamicParamProbeToken = 0
let cloudPromptLibraryLoadToken = 0
let activeTaskIdentityKey = ''
let applyingInitialTaskValues = false
let instanceDraftSaveTimer = null
let instanceDraftSaveTargetUid = ''
let instanceDraftSaveParams = null
let removeOperatorAlertOpenListener = null
const operatorAlertKeys = new Set()

function showOperatorAttention(stage, title, message, detail = '') {
  if (typeof window.cs?.showOperatorAlert !== 'function') return
  const batchId = String(approvalBatch.value?.batch_id || '').trim()
  const key = `${effectiveInstanceUid.value || props.task?.task_id || 'task'}:${batchId}:${stage}`
  if (operatorAlertKeys.has(key)) return
  operatorAlertKeys.add(key)
  void window.cs.showOperatorAlert({
    title,
    message,
    detail,
    target: {
      taskInstanceId: String(effectiveInstanceUid.value || '').trim(),
      batchId: batchId,
      stage: stage,
    },
  }).catch(error => {
    operatorAlertKeys.delete(key)
    console.warn('显示人工处理提醒失败', error)
  })
}

function operatorAlertTargetStep(stage) {
  const normalized = String(stage || '').trim()
  if (normalized === 'pending_generation_confirmation') return 'confirm'
  if (normalized === 'pending_approval') return 'approval'
  if (['creating', 'created', 'create_failed', 'partial_failed'].includes(normalized)) return 'create'
  return 'config'
}

function handleOperatorAlertOpen(payload = {}) {
  const taskInstanceId = String(payload?.taskInstanceId || '').trim()
  const currentInstanceId = String(effectiveInstanceUid.value || '').trim()
  if (taskInstanceId && currentInstanceId && taskInstanceId !== currentInstanceId) return
  if (!isTmallAiImageChainTask.value) return
  const batchId = String(payload?.batchId || '').trim()
  const currentBatchId = String(approvalBatch.value?.batch_id || '').trim()
  if (batchId && currentBatchId && batchId !== currentBatchId) return
  const targetStep = operatorAlertTargetStep(payload?.stage)
  aiChainActiveStep.value = targetStep
  if (targetStep === 'create') startAiChainApprovalBatchPolling()
}

function buildDefaultValues(params = []) {
  const next = {}
  for (const p of (params || [])) {
    if (isBooleanCheckboxParam(p)) next[p.id] = Boolean(p.default)
    else if (p.type === 'checkbox') next[p.id] = Array.isArray(p.default) ? [...p.default] : []
    else if (isModelChainParam(p)) {
      const defaultModel = modelChainDefaultModel(p)
      if (defaultModel.id) next[defaultModel.id] = defaultModel.default ?? ''
      for (const fallback of modelChainFallbackModels(p)) {
        if (fallback.id) next[fallback.id] = fallback.default ?? ''
      }
    }
    else if (isLineListParam(p)) next[p.id] = normalizeLineListRows(p.default, true)
    else if (isSingleTemporalParamType(p.type)) next[p.id] = p.default ?? ''
    else if (isRangeParamType(p.type)) { next[p.id + '_start'] = ''; next[p.id + '_end'] = '' }
    else if (p.type === 'file_excel') {
      next[p.id + '_path'] = ''
      next[p.id + '_rows'] = []
      next[p.id + '_headers'] = []
    }
    else if (p.type === 'directory') {
      next[p.id] = p.default ?? ''
      if (p.include_file_listing) next[p.id + '_files'] = []
    }
    else if (p.type === 'file_images') {
      next[p.id + '_paths'] = normalizeImagePaths(p.default?.paths, imageParamLimit(p))
    }
    else if (isMultiFileParamType(p.type)) {
      next[p.id + '_paths'] = normalizeFilePaths(p.default?.paths)
    }
    else next[p.id] = p.default ?? ''
  }
  return next
}

function applyInitialParamsToValues(initialParams = {}) {
  if (!initialParams || typeof initialParams !== 'object') return
  const next = { ...values.value }
  for (const p of taskParams.value || []) {
    if (isModelChainParam(p)) {
      const modelFields = [modelChainDefaultModel(p), ...modelChainFallbackModels(p)]
      for (const field of modelFields) {
        if (!field.id || !Object.prototype.hasOwnProperty.call(initialParams, field.id)) continue
        next[field.id] = initialParams[field.id]
      }
      continue
    }
    if (!Object.prototype.hasOwnProperty.call(initialParams, p.id)) continue
    const value = initialParams[p.id]
    if (isSingleTemporalParamType(p.type)) next[p.id] = value || ''
    else if (isRangeParamType(p.type)) {
      next[p.id + '_start'] = value?.start || ''
      next[p.id + '_end'] = value?.end || ''
    } else if (p.type === 'file_excel') {
      const nextPath = value?.path || ''
      const currentPath = next[p.id + '_path'] || ''
      const keepCurrentPreview = nextPath && nextPath === currentPath
      next[p.id + '_path'] = nextPath
      next[p.id + '_rows'] = Array.isArray(value?.rows)
        ? value.rows
        : keepCurrentPreview && Array.isArray(next[p.id + '_rows'])
          ? next[p.id + '_rows']
          : []
      next[p.id + '_headers'] = Array.isArray(value?.headers)
        ? value.headers
        : keepCurrentPreview && Array.isArray(next[p.id + '_headers'])
          ? next[p.id + '_headers']
          : []
    } else if (p.type === 'file_images') {
      next[p.id + '_paths'] = normalizeImagePaths(value?.paths, imageParamLimit(p))
    } else if (isLineListParam(p)) {
      next[p.id] = normalizeLineListRows(value, true, true)
    } else if (isMultiFileParamType(p.type)) {
      next[p.id + '_paths'] = normalizeFilePaths(value?.paths)
    } else if (p.type === 'directory') {
      next[p.id] = typeof value === 'string' ? value : value?.root || ''
      if (p.include_file_listing) next[p.id + '_files'] = Array.isArray(initialParams[p.id + '_files']?.paths)
        ? initialParams[p.id + '_files'].paths
        : []
    } else {
      next[p.id] = value
    }
  }
  for (const key of AI_CHAIN_PROMPT_LIBRARY_STATE_KEYS) {
    if (Object.prototype.hasOwnProperty.call(initialParams, key)) next[key] = initialParams[key]
  }
  values.value = next
}

function getTextareaRows(param) {
  const rows = Number(param?.rows || 0)
  if (Number.isFinite(rows) && rows > 0) return Math.max(2, Math.min(8, Math.floor(rows)))
  return 4
}

function getQuickFillOptions(param) {
  return Array.isArray(param?.quick_fill_options)
    ? param.quick_fill_options.map(item => String(item || '').trim()).filter(Boolean)
    : []
}

function applyQuickFill(param, value) {
  const paramId = String(param?.id || '').trim()
  if (!paramId) return
  values.value[paramId] = String(value || '')
}

function isLineListParam(param) {
  return param?.type === 'line_list' || String(param?.ui_variant || '').trim().toLowerCase() === 'line_list'
}

function isModelChainParam(param) {
  return param?.type === 'model_chain'
}

function modelChainDefaultModel(param) {
  const model = param?.default_model && typeof param.default_model === 'object'
    ? param.default_model
    : {}
  return {
    id: String(model.id || 'model_id'),
    label: model.label || '默认模型',
    default: model.default ?? '',
    options: Array.isArray(model.options) ? model.options : [],
  }
}

function modelChainFallbackModels(param) {
  return Array.isArray(param?.fallback_models)
    ? param.fallback_models
      .map((item, index) => ({
        id: String(item?.id || `fallback_model_${index + 1}`),
        label: item?.label || `备选 ${index + 1}`,
        default: item?.default ?? '',
        options: Array.isArray(item?.options) ? item.options : [],
      }))
      .filter(item => item.id)
    : []
}

function modelChainFallbackGridStyle(param) {
  const count = Math.max(1, modelChainFallbackModels(param).length)
  const minWidth = count >= 5 ? '156px' : '180px'
  return { gridTemplateColumns: `repeat(auto-fit, minmax(${minWidth}, 1fr))` }
}

function normalizeLineListRows(value, keepOneEmpty = false, keepEmptyRows = false) {
  let rows = []
  if (Array.isArray(value)) {
    rows = value
  } else if (value && typeof value === 'object') {
    rows = Array.isArray(value.rows)
      ? value.rows
      : Array.isArray(value.activities)
        ? value.activities
        : []
  } else {
    rows = String(value || '').split(/\n+/)
  }
  const normalized = rows
    .map(row => {
      if (row && typeof row === 'object') {
        return String(row.url || row.link || row.entranceUrl || row.entrance_url || row.activityId || row.activity_id || row.id || '').trim()
      }
      return String(row || '').trim()
    })
    .filter(row => keepEmptyRows || row)
  return normalized.length || !keepOneEmpty ? normalized : ['']
}

function getLineListRows(paramId) {
  return normalizeLineListRows(values.value[paramId], true, true)
}

function updateLineListRow(paramId, index, value) {
  const rows = normalizeLineListRows(values.value[paramId], true, true)
  rows[index] = String(value || '')
  values.value[paramId] = rows
}

function addLineListRow(paramId) {
  values.value[paramId] = [...normalizeLineListRows(values.value[paramId], true, true), '']
}

function removeLineListRow(paramId, index) {
  const rows = normalizeLineListRows(values.value[paramId], true, true)
  if (rows.length <= 1) {
    values.value[paramId] = ['']
    return
  }
  rows.splice(index, 1)
  values.value[paramId] = rows.length ? rows : ['']
}

function lineListParamValue(paramId) {
  return normalizeLineListRows(values.value[paramId], false).join('\n')
}

function mergeTaskParams(baseParams = [], patchMap = {}) {
  return (baseParams || []).map(param => {
    const patch = patchMap?.[param.id]
    return patch ? { ...param, ...patch } : param
  })
}

function normalizeSelectFallback(param) {
  const options = Array.isArray(param?.options) ? param.options : []
  const defaultValue = param?.default ?? ''
  if (options.some(opt => opt?.value === defaultValue)) return defaultValue
  if (options.some(opt => opt?.value === '')) return ''
  return options[0]?.value ?? ''
}

function reconcileValuesWithParams(params = []) {
  const next = { ...values.value }
  let changed = false

  for (const p of (params || [])) {
    if (isBooleanCheckboxParam(p)) {
      const current = next[p.id]
      if (typeof current !== 'boolean') {
        next[p.id] = Boolean(current)
        changed = true
      }
      continue
    }

    if (p.type === 'checkbox') {
      const current = Array.isArray(next[p.id]) ? next[p.id].map(v => String(v)) : []
      const valid = new Set((p.options || []).map(opt => String(opt?.value ?? '')))
      const filtered = valid.size ? current.filter(value => valid.has(value)) : current
      const normalized = Array.isArray(next[p.id]) ? filtered : (Array.isArray(p.default) ? [...p.default] : [])
      if (JSON.stringify(next[p.id]) !== JSON.stringify(normalized)) {
        next[p.id] = normalized
        changed = true
      }
      continue
    }

    if (isModelChainParam(p)) {
      for (const field of [modelChainDefaultModel(p), ...modelChainFallbackModels(p)]) {
        if (!field.id) continue
        if (!Object.prototype.hasOwnProperty.call(next, field.id)) {
          next[field.id] = field.default ?? ''
          changed = true
          continue
        }
        const valid = new Set((field.options || []).map(opt => opt?.value))
        if (valid.size && !valid.has(next[field.id])) {
          next[field.id] = normalizeSelectFallback(field)
          changed = true
        }
      }
      continue
    }

    if (isRangeParamType(p.type)) {
      if (!Object.prototype.hasOwnProperty.call(next, p.id + '_start')) {
        next[p.id + '_start'] = ''
        changed = true
      }
      if (!Object.prototype.hasOwnProperty.call(next, p.id + '_end')) {
        next[p.id + '_end'] = ''
        changed = true
      }
      continue
    }

    if (isSingleTemporalParamType(p.type)) {
      if (!Object.prototype.hasOwnProperty.call(next, p.id)) {
        next[p.id] = p.default ?? ''
        changed = true
      }
      continue
    }

    if (p.type === 'file_excel') {
      for (const suffix of ['_path', '_rows', '_headers']) {
        const key = p.id + suffix
        if (!Object.prototype.hasOwnProperty.call(next, key)) {
          next[key] = suffix === '_path' ? '' : []
          changed = true
        }
      }
      continue
    }

    if (p.type === 'file_images') {
      const key = p.id + '_paths'
      if (!Object.prototype.hasOwnProperty.call(next, key)) {
        next[key] = normalizeImagePaths(p.default?.paths, imageParamLimit(p))
        changed = true
      }
      continue
    }

    if (isMultiFileParamType(p.type)) {
      const key = p.id + '_paths'
      if (!Object.prototype.hasOwnProperty.call(next, key)) {
        next[key] = normalizeFilePaths(p.default?.paths)
        changed = true
      }
      continue
    }

    if (p.type === 'directory' && p.include_file_listing) {
      if (!Object.prototype.hasOwnProperty.call(next, p.id)) {
        next[p.id] = p.default ?? ''
        changed = true
      }
      const filesKey = p.id + '_files'
      if (!Object.prototype.hasOwnProperty.call(next, filesKey)) {
        next[filesKey] = []
        changed = true
      }
      continue
    }

    if (!Object.prototype.hasOwnProperty.call(next, p.id)) {
      next[p.id] = p.default ?? ''
      changed = true
      continue
    }

    if (p.type === 'select') {
      const current = next[p.id]
      const valid = new Set(imageAwareParamOptions(p).map(opt => opt?.value))
      if (valid.size && !valid.has(current)) {
        next[p.id] = normalizeSelectFallback(p)
        changed = true
      }
    }
  }

  if (changed) values.value = next
}

const taskParams = computed(() =>
  mergeTaskParams(props.task?.params || [], dynamicParamPatches.value)
)

const hasParamProbeScript = computed(() =>
  !!String(props.task?.param_probe_script || '').trim()
)
const effectiveInstanceUid = computed(() =>
  String(props.instanceUid || ownedInstanceUid.value || '').trim()
)
const isInstanceMode = computed(() => !!effectiveInstanceUid.value)

// 初始化默认值
watch(() => [props.adapterId, props.task], ([adapterId, task]) => {
  if (!task) return
  if (!shouldResetTaskValues(activeTaskIdentityKey, task, adapterId)) return
  const token = ++runAbortToken
  currentRunId = null
  activeTaskIdentityKey = taskIdentityKey(adapterId, task)
  ownedInstanceUid.value = ''
  dynamicParamProbeToken += 1
  dynamicParamPatches.value = {}
  dynamicParamProbeLoading.value = false
  dynamicParamProbeError.value = ''
  applyingInitialTaskValues = true
  values.value = buildDefaultValues(task.params || [])
  applyInitialParamsToValues(props.initialParams)
  syncTmallAiImageParamDefaults({
    deriveRatioFromSize: hasOwnParamValue(props.initialParams, 'image_size') && !hasOwnParamValue(props.initialParams, 'ratio'),
  })
  nextTick(() => { applyingInitialTaskValues = false })
  if (pdfCropSavedTemplatesLoaded.value) applyDefaultPdfCropTemplatesToValues()
  templateFeedback.value = {}
  // 切换 task 时保留/恢复历史日志，不清空
  outputFiles.value = []
  approvalBoardUrl.value = ''
  localApprovalBoardUrl.value = ''
  approvalBatch.value = null
  stopAiChainApprovalBatchPolling()
  aiChainTerminalInstanceUpdateEmitted = false
  approvalDrawerOpen.value = false
  balaMaterialBoardUrl.value = ''
  balaMaterialDrawerOpen.value = false
  balaReviewBoardUrl.value = ''
  balaReviewDrawerOpen.value = false
  aiChainActiveStep.value = initialAiChainActiveStep(adapterId, task)
  syncingOdps.value = false
  isRunning.value = false
  lastResult.value = null
  localLiveSnapshot.value = null
  labelTileRateSamples.value = []
  runStage.value = ''
  // 异步加载该任务的历史日志
  nextTick(async () => {
    try {
      const logR = await window.cs.getTaskLogs(props.adapterId, task.task_id, effectiveInstanceUid.value)
      if (token !== runAbortToken) return
      if (logR.logs) logs.value = logR.logs
      const taskStatus = await window.cs.getTaskStatus(props.adapterId, task.task_id, effectiveInstanceUid.value)
      if (token !== runAbortToken || isRunning.value) return
      const live = taskStatus?.live
      const last = taskStatus?.last_run
      if (live && isTaskActiveStatus(live.status)) {
        applyLocalLiveStatus(live)
        isRunning.value = true
        if (isLabelTileDownload.value && !props.instanceUid) ownedInstanceUid.value = live.instance_uid || ''
        currentRunId = live.run_id ?? last?.id ?? null
        emit('status-change', live)
        if (isLabelTileDownload.value) {
          void waitForRunResult(token).then(result => {
            if (token === runAbortToken && result.status !== 'cancelled') return finishRun(result)
          }).catch(error => console.warn('恢复任务进度失败', error))
        }
      } else if (last?.status === 'stopped' && activeTaskIdentityKey === taskIdentityKey(adapterId, task)) {
        // Keep the persisted stop reason visible after reopening this task.
        lastResult.value = { ok: false, msg: stoppedTaskResultMessage(last) }
      }
      if (isInstanceMode.value || last?.output_files) {
        await refreshOutputFiles()
      }
      scrollToBottom()
    } catch {}
    if (hasParamProbeScript.value) {
      void refreshDynamicParamPatches()
    }
  })
}, { immediate: true })

watch(() => props.initialParams, (next) => {
  if (!props.task) return
  applyingInitialTaskValues = true
  applyInitialParamsToValues(next)
  syncTmallAiImageParamDefaults({
    deriveRatioFromSize: hasOwnParamValue(next, 'image_size') && !hasOwnParamValue(next, 'ratio'),
  })
  nextTick(() => { applyingInitialTaskValues = false })
}, { deep: true })

watch(values, () => {
  scheduleInstanceDraftParamSave()
}, { deep: true })

const executeModeParam = computed(() =>
  taskParams.value.find(p =>
    p?.id === 'execute_mode' &&
    p?.type === 'radio' &&
    (p?.options || []).some(opt => opt?.value === 'plan') &&
    (p?.options || []).some(opt => ['live', 'live_publish'].includes(opt?.value))
  ) || null
)

const autoPrecheckFlow = computed(() =>
  props.task?.execution_ui_mode === 'precheck_before_live' && !!executeModeParam.value
)

const visibleParams = computed(() =>
  orderVisibleParams(taskParams.value.filter(isParamVisibleInForm))
)

const validationOnlyLabel = computed(() =>
  props.task?.validation_only_label || '仅校验 Excel'
)

const autoPrecheckNote = computed(() =>
  props.task?.auto_precheck_note || '执行前会自动做 Excel 预检'
)

const liveProgress = computed(() => localLiveSnapshot.value || props.task?.live || {})
const liveStatus = computed(() => liveProgress.value?.status || '')
const isLabelTileDownload = computed(() =>
  props.adapterId === 'shenhui-new-arrival' && props.task?.task_id === 'batch_label_tile_download'
)
const labelTileProgressTracks = computed(() =>
  isRunning.value && isLabelTileDownload.value
    ? buildLabelTileProgressTracks(liveProgress.value, labelTileRateSamples.value)
    : null
)
const paramsGridClass = computed(() =>
  props.adapterId === 'shopee-webchat-bulk-reply' ? 'params-grid-shopee-bulk' : ''
)
const useEnhancedProgressUi = computed(() =>
  resolveTaskProgressConfig(props.adapterId, props.task?.task_id).usage.taskRunner === 'enhanced'
)
const isTaskOdpsSyncable = computed(() =>
  isOdpsSyncableTask(props.adapterId, props.task?.task_id)
)
const isTmallAiImageChainTask = computed(() =>
  isCurrentTmallAiImageChainTask()
)
const tmallAiImageSizeOptions = computed(() =>
  sizesForRatio(tmallAiImageRatioValue()).map(size => ({
    value: size,
    label: size,
  }))
)
const cloudPromptLibraryScenarios = computed(() => {
  const seen = new Set()
  for (const library of cloudPromptLibraryDialog.value.libraries || []) {
    const scenario = String(library?.scenario || '').trim()
    if (scenario) seen.add(scenario)
  }
  return Array.from(seen)
})
const filteredCloudPromptLibraries = computed(() => {
  const search = cloudPromptLibrarySearch.value.trim().toLowerCase()
  const scenario = cloudPromptLibraryScenario.value.trim()
  return (cloudPromptLibraryDialog.value.libraries || []).filter(library => {
    if (scenario && String(library?.scenario || '').trim() !== scenario) return false
    if (!search) return true
    const haystack = [
      library?.name,
      library?.scenario,
      library?.status,
      ...(library?.templates || []).flatMap(template => [
        template?.group_name,
        template?.field_name,
        template?.prompt_text,
      ]),
    ].join(' ').toLowerCase()
    return haystack.includes(search)
  })
})
const selectedCloudPromptLibrary = computed(() =>
  (cloudPromptLibraryDialog.value.libraries || []).find(library =>
    String(library?.id || '') === String(cloudPromptLibraryDialog.value.previewLibraryId || '')
  ) || null
)
const cloudPromptLibrarySelectionLabel = computed(() =>
  String(values.value.cloud_prompt_library_name || '').trim()
    || (values.value.cloud_prompt_library_id ? `已选择库 #${values.value.cloud_prompt_library_id}` : '未选择 Prompt 库')
)
const cloudPromptLibrarySelectionMeta = computed(() => {
  if (!values.value.cloud_prompt_library_id) return '选择 Prompt 库'
  const source = String(values.value.cloud_prompt_library_source || '').trim() === 'local' ? '本地库' : '云端库'
  return `${source} · 更换 Prompt 库`
})
const previewCloudPromptLibraryTitle = computed(() =>
  selectedCloudPromptLibrary.value?.name || 'Prompt 模板预览'
)
const cloudPromptLibraryPreviewTemplates = computed(() =>
  cloudPromptLibraryDialog.value.previewTemplates || []
)
const aiChainAssets = computed(() =>
  (approvalBatch.value?.items || []).flatMap(item => item.assets || [])
)
const aiChainAiAssets = computed(() =>
  aiChainAssets.value.filter(asset => asset.kind === 'ai')
)
const aiChainCreateRows = computed(() =>
  (approvalBatch.value?.submit_result_rows || []).filter(row => row?.阶段 === '天猫上传/创建测图任务')
)
const aiChainSubmitProgress = computed(() => approvalBatch.value?.submit_progress || {})
const aiChainCreateStatus = computed(() => {
  const status = String(approvalBatch.value?.status || '').trim()
  if (status === 'submitted' && aiChainCreateRows.value.some(row => String(row?.执行结果 || '').includes('失败'))) {
    return 'partial_failed'
  }
  return status
})
const aiChainCreateCounts = computed(() => {
  const submitSummary = approvalBatch.value?.submit_summary || {}
  const attempted = Number(submitSummary.attempted ?? aiChainCreateRows.value.length ?? 0)
  const succeeded = Number(submitSummary.succeeded ?? aiChainCreateRows.value.filter(row => String(row?.执行结果 || '').includes('已创建')).length)
  const failed = Number(submitSummary.failed ?? aiChainCreateRows.value.filter(row => String(row?.执行结果 || '').includes('失败')).length)
  return {
    attempted: Number.isFinite(attempted) ? attempted : 0,
    succeeded: Number.isFinite(succeeded) ? succeeded : 0,
    failed: Number.isFinite(failed) ? failed : 0,
  }
})
const aiChainSubmitProgressTotal = computed(() => {
  const total = Number(aiChainSubmitProgress.value?.total || 0)
  if (Number.isFinite(total) && total > 0) return total
  return aiChainCreateCounts.value.attempted || aiChainCreateRows.value.length
})
const aiChainSubmitProgressCompleted = computed(() => {
  const completed = Number(aiChainSubmitProgress.value?.completed ?? aiChainSubmitProgress.value?.attempted ?? 0)
  if (Number.isFinite(completed) && completed > 0) return Math.min(completed, aiChainSubmitProgressTotal.value || completed)
  return aiChainCreateCounts.value.attempted || aiChainCreateRows.value.length
})
const aiChainSubmitProgressImageCount = computed(() => {
  const explicit = Number(aiChainSubmitProgress.value?.image_total || aiChainSubmitProgress.value?.current_images || 0)
  if (Number.isFinite(explicit) && explicit > 0) return explicit
  const lastRow = aiChainCreateRows.value[aiChainCreateRows.value.length - 1] || {}
  const lastCount = Number(lastRow?.提交图片数量 || 0)
  if (Number.isFinite(lastCount) && lastCount > 0) return lastCount
  return aiChainAiAssets.value.filter(asset => asset.status === 'approved').length
})
const aiChainSubmitProgressPercent = computed(() => {
  const total = aiChainSubmitProgressTotal.value
  if (!total) return 0
  return Math.max(0, Math.min(100, Math.round((aiChainSubmitProgressCompleted.value / total) * 100)))
})
const aiChainShowSubmitProgress = computed(() =>
  aiChainSubmitProgressTotal.value > 0 || ['submitting', 'submitted', 'created', 'partial_failed', 'create_failed'].includes(aiChainCreateStatus.value)
)
const aiChainSubmitProgressText = computed(() => {
  const progress = aiChainSubmitProgress.value || {}
  const message = String(progress.message || '').trim()
  if (message) return message
  if (aiChainCreateStatus.value === 'submitting') return '正在提交已确认图片并创建测图任务'
  if (aiChainCreateStatus.value === 'created') return '全部测图任务已提交'
  if (['partial_failed', 'create_failed'].includes(aiChainCreateStatus.value)) return '提交完成，存在失败款'
  return aiChainCreateSummary.value
})
const aiChainCreateStartedStatuses = new Set(['creating', 'submitting', 'submitted', 'created', 'partial_failed', 'create_failed'])
const aiChainCreateTerminalStatuses = new Set(['created', 'partial_failed', 'create_failed'])
const aiChainGenerationConfirmationStatus = 'pending_generation_confirmation'
const aiChainWorkflowStatuses = new Set([aiChainGenerationConfirmationStatus, 'pending_approval', 'submitting', 'submitted', 'created', 'partial_failed', 'create_failed'])
const isCloudApprovalBoard = computed(() => isCloudApprovalBoardUrl(approvalBoardUrl.value))
const tmallClientApprovalBoardUrl = computed(() => {
  const local = String(localApprovalBoardUrl.value || '').trim()
  if (local) return local
  return isLocalTmallApprovalBoardUrl(approvalBoardUrl.value) ? approvalBoardUrl.value : ''
})
const aiChainLifecycle = computed(() => {
  const createStatus = aiChainCreateStatus.value
  const aiTotal = aiChainAiAssets.value.length
  const approved = aiChainAiAssets.value.filter(asset => asset.status === 'approved').length
  const rejected = aiChainAiAssets.value.filter(asset => asset.status === 'rejected').length
  const pending = aiChainAiAssets.value.filter(asset => !['approved', 'rejected'].includes(asset.status)).length
  const hasCloudApprovalBoard = isCloudApprovalBoard.value && Boolean(approvalBoardUrl.value)
  const hasBatchPayload = Boolean(approvalBatch.value?.batch_id || approvalBatch.value?.items?.length || createStatus || hasCloudApprovalBoard)
  const createStarted = aiChainCreateRows.value.length > 0 || aiChainCreateStartedStatuses.has(createStatus)
  const confirmationReady = createStatus === aiChainGenerationConfirmationStatus
  const generationDone = aiTotal > 0 || createStarted || (hasCloudApprovalBoard && !confirmationReady)
  const confirmationStarted = confirmationReady || generationDone || createStarted
  const confirmationDone = generationDone || createStarted
  const approvalStarted = hasCloudApprovalBoard || aiTotal > 0 || (aiChainWorkflowStatuses.has(createStatus) && generationDone)
  const approvalDone = createStarted || (aiTotal > 0 && pending === 0 && approved > 0)
  const approvalBlocked = aiTotal > 0 && pending === 0 && approved <= 0 && rejected > 0
  return {
    aiTotal,
    approved,
    rejected,
    pending,
    hasBatchPayload,
    createStatus,
    createStarted,
    confirmationReady,
    confirmationStarted,
    confirmationDone,
    generationDone,
    approvalStarted,
    approvalDone,
    approvalBlocked,
  }
})
const aiChainCreateSummary = computed(() => {
  const lifecycle = aiChainLifecycle.value
  if (!approvalBoardUrl.value) return '等待审批批次生成'
  if (lifecycle.confirmationReady) return '等待确认提交生图任务'
  if (!lifecycle.generationDone && lifecycle.hasBatchPayload) return '等待 AI 图生成'
  if (!lifecycle.generationDone) return '审批批次读取中'
  if (lifecycle.createStatus === 'submitting') {
    return String(aiChainSubmitProgress.value?.message || '').trim() || `提交 ${aiChainSubmitProgressCompleted.value}/${aiChainSubmitProgressTotal.value || '?'} 项`
  }
  if (!aiChainCreateRows.value.length) return '确认图片后触发上传和创建'
  const counts = aiChainCreateCounts.value
  return `尝试 ${counts.attempted || aiChainCreateRows.value.length} 个提交项 / 成功 ${counts.succeeded} / 失败 ${counts.failed}`
})
const aiChainSteps = computed(() => {
  const lifecycle = aiChainLifecycle.value
  const createStatus = lifecycle.createStatus
  return [
    {
      id: 'config',
      index: '01',
      title: '任务配置',
      detail: lifecycle.confirmationStarted
        ? '已生成确认批次'
        : isRunning.value
          ? '任务执行中'
          : '填写导入表、Prompt 来源和生图参数',
      state: lifecycle.confirmationStarted ? 'done' : 'active',
    },
    {
      id: 'confirm',
      index: '02',
      title: '确认提交',
      detail: lifecycle.confirmationReady
        ? '确认图片和 Prompt 后提交批量生图'
        : lifecycle.confirmationDone
          ? '已提交生图任务'
          : '找图完成后显示确认看板',
      state: lifecycle.confirmationDone
        ? 'done'
        : lifecycle.confirmationReady || isRunning.value
          ? 'active'
          : 'pending',
    },
    {
      id: 'approval',
      index: '03',
      title: '生图看板 / 审批',
      detail: lifecycle.generationDone
        ? `AI 图 ${lifecycle.aiTotal} 张，确认 ${lifecycle.approved} / 舍弃 ${lifecycle.rejected} / 待定 ${lifecycle.pending}`
        : '确认提交生图任务后显示图片看板',
      state: lifecycle.approvalDone
        ? 'done'
        : lifecycle.approvalBlocked
          ? 'error'
          : lifecycle.approvalStarted || isRunning.value
            ? 'active'
            : 'pending',
    },
    {
      id: 'create',
      index: '04',
      title: '创建结果',
      detail: aiChainCreateSummary.value,
      state: createStatus === 'created'
        ? 'done'
        : ['partial_failed', 'create_failed'].includes(createStatus)
          ? 'error'
          : lifecycle.createStarted
            ? 'active'
            : 'pending',
    },
  ]
})
function setAiChainActiveStep(stepId) {
  const next = normalizeAiChainStep(stepId)
  if (!next) return
  aiChainActiveStep.value = next
}

function isCurrentTmallAiImageChainTask() {
  return isTmallAiImageChainIdentity(props.adapterId, props.task)
}

function hasOwnParamValue(source, key) {
  return !!source && typeof source === 'object' && Object.prototype.hasOwnProperty.call(source, key)
}

function imageAwareParamOptions(param) {
  const imageTask = ['bala_ai_face_background_generate', 'buyer_show_ai_generate', 'tmall_ai_image_test_chain'].includes(props.task?.id)
  if (imageTask && ['model', 'model_id'].includes(param.id)) {
    const known = new Set((param.options || []).map(option => option.value))
    return [...(param.options || []), ...AI_IMAGE_MODELS.filter(model => model.custom && !known.has(model.id)).map(model => ({ value: model.id, label: model.label }))]
  }
  return param.options || []
}

function normalizedTmallAiImageRatio(value) {
  const ratio = String(value || '').trim()
  return AI_IMAGE_RATIOS.includes(ratio) ? ratio : '3:4'
}

function tmallAiImageRatioValue(source = values.value) {
  return normalizedTmallAiImageRatio(source?.ratio)
}

function tmallAiImageModelValue(source = values.value) {
  const modelId = String(source?.model_id || source?.modelId || '').trim()
  if (AI_IMAGE_MODELS.some(model => model.id === modelId)) return modelId

  const modelKey = String(source?.model || source?.model_key || '').trim()
  const tier = String(source?.one_xm_key_tier || source?.model_key_tier || '').trim().toLowerCase()
  if (modelKey === 'gpt-image-2' && tier === '2k') return 'gpt-image-2k'
  if (modelKey === 'gpt-image-2' && tier === '4k') return 'gpt-image-4k'
  const directModel = AI_IMAGE_MODELS.find(model => model.key === modelKey && model.key !== 'gpt-image-2')
  return directModel?.id || 'gpt-image-4k'
}

function tmallAiImageModel(source = values.value) {
  return getAiImageModel(tmallAiImageModelValue(source))
}

function tmallAiImageRunKeyTier(model) {
  const tier = String(model?.keyTier || '').trim().toLowerCase()
  return tier === '4k' || tier === '2k' ? tier : 'auto'
}

function tmallAiImageSizeTierForModel(model) {
  return String(model?.keyTier || '').trim().toLowerCase() === '4k' ? '4k' : '2k'
}

function tmallAiImageKeyTierValue(source = values.value) {
  return tmallAiImageSizeTierForModel(tmallAiImageModel(source))
}

function syncTmallAiImageParamDefaults(options = {}) {
  if (!isCurrentTmallAiImageChainTask()) return
  const next = { ...values.value }
  const model = tmallAiImageModel(next)
  if (options.deriveRatioFromSize && String(next.image_size || '').trim()) {
    next.ratio = ratioForSize(next.image_size, next.ratio || '3:4')
  }
  const ratio = normalizedTmallAiImageRatio(next.ratio)
  const keyTier = tmallAiImageRunKeyTier(model)
  const sizeTier = tmallAiImageSizeTierForModel(model)
  const size = sizeForRatio(ratio, String(next.image_size || '').trim(), sizeTier)
  if (
    next.model_id === model.id
    && next.model === model.key
    && next.one_xm_key_tier === keyTier
    && next.ratio === ratio
    && next.image_size === size
  ) return
  next.model_id = model.id
  next.model = model.key
  next.one_xm_key_tier = keyTier
  next.ratio = ratio
  next.image_size = size
  values.value = next
}

function updateTmallAiImageModel(value) {
  if (!isCurrentTmallAiImageChainTask()) return
  const model = getAiImageModel(value)
  values.value.model_id = model.id
  values.value.model = model.key
  values.value.one_xm_key_tier = tmallAiImageRunKeyTier(model)
  values.value.image_size = defaultSizeForRatio(tmallAiImageRatioValue(), tmallAiImageSizeTierForModel(model))
}

function updateTmallAiImageRatio(value) {
  if (!isCurrentTmallAiImageChainTask()) return
  values.value.ratio = normalizedTmallAiImageRatio(value)
  syncTmallAiImageParamDefaults()
}

function updateTmallAiImageSize(value) {
  if (!isCurrentTmallAiImageChainTask()) return
  const size = String(value || '').trim()
  const ratio = ratioForSize(size, tmallAiImageRatioValue())
  values.value.image_size = sizeForRatio(ratio, size, tmallAiImageKeyTierValue())
  values.value.ratio = normalizedTmallAiImageRatio(ratio)
}

function isTmallAiImageModelParam(param) {
  return isCurrentTmallAiImageChainTask() && param?.type === 'select' && param?.id === 'model_id'
}

function isTmallAiImageRatioParam(param) {
  return isCurrentTmallAiImageChainTask() && param?.type === 'select' && param?.id === 'ratio'
}

function isTmallAiImageSizeParam(param) {
  return isCurrentTmallAiImageChainTask() && param?.type === 'select' && param?.id === 'image_size'
}

function isCloudPromptLibraryParam(param) {
  return isTmallAiImageChainTask.value && String(param?.id || '') === 'cloud_prompt_library_id'
}

function closeCloudPromptLibraryDialog() {
  cloudPromptLibraryDialog.value.open = false
}

function clearCloudPromptLibrary() {
  values.value.cloud_prompt_library_id = ''
  values.value.cloud_prompt_library_name = ''
  values.value.cloud_prompt_library_source = ''
  values.value.cloud_prompt_templates_json = ''
}

async function openCloudPromptLibraryDialog() {
  cloudPromptLibraryDialog.value = {
    ...cloudPromptLibraryDialog.value,
    open: true,
    error: '',
  }
  if (!(cloudPromptLibraryDialog.value.libraries || []).length) {
    await loadCloudPromptLibraries()
  } else if (values.value.cloud_prompt_library_id) {
    const selected = cloudPromptLibraryDialog.value.libraries.find(library =>
      buildPromptLibraryTaskSelection(library).cloud_prompt_library_id === String(values.value.cloud_prompt_library_id)
    )
    if (selected) await previewCloudPromptLibrary(selected)
  }
}

async function loadCloudPromptLibraries() {
  const requestToken = ++cloudPromptLibraryLoadToken
  cloudPromptLibraryDialog.value.loading = true
  cloudPromptLibraryDialog.value.error = ''
  try {
    const result = await loadPromptLibraryPickerSources({
      listLocalLibraries: () => window.cs.listLocalPromptLibraries(),
      listCloudLibraries: () => window.cs.listCloudPromptLibraries(),
      onLocal: ({ localLibraries, errors }) => {
        if (requestToken !== cloudPromptLibraryLoadToken) return
        const libraries = buildPromptLibraryPickerLibraries({ localLibraries })
        applyPromptLibraryDialogLibraries(libraries)
        if (libraries.length) cloudPromptLibraryDialog.value.loading = false
        if (!libraries.length && errors.length) cloudPromptLibraryDialog.value.error = errors.join('；')
      },
    })
    if (requestToken !== cloudPromptLibraryLoadToken) return
    const libraries = buildPromptLibraryPickerLibraries(result)
    applyPromptLibraryDialogLibraries(libraries)
    cloudPromptLibraryDialog.value.error = !libraries.length && result.errors.length ? result.errors.join('；') : ''
  } catch (error) {
    if (requestToken === cloudPromptLibraryLoadToken) {
      cloudPromptLibraryDialog.value.error = error?.message || String(error)
    }
  } finally {
    if (requestToken === cloudPromptLibraryLoadToken) cloudPromptLibraryDialog.value.loading = false
  }
}

function applyPromptLibraryDialogLibraries(libraries) {
  const items = Array.isArray(libraries) ? libraries : []
  cloudPromptLibraryDialog.value.libraries = items
  const selected = items.find(library =>
    buildPromptLibraryTaskSelection(library).cloud_prompt_library_id === String(values.value.cloud_prompt_library_id || '')
  ) || items[0]
  cloudPromptLibraryDialog.value.previewLibraryId = String(selected?.id || '')
  cloudPromptLibraryDialog.value.previewTemplates = Array.isArray(selected?.templates) ? selected.templates : []
}

async function loadCloudPromptLibraryTemplates(libraryId) {
  const id = String(libraryId || '').trim()
  if (!id) {
    cloudPromptLibraryDialog.value.previewTemplates = []
    return
  }
  cloudPromptLibraryTemplatesLoading.value = true
  try {
    const library = cloudPromptLibraryDialog.value.libraries.find(candidate =>
      String(candidate?.id || '').trim() === id
    )
    cloudPromptLibraryDialog.value.error = ''
    cloudPromptLibraryDialog.value.previewTemplates = Array.isArray(library?.templates) ? library.templates : []
  } catch (error) {
    cloudPromptLibraryDialog.value.error = error?.message || String(error)
    cloudPromptLibraryDialog.value.previewTemplates = []
  } finally {
    cloudPromptLibraryTemplatesLoading.value = false
  }
}

async function previewCloudPromptLibrary(library) {
  const id = String(library?.id || '').trim()
  if (!id) return
  cloudPromptLibraryDialog.value.previewLibraryId = id
  await loadCloudPromptLibraryTemplates(id)
}

function chooseCloudPromptLibrary(library) {
  if (!library?.id) return
  Object.assign(values.value, buildPromptLibraryTaskSelection(library))
  closeCloudPromptLibraryDialog()
}

async function refreshCloudApprovalBaseUrl() {
  try {
    if (typeof window.cs?.getCloudApprovalStatus !== 'function') return
    const status = await window.cs.getCloudApprovalStatus()
    cloudApprovalBaseUrl.value = String(status?.base_url || '').trim()
  } catch {
    cloudApprovalBaseUrl.value = ''
  }
}

watch(approvalBoardUrl, (url, previousUrl) => {
  if (!isTmallAiImageChainTask.value || !url || previousUrl) return
  if (aiChainActiveStep.value === 'config') aiChainActiveStep.value = 'confirm'
})

const odpsSyncFiles = computed(() =>
  outputFiles.value
    .map(path => buildOdpsSyncFile(props.adapterId, props.task?.task_id, path))
    .filter(isOdpsSyncableFile)
)
const canSyncOdps = computed(() => odpsSyncFiles.value.length > 0)
const latestExcelOutput = computed(() => odpsSyncFiles.value[0]?.path || '')

function isTaskActiveStatus(status) {
  return ['running', 'pausing', 'paused', 'stopping'].includes(status)
}

const runningLabel = computed(() => {
  if (liveStatus.value === 'pausing') return '⏳ 暂停中…'
  if (liveStatus.value === 'paused') return '⏸ 已暂停'
  if (liveStatus.value === 'stopping') return '⏳ 停止中…'
  if (isLabelTileDownload.value) {
    const { phase } = liveProgress.value
    if (phase === 'prepare_label_tile') return '⏳ 正在整理下载文件…'
    if (phase === 'export_label_tile') return '⏳ 正在导出文件…'
    if (phase === 'compress_images' || phase === 'compress_pdfs') return '⏳ 正在压缩…'
  }
  if (runStage.value === 'plan') return '⏳ 预检中…'
  if (runStage.value === 'live') return '⏳ live 执行中…'
  if (runStage.value === 'sync') return '⏳ 同步DataWorks…'
  return '⏳ 进行中…'
})

const missingRequired = computed(() => {
  if (!props.task) return false
  return visibleParams.value.some(p => {
    if (!p.required) return false
    if (isBooleanCheckboxParam(p)) return values.value[p.id] !== true
    if (p.type === 'checkbox') return !(values.value[p.id] || []).length
    if (isLineListParam(p)) return !lineListParamValue(p.id)
    if (p.type === 'file_excel') return !values.value[p.id + '_path']
    if (p.type === 'file_images') return !(values.value[p.id + '_paths'] || []).length
    if (isMultiFileParamType(p.type)) return !(values.value[p.id + '_paths'] || []).length
    if (isSingleTemporalParamType(p.type)) return !values.value[p.id]
    if (isRangeParamType(p.type)) {
      return !values.value[p.id + '_start'] || !values.value[p.id + '_end']
    }
    return !values.value[p.id]
  })
})

const progressSummary = computed(() =>
  buildTaskRunnerProgressSummary({
    adapterId: props.adapterId,
    taskId: props.task?.task_id,
    live: liveProgress.value,
    liveStatus: liveStatus.value,
    isRunning: isRunning.value,
  })
)

const pdfCropSourcePaths = computed(() =>
  pdfCropSourcePathsForType(pdfCropModal.value.type)
)

const pdfCropTemplateSummary = computed(() => {
  const wash = String(values.value.wash_crop_boxes || '').trim() ? '洗唛已设置' : '洗唛未设置'
  const tag = String(values.value.tag_crop_boxes || '').trim() ? '吊牌已设置' : '吊牌未设置'
  return `${wash} / ${tag}`
})

const currentPdfCropSavedTemplates = computed(() =>
  pdfCropSavedTemplates.value[pdfCropModal.value.type] || []
)

const currentPdfCropTemplateText = computed(() => {
  const field = pdfCropTemplateField(pdfCropModal.value.type)
  const boxes = parsePdfCropTemplate(values.value[field])
  const templateText = boxes.length ? `当前模板 ${boxes.length} 个截图框` : '当前模板未设置'
  const pageCount = pdfCropModal.value.pages.length
  return pageCount > 1 ? `${templateText} / 预览 ${pageCount} 页` : templateText
})

const currentPdfCropPage = computed(() => {
  const pages = Array.isArray(pdfCropModal.value.pages) ? pdfCropModal.value.pages : []
  return pages[pdfCropModal.value.pageIndex] || pages[0] || null
})

const currentPdfCropPageText = computed(() => {
  const pages = Array.isArray(pdfCropModal.value.pages) ? pdfCropModal.value.pages : []
  if (!pages.length) return '未生成页面'
  const page = currentPdfCropPage.value
  return `第 ${page?.page || pdfCropModal.value.pageIndex + 1} / ${pages.length} 页`
})

const canGoPrevPdfCropPage = computed(() => pdfCropModal.value.pageIndex > 0)
const canGoNextPdfCropPage = computed(() => pdfCropModal.value.pageIndex < pdfCropModal.value.pages.length - 1)

const hasPdfCropPreview = computed(() =>
  Boolean(pdfCropModal.value.dataUrl || pdfCropModal.value.pages.length)
)

const pdfCropBaseDisplayWidth = computed(() => {
  const page = currentPdfCropPage.value
  const width = Number(page?.width || 0)
  const height = Number(page?.height || 0)
  if (pdfCropModal.value.type === 'wash_label') {
    return Math.max(720, Math.min(980, width || 820))
  }
  const scaled = width ? width * 0.44 : 1320
  return Math.max(1100, Math.min(1650, scaled))
})

const pdfCropCanvasDisplayWidth = computed(() =>
  Math.round(pdfCropBaseDisplayWidth.value * clampPdfCropZoom(pdfCropModal.value.zoom))
)

const pdfCropCanvasStyle = computed(() => ({
  width: `${pdfCropCanvasDisplayWidth.value}px`,
}))

const pdfCropZoomText = computed(() =>
  `${Math.round(clampPdfCropZoom(pdfCropModal.value.zoom) * 100)}%`
)

const pdfCropSelectionStyle = computed(() => {
  const selection = pdfCropModal.value.selection
  if (!selection) return {}
  return {
    left: `${selection.x * 100}%`,
    top: `${selection.y * 100}%`,
    width: `${selection.width * 100}%`,
    height: `${selection.height * 100}%`,
  }
})

const pdfCropSelectionText = computed(() => {
  const selection = pdfCropModal.value.selection
  if (!selection) return '未选择截图范围'
  return `x=${selection.x.toFixed(4)}, y=${selection.y.toFixed(4)}, w=${selection.width.toFixed(4)}, h=${selection.height.toFixed(4)}`
})

function paramLayoutClass(param) {
  if (!param) return 'param-span-compact'
  const explicitSpan = normalizeParamUiSpan(param.ui_span)
  if (explicitSpan) return explicitSpan
  if (props.adapterId === 'shopee-webchat-bulk-reply') {
    if (['mode', 'run_mode'].includes(param.id)) {
      return 'param-span-half'
    }
    if (['start_row', 'end_row', 'batch_size'].includes(param.id)) {
      return 'param-span-third'
    }
  }
  if (param.type === 'directory' || param.type === 'file_excel' || param.type === 'file_images' || isMultiFileParamType(param.type) || param.type === 'checkbox' || param.type === 'textarea' || isLineListParam(param) || isModelChainParam(param) || isRangeParamType(param.type) || isSingleTemporalParamType(param.type)) {
    return 'param-span-full'
  }
  if (param.type === 'radio' && (param.options?.length || 0) > 2) {
    return 'param-span-full'
  }
  return 'param-span-compact'
}

function normalizeParamUiSpan(uiSpan) {
  const raw = String(uiSpan || '').trim().toLowerCase()
  if (raw === 'full') return 'param-span-full'
  if (raw === 'half') return 'param-span-half'
  if (raw === 'third') return 'param-span-third'
  if (raw === 'compact') return 'param-span-compact'
  return ''
}

function isCheckboxDropdown(param) {
  return param?.type === 'checkbox' && String(param?.ui_variant || '').trim().toLowerCase() === 'dropdown_multi'
}

function isBooleanCheckboxParam(param) {
  return param?.type === 'checkbox' && !(Array.isArray(param?.options) && param.options.length)
}

function getCheckboxSelectedLabels(param) {
  const selected = Array.isArray(values.value[param?.id]) ? values.value[param.id].map(v => String(v)) : []
  if (!selected.length) return []
  const optionMap = new Map((param?.options || []).map(opt => [String(opt?.value ?? ''), String(opt?.label ?? opt?.value ?? '')]))
  return selected
    .map(value => optionMap.get(value) || value)
    .filter(Boolean)
}

function getCheckboxSelectionSummary(param) {
  const labels = getCheckboxSelectedLabels(param)
  if (!labels.length) return param?.placeholder || '请选择，可多选'
  if (labels.length <= 2) return labels.join('、')
  return `已选 ${labels.length} 项：${labels.slice(0, 2).join('、')}…`
}

function isMultiSelectOpen(paramId) {
  return multiSelectOpenId.value === paramId
}

function toggleMultiSelect(paramId) {
  multiSelectOpenId.value = multiSelectOpenId.value === paramId ? '' : paramId
}

function clearCheckboxSelection(paramId) {
  values.value[paramId] = []
}

function closeMultiSelect() {
  multiSelectOpenId.value = ''
}

function extractProbeErrorMessage(payload) {
  if (!payload) return ''
  if (typeof payload === 'string') return payload.trim()
  if (typeof payload?.detail === 'string' && payload.detail.trim()) return payload.detail.trim()
  if (typeof payload?.error === 'string' && payload.error.trim()) return payload.error.trim()
  if (typeof payload?.message === 'string' && payload.message.trim()) return payload.message.trim()
  return ''
}

function shouldSilenceProbeError(rawMessage) {
  const text = String(rawMessage || '').trim()
  if (!text) return true
  return (
    text.includes('请先登录后再运行 probe') ||
    text.includes('当前页面未登录') ||
    text.includes('未登录 Shein 运营助手')
  )
}

function formatProbeErrorMessage(error) {
  const raw = extractProbeErrorMessage(error) || String(error?.message || error || '').trim()
  if (shouldSilenceProbeError(raw)) return ''
  if (!raw) {
    return '页面筛选项探测失败，请确认当前标签页已打开 SHEIN 商品分析-商品明细页并已完成加载'
  }
  if (raw.startsWith('页面筛选项探测失败：')) return raw
  if (raw === '页面筛选项探测失败') {
    return '页面筛选项探测失败，请确认当前标签页已打开 SHEIN 商品分析-商品明细页并已完成加载'
  }
  return `页面筛选项探测失败：${raw}`
}

function handleDocumentPointerDown(event) {
  if (!multiSelectOpenId.value) return
  const target = event?.target
  if (typeof target?.closest === 'function' && target.closest('[data-multi-select-root]')) return
  closeMultiSelect()
}

function handleDocumentKeydown(event) {
  if (event?.key === 'Escape') closeMultiSelect()
}

function imageParamLimit(param) {
  const value = Number(param?.max || 0)
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : 0
}

function normalizeImagePaths(paths, maxCount = 0) {
  const normalized = Array.isArray(paths)
    ? paths.map(path => String(path || '').trim()).filter(Boolean)
    : []
  return maxCount > 0 ? normalized.slice(0, maxCount) : normalized
}

function isMultiFileParamType(type) {
  return ['file_zip', 'file_pdf'].includes(String(type || ''))
}

function normalizeFilePaths(paths) {
  const normalized = Array.isArray(paths)
    ? paths.map(path => String(path || '').trim()).filter(Boolean)
    : []
  return [...new Set(normalized)]
}

function normalizeDirectoryFileListing(files) {
  const source = Array.isArray(files?.paths) ? files.paths : (Array.isArray(files) ? files : [])
  const seen = new Set()
  const normalized = []
  for (const entry of source) {
    const rawPath = typeof entry === 'string' ? entry : entry?.path
    const filePath = String(rawPath || '').trim()
    if (!filePath || seen.has(filePath)) continue
    seen.add(filePath)
    if (entry && typeof entry === 'object') {
      normalized.push({
        path: filePath,
        relativePath: String(entry.relativePath || '').trim(),
        mtimeMs: Number.isFinite(Number(entry.mtimeMs)) ? Number(entry.mtimeMs) : 0,
        size: Number.isFinite(Number(entry.size)) ? Number(entry.size) : 0,
      })
    } else {
      normalized.push({ path: filePath, relativePath: '', mtimeMs: 0, size: 0 })
    }
  }
  return normalized
}

function imageSummary(param) {
  const count = (values.value[param.id + '_paths'] || []).length
  const maxCount = imageParamLimit(param)
  if (!count) {
    return maxCount > 0
      ? `点击选择图片（支持多选，最多 ${maxCount} 张）…`
      : '点击选择图片（支持多选）…'
  }
  return maxCount > 0 ? `${count} / ${maxCount} 张图片` : `${count} 张图片`
}

function filePickerIcon(param) {
  if (param?.type === 'file_zip') return '🗜'
  if (param?.type === 'file_pdf') return '📄'
  return '📎'
}

function filePickerButtonLabel(param) {
  if (param?.type === 'file_zip') return '选择 ZIP'
  if (param?.type === 'file_pdf') return '选择 PDF'
  return '选择文件'
}

function filePathsSummary(param) {
  const count = (values.value[param.id + '_paths'] || []).length
  if (count) {
    if (param?.type === 'file_zip') return `${count} 个 ZIP 压缩包`
    if (param?.type === 'file_pdf') return `${count} 个 PDF 文件`
    return `${count} 个文件`
  }
  if (param?.type === 'file_zip') return '点击批量选择 ZIP 压缩包…'
  if (param?.type === 'file_pdf') return '点击批量选择 PDF 文件…'
  return '点击批量选择文件…'
}

function orderVisibleParams(params) {
  const list = [...(params || [])]
  if (props.adapterId !== 'shopee-webchat-bulk-reply') return list

  const order = {
    mode: 1,
    run_mode: 2,
    start_row: 3,
    end_row: 4,
    batch_size: 5,
    input_file: 6,
  }

  return list.sort((a, b) => {
    const ao = order[a.id] ?? 999
    const bo = order[b.id] ?? 999
    if (ao !== bo) return ao - bo
    return String(a.label || '').localeCompare(String(b.label || ''), 'zh-CN')
  })
}

function isRangeParamType(type) {
  return ['date_range'].includes(String(type || ''))
}

function isSingleTemporalParamType(type) {
  return ['date', 'week', 'month', 'week_range', 'month_range'].includes(String(type || ''))
}

function normalizeRuleValues(value) {
  if (Array.isArray(value)) return value
  if (value === undefined || value === null) return []
  return [value]
}

function matchesVisibleWhen(rule) {
  if (!rule || typeof rule !== 'object') return true
  const field = String(rule.field || rule.param_id || rule.id || '').trim()
  if (!field) return true

  const currentValue = values.value[field]
  if (Object.prototype.hasOwnProperty.call(rule, 'equals')) {
    return currentValue === rule.equals
  }
  if (Object.prototype.hasOwnProperty.call(rule, 'not_equals')) {
    return currentValue !== rule.not_equals
  }

  const oneOf = normalizeRuleValues(rule.in ?? rule.one_of)
  if (oneOf.length) return oneOf.includes(currentValue)

  const notIn = normalizeRuleValues(rule.not_in)
  if (notIn.length) return !notIn.includes(currentValue)

  return true
}

function isParamVisibleByRule(param) {
  const visibleWhen = param?.visible_when
  if (!visibleWhen) return true
  const rules = Array.isArray(visibleWhen) ? visibleWhen : [visibleWhen]
  return rules.every(matchesVisibleWhen)
}

function isParamVisibleInForm(param) {
  if (param?.hidden) return false
  if (isTmallAiImageChainTask.value && param?.id === 'execute_mode') return false
  if (autoPrecheckFlow.value && param?.id === 'execute_mode') return false
  return isParamVisibleByRule(param)
}

function forceReset() {
  stopAiChainApprovalBatchPolling()
  runAbortToken += 1
  isRunning.value = false
  currentRunId = null
  runStage.value = ''
  logs.value.push('[重置] 已强制重置运行状态')
}

watch(taskParams, (params) => {
  if (!props.task) return
  reconcileValuesWithParams(params || [])
  syncTmallAiImageParamDefaults()
}, { deep: true })

watch(() => `${props.adapterId || ''}::${props.task?.task_id || ''}::${values.value.mode || ''}`, () => {
  if (!props.task || !hasParamProbeScript.value) return
  void refreshDynamicParamPatches()
})

watch(() => props.task?.task_id, () => {
  closeMultiSelect()
})

async function refreshDynamicParamPatches() {
  const task = props.task
  if (!task || !hasParamProbeScript.value) {
    dynamicParamPatches.value = {}
    dynamicParamProbeLoading.value = false
    dynamicParamProbeError.value = ''
    return
  }

  const requestToken = ++dynamicParamProbeToken
  dynamicParamProbeLoading.value = true
  dynamicParamProbeError.value = ''

  try {
    const probeParams = buildRunParams()
    const mode = String(probeParams.mode || '').trim().toLowerCase() || 'current'
    if (mode === 'new') {
      dynamicParamProbeLoading.value = false
      dynamicParamProbeError.value = ''
      return
    }
    const currentTabId = await resolveCurrentTabId(probeParams)
    if (mode === 'current' && !currentTabId) {
      dynamicParamPatches.value = {}
      dynamicParamProbeError.value = ''
      return
    }
    const res = await window.cs.probeTaskParams(props.adapterId, task.task_id, probeParams, {
      current_tab_id: currentTabId,
    })
    if (requestToken !== dynamicParamProbeToken) return
    if (!res?.ok) throw new Error(extractProbeErrorMessage(res) || '页面筛选项探测失败')
    dynamicParamPatches.value = Object.fromEntries((res.patches || [])
      .filter(item => item && item.id)
      .map(item => [item.id, item]))
  } catch (error) {
    if (requestToken !== dynamicParamProbeToken) return
    dynamicParamPatches.value = {}
    dynamicParamProbeError.value = formatProbeErrorMessage(error)
  } finally {
    if (requestToken === dynamicParamProbeToken) {
      dynamicParamProbeLoading.value = false
    }
  }
}

function buildRunParams(overrides = {}) {
  const params = {}
  for (const p of taskParams.value) {
    if (!isParamVisibleInForm(p) && !shouldIncludeHiddenDefaultParam(p)) continue

    if (isBooleanCheckboxParam(p)) {
      params[p.id] = Boolean(values.value[p.id])
      continue
    }

    if (isSingleTemporalParamType(p.type)) {
      params[p.id] = values.value[p.id] || ''
      continue
    }

    if (isRangeParamType(p.type)) {
      params[p.id] = {
        start: values.value[p.id + '_start'] || '',
        end: values.value[p.id + '_end'] || '',
      }
      continue
    }

    if (isModelChainParam(p)) {
      for (const field of [modelChainDefaultModel(p), ...modelChainFallbackModels(p)]) {
        if (field.id) params[field.id] = values.value[field.id] || ''
      }
      continue
    }

    if (p.type === 'select') {
      const v = values.value[p.id]
      params[p.id] = v
      if (v === '自定义') {
        const linkedRangeId = getLinkedDateRangeIdForSelect(p.id)
        const startKey = linkedRangeId ? linkedRangeId + '_start' : '_custom_start_' + p.id
        const endKey = linkedRangeId ? linkedRangeId + '_end' : '_custom_end_' + p.id
        params['custom_start'] = values.value[startKey] || ''
        params['custom_end'] = values.value[endKey] || ''
        params['custom_range'] = {
          start: params['custom_start'],
          end: params['custom_end'],
        }
      }
      continue
    }

    if (p.type === 'file_excel') {
      params[p.id] = {
        path: values.value[p.id + '_path'],
      }
      continue
    }

    if (p.type === 'file_images') {
      const maxCount = imageParamLimit(p)
      params[p.id] = {
        paths: normalizeImagePaths(values.value[p.id + '_paths'], maxCount),
      }
      continue
    }

    if (isLineListParam(p)) {
      params[p.id] = lineListParamValue(p.id)
      continue
    }

    if (isMultiFileParamType(p.type)) {
      params[p.id] = {
        paths: normalizeFilePaths(values.value[p.id + '_paths']),
      }
      continue
    }

    if (p.type === 'directory' && p.include_file_listing) {
      const root = values.value[p.id] || ''
      params[p.id] = root
      params[p.id + '_files'] = {
        root,
        paths: normalizeDirectoryFileListing(values.value[p.id + '_files']),
      }
      continue
    }

    params[p.id] = values.value[p.id]
  }
  if (isTmallAiImageChainTask.value) {
    const model = tmallAiImageModel(values.value)
    const ratio = tmallAiImageRatioValue(values.value)
    params.model_id = model.id
    params.model = model.key
    params.one_xm_key_tier = tmallAiImageRunKeyTier(model)
    params.ratio = ratio
    params.image_size = sizeForRatio(ratio, String(values.value.image_size || '').trim(), tmallAiImageSizeTierForModel(model))
  }
  if (isTmallAiImageChainTask.value && params.prompt_source === 'cloud_prompt_library') {
    params.cloud_prompt_library_name = String(values.value.cloud_prompt_library_name || '').trim()
    params.cloud_prompt_library_source = String(values.value.cloud_prompt_library_source || '').trim()
    params.cloud_prompt_templates_json = String(values.value.cloud_prompt_templates_json || '').trim()
  }
  return JSON.parse(JSON.stringify({ ...params, ...overrides }))
}

function preservedTechnicalInstanceParams() {
  return Object.fromEntries(Object.entries(props.initialParams || {})
    .filter(([key]) => String(key || '').startsWith('__')))
}

function scheduleInstanceDraftParamSave() {
  if (!isInstanceMode.value || !props.task || applyingInitialTaskValues || isRunning.value) return
  if (instanceDraftSaveTimer) clearTimeout(instanceDraftSaveTimer)
  instanceDraftSaveTargetUid = effectiveInstanceUid.value
  instanceDraftSaveParams = buildRunParams(preservedTechnicalInstanceParams())
  instanceDraftSaveTimer = setTimeout(() => {
    const targetUid = instanceDraftSaveTargetUid
    const params = instanceDraftSaveParams
    instanceDraftSaveTimer = null
    instanceDraftSaveTargetUid = ''
    instanceDraftSaveParams = null
    void saveInstanceDraftParamsNow(targetUid, params)
  }, 300)
}

async function saveInstanceDraftParamsNow(targetUid = effectiveInstanceUid.value, paramsSnapshot = null) {
  if (!targetUid || !isInstanceMode.value || !props.task || isRunning.value) return
  try {
    await window.cs.updateTaskInstance(targetUid, {
      params: paramsSnapshot || buildRunParams(preservedTechnicalInstanceParams()),
    })
  } catch (error) {
    console.warn('保存任务草稿参数失败', error)
  }
}

async function ensureTaskInstanceForRun(params) {
  if (effectiveInstanceUid.value) return effectiveInstanceUid.value
  const taskName = String(props.task?.task_name || props.task?.name || props.task?.task_id || '脚本任务').trim()
  const created = await window.cs.createTaskInstance({
    adapter_id: props.adapterId,
    task_id: props.task?.task_id,
    title: `${taskName} · ${new Date().toLocaleString('zh-CN', { hour12: false })}`,
    params,
  })
  const uid = String(created?.instance_uid || '').trim()
  if (!uid) throw new Error('任务中心实例创建失败')
  ownedInstanceUid.value = uid
  emit('instance-updated')
  return uid
}

async function resolveCurrentTabId(params) {
  let currentTabId = ''
  if (String(params.mode || '').trim().toLowerCase() === 'current') {
    try {
      const tab = await window.cs.getCurrentChromeTab?.()
      if (tab?.id) currentTabId = String(tab.id)
    } catch {}
  }
  return currentTabId
}

function resetRunUi() {
  lastResult.value = null
  outputFiles.value = []
  approvalBoardUrl.value = ''
  localApprovalBoardUrl.value = ''
  approvalBatch.value = null
  stopAiChainApprovalBatchPolling()
  aiChainTerminalInstanceUpdateEmitted = false
  approvalDrawerOpen.value = false
  balaMaterialBoardUrl.value = ''
  balaMaterialDrawerOpen.value = false
  balaReviewBoardUrl.value = ''
  balaReviewDrawerOpen.value = false
  localLiveSnapshot.value = {}
  labelTileRateSamples.value = []
  if (isTmallAiImageChainTask.value) aiChainActiveStep.value = 'config'
  syncingOdps.value = false
  operatorAlertKeys.clear()
}

function applyLocalLiveStatus(status) {
  if (!status?.status) return
  localLiveSnapshot.value = {
    ...(localLiveSnapshot.value || props.task?.live || {}),
    ...status,
  }
  if (isLabelTileDownload.value) {
    labelTileRateSamples.value = sampleLabelTileProgress(labelTileRateSamples.value, localLiveSnapshot.value, performance.now())
  }
}

async function pauseCurrentTask() {
  if (!isRunning.value || liveStatus.value !== 'running') return
  try {
    await window.cs.pauseTask(props.adapterId, props.task.task_id, effectiveInstanceUid.value)
    logs.value.push(`[${now()}] 已发送暂停指令`)
    applyLocalLiveStatus({ status: 'pausing', run_id: currentRunId })
    emit('status-change', { status: 'pausing', run_id: currentRunId })
    scrollToBottom()
  } catch (e) {
    logs.value.push(`[错误] ${e?.message || String(e)}`)
  }
}

async function resumeCurrentTask() {
  if (!isRunning.value || !['paused', 'pausing'].includes(liveStatus.value)) return
  try {
    await window.cs.resumeTask(props.adapterId, props.task.task_id, effectiveInstanceUid.value)
    logs.value.push(`[${now()}] 已发送继续指令`)
    applyLocalLiveStatus({ status: 'running', run_id: currentRunId })
    emit('status-change', { status: 'running', run_id: currentRunId })
    scrollToBottom()
  } catch (e) {
    logs.value.push(`[错误] ${e?.message || String(e)}`)
  }
}

async function stopCurrentTask() {
  if (!isRunning.value || liveStatus.value === 'stopping') return
  try {
    await window.cs.stopTask(props.adapterId, props.task.task_id, effectiveInstanceUid.value)
    logs.value.push(`[${now()}] 已发送停止指令`)
    applyLocalLiveStatus({ status: 'stopping', run_id: currentRunId })
    emit('status-change', { status: 'stopping', run_id: currentRunId })
    scrollToBottom()
  } catch (e) {
    logs.value.push(`[错误] ${e?.message || String(e)}`)
  }
}

async function startTaskRun(params, pendingMessage, precheck = null) {
  const token = runAbortToken
  const currentTabId = precheck ? precheck.currentTabId : await resolveCurrentTabId(params)
  const runInstanceUid = precheck?.instanceUid || await ensureTaskInstanceForRun(params)
  if (token !== runAbortToken) return { status: 'cancelled' }
  await window.cs.updateTaskInstance(runInstanceUid, { params })
  if (token !== runAbortToken) return { status: 'cancelled' }
  precheck?.assertUnchanged?.()
  const r = await window.cs.runTaskInstance(runInstanceUid, {
    params,
    current_tab_id: currentTabId,
    ...(precheck ? { precheck_stage: precheck.stage, precheck_run_id: precheck.runId } : {}),
  })
  if (!r.ok) throw new Error(r.message || JSON.stringify(r))
  if (token !== runAbortToken) return { status: 'cancelled' }
  if (precheck && !r.run_id) throw new Error('未收到本次运行编号，请重新预检')
  const queuedRequestId = String(r.queued_request_id || '').trim()
  if ((r.queued || r.status === 'queued') && !queuedRequestId) throw new Error('未收到本次排队编号，请核对任务状态')
  currentRunId = r.run_id ?? null
  logs.value.push(`[${now()}] ${pendingMessage}`)
  const initialLive = {
    status: queuedRequestId ? 'queued' : 'running',
    run_id: currentRunId,
    queued_request_id: queuedRequestId,
  }
  applyLocalLiveStatus(initialLive)
  emit('status-change', initialLive)
  if (queuedRequestId || currentRunId) {
    return waitForRunResult(token, { runId: currentRunId, instanceUid: runInstanceUid, queuedRequestId })
  }
  await new Promise(res => setTimeout(res, 600))
  const initStatus = await window.cs.getTaskStatus(props.adapterId, props.task.task_id, runInstanceUid)
  if (token !== runAbortToken) return { status: 'cancelled' }
  currentRunId = initStatus?.live?.run_id ?? initStatus?.last_run?.id ?? null
  return waitForRunResult(token)
}

async function waitForRunResult(token, expected = null) {
  while (token === runAbortToken) {
    await new Promise(resolve => setTimeout(resolve, 800))
    if (token !== runAbortToken) break
    try {
      const result = await pollStatusOnce(token, expected)
      if (result) return result
    } catch (error) {
      console.warn('读取任务进度失败，将重试', error)
    }
  }
  return { status: 'cancelled' }
}

async function pollStatusOnce(token, expected = null) {
  const instanceUid = expected?.instanceUid ?? effectiveInstanceUid.value
  const queuedRequestId = expected?.queuedRequestId || ''
  const r = await window.cs.getTaskStatus(props.adapterId, props.task.task_id, instanceUid, queuedRequestId)
  const last = queuedRequestId && r.last_run?.queued_request_id !== queuedRequestId ? null : r.last_run
  let live = r.live
  if (queuedRequestId) {
    if (live?.queued_request_id !== queuedRequestId || (last?.id && live.run_id !== last.id)) live = null
    if (!live && !last) return null
  } else if (expected && live?.run_id !== expected.runId) {
    live = null
  }
  const logR = queuedRequestId && !live ? {} : await window.cs.getTaskLogs(props.adapterId, props.task.task_id, instanceUid)
  if (token !== runAbortToken) return null
  if (queuedRequestId) currentRunId = live?.run_id ?? last?.id ?? null

  if (logR.logs) logs.value = logR.logs
  const latestLogText = Array.isArray(logR.logs) ? logR.logs.slice(-30).join('\n') : ''
  if (/等待.*登录|登录.*等待|请.*登录|未登录/.test(latestLogText)) {
    showOperatorAttention(
      'waiting_login',
      '任务正在等待登录',
      '请在浏览器中完成登录，抓虾会在登录成功后继续执行。',
      `${props.task?.task_name || props.task?.task_id || '当前任务'}需要人工完成账号登录。`,
    )
  }
  if (live) {
    applyLocalLiveStatus(live)
    emit('status-change', live)
  }
  scrollToBottom()

  // live 有值且是当前任务正在跑 → 继续等
  if (live && isTaskActiveStatus(live.status)) return null

  // live 为 null 时：检查 last_run 是否是我们触发的这次（匹配 run_id）
  if (!live) {
    // 还没有 run_id（任务刚提交还没写入）→ 继续等
    const runId = expected?.runId ?? currentRunId
    if (!runId) return null
    // last_run 不是当前任务 → 继续等
    if (!last || last.id !== runId) return null
    const syntheticLive = { status: last.status, records: last.records_count, error: last.error, run_id: last.id, instance_uid: instanceUid, queued_request_id: queuedRequestId }
    if (isTaskActiveStatus(last.status)) {
      if (queuedRequestId) applyLocalLiveStatus(syntheticLive)
      return null
    }
    applyLocalLiveStatus(syntheticLive)
    return syntheticLive
  }

  // live 有值且不是 running（done/error）且匹配当前 run_id
  if (currentRunId && live.run_id && live.run_id !== currentRunId) return null
  return live
}

function scrollToBottom() {
  // The reusable output drawer owns log auto-scroll.
}

async function refreshOutputFiles() {
  if (isInstanceMode.value) {
    const detail = props.instanceUid
      ? await window.cs.getTaskInstance(props.instanceUid)
      : await window.cs.getTaskInstance(effectiveInstanceUid.value)
    const artifactFiles = (detail?.artifacts || [])
      .map(artifact => artifact?.path)
      .filter(Boolean)
    const summaryFiles = Array.isArray(detail?.summary?.output_files)
      ? detail.summary.output_files.map(file => String(file || '').trim()).filter(Boolean)
      : []
    const allFiles = Array.from(new Set([...artifactFiles, ...summaryFiles]))
    const boardUrl = String(detail?.summary?.approval_board_url || '').trim()
    if (boardUrl) allFiles.push(boardUrl)
    outputFiles.value = visibleOutputFiles(allFiles)
    approvalBoardUrl.value = findApprovalBoardUrl(allFiles, detail?.summary || null)
    localApprovalBoardUrl.value = findLocalApprovalBoardUrl(allFiles, detail?.summary || null)
    if (!localApprovalBoardUrl.value && isLocalTmallApprovalBoardUrl(approvalBoardUrl.value)) localApprovalBoardUrl.value = approvalBoardUrl.value
    if (!approvalBoardUrl.value && !localApprovalBoardUrl.value) approvalBatch.value = null
    const preferCreateStep = shouldPreferCreateStepForInstance(detail)
    const currentStep = normalizeAiChainStep(detail?.current_step)
    if (preferCreateStep && currentStep) aiChainActiveStep.value = currentStep
    if (localApprovalBoardUrl.value) await refreshAiChainApprovalBatch({ preferCreateStep })
    return allFiles
  }

  const dataR = await window.cs.getData(props.adapterId, props.task.task_id)
  if (!dataR.runs?.[0]?.output_files) return []
  try {
    const files = typeof dataR.runs[0].output_files === 'string'
      ? JSON.parse(dataR.runs[0].output_files)
      : dataR.runs[0].output_files
    const allFiles = Array.isArray(files) ? files : []
    outputFiles.value = visibleOutputFiles(allFiles)
    approvalBoardUrl.value = findApprovalBoardUrl(allFiles)
    localApprovalBoardUrl.value = findLocalApprovalBoardUrl(allFiles)
    if (!localApprovalBoardUrl.value && isLocalTmallApprovalBoardUrl(approvalBoardUrl.value)) localApprovalBoardUrl.value = approvalBoardUrl.value
    if (!approvalBoardUrl.value && !localApprovalBoardUrl.value) approvalBatch.value = null
    if (localApprovalBoardUrl.value) await refreshAiChainApprovalBatch({ preferCreateStep: false })
    return allFiles
  } catch {
    return []
  }
}

function isBalaMaterialPrepareTask() {
  return props.adapterId === 'bala-ai-video-assistant'
    && props.task?.task_id === 'semir_video_material_prepare'
}

function isBalaAiGenerationTask() {
  return props.adapterId === 'bala-ai-video-assistant'
    && props.task?.task_id === 'bala_ai_face_background_generate'
}

async function readBalaMaterialRowsFromOutputFiles(files = []) {
  const rows = []
  for (const file of (files || []).filter(isExcelFile).slice(0, 3)) {
    try {
      const payload = await window.cs.readExcel(file)
      if (Array.isArray(payload?.rows)) rows.push(...payload.rows)
    } catch (error) {
      logs.value.push(`[${now()}] 读取素材结果表失败：${error?.message || String(error)}`)
    }
  }
  return collectDownloadedMaterialRows({ rows })
}

async function maybeOpenBalaMaterialSelection(files = []) {
  if (!isBalaMaterialPrepareTask()) return
  if (typeof window.cs?.createBalaMaterialBatch !== 'function') return
  try {
    const rows = await readBalaMaterialRowsFromOutputFiles(files)
    if (!rows.length) return
    const materialBatch = await window.cs.createBalaMaterialBatch(rows, {
      adapter_id: props.adapterId,
      task_id: props.task?.task_id,
    })
    const boardUrl = String(materialBatch?.board_url || '').trim()
    if (!boardUrl) return
    balaMaterialBoardUrl.value = boardUrl
    balaMaterialDrawerOpen.value = true
    logs.value.push(`[${now()}] 已生成巴拉 AI 视频素材选择批次：${rows.length} 张候选图`)
    scrollToBottom()
  } catch (error) {
    logs.value.push(`[${now()}] 打开巴拉 AI 视频素材选择失败：${error?.message || String(error)}`)
    scrollToBottom()
  }
}

async function findBalaReviewBoardUrlFromExcel(files = []) {
  for (const file of (files || []).filter(isExcelFile).slice(0, 3)) {
    try {
      const payload = await window.cs.readExcel(file)
      const rows = Array.isArray(payload?.rows) ? payload.rows : []
      const row = rows.find(item => String(item?.审批看板 || '').includes('/bala-ai-video-review/'))
      const boardUrl = String(row?.审批看板 || '').trim()
      if (boardUrl) return boardUrl
    } catch (error) {
      logs.value.push(`[${now()}] 读取 AI 审核结果表失败：${error?.message || String(error)}`)
    }
  }
  return ''
}

function findBalaReviewBoardUrl(files = [], result = null) {
  const direct = String(result?.bala_review_board_url || '').trim()
  if (direct) return direct
  return (files || []).map(file => String(file || '').trim()).find(isBalaReviewBoardUrl) || ''
}

async function maybeOpenBalaImageReview(files = [], result = null) {
  if (!isBalaAiGenerationTask()) return
  if (typeof window.cs?.getBalaReviewBatch !== 'function') return
  try {
    const boardUrl = findBalaReviewBoardUrl(files, result) || await findBalaReviewBoardUrlFromExcel(files)
    if (!boardUrl) return
    balaReviewBoardUrl.value = boardUrl
    balaReviewDrawerOpen.value = true
    logs.value.push(`[${now()}] 已打开巴拉 AI 图片审核池`)
    scrollToBottom()
  } catch (error) {
    logs.value.push(`[${now()}] 打开巴拉 AI 图片审核失败：${error?.message || String(error)}`)
    scrollToBottom()
  }
}

async function finishRun(result, options = {}) {
  const keepRunning = !!options.keepRunning
  if (!keepRunning) {
    isRunning.value = false
    currentRunId = null
    runStage.value = ''
  } else {
    currentRunId = null
  }
  applyLocalLiveStatus(result)
  emit('status-change', result)

  if (result.status === 'done') {
    const files = await refreshOutputFiles()
    approvalBoardUrl.value = findApprovalBoardUrl(files, result)
    localApprovalBoardUrl.value = findLocalApprovalBoardUrl(files, result)
    if (isInstanceMode.value) emit('instance-updated')
    if (options.message) {
      lastResult.value = { ok: !!options.ok, msg: options.message }
    } else {
      lastResult.value = { ok: true, msg: `✓ 完成，共 ${result.records ?? result.records_count ?? 0} 条记录` }
    }
    await maybeOpenBalaMaterialSelection(files)
    await maybeOpenBalaImageReview(files, result)
  } else if (result.status === 'stopped') {
    await refreshOutputFiles()
    if (isInstanceMode.value) emit('instance-updated')
    lastResult.value = {
      ok: false,
      msg: options.message || stoppedTaskResultMessage(result),
    }
  } else if (result.status === 'error') {
    if (isInstanceMode.value) emit('instance-updated')
    lastResult.value = { ok: false, msg: options.message || `✗ 失败: ${result.error || '未知错误'}` }
  }
}

async function finishRunAndSyncOdps(result) {
  if (result.status !== 'done') {
    await finishRun(result)
    return
  }
  await finishRun(result, { keepRunning: true })
  if (!odpsSyncFiles.value.length) {
    lastResult.value = { ok: false, msg: '任务完成，但没有找到可同步 DataWorks 的 Excel 输出' }
    isRunning.value = false
    runStage.value = ''
    return
  }
  runStage.value = 'sync'
  logs.value.push(`[${now()}] 开始同步 DataWorks…`)
  scrollToBottom()
  try {
    await syncOdpsFiles(odpsSyncFiles.value.map(file => file.path))
  } finally {
    isRunning.value = false
    runStage.value = ''
  }
}

async function inspectPlanOutput(result) {
  const { run_id: runId, instance_uid: instanceUid } = result
  const detail = runId && instanceUid && await window.cs.getTaskInstance(instanceUid)
  const matches = (detail?.artifacts || []).filter(artifact =>
    artifact?.meta?.run_id === runId && String(artifact.path || '').toLowerCase().endsWith('.xlsx')
  )
  if (matches.length !== 1) {
    return { pass: false, summary: '找不到本次运行唯一的预检结果表，请重新预检' }
  }
  const sheet = await window.cs.readExcel(matches[0].path)
  const rows = Array.isArray(sheet?.rows) ? sheet.rows : []
  if (!rows.length) {
    return { pass: false, summary: '预检结果为空' }
  }
  return summarizePrecheckRows(rows)
}

async function runValidationOnly() {
  if (isRunning.value) return
  const token = runAbortToken
  isRunning.value = true
  resetRunUi()
  runStage.value = 'plan'
  try {
    const params = await prepareRunParams({ execute_mode: 'plan' })
    const currentTabId = await resolveCurrentTabId(params)
    if (token !== runAbortToken) return
    const result = await startTaskRun(params, '预检已启动…', {
      stage: 'plan',
      currentTabId,
    })
    if (result.status === 'cancelled') return
    const gate = result.status === 'done' ? await inspectPlanOutput(result) : null
    if (token !== runAbortToken) return
    if (result.status === 'done') {
      await finishRun(result, {
        ok: gate?.pass !== false,
        message: gate?.summary
          ? `${gate?.pass === false ? '✗' : '✓'} 预检${gate?.pass === false ? '未通过' : '完成'}：${gate.summary}`
          : `✓ 预检完成，共 ${result.records ?? result.records_count ?? 0} 条记录`,
      })
      return
    }
    await finishRun(result)
  } catch (e) {
    if (token !== runAbortToken) return
    isRunning.value = false
    runStage.value = ''
    currentRunId = null
    lastResult.value = { ok: false, msg: `✗ 失败: ${e?.message || String(e)}` }
    logs.value.push(`[错误] ${e?.message || String(e)}`)
  }
}

async function runTask(options = {}) {
  if (isRunning.value) return
  const finish = options.syncOdpsAfterDone ? finishRunAndSyncOdps : finishRun
  if (!autoPrecheckFlow.value) {
    isRunning.value = true
    resetRunUi()
    runStage.value = 'live'
    try {
      const result = await startTaskRun(await prepareRunParams(), '任务已启动，等待执行…')
      if (result.status === 'cancelled') return
      await finish(result)
    } catch (e) {
      isRunning.value = false
      runStage.value = ''
      currentRunId = null
      lastResult.value = { ok: false, msg: `✗ 失败: ${e?.message || String(e)}` }
      logs.value.push(`[错误] ${e?.message || String(e)}`)
    }
    return
  }

  isRunning.value = true
  resetRunUi()
  const token = runAbortToken
  let stopWatchingInputs
  try {
    runStage.value = 'plan'
    const initialParams = buildRunParams({ execute_mode: 'plan' })
    const generatedListings = new Set(taskParams.value
      .filter(param => param.type === 'directory' && param.include_file_listing)
      .map(param => param.id + '_files'))
    const editableInputKey = params => JSON.stringify(Object.fromEntries(
      Object.entries(params).filter(([key]) => !generatedListings.has(key))
    ))
    const [params, currentTabId] = await Promise.all([
      prepareRunParams({ execute_mode: 'plan' }),
      resolveCurrentTabId(initialParams),
    ])
    if (token !== runAbortToken) return
    if (editableInputKey(params) !== editableInputKey(initialParams)) {
      throw new Error('预检期间任务输入已变化，请重新预检')
    }
    const liveMode = (executeModeParam.value?.options || []).find(opt => ['live', 'live_publish'].includes(opt?.value))?.value
    const serializedSnapshot = JSON.stringify(params)
    let inputsChanged = false
    const initialInstanceUid = String(props.instanceUid || '')
    stopWatchingInputs = watch(
      () => [String(props.instanceUid || ''), JSON.stringify(buildRunParams({ execute_mode: 'plan' }))],
      ([instanceUid, serializedParams]) => {
        if (serializedParams !== serializedSnapshot || (initialInstanceUid && instanceUid !== initialInstanceUid)) {
          inputsChanged = true
        }
      },
      { flush: 'sync' },
    )
    const assertUnchanged = () => {
      if (inputsChanged || token !== runAbortToken) throw new Error('预检期间任务输入已变化，请重新预检')
    }
    const planResult = await startTaskRun(params, '预检已启动…', { stage: 'plan', currentTabId, assertUnchanged })
    if (planResult.status === 'cancelled') return
    if (planResult.status !== 'done') {
      await finish(planResult)
      return
    }
    const gate = await inspectPlanOutput(planResult)
    if (token !== runAbortToken) return
    logs.value.push(`[${now()}] 预检结果：${gate.summary}`)
    scrollToBottom()
    if (!gate.pass) {
      await finishRun(planResult, {
        ok: false,
        message: `✗ 预检未通过：${gate.summary}`,
      })
      return
    }

    assertUnchanged()
    runStage.value = 'live'
    const liveResult = await startTaskRun({ ...params, execute_mode: liveMode }, '预检通过，开始正式执行…', {
      stage: 'live',
      currentTabId,
      instanceUid: planResult.instance_uid,
      runId: planResult.run_id,
      assertUnchanged,
    })
    if (liveResult.status === 'cancelled') return
    await finish(liveResult)
  } catch (e) {
    if (token !== runAbortToken) return
    isRunning.value = false
    runStage.value = ''
    currentRunId = null
    lastResult.value = { ok: false, msg: `✗ 失败: ${e?.message || String(e)}` }
    logs.value.push(`[错误] ${e?.message || String(e)}`)
  } finally {
    stopWatchingInputs?.()
  }
}

async function runTaskAndSyncOdps() {
  if (!isTaskOdpsSyncable.value) return
  await runTask({ syncOdpsAfterDone: true })
}

async function clearLogs() {
  logs.value = []
  try {
    await window.cs.clearTaskLogs(props.adapterId, props.task.task_id, effectiveInstanceUid.value)
  } catch {}
}

function logClass(line) {
  if (line.includes('ERROR') || line.includes('错误') || line.includes('失败')) return 'err'
  if (line.includes('[ok]') || line.includes('完成') || line.includes('Done')) return 'ok'
  if (line.includes('[warn]') || line.includes('警告')) return 'warn'
  return ''
}

function now() {
  return new Date().toLocaleTimeString('zh-CN', { hour12: false })
}

function fileName(path) {
  if (isHttpUrl(path)) {
    try {
      const parsed = new URL(String(path || ''))
      if (isApprovalBoardUrl(path)) return '审批看板'
      return parsed.hostname
    } catch {}
  }
  return String(path || '').split('/').pop().split('\\').pop()
}

function openFile(path) {
  if (isApprovalBoardUrl(path)) {
    const target = String(path || '').trim()
    approvalBoardUrl.value = target
    if (isLocalTmallApprovalBoardUrl(target)) localApprovalBoardUrl.value = target
    if (isTmallAiImageChainTask.value && isLocalTmallApprovalBoardUrl(target)) {
      aiChainActiveStep.value = 'approval'
    } else if (isLocalTmallApprovalBoardUrl(path)) {
      openApprovalDrawer()
    } else {
      window.cs.openFile(isTmallAiImageChainTask.value ? target : buildEmbeddedCloudApprovalUrl(target, cloudApprovalBaseUrl.value))
    }
    return
  }
  window.cs.openFile(path)
}

function openTmallDetailUrl(url) {
  const target = String(url || '').trim()
  if (!target) return
  window.cs.openFile(target)
}

function openApprovalDrawer() {
  if (!approvalBoardUrl.value) return
  if (isTmallAiImageChainTask.value) return
  approvalDrawerOpen.value = true
}

function handleApprovalBatchUpdated(payload) {
  approvalBatch.value = payload || null
  const status = String(payload?.status || '').trim()
  const executionMode = String(payload?.execution_mode || payload?.run_params?.execute_mode || '').trim()
  const testTaskStatus = String(payload?.test_task_status || '').trim()
  if (status === 'pending_generation_confirmation') {
    showOperatorAttention(
      'pending_generation_confirmation',
      '请确认提交生图任务',
      '素材与 Prompt 已准备完成，请回到抓虾确认后再开始批量生图。',
      '确认前不会调用生图服务；关闭提醒不会停止任务。',
    )
  } else if (status === 'pending_approval' && executionMode !== 'direct_create') {
    showOperatorAttention(
      'pending_approval',
      'AI 生图完成，等待审核',
      '本批图片已经生成完成，请回到抓虾确认或舍弃图片。',
      '审核完成后才能继续创建天猫测图任务。',
    )
  }
  if (
    isTmallAiImageChainTask.value
    && executionMode === 'direct_create'
    && (aiChainCreateStartedStatuses.has(status) || testTaskStatus === 'creating')
  ) {
    aiChainActiveStep.value = 'create'
    startAiChainApprovalBatchPolling()
    return
  }
  if (isTmallAiImageChainTask.value && aiChainActiveStep.value === 'confirm' && status && status !== aiChainGenerationConfirmationStatus) {
    aiChainActiveStep.value = 'approval'
  }
  if (isTmallAiImageChainTask.value && status === aiChainGenerationConfirmationStatus && aiChainActiveStep.value === 'config') {
    aiChainActiveStep.value = 'confirm'
  }
}

function handleApprovalGenerationStarted(payload) {
  handleApprovalBatchUpdated(payload)
  if (isTmallAiImageChainTask.value) {
    aiChainActiveStep.value = 'approval'
  }
}

function handleApprovalSubmitStarted(payload) {
  handleApprovalBatchUpdated(payload)
  aiChainActiveStep.value = 'create'
  startAiChainApprovalBatchPolling()
}

function handleApprovalCommitted(payload) {
  handleApprovalBatchUpdated(payload)
  stopAiChainApprovalBatchPolling()
  if (isInstanceMode.value) emit('instance-updated')
}

function handleBalaStartAiStage(request) {
  emit('open-task', request)
}

function handleBalaStartVideoStage(request) {
  emit('open-task', request)
}

function shouldPreferCreateStepForInstance(detail) {
  if (!isTmallAiImageChainTask.value) return false
  if (normalizeAiChainStep(detail?.current_step) === 'create') return true
  const status = String(detail?.status || '').trim()
  return ['completed', 'partial_failed'].includes(status)
}

function parseLocalTmallApprovalBoardUrl(url) {
  try {
    if (!isLocalTmallApprovalBoardUrl(url)) return null
    const parsed = new URL(String(url || ''))
    const parts = parsed.pathname.split('/').filter(Boolean)
    const batchId = parts[parts.length - 1] || ''
    const token = parsed.searchParams.get('token') || ''
    if (!batchId || !token) return null
    return { batchId, token }
  } catch {
    return null
  }
}

async function refreshAiChainApprovalBatch(options = {}) {
  if (!isTmallAiImageChainTask.value) return null
  const ref = parseLocalTmallApprovalBoardUrl(localApprovalBoardUrl.value || approvalBoardUrl.value)
  if (!ref || typeof window.cs?.getTmallApprovalBatch !== 'function') return null
  try {
    const payload = await window.cs.getTmallApprovalBatch(ref.batchId, ref.token)
    if (payload?.detail || payload?.error) throw new Error(payload.detail || payload.error)
    handleApprovalBatchUpdated(payload)
    const status = String(payload?.status || '').trim()
    const hasCreateRows = (payload?.submit_result_rows || []).some(row => row?.阶段 === '天猫上传/创建测图任务')
    if ((options.preferCreateStep !== false && (aiChainCreateTerminalStatuses.has(status) || hasCreateRows)) || aiChainActiveStep.value === 'create') {
      aiChainActiveStep.value = 'create'
    }
    if (aiChainCreateTerminalStatuses.has(status)) {
      stopAiChainApprovalBatchPolling()
      if (options.emitInstanceUpdatedOnTerminal && isInstanceMode.value && !aiChainTerminalInstanceUpdateEmitted) {
        aiChainTerminalInstanceUpdateEmitted = true
        emit('instance-updated')
      }
    }
    return payload
  } catch (error) {
    console.warn('刷新 AI 测图审批批次失败', error)
    return null
  }
}

function startAiChainApprovalBatchPolling() {
  if (!isTmallAiImageChainTask.value || aiChainBatchPollTimer) return
  const ref = parseLocalTmallApprovalBoardUrl(localApprovalBoardUrl.value || approvalBoardUrl.value)
  if (!ref) return
  aiChainTerminalInstanceUpdateEmitted = false
  void refreshAiChainApprovalBatch({ emitInstanceUpdatedOnTerminal: true })
  aiChainBatchPollTimer = window.setInterval(async () => {
    const status = aiChainCreateStatus.value
    if (aiChainActiveStep.value !== 'create' || aiChainCreateTerminalStatuses.has(status)) {
      stopAiChainApprovalBatchPolling()
      return
    }
    await refreshAiChainApprovalBatch({ emitInstanceUpdatedOnTerminal: true })
  }, 1600)
}

function stopAiChainApprovalBatchPolling() {
  if (!aiChainBatchPollTimer) return
  window.clearInterval(aiChainBatchPollTimer)
  aiChainBatchPollTimer = null
}

function isHttpUrl(path) {
  return /^https?:\/\//i.test(String(path || '').trim())
}

function isLocalTmallApprovalBoardUrl(path) {
  return isHttpUrl(path) && String(path || '').includes('/tmall-ai-image-approval/')
}

function isBalaReviewBoardUrl(path) {
  return isHttpUrl(path) && String(path || '').includes('/bala-ai-video-review/')
}

function isCloudApprovalBoardUrl(path) {
  return isTrustedCloudApprovalBoardUrl(path, cloudApprovalBaseUrl.value)
}

function isApprovalBoardUrl(path) {
  return isLocalTmallApprovalBoardUrl(path) || isCloudApprovalBoardUrl(path)
}

function visibleOutputFiles(files = []) {
  return (files || []).map(file => String(file || '').trim()).filter(file => file && !isApprovalBoardUrl(file) && !isBalaReviewBoardUrl(file))
}

function findApprovalBoardUrl(files = [], result = null) {
  const cloud = String(result?.cloud_board_url || '').trim()
  if (cloud) return cloud
  const direct = String(result?.approval_board_url || '').trim()
  if (direct) return direct
  return (files || []).map(file => String(file || '').trim()).find(isApprovalBoardUrl) || ''
}

function findLocalApprovalBoardUrl(files = [], result = null) {
  const direct = String(result?.local_board_url || '').trim()
  if (direct) return direct
  const approval = String(result?.approval_board_url || '').trim()
  if (isLocalTmallApprovalBoardUrl(approval)) return approval
  return (files || []).map(file => String(file || '').trim()).find(isLocalTmallApprovalBoardUrl) || ''
}

function isExcelFile(path) {
  return /\.(xlsx|xlsm|xls)$/i.test(String(path || ''))
}

async function syncOdpsFiles(paths) {
  const targets = (paths || [])
    .map(path => buildOdpsSyncFile(props.adapterId, props.task?.task_id, path))
    .filter(isOdpsSyncableFile)
  if (!targets.length || syncingOdps.value) return
  syncingOdps.value = true
  try {
    const syncTask = targets[0]
    const result = await window.cs.syncOdpsFiles({
      adapter_id: syncTask.adapter_id,
      task_id: syncTask.task_id,
      paths: targets.map(file => file.path),
    })
    const failedCount = Number(result?.failed_count || 0)
    const syncedCount = Number(result?.synced_count || 0)
    if (!result?.ok && failedCount && !syncedCount) {
      throw new Error(result.failed?.[0]?.error || '同步失败')
    }
    lastResult.value = {
      ok: failedCount === 0,
      msg: failedCount
        ? `同步完成：成功 ${syncedCount} 个，失败 ${failedCount} 个`
        : `同步成功：${syncedCount} 个文件`,
    }
  } catch (e) {
    lastResult.value = { ok: false, msg: `同步失败：${e?.message || String(e)}` }
  } finally {
    syncingOdps.value = false
  }
}

async function syncLatestOdps() {
  if (!latestExcelOutput.value) return
  await syncOdpsFiles([latestExcelOutput.value])
}

function isCustomDateSelected(paramId) {
  const v = values.value[paramId]
  return v === '自定义' || v === 'custom'
}

function selectSupportsCustom(param) {
  return (param?.options || []).some(opt =>
    opt?.value === '自定义' ||
    opt?.value === 'custom' ||
    String(opt?.label || '').includes('自定义')
  )
}

function getLinkedDateRangeIdForSelect(paramId) {
  const params = props.task?.params || []
  const selectParam = params.find(p => p.id === paramId)
  if (!selectSupportsCustom(selectParam)) return null
  const explicit = params.find(p => isRangeParamType(p.type) && p.id === 'custom_range')
  if (explicit) return explicit.id
  const samePrefix = params.find(p => isRangeParamType(p.type) && p.id === paramId.replace(/_range$/, '') + '_range')
  if (samePrefix) return samePrefix.id
  const matchingVisible = params.find(p =>
    isRangeParamType(p.type) &&
    normalizeVisibleWhenRules(p.visible_when).some(rule =>
      String(rule.field || rule.param_id || rule.id || '').trim() === paramId
    )
  )
  if (matchingVisible) return matchingVisible.id
  const dateRanges = params.filter(p => isRangeParamType(p.type))
  return dateRanges.length === 1 ? dateRanges[0].id : null
}

function getControllerSelectForDateRange(paramId) {
  const params = props.task?.params || []
  if (paramId === 'custom_range') {
    return params.find(p => p.type === 'select' && selectSupportsCustom(p)) || null
  }
  const rangeParam = params.find(p => p.id === paramId)
  const visibleRules = normalizeVisibleWhenRules(rangeParam?.visible_when)
  for (const rule of visibleRules) {
    const field = String(rule.field || rule.param_id || rule.id || '').trim()
    const select = params.find(p => p.id === field && p.type === 'select' && selectSupportsCustom(p))
    if (select) return select
  }
  return null
}

function normalizeVisibleWhenRules(visibleWhen) {
  if (!visibleWhen) return []
  return Array.isArray(visibleWhen) ? visibleWhen : [visibleWhen]
}

function shouldShowInlineCustomDate(param) {
  return isCustomDateSelected(param.id) && !getLinkedDateRangeIdForSelect(param.id)
}

function shouldShowDateRangeParam(param) {
  if (!isParamVisibleByRule(param)) return false
  const controller = getControllerSelectForDateRange(param.id)
  if (!controller) return true
  return isCustomDateSelected(controller.id)
}

function shouldIncludeHiddenDefaultParam(param) {
  return !!param?.hidden && Object.prototype.hasOwnProperty.call(param, 'default')
}

function getTemporalInputType(type) {
  if (type === 'week') return 'week'
  if (type === 'month') return 'month'
  if (type === 'week_range') return 'week'
  if (type === 'month_range') return 'month'
  return 'date'
}

function formatTemporalDisplay(value, type) {
  if (!value) {
    if (type === 'week') return '年 / 第几周'
    if (type === 'month') return '年 / 月'
    if (type === 'week_range') return '年 / 第几周'
    if (type === 'month_range') return '年 / 月'
    return '年 / 月 / 日'
  }

  if (type === 'week') {
    const match = String(value).match(/^(\d{4})-W(\d{2})$/i)
    if (match) return `${match[1]} / 第 ${match[2]} 周`
  }

  if (type === 'month') {
    return String(value).replace(/-/g, ' / ')
  }

  if (type === 'week_range') {
    const match = String(value).match(/^(\d{4})-W(\d{2})$/i)
    if (match) return `${match[1]} / 第 ${match[2]} 周`
  }

  if (type === 'month_range') {
    return String(value).replace(/-/g, ' / ')
  }

  return String(value).replace(/-/g, ' / ')
}

function setDateInputRef(key, el) {
  if (el) {
    dateInputRefs.set(key, el)
  } else {
    dateInputRefs.delete(key)
  }
}

function openDatePicker(key) {
  const input = dateInputRefs.get(key)
  if (!input) return
  input.focus({ preventScroll: true })
  if (typeof input.showPicker === 'function') {
    input.showPicker()
    return
  }
  input.click()
}

async function pickExcel(paramId) {
  const path = await window.cs.browseFile({
    title: '选择 Excel 或 CSV 文件',
    excel: true,
  })
  if (!path) return
  values.value[paramId + '_path'] = path
  values.value[paramId + '_rows'] = []
  values.value[paramId + '_headers'] = []
  excelLoading.value[paramId] = true
  try {
    const r = await window.cs.readExcel(path)
    if (r.rows) {
      values.value[paramId + '_rows'] = r.rows
      values.value[paramId + '_headers'] = r.headers
    }
  } catch (e) {
    values.value[paramId + '_path'] = ''
  } finally {
    excelLoading.value[paramId] = false
  }
}

function clearExcel(paramId) {
  values.value[paramId + '_path'] = ''
  values.value[paramId + '_rows'] = []
  values.value[paramId + '_headers'] = []
}

async function pickDirectory(param) {
  const paramId = param?.id
  if (!paramId) return
  const path = await window.cs.browseFile({
    title: param?.label ? `选择${param.label}` : '选择目录',
    directory: true,
  })
  if (!path) return
  values.value[paramId] = path
  if (param.include_file_listing) await refreshDirectoryFileListing(param, path)
}

function clearDirectory(paramId) {
  values.value[paramId] = ''
  values.value[paramId + '_files'] = []
  directoryListingError.value[paramId] = ''
  directoryListingLoading.value[paramId] = false
}

async function refreshDirectoryFileListing(param, rootPath) {
  const paramId = param?.id
  if (!paramId || !rootPath) return []
  directoryListingLoading.value[paramId] = true
  directoryListingError.value[paramId] = ''
  values.value[paramId + '_files'] = []
  try {
    if (typeof window.cs.listDirectoryFiles !== 'function') {
      throw new Error('当前客户端不支持目录文件清单')
    }
    const result = await window.cs.listDirectoryFiles(rootPath, {
      extensions: ['jpg', 'jpeg', 'png', 'webp', 'mp4', 'mov', 'm4v'],
      max_files: 10000,
    })
    const files = normalizeDirectoryFileListing(result)
    values.value[paramId + '_files'] = files
    if (result?.truncated) {
      directoryListingError.value[paramId] = `目录文件较多，已读取前 ${files.length} 个文件`
    }
    return files
  } catch (error) {
    directoryListingError.value[paramId] = `目录扫描失败：${error?.message || String(error)}`
    values.value[paramId + '_files'] = []
    return []
  } finally {
    directoryListingLoading.value[paramId] = false
  }
}

async function ensureDirectoryListingsForRun() {
  for (const param of taskParams.value) {
    if (!isParamVisibleInForm(param)) continue
    if (param.type !== 'directory' || !param.include_file_listing) continue
    const rootPath = values.value[param.id]
    if (!rootPath) continue
    const currentFiles = normalizeDirectoryFileListing(values.value[param.id + '_files'])
    if (currentFiles.length) continue
    const files = await refreshDirectoryFileListing(param, rootPath)
    if (directoryListingError.value[param.id]) {
      logs.value.push(`[${now()}] ${directoryListingError.value[param.id]}`)
      scrollToBottom()
    } else if (files.length) {
      logs.value.push(`[${now()}] 已扫描${param.label || '目录'}：${files.length} 个文件`)
      scrollToBottom()
    }
    if (!files.length && /不支持目录文件清单/.test(directoryListingError.value[param.id] || '')) {
      throw new Error(`${param.label || '素材根目录'}需要目录文件清单能力，请重启开发版后再运行`)
    }
  }
}

async function prepareRunParams(overrides = {}) {
  syncTmallAiImageParamDefaults()
  await ensureDirectoryListingsForRun()
  return buildRunParams(overrides)
}

async function pickImages(param) {
  const paramId = param?.id
  if (!paramId) return
  const paths = await window.cs.browseFile({
    title: '选择图片文件',
    images: true,
    multi: true,
  })
  if (!Array.isArray(paths) || !paths.length) return
  values.value[paramId + '_paths'] = normalizeImagePaths(paths, imageParamLimit(param))
}

function clearImages(paramId) {
  values.value[paramId + '_paths'] = []
}

async function pickFilePaths(param) {
  const paramId = param?.id
  if (!paramId) return
  const paths = await window.cs.browseFile({
    title: param?.label ? `选择${param.label}` : filePickerButtonLabel(param),
    zip: param?.type === 'file_zip',
    pdf: param?.type === 'file_pdf',
    multi: true,
  })
  if (!Array.isArray(paths) || !paths.length) return
  values.value[paramId + '_paths'] = normalizeFilePaths(paths)
}

function clearFilePaths(paramId) {
  values.value[paramId + '_paths'] = []
}

function isShenhuiPdfScreenshotTask() {
  return props.adapterId === 'shenhui-new-arrival'
    && props.task?.task_id === 'pdf_batch_screenshot'
}

function isShenhuiPrepareUploadPackageTask() {
  return props.adapterId === 'shenhui-new-arrival'
    && props.task?.task_id === 'prepare_upload_package'
}

function isShenhuiPdfCropTemplateTask() {
  return isShenhuiPdfScreenshotTask() || isShenhuiPrepareUploadPackageTask()
}

function pdfCropTypeForFilesParam(param) {
  if (!isShenhuiPdfScreenshotTask() || param?.type !== 'file_pdf') return ''
  if (param?.id === 'wash_pdf_files') return 'wash_label'
  if (param?.id === 'tag_pdf_files') return 'hang_tag'
  if (param?.id === 'pdf_files') return 'auto'
  return ''
}

function pdfCropButtonLabel(type) {
  if (type === 'hang_tag') return '框选吊牌模板'
  if (type === 'wash_label') return '框选洗唛模板'
  return '框选截图模板'
}

function pdfCropTemplateSummaryForType(type) {
  const field = pdfCropTemplateField(type)
  const boxes = parsePdfCropTemplate(values.value[field])
  const savedCount = (pdfCropSavedTemplates.value[type] || []).length
  const status = boxes.length ? `已设置 ${boxes.length} 个截图框` : '未设置'
  return savedCount ? `${status} / 本地 ${savedCount} 个模板` : status
}

function pdfCropTemplateField(type) {
  return type === 'hang_tag' ? 'tag_crop_boxes' : 'wash_crop_boxes'
}

function pdfCropFileParamIdForType(type) {
  return type === 'hang_tag' ? 'tag_pdf_files' : 'wash_pdf_files'
}

function pdfCropSourcePathsForType(type) {
  const rolePaths = normalizeFilePaths(values.value[`${pdfCropFileParamIdForType(type)}_paths`] || [])
  if (rolePaths.length) return rolePaths
  return normalizeFilePaths(values.value.pdf_files_paths || [])
}

function candidatePdfPathForType(type) {
  const paths = pdfCropSourcePathsForType(type)
  if (!paths.length) return ''
  return paths[0]
}

function clampPdfCropZoom(value) {
  return Math.min(4, Math.max(0.5, Number(value) || 1))
}

function clampPdfCropValue(value, min = 0, max = 1) {
  return Math.min(max, Math.max(min, Number(value) || 0))
}

function normalizePdfCropBox(box) {
  if (!box) return null
  const x = Array.isArray(box) ? Number(box[0]) : Number(box.x ?? box.left)
  const y = Array.isArray(box) ? Number(box[1]) : Number(box.y ?? box.top)
  const width = Array.isArray(box) ? Number(box[2]) : Number(box.width ?? box.w)
  const height = Array.isArray(box) ? Number(box[3]) : Number(box.height ?? box.h)
  if (![x, y, width, height].every(Number.isFinite) || width <= 0 || height <= 0) return null
  const left = clampPdfCropValue(x)
  const top = clampPdfCropValue(y)
  const right = clampPdfCropValue(x + width)
  const bottom = clampPdfCropValue(y + height)
  if (right - left < PDF_CROP_MIN_SIZE || bottom - top < PDF_CROP_MIN_SIZE) return null
  return {
    x: left,
    y: top,
    width: right - left,
    height: bottom - top,
  }
}

function parsePdfCropTemplate(rawValue) {
  const raw = String(rawValue || '').trim()
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    const items = Array.isArray(parsed) ? parsed : [parsed]
    return items.map(normalizePdfCropBox).filter(Boolean)
  } catch {
    return []
  }
}

function roundedPdfCropBox(selection) {
  const normalized = normalizePdfCropBox(selection)
  if (!normalized) return null
  return {
    x: Number(normalized.x.toFixed(4)),
    y: Number(normalized.y.toFixed(4)),
    width: Number(normalized.width.toFixed(4)),
    height: Number(normalized.height.toFixed(4)),
  }
}

function pdfCropTemplatesState() {
  return {
    wash_label: [],
    hang_tag: [],
  }
}

function normalizePdfCropTemplateRecord(record, fallbackIndex = 0) {
  const boxes = Array.isArray(record?.boxes)
    ? record.boxes.map(normalizePdfCropBox).filter(Boolean)
    : []
  if (!boxes.length) return null
  const now = Date.now()
  return {
    id: String(record?.id || `template-${now}-${fallbackIndex}`),
    name: String(record?.name || `模板 ${fallbackIndex + 1}`).trim() || `模板 ${fallbackIndex + 1}`,
    boxes,
    updatedAt: Number(record?.updatedAt) || now,
  }
}

function loadPdfCropSavedTemplates() {
  const next = pdfCropTemplatesState()
  try {
    const raw = window.localStorage?.getItem(PDF_CROP_TEMPLATE_STORAGE_KEY)
    const parsed = raw ? JSON.parse(raw) : {}
    for (const type of ['wash_label', 'hang_tag']) {
      next[type] = Array.isArray(parsed?.[type])
        ? parsed[type].map(normalizePdfCropTemplateRecord).filter(Boolean)
        : []
    }
  } catch {}
  pdfCropSavedTemplates.value = next
  pdfCropSavedTemplatesLoaded.value = true
}

function persistPdfCropSavedTemplates() {
  try {
    window.localStorage?.setItem(PDF_CROP_TEMPLATE_STORAGE_KEY, JSON.stringify(pdfCropSavedTemplates.value))
  } catch {}
}

function boxesToPdfCropTemplateValue(boxes) {
  return JSON.stringify((boxes || []).map(box => roundedPdfCropBox(box)).filter(Boolean))
}

function applyDefaultPdfCropTemplatesToValues() {
  if (!isShenhuiPdfCropTemplateTask()) return
  for (const type of ['wash_label', 'hang_tag']) {
    const field = pdfCropTemplateField(type)
    const currentValue = String(values.value[field] || '').trim()
    if (currentValue && !pdfCropManifestDefaultValues[field]?.[currentValue]) continue
    const template = pdfCropSavedTemplates.value[type]?.[0]
    if (template?.boxes?.length) values.value[field] = boxesToPdfCropTemplateValue(template.boxes)
  }
}

function activePdfCropTemplate() {
  const activeId = pdfCropModal.value.activeTemplateId
  if (!activeId) return null
  return (pdfCropSavedTemplates.value[pdfCropModal.value.type] || []).find(template => template.id === activeId) || null
}

function currentPdfCropBoxesForLocalTemplate() {
  const selectedBox = roundedPdfCropBox(pdfCropModal.value.selection)
  if (selectedBox) return [selectedBox]
  const field = pdfCropTemplateField(pdfCropModal.value.type)
  return parsePdfCropTemplate(values.value[field])
}

function applySavedPdfCropTemplate(templateId) {
  const template = (pdfCropSavedTemplates.value[pdfCropModal.value.type] || []).find(item => item.id === templateId)
  if (!template) {
    pdfCropModal.value.activeTemplateId = ''
    pdfCropModal.value.templateNameDraft = ''
    return
  }
  const field = pdfCropTemplateField(pdfCropModal.value.type)
  values.value[field] = boxesToPdfCropTemplateValue(template.boxes)
  pdfCropModal.value.selection = normalizePdfCropBox(template.boxes[0])
  pdfCropModal.value.activeTemplateId = template.id
  pdfCropModal.value.templateNameDraft = template.name
  pdfCropModal.value.error = ''
}

function saveCurrentPdfCropAsLocalTemplate() {
  const boxes = currentPdfCropBoxesForLocalTemplate()
  if (!boxes.length) {
    pdfCropModal.value.error = '请先设置一个有效截图框，再保存本地模板。'
    return
  }
  const defaultName = pdfCropModal.value.type === 'hang_tag' ? '吊牌模板' : '洗唛模板'
  const cleanName = String(pdfCropModal.value.templateNameDraft || '').trim()
    || `${defaultName} ${currentPdfCropSavedTemplates.value.length + 1}`
  const template = {
    id: `template-${Date.now()}-${Math.random().toString(16).slice(2)}`,
    name: cleanName,
    boxes: boxes.map(normalizePdfCropBox).filter(Boolean),
    updatedAt: Date.now(),
  }
  values.value[pdfCropTemplateField(pdfCropModal.value.type)] = boxesToPdfCropTemplateValue(template.boxes)
  pdfCropSavedTemplates.value[pdfCropModal.value.type] = [
    template,
    ...(pdfCropSavedTemplates.value[pdfCropModal.value.type] || []),
  ]
  persistPdfCropSavedTemplates()
  pdfCropModal.value.activeTemplateId = template.id
  pdfCropModal.value.templateNameDraft = template.name
  pdfCropModal.value.error = ''
}

function updateCurrentPdfCropLocalTemplate() {
  const template = activePdfCropTemplate()
  if (!template) return
  const boxes = currentPdfCropBoxesForLocalTemplate()
  if (!boxes.length) {
    pdfCropModal.value.error = '请先设置一个有效截图框，再更新本地模板。'
    return
  }
  const list = pdfCropSavedTemplates.value[pdfCropModal.value.type] || []
  const nextBoxes = boxes.map(normalizePdfCropBox).filter(Boolean)
  const nextName = String(pdfCropModal.value.templateNameDraft || '').trim() || template.name
  pdfCropSavedTemplates.value[pdfCropModal.value.type] = list.map(item =>
    item.id === template.id
      ? { ...item, name: nextName, boxes: nextBoxes, updatedAt: Date.now() }
      : item
  )
  values.value[pdfCropTemplateField(pdfCropModal.value.type)] = boxesToPdfCropTemplateValue(nextBoxes)
  persistPdfCropSavedTemplates()
  pdfCropModal.value.error = ''
}

function deleteCurrentPdfCropLocalTemplate() {
  const template = activePdfCropTemplate()
  if (!template) return
  const confirmed = window.confirm?.(`删除本地模板“${template.name}”？`) ?? true
  if (!confirmed) return
  pdfCropSavedTemplates.value[pdfCropModal.value.type] = (pdfCropSavedTemplates.value[pdfCropModal.value.type] || [])
    .filter(item => item.id !== template.id)
  persistPdfCropSavedTemplates()
  pdfCropModal.value.activeTemplateId = ''
  pdfCropModal.value.templateNameDraft = ''
  pdfCropModal.value.error = ''
}

function firstPdfCropTemplateBox(type) {
  const field = pdfCropTemplateField(type)
  return parsePdfCropTemplate(values.value[field])[0] || null
}

function normalizePdfPreviewPages(result) {
  const rawPages = Array.isArray(result?.pages) ? result.pages : []
  const pages = rawPages
    .map((page, index) => ({
      page: Number(page?.page) || index + 1,
      data_url: String(page?.data_url || ''),
      preview_path: String(page?.preview_path || ''),
      width: Number(page?.width) || 0,
      height: Number(page?.height) || 0,
    }))
    .filter(page => page.data_url)
  if (pages.length) return pages
  if (result?.data_url) return [{ page: 1, data_url: result.data_url, preview_path: result.preview_path || '', width: 0, height: 0 }]
  return []
}

function makePdfCropModalState(overrides = {}) {
  return {
    open: false,
    type: 'wash_label',
    previewPath: '',
    dataUrl: '',
    pages: [],
    pageIndex: 0,
    activeTemplateId: '',
    templateNameDraft: '',
    zoom: 1,
    loading: false,
    error: '',
    selection: null,
    interaction: null,
    ...overrides,
  }
}

function stopPdfCropInteraction() {
  window.removeEventListener('pointermove', handlePdfCropPointerMove)
  window.removeEventListener('pointerup', finishPdfCropSelection)
  window.removeEventListener('pointercancel', finishPdfCropSelection)
  pdfCropModal.value.interaction = null
}

function closePdfCropModal() {
  stopPdfCropInteraction()
  pdfCropModal.value = makePdfCropModalState()
}

async function openPdfCropModal(type) {
  const previewPath = candidatePdfPathForType(type)
  const defaultName = type === 'hang_tag' ? '吊牌模板' : '洗唛模板'
  const savedCount = (pdfCropSavedTemplates.value[type] || []).length
  pdfCropModal.value = makePdfCropModalState({
    open: true,
    type,
    previewPath,
    templateNameDraft: `${defaultName} ${savedCount + 1}`,
    selection: firstPdfCropTemplateBox(type),
  })
  if (!previewPath) {
    pdfCropModal.value.error = '请先选择至少一个 PDF 文件。'
    return
  }
  await loadPdfCropPreview(previewPath)
}

async function loadPdfCropPreview(previewPath) {
  if (!previewPath) return
  stopPdfCropInteraction()
  pdfCropModal.value.previewPath = previewPath
  pdfCropModal.value.loading = true
  pdfCropModal.value.error = ''
  pdfCropModal.value.dataUrl = ''
  pdfCropModal.value.pages = []
  pdfCropModal.value.pageIndex = 0
  pdfCropModal.value.zoom = 1
  pdfCropModal.value.selection = firstPdfCropTemplateBox(pdfCropModal.value.type)
  try {
    if (typeof window.cs.renderPdfPreview !== 'function') {
      throw new Error('PDF 预览能力尚未加载，请重启抓虾客户端后再框选。')
    }
    const result = await window.cs.renderPdfPreview(previewPath)
    const pages = normalizePdfPreviewPages(result)
    if (!result?.ok || !pages.length) {
      throw new Error(result?.error || 'PDF 预览生成失败')
    }
    pdfCropModal.value.pages = pages
    pdfCropModal.value.dataUrl = pages[0]?.data_url || ''
    resetPdfCropZoom()
  } catch (error) {
    pdfCropModal.value.error = error?.message || String(error)
  } finally {
    pdfCropModal.value.loading = false
  }
}

function setPdfCropPage(index) {
  const pages = pdfCropModal.value.pages
  if (!pages.length) return
  pdfCropModal.value.pageIndex = Math.min(pages.length - 1, Math.max(0, Number(index) || 0))
}

function resetPdfCropZoom() {
  pdfCropModal.value.zoom = 1
}

function adjustPdfCropZoom(delta) {
  pdfCropModal.value.zoom = clampPdfCropZoom((Number(pdfCropModal.value.zoom) || 1) + delta)
}

function pdfCropPointFromEvent(event) {
  const image = pdfCropImageRef.value
  if (!image) return null
  const rect = image.getBoundingClientRect()
  if (!rect.width || !rect.height) return null
  const x = clampPdfCropValue((event.clientX - rect.left) / rect.width)
  const y = clampPdfCropValue((event.clientY - rect.top) / rect.height)
  return { x, y }
}

function selectionFromEdges(left, top, right, bottom) {
  const safeLeft = clampPdfCropValue(Math.min(left, right))
  const safeTop = clampPdfCropValue(Math.min(top, bottom))
  const safeRight = clampPdfCropValue(Math.max(left, right))
  const safeBottom = clampPdfCropValue(Math.max(top, bottom))
  return {
    x: safeLeft,
    y: safeTop,
    width: Math.max(0, safeRight - safeLeft),
    height: Math.max(0, safeBottom - safeTop),
  }
}

function movePdfCropBox(startSelection, dx, dy) {
  const width = startSelection.width
  const height = startSelection.height
  return {
    x: clampPdfCropValue(startSelection.x + dx, 0, Math.max(0, 1 - width)),
    y: clampPdfCropValue(startSelection.y + dy, 0, Math.max(0, 1 - height)),
    width,
    height,
  }
}

function resizePdfCropBox(startSelection, handle, dx, dy) {
  let left = startSelection.x
  let top = startSelection.y
  let right = startSelection.x + startSelection.width
  let bottom = startSelection.y + startSelection.height

  if (handle.includes('w')) left += dx
  if (handle.includes('e')) right += dx
  if (handle.includes('n')) top += dy
  if (handle.includes('s')) bottom += dy

  left = clampPdfCropValue(left)
  right = clampPdfCropValue(right)
  top = clampPdfCropValue(top)
  bottom = clampPdfCropValue(bottom)

  if (right - left < PDF_CROP_MIN_SIZE) {
    if (handle.includes('w')) left = Math.max(0, right - PDF_CROP_MIN_SIZE)
    else right = Math.min(1, left + PDF_CROP_MIN_SIZE)
  }
  if (bottom - top < PDF_CROP_MIN_SIZE) {
    if (handle.includes('n')) top = Math.max(0, bottom - PDF_CROP_MIN_SIZE)
    else bottom = Math.min(1, top + PDF_CROP_MIN_SIZE)
  }

  return selectionFromEdges(left, top, right, bottom)
}

function beginPdfCropInteraction(event, interaction) {
  if (event.button != null && event.button !== 0) return
  event.preventDefault()
  stopPdfCropInteraction()
  pdfCropModal.value.error = ''
  pdfCropModal.value.interaction = interaction
  window.addEventListener('pointermove', handlePdfCropPointerMove)
  window.addEventListener('pointerup', finishPdfCropSelection)
  window.addEventListener('pointercancel', finishPdfCropSelection)
}

function startPdfCropSelection(event) {
  if (!hasPdfCropPreview.value || pdfCropModal.value.loading) return
  const point = pdfCropPointFromEvent(event)
  if (!point) return
  pdfCropModal.value.selection = { x: point.x, y: point.y, width: 0, height: 0 }
  beginPdfCropInteraction(event, {
    mode: 'create',
    startPoint: point,
    startSelection: { x: point.x, y: point.y, width: 0, height: 0 },
  })
}

function startPdfCropMove(event) {
  const point = pdfCropPointFromEvent(event)
  const selection = normalizePdfCropBox(pdfCropModal.value.selection)
  if (!point || !selection) return
  beginPdfCropInteraction(event, {
    mode: 'move',
    startPoint: point,
    startSelection: selection,
  })
}

function startPdfCropResize(event, handle) {
  const point = pdfCropPointFromEvent(event)
  const selection = normalizePdfCropBox(pdfCropModal.value.selection)
  if (!point || !selection) return
  beginPdfCropInteraction(event, {
    mode: 'resize',
    handle,
    startPoint: point,
    startSelection: selection,
  })
}

function handlePdfCropPointerMove(event) {
  const interaction = pdfCropModal.value.interaction
  const current = pdfCropPointFromEvent(event)
  if (!interaction || !current) return
  event.preventDefault()
  const start = interaction.startPoint
  const selection = interaction.startSelection
  const dx = current.x - start.x
  const dy = current.y - start.y

  if (interaction.mode === 'create') {
    pdfCropModal.value.selection = selectionFromEdges(start.x, start.y, current.x, current.y)
  } else if (interaction.mode === 'move') {
    pdfCropModal.value.selection = movePdfCropBox(selection, dx, dy)
  } else if (interaction.mode === 'resize') {
    pdfCropModal.value.selection = resizePdfCropBox(selection, interaction.handle, dx, dy)
  }
}

function finishPdfCropSelection(event) {
  if (pdfCropModal.value.interaction && event) handlePdfCropPointerMove(event)
  stopPdfCropInteraction()
}

function clearPdfCropSelection() {
  stopPdfCropInteraction()
  pdfCropModal.value.selection = null
}

function savePdfCropSelection(mode) {
  const nextBox = roundedPdfCropBox(pdfCropModal.value.selection)
  if (!nextBox) {
    pdfCropModal.value.error = '请先拖拽选择一个有效截图范围。'
    return
  }
  const field = pdfCropTemplateField(pdfCropModal.value.type)
  const existing = mode === 'append' ? parsePdfCropTemplate(values.value[field]) : []
  values.value[field] = JSON.stringify([...existing, nextBox])
  pdfCropModal.value.error = ''
  closePdfCropModal()
}

function getParamTemplates(param) {
  const templates = Array.isArray(param?.templates) ? param.templates.filter(Boolean) : []
  if (templates.length) return templates
  if (param?.template_file) {
    return [{
      file: param.template_file,
      label: param.template_label,
      path: param.template_path,
    }]
  }
  return []
}

function templateExtension(template) {
  const raw = template?.file || template?.path || ''
  const ext = raw.split('.').pop()?.toUpperCase()
  return ext ? `.${ext}` : '模板'
}

function canDownloadTemplate(template) {
  return Boolean(template?.path || template?.file)
}

async function downloadTemplate(task, param, template) {
  if (!canDownloadTemplate(template)) return
  delete templateFeedback.value[param.id]
  try {
    const r = await window.cs.saveAdapterTemplate(props.adapterId, template.file || '', template.path || '')
    if (r?.ok && r.dest) {
      templateFeedback.value[param.id] = {
        ok: true,
        msg: `${template.label || fileName(template.file || template.path)} 已保存：${fileName(r.dest)}`,
      }
    }
  } catch (e) {
    templateFeedback.value[param.id] = {
      ok: false,
      msg: `模板下载失败：${e?.message || String(e)}`,
    }
  }
}

onMounted(() => {
  void refreshCloudApprovalBaseUrl()
  loadPdfCropSavedTemplates()
  applyDefaultPdfCropTemplatesToValues()
  if (typeof window.cs?.onOperatorAlertOpen === 'function') {
    removeOperatorAlertOpenListener = window.cs.onOperatorAlertOpen(handleOperatorAlertOpen)
  }
  document.addEventListener('pointerdown', handleDocumentPointerDown)
  document.addEventListener('keydown', handleDocumentKeydown)
})

onUnmounted(() => {
  runAbortToken += 1
  stopAiChainApprovalBatchPolling()
  if (instanceDraftSaveTimer) {
    clearTimeout(instanceDraftSaveTimer)
    const targetUid = instanceDraftSaveTargetUid || effectiveInstanceUid.value
    const params = instanceDraftSaveParams
    instanceDraftSaveTimer = null
    instanceDraftSaveTargetUid = ''
    instanceDraftSaveParams = null
    void saveInstanceDraftParamsNow(targetUid, params)
  }
  if (typeof removeOperatorAlertOpenListener === 'function') removeOperatorAlertOpenListener()
  removeOperatorAlertOpenListener = null
  stopPdfCropInteraction()
  document.removeEventListener('pointerdown', handleDocumentPointerDown)
  document.removeEventListener('keydown', handleDocumentKeydown)
})
</script>

<style scoped>
.runner-stage-statuses { display: grid; gap: 8px; margin-top: 10px; }
.runner-stage-status { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; font-size: 12px; }
.runner-stage-status strong { color: var(--text); }
.runner-stage-status span, .runner-stage-status small { color: var(--text2); }
.runner-stage-status small { flex-basis: 100%; overflow-wrap: anywhere; }

.runner { height: 100%; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }

.runner-header {
  padding: 20px 24px 14px;
  border-bottom: 1px solid var(--border);
}
.runner-header h2 { font-size: 18px; font-weight: 700; color: var(--text); }
.desc { font-size: 12px; color: var(--text3); margin-top: 4px; }

.runner-body {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  background: var(--bg);
}
.runner-main-scroll {
  flex: 1 1 0;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.runner-action-bar.action-row {
  flex: 0 0 auto;
  padding: 10px 16px;
  border-top: 1px solid var(--border);
  background: var(--dock-bg);
}
.runner-bottom-stack {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: min(44vh, 460px);
  overflow-x: hidden;
  overflow-y: auto;
  padding: 10px 16px 12px;
  border-top: 1px solid var(--border);
  background: var(--dock-bg);
}
.ai-chain-runner .runner-body {
  background: var(--dock-bg);
}
.ai-chain-runner .runner-main-scroll {
  padding: 16px 18px 0;
  display: block;
}
.ai-chain-runner .runner-bottom-stack {
  padding: 10px 18px 12px;
}
.ai-chain-tabs {
  padding: 8px 18px 0;
  border-bottom: 1px solid var(--border);
  background: var(--bg2);
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
}
.ai-chain-tab {
  appearance: none;
  min-width: 0;
  min-height: 52px;
  border: 1px solid transparent;
  border-bottom: 0;
  border-radius: 12px 12px 0 0;
  background: transparent;
  color: inherit;
  padding: 7px 10px 8px;
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr);
  gap: 8px;
  align-items: center;
  text-align: left;
  cursor: pointer;
  transition: background .16s, border-color .16s, transform .16s;
}
.ai-chain-tab:hover {
  background: rgba(255, 255, 255, .035);
}
.ai-chain-tab:active {
  transform: translateY(1px);
}
.ai-chain-tab:focus-visible {
  outline: 2px solid rgba(255, 106, 41, .58);
  outline-offset: -2px;
}
.ai-chain-tab.selected {
  border-color: var(--border);
  background: var(--bg);
  box-shadow: inset 0 2px 0 var(--orange);
}
.ai-chain-tab.active .ai-chain-tab-index {
  color: var(--orange-text);
  background: rgba(255, 106, 41, .1);
}
.ai-chain-tab.done .ai-chain-tab-index {
  color: var(--green);
  background: rgba(74, 222, 128, .1);
}
.ai-chain-tab.error .ai-chain-tab-index {
  color: var(--red);
  background: rgba(248, 113, 113, .06);
}
.ai-chain-tab-index {
  width: 28px;
  height: 28px;
  align-self: center;
  border-radius: 10px;
  display: grid;
  place-items: center;
  background: rgba(255, 255, 255, .055);
  color: var(--text);
  font-size: 12px;
  font-weight: 900;
  font-variant-numeric: tabular-nums;
  line-height: 1;
}
.ai-chain-tab strong,
.ai-chain-tab span {
  min-width: 0;
  display: block;
}
.ai-chain-tab strong {
  color: var(--text);
  font-size: 13px;
}
.ai-chain-tab div > span {
  margin-top: 3px;
  color: var(--text3);
  font-size: 11px;
  line-height: 1.35;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ai-chain-step-panel {
  border: 1px solid var(--border);
  border-radius: 14px;
  overflow: visible;
  background: var(--bg2);
}
.ai-chain-runner .params-panel {
  border-bottom: 0;
}
.ai-chain-panel-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 16px;
  margin: -20px -24px 2px;
  border-bottom: 1px solid var(--border);
  background: rgba(255, 255, 255, .018);
}
.ai-chain-panel-head > span {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  display: grid;
  place-items: center;
  background: var(--bg3);
  color: var(--orange-text);
  font-size: 12px;
  font-weight: 900;
}
.ai-chain-panel-head strong,
.ai-chain-panel-head small {
  display: block;
}
.ai-chain-panel-head strong {
  color: var(--text);
  font-size: 14px;
}
.ai-chain-panel-head small {
  margin-top: 3px;
  color: var(--text3);
  font-size: 12px;
}
.ai-chain-approval-panel,
.ai-chain-result-panel {
  padding: 12px 18px;
  display: grid;
  gap: 12px;
}
.ai-chain-empty-panel {
  border: 1px dashed var(--border);
  border-radius: 12px;
  padding: 30px 18px;
  display: grid;
  gap: 6px;
  place-items: center;
  text-align: center;
  color: var(--text3);
}
.ai-chain-empty-panel.compact {
  padding: 20px 16px;
}
.ai-chain-empty-panel strong {
  color: var(--text);
}
.ai-chain-result-list {
  display: grid;
  gap: 10px;
}
.ai-chain-submit-progress {
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--bg3);
  padding: 12px;
  display: grid;
  gap: 9px;
}
.ai-chain-submit-progress-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
}
.ai-chain-submit-progress-head strong {
  color: var(--text);
  font-size: 13px;
}
.ai-chain-submit-progress-head span {
  color: var(--text3);
  font-size: 12px;
  text-align: right;
}
.ai-chain-submit-progress-bar {
  height: 8px;
  border-radius: 999px;
  overflow: hidden;
  background: rgba(255, 255, 255, .07);
}
.ai-chain-submit-progress-bar span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, #f97316, #22c55e);
  transition: width .22s ease;
}
.ai-chain-submit-progress-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
  color: var(--text3);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.ai-chain-result-row {
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--bg3);
  padding: 12px;
  display: grid;
  grid-template-columns: minmax(150px, 1.2fr) minmax(88px, .65fr) minmax(70px, .45fr) minmax(160px, 1fr) minmax(240px, 1.7fr);
  gap: 12px;
  align-items: start;
}
.ai-chain-result-row.ok {
  border-color: rgba(74, 222, 128, .26);
}
.ai-chain-result-row.error {
  border-color: rgba(248, 113, 113, .36);
}
.ai-chain-result-row span,
.ai-chain-result-row strong,
.ai-chain-result-row small {
  display: block;
  min-width: 0;
}
.ai-chain-result-row span {
  color: var(--text3);
  font-size: 11px;
}
.ai-chain-result-row strong {
  margin-top: 3px;
  color: var(--text);
  font-size: 12px;
  word-break: break-word;
}
.ai-chain-result-note span {
  color: var(--text);
  font-weight: 800;
}
.tmall-detail-link {
  display: inline-block;
  margin-top: 6px;
  border: 0;
  background: transparent;
  color: var(--orange-text);
  padding: 0;
  font: inherit;
  font-size: 11px;
  font-weight: 800;
  text-align: left;
  cursor: pointer;
}
.tmall-detail-link:hover {
  text-decoration: underline;
}
.ai-chain-result-note small {
  margin-top: 5px;
  max-height: 54px;
  overflow: auto;
  color: var(--red);
  font-size: 11px;
  line-height: 1.45;
}

/* 参数面板 */
.params-panel {
  padding: 20px 24px;
  border-bottom: 1px solid var(--border);
  background: var(--bg2);
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.params-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 16px 20px;
  align-items: start;
}
.params-grid-shopee-bulk {
  grid-template-columns: repeat(6, minmax(0, 1fr));
}
.param-group { min-width: 0; display: flex; flex-direction: column; gap: 7px; }
.param-span-full { grid-column: 1 / -1; }
.param-span-compact { grid-column: span 1; }
.param-span-half { grid-column: span 3; }
.param-span-third { grid-column: span 2; }
.param-label { font-size: 12px; color: var(--text2); font-weight: 500; }
.required { color: var(--orange-text); margin-left: 3px; }
.hint { font-size: 11px; color: var(--text3); line-height: 1.5; }
.probe-note {
  font-size: 12px;
  color: var(--text2);
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.02);
}
.cloud-prompt-library-control {
  display: flex;
  gap: 8px;
  align-items: stretch;
}
.cloud-prompt-library-trigger {
  flex: 1;
  min-width: 0;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg3);
  color: var(--text);
  padding: 9px 12px;
  text-align: left;
  cursor: pointer;
}
.cloud-prompt-library-trigger span,
.cloud-prompt-library-trigger strong {
  display: block;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cloud-prompt-library-trigger span {
  margin-top: 3px;
  color: var(--text3);
  font-size: 11px;
}
.cloud-prompt-library-trigger strong {
  color: var(--text);
  font-size: 13px;
}
.cloud-prompt-library-trigger:hover {
  border-color: var(--orange);
}
.cloud-prompt-library-clear {
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg3);
  color: var(--text2);
  padding: 0 12px;
  cursor: pointer;
}
.cloud-prompt-library-clear:hover {
  border-color: rgba(248, 113, 113, .5);
  color: var(--red);
}
.cloud-prompt-library-modal {
  position: fixed;
  inset: 0;
  z-index: 45;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgba(3, 5, 12, .72);
}
.cloud-prompt-library-dialog {
  width: min(940px, 100%);
  max-height: calc(100vh - 72px);
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--bg);
  box-shadow: 0 24px 80px rgba(0, 0, 0, .42);
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr);
}
.cloud-prompt-library-head,
.cloud-prompt-library-filters,
.cloud-prompt-preview-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.cloud-prompt-library-head {
  padding: 16px 18px;
  border-bottom: 1px solid var(--border);
}
.cloud-prompt-library-head strong,
.cloud-prompt-library-head span {
  display: block;
}
.cloud-prompt-library-head strong {
  color: var(--text);
  font-size: 16px;
}
.cloud-prompt-library-head span {
  margin-top: 4px;
  color: var(--text3);
  font-size: 12px;
}
.cloud-prompt-library-filters {
  padding: 12px 18px;
  border-bottom: 1px solid var(--border);
  align-items: center;
}
.cloud-prompt-library-filters .input {
  flex: 1;
}
.cloud-prompt-library-filters .select {
  width: 180px;
}
.cloud-prompt-library-body {
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(280px, .9fr) minmax(0, 1.3fr);
}
.cloud-prompt-library-list,
.cloud-prompt-library-preview {
  min-height: 0;
  overflow: auto;
  padding: 14px;
}
.cloud-prompt-library-list {
  border-right: 1px solid var(--border);
  display: grid;
  align-content: start;
  gap: 8px;
}
.cloud-prompt-library-row {
  width: 100%;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg2);
  color: var(--text);
  text-align: left;
  padding: 10px 12px;
  cursor: pointer;
}
.cloud-prompt-library-row.selected,
.cloud-prompt-library-row:hover {
  border-color: var(--orange);
  background: rgba(255, 106, 41, .07);
}
.cloud-prompt-library-row strong,
.cloud-prompt-library-row span {
  display: block;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cloud-prompt-library-row strong {
  font-size: 13px;
}
.cloud-prompt-library-row span {
  margin-top: 4px;
  color: var(--text3);
  font-size: 11px;
}
.cloud-prompt-library-preview {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  gap: 10px;
}
.cloud-prompt-template-preview-list {
  min-height: 0;
  overflow: auto;
  display: grid;
  align-content: start;
  gap: 8px;
}
.cloud-prompt-template-preview {
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg2);
  padding: 10px 12px;
}
.cloud-prompt-template-preview span {
  color: var(--orange-text);
  font-size: 11px;
  font-weight: 800;
}
.cloud-prompt-template-preview strong {
  display: block;
  margin-top: 3px;
  color: var(--text);
  font-size: 13px;
}
.cloud-prompt-template-preview p {
  margin: 6px 0 0;
  max-height: 44px;
  overflow: hidden;
  color: var(--text3);
  font-size: 11px;
  line-height: 1.45;
}
.cloud-prompt-library-empty,
.cloud-prompt-library-error {
  padding: 22px;
  color: var(--text3);
  text-align: center;
}
.cloud-prompt-library-error {
  color: var(--red);
}

.input {
  background: var(--bg3); border: 1px solid var(--border); border-radius: 8px;
  padding: 9px 12px; color: var(--text); font-size: 13px; outline: none;
  transition: border-color 0.15s; width: 100%;
}
.input:focus { border-color: var(--orange); }
.textarea {
  min-height: 104px;
  resize: vertical;
  background: var(--bg3);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  color: var(--text);
  font-size: 13px;
  line-height: 1.5;
  outline: none;
  width: 100%;
}
.textarea:focus { border-color: var(--orange); }
.textarea-compact { min-height: 78px; }
.line-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.line-list-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 34px;
  gap: 8px;
  align-items: center;
}
.line-list-input {
  min-width: 0;
}
.line-list-remove {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg3);
  color: var(--text2);
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.line-list-remove:hover:not(:disabled) {
  border-color: rgba(255, 99, 35, 0.75);
  color: var(--orange-text);
  background: rgba(255, 99, 35, 0.08);
}
.line-list-remove:disabled {
  opacity: 0.38;
  cursor: not-allowed;
}
.line-list-add {
  align-self: flex-start;
  border: 1px solid rgba(255, 99, 35, 0.45);
  background: rgba(255, 99, 35, 0.08);
  color: var(--orange-text);
  border-radius: 8px;
  padding: 7px 11px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.line-list-add:hover {
  border-color: var(--orange);
  background: rgba(255, 99, 35, 0.14);
}
.model-chain {
  display: grid;
  gap: 10px;
}
.model-chain-primary {
  max-width: min(420px, 100%);
}
.model-chain-backups {
  display: grid;
  gap: 6px;
}
.model-chain-section-label {
  color: var(--text2);
  font-size: 11px;
  font-weight: 700;
  line-height: 1.3;
}
.model-chain-fallbacks {
  display: grid;
  gap: 8px;
}
.model-chain-field {
  min-width: 0;
  display: grid;
  gap: 5px;
}
.model-chain-field span {
  color: var(--text2);
  font-size: 11px;
  font-weight: 700;
  line-height: 1.3;
}
.model-chain-field .select {
  min-width: 0;
  padding: 8px 10px;
  font-size: 12px;
}
.model-chain-fallback {
  min-width: 0;
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr);
  gap: 6px;
  align-items: center;
}
.model-chain-order {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 30px;
  border-radius: 7px;
  background: rgba(255, 99, 35, 0.09);
  color: var(--orange-text);
  font-size: 11px;
  font-weight: 700;
}
.model-chain-fallback .select {
  min-width: 0;
  padding: 8px 9px;
  font-size: 12px;
}
.input-number { width: 100%; }
.select {
  background: var(--bg3); border: 1px solid var(--border); border-radius: 8px;
  padding: 9px 12px; color: var(--text); font-size: 13px; outline: none;
  cursor: pointer; width: 100%;
}
.select:focus { border-color: var(--orange); }

.multi-select {
  position: relative;
}
.multi-select-trigger {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  min-height: 42px;
  padding: 9px 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg3);
  color: var(--text);
  font-size: 13px;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.multi-select-trigger:hover,
.multi-select-trigger.open {
  border-color: var(--orange);
}
.multi-select-trigger:focus-visible {
  border-color: var(--orange);
  outline: none;
}
.multi-select-trigger.empty {
  color: var(--text3);
}
.multi-select-trigger-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.multi-select-trigger-icon {
  flex-shrink: 0;
  color: var(--text2);
  font-size: 14px;
  line-height: 1;
}
.multi-select-panel {
  position: absolute;
  top: calc(100% + 8px);
  left: 0;
  right: 0;
  z-index: 20;
  padding: 10px 12px 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--bg2);
  box-shadow: 0 18px 36px rgba(0, 0, 0, 0.28);
}
.multi-select-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
  font-size: 12px;
  color: var(--text2);
}
.multi-select-clear {
  border: none;
  background: transparent;
  color: var(--orange-text);
  font-size: 12px;
  cursor: pointer;
  padding: 0;
}
.multi-select-options {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 220px;
  overflow: auto;
  padding-right: 2px;
}
.multi-select-option {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--text);
  font-size: 13px;
  cursor: pointer;
}
.multi-select-option input[type=checkbox] {
  accent-color: var(--orange);
  width: 14px;
  height: 14px;
  cursor: pointer;
}
.multi-select-option-label {
  min-width: 0;
}

.radio-group { display: flex; gap: 20px; flex-wrap: wrap; }
.radio-item { display: flex; align-items: center; gap: 7px; cursor: pointer; }
.radio-item input[type=radio] { accent-color: var(--orange); width: 15px; height: 15px; cursor: pointer; }
.radio-label { font-size: 13px; color: var(--text); }

.checkbox-group { display: flex; gap: 16px; flex-wrap: wrap; }
.checkbox-item { display: flex; align-items: center; gap: 7px; cursor: pointer; }
.checkbox-item input[type=checkbox] { accent-color: var(--orange); width: 14px; height: 14px; cursor: pointer; }
.checkbox-label { font-size: 13px; color: var(--text); }
.boolean-checkbox { display: flex; align-items: center; min-height: 34px; }
.boolean-switch {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  width: fit-content;
  min-height: 30px;
  cursor: pointer;
  user-select: none;
}
.boolean-switch input {
  position: absolute;
  opacity: 0;
  width: 1px;
  height: 1px;
  pointer-events: none;
}
.boolean-switch-track {
  position: relative;
  flex: 0 0 auto;
  width: 42px;
  height: 24px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: rgba(255, 255, 255, .08);
  transition: background .16s ease, border-color .16s ease, box-shadow .16s ease;
}
.boolean-switch-track::before {
  content: "";
  position: absolute;
  left: 3px;
  top: 3px;
  width: 18px;
  height: 18px;
  border-radius: 999px;
  background: var(--text3);
  box-shadow: 0 2px 6px rgba(0, 0, 0, .28);
  transition: transform .16s ease, background .16s ease;
}
.boolean-switch input:checked + .boolean-switch-track {
  border-color: rgba(255, 106, 41, .72);
  background: rgba(255, 106, 41, .28);
  box-shadow: 0 0 0 3px rgba(255, 106, 41, .08);
}
.boolean-switch input:checked + .boolean-switch-track::before {
  transform: translateX(18px);
  background: var(--orange);
}
.boolean-switch-text { color: var(--text2); font-size: 12px; font-weight: 700; }

.date-range-panel {
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg3);
}
.date-range { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.date-sep { font-size: 12px; color: var(--text2); }
.date-range .input { width: 160px; }
.custom-date-hint { font-size: 11px; color: var(--text3); margin-top: 10px; font-weight: 600; letter-spacing: 0.04em; }
.date-card {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-width: 180px;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg2);
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s, transform 0.15s;
  overflow: hidden;
}
.date-card:hover { border-color: var(--orange); background: rgba(255,255,255,0.04); transform: translateY(-1px); }
.date-card:focus-within { border-color: var(--orange); box-shadow: 0 0 0 3px rgba(255, 106, 41, 0.12); }
.date-card-input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  opacity: 0;
  pointer-events: none;
}
.date-card-value {
  font-size: 13px;
  color: var(--text);
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}
.date-card-value.placeholder { color: var(--text3); }
.date-card-icon {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--text3);
  pointer-events: none;
}

/* 执行按钮 */
.action-row { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; padding-top: 4px; }
.run-btn {
  padding: 10px 28px; border-radius: 10px; border: none;
  background: var(--orange); color: white;
  font-size: 14px; font-weight: 700;
  transition: all 0.15s; letter-spacing: 0.03em;
}
.run-btn:hover:not(:disabled) { background: var(--orange-dim); transform: translateY(-1px); }
.run-btn:disabled { opacity: 0.5; cursor: not-allowed; transform: none; }
.run-btn.running { background: #555; }
.run-btn.mini { padding: 10px 18px; font-size: 13px; }
.run-sub-btn {
  padding: 10px 18px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--bg3);
  color: var(--text);
  font-size: 13px;
  font-weight: 600;
  transition: all 0.15s;
}
.run-sub-btn:hover:not(:disabled) { border-color: var(--orange); color: var(--orange-text); transform: translateY(-1px); }
.run-sub-btn:disabled { opacity: 0.45; cursor: not-allowed; transform: none; }
.run-sync-btn {
  min-width: 184px;
  border-color: rgba(34,197,94,0.55);
  background: #16a34a;
  color: #fff;
}
.run-sync-btn:hover:not(:disabled) {
  border-color: rgba(74,222,128,0.8);
  background: #15803d;
  color: #fff;
}
.run-sub-btn-stop { border-color: rgba(248,113,113,0.35); color: var(--red); }
.run-sub-btn-stop:hover:not(:disabled) { border-color: var(--red); color: var(--red); }
.action-note { font-size: 12px; color: var(--text3); }
.missing-hint { font-size: 12px; color: var(--text3); }
.reset-link { font-size: 12px; color: var(--text3); cursor: pointer; text-decoration: underline; }
.reset-link:hover { color: var(--red); }
.result-badge { font-size: 12px; padding: 4px 10px; border-radius: 6px; }
.result-badge.ok  { background: rgba(74,222,128,0.12); color: var(--green); }
.result-badge.err { background: rgba(248,113,113,0.12); color: var(--red); }

.progress-strip {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: linear-gradient(180deg, rgba(var(--orange-rgb),0.07), rgba(var(--orange-rgb),0.025));
}
.progress-strip-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.progress-strip-main {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex: 1 1 auto;
  min-width: 0;
  flex-wrap: wrap;
}
.progress-strip-meta {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px 16px;
  flex: 1 1 auto;
  flex-wrap: wrap;
  min-width: 0;
  text-align: right;
  font-size: 12px;
  color: var(--text2);
}
.progress-strip-meta > span {
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.progress-strip-title {
  font-size: 11px;
  color: var(--text3);
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.progress-strip-value {
  font-size: 18px;
  font-weight: 800;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
.progress-strip-percent {
  font-size: 12px;
  color: var(--orange-text);
  font-weight: 700;
}
.progress-strip-stack {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.progress-stage-stack {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.progress-track {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.progress-track-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 11px;
  color: var(--text2);
  font-variant-numeric: tabular-nums;
}
.progress-track-secondary .progress-track-label {
  color: var(--text3);
}
.progress-strip-bar {
  position: relative;
  height: 6px;
  border-radius: 999px;
  overflow: hidden;
  background: var(--soft-fill-hover);
  border: 1px solid rgba(var(--orange-rgb),0.18);
}
.progress-strip-bar.indeterminate {
  background: var(--soft-fill-hover);
}
.progress-strip-bar-fill {
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--orange), #ff9a5f);
  box-shadow: 0 0 12px rgba(var(--orange-rgb),0.24);
  transition: width 180ms ease;
}
.progress-strip-bar-secondary {
  border-color: rgba(37, 99, 235, 0.18);
  background: color-mix(in srgb, var(--blue) 8%, transparent);
}
.progress-strip-bar-fill-secondary {
  background: linear-gradient(90deg, var(--blue), #7ba7ff);
  box-shadow: 0 0 12px rgba(37, 99, 235, 0.20);
}
.progress-strip-bar-fill.indeterminate {
  width: 36%;
  min-width: 120px;
  border-radius: 999px;
  animation: progress-slide 1.6s ease-in-out infinite;
}
.progress-stage-card {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  padding: 9px 10px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background:
    linear-gradient(
      180deg,
      color-mix(in srgb, var(--bg2) 92%, #fff 8%),
      color-mix(in srgb, var(--bg2) 98%, #fff 2%)
    ),
    var(--bg2);
  overflow: hidden;
  box-shadow: 0 8px 20px rgba(30, 31, 38, 0.06);
}
.progress-stage-card::before {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: linear-gradient(90deg, rgba(var(--orange-rgb),0.10), transparent 28%);
  opacity: 0;
}
.progress-stage-card-primary {
  border-color: rgba(var(--orange-rgb),0.24);
  background:
    linear-gradient(180deg, rgba(var(--orange-rgb),0.075), rgba(var(--orange-rgb),0.025)),
    var(--bg2);
}
.progress-stage-card-secondary {
  border-color: rgba(37, 99, 235, 0.20);
  background:
    linear-gradient(180deg, color-mix(in srgb, var(--blue) 7%, transparent), color-mix(in srgb, var(--blue) 2%, transparent)),
    var(--bg2);
}
.progress-stage-card-active {
  box-shadow: 0 10px 24px rgba(30, 31, 38, 0.08);
}
.progress-stage-card-complete {
  background:
    linear-gradient(180deg, rgba(34,197,94,0.075), rgba(34,197,94,0.025)),
    var(--bg2);
  border-color: rgba(34,197,94,0.24);
}
.progress-stage-card-head,
.progress-stage-card-kicker,
.progress-stage-card-mainline,
.progress-stage-card-meta {
  position: relative;
  z-index: 1;
}
.progress-stage-card-head {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.progress-stage-card-kicker {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.progress-stage-card-title {
  font-size: 11px;
  color: var(--text3);
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.progress-stage-card-status {
  font-size: 11px;
  line-height: 1;
  padding: 4px 7px;
  border-radius: 999px;
  color: var(--text2);
  background: var(--soft-fill-hover);
}
.progress-stage-card-mainline {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.progress-stage-card-main {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15px;
  font-weight: 800;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
.progress-stage-card-percent {
  font-size: 12px;
  font-weight: 700;
  color: var(--text2);
  font-variant-numeric: tabular-nums;
}
.progress-stage-card-primary .progress-stage-card-percent,
.progress-stage-card-primary .progress-stage-card-status {
  color: var(--orange-text);
}
.progress-stage-card-secondary .progress-stage-card-percent,
.progress-stage-card-secondary .progress-stage-card-status {
  color: var(--blue);
}
.progress-stage-card-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  font-size: 11px;
  color: var(--text2);
}
.progress-stage-card-meta span {
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.progress-stage-bar {
  position: relative;
  z-index: 1;
}
.progress-strip-sub {
  font-size: 11px;
  color: var(--text2);
  text-align: right;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
@keyframes progress-slide {
  0% { transform: translateX(-110%); }
  50% { transform: translateX(90%); }
  100% { transform: translateX(240%); }
}
/* 文件选择控件 */
.file-picker { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.file-chosen {
  flex: 1; display: flex; align-items: center; gap: 8px;
  background: var(--bg3); border: 1px solid var(--border); border-radius: 8px;
  padding: 8px 12px; cursor: pointer; transition: border-color 0.15s;
  min-width: 0;
}
.file-chosen:hover { border-color: var(--orange); }
.file-chosen.empty .f-label { color: var(--text3); }
.file-picker-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.f-ico { font-size: 15px; flex-shrink: 0; }
.f-label { flex: 1; font-size: 13px; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.f-clear { font-size: 12px; color: var(--text3); flex-shrink: 0; line-height: 1; }
.f-clear:hover { color: var(--red); }
.btn-pick {
  padding: 8px 14px; border-radius: 8px; border: 1px solid var(--border);
  background: var(--bg3); color: var(--text2); font-size: 12px; white-space: nowrap;
}
.btn-pick:hover { background: var(--orange-bg); color: var(--orange-text); border-color: var(--orange); }
.pdf-crop-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 2px;
}
.pdf-crop-status {
  font-size: 11px;
  color: var(--text3);
}
.pdf-crop-modal {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: rgba(0, 0, 0, 0.56);
}
.pdf-crop-dialog {
  width: min(1480px, calc(100vw - 48px));
  max-height: calc(100vh - 48px);
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--bg2);
  box-shadow: 0 24px 72px rgba(0, 0, 0, 0.42);
}
.pdf-crop-head {
  display: flex;
  justify-content: space-between;
  gap: 18px;
  align-items: flex-start;
}
.pdf-crop-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--text);
}
.pdf-crop-subtitle {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text3);
  line-height: 1.5;
}
.pdf-crop-close {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg3);
  color: var(--text2);
  font-size: 20px;
  line-height: 1;
}
.pdf-crop-close:hover { border-color: var(--orange); color: var(--orange-text); }
.pdf-crop-toolbar {
  display: grid;
  grid-template-columns: minmax(240px, 1fr) auto auto auto;
  gap: 12px;
  align-items: center;
}
.pdf-crop-page-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}
.pdf-crop-page-step {
  padding: 7px 10px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg3);
  color: var(--text2);
  font-size: 12px;
}
.pdf-crop-page-step:hover:not(:disabled) {
  color: var(--orange-text);
  border-color: var(--orange);
}
.pdf-crop-page-step:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.pdf-crop-page-current {
  min-width: 76px;
  font-size: 12px;
  color: var(--text2);
  text-align: center;
}
.pdf-crop-zoom-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}
.pdf-crop-zoom-range {
  width: 120px;
  accent-color: var(--orange);
}
.pdf-crop-zoom-value {
  min-width: 44px;
  font-size: 12px;
  color: var(--text2);
  text-align: right;
}
.pdf-crop-template-manager {
  display: grid;
  grid-template-columns: minmax(220px, 1fr) minmax(180px, 260px) auto auto auto;
  gap: 10px;
  align-items: center;
}
.pdf-crop-template-name {
  min-width: 0;
}
.run-sub-btn.danger {
  color: var(--red);
}
.run-sub-btn.danger:hover:not(:disabled) {
  border-color: rgba(248, 113, 113, 0.45);
  background: rgba(248, 113, 113, 0.1);
}
.pdf-crop-template-current,
.pdf-crop-selection-text {
  font-size: 12px;
  color: var(--text3);
}
.pdf-crop-error,
.pdf-crop-loading {
  min-height: 220px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px dashed var(--border);
  border-radius: 10px;
  color: var(--text3);
}
.pdf-crop-error { color: var(--red); }
.pdf-crop-error.compact {
  min-height: 0;
  justify-content: flex-start;
  padding: 8px 10px;
  border-style: solid;
}
.pdf-crop-workspace {
  min-height: 0;
  display: grid;
  grid-template-columns: 150px minmax(0, 1fr);
  gap: 14px;
}
.pdf-crop-workspace.no-pages {
  grid-template-columns: minmax(0, 1fr);
}
.pdf-crop-page-list {
  max-height: min(62vh, 760px);
  overflow: auto;
  padding: 8px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.03);
}
.pdf-crop-page-button {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
  padding: 8px;
  margin-bottom: 8px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--text3);
}
.pdf-crop-page-button:last-child { margin-bottom: 0; }
.pdf-crop-page-button img {
  width: 100%;
  max-height: 132px;
  object-fit: contain;
  border-radius: 6px;
  background: #fff;
}
.pdf-crop-page-button span {
  font-size: 12px;
}
.pdf-crop-page-button:hover,
.pdf-crop-page-button.active {
  border-color: var(--orange);
  color: var(--orange-text);
  background: rgba(255, 106, 41, 0.1);
}
.pdf-crop-stage {
  position: relative;
  min-width: 0;
  max-width: 100%;
  max-height: min(62vh, 760px);
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: #fff;
  user-select: none;
}
.pdf-crop-canvas {
  position: relative;
  display: inline-block;
  line-height: 0;
  cursor: crosshair;
}
.pdf-crop-preview {
  display: block;
  height: auto;
}
.pdf-crop-selection {
  position: absolute;
  border: 2px solid var(--orange);
  background: rgba(255, 106, 41, 0.16);
  box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.12);
  box-sizing: border-box;
  cursor: move;
  pointer-events: auto;
}
.pdf-crop-handle {
  position: absolute;
  width: 12px;
  height: 12px;
  border: 2px solid #fff;
  border-radius: 999px;
  background: var(--orange);
  box-shadow: 0 1px 6px rgba(0, 0, 0, 0.35);
}
.pdf-crop-handle.handle-nw { left: -7px; top: -7px; cursor: nwse-resize; }
.pdf-crop-handle.handle-n { left: 50%; top: -7px; transform: translateX(-50%); cursor: ns-resize; }
.pdf-crop-handle.handle-ne { right: -7px; top: -7px; cursor: nesw-resize; }
.pdf-crop-handle.handle-e { right: -7px; top: 50%; transform: translateY(-50%); cursor: ew-resize; }
.pdf-crop-handle.handle-se { right: -7px; bottom: -7px; cursor: nwse-resize; }
.pdf-crop-handle.handle-s { left: 50%; bottom: -7px; transform: translateX(-50%); cursor: ns-resize; }
.pdf-crop-handle.handle-sw { left: -7px; bottom: -7px; cursor: nesw-resize; }
.pdf-crop-handle.handle-w { left: -7px; top: 50%; transform: translateY(-50%); cursor: ew-resize; }
.pdf-crop-foot {
  display: flex;
  justify-content: space-between;
  gap: 14px;
  align-items: center;
}
.pdf-crop-buttons {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  flex-wrap: wrap;
}
@media (max-width: 760px) {
  .pdf-crop-modal { padding: 12px; }
  .pdf-crop-dialog {
    width: calc(100vw - 24px);
    max-height: calc(100vh - 24px);
  }
  .pdf-crop-toolbar,
  .pdf-crop-template-manager,
  .pdf-crop-foot {
    grid-template-columns: 1fr;
    display: flex;
    flex-direction: column;
    align-items: stretch;
  }
  .pdf-crop-workspace {
    grid-template-columns: 1fr;
  }
  .pdf-crop-page-list {
    max-height: none;
    display: flex;
    overflow-x: auto;
  }
  .pdf-crop-page-button {
    flex: 0 0 112px;
    margin-bottom: 0;
  }
}
.btn-template {
  padding: 8px 14px; border-radius: 8px; border: 1px solid rgba(255, 106, 41, 0.28);
  background: rgba(255, 106, 41, 0.1); color: var(--orange-text); font-size: 12px; font-weight: 600;
  white-space: nowrap;
}
.btn-template:hover { background: rgba(255, 106, 41, 0.16); border-color: rgba(255, 106, 41, 0.42); }
.btn-template:disabled { opacity: 0.45; cursor: not-allowed; }
.template-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 2px;
}
.template-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: rgba(255, 255, 255, 0.03);
}
.template-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.template-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.template-name {
  font-size: 12px;
  font-weight: 700;
  color: var(--text);
}
.template-ext,
.template-version {
  font-size: 10px;
  color: var(--text3);
  padding: 2px 6px;
  border-radius: 999px;
  background: var(--bg2);
  border: 1px solid var(--border);
  letter-spacing: 0.04em;
}
.template-desc {
  margin: 0;
  font-size: 11px;
  color: var(--text3);
  line-height: 1.45;
}
.excel-preview {
  display: flex; gap: 12px; align-items: center;
  padding: 5px 10px; background: rgba(74,222,128,0.07); border-radius: 6px;
}
.preview-count { font-size: 12px; color: var(--green); font-weight: 600; }
.preview-cols { font-size: 11px; color: var(--text3); }
.excel-loading { font-size: 12px; color: var(--text3); padding: 4px 0; }
.template-feedback { font-size: 12px; padding: 4px 0; }
.template-feedback.ok { color: var(--green); }
.template-feedback.err { color: var(--red); }
.image-file-list {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.param-quick-fill-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}
.param-quick-fill-chip {
  max-width: 100%;
  font-size: 11px;
  line-height: 1.35;
  color: var(--text2);
  padding: 5px 10px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--bg3);
  cursor: pointer;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.param-quick-fill-chip:hover {
  border-color: var(--orange);
  color: var(--text);
}
.image-file-chip {
  max-width: 100%;
  font-size: 11px;
  color: var(--text2);
  padding: 4px 8px;
  border-radius: 999px;
  background: var(--bg3);
  border: 1px solid var(--border);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (max-width: 1040px) {
  .ai-chain-tabs {
    grid-template-columns: repeat(3, minmax(220px, 1fr));
    overflow-x: auto;
  }
  .ai-chain-tab {
    min-width: 220px;
  }
  .ai-chain-result-row {
    grid-template-columns: 1fr 1fr;
  }
  .params-grid {
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  }
  .params-grid-shopee-bulk {
    grid-template-columns: repeat(6, minmax(0, 1fr));
  }

  .progress-strip {
    gap: 8px;
  }

  .progress-strip-head {
    flex-direction: column;
    align-items: flex-start;
  }

  .progress-strip-meta {
    justify-content: flex-start;
    text-align: left;
  }

  .progress-strip-sub {
    text-align: left;
    white-space: normal;
  }
}

@media (max-width: 900px) {
  .ai-chain-runner .runner-main-scroll {
    padding: 12px 12px 0;
  }
  .ai-chain-runner .runner-bottom-stack {
    padding: 12px;
  }
  .ai-chain-approval-panel,
  .ai-chain-result-panel {
    padding: 16px;
  }
  .ai-chain-approval-panel .ai-chain-panel-head,
  .ai-chain-result-panel .ai-chain-panel-head {
    margin: -16px -16px 0;
  }
  .params-grid-shopee-bulk {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .param-span-half,
  .param-span-third { grid-column: span 1; }
  .progress-stage-stack {
    grid-template-columns: minmax(0, 1fr);
  }
  .progress-stage-card-kicker,
  .progress-stage-card-mainline {
    flex-direction: column;
    align-items: flex-start;
  }
  .progress-strip-sub {
    text-align: left;
    white-space: normal;
  }
}

@media (max-width: 640px) {
  .ai-chain-tabs {
    padding: 8px 12px 0;
  }
  .ai-chain-tab {
    min-height: 68px;
    padding: 9px 10px 10px;
  }
  .ai-chain-panel-head {
    margin-left: -16px;
    margin-right: -16px;
  }
  .ai-chain-result-row {
    grid-template-columns: 1fr;
  }
  .params-grid-shopee-bulk { grid-template-columns: minmax(0, 1fr); }
}
</style>
