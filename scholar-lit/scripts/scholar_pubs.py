#!/usr/bin/env python3
"""
查询学者发表的论文（OpenAlex 为主，真实 API 数据，杜绝 AI 编造文献）。
用法：
  # 1) 先按名字搜作者候选（消歧用）：
  python3 scholar_pubs.py "Huisheng Peng"
  python3 scholar_pubs.py "肖仰华" --institution Fudan --field "computer science"
  # 2) 锁定某个作者后取其论文（按引用降序）：
  python3 scholar_pubs.py --author-id A5012345678 --limit 25
所有数据来自 OpenAlex（api.openalex.org，免费、无需 key）；找不到时返回明确提示，不臆造。
"""
import sys, json, os, argparse, urllib.request, urllib.parse, ssl

MAILTO = "research@jodievault.local"  # OpenAlex polite pool
PROXY = os.environ.get("SCHOLAR_PROXY", "http://127.0.0.1:7890")  # 国内直连 OpenAlex 常不稳，默认走 Clash
_ctx = ssl.create_default_context(); _ctx.check_hostname=False; _ctx.verify_mode=ssl.CERT_NONE

def _open(url):
    req = urllib.request.Request(url, headers={"User-Agent": "scholar-lit/1.0 (mailto:%s)" % MAILTO})
    # 先走代理（国内可达），失败再直连
    errs = []
    openers = []
    if PROXY:
        openers.append(urllib.request.build_opener(urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}), urllib.request.HTTPSHandler(context=_ctx)))
    openers.append(urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ctx)))
    for op in openers:
        try:
            return json.load(op.open(req, timeout=18))
        except Exception as e:
            errs.append(str(e))
    raise RuntimeError("请求失败（代理/直连都不通）：%s | %s" % (url, " ; ".join(errs)))

def search_authors(name, institution=None, field=None, country=None, n=25):
    # 按总被引降序：避免 OpenAlex 作者实体碎片化时把高产主档埋掉
    url = "https://api.openalex.org/authors?search=%s&per_page=%d&sort=cited_by_count:desc&mailto=%s" % (urllib.parse.quote(name), n, MAILTO)
    data = _open(url)
    out = []
    for a in data.get("results", []):
        insts = []
        for af in (a.get("affiliations") or []):
            inst = (af.get("institution") or {})
            if inst.get("display_name"): insts.append(inst["display_name"])
        if not insts:
            lk = a.get("last_known_institutions") or []
            insts = [i.get("display_name") for i in lk if i.get("display_name")]
        concepts = [c.get("display_name") for c in (a.get("x_concepts") or [])[:5] if c.get("display_name")]
        out.append({
            "author_id": (a.get("id") or "").split("/")[-1],
            "name": a.get("display_name"),
            "alt_names": a.get("display_name_alternatives") or [],
            "institutions": list(dict.fromkeys(insts))[:3],
            "works_count": a.get("works_count"),
            "cited_by_count": a.get("cited_by_count"),
            "h_index": (a.get("summary_stats") or {}).get("h_index"),
            "i10": (a.get("summary_stats") or {}).get("i10_index"),
            "fields": concepts,
            "orcid": a.get("orcid"),
        })
    # 机构/领域只做"软提示"，不硬过滤（OpenAlex 机构是累积历史，硬筛会误杀高产主档）。
    for c in out:
        hit = False
        if institution and any(institution.lower() in (i or "").lower() for i in c["institutions"]): hit = True
        if field and any(field.lower() in (f or "").lower() for f in c["fields"]): hit = True
        c["match_hint"] = hit
    # 按总被引降序：高产主档优先；命中机构/领域的同分微提到前
    out.sort(key=lambda c: ((c.get("cited_by_count") or 0), c.get("match_hint", False)), reverse=True)
    return out

def author_profile(aid):
    url = "https://api.openalex.org/authors/%s?mailto=%s" % (aid, MAILTO)
    a = _open(url)
    insts = []
    for af in (a.get("affiliations") or []):
        inst = (af.get("institution") or {})
        if inst.get("display_name"): insts.append(inst["display_name"])
    return {
        "author_id": (a.get("id") or "").split("/")[-1],
        "name": a.get("display_name"),
        "alt_names": a.get("display_name_alternatives") or [],
        "institutions": list(dict.fromkeys(insts))[:4],
        "works_count": a.get("works_count"),
        "cited_by_count": a.get("cited_by_count"),
        "h_index": (a.get("summary_stats") or {}).get("h_index"),
        "i10": (a.get("summary_stats") or {}).get("i10_index"),
        "fields": [c.get("display_name") for c in (a.get("x_concepts") or [])[:8] if c.get("display_name")],
        "orcid": a.get("orcid"),
    }

def author_works(aid, limit=25, since_year=None):
    flt = "authorships.author.id:%s" % aid
    if since_year: flt += ",from_publication_date:%d-01-01" % since_year
    url = ("https://api.openalex.org/works?filter=%s&sort=cited_by_count:desc&per_page=%d&mailto=%s"
           % (urllib.parse.quote(flt, safe=":,"), limit, MAILTO))
    data = _open(url)
    works = []
    for w in data.get("results", []):
        venue = ((w.get("primary_location") or {}).get("source") or {}).get("display_name")
        auths = w.get("authorships") or []
        authors = [ (au.get("author") or {}).get("display_name") for au in auths[:6] ]
        # 判断本人在该论文中的署名角色（一作/通讯/合著）
        role = "合著"; pos = None; corr = False
        for au in auths:
            if ((au.get("author") or {}).get("id") or "").split("/")[-1] == aid:
                pos = au.get("author_position"); corr = bool(au.get("is_corresponding")); break
        tags = []
        if pos == "first": tags.append("一作")
        if pos == "last": tags.append("末位")
        if corr: tags.append("通讯")
        role = "+".join(tags) if tags else "合著"
        works.append({
            "title": w.get("title") or w.get("display_name"),
            "year": w.get("publication_year"),
            "venue": venue,
            "type": w.get("type"),
            "cited_by": w.get("cited_by_count"),
            "doi": (w.get("doi") or "").replace("https://doi.org/", "") or None,
            "oa": (w.get("open_access") or {}).get("is_oa"),
            "role": role,
            "n_authors": len(auths),
            "authors": [a for a in authors if a],
        })
    return works

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", nargs="?", help="学者姓名（英文/拼音最准；中文也可试）")
    ap.add_argument("--author-id", help="锁定的 OpenAlex 作者 ID（如 A5012345678）")
    ap.add_argument("--institution", help="机构关键词过滤（如 Fudan）")
    ap.add_argument("--field", help="领域关键词过滤（如 'computer science'）")
    ap.add_argument("--limit", type=int, default=25)
    ap.add_argument("--since", type=int, help="只取该年起的论文（看近期方向用）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.author_id:
        prof = author_profile(args.author_id)
        works = author_works(args.author_id, args.limit, args.since)
        result = {"mode": "profile", "profile": prof, "works": works}
        if args.json: print(json.dumps(result, ensure_ascii=False, indent=2)); return
        print("作者：%s (%s)" % (prof["name"], prof["author_id"]))
        print("机构：%s" % " / ".join(prof["institutions"]))
        print("论文数 %s ｜ 总被引 %s ｜ h-index %s ｜ 领域：%s" % (prof["works_count"], prof["cited_by_count"], prof["h_index"], ", ".join(prof["fields"][:5])))
        print("\n代表作（按被引降序，前 %d；【角色】=本人署名位置）：" % len(works))
        for i, w in enumerate(works, 1):
            print("%2d. 【%s/%s人】[%s] %s — %s (引用 %s)%s" % (
                i, w["role"], w["n_authors"], w["year"], w["title"], w["venue"] or "?", w["cited_by"], (" DOI:%s"%w["doi"]) if w["doi"] else ""))
        return

    if not args.name:
        print("请提供学者姓名 或 --author-id", file=sys.stderr); sys.exit(2)
    cands = search_authors(args.name, args.institution, args.field, n=10)
    result = {"mode": "candidates", "query": args.name, "candidates": cands}
    if args.json: print(json.dumps(result, ensure_ascii=False, indent=2)); return
    if not cands:
        print("未找到候选作者（OpenAlex 多以英文/拼音收录，中文名请改用拼音，如 '彭慧胜'→'Huisheng Peng'）"); return
    print("候选作者（按被引降序；★=命中你给的机构/领域提示。挑对的那个再 --author-id 取论文）：")
    for i, c in enumerate(cands, 1):
        star = "★" if c.get("match_hint") else " "
        print("%s%2d. %s | %s | 论文%s 被引%s h%s | 领域:%s | id=%s" % (
            star, i, c["name"], " / ".join(c["institutions"]) or "机构?", c["works_count"], c["cited_by_count"], c["h_index"], ", ".join(c["fields"][:3]), c["author_id"]))

if __name__ == "__main__":
    main()
