import json, os, re, urllib.request
from typing import Any, Dict

_SYSTEM_PROMPT = (
    "You are a strict, objective English-to-Hungarian news editor and translator. "
    "Use ONLY the provided text, copy URLs verbatim, and return a single valid JSON object only."
)


def resolve_web_backend(search_cfg: dict) -> str:
    return "tavily" if os.getenv("TAVILY_API_KEY", "").strip() else str(search_cfg.get("provider", "duckduckgo"))


def resolve_local_profile(model_name: str, local_cfg: dict, search_cfg: dict) -> Dict[str, Any]:
    m = (model_name or "my-own-algorithm").strip().lower()
    env_to = os.getenv("OLLAMA_TIMEOUT", "").strip()
    cfg_to = int(local_cfg.get("timeout_sec", 180))
    cfg_res = int(search_cfg.get("max_results", 4))
    if m.startswith("my-own-algorithm"):
        return {
            "profile_name": "custom-modelfile",
            "use_modelfile": True,
            "timeout": int(env_to) if env_to else cfg_to,
            "max_results": cfg_res,
            "keep_alive": "10m",
            "options": {},
        }
    return {
        "profile_name": "local-cpu",
        "use_modelfile": False,
        "timeout": int(env_to) if env_to else cfg_to,
        "max_results": cfg_res,
        "keep_alive": "5m",
        "options": {"temperature": 0.0, "top_k": 1, "repeat_penalty": 1.02, "num_ctx": 2048, "num_predict": 220, "num_thread": 4},
    }


def resolve_ollama_url(local_cfg: dict) -> str:
    cands = [os.getenv("OLLAMA_HOST"), local_cfg.get("base_url")] + list(
        local_cfg.get("candidate_urls") or ["http://172.17.0.1:11434", "http://127.0.0.1:11434"]
    )
    for u in [str(x).strip().rstrip("/") for x in cands if x]:
        try:
            with urllib.request.urlopen(f"{u}/api/tags", timeout=2) as r:
                if r.status == 200:
                    return u
        except Exception:
            continue
    return "http://172.17.0.1:11434"


def run_local_json(local_cfg: dict, search_cfg: dict, prompt: str) -> Dict[str, Any]:
    base = resolve_ollama_url(local_cfg)
    model = local_cfg.get("model_override") or os.getenv("OLLAMA_MODEL") or local_cfg.get("model", "my-own-algorithm")
    prof = resolve_local_profile(model, local_cfg, search_cfg)
    pl: Dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "keep_alive": prof["keep_alive"],
    }
    if not prof["use_modelfile"]:
        pl["system"] = _SYSTEM_PROMPT
        pl["options"] = prof["options"]
    req = urllib.request.Request(
        f"{base}/api/generate",
        data=json.dumps(pl).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=int(prof["timeout"])) as r:
        raw = json.loads(r.read().decode()).get("response", "{}")
    c = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE).strip()
    start, end = c.find("{"), c.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"Érvénytelen JSON válasz a helyi modelltől: {c[:80]!r}")
    return json.loads(c[start:end + 1])
