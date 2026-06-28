---
name: scholar-topic
description: 给一个研究领域/主题（如 CPO、固态电池、量子纠错）→ 用 OpenAlex 真实 API 找出该领域被引最高、最受关注的论文，可限时间范围，把摘要加工成给非专家投资人读懂的"有阐述、有逻辑、能看出研究脉络与前沿"的叙事性综述（不是子弹列表）。配合 scholar-lit（按学者查）使用。
---

# scholar-topic · 主题论文研究（给投资人读的领域综述）

给一个研究主题 → 找到该领域**最有影响力、最受关注、被引最高**的论文 → 把它们加工成一篇**给半外行（科技投资人，不是科学家）读得懂的叙事性领域综述**：有阐述、有逻辑、能看出这个领域的研究脉络和最新前沿，而**不是一条条子弹列表**。

和 [[scholar-lit]] 的分工：scholar-lit 是"按**学者名**查他的论文"；scholar-topic 是"按**领域主题**查这个方向的代表作和前沿"。**所有论文数据来自 OpenAlex 真实 API，绝不编造标题/DOI/被引/摘要。**

## 触发
Jodie 说"研究某领域的论文 / 这个方向最有影响力的论文 / 这个赛道的研究脉络 / 帮我读懂某技术的前沿研究 / 某领域近年研究总结"等，即用本技能。

## 核心脚本
`/Users/jodiechu/.claude/skills/scholar-topic/scripts/scholar_topic.py`（**多源融合**，默认走本机 7890 代理，用 `/usr/bin/python3` 跑）

**四个数据源（默认全开，跨源去重合并 + DOI 核对）：**
- **OpenAlex** —— 覆盖最广、期刊/被引准（底座，免费无需 key）。
- **Semantic Scholar (S2)** —— 计算机/AI 覆盖最强，带摘要+影响力引用（补 OpenAlex 漏的顶会/arXiv 奠基作如 Dreamer/PlaNet/Genie）。**免费无 key 会限流 429、自动跳过并提示**；设环境变量 `SEMANTIC_SCHOLAR_API_KEY` 后稳定（key 申请：https://www.semanticscholar.org/product/api#api-key-form ）。
- **arXiv** —— 物理/数学/CS 预印本、前沿首发（无被引计数，单列"前沿预印本"，未经同行评审）。
- **Crossref** —— 不检索，只对排名靠前、带 DOI 的论文逐条**核对 DOI 真实存在**（防 AI 编造文献，输出标 ✓；DOI 查无此条标 ✗存疑并告警）+ 取 Crossref 独立被引数(CR被引)做交叉校验。默认核对前 12 篇。

```bash
# 默认三源融合（CS/AI 主题尤其需要 S2/arXiv 补 OpenAlex 的缺口）
/usr/bin/python3 ~/.claude/skills/scholar-topic/scripts/scholar_topic.py "co-packaged optics" --limit 30
# 只看近年（看最新前沿、谁在推进）
/usr/bin/python3 ~/.claude/skills/scholar-topic/scripts/scholar_topic.py "co-packaged optics" --since 2022 --limit 30
# 限定时间窗 / 每年被引(看上升快的)
/usr/bin/python3 ~/.claude/skills/scholar-topic/scripts/scholar_topic.py "solid-state battery" --since 2020 --until 2024
/usr/bin/python3 ~/.claude/skills/scholar-topic/scripts/scholar_topic.py "co-packaged optics" --since 2022 --sort velocity
# 期刊领域只用单源最快（OpenAlex 对量子/光电/材料就够准）
/usr/bin/python3 ~/.claude/skills/scholar-topic/scripts/scholar_topic.py "quantum error correction" --sources openalex
# 召回太少时放宽 / 多概念词关掉 OpenAlex 精确短语
/usr/bin/python3 ~/.claude/skills/scholar-topic/scripts/scholar_topic.py "co-packaged optics" --broad
/usr/bin/python3 ~/.claude/skills/scholar-topic/scripts/scholar_topic.py "world model reinforcement learning" --loose
# 程序化处理用（JSON 含 works / arxiv_preprints / warnings 字段）
/usr/bin/python3 ~/.claude/skills/scholar-topic/scripts/scholar_topic.py "co-packaged optics" --json
```

脚本输出每篇论文带：标题/年份/期刊/被引/每年被引/**来源标记 [OA]/[S2]/[arXiv]**（可交叉核对）/影响力引用(S2)/DOI/作者/机构/主题词/**摘要**；顶部带聚合（年份分布、高频期刊、高频主题词、主力机构）+ 单列的 arXiv 前沿预印本 + 各源失败/降级 warnings。多个源都收录的论文会合并、被引取最大值、来源标记合并——多源都收录是高可信度信号。

## 工作流（务必按此执行）

**第 1 步 · 把主题转成准确的英文检索词**
- OpenAlex 以英文收录，中文主题先转成**领域内通行的英文术语**：如"光电共封装/CPO"→`co-packaged optics`、"固态电池"→`solid-state battery`、"量子纠错"→`quantum error correction`、"具身智能"→`embodied AI` 或 `vision-language-action`。
- 拿不准用哪个词、或一个领域有多个叫法（如 CPO 还涉及 silicon photonics / optical I/O / optical interconnect），**先各跑一次小 limit 看命中质量**，再定主检索词；必要时跑 2–3 个相关词把结果合并去重。
- 词太窄召回过少→换更通用的上位词或加 `--broad`；词太宽混入无关→用更具体的术语或靠摘要人工筛。

**第 2 步 · 分两轮取数（经典 + 前沿）**
- **第一轮（奠基/经典）**：不加 `--since`（或 `--since` 拉到该领域起点），默认 citations 排序，`--limit 25~30`。拿到这个方向"绕不开的论文"。
- **第二轮（最新前沿）**：`--since` 设近 2–3 年，再跑一次（可加 `--sort velocity` 看上升最快的）。拿到"现在大家在推进什么"。
- 两轮结果你自己合并、去重（按 DOI/标题），形成"经典脉络 + 当下前沿"两层素材。

**第 3 步 · 加工成给投资人读的叙事综述（本技能的核心价值）**
读每篇的摘要，**自己理解、再组织**，写成连贯文章，不是把摘要逐条罗列。要求：
- **叙事、有逻辑、成段**：用"这个领域要解决什么问题 → 早期怎么做、卡在哪 → 哪几篇关键工作推动了转折 → 现在的主流路线分几支、各自赌什么 → 最新前沿在突破什么、还有什么没解决"这条主线把论文串起来，**不要写成 bullet list**。
- **给半外行讲明白**：每个专业术语第一次出现就用一句话解释（面向懂商业、不懂物理的投资人）；少堆公式和黑话，多讲"为什么重要、解决了什么、对产业意味着什么"。
- **必须忠于数据**：提到的每篇论文、被引数、年份、机构都来自脚本输出，可核；缺失处标 ❓，绝不补"看起来像"的引用。
- **体现脉络与前沿**：文末或贯穿全文要让 Jodie 看出——这个领域的**研究主线怎么演进**、**当前几条技术路线之争**、**最新突破和仍未解决的硬骨头**、以及**哪些机构/团队在领跑**（用脚本的主力机构聚合）。
- **落到投资视角（给 Jodie）**：研究热度与产业化距离的判断、哪条路线更接近落地、国内 vs 海外团队位置、是否和她在看的赛道/标的相关（关联 vault 已有档案）。

**结构建议**（可按领域调整，但务必是文章不是清单）：
1. 一段话讲清这个领域在解决什么产业问题、为什么现在重要。
2. 研究脉络：从奠基工作讲到当下，标出几篇转折性论文（带被引/年份/团队）。
3. 当前技术路线之争（分支若干，各自的赌注与瓶颈）。
4. 最新前沿（近 2–3 年）：在突破什么、还卡在哪。
5. 领跑者地图：主力机构/团队、国内外格局。
6. 给 Jodie 的投资视角：成熟度、产业化距离、与你赛道的关联、可跟进点。
7. **名词释义表（必加）**：报告涉及的学科专业术语/英文缩写/专业概念，第一次出现就一句话解释；文末再附一张"名词释义"表统一收录（术语｜一句话通俗解释）。**定义拿不准的用 WebSearch 核准确，不自创定义**（遵守"定义不自创"）。面向懂商业、不懂该学科的投资人，讲"是什么、为什么重要"。
8. **代表论文清单表（必加且格式固定）**：列 `年份｜标题｜期刊｜被引｜团队｜DOI｜一句话摘要`。其中**标题列英文原名下用 `<br>` 换行附中文译名**（如 `Co-packaged optics: status...<br>光电共封装：现状、挑战与方案`）；**最后一列"一句话摘要"用中文**把这篇干了什么、关键结论讲清楚（从该论文 abstract 提炼，忠于原意不夸大）。放报告最后供 Jodie 按图索骥。

**第 4 步 · 去 AI 味 + 存 vault**
- 这是给 Jodie 的中文叙事综述，按协作铁律默认过 `humanizer-zh` 去 AI 味（清翻译腔、空泛大词、列表堆砌、口号收尾）。**但论文标题、被引数、年份、DOI、机构名等"带数字/专有名词的事实"不改、不弱化**（属去AI味排除项①②）。
- 存到 `04-Research/[对应赛道]/2026-MM-DD-[主题]-领域论文综述.md`（赛道按领域选：光电/半导体→07 半导体、量子→03 量子技术、AI→01 AI、材料→08 新能源新材料、脑机→05 脑机接口、生物→06 生物医药…）。
- 先 Grep 查 vault 是否已有该主题档案（遵循"同主题整合不零散"）：有 → 把"## 领域论文脉络（OpenAlex）"追加进去，不另起零散文件；无 → 新建。
- frontmatter 带 date/type: research/sector/tags/source（注明 OpenAlex + 取数日期 + 检索词），related 链到 vault 相关档案。

**第 5 步 · 回 Jodie（微信，≤5 行）**
✅《主题》领域论文综述已存 → 路径 + 一句话（领域在解决什么、研究脉络几条主线、最新前沿是什么、值不值得深看）。长正文在文件里，不在聊天里展开。

## 防编造铁律
- 论文标题、期刊、年份、被引、DOI、摘要**只能来自脚本输出**；不得补全或编"看起来像"的引用。
- 摘要要"读懂再转述"，不是直接粘英文；但转述不得改变原意、不得夸大结论。
- 检索词、时间范围、取数日期要在来源里写明，便于 Jodie 复核。

## 边界
- 只做"按主题找论文 + 加工成领域综述"；不写论文、不审稿、不做学术意义上的 systematic review。
- OpenAlex 对个别新兴/交叉领域收录可能不全；命中明显偏少或跑题时，换检索词重试并如实说明，不强行凑。
- 被引数是**累积量**，新论文天然吃亏；判断"前沿热度"要结合"每年被引(velocity)"和近年时间窗，别只看绝对被引把新工作埋掉。
- **OpenAlex 偏期刊**：对 Nature/Science/PRL/JLT 这类期刊收录与计数完整（量子、光电、材料、生物等领域跑得很准）；但对**以顶会/arXiv 为主的 CS 领域（机器学习/世界模型/CV/NLP）收录和被引偏弱**，会漏 NeurIPS/ICML/ICLR 的奠基作（如 Dreamer/PlaNet/Genie）。**现在工具已默认三源融合来补这个缺口**：S2 负责 CS/AI 的精准语义召回，arXiv 负责前沿预印本。所以 CS 类主题直接用默认（别加 `--sources openalex`），并确保 `SEMANTIC_SCHOLAR_API_KEY` 已设(否则 S2 会 429 跳过、CS 召回打折)。即便如此，**最新 2-3 个月的命名系统（如某个刚发布的 Genie X）可能各库都还没收录或计数，仍可用 WebSearch 补全并明确标注数据层级**(哪些带 API 被引、哪些是网络补的命名)，不把网络补的当 API 数据、不给网络条目编造精确被引。
- **短语 vs 散词**：默认对多词主题加引号做精确短语匹配(挡掉同名缩写跨域污染，如 CPO 在生物里是别的词)；但若主题是"多概念拼接"(如 "latent dynamics model planning")，精确短语会查空，这时加 `--loose` 按词匹配，或换更短的核心短语/具体方法名(如直接搜 "MuZero"、"Dreamer")。
