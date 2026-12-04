<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">资源管理</div>
        <div class="page-subtitle">设备与分组的唯一台账 · 支持单台录入与 Excel 批量纳管</div>
      </div>
      <div class="toolbar">
        <el-button :icon="Tickets" @click="openRecords()">采集记录</el-button>
        <el-button :icon="Refresh" :loading="batchCollecting" @click="rediscoverAll">批量采集</el-button>
        <el-button :icon="Download" @click="downloadImportTemplate">下载导入模板</el-button>
        <el-button :icon="Download" @click="exportAssets">导出台账</el-button>
        <el-button :icon="Upload" @click="openImport">批量导入</el-button>
        <el-button type="primary" :icon="Plus" @click="openCreate">新增设备</el-button>
      </div>
    </div>

    <!-- 模拟驱动必须显性告警：否则"采集成功但名字对不上"会被误当成平台 Bug -->
    <el-alert v-if="store.driverMode === 'mock'" type="warning" :closable="false" show-icon
              style="margin-bottom:12px"
              title="当前为模拟驱动（DRIVER_MODE=mock），采集不会连接真实设备">
      <template #default>
        设备名 / 型号 / 版本 / 序列号由平台模拟生成，<b>不是设备真实信息</b>，也不会写入台账。
        要采集设备真实 sysname，请在 <code>.env</code> 中把 <code>DRIVER_MODE</code> 改为 <code>ssh</code> 后重启服务。
      </template>
    </el-alert>

    <!-- 快速上手：把常用操作显式告诉用户 -->
    <div v-if="showQuickstart" class="quickstart">
      <button class="quickstart-close" @click="showQuickstart = false">收起引导</button>
      <div class="quickstart-step" @click="downloadImportTemplate">
        <div class="step-no">1</div>
        <div class="step-main">
          <div class="step-title">下载标准模板</div>
          <div class="step-desc">含设备属性与 SSH 登录账号/密码列，填写即纳管</div>
        </div>
        <el-icon class="step-go"><Right /></el-icon>
      </div>
      <div class="quickstart-step" @click="openImport">
        <div class="step-no">2</div>
        <div class="step-main">
          <div class="step-title">填写并上传，解析预览</div>
          <div class="step-desc">先预览校验结果，确认无误才写入台账</div>
        </div>
        <el-icon class="step-go"><Right /></el-icon>
      </div>
      <div class="quickstart-step" @click="openCreate">
        <div class="step-no">3</div>
        <div class="step-main">
          <div class="step-title">只需一台？直接新增</div>
          <div class="step-desc">填写设备名、管理 IP 与 SSH 账号密码即可纳管</div>
        </div>
        <el-icon class="step-go"><Right /></el-icon>
      </div>
    </div>

    <div class="kpi-row" style="grid-template-columns:repeat(4,1fr)">
      <div class="kpi-card">
        <div class="k-head"><span class="k-label">设备总数</span><el-icon class="k-icon"><Monitor /></el-icon></div>
        <div class="k-value">{{ stats.total || 0 }}</div>
        <div class="k-sub">华为 {{ stats.huawei || 0 }} · H3C {{ stats.h3c || 0 }} · 其他 {{ stats.other || 0 }}</div>
      </div>
      <div class="kpi-card kpi-click" @click="filterBy('online')">
        <div class="k-head"><span class="k-label">在线设备</span><el-icon class="k-icon"><CircleCheck /></el-icon></div>
        <div class="k-value state-normal">{{ stats.online || 0 }}</div>
        <div class="k-sub">在线率 {{ stats.online_rate || 0 }}% · 未检测 {{ stats.unknown || 0 }}</div>
      </div>
      <div class="kpi-card kpi-click" @click="filterBy('problem')">
        <div class="k-head"><span class="k-label">待处理异常</span><el-icon class="k-icon"><Warning /></el-icon></div>
        <div class="k-value" :class="stats.problem ? 'state-abnormal' : 'state-normal'">{{ stats.problem || 0 }}</div>
        <div class="k-sub">连接失败 {{ stats.offline || 0 }} · 采集异常 {{ stats.error || 0 }}</div>
      </div>
      <div class="kpi-card">
        <div class="k-head"><span class="k-label">配置备份覆盖</span><el-icon class="k-icon"><Files /></el-icon></div>
        <div class="k-value" :class="stats.never_backed ? 'state-attention' : 'state-normal'">{{ stats.backup_rate || 0 }}%</div>
        <div class="k-sub">已备份 {{ stats.backed_up || 0 }} · 未备份 {{ stats.never_backed || 0 }}</div>
      </div>
    </div>

    <div class="page-card" style="padding:16px">
      <div class="toolbar" style="margin-bottom:14px">
        <el-input v-model="keyword" placeholder="搜索设备名 / 管理 IP / 序列号 / 资产编号" clearable style="width:280px"
                  :prefix-icon="Search" @keyup.enter="load" @clear="load" />
        <el-select v-model="statusFilter" placeholder="全部状态" clearable style="width:150px" @change="load">
          <el-option label="在线" value="online" />
          <el-option label="待处理（失败+异常）" value="problem" />
          <el-option label="连接失败" value="offline" />
          <el-option label="采集异常" value="error" />
          <el-option label="未检测" value="unknown" />
        </el-select>
        <el-select v-model="groupId" placeholder="全部分组" clearable style="width:150px" @change="load">
          <el-option v-for="g in groups" :key="g.id" :label="g.name" :value="g.id" />
        </el-select>
        <el-button :icon="Search" @click="load">查询</el-button>
        <span style="flex:1"></span>
        <span class="muted" style="margin-right:0">共 {{ total }} 台设备</span>
        <el-tooltip content="刷新列表" placement="top">
          <el-button :icon="Refresh" circle @click="load" />
        </el-tooltip>
      </div>

      <el-table :data="rows" size="small" v-loading="loading" style="width:100%"
                @row-dblclick="openEdit">
        <el-table-column prop="name" label="设备名 / 角色" width="176" fixed>
          <template #default="{ row }">
            <div class="cell-main" style="color:var(--primary);font-weight:600">{{ row.name }}</div>
            <div v-if="!row.credential_username" class="cell-sub state-attention">未配置凭证</div>
            <div v-else class="cell-sub">{{ roleLabel(row.role) }}<template v-if="row.asset_no"> · 资产 {{ row.asset_no }}</template></div>
          </template>
        </el-table-column>
        <el-table-column prop="mgmt_ip" label="管理 IP" width="116" />
        <el-table-column prop="vendor" label="厂商" width="64">
          <template #default="{ row }">
            <el-tag size="small" effect="plain" :type="row.vendor === 'huawei' ? '' : 'warning'">{{ vendorLabel(row.vendor) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="型号 / 版本" width="158" show-overflow-tooltip>
          <template #default="{ row }">
            <div class="cell-main">{{ row.model || '未获取' }}</div>
            <div class="cell-sub">{{ row.version ? 'V' + row.version.replace(/^V/i, '') : '—' }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="serial" label="序列号" width="120" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.serial">{{ row.serial }}</span>
            <span v-else class="muted" style="margin-left:0">未获取</span>
          </template>
        </el-table-column>
        <el-table-column label="配置备份" width="100">
          <template #default="{ row }">
            <template v-if="row.backup_at">
              <div class="cell-main">{{ row.backup_at.slice(5, 16) }}</div>
              <div class="cell-sub">{{ row.backup_size }} 字符</div>
            </template>
            <el-tag v-else size="small" type="info" effect="plain">未备份</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="online" label="连接状态" width="118">
          <template #default="{ row }">
            <el-tooltip placement="top" :disabled="!row.last_error && !row.last_check_at" effect="dark">
              <template #content>
                <div v-if="row.last_error" style="max-width:340px;white-space:normal;word-break:break-all">
                  <div style="font-weight:600;margin-bottom:4px">失败原因</div>
                  {{ row.last_error }}
                </div>
                <div v-if="row.last_check_at">检测时间：{{ row.last_check_at }}</div>
                <div v-if="!row.last_error && !row.last_check_at">尚未进行连接检测</div>
              </template>
              <div class="conn-cell">
                <StatusTag :status="row.online" />
              </div>
            </el-tooltip>
            <div v-if="row.last_check_at" class="cell-sub">{{ row.last_check_at.slice(5, 16) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="272" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="row.managed" link type="warning" size="small" :loading="testingRow === row.id" @click="testConnection(row)">测试连接</el-button>
            <el-button v-if="row.managed" link type="success" size="small" :loading="rediscovering === row.id" @click="rediscover(row)">重新采集</el-button>
            <el-button link type="info" size="small" @click="openRecords(row)">记录</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="台账中还没有设备，先下载模板批量导入，或手动新增一台">
            <el-button type="primary" :icon="Plus" @click="openCreate">新增设备</el-button>
            <el-button :icon="Upload" @click="openImport">批量导入</el-button>
            <el-button :icon="Download" @click="downloadImportTemplate">下载模板</el-button>
          </el-empty>
        </template>
      </el-table>
      <el-pagination v-model:current-page="page" v-model:page-size="size" :total="total"
                     :page-sizes="[10, 20, 50, 100]" layout="total, sizes, prev, pager, next"
                     @change="load" />
    </div>

    <!-- 新增/编辑弹窗：居中显示，按信息类别分组 -->
    <el-dialog v-model="drawer" :title="editing ? '编辑设备' : '新增设备'" width="640px" top="5vh" destroy-on-close
               :close-on-click-modal="false">
      <el-form :model="form" label-position="top" size="small" style="max-height:70vh;overflow-y:auto;padding-right:6px">
        <div class="form-section">基础信息</div>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="设备名 *"><el-input v-model="form.name" placeholder="如 SW-CORE-01" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="管理 IP *"><el-input v-model="form.mgmt_ip" placeholder="如 10.0.0.11" /></el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="厂商">
            <el-select v-model="form.vendor" style="width:100%" filterable allow-create default-first-option placeholder="选择或输入自定义厂商">
              <el-option label="华为" value="huawei" />
              <el-option label="H3C" value="h3c" />
              <el-option label="自定义（直接输入厂商名）" value="__custom_vendor__" />
            </el-select>
            <el-input v-if="form.vendor === '__custom_vendor__'" v-model="form.vendor_custom" placeholder="请输入自定义厂商名，如 锐捷 / 思科 / 中兴" style="margin-top:6px" />
          </el-form-item></el-col>
          <el-col :span="12"><el-form-item label="角色">
            <el-select v-model="form.role" style="width:100%" filterable allow-create default-first-option placeholder="选择或输入自定义角色">
              <el-option label="核心" value="core" /><el-option label="汇聚" value="agg" /><el-option label="接入" value="access" />
              <el-option label="安全设备" value="security" />
              <el-option label="自定义（直接输入角色名）" value="__custom_role__" />
            </el-select>
            <el-input v-if="form.role === '__custom_role__'" v-model="form.role_custom" placeholder="请输入自定义角色，如 防火墙 / 负载均衡 / 边界设备" style="margin-top:6px" />
          </el-form-item></el-col>
        </el-row>
        <div class="form-section" v-if="editing">设备信息（纳管后自动采集，只读）</div>
        <el-row :gutter="12" v-if="editing">
          <el-col :span="8"><el-form-item label="型号"><el-input :model-value="form.model" disabled placeholder="未获取" /></el-form-item></el-col>
          <el-col :span="8"><el-form-item label="版本"><el-input :model-value="form.version" disabled placeholder="未获取" /></el-form-item></el-col>
          <el-col :span="8"><el-form-item label="序列号"><el-input :model-value="form.serial" disabled placeholder="未获取" /></el-form-item></el-col>
        </el-row>
        <div class="select-hint" v-if="!editing" style="margin:-4px 0 10px">设备名称先填一个占位即可（可乱填），纳管后自动同步为设备真实名称；型号 / 版本 / 序列号也由设备自动采集，无需填写</div>

        <div class="form-section">资产信息（选填）</div>
        <el-row :gutter="12">
          <el-col :span="8"><el-form-item label="资产编号"><el-input v-model="form.asset_no" placeholder="如 ZC-2024-0001" /></el-form-item></el-col>
          <el-col :span="8"><el-form-item label="维保到期">
            <el-date-picker v-model="form.warranty_until" type="date" value-format="YYYY-MM-DD"
                            placeholder="选择到期日" style="width:100%" />
          </el-form-item></el-col>
          <el-col :span="8"><el-form-item label="带外管理地址"><el-input v-model="form.oob_ip" placeholder="iBMC / iLO 地址" /></el-form-item></el-col>
        </el-row>

        <div class="form-section">业务与标签</div>
        <el-form-item label="业务系统">
          <el-input v-model="form.biz_system" placeholder="该设备承载的业务，如 OA / 视频监控" />
        </el-form-item>
        <el-form-item label="分组">
          <el-select v-model="form.group_ids" multiple style="width:100%" placeholder="可多选">
            <el-option v-for="g in groups" :key="g.id" :label="g.name" :value="g.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="标签">
          <el-select v-model="form.tags" multiple filterable allow-create default-first-option style="width:100%" placeholder="输入后回车创建">
            <el-option v-for="t in ['核心','生产','接入','汇聚','测试','备份']" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <div class="form-section">SSH 登录信息（纳管必需，密码加密入库）</div>
        <el-radio-group v-model="form.credential_mode" size="small" style="margin-bottom:10px">
          <el-radio-button value="existing">使用已有凭证</el-radio-button>
          <el-radio-button value="new">直接填写账号密码</el-radio-button>
        </el-radio-group>
        <template v-if="form.credential_mode === 'existing'">
          <el-form-item label="选择凭证">
            <el-select v-model="form.credential_id" clearable style="width:100%" placeholder="从凭证管理中选择">
              <el-option v-for="c in credentials" :key="c.id" :label="`${c.name}（${c.username} :${c.ssh_port}）`" :value="c.id" />
            </el-select>
          </el-form-item>
          <div class="select-hint" v-if="!credentials.length">还没有凭证，请切换到「直接填写账号密码」。</div>
        </template>
        <template v-else>
          <el-row :gutter="12">
            <el-col :span="10"><el-form-item label="凭证名称"><el-input v-model="form.credential_name" placeholder="留空自动生成" /></el-form-item></el-col>
            <el-col :span="8"><el-form-item label="登录账号 *"><el-input v-model="form.ssh_username" placeholder="如 admin" /></el-form-item></el-col>
            <el-col :span="6"><el-form-item label="SSH 端口"><el-input-number v-model="form.ssh_port" :min="1" :max="65535" style="width:100%" /></el-form-item></el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="12"><el-form-item label="登录密码 *"><el-input v-model="form.ssh_password" type="password" show-password placeholder="加密存储，查看需二次确认" /></el-form-item></el-col>
            <el-col :span="12"><el-form-item label="特权密码（可选）"><el-input v-model="form.enable_password" type="password" show-password placeholder="super / enable 提权用" /></el-form-item></el-col>
          </el-row>
        </template>
        <div class="toolbar" style="justify-content:flex-end;margin-bottom:4px">
          <el-button size="small" :loading="testing" :icon="Connection" @click="testDeviceSsh">测试 SSH 连接</el-button>
        </div>

        <div class="form-section">备注</div>
        <el-form-item label="备注"><el-input v-model="form.note" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="drawer = false">取消</el-button>
        <el-button type="primary" @click="save">{{ editing ? '保存修改' : '确认新增' }}</el-button>
      </template>
    </el-dialog>

    <!-- 批量导入：下载模板 → 解析预览 → 确认导入 -->
    <el-dialog v-model="importVisible" title="批量导入设备" width="840px" top="6vh" destroy-on-close>
      <el-steps :active="importStep" finish-status="success" simple style="margin-bottom:18px">
        <el-step title="选择文件" description="下载模板并填写" />
        <el-step title="解析预览" description="核对数据与错误" />
        <el-step title="确认导入" description="写入设备台账" />
      </el-steps>

      <!-- 步骤 1 -->
      <div v-show="importStep === 0">
        <div class="import-drop">
          <el-upload drag :auto-upload="false" :show-file-list="false" accept=".xlsx,.xls" :on-change="onImportFile">
            <el-icon class="upload-icon"><UploadFilled /></el-icon>
            <div class="upload-title">将 Excel 拖到此处，或 <em>点击选择文件</em></div>
            <div class="upload-desc">支持 .xlsx / .xls；模板含「登录账号 / 登录密码 / SSH端口」列，填写后自动生成凭证并纳管</div>
          </el-upload>
        </div>
        <div class="toolbar" style="margin-top:12px">
          <el-button :icon="Download" @click="downloadImportTemplate">下载标准模板</el-button>
          <template v-if="importFile">
            <el-tag type="success" effect="plain">{{ importFile.name }}</el-tag>
            <el-button link type="primary" @click="importFile = null">移除</el-button>
          </template>
          <span style="flex:1"></span>
          <el-button type="primary" :disabled="!importFile" @click="parseExcel">下一步：解析预览</el-button>
        </div>

        <el-collapse v-model="pasteOpen" style="margin-top:14px">
          <el-collapse-item title="没有 Excel？直接粘贴表格数据" name="paste">
            <div class="select-hint">首行为表头：设备名、管理IP、厂商、型号、序列号、资产编号、角色、责任人，可追加「登录账号、登录密码、SSH端口」列；Tab 分隔。</div>
            <el-input v-model="importText" type="textarea" :rows="5"
                      placeholder="SW-05	10.0.0.15	huawei	S5735	SN005	ZC-2024-0005	access	王工" />
            <div style="margin-top:8px;text-align:right">
              <el-button size="small" type="primary" :disabled="!importText.trim()" @click="parsePasted">解析粘贴内容</el-button>
            </div>
          </el-collapse-item>
        </el-collapse>
      </div>

      <!-- 步骤 2 -->
      <div v-show="importStep === 1">
        <div class="toolbar" style="margin-bottom:10px">
          <el-tag effect="plain">{{ importSource === 'excel' ? importFile?.name || 'Excel 文件' : '粘贴数据' }}</el-tag>
          <span class="muted" style="margin-right:0">解析出 {{ parsedRows.length }} 条有效设备</span>
          <span style="flex:1"></span>
          <el-button size="small" @click="importStep = 0">重新选择</el-button>
        </div>
        <div v-if="parseErrors.length" class="import-errors">
          <div v-for="(e, i) in parseErrors" :key="i">{{ e }}</div>
        </div>
        <el-table :data="parsedRows" size="small" max-height="330" style="width:100%">
          <el-table-column prop="name" label="设备名" min-width="130" show-overflow-tooltip />
          <el-table-column prop="mgmt_ip" label="管理 IP" width="120" />
          <el-table-column prop="vendor" label="厂商" width="80">
            <template #default="{ row }">{{ vendorLabel(row.vendor) }}</template>
          </el-table-column>
          <el-table-column prop="role" label="角色" width="80">
            <template #default="{ row }">{{ roleLabel(row.role) }}</template>
          </el-table-column>
          <el-table-column label="登录账号" width="100">
            <template #default="{ row }">{{ row.ssh_username || '—' }}</template>
          </el-table-column>
          <el-table-column label="登录密码" width="90">
            <template #default="{ row }">{{ row.ssh_password ? '已填写' : '—' }}</template>
          </el-table-column>
          <el-table-column label="导入结果" width="120">
            <template #default="{ row }">
              <el-tag size="small" effect="plain" :type="row.ssh_username && row.ssh_password ? 'success' : 'warning'">
                {{ row.ssh_username && row.ssh_password ? '可纳管' : '仅建台账' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="70" fixed="right">
            <template #default="{ $index }">
              <el-button link type="danger" size="small" @click="parsedRows.splice($index, 1)">移除</el-button>
            </template>
          </el-table-column>
          <template #empty><el-empty description="没有可导入的数据，请检查模板填写内容" /></template>
        </el-table>
        <div class="wizard-footer">
          <el-button @click="importStep = 0">上一步</el-button>
          <el-button type="primary" :disabled="!parsedRows.length" @click="doImport">确认导入 {{ parsedRows.length }} 台</el-button>
        </div>
      </div>

      <!-- 步骤 3 -->
      <div v-show="importStep === 2" style="padding:8px 0 16px">
        <div class="import-summary">
          <div class="sum-item"><div class="k-label">成功导入</div><div class="sum-num state-normal">{{ importResult?.imported || 0 }}</div></div>
          <div class="sum-item"><div class="k-label">重复跳过</div><div class="sum-num state-attention">{{ importResult?.duplicates?.length || 0 }}</div></div>
          <div class="sum-item"><div class="k-label">错误行</div><div class="sum-num state-abnormal">{{ importResult?.errors?.length || 0 }}</div></div>
        </div>
        <div v-if="importResult?.duplicates?.length" class="import-errors">
          重复的管理 IP / 序列号：{{ importResult.duplicates.join('、') }}
        </div>
        <div v-if="importResult?.errors?.length" class="import-errors">
          <div v-for="(e, i) in importResult.errors" :key="i">{{ e }}</div>
        </div>
        <div class="select-hint">导入结果已同步到设备列表，重复项不会覆盖已有设备。</div>
        <div class="wizard-footer">
          <el-button type="primary" @click="importVisible = false">完成</el-button>
        </div>
      </div>
    </el-dialog>

    <!-- 采集记录：每次采集的原始回显留存，可在线查看全文 + 下载到本地 -->
    <el-drawer v-model="recVisible" :title="recDetail ? '采集记录详情' : '采集记录'" size="900px" destroy-on-close>
      <!-- 详情视图 -->
      <template v-if="recDetail">
        <div class="toolbar" style="margin-bottom:12px">
          <el-button size="small" :icon="Back" @click="recDetail = null">返回列表</el-button>
          <span style="flex:1"></span>
          <el-button size="small" :icon="CopyDocument" @click="copyRaw">复制全文</el-button>
          <el-button size="small" type="primary" :icon="Download" @click="downloadRecord(recDetail)">下载 txt</el-button>
        </div>
        <div class="rec-meta">
          <div><span class="muted">采集前名称</span> {{ recDetail.device_name }}（{{ recDetail.mgmt_ip }}）</div>
          <div><span class="muted">时间</span> {{ recDetail.created_at }}</div>
          <div><span class="muted">状态</span> <StatusTag :status="recDetail.status" /> · 耗时 {{ recDetail.elapsed }}s · {{ triggerLabel(recDetail.trigger) }}</div>
          <div><span class="muted">解析</span>
            采集到设备名 {{ recDetail.parsed?.hostname || '—' }} ·
            型号 {{ recDetail.parsed?.model || '—' }} ·
            版本 {{ recDetail.parsed?.version || '—' }} ·
            序列号 {{ recDetail.parsed?.serial || '—' }}
          </div>
          <div v-if="recDetail.error" class="rec-err">失败原因：{{ recDetail.error }}</div>
        </div>
        <div class="rec-raw-head">
          <span>原始回显（{{ (recDetail.raw_output || '').length }} 字符）</span>
        </div>
        <pre class="rec-raw">{{ recDetail.raw_output || '（本次采集没有回显内容）' }}</pre>
      </template>

      <!-- 列表视图 -->
      <template v-else>
        <div class="toolbar" style="margin-bottom:12px">
          <el-input v-model="recKeyword" placeholder="搜索设备名 / 管理 IP" clearable style="width:200px"
                    :prefix-icon="Search" @keyup.enter="loadRecords" @clear="loadRecords" />
          <el-select v-model="recStatus" placeholder="全部状态" clearable style="width:130px" @change="loadRecords">
            <el-option label="采集成功" value="online" />
            <el-option label="解析异常" value="error" />
            <el-option label="连接失败" value="offline" />
          </el-select>
          <el-tag v-if="recDevice" closable effect="plain" @close="recDevice = null; loadRecords()">
            设备：{{ recDevice.name }}
          </el-tag>
          <el-button :icon="Search" @click="loadRecords">查询</el-button>
          <span style="flex:1"></span>
          <el-button size="small" type="primary" :icon="Download" @click="exportRecords">导出全部 (CSV)</el-button>
        </div>
        <div class="select-hint" style="margin:-4px 0 10px">
          每次采集（手动 / 批量 / 连接测试）都会留一条记录，可点「查看」在线看原始回显，或直接下载 txt 到本地。
        </div>
        <el-table :data="recRows" size="small" v-loading="recLoading" height="calc(100vh - 260px)" style="width:100%">
          <el-table-column prop="created_at" label="采集时间" width="150">
            <template #default="{ row }">{{ (row.created_at || '').replace('T', ' ') }}</template>
          </el-table-column>
          <el-table-column prop="device_name" label="设备" width="120" show-overflow-tooltip />
          <el-table-column prop="mgmt_ip" label="管理 IP" width="120" />
          <el-table-column prop="status" label="结果" width="100">
            <template #default="{ row }"><StatusTag :status="row.status" /></template>
          </el-table-column>
          <el-table-column label="采集到的信息" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.parsed?.hostname || row.parsed?.model || row.parsed?.version">
                {{ [row.parsed?.hostname, row.parsed?.model, row.parsed?.version].filter(Boolean).join(' / ') }}
              </span>
              <span v-else class="muted">{{ row.error || '无解析结果' }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="elapsed" label="耗时" width="70">
            <template #default="{ row }">{{ row.elapsed }}s</template>
          </el-table-column>
          <el-table-column label="触发" width="80">
            <template #default="{ row }">{{ triggerLabel(row.trigger) }}</template>
          </el-table-column>
          <el-table-column label="回显" width="80">
            <template #default="{ row }">{{ row.raw_size }} 字符</template>
          </el-table-column>
          <el-table-column label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="viewRecord(row)">查看</el-button>
              <el-button link type="success" size="small" @click="downloadRecord(row)">下载</el-button>
            </template>
          </el-table-column>
          <template #empty>
            <el-empty description="还没有采集记录。对设备点「重新采集」或「测试连接」后，这里会留下可查看、可下载的记录" />
          </template>
        </el-table>
        <el-pagination v-model:current-page="recPage" v-model:page-size="recSize" :total="recTotal"
                       :page-sizes="[20, 50, 100]" layout="total, sizes, prev, pager, next"
                       style="margin-top:10px" @change="loadRecords" />
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Search, Refresh, Plus, Download, Upload, Right, Monitor, CircleCheck, Connection, Warning, Files, UploadFilled, Tickets, Back, CopyDocument } from '@element-plus/icons-vue'
import type { UploadRawFile } from 'element-plus'
import { api } from '../api'
import StatusTag from '../components/StatusTag.vue'
import { useAppStore } from '../store'

const store = useAppStore()

const rows = ref<any[]>([])
const stats = ref<any>({})
const groups = ref<any[]>([])
const credentials = ref<any[]>([])
const keyword = ref('')
const groupId = ref<number | null>(null)
const statusFilter = ref('')
const page = ref(1)
const size = ref(20)
const total = ref(0)
const loading = ref(false)
const testing = ref(false)
const showQuickstart = ref(true)
const drawer = ref(false)
const editing = ref(false)
const rediscovering = ref<number | null>(null)
const batchCollecting = ref(false)
const testingRow = ref<number | null>(null)
const editId = ref<number | null>(null)

const importVisible = ref(false)
const importStep = ref(0)
const importFile = ref<UploadRawFile | null>(null)
const importSource = ref<'excel' | 'paste'>('excel')
const parsedRows = ref<any[]>([])
const parseErrors = ref<string[]>([])
const importResult = ref<any>(null)
const importText = ref('')
const pasteOpen = ref<string[]>([])

// 采集记录（历史留痕：查看 + 下载）
const recVisible = ref(false)
const recRows = ref<any[]>([])
const recTotal = ref(0)
const recPage = ref(1)
const recSize = ref(20)
const recLoading = ref(false)
const recKeyword = ref('')
const recStatus = ref('')
const recDevice = ref<any>(null)
const recDetail = ref<any>(null)

const KNOWN_VENDORS = ['huawei', 'h3c']
const KNOWN_ROLES = ['core', 'agg', 'access', 'security']
const emptyForm = () => ({
  name: '', mgmt_ip: '', oob_ip: '', vendor: 'huawei', vendor_custom: '', model: '', version: '', serial: '',
  asset_no: '', warranty_until: '', role: 'access', role_custom: '', biz_system: '', owner: '',
  tags: [] as string[], group_ids: [] as number[], credential_id: null as number | null, note: '',
  credential_mode: 'new' as 'existing' | 'new',
  credential_name: '', ssh_username: '', ssh_password: '', ssh_port: 22,
  enable_password: '', ssh_timeout: 30, ssh_retries: 2,
})
const form = reactive(emptyForm())

function vendorLabel(v: string) { return v === 'huawei' ? '华为' : v === 'h3c' ? 'H3C' : v || '其他' }
function roleLabel(r: string) { return ({ core: '核心', agg: '汇聚', access: '接入', security: '安全设备' } as any)[r] || r }
// 已知值直接用；未知值视为自定义，回显到自定义输入框
function vendorSelect(v: string) { return v && !KNOWN_VENDORS.includes(v) ? '__custom_vendor__' : (v || 'huawei') }
function roleSelect(r: string) { return r && !KNOWN_ROLES.includes(r) ? '__custom_role__' : (r || 'access') }

async function load() {
  loading.value = true
  try {
    const qs = new URLSearchParams({
      keyword: keyword.value || '',
      group_id: groupId.value ? String(groupId.value) : '',
      status: statusFilter.value || '',
      page: String(page.value), size: String(size.value),
    })
    const res = await api.get(`/api/assets?${qs.toString()}`)
    rows.value = res.items
    total.value = res.total
    stats.value = await api.get('/api/assets/stats')
  } finally { loading.value = false }
}
function filterBy(status: string) {
  statusFilter.value = statusFilter.value === status ? '' : status
  page.value = 1
  load()
}
async function loadMeta() {
  groups.value = await api.get('/api/assets/groups')
  credentials.value = await api.get('/api/credentials')
}
function openCreate() {
  editing.value = false; editId.value = null
  Object.assign(form, emptyForm())
  drawer.value = true
}
async function openEdit(row: any) {
  editing.value = true; editId.value = row.id
  const d = await api.get(`/api/assets/${row.id}`)
  Object.assign(form, emptyForm(), {
    name: d.name, mgmt_ip: d.mgmt_ip, oob_ip: d.oob_ip,
    vendor: vendorSelect(d.vendor), vendor_custom: KNOWN_VENDORS.includes(d.vendor) ? '' : (d.vendor || ''),
    model: d.model, asset_no: d.asset_no || '', warranty_until: d.warranty_until || '',
    version: d.version, serial: d.serial,
    role: roleSelect(d.role), role_custom: KNOWN_ROLES.includes(d.role) ? '' : (d.role || ''),
    biz_system: d.biz_system, owner: d.owner, tags: d.tags || [],
    group_ids: d.group_ids || [], credential_id: d.credential_id, note: d.note,
    credential_mode: d.credential_id ? 'existing' : 'new',
  })
  drawer.value = true
}
function devicePayload() {
  const payload: any = { ...form }
  // 自定义厂商/角色：把占位符替换为用户输入的真实值
  if (payload.vendor === '__custom_vendor__') payload.vendor = (form.vendor_custom || '').trim() || 'huawei'
  if (payload.role === '__custom_role__') payload.role = (form.role_custom || '').trim() || 'access'
  delete payload.vendor_custom
  delete payload.role_custom
  if (form.credential_mode === 'existing') {
    // 明确清空内联字段，避免后端误判为新建凭证
    payload.ssh_username = ''; payload.ssh_password = ''; payload.enable_password = ''
  } else {
    payload.credential_id = null
  }
  return payload
}
async function testDeviceSsh() {
  if (!form.mgmt_ip?.trim()) { ElMessage.warning('请先填写管理 IP'); return }
  const payload: any = { host: form.mgmt_ip.trim(), vendor: form.vendor }
  if (form.credential_mode === 'existing') {
    if (!form.credential_id) { ElMessage.warning('请先选择一个凭证'); return }
    payload.credential_id = form.credential_id
  } else {
    if (!form.ssh_username?.trim() || !form.ssh_password) { ElMessage.warning('请填写登录账号和密码'); return }
    Object.assign(payload, {
      username: form.ssh_username, password: form.ssh_password,
      enable_password: form.enable_password, ssh_port: form.ssh_port, timeout: 15,
    })
  }
  testing.value = true
  try {
    const res = await api.post('/api/credentials/test', payload)
    if (res.ok) {
      await ElMessageBox.alert(res.output || 'SSH 登录成功', '连接成功', { type: 'success' })
    } else {
      await ElMessageBox.alert(res.error || 'SSH 连接失败', '连接失败', { type: 'error' })
    }
  } catch { /* api 已提示 */ } finally { testing.value = false }
}
async function save() {
  if (!form.name?.trim() || !form.mgmt_ip?.trim()) { ElMessage.warning('设备名与管理 IP 为必填项'); return }
  if (!/^[0-9A-Fa-f:.]+$/.test(form.mgmt_ip.trim())) { ElMessage.warning('管理 IP 格式看起来不正确'); return }
  if (form.credential_mode === 'new' && (!form.ssh_username?.trim() || !form.ssh_password)) {
    ElMessage.warning('SSH 登录账号和密码必填；或切换为「使用已有凭证」')
    return
  }
  if (form.credential_mode === 'existing' && !form.credential_id) {
    ElMessage.warning('请选择凭证，或切换为「直接填写账号密码」')
    return
  }
  const payload = devicePayload()
  if (editing.value && editId.value) {
    await api.put(`/api/assets/${editId.value}`, payload)
    ElMessage.success('设备信息已更新')
  } else {
    await api.post('/api/assets', payload)
    ElMessage.success('设备已新增并纳管')
  }
  drawer.value = false
  load()
}
async function remove(row: any) {
  await ElMessageBox.confirm(`确认删除设备 ${row.name}？（软删除，历史作业保留）`, '删除确认', { type: 'warning' })
  await api.delete(`/api/assets/${row.id}`)
  ElMessage.success('已删除')
  load()
}
async function testConnection(row: any) {
  testingRow.value = row.id
  try {
    const res = await api.post(`/api/assets/${row.id}/test-connection`)
    if (res.ok) {
      ElMessage.success(`连接成功（${res.elapsed ?? 0}s）${res.output ? '：' + res.output.slice(0, 80) : ''}`)
    } else {
      ElMessageBox.alert(res.error || '未知原因', `${row.name} 连接失败`, {
        type: 'error', confirmButtonText: '知道了',
      })
    }
    await load()
  } catch { /* api 已提示 */ } finally { testingRow.value = null }
}
async function rediscoverAll() {
  try {
    await ElMessageBox.confirm(
      '将对所有已纳管设备重新采集真实名称、型号、版本、序列号。设备较多时会在后台串行执行，可能需要几十秒。',
      '批量采集', { type: 'info', confirmButtonText: '开始采集', cancelButtonText: '取消' })
  } catch { return }
  batchCollecting.value = true
  try {
    const res = await api.post('/api/assets/rediscover', { device_ids: [] })
    ElMessage.success(`已提交 ${res?.submitted || 0} 台设备后台采集，完成后自动刷新`)
    // 后台串行采集没有回调，轮询刷新几次让结果逐步落地
    for (let i = 0; i < 6; i++) {
      await new Promise(r => setTimeout(r, 5000))
      await load()
    }
  } catch { /* api 已提示 */ } finally { batchCollecting.value = false }
}

async function rediscover(row: any) {
  rediscovering.value = row.id
  try {
    const res = await api.post(`/api/assets/${row.id}/rediscover`)
    if (res.ok && res.simulated) {
      // 模拟驱动：明确告诉用户没连真机，避免把模拟名当成真实 sysname
      ElMessageBox.alert(res.note || '当前为模拟驱动，采集未连接真实设备', '模拟采集（未连接设备）', {
        type: 'warning', confirmButtonText: '知道了',
      })
    } else if (res.ok) {
      if (res.name_changed) {
        ElMessage.success(`采集完成：设备名已从「${res.old_name}」同步为设备真实名称「${res.hostname}」`)
      } else if (res.name_default) {
        // 设备没配 sysname，出厂默认名（H3C/Huawei）没有辨识度，保留人工填写的名字
        ElMessage.warning({
          message: `采集完成，但设备用的是出厂默认名，已保留你填写的名称「${row.name}」。建议先在设备上配置 sysname 再采集。`,
          duration: 6000,
        })
      } else {
        const parts = [res.hostname, res.model, res.version].filter(Boolean)
        ElMessage.success(`采集完成：${parts.join(' / ') || '已连接'}`)
      }
    } else {
      // 失败原因已写回台账，这里明确提示去状态列查看
      ElMessageBox.alert(res.error || res.message || '未采集到设备信息', `${row.name} 采集失败`, {
        type: 'error', confirmButtonText: '知道了',
      })
    }
    await load()
  } catch { /* api 已提示 */ } finally { rediscovering.value = null }
}

// ---------- 采集记录 ----------
function triggerLabel(t: string) {
  return ({ manual: '手动采集', batch: '自动采集', test: '连接测试' } as any)[t] || t || '手动采集'
}
function openRecords(device?: any) {
  recDevice.value = device || null
  recDetail.value = null
  recKeyword.value = ''
  recStatus.value = ''
  recPage.value = 1
  recVisible.value = true
  loadRecords()
}
async function loadRecords() {
  recLoading.value = true
  try {
    const qs = new URLSearchParams({
      keyword: recKeyword.value || '',
      status: recStatus.value || '',
      device_id: recDevice.value ? String(recDevice.value.id) : '',
      page: String(recPage.value), size: String(recSize.value),
    })
    const res = await api.get(`/api/assets/discoveries?${qs.toString()}`)
    recRows.value = res.items
    recTotal.value = res.total
  } finally { recLoading.value = false }
}
async function viewRecord(row: any) {
  recDetail.value = await api.get(`/api/assets/discoveries/${row.id}`)
}
async function downloadRecord(row: any) {
  try {
    await api.download(`/api/assets/discoveries/${row.id}/export`)
    ElMessage.success('已开始下载')
  } catch (e: any) { ElMessage.error(e.message || '下载失败') }
}
async function exportRecords() {
  try {
    const qs = new URLSearchParams({
      keyword: recKeyword.value || '',
      status: recStatus.value || '',
      device_id: recDevice.value ? String(recDevice.value.id) : '',
    })
    await api.download(`/api/assets/discoveries/export?${qs.toString()}`)
    ElMessage.success('采集结果汇总已开始下载')
  } catch (e: any) { ElMessage.error(e.message || '导出失败') }
}
async function copyRaw() {
  const text = recDetail.value?.raw_output || ''
  if (!text) { ElMessage.warning('没有可复制的内容'); return }
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制到剪贴板')
  } catch {
    ElMessage.warning('当前环境不支持剪贴板，请用「下载 txt」')
  }
}

function resetImport() {  importStep.value = 0
  importFile.value = null
  importSource.value = 'excel'
  parsedRows.value = []
  parseErrors.value = []
  importResult.value = null
}
function openImport() { resetImport(); importVisible.value = true }
function onImportFile(file: UploadRawFile) {
  importFile.value = file
  parsedRows.value = []
  parseErrors.value = []
  importSource.value = 'excel'
}
async function parseExcel() {
  if (!importFile.value) return
  try {
    const res = await api.upload('/api/templates/parse/device-import', importFile.value)
    parsedRows.value = res.rows || []
    parseErrors.value = res.errors || []
    importStep.value = 1
    if (!parsedRows.value.length) ElMessage.warning('未解析到有效设备，请检查 Excel 内容')
  } catch { /* api 已提示 */ }
}
function normalizeRow(obj: any) {
  const _v = String(obj.vendor || '').trim().toUpperCase()
  // 已知别名归一为 code；其他值（含自定义厂商）原样保留
  obj.vendor = (obj.vendor === '华三' || _v === 'H3C') ? 'h3c'
    : ((obj.vendor === '华为' || _v === 'HUAWEI') ? 'huawei' : String(obj.vendor || '').trim() || 'huawei')
  obj.role = ({ '核心': 'core', '汇聚': 'agg', '接入': 'access', '安全设备': 'security' } as any)[obj.role] || obj.role || 'access'
  if (obj.ssh_port !== undefined && obj.ssh_port !== '') obj.ssh_port = Number(obj.ssh_port) || 22
  return obj
}
function parsePasted() {
  const lines = importText.value.trim().split('\n').filter(Boolean)
  if (lines.length < 2) { ElMessage.warning('至少需要表头 + 1 行数据'); return }
  const headers = lines[0].split('\t').map((h) => h.trim())
  const keyMap: Record<string, string> = {
    '设备名': 'name', '设备名称': 'name', '管理IP': 'mgmt_ip', '管理 IP': 'mgmt_ip',
    '厂商': 'vendor', '型号': 'model', '序列号': 'serial', '资产编号': 'asset_no',
    '维保到期': 'warranty_until', '角色': 'role', '责任人': 'owner', '维护人': 'owner',
    '登录账号': 'ssh_username', '登录密码': 'ssh_password', 'SSH端口': 'ssh_port',
    'SSH 端口': 'ssh_port', '特权密码': 'enable_password', '凭证名称': 'credential_name',
  }
  const list: any[] = []
  const errs: string[] = []
  lines.slice(1).forEach((line, i) => {
    const cells = line.split('\t')
    const obj: any = {}
    headers.forEach((h, j) => { const key = keyMap[h]; if (key) obj[key] = (cells[j] || '').trim() })
    if (!obj.name || !obj.mgmt_ip) { errs.push(`第 ${i + 2} 行：设备名/管理IP 不能为空`); return }
    list.push(normalizeRow(obj))
  })
  parsedRows.value = list
  parseErrors.value = errs
  importSource.value = 'paste'
  importStep.value = 1
}
async function doImport() {
  if (!parsedRows.value.length) { ElMessage.warning('没有可导入的设备'); return }
  try {
    const res = await api.post('/api/assets/import', { rows: parsedRows.value })
    importResult.value = res
    importStep.value = 2
    ElMessage.success(`成功导入 ${res.imported} 台设备`)
    load()
  } catch { /* api 已提示 */ }
}

async function downloadImportTemplate() {
  try { await api.download('/api/templates/download/device-import'); ElMessage.success('模板已开始下载') }
  catch (e: any) { ElMessage.error(e.message) }
}
/** 导出当前筛选条件下的台账 CSV（设备名/资产编号/维保/连接状态/备份情况等）。 */
async function exportAssets() {
  try {
    const qs = new URLSearchParams({
      keyword: keyword.value || '',
      group_id: groupId.value ? String(groupId.value) : '',
      status: statusFilter.value || '',
    })
    await api.download(`/api/assets/export?${qs.toString()}`)
    ElMessage.success('台账已开始下载')
  } catch (e: any) { ElMessage.error(e.message || '导出失败') }
}
onMounted(() => {
  // 首页态势卡片跳转过来时带 status 查询参数，直接落到对应筛选结果
  const q = useRoute().query.status
  if (typeof q === 'string') statusFilter.value = q
  load()
  loadMeta()
})
</script>
