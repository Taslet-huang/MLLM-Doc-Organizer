"""
HTML 转换模块：Markdown → HTML → PDF
支持图片嵌入、LaTeX 数学公式、贴纸(sticker)自动插入、打印优化CSS
"""
import os
import re
import base64
import tempfile
from typing import Optional, Dict, List, Tuple

import markdown
from markdown.extensions import codehilite, tables, fenced_code

# KaTeX 渲染: 需要安装 katex 包 (node-katex 或使用 mathjax CDN)
# 我们使用 server-side 渲染方案：先用占位符保留 LaTeX，生成 HTML 后用客户端 KaTeX 渲染

STICKER_PLACEHOLDER = '@@STICKER@@'
IMAGE_PLACEHOLDER = '@@EMBED_IMAGE@@'


def _image_to_base64_data_uri(image_path: str) -> str:
    """将图片文件转换为 base64 data URI"""
    with open(image_path, 'rb') as f:
        data = base64.b64encode(f.read()).decode('utf-8')
    ext = os.path.splitext(image_path)[1].lower()
    mime_map = {
        '.png': 'image/png',
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.gif': 'image/gif',
        '.bmp': 'image/bmp',
        '.webp': 'image/webp',
    }
    mime = mime_map.get(ext, 'image/png')
    return f'data:{mime};base64,{data}'


import re as _re


_LATEX_INLINE_RE = _re.compile(r'\\\((.+?)\\\)', _re.DOTALL)
_LATEX_DISPLAY_RE = _re.compile(r'\\\[(.+?)\\\]', _re.DOTALL)
_DOLLAR_BLOCK_RE = _re.compile(r'\$\$(.+?)\$\$', _re.DOTALL)
_MATH_PH_RE = _re.compile(r'@@MATHBLOCK_(\d+)@@')


def _protect_math_blocks(text: str) -> tuple:
    """
    Extract $$...$$ display math blocks and replace with placeholders.
    This prevents nl2br from inserting <br> inside math environments.
    Returns (text_with_placeholders, list_of_block_dicts)
    """
    blocks = []
    idx = 0
    def replacer(m):
        nonlocal idx
        formula = m.group(1).strip()
        blocks.append({'type': 'display', 'formula': formula, 'placeholder': f'@@MATHBLOCK_{idx}@@'})
        idx += 1
        return f'@@MATHBLOCK_{idx-1}@@'
    protected = _DOLLAR_BLOCK_RE.sub(replacer, text)
    return protected, blocks


def _restore_math_blocks(html: str, blocks: list) -> str:
    """Restore math block placeholders in HTML output"""
    for b in blocks:
        html = html.replace(b['placeholder'], f'$$\n{b["formula"]}\n$$')
    return html


def markdown_to_html(
    markdown_text: str,
    original_image_path: Optional[str] = None,
    stickers: Optional[List[Dict]] = None,
    title: str = '数字化文档',
    embed_images: bool = True,
) -> str:
    """
    将 Markdown 文本转换为完整的 HTML 文档。

    参数:
        markdown_text: Markdown 格式的文本内容
        original_image_path: 原始上传图片路径，用于嵌入原图
        stickers: 贴纸列表 [{'path': str, 'position_marker': str, 'label': str}, ...]
        title: HTML 文档标题
        embed_images: 是否将图片以 base64 形式嵌入 HTML（True 适合单文件分发）

   返回:
        完整的 HTML 文档字符串
    """
    # 0. 保护 LaTeX \(...\) / \[...\] 不被 Markdown 解析器当作转义符吃掉
    #    将 \(...\) 替换为 $...$，将 \[...\] 替换为 $$...$$
    processed_md = _LATEX_DISPLAY_RE.sub(r'$$\n\1\n$$', markdown_text)
    processed_md = _LATEX_INLINE_RE.sub(r'$\1$', processed_md)

    # 0b. 保护 $$...$$ 块不被 nl2br 破坏
    protected_md, math_blocks = _protect_math_blocks(processed_md)
    processed_md = protected_md

    # 1. 处理 sticker 占位符替换
    sticker_placements: List[Tuple[int, Dict]] = []
    if stickers:
        for sticker in stickers:
            marker = sticker.get('position_marker', '')
            if marker and marker in processed_md:
                idx = processed_md.find(marker)
                if idx >= 0:
                    sticker_placements.append((idx, sticker))

    # 2. Md → HTML (使用 markdown 库)
    md_extensions = [
        'markdown.extensions.extra',      # tables, fenced_code, footnotes 等
        'markdown.extensions.codehilite', # 代码高亮
        'markdown.extensions.toc',        # 目录
        'markdown.extensions.nl2br',      # 换行转 <br>
        'markdown.extensions.sane_lists', # 更好的列表处理
    ]
    md = markdown.Markdown(extensions=md_extensions, output_format='html5')
    body_html = md.convert(processed_md)

    # 1b. 恢复 $$...$$ 数学块（替换占位符回 $$
    if math_blocks:
        body_html = _restore_math_blocks(body_html, math_blocks)

    # 1c. 嵌入 Markdown 语法中的贴纸图片（用户自行插入的 ![sticker](stickers/*.png)）
    #     将相对路径转换为 base64 data URI，确保 HTML 导出后图片可见
    import re as _re2
    _sticker_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), 'stickers'))
    def _embed_sticker_img(m):
        src = ''
        alt = ''
        for part in m.group(0).split():
            if part.startswith('src='):
                src = part.strip('"\'>').replace('src=', '', 1)
            elif part.startswith('alt='):
                alt = part.strip('"\'>').replace('alt=', '', 1)
        if 'stickers' not in src and 'stickers' not in alt:
            return m.group(0)
        fname = os.path.basename(src)
        candidate = os.path.join(_sticker_dir, fname)
        if os.path.exists(candidate):
            data_uri = _image_to_base64_data_uri(candidate)
            return f'<img src="{data_uri}" alt="{alt}" class="sticker-embed">'
        return m.group(0)
    body_html = _re2.sub(r'<img\s[^>]*src="[^"]*stickers[^"]*"[^>]*>', _embed_sticker_img, body_html)

    # 3. 生成 sticker 的 HTML 片段
    stickers_html = ''
    if sticker_placements:
        stickers_html = _build_stickers_section(sticker_placements, embed_images)

    # 4. 嵌入原始图片
    embedded_original = ''
    if original_image_path and os.path.exists(original_image_path) and embed_images:
        data_uri = _image_to_base64_data_uri(original_image_path)
        embedded_original = f'<div class="original-image-container"><h2>📷 原始扫描图片</h2><img src="{data_uri}" alt="原始扫描图片" class="original-image"></div>'

    # 5. 构建完整 HTML
    html = _build_full_html(title, body_html, embedded_original, stickers_html)

    return html


def _build_stickers_section(sticker_placements: List[Tuple[int, Dict]], embed_images: bool) -> str:
    """构建贴纸展示区域的 HTML"""
    stickers_html = '<div class="stickers-section"><h2>🔍 提取的图像区域（黑白贴纸）</h2><div class="stickers-grid">'
    for _, sticker in sticker_placements:
        path = sticker.get('path', '')
        label = sticker.get('label', '贴纸')
        if path and os.path.exists(path):
            if embed_images:
                src = _image_to_base64_data_uri(path)
            else:
                src = path
            stickers_html += f'''
            <div class="sticker-card">
                <img src="{src}" alt="{label}" class="sticker-image">
                <p class="sticker-label">{label}</p>
            </div>'''
    stickers_html += '</div></div>'
    return stickers_html


def _build_full_html(
    title: str,
    body_html: str,
    original_image_html: str,
    stickers_html: str,
) -> str:
    """构建完整的 HTML 文档结构，包含样式、math 支持、打印优化"""
    return f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title}</title>
    <!-- KaTeX 数学公式渲染 -->
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.css">
    <script src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/contrib/auto-render.min.js"></script>
    <!-- 基础样式 -->
    <style>
        :root {{
            --primary: #1a56db;
            --bg: #f8f9fa;
            --card-bg: #ffffff;
            --text: #1f2937;
            --text-secondary: #6b7280;
            --border: #e5e7eb;
            --radius: 8px;
        }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
            background: var(--bg);
            color: var(--text);
            line-height: 1.8;
            max-width: 900px;
            margin: 0 auto;
            padding: 24px 16px 60px;
        }}
        h1 {{ font-size: 1.8rem; border-bottom: 2px solid var(--primary); padding-bottom: 8px; margin: 24px 0 16px; }}
        h2 {{ font-size: 1.4rem; margin: 20px 0 12px; color: var(--primary); }}
        h3 {{ font-size: 1.15rem; margin: 16px 0 8px; }}
        p {{ margin: 8px 0; }}
        ul, ol {{ padding-left: 24px; margin: 8px 0; }}
        li {{ margin: 4px 0; }}
        blockquote {{
            border-left: 4px solid var(--primary);
            padding: 8px 16px;
            margin: 12px 0;
            background: #f0f4ff;
            border-radius: 0 var(--radius) var(--radius) 0;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin: 12px 0;
            font-size: 0.95rem;
        }}
        th, td {{
            border: 1px solid var(--border);
            padding: 8px 12px;
            text-align: left;
        }}
        th {{ background: #eef2ff; font-weight: 600; }}
        tr:nth-child(even) {{ background: #f9fafb; }}
        code {{
            background: #f1f5f9;
            padding: 2px 6px;
            border-radius: 4px;
            font-family: "JetBrains Mono", "Fira Code", monospace;
            font-size: 0.9em;
        }}
        pre {{
            background: #1e293b;
            color: #e2e8f0;
            padding: 16px;
            border-radius: var(--radius);
            overflow-x: auto;
            margin: 12px 0;
        }}
        pre code {{ background: none; padding: 0; color: inherit; }}

        /* 原始图片 */
        .original-image-container {{
            margin: 24px 0;
            padding: 16px;
            background: var(--card-bg);
            border-radius: var(--radius);
            border: 1px solid var(--border);
        }}
        .original-image-container h2 {{
            margin-top: 0;
            font-size: 1.1rem;
        }}
        .original-image {{
            max-width: 100%;
            border-radius: var(--radius);
            box-shadow: 0 2px 8px rgba(0,0,0,0.08);
        }}

        /* 贴纸区域 */
        .stickers-section {{
            margin: 24px 0;
            padding: 16px;
            background: var(--card-bg);
            border-radius: var(--radius);
            border: 1px solid var(--border);
        }}
        .stickers-section h2 {{
            margin-top: 0;
            font-size: 1.1rem;
        }}
        .stickers-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
            gap: 16px;
            margin-top: 12px;
        }}
        .sticker-card {{
            background: #f9fafb;
            border: 1px solid var(--border);
            border-radius: var(--radius);
            padding: 8px;
            text-align: center;
        }}
        .sticker-image {{
            max-width: 100%;
            max-height: 200px;
            border-radius: 4px;
            background: white;
        }}
        .sticker-label {{
            font-size: 0.85rem;
            color: var(--text-secondary);
            margin-top: 6px;
        }}

        /* KaTeX 公式居中 */
        .katex-display {{ margin: 1em 0; text-align: center; }}
        .katex {{ font-size: 1.1em; }}

        /* 打印样式 */
        @media print {{
            body {{
                background: white;
                max-width: 100%;
                padding: 0;
                font-size: 12pt;
                line-height: 1.6;
            }}
            .stickers-section, .original-image-container {{
                break-inside: avoid;
                border: 1px solid #ccc;
            }}
            h1 {{ font-size: 18pt; }}
            h2 {{ font-size: 14pt; }}
            h3 {{ font-size: 12pt; }}
            pre, code {{ font-size: 9pt; }}
            table {{ font-size: 10pt; }}
            @page {{
                margin: 2cm;
                size: A4;
            }}
        }}

        /* 响应式 - 移动端 */
        @media (max-width: 640px) {{
            body {{ padding: 12px 8px 40px; }}
            h1 {{ font-size: 1.4rem; }}
            h2 {{ font-size: 1.15rem; }}
            .stickers-grid {{
                grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
            }}
        }}
    </style>
</head>
<body>
    <header>
        <h1>{title}</h1>
    </header>
    <main class="document-content">
        {body_html}
    </main>
    {original_image_html}
    {stickers_html}
    <footer style="margin-top: 40px; padding-top: 20px; border-top: 1px solid var(--border); text-align: center; color: var(--text-secondary); font-size: 0.85rem;">
        <p>由笔记扫描器自动生成 | 生成时间: <span id="gen-time"></span></p>
    </footer>
    <script>
        // 自动渲染 KaTeX 公式
        document.addEventListener("DOMContentLoaded", function() {{
            renderMathInElement(document.body, {{
                delimiters: [
                    {{left: "$$", right: "$$", display: true}},
                    {{left: "$", right: "$", display: false}},
                    {{left: "\\\\[", right: "\\\\]", display: true}},
                    {{left: "\\\\(", right: "\\\\)", display: false}}
                ],
                throwOnError: false,
                strict: false
            }});
            document.getElementById('gen-time').textContent = new Date().toLocaleString('zh-CN');
        }});
    </script>
</body>
</html>'''


def html_to_pdf(html_content: str, output_path: Optional[str] = None) -> Tuple[bool, str, Optional[bytes]]:
    """
    将 HTML 内容转换为 PDF 文件。

    参数:
        html_content: HTML 文档字符串
        output_path: PDF 输出路径。如为 None，则返回 bytes 并写入临时文件

    返回:
        (success, output_path_or_error, pdf_bytes_or_none)
    """
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as e:
        msg = (
            'PDF 转换不可用。WeasyPrint 需要 GTK3+ 系统库。\n'
            '安装方式：\n'
            '  1. 下载 GTK3 运行时: https://github.com/tschoonj/GTK-for-Windows/releases\n'
            '  2. 或将 HTML 保存后用浏览器打印为 PDF\n'
            f'  技术细节: {str(e)}'
        )
        return (False, msg, None)

    try:
        pdf_bytes = HTML(string=html_content).write_pdf()

        if output_path is None:
            tmp = tempfile.NamedTemporaryFile(suffix='.pdf', delete=False)
            output_path = tmp.name
            tmp.close()

        with open(output_path, 'wb') as f:
            f.write(pdf_bytes)

        return (True, output_path, pdf_bytes)

    except Exception as e:
        return (False, f'PDF 生成失败: {str(e)}', None)


def get_export_formats() -> Dict[str, str]:
    """返回支持的导出格式列表"""
    return {
        'html': 'HTML 文档（含内嵌图片）',
        'pdf': 'PDF 文档（A4 打印优化）',
        'md': 'Markdown 源文件',
    }
