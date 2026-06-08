from openai import OpenAI

client = OpenAI(base_url="http://192.168.0.100:8080/v1", api_key="not-needed", timeout=300)

def translate(text: str, target_lang: str = "Chinese") -> str:
   prompt = f"将以下文本翻译为 {target_lang}，注意只需要输出翻译后的结果，不要额外解释：\n\n{text}"
   resp = client.chat.completions.create(
       model="default",
       messages=[{"role": "user", "content": prompt}],
       temperature=0.7,
       top_p=0.6,
       max_tokens=4096,
   )
   return resp.choices[0].message.content.strip()

# 使用
print(translate("Hello, how are you?"))
# print(translate("Good morning", target_lang="Japanese"))
