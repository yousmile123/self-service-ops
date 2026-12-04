/** 主题皮肤：运行时覆盖 Element Plus + 平台自定义 CSS 变量，localStorage 持久化。 */
import { ref } from 'vue'

export interface Theme {
  key: string
  name: string
  desc: string
  primary: string       // 主色
  primaryDark: string   // 悬停/按下
  navBg: string         // 侧栏底色
  navSub: string        // 侧栏次级
  navHover: string
  navText: string
  bg: string            // 内容区底色
  bgSoft: string
  cardBg: string
  topbarBg: string
  statusBg: string
  text: string
  textSub: string
  border: string
  tableHead: string
  codeBg: string
  codeText: string
  dark: boolean         // 深色主题标记（代码框、KPI 卡等需适配）
  swatch: string        // 切换菜单里的色块
}

export const THEMES: Theme[] = [
  {
    key: 'ocean', name: '科技蓝', desc: '默认 · 深蓝导航 + 亮蓝主色',
    primary: '#1668DC', primaryDark: '#0E4FA8',
    navBg: '#0B1F3A', navSub: '#12294A', navHover: '#1B3B63', navText: '#C7D5E8',
    bg: '#FFFFFF', bgSoft: '#F4F6FA', cardBg: '#F7F9FC', topbarBg: '#FFFFFF', statusBg: '#FAFBFC',
    text: '#1F2733', textSub: '#6B7280', border: '#E5E8EF', tableHead: '#F7F9FC',
    codeBg: '#151B26', codeText: '#C9D5E4', dark: false, swatch: '#1668DC',
  },
  {
    key: 'sky', name: '浅蓝色', desc: '清爽 · 浅蓝导航 + 天蓝主色',
    primary: '#2A9CE0', primaryDark: '#1B7EBC',
    navBg: '#EAF4FB', navSub: '#DCEEF8', navHover: '#CFE7F6', navText: '#315C79',
    bg: '#FFFFFF', bgSoft: '#F2F8FC', cardBg: '#F7FBFE', topbarBg: '#FFFFFF', statusBg: '#F5FAFD',
    text: '#1E3342', textSub: '#6B8494', border: '#D9E9F3', tableHead: '#F0F7FC',
    codeBg: '#13293A', codeText: '#D7E9F5', dark: false, swatch: '#7CC8EE',
  },
  {
    key: 'forest', name: '松石绿', desc: '沉稳 · 墨绿导航 + 青绿主色',
    primary: '#17957A', primaryDark: '#10745E',
    navBg: '#12332C', navSub: '#1A443A', navHover: '#245A4C', navText: '#C3DED6',
    bg: '#FFFFFF', bgSoft: '#F1F7F4', cardBg: '#F6FAF8', topbarBg: '#FFFFFF', statusBg: '#F7FAF8',
    text: '#1E3029', textSub: '#6B8279', border: '#DCEAE3', tableHead: '#F2F8F5',
    codeBg: '#112821', codeText: '#CFE6DC', dark: false, swatch: '#3BB99B',
  },
  {
    key: 'violet', name: '曜石紫', desc: '优雅 · 深紫导航 + 品紫主色',
    primary: '#7048C4', primaryDark: '#563A99',
    navBg: '#251A3D', navSub: '#312450', navHover: '#45356B', navText: '#D5CAE8',
    bg: '#FFFFFF', bgSoft: '#F6F3FB', cardBg: '#FAF8FC', topbarBg: '#FFFFFF', statusBg: '#F9F7FC',
    text: '#2A2238', textSub: '#7A7190', border: '#E5DFF0', tableHead: '#F5F1FA',
    codeBg: '#1E1730', codeText: '#DFD5F0', dark: false, swatch: '#9B7BE0',
  },
  {
    key: 'midnight', name: '午夜黑', desc: '护眼 · 深色全站',
    primary: '#4FA3FF', primaryDark: '#2E86E0',
    navBg: '#0F141B', navSub: '#171E27', navHover: '#232D3A', navText: '#9FB0C4',
    bg: '#1A212B', bgSoft: '#141A22', cardBg: '#1F2732', topbarBg: '#171E27', statusBg: '#171E27',
    text: '#DCE5F0', textSub: '#8FA0B4', border: '#2C3644', tableHead: '#222B36',
    codeBg: '#0C1117', codeText: '#B8C7D9', dark: true, swatch: '#2E3440',
  },
]

const STORAGE_KEY = 'ops_theme'
export const currentTheme = ref<Theme>(THEMES[0])

/** 颜色混合：生成 Element Plus 所需的 light-3/5/7/8/9 与 dark-2 色阶。 */
function mix(c1: string, c2: string, weight: number): string {
  const parse = (hex: string) => {
    const h = hex.replace('#', '')
    const n = parseInt(h.length === 3 ? h.split('').map((x) => x + x).join('') : h, 16)
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
  }
  const a = parse(c1), b = parse(c2)
  const out = a.map((v, i) => Math.round(v * (1 - weight) + b[i] * weight))
  return '#' + out.map((v) => v.toString(16).padStart(2, '0')).join('')
}

/** 应用主题到 documentElement（Element Plus 变量 + 平台变量）。 */
export function applyTheme(theme: Theme): void {
  const root = document.documentElement
  const set = (k: string, v: string) => root.style.setProperty(k, v)

  // 平台自定义变量（与 compass.css 一一对应）
  set('--nav-bg', theme.navBg)
  set('--nav-sub', theme.navSub)
  set('--nav-hover', theme.navHover)
  set('--nav-text', theme.navText)
  set('--primary', theme.primary)
  set('--primary-dark', theme.primaryDark)
  set('--bg', theme.bg)
  set('--bg-soft', theme.bgSoft)
  set('--card-bg', theme.cardBg)
  set('--border', theme.border)
  set('--text', theme.text)
  set('--text-sub', theme.textSub)
  set('--code-bg', theme.codeBg)
  set('--code-text', theme.codeText)
  set('--topbar-bg', theme.topbarBg)
  set('--status-bg', theme.statusBg)
  set('--table-head', theme.tableHead)
  root.dataset.theme = theme.key
  root.classList.toggle('theme-dark', theme.dark)

  // Element Plus 主色派生
  set('--el-color-primary', theme.primary)
  for (const [level, weight] of [['light-3', 0.3], ['light-5', 0.5], ['light-7', 0.7], ['light-8', 0.8], ['light-9', 0.9]] as const) {
    set(`--el-color-primary-${level}`, mix(theme.primary, '#FFFFFF', weight))
  }
  set('--el-color-primary-dark-2', mix(theme.primary, '#000000', 0.2))

  // 深色主题下 Element Plus 背景/文字
  if (theme.dark) {
    set('--el-bg-color', theme.bg)
    set('--el-bg-color-page', theme.bgSoft)
    set('--el-bg-color-overlay', theme.cardBg)
    set('--el-text-color-primary', theme.text)
    set('--el-text-color-regular', theme.textSub)
    set('--el-border-color', theme.border)
    set('--el-border-color-light', theme.border)
    set('--el-fill-color-blank', theme.bg)
  } else {
    for (const k of ['--el-bg-color', '--el-bg-color-page', '--el-bg-color-overlay',
      '--el-text-color-primary', '--el-text-color-regular', '--el-border-color',
      '--el-border-color-light', '--el-fill-color-blank']) {
      root.style.removeProperty(k)
    }
  }

  currentTheme.value = theme
  localStorage.setItem(STORAGE_KEY, theme.key)
}

export function loadTheme(): void {
  const key = localStorage.getItem(STORAGE_KEY)
  applyTheme(THEMES.find((t) => t.key === key) || THEMES[0])
}
