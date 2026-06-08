import os
from openai import OpenAI

client = OpenAI(
    base_url="https://maas-coding-api.cn-huabei-1.xf-yun.com/v2",
    api_key=os.environ["XF_API_KEY"],
    timeout=1200,
)

MODEL = "astron-code-latest"


def translate_note(content: str) -> str:
    prompt = f"""将以下Markdown笔记翻译为中文。要求：
1) 保留 [[...]] wiki链接语法，链接内部文字也要翻译为中文
2) 保留YAML frontmatter格式，只翻译 description 和 source 字段的值
3) 保留所有Markdown标题和列表格式
4) 专有名词和方法论名如 Zettelkasten、PARA、GTD、MOC、Ars Contexta 保留英文不翻译
5) 技术术语如 YAML、wiki link、frontmatter、ripgrep、Markdown、MCP 保留英文不翻译
6) 只输出翻译后的笔记，不要任何解释

{content}"""

    resp = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        top_p=0.6,
        max_tokens=16384,
    )
    return resp.choices[0].message.content.strip()
