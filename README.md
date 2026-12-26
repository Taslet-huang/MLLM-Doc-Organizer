# 📝 智能笔记扫描器 - 基于多模态大模型的文档整理系统

一个基于 Flask 和豆包多模态 API 的智能笔记扫描系统，能够将手写笔记、印刷文档、白板内容快速转换为结构化的 Markdown 格式，支持数学公式识别、文档管理、错题本等丰富功能。

## ✨ 功能特性

### 核心文档扫描

- 🖼️ **多类型文档支持**：上传手写笔记、白板内容、印刷文档等多种类型的图片
- 🎯 **AI 智能识别**：基于多模态大模型的 OCR 技术，精准识别文字、表格和数学公式
- 📝 **结构化输出**：自动生成包含标题、列表、表格、LaTeX 数学公式的 Markdown 格式
- 🔍 **智能搜索**：支持 SQLite FTS5 全文搜索和 LLM 语义搜索
- 📤 **多格式导出**：支持导出为 HTML、PDF 和 Markdown 文件
- 🎨 **YOLO 布局检测**：自动识别图中的图表、表格、公式并生成贴纸

### 📚 错题本模式 (Quiz Mode)

- ✅ **模式切换**：在上传页面一键切换「错题本模式」
- 📋 **智能提取**：上传试卷/作业图片，AI 自动提取题目、答案、题型和知识点
- 📖 **错题管理**：点击「加入错题本」按钮，将题目保存到浏览器 localStorage
- 🔎 **错题筛选**：错题本页面支持按题型、难度、知识点筛选
- 📝 **完整记录**：每道题记录题干、答案、题型、难度、知识点、错误原因、解题思路

### 🏷️ 标签管理与内容保存

- 📌 **标签编辑**：在文档详情弹窗中直接编辑文档标签
- ⚡ **即时保存**：添加和删除标签即时保存到 SQLite 数据库（自动更新 FTS 索引）
- 🎨 **标签展示**：标签以美观的芯片样式展示，支持点击删除
- 💾 **内容回写**：编辑后的 Markdown 内容可保存回数据库
- ✔️ **保存状态**：保存后显示确认状态指示器

### 📦 批量多页扫描

- 📥 **多图上传**：通过「批量」标签页一次性上传多张图片
- 🔗 **顺序处理**：图片按上传顺序依次处理，结果自动合并为一份文档
- 📑 **自动分页**：自动添加分页分隔符和生成目录
- 👁️ **实时预览**：完整的 Markdown 预览和导出功能
- 📊 **进度指示**：处理过程中显示当前页码进度

### 🖼️ 图片预处理

- 🔄 **EXIF 自动旋转**：自动处理手机拍摄的任意方向照片
- ⚡ **CLAHE 对比度增强**：针对低光/高光图片进行对比度优化
- 🧹 **自适应降噪**：在保持边缘清晰度的同时去除噪点
- ✨ **轻量级锐化**：使用轻微的非锐化掩膜恢复文字清晰度
- 🔧 **自动执行**：所有上传图片在调用 API 前自动进行预处理

## 🚀 快速开始

### 环境要求

- Python 3.8+
- 有效的豆包（火山引擎方舟）API 密钥
- mimo的API密钥



### 安装步骤

**安装依赖**

```bash
pip install -r requirements.txt
```

**配置环境变量**

编辑 `.env` 文件，添加以下配置：

```env
FLASK_HOST=0.0.0.0
FLASK_PORT=5000
FLASK_DEBUG=True
DOUBAO_API_KEY=your_api_key_here
```

**启动服务**

```bash
python run.py
```

**访问应用**

打开浏览器访问：`http://localhost:5000`

## 📖 使用说明

### 前端标签页

- **Upload** — 单张图片上传，支持普通/错题本模式切换
- **Search** — FTS 关键词搜索 + AI 语义搜索
- **Documents** — 查看、管理已保存文档，支持标签编辑
- **Batch** — 多图片批量扫描，自动合并
- **QuizBook** — 查看和管理已保存的错题（localStorage）

### 上传文档

1. **拖拽上传**：直接将图片拖拽到上传区域
2. **选择文件**：点击「选择图片」按钮，从本地选择图片文件
3. **拍照上传**：点击「拍照上传」按钮，使用摄像头拍摄文档

### 查看结果

上传完成后，系统会自动进行识别和处理：

- **编辑器区域**：显示原始 Markdown 文本，可进行编辑修改
- **预览区域**：实时渲染 Markdown 格式，支持数学公式显示
- **导出功能**：支持导出为 Markdown、HTML、PDF 文件

## 🔧 技术架构

### 后端

| 模块                | 说明                    |
| ----------------- | --------------------- |
| **Flask**         | 轻量级 Web 框架，处理 HTTP 请求 |
| **豆包多模态 API**     | 调用豆包 API 进行文档识别和结构化处理 |
| **SQLite + FTS5** | 文档存储和全文搜索             |
| **YOLO**          | 布局检测和贴纸提取             |
| **OpenCV**        | 图片预处理（旋转、增强、降噪、锐化）    |
| **KaTeX**         | 数学公式渲染                |

### 前端

- **Tailwind CSS**：现代化 CSS 框架，快速构建响应式界面
- **Marked.js**：Markdown 解析和渲染
- **KaTeX**：数学公式渲染支持
- **原生 JavaScript**：无依赖的前端交互逻辑

## 📁 项目结构

```
app/
├── __init__.py        # Flask 应用工厂：路由、预处理、错题/批量/标签端点
├── doubao_api.py      # 豆包 API 集成：普通/错题/批量处理模式
├── preprocess.py      # 图片预处理：EXIF 旋转、对比度、降噪、锐化
├── image_processor.py # YOLO 检测、边缘分析、贴纸生成
├── html_converter.py  # Markdown -> HTML -> PDF 转换（支持 KaTeX）
├── document_store.py  # SQLite 存储：文档、FTS 搜索、标签、错题本
├── templates/
│   └── index.html     # 单页前端（Tailwind CSS、Marked.js、KaTeX）
├── uploads/           # 上传图片临时存储
└── stickers/          # 生成的贴纸图片
run.py                 # 应用启动入口
.env                   # 环境配置（DOUBAO_API_KEY、host、port）
```

## 📝 API 接口

| 端点                            | 方法     | 描述                                           |
| ----------------------------- | ------ | -------------------------------------------- |
| `/`                           | GET    | 提供单页上传界面                                     |
| `/api/upload`                 | POST   | 上传图片，返回 Markdown                             |
| `/api/upload-quiz`            | POST   | 以错题本模式上传图片，返回结构化题目                           |
| `/api/batch-upload`           | POST   | 上传多张图片，返回合并后的 Markdown                       |
| `/api/health`                 | GET    | 健康检查                                         |
| `/api/documents`              | GET    | 列出已保存文档                                      |
| `/api/documents/<id>`         | GET    | 获取文档详情                                       |
| `/api/documents/<id>`         | DELETE | 删除文档                                         |
| `/api/documents/<id>/tags`    | PATCH  | 更新文档标签（JSON: `{"tags": "tag1,tag2"}`）        |
| `/api/documents/<id>/content` | PUT    | 保存编辑后的 Markdown（JSON: `{"markdown": "..."}`） |
| `/api/export/html/<id>`       | GET    | 导出文档为 HTML                                   |
| `/api/export/pdf/<id>`        | GET    | 导出文档为 PDF                                    |
| `/api/search?q=query`         | GET    | 全文搜索                                         |
| `/api/search/fuzzy`           | POST   | LLM 语义搜索                                     |
| `/api/tags`                   | GET    | 列出数据库中所有标签                                   |
| `/api/sticker-image`          | GET    | 通过路径获取贴纸图片                                   |

