# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

Ars Contexta 研究方法论项目。`notes/` 是一个 Obsidian 知识库（249 篇英文笔记），包含知识管理系统、Agent 认知、PKM 方法论的研究声明和领域案例。`notes-zh/` 是翻译后的中文版（248 篇）。附带一套将 notes/ 批量翻译为 notes-zh/ 的 Python 工具链。

## 开发命令

```bash
uv run main.py                        # 简单翻译测试（localhost:8080）
uv run main1.py                       # 简单翻译测试（192.168.0.100:8080）
uv run translate_notes.py --all       # 完整翻译流水线（pass1 + pass2 + glossary）
uv run translate_notes.py --pass1 --workers 4        # 仅翻译，4 并发
uv run translate_notes.py --pass1 --retry             # 重试 progress.json 中标记失败的笔记
uv run translate_notes.py --pass1 --max-notes 3      # 试运行，只翻 3 篇
uv run translate_notes.py --pass2                    # 仅修复 wiki 链接 + 重命名
uv run translate_notes.py --glossary                 # 仅生成术语表
uv add <package>                      # 添加依赖
uv sync                               # 同步依赖
```

## 架构

### 翻译工具链

三份 `main*.py` 代表 LLM 接入点的三次迭代，并非同时使用：

- **`main.py`** — 早期原型，调用本地 LLM（`localhost:8080/v1`）。`translate()` 函数接受文本和目标语言，返回翻译结果。
- **`main1.py`** — 变体，将 base_url 改为 `192.168.0.100:8080`，timeout 设为 300s。其他逻辑与 main.py 相同。
- **`main2.py`** — 当前生产版本，接入讯飞 MaaS API（`maas-coding-api.cn-huabei-1.xf-yun.com`），使用 `XF_API_KEY` 环境变量。`translate_note()` 函数包含翻译提示词模板（要求保留 wiki 链接、YAML frontmatter、专有名词不翻译等规则）。被 `translate_notes.py` 直接 import。

**`translate_notes.py`** — 两阶段批量翻译流水线，是主要工作的入口：

- **Pass 1** (`--pass1`)：并发调用 `main2.translate_note()` 翻译 notes/ 下所有 .md 文件，输出到 notes-zh/。通过 `progress.json` 记录已完成/失败文件，支持断点续传。提取译文中的 `# 标题` 构建 `title_map.json`（英文标题 → 中文标题映射）。
- **Pass 2** (`--pass2`)：读取 `title_map.json`，用确定性规则替换 notes-zh/ 中所有 `[[wiki links]]` 的目标为中文标题，然后将 .md 文件名从英文重命名为中文。
- **Glossary** (`--glossary`)：基于硬编码的 `GLOSSARY_TERMS` 字典生成 `notes-zh/认知科学术语表.md`，包含认知科学、方法论、技术术语三个分类的中英文对照表，并自动关联 wiki 链接。
- `progress.json` 和 `title_map.json` 是流水线的持久化状态文件，翻译过程中原子写入（先写 .tmp 再 os.replace）。

### 知识库结构

- **`notes/`** — 英文 Obsidian vault，入口 `notes/index.md`（MOC 类型）。核心研究方向：graph-structure、agent-cognition、discovery-retrieval、processing-workflows、note-design、maintenance-patterns、design-dimensions。
- **`notes-zh/`** — 中文翻译版 vault，通过翻译流水线自动生成。
- **`.obsidian/`** — Obsidian 配置（主题、插件、工作区）。

### 关键约定

- 所有笔记为 Markdown 格式，使用 `[[wiki links]]` 建立双向链接，通过 YAML frontmatter 定义 type/role/description 等元数据字段。
- 翻译流水线依赖 `XF_API_KEY` 环境变量。`main.py` / `main1.py` 不需要。
- Python 3.13（pyproject.toml 声明 >=3.12，实际 `.python-version` 锁定 3.13）。
