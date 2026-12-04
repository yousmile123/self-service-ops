"""把 OPERATIONS_MANUAL.md 生成 PDF 与 CHM。

用法（项目根目录）：
    .venv/Scripts/python.exe docs/manual/build_manual.py

产出：
    docs/manual/自助运维助手操作手册.pdf
    docs/manual/chm/  （HTML Help 工程：.hhp/.hhc/.hhk + 分章 HTML）
    docs/manual/自助运维助手操作手册.chm  （系统能找到 hhc.exe 时自动生成）

依赖：markdown（已装）；PDF 用本机 Microsoft Edge 无头打印，无需额外 Python 包。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
SRC = HERE / "OPERATIONS_MANUAL.md"
PDF_OUT = HERE / "自助运维助手操作手册.pdf"
CHM_DIR = HERE / "chm"
CHM_OUT = HERE / "自助运维助手操作手册.chm"

CSS = """
:root { --primary:#1668DC; --ink:#1F2733; --sub:#5B6577; --border:#E5E8EF; }
* { box-sizing:border-box; }
body { font-family:"Microsoft YaHei","Segoe UI",sans-serif; color:var(--ink);
       font-size:13px; line-height:1.75; margin:0; padding:28px 40px 60px; max-width:960px; margin:0 auto; }
h1 { font-size:26px; color:var(--primary); border-bottom:3px solid var(--primary); padding-bottom:12px; margin:0 0 8px; }
h2 { font-size:19px; color:#0E4FA8; border-left:4px solid var(--primary); padding-left:10px;
     margin:30px 0 12px; page-break-after:avoid; }
h3 { font-size:15px; color:var(--ink); margin:20px 0 8px; page-break-after:avoid; }
h4 { font-size:13px; margin:14px 0 6px; }
p { margin:8px 0; }
strong { color:#0E4FA8; }
table { border-collapse:collapse; width:100%; margin:12px 0; font-size:12px; page-break-inside:avoid; }
th { background:var(--primary); color:#fff; text-align:left; padding:7px 10px; border:1px solid var(--primary); }
td { border:1px solid var(--border); padding:6px 10px; vertical-align:top; }
tr:nth-child(even) td { background:#F7F9FC; }
code { font-family:Consolas,monospace; background:#F1F4F9; border:1px solid var(--border);
       border-radius:3px; padding:1px 5px; font-size:12px; color:#B42318; }
pre { background:#151B26; color:#C9D5E4; padding:14px 16px; border-radius:6px; overflow:auto;
      line-height:1.6; page-break-inside:avoid; }
pre code { background:transparent; border:0; color:inherit; padding:0; }
ul,ol { padding-left:24px; margin:8px 0; }
li { margin:4px 0; }
hr { border:0; border-top:1px solid var(--border); margin:24px 0; }
blockquote { border-left:3px solid var(--primary); background:#F4F8FF; margin:10px 0; padding:8px 14px; color:var(--sub); }
.cover { text-align:center; padding:80px 0 50px; }
.cover h1 { font-size:34px; border:0; }
.cover .ver { color:var(--sub); margin-top:14px; }
@page { size:A4; margin:18mm 16mm; }
"""


def html_body(md_text: str) -> str:
    return markdown.markdown(md_text, extensions=["tables", "fenced_code", "sane_lists"])


def build_html_doc(body: str, title: str = "自助运维助手 操作手册") -> str:
    return (
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>{title}</title><style>{CSS}</style></head><body>{body}</body></html>"
    )


def build_pdf() -> bool:
    """用 Microsoft Edge 无头模式把 HTML 打印为 PDF。"""
    edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if not edge.exists():
        edge = Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")
    if not edge.exists():
        print("PDF: 未找到 Microsoft Edge，跳过")
        return False
    html = build_html_doc(html_body(SRC.read_text(encoding="utf-8")))
    tmp = HERE / "_manual_print.html"
    tmp.write_text(html, encoding="utf-8")
    profile = HERE / "_edge_profile"
    cmd = [
        str(edge), "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
        f"--user-data-dir={profile}", "--disable-extensions", "--no-pdf-header-footer",
        f"--print-to-pdf={PDF_OUT}", tmp.as_uri(),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    shutil.rmtree(profile, ignore_errors=True)
    tmp.unlink(missing_ok=True)
    if PDF_OUT.exists() and PDF_OUT.stat().st_size > 10000:
        print(f"PDF OK: {PDF_OUT} ({PDF_OUT.stat().st_size} bytes)")
        return True
    print("PDF FAIL:", r.stderr[-500:] if r.stderr else "unknown")
    return False


def split_sections(md_text: str) -> list[tuple[str, str]]:
    """按二级标题拆分章节，返回 [(标题, markdown 正文)]。"""
    parts = re.split(r"(?m)^## ", md_text)
    sections: list[tuple[str, str]] = []
    for part in parts[1:]:
        lines = part.split("\n", 1)
        title = lines[0].strip()
        body = "## " + (lines[1] if len(lines) > 1 else "")
        sections.append((title, body))
    return sections


def safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", s).strip("_")[:40]


def build_chm_project() -> bool:
    """生成 HTML Help Workshop 工程（.hhp/.hhc/.hhk + 分章 HTML）。"""
    if CHM_DIR.exists():
        shutil.rmtree(CHM_DIR)
    CHM_DIR.mkdir(parents=True)
    md_text = SRC.read_text(encoding="utf-8")
    sections = split_sections(md_text)
    intro = md_text.split("## ", 1)[0]  # 封面/前言部分

    # pyhhc 要求文件名 ASCII：用序号命名，中文标题放在目录/索引的 Name 字段。
    files: list[tuple[str, str, str]] = [("topic00", "前言", intro)]
    for i, (title, body) in enumerate(sections, start=1):
        files.append((f"topic{i:02d}", title, body))

    # 逐章 HTML
    for name, title, body in files:
        (CHM_DIR / f"{name}.html").write_text(
            build_html_doc(html_body(body), title=title), encoding="utf-8"
        )

    # .hhc 目录（Name 中文，Local ASCII）
    hhc = [
        "<!DOCTYPE HTML PUBLIC \"-//IETF//DTD HTML//EN\">",
        "<HTML><HEAD><meta name=\"GENERATOR\" content=\"Self-Service Ops Manual Builder\"></HEAD><BODY>",
        "<OBJECT type=\"text/sitemap\">",
        "<param name=\"Name\" value=\"自助运维助手 操作手册\">",
        "<param name=\"Local\" value=\"topic00.html\">",
        "</OBJECT><UL>",
    ]
    for name, title, _ in files[1:]:
        hhc += [
            "<LI> <OBJECT type=\"text/sitemap\">",
            f"<param name=\"Name\" value=\"{title}\">",
            f"<param name=\"Local\" value=\"{name}.html\">",
            "</OBJECT>",
        ]
    hhc += ["</UL></BODY></HTML>"]
    (CHM_DIR / "manual.hhc").write_text("\n".join(hhc), encoding="utf-8")

    # .hhk 索引
    hhk = [
        "<!DOCTYPE HTML PUBLIC \"-//IETF//DTD HTML//EN\">",
        "<HTML><HEAD></HEAD><BODY><UL>",
    ]
    keywords = ["登录", "权限", "资源管理", "凭证", "模板", "下发", "巡检", "备份", "快速开局", "ZTP", "合规", "审计", "系统设置", "拓扑"]
    for kw in keywords:
        target = next((n for n, title, _ in files if kw in title), "topic00")
        hhk += [
            "<LI> <OBJECT type=\"text/sitemap\">",
            f"<param name=\"Name\" value=\"{kw}\">",
            f"<param name=\"Local\" value=\"{target}.html\">",
            "</OBJECT>",
        ]
    hhk += ["</UL></BODY></HTML>"]
    (CHM_DIR / "manual.hhk").write_text("\n".join(hhk), encoding="utf-8")

    # .hhp 工程
    hhp = [
        "[OPTIONS]",
        "Compatibility=1.1 or later",
        "Compiled file=manual.chm",
        "Contents file=manual.hhc",
        "Index file=manual.hhk",
        "Default topic=topic00.html",
        "Display compile progress=No",
        "Language=0x804",
        "Title=Self-Service Ops Manual",
        "",
        "[FILES]",
    ]
    hhp += [n + ".html" for n, _, _ in files]
    hhp += ["", "[INFOTYPES]"]
    (CHM_DIR / "manual.hhp").write_text("\n".join(hhp), encoding="utf-8")

    print(f"CHM 工程 OK: {CHM_DIR} ({len(files)} 个章节)")
    return True


def compile_chm() -> bool:
    """编译 CHM：优先 pyhhc（纯 Python，免安装），回退 hhc.exe。"""
    hhp = CHM_DIR / "manual.hhp"
    ascii_chm = CHM_DIR / "manual.chm"
    try:
        from pyhhc import HHPProject, compile_chm as py_compile
        # pyhhc 对非 ASCII 路径敏感：在纯 ASCII 的工程目录内编译，再复制到中文文件名。
        project = HHPProject.parse(str(hhp))
        py_compile(project)
        if ascii_chm.exists() and ascii_chm.stat().st_size > 10000:
            shutil.copyfile(ascii_chm, CHM_OUT)
            print(f"CHM OK (pyhhc): {CHM_OUT} ({CHM_OUT.stat().st_size} bytes)")
            return True
        print("pyhhc 编译未产出文件，尝试 hhc.exe")
    except Exception as exc:
        print("pyhhc 不可用:", str(exc)[:200])

    candidates = [
        Path(r"C:\Program Files (x86)\HTML Help Workshop\hhc.exe"),
        Path(r"C:\Program Files\HTML Help Workshop\hhc.exe"),
    ]
    shutil.which("hhc")
    hhc = next((p for p in candidates if p.exists()), None)
    if not hhc:
        print("CHM 编译器未安装：已生成 .hhp 工程，可用 HTML Help Workshop 打开编译")
        return False
    r = subprocess.run([str(hhc), str(hhp)], cwd=CHM_DIR,
                       capture_output=True, text=True, timeout=120)
    if CHM_OUT.exists() and CHM_OUT.stat().st_size > 10000:
        print(f"CHM OK: {CHM_OUT} ({CHM_OUT.stat().st_size} bytes)")
        return True
    print("CHM 编译失败:", (r.stdout or r.stderr)[-500:])
    return False


def main() -> None:
    build_pdf()
    build_chm_project()
    compile_chm()


if __name__ == "__main__":
    main()
