"""Minimal LLM client for the FNAL LiteLLM proxy (https://litellm.fnal.gov).

Two wire formats:
  * Anthropic-native  POST /v1/messages          for azure/claude-*  (explicit cache_control)
  * OpenAI-compatible POST /v1/chat/completions  for everything else (GPT: automatic prefix
    caching + prompt_cache_key; local vLLM: server-side prefix caching if enabled)

Raw HTTP (httpx) is used because the shared CVMFS conda env has neither the `anthropic`
nor the `openai` package, and the env must not be modified.

A conversation is passed provider-neutrally as
    system: str
    prefix: list of turns  [{"role": "user"|"assistant", "content": [part, ...]}, ...]
    query : list of parts for the final user turn
with parts {"type": "text", "text": ...} or {"type": "image", "png": bytes}.
`prefix` is the (cacheable) few-shot training block; a cache breakpoint is placed on the
last part of the prefix (and on the system prompt) for Claude models.
"""
import base64
import hashlib
import json
import os
import re
import threading
import time

import httpx

BASE_URL = "https://litellm.fnal.gov"
KEY_FILE = os.path.expanduser("~/.config/litellm-key")

# $ per token: (input, output, cache_read, cache_write_5m). From the proxy's /model/info.
PRICES = {
    "azure/claude-haiku-4-5": (1e-6, 5e-6, 1e-7, 1.25e-6),
    "azure/claude-haiku-5-5": (1e-7, 5e-7, 1e-8, 1.25e-7),
    "azure/claude-sonnet-4-6": (3e-6, 1.5e-5, 3e-7, 3.75e-6),
    "azure/claude-sonnet-5-5": (2e-6, 1e-5, 1e-7, 2.5e-6),
    "azure/claude-opus-5": (5e-6, 2.5e-5, 5e-7, 6.25e-6),
    "azure/claude-opus-5-5": (4e-6, 2e-5, 2e-7, 5e-6),
    "azure/claude-fable-5-1": (1e-5, 5e-5, 2.5e-7, 1.25e-5),
    "azure/gpt-5.4": (2.5e-6, 1.5e-5, 2.5e-7, 2.5e-6),
    "azure/gpt-6.1-sol": (2e-6, 1e-5, 1e-7, 2e-6),
}

# per-request image limits of the backing provider (None = no known limit)
MAX_IMAGES = {"azure/gpt": 50}


def max_images(model):
    for k, v in MAX_IMAGES.items():
        if model.startswith(k):
            return v
    return None


def n_images(turns):
    return sum(p["type"] == "image" for t in turns for p in t["content"])


# Claude models that reject the `effort` parameter
NO_EFFORT = {"azure/claude-haiku-4-5"}


class BudgetExceeded(RuntimeError):
    pass


def is_claude(model):
    return model.startswith("azure/claude")


def is_azure_gpt(model):
    return model.startswith("azure/gpt")


def png_b64(png):
    return base64.standard_b64encode(png).decode()


def prefix_hash(system, prefix):
    h = hashlib.sha256(system.encode())
    for t in prefix:
        h.update(t["role"].encode())
        for p in t["content"]:
            h.update(p["text"].encode() if p["type"] == "text" else hashlib.sha256(p["png"]).digest())
    return h.hexdigest()[:16]


def parse_json(text):
    """The LAST valid JSON object (or array) in text.

    Models often reason in prose (which can contain braces) and sometimes restate a corrected
    answer at the end, so every '{' / '[' position is tried with raw_decode and the last
    complete outermost object wins (objects are preferred over bare arrays).
    """
    if not text:
        return None
    dec = json.JSONDecoder()
    found = {"{": None, "[": None}
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in found:
            try:
                obj, end = dec.raw_decode(text, i)
            except json.JSONDecodeError:
                i += 1
                continue
            found[ch] = obj
            i = end            # skip nested objects: keep outermost ones only
            continue
        i += 1
    return found["{"] if found["{"] is not None else found["["]


class LLMClient:
    def __init__(self, log_path=None, max_cost=20.0, cache_ttl="5m", timeout=600, effort="low"):
        with open(KEY_FILE) as f:
            self.key = f.read().strip()
        self.http = httpx.Client(timeout=timeout)
        self.log_path = log_path
        self.max_cost = max_cost
        self.cache_ttl = cache_ttl
        self.effort = effort
        self.spent = 0.0
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ payloads
    def _cc(self):
        return {"type": "ephemeral"} if self.cache_ttl == "5m" else {"type": "ephemeral", "ttl": self.cache_ttl}

    def _anthropic_payload(self, model, system, prefix, query, max_tokens, cache):
        def conv(parts):
            out = []
            for p in parts:
                if p["type"] == "text":
                    out.append({"type": "text", "text": p["text"]})
                else:
                    out.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                             "data": png_b64(p["png"])}})
            return out
        msgs = [{"role": t["role"], "content": conv(t["content"])} for t in prefix]
        if cache and msgs:
            msgs[-1]["content"][-1]["cache_control"] = self._cc()
        # consecutive user turns are merged by the API; keep query as its own turn
        if msgs and msgs[-1]["role"] == "user":
            msgs[-1]["content"].extend(conv(query))
        else:
            msgs.append({"role": "user", "content": conv(query)})
        sysblk = [{"type": "text", "text": system}]
        if cache:
            sysblk[0]["cache_control"] = self._cc()
        body = {"model": model, "max_tokens": max_tokens, "system": sysblk, "messages": msgs}
        if model not in NO_EFFORT and self.effort:
            body["output_config"] = {"effort": self.effort}
        return body

    def _openai_payload(self, model, system, prefix, query, max_tokens, cache):
        def conv(parts):
            out = []
            for p in parts:
                if p["type"] == "text":
                    out.append({"type": "text", "text": p["text"]})
                else:
                    out.append({"type": "image_url",
                                "image_url": {"url": "data:image/png;base64," + png_b64(p["png"])}})
            return out
        msgs = [{"role": "system", "content": system}]
        msgs += [{"role": t["role"], "content": conv(t["content"]) if t["role"] == "user"
                  else "".join(p["text"] for p in t["content"])} for t in prefix]
        msgs.append({"role": "user", "content": conv(query)})
        body = {"model": model, "messages": msgs}
        if is_azure_gpt(model):
            body["max_completion_tokens"] = max_tokens
            if self.effort:
                body["reasoning_effort"] = self.effort
            if cache and prefix:
                body["prompt_cache_key"] = "bub-" + prefix_hash(system, prefix)
        else:
            body["max_tokens"] = max_tokens
            body["temperature"] = 0
            # NB qwen/qwen3.6 always reasons (the proxy ignores chat_template_kwargs
            # enable_thinking=False); with a 4000-token budget its answers came back empty
        return body

    # ------------------------------------------------------------------ call
    def _usage(self, model, data):
        u = data.get("usage", {}) or {}
        if "input_tokens" in u:  # anthropic
            inp = u.get("input_tokens", 0) or 0
            out = u.get("output_tokens", 0) or 0
            cr = u.get("cache_read_input_tokens", 0) or 0
            cw = u.get("cache_creation_input_tokens", 0) or 0
            total_in = inp + cr + cw
        else:
            total_in = u.get("prompt_tokens", 0) or 0
            out = u.get("completion_tokens", 0) or 0
            det = u.get("prompt_tokens_details") or {}
            cr = det.get("cached_tokens") or u.get("cache_read_input_tokens") or 0
            cw = u.get("cache_creation_input_tokens") or 0
            inp = max(total_in - cr - cw, 0)
        pi, po, pr, pw = PRICES.get(model, (0, 0, 0, 0))
        if self.cache_ttl == "1h":
            pw = 2 * pi
        cost = inp * pi + out * po + cr * pr + cw * pw
        return dict(input_tokens=total_in, uncached_input=inp, output_tokens=out,
                    cache_read=cr, cache_write=cw, cost=cost)

    def call(self, model, system, prefix, query, max_tokens=16000, cache=True, tag=None, retries=4):
        """Returns dict(text, json, usage, ...). Raises BudgetExceeded."""
        with self.lock:
            if self.spent >= self.max_cost:
                raise BudgetExceeded(f"spent ${self.spent:.2f} >= ${self.max_cost}")
        if is_claude(model):
            url = BASE_URL + "/v1/messages"
            body = self._anthropic_payload(model, system, prefix, query, max_tokens, cache)
            headers = {"x-api-key": self.key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        else:
            url = BASE_URL + "/v1/chat/completions"
            body = self._openai_payload(model, system, prefix, query, max_tokens, cache)
            headers = {"Authorization": f"Bearer {self.key}", "content-type": "application/json"}
        err = None
        data = None
        t0 = time.time()
        for attempt in range(retries + 3):
            try:
                r = self.http.post(url, json=body, headers=headers)
                if r.status_code == 400 and "output_config" in body and "effort" in r.text:
                    body.pop("output_config")      # model does not take effort
                    continue
                if r.status_code == 400 and "reasoning_effort" in body and "reasoning" in r.text:
                    body.pop("reasoning_effort")
                    continue
                if r.status_code == 400 and "prompt_cache_key" in body and "prompt_cache_key" in r.text:
                    body.pop("prompt_cache_key")
                    continue
                if r.status_code in (408, 409, 429) or r.status_code >= 500:
                    err = f"HTTP {r.status_code}: {r.text[:300]}"
                    time.sleep(min(60, 4 * 2 ** attempt))
                    continue
                if r.status_code != 200:
                    err = f"HTTP {r.status_code}: {r.text[:500]}"
                    break
                data = r.json()
                err = None
                break
            except (httpx.TransportError, json.JSONDecodeError) as e:
                err = repr(e)
                time.sleep(min(60, 4 * 2 ** attempt))
        if data is None:
            err = err or "no response"
            rec = dict(tag=tag, model=model, ok=False, error=err, elapsed=time.time() - t0)
            self._log(rec)
            return dict(text=None, json=None, usage=None, ok=False, error=err)
        if is_claude(model):
            text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            stop = data.get("stop_reason")
        else:
            ch = (data.get("choices") or [{}])[0]
            text = (ch.get("message") or {}).get("content")
            stop = ch.get("finish_reason")
        usage = self._usage(model, data)
        with self.lock:
            self.spent += usage["cost"]
        rec = dict(tag=tag, model=model, ok=True, stop=stop, usage=usage, elapsed=time.time() - t0,
                   prefix_hash=prefix_hash(system, prefix) if prefix else None, text=text)
        self._log(rec)
        return dict(text=text, json=parse_json(text), usage=usage, ok=True, stop=stop, error=None)

    def _log(self, rec):
        if not self.log_path:
            return
        with self.lock, open(self.log_path, "a") as f:
            f.write(json.dumps(rec) + "\n")
