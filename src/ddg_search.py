import json, os, time, urllib.request
from typing import Dict, List
from ddgs import DDGS

def search_web(query: str, region: str = "hu-hu", max_results: int = 4) -> List[Dict[str, str]]:
    tk = os.getenv("TAVILY_API_KEY", "").strip()
    if tk:
        try:
            pl = json.dumps({"api_key": tk, "query": query, "max_results": max_results, "search_depth": "basic"}).encode()
            req = urllib.request.Request("https://api.tavily.com/search", data=pl, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode())
            hits = [{"title": str(x.get("title") or ""), "href": str(x.get("url") or ""), "body": str(x.get("content") or "")} for x in d.get("results", [])]
            if hits:
                return hits
        except Exception:
            pass
    res = []
    try:
        time.sleep(1.0)
        with DDGS() as ddgs:
            for r in ddgs.text(query, region=region, max_results=max_results) or []:
                res.append({"title": str(r.get("title") or ""), "href": str(r.get("href") or ""), "body": str(r.get("body") or "")})
    except Exception:
        return []
    return res
