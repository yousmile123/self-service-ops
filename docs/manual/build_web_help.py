"""把 OPERATIONS_MANUAL.md 编译成单文件 Web CHM 帮助。

Web CHM 是一个自包含 HTML（CSS/JS/数据全部内嵌），具备 CHM 的典型体验：
左侧目录树 + 搜索 + 上/下篇 + 主题切换 + 打印，双击即可离线打开。

用法：
    .venv/Scripts/python.exe docs/manual/build_web_help.py

产出：
    web/public/help/index.html                    （随前端构建发布，平台“帮助”入口内嵌）
    docs/manual/自助运维助手操作手册_WebCHM.html   （独立离线版，可直接双击）
"""
from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SRC = HERE / "OPERATIONS_MANUAL.md"
WEB_HELP = ROOT / "web" / "public" / "help" / "index.html"
STANDALONE = HERE / "自助运维助手操作手册_WebCHM.html"

VERSION = "v0.1.0"


# ---------------------------------------------------------------- 解析 Markdown
def parse_manual(md_text: str) -> tuple[str, list[dict]]:
    """解析为 (前言 HTML, 章节列表)。章节 -> 块(小节) -> HTML。"""
    lines = md_text.splitlines()
    intro_lines: list[str] = []
    chapters: list[dict] = []
    chapter: dict | None = None
    block: dict | None = None

    for line in lines:
        if line.startswith("## "):
            chapter = {"title": line[3:].strip(), "blocks": []}
            chapters.append(chapter)
            block = None
        elif line.startswith("### ") and chapter is not None:
            block = {"title": line[4:].strip(), "lines": []}
            chapter["blocks"].append(block)
        elif chapter is None:
            if line.startswith("# ") or line.startswith("版本："):
                continue  # 标题/版本行由模板统一渲染，避免重复
            intro_lines.append(line)
        else:
            if block is None:
                block = {"title": "", "lines": []}
                chapter["blocks"].append(block)
            block["lines"].append(line)

    def render(md_lines: list[str]) -> str:
        text = "\n".join(md_lines).strip()
        return markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"]) if text else ""

    intro_html = render(intro_lines)
    for ci, ch in enumerate(chapters, start=1):
        ch["id"] = f"ch-{ci:02d}"
        for bi, b in enumerate(ch["blocks"], start=1):
            b["id"] = f"{ch['id']}-{bi:02d}"
            b["html"] = render(b["lines"])
            b["text"] = re.sub(r"<[^>]+>", " ", b["html"])
            b["text"] = re.sub(r"\s+", " ", html.unescape(b["text"])).strip()
            b.pop("lines", None)
    return intro_html, chapters


# ---------------------------------------------------------------- 页面模板
TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__DOC_TITLE__ · Web CHM</title>
<style>
:root{
  --primary:#1668DC; --primary-dark:#0E4FA8; --nav-bg:#0B1F3A; --nav-text:#C7D5E8;
  --nav-hover:#1B3B63; --bg:#FFFFFF; --bg-soft:#F4F6FA; --border:#E5E8EF;
  --text:#1F2733; --sub:#6B7280; --code-bg:#151B26; --code-text:#C9D5E4;
  --mark:#FFF1A8; --toc-w:290px;
}
html[data-theme="sky"]{--primary:#2A9CE0;--primary-dark:#1B7EBC;--nav-bg:#EAF4FB;--nav-text:#315C79;
  --nav-hover:#CFE7F6;--bg:#FFFFFF;--bg-soft:#F2F8FC;--border:#D9E9F3;--text:#1E3342;--sub:#6B8494;
  --code-bg:#13293A;--code-text:#D7E9F5;}
html[data-theme="forest"]{--primary:#17957A;--primary-dark:#10745E;--nav-bg:#12332C;--nav-text:#C3DED6;
  --nav-hover:#245A4C;--bg:#FFFFFF;--bg-soft:#F1F7F4;--border:#DCEAE3;--text:#1E3029;--sub:#6B8279;
  --code-bg:#112821;--code-text:#CFE6DC;}
html[data-theme="midnight"]{--primary:#4FA3FF;--primary-dark:#2E86E0;--nav-bg:#0F141B;--nav-text:#9FB0C4;
  --nav-hover:#232D3A;--bg:#1A212B;--bg-soft:#141A22;--border:#2C3644;--text:#DCE5F0;--sub:#8FA0B4;
  --code-bg:#0C1117;--code-text:#B8C7D9;--mark:#6B5A11;}
*{box-sizing:border-box}
html,body{height:100%;margin:0}
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
  font-size:13.5px;color:var(--text);background:var(--bg);display:flex;flex-direction:column;overflow:hidden}
button{font-family:inherit;font-size:12px;cursor:pointer;border:1px solid var(--border);background:var(--bg);
  color:var(--text);border-radius:3px;padding:5px 11px;line-height:1.4}
button:hover{border-color:var(--primary);color:var(--primary)}
button.primary{background:var(--primary);border-color:var(--primary);color:#fff}
button:disabled{opacity:.45;cursor:not-allowed}
input{font-family:inherit;font-size:12px;padding:6px 9px;border:1px solid var(--border);border-radius:3px;
  background:var(--bg);color:var(--text);outline:none}
input:focus{border-color:var(--primary)}

/* 顶栏 */
.chm-top{height:46px;flex:0 0 46px;display:flex;align-items:center;gap:8px;padding:0 14px;
  background:var(--bg);border-bottom:1px solid var(--border)}
.chm-logo{display:flex;align-items:center;gap:7px;font-weight:600;font-size:14px;margin-right:6px;white-space:nowrap}
.chm-logo .gem{color:var(--primary);font-size:16px}
.chm-ver{font-size:11px;color:var(--sub);border:1px solid var(--border);border-radius:9px;padding:1px 7px}
.chm-top .spacer{flex:1}
.chm-search{width:210px;position:relative}
.chm-search input{width:100%;padding-right:24px}
.chm-search .clear{position:absolute;right:6px;top:5px;border:0;background:transparent;color:var(--sub);padding:0 3px;font-size:14px}

/* 主体 */
.chm-body{flex:1;display:flex;min-height:0}
.chm-toc{width:var(--toc-w);flex:0 0 var(--toc-w);background:var(--bg-soft);border-right:1px solid var(--border);
  display:flex;flex-direction:column;min-height:0}
.toc-tabs{display:flex;border-bottom:1px solid var(--border);background:var(--bg)}
.toc-tab{flex:1;text-align:center;padding:9px 0;border:0;border-bottom:2px solid transparent;background:transparent;
  color:var(--sub);font-size:12px}
.toc-tab.active{color:var(--primary);border-bottom-color:var(--primary);font-weight:600}
.toc-pane{flex:1;overflow:auto;padding:6px 0 20px}
.toc-item{display:flex;align-items:center;gap:5px;padding:6px 12px;cursor:pointer;color:var(--text);
  border-left:3px solid transparent;line-height:1.35}
.toc-item:hover{background:var(--nav-hover);color:var(--primary)}
.toc-item.active{background:rgba(22,104,220,.10);border-left-color:var(--primary);color:var(--primary);font-weight:600}
.toc-item .arrow{width:12px;flex:0 0 12px;text-align:center;color:var(--sub);transition:transform .12s;user-select:none}
.toc-item .arrow.open{transform:rotate(90deg)}
.toc-item .txt{flex:1;min-width:0}
.toc-item.chap{font-weight:600;font-size:13px;margin-top:2px}
.toc-item.sec{padding-left:30px;font-size:12px;color:var(--sub)}
.toc-children{display:none}
.toc-children.show{display:block}
.search-panel{display:none;padding:10px 12px}
.search-panel.show{display:block}
.search-summary{font-size:11px;color:var(--sub);margin:4px 0 10px}
.search-result{padding:8px 9px;border:1px solid var(--border);border-radius:3px;margin-bottom:6px;cursor:pointer;background:var(--bg)}
.search-result:hover{border-color:var(--primary)}
.search-result .r-title{font-weight:600;font-size:12px;margin-bottom:3px}
.search-result .r-snippet{font-size:11px;color:var(--sub);line-height:1.5;word-break:break-all}
mark{background:var(--mark);color:inherit;border-radius:2px}

/* 内容 */
.chm-content{flex:1;overflow:auto;background:var(--bg);padding:0 0 60px}
.doc{max-width:980px;margin:0 auto;padding:30px 46px 80px;line-height:1.8}
.doc h1{font-size:26px;color:var(--primary);border-bottom:3px solid var(--primary);padding-bottom:12px;margin:0 0 6px}
.doc .meta{color:var(--sub);font-size:12px;margin-bottom:22px}
.doc h2{font-size:19px;color:var(--primary-dark);border-left:4px solid var(--primary);padding-left:10px;
  margin:34px 0 14px;scroll-margin-top:14px}
.doc h3{font-size:15px;color:var(--text);margin:22px 0 8px;scroll-margin-top:14px;
  border-bottom:1px dashed var(--border);padding-bottom:5px}
.doc p{margin:9px 0}
.doc strong{color:var(--primary-dark)}
.doc a{color:var(--primary)}
.doc table{border-collapse:collapse;width:100%;margin:14px 0;font-size:12.5px;page-break-inside:avoid}
.doc th{background:var(--primary);color:#fff;text-align:left;padding:8px 11px;border:1px solid var(--primary)}
.doc td{border:1px solid var(--border);padding:7px 11px;vertical-align:top}
.doc tr:nth-child(even) td{background:var(--bg-soft)}
.doc code{font-family:Consolas,"Courier New",monospace;background:var(--bg-soft);border:1px solid var(--border);
  border-radius:3px;padding:1px 5px;font-size:12px;color:#B42318}
.doc pre{background:var(--code-bg);color:var(--code-text);padding:14px 17px;border-radius:6px;overflow:auto;
  line-height:1.6;margin:14px 0}
.doc pre code{background:transparent;border:0;color:inherit;padding:0}
.doc ul,.doc ol{padding-left:24px;margin:9px 0}
.doc li{margin:5px 0}
.doc hr{border:0;border-top:1px solid var(--border);margin:26px 0}
.doc blockquote{border-left:3px solid var(--primary);background:var(--bg-soft);margin:12px 0;padding:9px 15px;
  color:var(--sub);border-radius:0 4px 4px 0}
.doc .footer-note{margin-top:50px;padding-top:14px;border-top:1px solid var(--border);color:var(--sub);font-size:11px;text-align:center}

/* 底栏 */
.chm-status{height:26px;flex:0 0 26px;display:flex;align-items:center;gap:14px;padding:0 14px;
  background:var(--bg-soft);border-top:1px solid var(--border);font-size:11px;color:var(--sub)}
.chm-status .spacer{flex:1}
.chm-status .dot{width:6px;height:6px;border-radius:50%;background:var(--primary);display:inline-block;margin-right:5px}

/* 窄屏：目录抽屉化 */
@media(max-width:820px){
  :root{--toc-w:230px}
  .doc{padding:22px 20px 60px}
  .chm-search{width:140px}
}
@media print{
  html,body{overflow:visible;height:auto;background:#fff}
  .chm-top,.chm-toc,.chm-status{display:none!important}
  .chm-body{display:block}
  .chm-content{overflow:visible;padding:0}
  .doc{max-width:none;padding:0;color:#000}
  .doc h2,.doc h3,.doc strong,.doc a{color:#000}
  .doc pre{background:#F4F4F4;color:#222;border:1px solid #ccc}
}
</style>
</head>
<body data-theme="__THEME__">
<div class="chm-top">
  <div class="chm-logo"><span class="gem">◆</span>__DOC_TITLE__ <span class="chm-ver">__VERSION__ · Web CHM</span></div>
  <button id="btnPrev" title="上一篇 (Alt+←)">← 上篇</button>
  <button id="btnNext" title="下一篇 (Alt+→)">下篇 →</button>
  <button id="btnHome" title="回到目录首页">首页</button>
  <span class="spacer"></span>
  <div class="chm-search"><input id="search" type="search" placeholder="搜索手册（标题 / 正文）…" autocomplete="off"><button class="clear" id="searchClear" title="清除">×</button></div>
  <button id="btnTheme" title="切换配色">◐ 主题</button>
  <button id="btnFont" title="切换字号">A+ 字号</button>
  <button id="btnPrint" title="打印 / 另存 PDF">🖨 打印</button>
  <button id="btnNew" title="在新窗口打开">↗ 新窗口</button>
</div>
<div class="chm-body">
  <aside class="chm-toc">
    <div class="toc-tabs">
      <button class="toc-tab active" data-tab="toc">目录</button>
      <button class="toc-tab" data-tab="search">搜索</button>
    </div>
    <div id="tocPane" class="toc-pane"><div id="toc"></div></div>
    <div id="searchPanel" class="search-panel">
      <div class="search-summary" id="searchSummary">输入关键词回车搜索</div>
      <div id="searchResults"></div>
    </div>
  </aside>
  <main class="chm-content" id="content">
    <article class="doc">
      <h1>__DOC_TITLE__</h1>
      <div class="meta">__DOC_META__</div>
      __INTRO__
      __CHAPTERS__
      <div class="footer-note">本手册由平台代码事实梳理生成 · Web CHM 离线版 · 界面文案以实际版本为准</div>
    </article>
  </main>
</div>
<div class="chm-status">
  <span><i class="dot"></i><span id="statusPos">就绪</span></span>
  <span id="statusCount"></span>
  <span class="spacer"></span>
  <span>Alt+← / Alt+→ 翻页 ｜ Ctrl+F 搜索 ｜ Ctrl+P 打印</span>
</div>
<script id="manualData" type="application/json">__DATA__</script>
<script>
(function(){
  var DATA=JSON.parse(document.getElementById('manualData').textContent);
  var CHAPTERS=DATA.chapters;
  var $=function(id){return document.getElementById(id)};
  var toc=$('toc'),content=$('content'),search=$('search');
  var current=-1; // -1 表示前言/封面
  var targets=[]; // 顺序导航目标 [{id,title,el}]

  /* ---------- 目录树 ---------- */
  function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e}
  function addTocItem(parent,cls,label,targetId,children){
    var row=el('div','toc-item '+cls);
    var arrow=el('span','arrow',children?'▶':'·');
    row.appendChild(arrow);row.appendChild(el('span','txt',label));
    row.addEventListener('click',function(){
      if(children){arrow.classList.toggle('open');children.classList.toggle('show')}
      goto(targetId);setActive(targetId);
    });
    parent.appendChild(row);
    if(children)parent.appendChild(children);
    targets.push({id:targetId,title:label,el:row});
    return row;
  }
  addTocItem(toc,'chap','封面与前言','top',null);
  CHAPTERS.forEach(function(ch){
    var kids=el('div','toc-children');
    var chRow=addTocItem(toc,'chap',ch.title,ch.id,kids);
    ch.blocks.forEach(function(b){
      var label=b.title||ch.title+' · 概览';
      addTocItem(kids,'sec',label,b.id,null);
    });
  });
  $('statusCount').textContent='共 '+CHAPTERS.length+' 章 / '+CHAPTERS.reduce(function(n,c){return n+c.blocks.length},0)+' 节';

  /* ---------- 导航 ---------- */
  function goto(id){
    var node=id==='top'?content.querySelector('.doc'):document.getElementById(id);
    if(!node)return;
    node.scrollIntoView({behavior:'smooth',block:'start'});
    current=targets.findIndex(function(t){return t.id===id});
    updateNav();
    $('statusPos').textContent='当前：'+(targets[current]?targets[current].title:'封面');
  }
  function setActive(id){
    targets.forEach(function(t){t.el.classList.toggle('active',t.id===id)});
  }
  function updateNav(){
    $('btnPrev').disabled=current<=0;
    $('btnNext').disabled=current<0||current>=targets.length-1;
  }
  function step(delta){
    var next=current+delta;
    if(next<0)next=0;
    if(next>=targets.length)next=targets.length-1;
    goto(targets[next].id);setActive(targets[next].id);
  }
  $('btnPrev').onclick=function(){step(-1)};
  $('btnNext').onclick=function(){step(1)};
  $('btnHome').onclick=function(){goto('top');setActive('top');content.scrollTop=0};
  $('btnPrint').onclick=function(){window.print()};
  $('btnNew').onclick=function(){window.open(location.href,'_blank')};

  /* ---------- 搜索 ---------- */
  function switchTab(tab){
    document.querySelectorAll('.toc-tab').forEach(function(b){b.classList.toggle('active',b.dataset.tab===tab)});
    $('tocPane').style.display=tab==='toc'?'block':'none';
    $('searchPanel').classList.toggle('show',tab==='search');
  }
  document.querySelectorAll('.toc-tab').forEach(function(b){b.onclick=function(){switchTab(b.dataset.tab)}});
  function doSearch(){
    var q=search.value.trim().toLowerCase();
    if(!q){$('searchResults').innerHTML='';$('searchSummary').textContent='输入关键词回车搜索';return}
    switchTab('search');
    var hits=[];
    CHAPTERS.forEach(function(ch){
      ch.blocks.forEach(function(b){
        var hay=(ch.title+' '+b.title+' '+b.text).toLowerCase();
        var idx=hay.indexOf(q);
        if(idx>=0){
          var snippet=b.text.slice(Math.max(0,idx-40),idx+110);
          hits.push({id:b.id,title:ch.title+(b.title?' / '+b.title:''),snippet:snippet});
        }
      });
    });
    $('searchSummary').textContent='找到 '+hits.length+' 处与“'+search.value.trim()+'”相关';
    var box=$('searchResults');box.innerHTML='';
    if(!hits.length){box.appendChild(el('div','search-summary','未找到匹配内容'))}
    hits.forEach(function(h){
      var card=el('div','search-result');
      card.appendChild(el('div','r-title',h.title));
      var s=el('div','r-snippet');
      s.innerHTML=h.snippet.replace(/</g,'&lt;').replace(/>/g,'&gt;');
      card.appendChild(s);
      card.onclick=function(){goto(h.id);setActive(h.id)};
      box.appendChild(card);
    });
  }
  search.addEventListener('input',doSearch);
  $('searchClear').onclick=function(){search.value='';doSearch();search.focus()};

  /* ---------- 主题 / 字号 ---------- */
  var THEME_KEYS=['','sky','forest','midnight'];
  var THEME_NAMES=['科技蓝','浅蓝色','松石绿','午夜黑'];
  var themeIdx=Math.max(0,THEME_KEYS.indexOf(document.body.dataset.theme||''));
  $('btnTheme').onclick=function(){
    themeIdx=(themeIdx+1)%THEME_KEYS.length;
    document.body.dataset.theme=THEME_KEYS[themeIdx];
    $('btnTheme').title='当前：'+THEME_NAMES[themeIdx];
  };
  var fontIdx=0,FONTS=[13.5,15,17];
  $('btnFont').onclick=function(){
    fontIdx=(fontIdx+1)%FONTS.length;
    document.querySelector('.doc').style.fontSize=FONTS[fontIdx]+'px';
  };

  /* ---------- 快捷键 ---------- */
  document.addEventListener('keydown',function(e){
    if(e.altKey&&e.key==='ArrowLeft'){e.preventDefault();step(-1)}
    if(e.altKey&&e.key==='ArrowRight'){e.preventDefault();step(1)}
    if((e.ctrlKey||e.metaKey)&&e.key==='f'){e.preventDefault();search.focus();search.select()}
  });
  /* 父窗口可通过 postMessage 指定主题：{type:'help-theme',theme:'sky'} */
  window.addEventListener('message',function(e){
    var d=e.data;
    if(d&&d.type==='help-theme'&&THEME_KEYS.indexOf(d.theme)>=0){document.body.dataset.theme=d.theme}
    if(d&&d.type==='help-goto'&&d.id){goto(d.id);setActive(d.id)}
  });
  updateNav();
})();
</script>
</body>
</html>
"""


def render(source: Path, doc_title: str, doc_meta: str) -> str:
    """把任意 Markdown 渲染成单文件 Web CHM 页面。"""
    intro_html, chapters = parse_manual(source.read_text(encoding="utf-8"))
    data = json.dumps({"chapters": chapters}, ensure_ascii=False).replace("</", "<\\/")

    # 章节 HTML：每章一个 section，每块带 id 锚点
    parts: list[str] = []
    for ch in chapters:
        parts.append(f'<section class="chapter" id="{ch["id"]}"><h2>{html.escape(ch["title"])}</h2>')
        for b in ch["blocks"]:
            parts.append(f'<div id="{b["id"]}">')
            if b["title"]:
                parts.append(f'<h3>{html.escape(b["title"])}</h3>')
            parts.append(b["html"])
            parts.append("</div>")
        parts.append("</section>")
    chapters_html = "\n".join(parts)

    return (
        TEMPLATE.replace("__INTRO__", intro_html)
        .replace("__CHAPTERS__", chapters_html)
        .replace("__DATA__", data)
        .replace("__DOC_TITLE__", doc_title)
        .replace("__DOC_META__", doc_meta)
        .replace("__VERSION__", VERSION)
        .replace("__THEME__", "ocean")
    )


def build() -> str:
    """构建平台操作手册 Web CHM（内嵌版 + 离线版）。"""
    page = render(
        SRC,
        "自助运维助手 操作手册",
        "版本 v0.1.0 ｜ 适用对象：网络运维工程师、管理员 ｜ 最后更新：2026-12-04",
    )
    WEB_HELP.parent.mkdir(parents=True, exist_ok=True)
    WEB_HELP.write_text(page, encoding="utf-8")
    STANDALONE.write_text(page, encoding="utf-8")
    print(f"Web CHM OK: {WEB_HELP} ({WEB_HELP.stat().st_size} bytes)")
    print(f"Web CHM OK: {STANDALONE} ({STANDALONE.stat().st_size} bytes)")
    return str(WEB_HELP)


def build_ztp_guide() -> str:
    """构建独立的《零配开局实施指南》单文件 Web CHM。"""
    src = HERE / "ZTP_GUIDE.md"
    out = HERE / "零配开局实施指南_WebCHM.html"
    if not src.exists():
        print("ZTP guide source not found, skip:", src)
        return ""
    page = render(
        src,
        "零配开局（ZTP）实施指南",
        "版本 v1.0 ｜ 适用：自助运维助手 v0.1.0 ｜ 更新：2026-12-04",
    )
    out.write_text(page, encoding="utf-8")
    print(f"ZTP Guide Web CHM OK: {out} ({out.stat().st_size} bytes)")
    return str(out)


if __name__ == "__main__":
    build()
    build_ztp_guide()
