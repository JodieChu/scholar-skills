#!/usr/bin/env python3
"""
主题论文检索（多源真实 API，杜绝 AI 编造文献）。
给一个研究领域/主题 → 找出该领域被引最高、最受关注的论文，带摘要、可限时间范围。
脚本只负责"取真实数据"；把这些论文加工成给非专家读的叙事性综述，由调用方（Claude）完成。

数据源（默认三源融合，跨源去重合并）：
  - OpenAlex   —— 覆盖最广、期刊/被引准（默认底座，免费无需 key）
  - Semantic Scholar(S2) —— 计算机/AI 覆盖最强，带摘要+影响力引用（补 OpenAlex 漏掉的顶会/arXiv 奠基作；
                          免费无 key 会限流 429，设环境变量 SEMANTIC_SCHOLAR_API_KEY 后稳定）
  - arXiv      —— 物理/数学/CS 预印本，前沿首发（无被引计数，单列"前沿预印本"）

用法：
  python3 scholar_topic.py "co-packaged optics" --limit 30            # 默认三源融合
  python3 scholar_topic.py "world models reinforcement learning" --since 2018   # CS 主题，S2/arXiv 会补上 OpenAlex 漏的
  python3 scholar_topic.py "solid-state battery" --since 2020 --until 2024
  python3 scholar_topic.py "co-packaged optics" --sort velocity        # 每年被引，看上升快的
  python3 scholar_topic.py "co-packaged optics" --sources openalex     # 只用单源（期刊领域够用、最快）
  python3 scholar_topic.py "co-packaged optics" --json

找不到时返回明确提示，不臆造。每篇标注来自哪些源（[OA]/[S2]/[arXiv]），便于交叉核对。
"""
import sys, json, os, argparse, urllib.request, urllib.parse, ssl, datetime, re
import xml.etree.ElementTree as ET

MAILTO = "research@jodievault.local"  # OpenAlex polite pool
PROXY = os.environ.get("SCHOLAR_PROXY", "http://127.0.0.1:7890")  # 国内直连常不稳，默认走 Clash
S2_KEY = os.environ.get("SEMANTIC_SCHOLAR_API_KEY") or os.environ.get("S2_API_KEY")
_ctx = ssl.create_default_context(); _ctx.check_hostname = False; _ctx.verify_mode = ssl.CERT_NONE
THIS_YEAR = datetime.date.today().year
WARNINGS = []  # 各源失败/降级提示，最后汇总给调用方看


def _fetch_bytes(url, headers=None, timeout=25):
    """通用抓取：先走代理（国内可达），失败再直连。返回 bytes，失败抛异常。"""
    h = {"User-Agent": "scholar-topic/2.0 (mailto:%s)" % MAILTO}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    errs, openers = [], []
    if PROXY:
        openers.append(urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}),
            urllib.request.HTTPSHandler(context=_ctx)))
    openers.append(urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ctx)))
    for op in openers:
        try:
            return op.open(req, timeout=timeout).read()
        except urllib.error.HTTPError as e:
            # 把 HTTP 状态码带出去（S2 的 429 要单独识别）
            body = b""
            try:
                body = e.read()
            except Exception:
                pass
            errs.append("HTTP %s: %s" % (e.code, body[:120]))
            if e.code in (429, 403, 404):
                raise RuntimeError("HTTP_%d" % e.code)
        except Exception as e:
            errs.append(str(e))
    raise RuntimeError("请求失败（代理/直连都不通）：%s | %s" % (url, " ; ".join(errs)))


def _open(url):
    return json.loads(_fetch_bytes(url))


def _abstract_inv(w):
    """OpenAlex 把摘要存成 inverted index（词->位置），还原成正常文本。"""
    inv = w.get("abstract_inverted_index")
    if not inv:
        return None
    pos, maxp = {}, -1
    for word, idxs in inv.items():
        for i in idxs:
            pos[i] = word
            if i > maxp:
                maxp = i
    if maxp < 0:
        return None
    return (" ".join(pos.get(i, "") for i in range(maxp + 1))).strip() or None


def _phrase(topic):
    """多词主题默认加引号做精确短语检索，避免 OpenAlex 把词拆开匹配到无关高被引论文。"""
    t = topic.strip()
    if (" " in t) and ('"' not in t) and (" OR " not in t) and (" AND " not in t) and (":" not in t):
        return '"%s"' % t
    return t


def _norm(w):
    """补全派生字段：每年被引。"""
    cited = w.get("cited_by") or 0
    year = w.get("year")
    age = max(1, THIS_YEAR - (year or THIS_YEAR) + 1)
    w["cited_per_year"] = round(cited / age, 1)
    return w


def _dedup_key(w):
    doi = (w.get("doi") or "").lower().strip()
    if doi:
        return "doi:" + doi
    t = re.sub(r"[^a-z0-9]", "", (w.get("title") or "").lower())
    return "ti:" + t[:64]


# ---------------- OpenAlex ----------------
def search_openalex(topic, since=None, until=None, limit=30, sort="citations",
                    broad=False, min_citations=0, only_article=True, exact=True):
    q = _phrase(topic) if exact else topic
    if broad:
        base = "https://api.openalex.org/works?search=%s" % urllib.parse.quote(q)
        flt_parts = []
    else:
        flt_parts = ["title_and_abstract.search:%s" % q]
        base = "https://api.openalex.org/works?"
    if since:
        flt_parts.append("from_publication_date:%d-01-01" % since)
    if until:
        flt_parts.append("to_publication_date:%d-12-31" % until)
    if only_article:
        flt_parts.append("type:article")
    if min_citations:
        flt_parts.append("cited_by_count:>%d" % (min_citations - 1))
    api_sort = "cited_by_count:desc" if sort != "relevance" else "relevance_score:desc"
    fetch_n = max(limit, 60) if sort == "velocity" else limit
    if flt_parts:
        flt = ",".join(flt_parts)
        if "search=" in base:
            url = base + "&filter=%s&sort=%s&per_page=%d&mailto=%s" % (
                urllib.parse.quote(flt, safe=":,><"), api_sort, min(fetch_n, 200), MAILTO)
        else:
            url = base + "filter=%s&sort=%s&per_page=%d&mailto=%s" % (
                urllib.parse.quote(flt, safe=":,><"), api_sort, min(fetch_n, 200), MAILTO)
    else:
        url = base + "&sort=%s&per_page=%d&mailto=%s" % (api_sort, min(fetch_n, 200), MAILTO)

    data = _open(url)
    works = []
    for w in data.get("results", []):
        venue = ((w.get("primary_location") or {}).get("source") or {}).get("display_name")
        auths = w.get("authorships") or []
        first_authors = [(au.get("author") or {}).get("display_name") for au in auths[:4]]
        insts = []
        for au in auths[:6]:
            for inst in (au.get("institutions") or [])[:1]:
                if inst.get("display_name"):
                    insts.append(inst["display_name"])
        concepts = [c.get("display_name") for c in (w.get("concepts") or [])[:4]
                    if c.get("display_name") and (c.get("score") or 0) >= 0.3]
        topics = [t.get("display_name") for t in (w.get("topics") or [])[:2] if t.get("display_name")]
        works.append(_norm({
            "title": w.get("title") or w.get("display_name"),
            "year": w.get("publication_year"),
            "venue": venue,
            "type": w.get("type"),
            "cited_by": w.get("cited_by_count") or 0,
            "influential": None,
            "doi": (w.get("doi") or "").replace("https://doi.org/", "") or None,
            "oa": (w.get("open_access") or {}).get("is_oa"),
            "n_authors": len(auths),
            "authors": [a for a in first_authors if a],
            "institutions": list(dict.fromkeys(insts))[:4],
            "concepts": concepts,
            "topics": topics,
            "abstract": _abstract_inv(w),
            "sources": ["openalex"],
        }))
    return works


# ---------------- Semantic Scholar ----------------
def search_s2(topic, since=None, until=None, limit=30):
    fields = "title,year,abstract,citationCount,influentialCitationCount,venue,externalIds,authors.name"
    params = {"query": topic, "fields": fields, "limit": str(min(max(limit * 2, 40), 100))}
    if since and until:
        params["year"] = "%d-%d" % (since, until)
    elif since:
        params["year"] = "%d-" % since
    elif until:
        params["year"] = "-%d" % until
    url = "https://api.semanticscholar.org/graph/v1/paper/search?" + urllib.parse.urlencode(params)
    headers = {"x-api-key": S2_KEY} if S2_KEY else None
    try:
        raw = _fetch_bytes(url, headers=headers, timeout=30)
    except RuntimeError as e:
        if "HTTP_429" in str(e):
            WARNINGS.append("Semantic Scholar 限流(429)，本次已跳过该源；设 SEMANTIC_SCHOLAR_API_KEY 可解决。")
        else:
            WARNINGS.append("Semantic Scholar 请求失败，已跳过：%s" % str(e)[:80])
        return []
    try:
        data = json.loads(raw)
    except Exception:
        WARNINGS.append("Semantic Scholar 返回非 JSON，已跳过。")
        return []
    works = []
    for p in data.get("data", []) or []:
        ext = p.get("externalIds") or {}
        works.append(_norm({
            "title": p.get("title"),
            "year": p.get("year"),
            "venue": p.get("venue") or None,
            "type": None,
            "cited_by": p.get("citationCount") or 0,
            "influential": p.get("influentialCitationCount"),
            "doi": (ext.get("DOI") or "").lower() or None,
            "oa": None,
            "n_authors": len(p.get("authors") or []),
            "authors": [a.get("name") for a in (p.get("authors") or [])[:4] if a.get("name")],
            "institutions": [],
            "concepts": [],
            "topics": [],
            "abstract": p.get("abstract"),
            "sources": ["s2"],
        }))
    return works


# ---------------- arXiv ----------------
def search_arxiv(topic, since=None, until=None, limit=15):
    # arXiv 不强制精确短语（短语会过严返回空）；用 all:terms 让它按相关度+时间召回前沿预印本
    q = "all:%s" % topic
    url = ("http://export.arxiv.org/api/query?search_query=%s&start=0&max_results=%d"
           "&sortBy=submittedDate&sortOrder=descending" % (urllib.parse.quote(q), min(limit * 4, 100)))
    try:
        raw = _fetch_bytes(url, timeout=30)
    except Exception as e:
        WARNINGS.append("arXiv 请求失败，已跳过：%s" % str(e)[:80])
        return []
    A = "{http://www.w3.org/2005/Atom}"
    AX = "{http://arxiv.org/schemas/atom}"
    try:
        root = ET.fromstring(raw)
    except Exception:
        WARNINGS.append("arXiv 返回解析失败，已跳过。")
        return []
    works = []
    for e in root.findall(A + "entry"):
        pub = (e.findtext(A + "published") or "")[:4]
        try:
            year = int(pub)
        except Exception:
            year = None
        if since and year and year < since:
            continue
        if until and year and year > until:
            continue
        doi = e.findtext(AX + "doi")
        title = (e.findtext(A + "title") or "").strip().replace("\n", " ")
        authors = [a.findtext(A + "name") for a in e.findall(A + "author")][:4]
        works.append(_norm({
            "title": title,
            "year": year,
            "venue": "arXiv",
            "type": "preprint",
            "cited_by": 0,
            "influential": None,
            "doi": (doi or "").lower() or None,
            "oa": True,
            "n_authors": len(e.findall(A + "author")),
            "authors": [a for a in authors if a],
            "institutions": [],
            "concepts": [],
            "topics": [],
            "abstract": (e.findtext(A + "summary") or "").strip().replace("\n", " ") or None,
            "sources": ["arxiv"],
        }))
    return works[:limit]


# ---------------- 合并去重 ----------------
def merge(indexed_lists):
    """合并 OpenAlex + S2（都有被引计数）：按 DOI/标题去重，被引取各源最大，源标记合并。"""
    out = {}
    for works in indexed_lists:
        for w in works:
            k = _dedup_key(w)
            if k not in out:
                out[k] = w
            else:
                cur = out[k]
                cur["sources"] = list(dict.fromkeys(cur["sources"] + w["sources"]))
                cur["cited_by"] = max(cur.get("cited_by") or 0, w.get("cited_by") or 0)
                if w.get("influential") is not None and cur.get("influential") is None:
                    cur["influential"] = w["influential"]
                for f in ("abstract", "venue", "doi"):
                    if not cur.get(f) and w.get(f):
                        cur[f] = w[f]
                if not cur.get("institutions") and w.get("institutions"):
                    cur["institutions"] = w["institutions"]
                if not cur.get("concepts") and w.get("concepts"):
                    cur["concepts"] = w["concepts"]
                _norm(cur)
    return list(out.values())


def dedup_arxiv(arxiv_works, indexed_works):
    """arXiv 里若已被 OpenAlex/S2 收录（同标题/DOI），去掉，避免重复。"""
    seen = {_dedup_key(w) for w in indexed_works}
    return [w for w in arxiv_works if _dedup_key(w) not in seen]


# ---------------- Crossref（DOI 交叉核对，防编造）----------------
def crossref_verify(works, max_n=12):
    """对排名靠前、带 DOI 的论文逐条向 Crossref 核对：
    确认 DOI 真实存在（防 AI 编造引用）、取 Crossref 的被引数(is-referenced-by-count)做交叉校验。
    只验前 max_n 篇以控制耗时；DOI 解析不出来的标红（疑似编造/错误 DOI）。"""
    n_ok = n_bad = 0
    for w in works[:max_n]:
        doi = w.get("doi")
        if not doi:
            continue
        url = "https://api.crossref.org/works/%s?mailto=%s" % (urllib.parse.quote(doi, safe=""), MAILTO)
        try:
            data = _open(url)
            msg = data.get("message") or {}
            if msg.get("DOI"):
                w["crossref_verified"] = True
                w["crossref_refs"] = msg.get("is-referenced-by-count")
                if "crossref" not in w["sources"]:
                    w["sources"] = w["sources"] + ["crossref"]
                n_ok += 1
        except RuntimeError as e:
            # 404=DOI 不存在（重要的编造信号）；其它=网络问题，不轻易判伪
            if "HTTP_404" in str(e):
                w["crossref_verified"] = False
                n_bad += 1
                WARNINGS.append("⚠DOI 在 Crossref 查无此条（疑似错误/编造）：%s 《%s》" % (doi, (w.get("title") or "")[:50]))
        except Exception:
            pass
    if n_ok:
        WARNINGS.append("Crossref 核对：前 %d 篇中 %d 篇 DOI 已验证%s。" % (
            min(max_n, len(works)), n_ok, ("、%d 篇查无此条" % n_bad) if n_bad else ""))
    return works


def overview(works):
    from collections import Counter
    years = Counter(w["year"] for w in works if w["year"])
    venues = Counter(w["venue"] for w in works if w["venue"])
    concepts = Counter(c for w in works for c in w["concepts"])
    topics = Counter(t for w in works for t in w["topics"])
    insts = Counter(i for w in works for i in w["institutions"])
    return {
        "n": len(works),
        "year_range": (min(years) if years else None, max(years) if years else None),
        "year_hist": dict(sorted(years.items())),
        "top_venues": venues.most_common(8),
        "top_concepts": concepts.most_common(12),
        "top_topics": topics.most_common(8),
        "top_institutions": insts.most_common(10),
        "total_citations": sum((w.get("cited_by") or 0) for w in works),
    }


def main():
    ap = argparse.ArgumentParser(description="主题论文检索（多源：OpenAlex + Semantic Scholar + arXiv）")
    ap.add_argument("topic", help="研究主题/领域关键词（英文最准，如 'co-packaged optics'）")
    ap.add_argument("--since", type=int, help="起始年（含），如 2020")
    ap.add_argument("--until", type=int, help="结束年（含）")
    ap.add_argument("--limit", type=int, default=30, help="返回论文数（默认 30）")
    ap.add_argument("--sort", choices=["citations", "velocity", "relevance"], default="citations",
                    help="citations=总被引降序(默认) / velocity=每年被引 / relevance=相关度")
    ap.add_argument("--sources", default="openalex,s2,arxiv,crossref",
                    help="数据源逗号列表，默认 openalex,s2,arxiv,crossref（crossref 只做 DOI 核对不检索）；期刊领域可只用 openalex（最快）")
    ap.add_argument("--broad", action="store_true", help="OpenAlex 用通用全文检索（召回更多但更杂）")
    ap.add_argument("--loose", action="store_true", help="关闭 OpenAlex 短语精确匹配（按词拆分）")
    ap.add_argument("--min-citations", type=int, default=0, help="过滤掉被引低于此数的论文")
    ap.add_argument("--include-nonarticle", action="store_true", help="OpenAlex 纳入综述/会议/数据集等")
    ap.add_argument("--no-abstract", action="store_true", help="输出不带摘要（更短）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    srcs = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
    indexed_lists, arxiv_works = [], []

    if "openalex" in srcs:
        try:
            indexed_lists.append(search_openalex(
                args.topic, since=args.since, until=args.until, limit=max(args.limit, 25),
                sort=args.sort, broad=args.broad, min_citations=args.min_citations,
                only_article=not args.include_nonarticle, exact=not args.loose))
        except Exception as e:
            WARNINGS.append("OpenAlex 请求失败：%s" % str(e)[:100])
    if "s2" in srcs:
        indexed_lists.append(search_s2(args.topic, since=args.since, until=args.until, limit=max(args.limit, 25)))
    if "arxiv" in srcs:
        arxiv_works = search_arxiv(args.topic, since=args.since, until=args.until, limit=min(args.limit, 15))

    works = merge(indexed_lists)
    if args.min_citations:
        works = [w for w in works if (w.get("cited_by") or 0) >= args.min_citations]
    # 排序
    if args.sort == "velocity":
        works.sort(key=lambda x: x.get("cited_per_year") or 0, reverse=True)
    else:  # citations / relevance 都按被引降序呈现（relevance 已在各源内部生效）
        works.sort(key=lambda x: x.get("cited_by") or 0, reverse=True)
    works = works[:args.limit]
    arxiv_works = dedup_arxiv(arxiv_works, works)
    if "crossref" in srcs and works:
        crossref_verify(works, max_n=min(args.limit, 12))

    ov = overview(works)
    result = {"mode": "topic", "topic": args.topic,
              "params": {"since": args.since, "until": args.until, "sort": args.sort, "sources": srcs},
              "overview": ov, "works": works, "arxiv_preprints": arxiv_works, "warnings": WARNINGS}

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2)); return

    if not works and not arxiv_works:
        print("未检索到论文。可尝试：①换更通用的英文关键词；②加 --broad；③放宽 --since/--until。")
        for w in WARNINGS:
            print("⚠ " + w)
        return

    src_tag = "+".join(srcs)
    print("主题：%s ｜ 命中 %d 篇(被引源) ｜ 排序=%s ｜ 源=%s ｜ 范围=%s" % (
        args.topic, ov["n"], args.sort, src_tag,
        ("%s–%s" % ov["year_range"]) if ov["year_range"][0] else "全部年份"))
    print("年份分布：%s" % ov["year_hist"])
    print("高频期刊：%s" % ", ".join("%s(%d)" % (v, n) for v, n in ov["top_venues"]))
    if ov["top_concepts"]:
        print("高频主题：%s" % ", ".join("%s(%d)" % (c, n) for c, n in ov["top_concepts"]))
    if ov["top_institutions"]:
        print("主力机构：%s" % ", ".join("%s(%d)" % (i, n) for i, n in ov["top_institutions"]))

    def _srcmark(w):
        m = {"openalex": "OA", "s2": "S2", "arxiv": "arXiv", "crossref": "CR"}
        return "[" + "/".join(m.get(s, s) for s in w.get("sources", []) if s != "crossref") + "]"

    print("\n论文（按 %s 排序，前 %d；[源]=哪些库收录，✓=DOI经Crossref核实，可交叉核对）：" % (args.sort, len(works)))
    for i, w in enumerate(works, 1):
        infl = (" 影响力引%s" % w["influential"]) if w.get("influential") not in (None, 0) else ""
        ck = " ✓" if w.get("crossref_verified") else (" ✗DOI存疑" if w.get("crossref_verified") is False else "")
        crref = (" CR被引%s" % w["crossref_refs"]) if w.get("crossref_refs") not in (None, 0) else ""
        print("%2d. %s[%s] %s — %s ｜ 被引 %s (≈%s/年)%s%s%s" % (
            i, _srcmark(w), w["year"], w["title"], w["venue"] or "?", w["cited_by"],
            w["cited_per_year"], infl, crref, (" DOI:%s%s" % (w["doi"], ck)) if w["doi"] else ""))
        if w["authors"]:
            print("      作者：%s%s ｜ 机构：%s" % (
                ", ".join(w["authors"]), (" 等" if w["n_authors"] > len(w["authors"]) else ""),
                ", ".join(w["institutions"]) or "?"))
        if not args.no_abstract and w["abstract"]:
            ab = w["abstract"]
            print("      摘要：%s" % (ab[:700] + "…" if len(ab) > 700 else ab))

    if arxiv_works:
        print("\n前沿预印本（arXiv，未经同行评审、无被引计数，看最新动向用）：")
        for i, w in enumerate(arxiv_works, 1):
            print("%2d. [arXiv][%s] %s — %s" % (i, w["year"], w["title"], ", ".join(w["authors"][:3]) or "?"))
            if not args.no_abstract and w["abstract"]:
                ab = w["abstract"]
                print("      摘要：%s" % (ab[:400] + "…" if len(ab) > 400 else ab))

    for w in WARNINGS:
        print("⚠ " + w)


if __name__ == "__main__":
    main()
