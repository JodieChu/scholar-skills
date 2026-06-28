# scholar-skills · 学术文献查询与综述（Claude Code Skills）

两个配套的 Claude Code 技能，用 **OpenAlex / Semantic Scholar / arXiv 真实 API** 取学术数据（真标题 + 真 DOI + 真被引），**杜绝 AI 编造文献**。给投资人/非科学家读懂的学术综述用。

| 技能 | 干什么 | 触发 |
|------|--------|------|
| **scholar-lit** | 按**学者名**查他发表的论文，输出学者画像 + 研究主线 + 代表作 + 近期方向 + 投资/合作视角 | "查 XX 的论文""总结 XX 的学术成果""这位教授学术怎么样" |
| **scholar-topic** | 按**领域主题**查被引最高/最受关注的论文，加工成给非专家读懂的**叙事性领域综述**（非子弹列表） | "研究某领域的论文""这个方向的研究脉络""帮我读懂某技术前沿" |

两者分工：scholar-lit 按人查、scholar-topic 按主题查，配合使用。

---

## 特点

- **真实数据不编造**：所有论文标题/DOI/被引/摘要均来自 OpenAlex（主源）+ Semantic Scholar（CS/AI 补强）+ arXiv（前沿预印本）真实 API。
- **零第三方依赖**：纯 Python 标准库（`urllib`/`ssl`/`json`/`xml`），无需 `pip install`。
- **自动消歧**：同名学者按机构/领域消歧。
- **面向非专家**：术语给全称+解释，叙事性输出。

---

## 安装（Windows / 任意机器通用）

### 1. 放置技能
把 `scholar-lit/` 和 `scholar-topic/` 两个文件夹放进 Claude Code 的 skills 目录：
- **Windows**：`C:\Users\<你>\.claude\skills\`
- **Mac/Linux**：`~/.claude/skills/`

```bash
# 示例（在本 repo 根目录）
# Windows PowerShell:
Copy-Item -Recurse scholar-lit  $HOME\.claude\skills\
Copy-Item -Recurse scholar-topic $HOME\.claude\skills\
# Mac/Linux:
cp -R scholar-lit scholar-topic ~/.claude/skills/
```

### 2. 适配脚本路径（重要）
两个 `SKILL.md` 里写的脚本路径是 Mac 的绝对路径（`/Users/jodiechu/.claude/skills/...`）。**Windows 端 Claude 安装时需把 SKILL.md 内的脚本调用路径改成本机路径**，例如：
- Mac：`/usr/bin/python3 ~/.claude/skills/scholar-lit/scripts/scholar_pubs.py`
- Windows：`python C:\Users\<你>\.claude\skills\scholar-lit\scripts\scholar_pubs.py`

（Windows 用 `python` 或 `py`，不是 `/usr/bin/python3`。）

### 3. 网络/代理（按需）
脚本默认走本机代理 `http://127.0.0.1:7890`（Mac 上的 Clash）。**可用环境变量覆盖**：
- 能直连 OpenAlex/arXiv 的网络：设 `SCHOLAR_PROXY=`（空）走直连，或设成你自己的代理地址。
- 国内通常需要代理才能稳定访问 OpenAlex。

```bash
# Windows PowerShell 临时直连示例：
$env:SCHOLAR_PROXY=""
# 或指定自己的代理：
$env:SCHOLAR_PROXY="http://127.0.0.1:7897"
```

### 4. 可选：Semantic Scholar API Key（提升 CS/AI 召回）
scholar-topic 跑 CS/AI 类主题（机器学习/世界模型等）时，建议设 Semantic Scholar key，否则免费额度会被限流（429）跳过：
```bash
# 申请：https://www.semanticscholar.org/product/api#api-key-form
$env:SEMANTIC_SCHOLAR_API_KEY="你的key"
```
不设也能跑，只是 CS 类召回打折（OpenAlex 对期刊类如量子/光电/材料/生物覆盖很好，不受影响）。

### 5. 输出存放
SKILL.md 里默认把综述存到 Obsidian vault 的 `04-Research/[赛道]/`。Windows 端 vault 路径不同（`D:\Users\chujo\Documents\JodieVault\`），Claude 会按本机 vault 规范存放。

---

## 快速验证
```bash
# 查学者（中文学者用拼音最准）
python scholar-lit/scripts/scholar_pubs.py "Huisheng Peng" --institution Fudan --field "materials"

# 查主题领域综述
python scholar-topic/scripts/scholar_topic.py "CPO co-packaged optics" --since 2022
```
能返回真实论文（带 DOI、被引数）即安装成功。若超时报错，多半是网络/代理问题，见第 3 步。

---

> 数据源：OpenAlex（免费、polite pool）、Semantic Scholar（可选 key）、arXiv、Crossref。
> 用途：学术文献查询与综述，**不写论文、不审稿**。
