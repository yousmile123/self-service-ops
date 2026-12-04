<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">模板中心</div>
        <div class="page-subtitle">配置模板与巡检脚本统一管理 · 都是可复用的「命令 + 规则」资产</div>
      </div>
      <div class="toolbar">
        <el-radio-group v-model="mode" size="small" @change="onModeChange">
          <el-radio-button value="config">配置模板</el-radio-button>
          <el-radio-button value="script">巡检脚本</el-radio-button>
        </el-radio-group>
        <template v-if="mode === 'config'">
          <el-button @click="exportLibrary">导出模板库</el-button>
          <el-button @click="openCategoryManager">管理分组</el-button>
          <el-button type="primary" @click="openCreate">新增模板</el-button>
        </template>
        <el-button v-else type="primary" @click="openScriptForm()">新建巡检脚本</el-button>
      </div>
    </div>

    <template v-if="mode === 'config'">

    <!-- 分类 Tab -->
    <el-tabs v-model="activeCategory" @tab-change="onTabChange" class="tpl-tabs">
      <el-tab-pane v-for="c in categories" :key="c.key" :name="c.key">
        <template #label><span>{{ c.name }}</span><span class="muted">{{ categoryCount(c.key) }}</span></template>
      </el-tab-pane>
    </el-tabs>

    <!-- 导入模板分类：下载区 + 上传解析 -->
    <div v-if="activeCategory === 'import'" class="page-card" style="padding:18px;margin-bottom:12px">
      <div class="section-title">步骤 1 · 下载 Excel 模板</div>
      <div class="select-hint">选一个模板下载，按表头填写；带「设备名称 / 管理IP」的模板用于批量录入资源。</div>
      <div class="download-grid">
        <div class="download-card">
          <div class="d-title">设备批量导入模板</div>
          <div class="d-desc">含表头、示例行、数据字典与厂商/角色下拉校验。填写后用「Excel 导入」上传。</div>
          <el-button size="small" type="primary" plain @click="doDownload('/api/templates/download/device-import')">下载 Excel</el-button>
        </div>
        <div class="download-card">
          <div class="d-title">SNMP 批量配置清单</div>
          <div class="d-desc">设备+SNMP用户+认证/加密密码+网管IP，用于批量填写 SNMP 变量。</div>
          <el-button size="small" type="primary" plain @click="doDownload('/api/templates/download/config-checklist?category=snmp')">下载 Excel</el-button>
        </div>
        <div class="download-card">
          <div class="d-title">SSH 批量配置清单</div>
          <div class="d-desc">设备+管理员用户+密码+来源IP，用于批量填写 SSH 登录变量。</div>
          <el-button size="small" type="primary" plain @click="doDownload('/api/templates/download/config-checklist?category=ssh')">下载 Excel</el-button>
        </div>
      </div>

      <div class="section-title" style="margin-top:18px">步骤 2 · 上传填写好的 Excel（仅预览，不写入台账）</div>
      <div class="toolbar">
        <el-upload
          :auto-upload="false"
          :show-file-list="false"
          accept=".xlsx,.xls"
          :on-change="onUploadChange"
        >
          <el-button size="small">选择 Excel 文件</el-button>
        </el-upload>
        <el-button size="small" @click="parseDevice" :disabled="!uploadFile">解析设备导入表</el-button>
        <el-button size="small" @click="parseChecklist" :disabled="!uploadFile">解析配置清单</el-button>
        <span class="muted" v-if="uploadFile">{{ uploadFile.name }}</span>
      </div>
      <div v-if="parseResult" style="margin-top:10px">
        <div :class="parseResult.errors.length ? 'state-abnormal' : 'state-normal'" style="font-size:12px;margin-bottom:6px">
          有效 {{ parseResult.valid }} 行，错误 {{ parseResult.errors.length }} 项
        </div>
        <div v-if="parseResult.errors.length" class="code-block">
          <div v-for="(e,i) in parseResult.errors" :key="i">{{ e }}</div>
        </div>
        <el-table v-if="parseResult.rows.length" :data="parseResult.rows" size="small" max-height="220" style="margin-top:8px">
          <el-table-column v-for="(_, k) in parseResult.rows[0]" :key="k" :prop="String(k)" :label="String(k)" min-width="120" show-overflow-tooltip />
        </el-table>
      </div>
    </div>

    <el-row :gutter="12">
      <el-col :span="10">
        <div class="page-card" style="padding:16px">
          <div class="section-title">
            模板列表
            <span class="muted">{{ rows.length }} 个</span>
          </div>
          <div class="select-hint" style="margin-bottom:6px">所有模板都可自由删除（删除后不会自动恢复）；仅保留两个演示模板用于参考，不可删除。</div>
          <el-table :data="rows" size="small" highlight-current-row @current-change="selectRow" max-height="520">
            <el-table-column prop="name" label="模板名称" min-width="180">
              <template #default="{ row }">
                <span style="color:var(--primary)">{{ row.name }}</span>
                <el-tag v-if="row.protected" size="small" type="warning" effect="plain" style="margin-left:5px">演示 · 保留</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="vendor" label="厂商" width="72">
              <template #default="{ row }">{{ vendorLabel(row.vendor) }}</template>
            </el-table-column>
            <el-table-column prop="version" label="版本" width="60">
              <template #default="{ row }">v{{ row.version }}</template>
            </el-table-column>
            <el-table-column label="操作" width="245">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click.stop="openEdit(row)">编辑</el-button>
                <el-button link type="primary" size="small" @click.stop="downloadTemplate(row)">下载</el-button>
                <el-tooltip v-if="row.protected" content="演示模板用于展示变量与模板写法，不可删除" placement="top">
                  <span><el-button link type="danger" size="small" disabled>删除</el-button></span>
                </el-tooltip>
                <el-button v-else link type="danger" size="small" @click.stop="openDeleteTpl(row)">删除</el-button>
                <el-dropdown trigger="click" @command="cmd => moveTemplate(row, cmd)">
                  <el-button link type="primary" size="small" @click.stop>移动</el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item v-for="c in categories.filter(x => x.key !== row.category)" :key="c.key" :command="c.key">
                        移至：{{ c.name }}
                      </el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </el-col>
      <el-col :span="14">
        <div class="page-card" style="padding:16px" v-if="current">
          <div class="section-title">
            {{ current.name }}
            <span class="muted">{{ current.description }}</span>
          </div>

          <div v-if="activeCategory === 'import'">
            <div class="empty-hint">导入模板为 Excel 格式说明，请在上方下载区填写。</div>
          </div>
          <div v-else>
            <div class="section-title">
              变量字段
              <span class="muted">{{ currentFields.length }} 个，可自定义字段名与类型</span>
              <el-button link type="primary" size="small" style="margin-left:8px" @click="openEdit(current)">编辑字段</el-button>
            </div>
            <div v-if="currentFields.length" class="field-readonly">
              <div v-for="f in currentFields" :key="f.key" class="field-readonly-row">
                <span class="v-key">{{ f.key }}</span>
                <span class="v-title">{{ f.title || f.description || '自定义字段' }}</span>
                <el-tag size="small" effect="plain">{{ typeLabel(f.type) }}</el-tag>
                <el-tag v-if="f.required" size="small" type="warning" effect="plain">必填</el-tag>
                <span v-if="f.enumText" class="v-extra">选项：{{ f.enumText }}</span>
                <span v-if="f.defaultVal !== ''" class="v-extra">默认：{{ f.defaultVal }}</span>
              </div>
            </div>
            <div v-else class="empty-hint" style="padding:16px">该模板尚未定义变量，点「编辑字段」添加。</div>

            <div class="section-title">命令正文（Jinja2）</div>
            <div class="code-block">{{ current.body }}</div>
            <div v-if="current.rollback_body" class="section-title">回滚命令</div>
            <div v-if="current.rollback_body" class="code-block">{{ current.rollback_body }}</div>

            <div class="section-title">渲染预览</div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px">
              <el-input
                v-for="f in currentFields"
                :key="f.key"
                v-model="previewVars[f.key]"
                :placeholder="f.title || f.key"
                size="small"
                style="width:150px"
              />
            </div>
            <el-button size="small" @click="doPreview">渲染预览</el-button>
            <div v-if="previewResult" class="code-block" style="margin-top:10px">
              <div v-if="!previewResult.ok" class="state-abnormal">{{ previewResult.errors.join('; ') }}</div>
              <div v-else v-for="(c,i) in previewResult.commands" :key="i">{{ c }}</div>
            </div>
          </div>
        </div>
        <div class="empty-hint" v-else>选择一个模板查看详情与渲染预览</div>
      </el-col>
    </el-row>
    </template>

    <!-- 巡检脚本：本质就是模板（采集命令 + 判定规则），统一在这里维护 -->
    <template v-else>
      <div class="page-card" style="padding:16px">
        <div class="section-title" style="display:flex;align-items:center;gap:8px;margin-top:0">
          <span>巡检脚本</span>
          <span class="muted">{{ filteredScripts.length }} / {{ scripts.length }} 个</span>
          <span style="flex:1"></span>
          <el-input v-model="scriptKeyword" placeholder="搜索脚本名称" clearable size="small" style="width:180px" />
          <el-select v-model="scriptCategory" placeholder="全部分类" clearable size="small" style="width:120px">
            <el-option label="健康状态" value="health" />
            <el-option label="接口链路" value="interface" />
            <el-option label="合规检查" value="compliance" />
          </el-select>
        </div>
        <div class="select-hint" style="margin-bottom:8px">
          每个脚本 = 一组采集命令 + 一条判定规则。巡检中心第二步直接从这些脚本里勾选，无需在此之外再维护一份；
          内置脚本可改命令与规则，但不可改名或删除（重启会自动补回）。
        </div>
        <el-table :data="filteredScripts" size="small" max-height="560" row-key="id" v-loading="scriptLoading">
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="cmd-preview">
                <div class="cmd-line" v-for="(cmd, idx) in row.cmds" :key="idx">
                  <span class="cmd-no">{{ idx + 1 }}</span><code>{{ cmd }}</code>
                </div>
                <div class="judge-line">判定规则：{{ row.judge_desc }}</div>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="name" label="脚本名称" min-width="170">
            <template #default="{ row }">
              <span style="color:var(--primary)">{{ row.name }}</span>
              <el-tag v-if="row.builtin" size="small" type="info" effect="plain" style="margin-left:5px">内置</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="分类" width="100">
            <template #default="{ row }">
              <el-tag size="small" :type="scriptCatType(row.category)">{{ scriptCatLabel(row.category) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="厂商" width="80">
            <template #default="{ row }">{{ vendorLabel(row.vendor) }}</template>
          </el-table-column>
          <el-table-column prop="cmd_count" label="命令" width="70" />
          <el-table-column prop="judge_desc" label="判定规则" min-width="230" show-overflow-tooltip />
          <el-table-column prop="description" label="说明" min-width="190" show-overflow-tooltip />
          <el-table-column label="操作" width="130" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openScriptForm(row)">
                {{ row.builtin ? '改规则' : '编辑' }}
              </el-button>
              <el-tooltip v-if="row.builtin" content="内置脚本不可删除，重启会自动补回" placement="top">
                <span><el-button link type="danger" size="small" disabled>删除</el-button></span>
              </el-tooltip>
              <el-button v-else link type="danger" size="small" @click="removeScript(row)">删除</el-button>
            </template>
          </el-table-column>
          <template #empty>
            <el-empty description="还没有巡检脚本，点右上角「新建巡检脚本」创建" />
          </template>
        </el-table>
      </div>
    </template>

    <!-- 巡检脚本编辑抽屉 -->
    <el-drawer v-model="scriptDrawer" :title="scriptForm.id ? '编辑巡检脚本' : '新建巡检脚本'" size="620px">
      <el-form :model="scriptForm" label-position="top" size="small">
        <div class="select-hint" v-if="scriptForm.builtin">
          内置脚本：可修改采集命令与判定规则，但名称不可改、记录不可删除。
        </div>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="脚本名称" required>
              <el-input v-model="scriptForm.name" :disabled="scriptForm.builtin" placeholder="如：光模块收发光功率" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="分类">
              <el-select v-model="scriptForm.category" style="width:100%">
                <el-option label="健康状态" value="health" />
                <el-option label="接口链路" value="interface" />
                <el-option label="合规检查" value="compliance" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="适用厂商">
              <el-select v-model="scriptForm.vendor" style="width:100%">
                <el-option label="华为" value="huawei" />
                <el-option label="H3C" value="h3c" />
                <el-option label="通用" value="any" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="采集命令（一行一条，按顺序在同一 SSH 会话执行）" required>
          <el-input v-model="scriptForm.cmdsText" type="textarea" :rows="6"
                    placeholder="display interface transceiver&#10;display transceiver diagnosis" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="判定方式">
              <el-select v-model="scriptForm.judgeType" style="width:100%">
                <el-option label="仅采集（不判定）" value="" />
                <el-option label="阈值（百分比/数值）" value="threshold" />
                <el-option label="必须包含" value="presence" />
                <el-option label="禁止包含" value="absence" />
                <el-option label="接口 down 检查" value="status" />
                <el-option label="正则命中为正常" value="regex" />
                <el-option label="数值阈值（带正则提取）" value="number" />
              </el-select>
            </el-form-item>
          </el-col>
          <template v-if="['threshold', 'number'].includes(scriptForm.judgeType)">
            <el-col :span="8">
              <el-form-item label="关注阈值 (warn)">
                <el-input v-model="scriptForm.warn" placeholder="70" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="异常阈值 (critical)">
                <el-input v-model="scriptForm.critical" placeholder="85" />
              </el-form-item>
            </el-col>
          </template>
          <el-col v-else-if="['presence', 'absence', 'regex'].includes(scriptForm.judgeType)" :span="16">
            <el-form-item :label="scriptForm.judgeType === 'regex' ? '正则表达式（命中即正常）' : '期望包含的字符串'">
              <el-input v-model="scriptForm.expect" placeholder="如：stelnet server enable" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item v-if="['threshold', 'number'].includes(scriptForm.judgeType)"
                      label="提取正则（可选，第 1 个分组作为数值；留空则取回显中最大百分比）">
          <el-input v-model="scriptForm.pattern" placeholder="如：CPU utilization\s+:\s+(\d+)%" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="scriptForm.description" placeholder="这条脚本检查什么、异常时怎么处理" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="scriptDrawer = false">取消</el-button>
        <el-button type="primary" @click="saveScript">保存</el-button>
      </template>
    </el-drawer>

    <!-- 新增/编辑抽屉 -->
    <el-drawer v-model="drawer" :title="editing ? '编辑模板' : '新增模板'" size="720px">
      <el-form :model="form" label-position="top" size="small">
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="模板名称"><el-input v-model="form.name" placeholder="如：VLAN 批量开局" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="分类">
            <el-select v-model="form.category" style="width:100%">
              <el-option v-for="c in categories" :key="c.key" :label="c.name" :value="c.key" />
            </el-select>
          </el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="适用厂商">
            <el-select v-model="form.vendor" style="width:100%" filterable allow-create default-first-option placeholder="选择或输入自定义厂商">
              <el-option label="华为" value="huawei" /><el-option label="H3C" value="h3c" /><el-option label="通用" value="all" />
            </el-select>
          </el-form-item></el-col>
          <el-col :span="12"><el-form-item label="角色"><el-input v-model="form.role" placeholder="all / core / agg / access" /></el-form-item></el-col>
        </el-row>
        <el-form-item label="描述"><el-input v-model="form.description" placeholder="这个模板解决什么问题" /></el-form-item>

        <div class="section-title">
          变量字段（可视化定义）
          <span class="muted">字段名对应 Jinja2 双大括号变量</span>
        </div>
        <div class="select-hint">可自定义字段名、显示名、类型、必填、默认值、下拉选项与正则校验；修改后自动同步到下方 JSON Schema。</div>
        <div class="field-editor">
          <div class="field-head">
            <span>变量名</span><span>显示名</span><span>类型</span><span>必填</span><span>默认值</span><span style="flex:1">选项 / 校验</span><span></span>
          </div>
          <div v-for="(f, i) in fieldRows" :key="i" class="field-row">
            <el-input v-model="f.key" placeholder="vlan_id" :class="{ 'field-invalid': !validKey(f.key) }" />
            <el-input v-model="f.title" placeholder="VLAN ID" />
            <el-select v-model="f.type">
              <el-option label="文本" value="string" /><el-option label="整数" value="integer" />
              <el-option label="数字" value="number" /><el-option label="布尔" value="boolean" />
            </el-select>
            <el-switch v-model="f.required" />
            <el-input v-model="f.defaultVal" :placeholder="f.type === 'boolean' ? 'true / false' : '可选'" :disabled="f.type === 'boolean'" />
            <el-input v-model="f.enumText" placeholder="选项用逗号分隔；正则可填 ^[A-Z]+$" :disabled="f.type === 'boolean'" />
            <el-button link type="danger" :icon="Delete" @click="removeField(i)" />
          </div>
          <div v-if="!fieldRows.length" class="field-empty">还没有变量字段，点下面按钮添加，或从命令正文自动识别。</div>
          <div class="field-actions">
            <el-button size="small" @click="addField">+ 添加字段</el-button>
            <el-button size="small" @click="detectFields">从命令正文识别变量</el-button>
            <span class="muted">{{ fieldRows.length }} 个字段</span>
          </div>
        </div>

        <el-form-item label="变量定义 JSON Schema（可粘贴导入，失焦后同步到上方字段）">
          <el-input v-model="schemaText" type="textarea" :rows="5" class="code-block" @input="onSchemaInput" @blur="syncFieldsFromSchema" />
        </el-form-item>
        <el-form-item label="命令正文（Jinja2）">
          <el-input v-model="form.body" type="textarea" :rows="9" class="code-block" placeholder="system-view&#10;vlan batch {{ vlan_id }}" />
        </el-form-item>
        <el-form-item label="回滚命令正文（可选）">
          <el-input v-model="form.rollback_body" type="textarea" :rows="4" class="code-block" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="drawer = false">取消</el-button>
        <el-button type="primary" @click="save">保存（内容变更自动升版本）</el-button>
      </template>
    </el-drawer>

    <!-- 分组管理 -->
    <el-dialog v-model="catManagerVisible" title="模板分组管理" width="760px">
      <div class="section-title">新建分组</div>
      <div class="select-hint">内置分组可重命名但不可删除；自定义分组删除时，组内模板会转移到指定分组。</div>
      <el-form :inline="true" size="small" style="margin-bottom:6px">
        <el-form-item label="分组名称">
          <el-input v-model="newCat.name" placeholder="如：巡检模板" style="width:170px" />
        </el-form-item>
        <el-form-item label="标识（可选）">
          <el-input v-model="newCat.key" placeholder="留空自动生成" style="width:150px" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="newCat.description" placeholder="分组用途" style="width:190px" />
        </el-form-item>
        <el-form-item><el-button type="primary" @click="createCat">新建分组</el-button></el-form-item>
      </el-form>
      <div class="section-title">分组列表</div>
      <el-table :data="categories" size="small" max-height="350">
        <el-table-column prop="name" label="分组名称" min-width="140" />
        <el-table-column prop="key" label="标识" width="110" />
        <el-table-column prop="desc" label="说明" min-width="180" />
        <el-table-column prop="count" label="模板数" width="80" />
        <el-table-column label="类型" width="85">
          <template #default="{ row }">
            <el-tag :type="row.builtin ? 'info' : 'success'" size="small" effect="plain">
              {{ row.builtin ? '内置' : '自定义' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openRename(row)">重命名</el-button>
            <el-button v-if="!row.builtin" link type="danger" size="small" @click="openDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer><el-button @click="catManagerVisible = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="renameVisible" title="重命名分组" width="440px" append-to-body>
      <div class="select-hint">只改显示名称，分组标识不变，已归入的模板不受影响。</div>
      <el-input v-model="renameName" placeholder="输入新的分组名称" @keyup.enter="doRename" />
      <template #footer>
        <el-button @click="renameVisible = false">取消</el-button>
        <el-button type="primary" @click="doRename">保存</el-button>
      </template>
    </el-dialog>

    <!-- 删除模板 -->
    <el-dialog v-model="tplDeleteVisible" title="删除模板" width="460px" append-to-body>
      <div v-if="deletingTpl">
        <div>确定删除模板「{{ deletingTpl.name }}」？</div>
        <div class="select-hint" style="margin-top:8px">
          删除后不再出现在模板中心和下发向导，也不会自动恢复；历史作业记录仍可正常查看。
        </div>
      </div>
      <template #footer>
        <el-button @click="tplDeleteVisible = false">取消</el-button>
        <el-button type="danger" @click="doDeleteTpl">确认删除</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="deleteVisible" title="删除分组" width="460px" append-to-body>
      <div v-if="deletingCat">
        <div>确定删除分组「{{ deletingCat.name }}」？</div>
        <div class="select-hint" style="margin:8px 0">
          组内有 {{ deletingCat.count }} 个模板，将转移到：
        </div>
        <el-select v-model="deleteTarget" style="width:100%" placeholder="选择转移目标分组">
          <el-option v-for="c in categories.filter(x => x.key !== deletingCat.key)" :key="c.key"
                     :label="c.name" :value="c.key" />
        </el-select>
      </div>
      <template #footer>
        <el-button @click="deleteVisible = false">取消</el-button>
        <el-button type="danger" @click="doDelete">删除并转移</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, watch, nextTick, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { Delete } from '@element-plus/icons-vue'
import { api } from '../api'

type FieldType = 'string' | 'integer' | 'number' | 'boolean'
interface FieldRow {
  key: string
  title: string
  type: FieldType
  required: boolean
  defaultVal: string
  enumText: string
  pattern: string
  description: string
}

const categories = ref<any[]>([])
const activeCategory = ref('config')
const catManagerVisible = ref(false)
const newCat = reactive({ name: '', key: '', description: '' })
const renameVisible = ref(false)
const renameName = ref('')
const renamingCat = ref<any>(null)
const tplDeleteVisible = ref(false)
const deletingTpl = ref<any>(null)
const deleteVisible = ref(false)
const deletingCat = ref<any>(null)
const deleteTarget = ref('config')
const rows = ref<any[]>([])
const current = ref<any>(null)
const previewVars = ref<Record<string, string>>({})
const previewResult = ref<any>(null)
const drawer = ref(false)
const editing = ref(false)
const editId = ref<number | null>(null)
const schemaText = ref('{}')
const form = reactive({ name: '', category: 'config', vendor: 'huawei', role: 'access', body: '', rollback_body: '', description: '' })
const fieldRows = ref<FieldRow[]>([])
const schemaDirty = ref(false)
let loadingSchema = false

// 上传解析
import type { UploadRawFile } from 'element-plus'
const uploadFile = ref<UploadRawFile | null>(null)
const parseResult = ref<any>(null)

function validKey(key: string) { return /^[A-Za-z_][A-Za-z0-9_]*$/.test(key.trim()) }
function typeLabel(t: FieldType) {
  return ({ string: '文本', integer: '整数', number: '数字', boolean: '布尔' } as Record<string, string>)[t] || t
}
function normalizeType(t: any): FieldType {
  return ['integer', 'number', 'boolean'].includes(t) ? t : 'string'
}
function rowsFromSchema(schema: any): FieldRow[] {
  const props = schema?.properties || {}
  const required: string[] = Array.isArray(schema?.required) ? schema.required : []
  return Object.entries(props).map(([key, raw]) => {
    const spec: any = raw || {}
    return {
      key,
      title: spec.title || '',
      type: normalizeType(spec.type),
      required: required.includes(key),
      defaultVal: spec.default === undefined || spec.default === null ? '' : String(spec.default),
      enumText: Array.isArray(spec.enum) ? spec.enum.map(String).join(', ') : '',
      pattern: spec.pattern || '',
      description: spec.description || '',
    }
  })
}
function schemaFromRows(): any {
  const properties: Record<string, any> = {}
  const required: string[] = []
  for (const row of fieldRows.value) {
    const key = row.key.trim()
    if (!key) continue
    const spec: any = { type: row.type }
    if (row.title.trim()) spec.title = row.title.trim()
    if (row.description.trim()) spec.description = row.description.trim()
    if (row.defaultVal !== '') {
      spec.default = row.type === 'boolean'
        ? row.defaultVal === 'true'
        : (row.type === 'integer' || row.type === 'number' ? Number(row.defaultVal) : row.defaultVal)
    }
    const options = row.enumText.split(/[,，]/).map(x => x.trim()).filter(Boolean)
    if (options.length) spec.enum = row.type === 'integer' || row.type === 'number' ? options.map(Number) : options
    if (row.pattern.trim()) spec.pattern = row.pattern.trim()
    properties[key] = spec
    if (row.required) required.push(key)
  }
  return { type: 'object', required, properties }
}
function onSchemaInput() { schemaDirty.value = true }
function syncFieldsFromSchema() {
  if (!schemaDirty.value) return
  let parsed: any
  try { parsed = JSON.parse(schemaText.value) }
  catch { ElMessage.error('JSON Schema 格式错误，已保留原文'); return }
  loadingSchema = true
  fieldRows.value = rowsFromSchema(parsed)
  schemaText.value = JSON.stringify(parsed, null, 2)
  schemaDirty.value = false
  nextTick(() => { loadingSchema = false })
}
watch(fieldRows, () => {
  if (loadingSchema) return
  schemaText.value = JSON.stringify(schemaFromRows(), null, 2)
  schemaDirty.value = false
}, { deep: true })

function emptyField(key = ''): FieldRow {
  return { key, title: '', type: 'string', required: false, defaultVal: '', enumText: '', pattern: '', description: '' }
}
function addField() {
  let n = fieldRows.value.length + 1
  while (fieldRows.value.some(f => f.key === `field${n}`)) n++
  fieldRows.value.push(emptyField(`field${n}`))
}
function removeField(i: number) { fieldRows.value.splice(i, 1) }
function detectFields() {
  const text = `${form.body}\n${form.rollback_body}`
  const names = Array.from(new Set(
    Array.from(text.matchAll(/\{\{\s*([A-Za-z_][A-Za-z0-9_]*)/g)).map(m => m[1])
  ))
  let added = 0
  for (const name of names) {
    if (!fieldRows.value.some(f => f.key === name)) { fieldRows.value.push(emptyField(name)); added++ }
  }
  ElMessage.success(added ? `识别到 ${names.length} 个变量，新增 ${added} 个字段` : `正文中的 ${names.length} 个变量都已定义`)
}
function validateFields(): boolean {
  const seen = new Set<string>()
  for (const f of fieldRows.value) {
    const key = f.key.trim()
    if (!validKey(key)) { ElMessage.error(`变量名「${key || '空'}」不合法：需以字母或下划线开头，只能含字母数字下划线`); return false }
    if (seen.has(key)) { ElMessage.error(`变量名 ${key} 重复`); return false }
    seen.add(key)
    if (f.pattern.trim()) {
      try { new RegExp(f.pattern) } catch { ElMessage.error(`变量 ${key} 的正则表达式不合法`); return false }
    }
    if ((f.type === 'integer' || f.type === 'number') && f.defaultVal !== '' && Number.isNaN(Number(f.defaultVal))) {
      ElMessage.error(`变量 ${key} 的默认值不是有效数字`); return false
    }
  }
  return true
}

const currentFields = computed<FieldRow[]>(() => current.value ? rowsFromSchema(current.value.schema) : [])
function categoryCount(key: string) { return categories.value.find(c => c.key === key)?.count ?? 0 }
function vendorLabel(v: string) { return v === 'huawei' ? '华为' : v === 'h3c' ? 'H3C' : '通用' }

async function loadCategories() {
  categories.value = await api.get('/api/templates/categories')
}

// ---- 模板分组管理 ----
function openCategoryManager() { catManagerVisible.value = true }
async function createCat() {
  if (!newCat.name.trim()) { ElMessage.warning('请填写分组名称'); return }
  await api.post('/api/templates/categories', { ...newCat })
  ElMessage.success('分组已创建')
  Object.assign(newCat, { name: '', key: '', description: '' })
  await loadCategories()
}
function openRename(row: any) {
  renamingCat.value = row
  renameName.value = row.name
  renameVisible.value = true
}
async function doRename() {
  if (!renameName.value.trim() || !renamingCat.value) { ElMessage.warning('请填写新的分组名称'); return }
  await api.put(`/api/templates/categories/${renamingCat.value.id}`, { name: renameName.value.trim() })
  ElMessage.success('分组已重命名')
  renameVisible.value = false
  await loadCategories()
}
function openDelete(row: any) {
  deletingCat.value = row
  deleteTarget.value = 'config'
  deleteVisible.value = true
}
async function doDelete() {
  if (!deletingCat.value) return
  if (!deleteTarget.value) { ElMessage.warning('请选择模板转移目标分组'); return }
  const removedKey = deletingCat.value.key
  await api.delete(`/api/templates/categories/${deletingCat.value.id}?move_to=${encodeURIComponent(deleteTarget.value)}`)
  ElMessage.success('分组已删除，组内模板已转移')
  deleteVisible.value = false
  if (activeCategory.value === removedKey) activeCategory.value = 'config'
  await loadCategories()
  await load()
}
function openDeleteTpl(row: any) {
  deletingTpl.value = row
  tplDeleteVisible.value = true
}
async function moveTemplate(row: any, key: string) {
  if (!key || key === row.category) return
  await api.put(`/api/templates/${row.id}`, { ...row, category: key })
  ElMessage.success(`已移至分组：${categories.value.find(c => c.key === key)?.name || key}`)
  await loadCategories()
  await load()
}
async function doDeleteTpl() {
  if (!deletingTpl.value) return
  const id = deletingTpl.value.id
  await api.delete(`/api/templates/${id}`)
  ElMessage.success('模板已删除')
  tplDeleteVisible.value = false
  if (current.value?.id === id) current.value = null
  deletingTpl.value = null
  await loadCategories()
  await load()
}
async function load() {
  rows.value = await api.get(`/api/templates?category=${activeCategory.value}`)
  current.value = null
  if (rows.value.length) selectRow(rows.value[0])
}
function onTabChange() { load() }
function selectRow(row: any) {
  current.value = row
  previewVars.value = {}
  for (const f of rowsFromSchema(row.schema)) previewVars.value[f.key] = f.defaultVal
  previewResult.value = null
}
function openCreate() {
  editing.value = false; editId.value = null
  Object.assign(form, { name: '', category: activeCategory.value === 'import' ? 'config' : activeCategory.value, vendor: 'huawei', role: 'access', body: '', rollback_body: '', description: '' })
  loadingSchema = true
  fieldRows.value = []
  schemaText.value = JSON.stringify(schemaFromRows(), null, 2)
  schemaDirty.value = false
  nextTick(() => { loadingSchema = false })
  drawer.value = true
}
function openEdit(row: any) {
  editing.value = true; editId.value = row.id
  Object.assign(form, { name: row.name, category: row.category, vendor: row.vendor, role: row.role, body: row.body,
    rollback_body: row.rollback_body || '', description: row.description })
  loadingSchema = true
  fieldRows.value = rowsFromSchema(row.schema)
  schemaText.value = JSON.stringify(row.schema || {}, null, 2)
  schemaDirty.value = false
  nextTick(() => { loadingSchema = false })
  drawer.value = true
}
async function save() {
  if (!form.name?.trim()) { ElMessage.warning('请填写模板名称'); return }
  let schema: any
  if (schemaDirty.value) {
    syncFieldsFromSchema()
    try { schema = JSON.parse(schemaText.value) } catch { ElMessage.error('JSON Schema 格式错误'); return }
  } else {
    if (!validateFields()) return
    schema = schemaFromRows()
    schemaText.value = JSON.stringify(schema, null, 2)
  }
  if (!validateFields()) return
  const payload = { ...form, schema }
  if (editing.value && editId.value) {
    await api.put(`/api/templates/${editId.value}`, payload)
    ElMessage.success('模板已保存')
  } else {
    await api.post('/api/templates', payload)
    ElMessage.success('模板已创建')
  }
  drawer.value = false; current.value = null
  await loadCategories()
  await load()
}
async function doPreview() {
  if (!current.value) return
  previewResult.value = await api.post(`/api/templates/${current.value.id}/preview`, { variables: previewVars.value })
}
async function doDownload(url: string) {
  try { await api.download(url); ElMessage.success('下载已开始') }
  catch (e: any) { ElMessage.error(e.message) }
}
async function downloadTemplate(row: any) {
  // 单个模板导出：直接生成 JSON 文本文件下载（浏览器端）
  const blob = new Blob([JSON.stringify(row, null, 2)], { type: 'application/json' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `${row.name}.json`
  a.click()
  URL.revokeObjectURL(a.href)
}
async function exportLibrary() {
  try { await api.download('/api/templates/export'); ElMessage.success('导出已开始') }
  catch (e: any) { ElMessage.error(e.message) }
}
function onUploadChange(file: UploadRawFile) { uploadFile.value = file; parseResult.value = null }
async function parseDevice() {
  if (!uploadFile.value) return
  parseResult.value = await api.upload('/api/templates/parse/device-import', uploadFile.value)
}
async function parseChecklist() {
  if (!uploadFile.value) return
  parseResult.value = await api.upload('/api/templates/parse/config-checklist', uploadFile.value)
}
// ---- 巡检脚本（与配置模板同属「命令 + 规则」资产）----
const route = useRoute()
const router = useRouter()
const mode = ref<'config' | 'script'>('config')
const scripts = ref<any[]>([])
const scriptLoading = ref(false)
const scriptKeyword = ref('')
const scriptCategory = ref('')
const scriptDrawer = ref(false)
const scriptForm = ref<any>(blankScript())

function blankScript() {
  return {
    id: null as number | null, name: '', category: 'health', vendor: 'huawei', builtin: false,
    cmdsText: '', judgeType: '', warn: '70', critical: '85',
    expect: '', pattern: '', description: '',
  }
}
function scriptCatLabel(c: string) {
  return { health: '健康状态', interface: '接口链路', compliance: '合规检查' }[c as 'health'] || c
}
function scriptCatType(c: string) {
  return ({ health: 'primary', interface: 'warning', compliance: 'success' } as Record<string, string>)[c] || 'info'
}
const filteredScripts = computed(() => {
  const kw = scriptKeyword.value.trim().toLowerCase()
  return scripts.value.filter(s => {
    if (scriptCategory.value && s.category !== scriptCategory.value) return false
    if (kw && !String(s.name).toLowerCase().includes(kw)) return false
    return true
  })
})

async function loadScripts() {
  scriptLoading.value = true
  try { scripts.value = await api.get('/api/inspect/items') }
  finally { scriptLoading.value = false }
}
function onModeChange(v: string) {
  router.replace({ query: v === 'script' ? { mode: 'script' } : {} })
  if (v === 'script') loadScripts()
  else if (!rows.value.length) load()
}
function openScriptForm(row?: any) {
  if (!row) { scriptForm.value = blankScript(); scriptDrawer.value = true; return }
  const jr = row.judge_rule || {}
  scriptForm.value = {
    id: row.id, name: row.name, category: row.category, vendor: row.vendor,
    builtin: !!row.builtin,
    cmdsText: (row.cmds || []).join('\n'),
    judgeType: jr.type || '',
    warn: String(jr.warn ?? 70), critical: String(jr.critical ?? 85),
    expect: jr.expect || '', pattern: jr.pattern || '',
    description: row.description || '',
  }
  scriptDrawer.value = true
}
function buildJudgeRule() {
  const f = scriptForm.value
  const t = f.judgeType
  if (!t) return {}
  if (t === 'threshold' || t === 'number') {
    const rule: any = { type: t, warn: Number(f.warn) || 0, critical: Number(f.critical) || 0 }
    if (f.pattern?.trim()) rule.pattern = f.pattern.trim()
    return rule
  }
  if (t === 'presence' || t === 'absence' || t === 'regex') {
    return { type: t, expect: f.expect || '' }
  }
  return { type: t }
}
async function saveScript() {
  const f = scriptForm.value
  if (!f.name?.trim()) { ElMessage.warning('请填写脚本名称'); return }
  const cmds = String(f.cmdsText || '').split('\n').map((s: string) => s.trim()).filter(Boolean)
  if (!cmds.length) { ElMessage.warning('至少填写一条采集命令'); return }
  const judge = buildJudgeRule()
  if (['presence', 'absence', 'regex'].includes(judge.type) && !judge.expect) {
    ElMessage.warning('该判定方式需要填写期望字符串/正则'); return
  }
  const payload = {
    name: f.name.trim(), category: f.category, vendor: f.vendor,
    cmds, parse_rule: {}, judge_rule: judge, description: f.description || '',
  }
  if (f.id) await api.put(`/api/inspect/items/${f.id}`, payload)
  else await api.post('/api/inspect/items', payload)
  ElMessage.success(f.id ? '巡检脚本已保存' : '巡检脚本已创建')
  scriptDrawer.value = false
  await loadScripts()
}
async function removeScript(row: any) {
  await ElMessageBox.confirm(
    `确认删除巡检脚本「${row.name}」？已执行的巡检结果会保留。`, '删除巡检脚本',
    { type: 'warning', confirmButtonText: '确认删除' },
  )
  await api.delete(`/api/inspect/items/${row.id}`)
  ElMessage.success('巡检脚本已删除')
  await loadScripts()
}

onMounted(async () => {
  if (route.query.mode === 'script') mode.value = 'script'
  await loadCategories()
  if (mode.value === 'script') await loadScripts()
  else await load()
})
</script>
