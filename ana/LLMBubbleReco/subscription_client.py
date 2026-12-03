"""Claude subscription billing backend: runs the agents through the Claude Code CLI (`claude -p`).

Drop-in replacement for llm_client.LLMClient (same `call` signature and return value) that uses
the claude.ai login of the `claude` CLI (OAuth subscription) instead of the LiteLLM proxy key.
Anthropic models only (`azure/claude-*` names are mapped to `claude-*`).

How a call is made:
  claude -p --input-format stream-json --output-format stream-json --tools "" \
         --strict-mcp-config --mcp-config '{"mcpServers": {}}' --disable-slash-commands \
         --system-prompt <system> --model <model> --effort <effort> [--resume <primer> --fork-session]
with the query as one stream-json user message (text + base64 PNG blocks).

Few-shot training prefix: the CLI ignores assistant turns supplied as input, so the API-style
example/answer turns cannot be replayed. Instead the whole prefix is sent ONCE as a "primer"
session (one user message: each example followed by "Correct answer: <json>", then "reply OK");
every query forks that session (--resume <id> --fork-session --no-session-persistence). The
primer is byte-identical every time, so Claude Code's own prompt caching serves it from cache
(verified: ~4.2k cached tokens read per forked centre query). Primer session ids are kept in
<SESSION_DIR>/primers.json keyed by model, effort and prefix hash, and are recreated if missing.

Usage counts against the subscription's usage limits, not dollars: `cost` is 0 and the CLI's
notional API-price estimate is logged as `notional_cost`. Hitting the usage limit raises
SubscriptionLimit (a BudgetExceeded), which stops the run cleanly.
"""
import base64
import json
import os
import shutil
import subprocess
import threading
import time

from llm_client import BudgetExceeded, parse_json, prefix_hash

SESSION_DIR = os.path.expanduser("~/.cache/llm_bubble_reco/claude_sessions")
PRIMER_END = ("The messages above are worked examples with their correct answers. "
              "Reply only with OK.")
# environment of the parent Claude Code session (if any) must not leak into the child, and
# API-key variables would switch the CLI from subscription to API billing
_STRIP_PREFIX = ("CLAUDE_CODE_", "CLAUDECODE")
_STRIP = {"CLAUDE_PID", "CLAUDE_EFFORT", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"}


class SubscriptionLimit(BudgetExceeded):
    pass


def cli_model(model):
    m = model.split("/", 1)[1] if model.startswith("azure/") else model
    if not m.startswith("claude-"):
        raise ValueError(f"subscription billing supports Anthropic models only, got {model!r}")
    return m


def _blocks(parts):
    out = []
    for p in parts:
        if p["type"] == "text":
            out.append({"type": "text", "text": p["text"]})
        else:
            out.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.standard_b64encode(p["png"]).decode()}})
    return out


def primer_blocks(prefix):
    """The few-shot prefix flattened into one user message."""
    out = []
    for t in prefix:
        if t["role"] == "user":
            out += _blocks(t["content"])
        else:
            out.append({"type": "text", "text": "Correct answer:\n" + "".join(p["text"] for p in t["content"])})
    out.append({"type": "text", "text": PRIMER_END})
    return out


class SubscriptionClient:
    def __init__(self, log_path=None, max_cost=None, timeout=900, effort="medium", claude_bin=None):
        self.claude = claude_bin or shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        if not os.path.exists(self.claude):
            raise RuntimeError("claude CLI not found (needed for --billing subscription)")
        self.log_path = log_path
        self.max_cost = max_cost          # not used: subscription usage is not billed per call
        self.timeout = timeout
        self.effort = effort
        self.spent = 0.0                  # dollars billed: always 0 here
        self.notional = 0.0               # CLI's API-price estimate, for information
        self.lock = threading.Lock()
        self.primer_locks = {}
        os.makedirs(SESSION_DIR, exist_ok=True)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(_STRIP_PREFIX) and k not in _STRIP}
        self.limit_hit = None

    # ------------------------------------------------------------------ CLI
    def _run(self, model, system, blocks, max_tokens, resume=None, persist=False):
        cmd = [self.claude, "-p", "--input-format", "stream-json", "--output-format", "stream-json",
               "--verbose", "--tools", "", "--model", cli_model(model), "--system-prompt", system,
               # no MCP servers (the claude.ai connectors add ~65k tokens of tool definitions to
               # every call) and no skills listing: the agent context is only system + messages
               "--strict-mcp-config", "--mcp-config", '{"mcpServers": {}}', "--disable-slash-commands"]
        if self.effort:
            cmd += ["--effort", self.effort]
        if resume:
            cmd += ["--resume", resume, "--fork-session"]
        if not persist:
            cmd.append("--no-session-persistence")
        msg = json.dumps({"type": "user", "message": {"role": "user", "content": blocks}}) + "\n"
        env = dict(self.env, CLAUDE_CODE_MAX_OUTPUT_TOKENS=str(max_tokens))
        p = subprocess.run(cmd, input=msg, capture_output=True, text=True, timeout=self.timeout,
                           cwd=SESSION_DIR, env=env)
        res = None
        for line in p.stdout.splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("type") == "result":
                res = r
        if res is None:
            raise RuntimeError(f"claude exit {p.returncode}: {(p.stderr or p.stdout)[-500:]}")
        return res

    @staticmethod
    def _is_limit(res):
        t = (res.get("result") or "").lower()
        return res.get("is_error") and ("usage limit" in t or "limit reached" in t or "rate limit" in t)

    # ------------------------------------------------------------------ primers
    def _primers_path(self):
        return os.path.join(SESSION_DIR, "primers.json")

    def _primers(self):
        try:
            with open(self._primers_path()) as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}

    def primer(self, model, system, prefix, max_tokens, fresh=False):
        key = f"{cli_model(model)}|{self.effort}|{prefix_hash(system, prefix)}"
        with self.lock:
            lk = self.primer_locks.setdefault(key, threading.Lock())
        with lk:
            sid = None if fresh else self._primers().get(key)
            if sid:
                return sid
            res = self._run(model, system, primer_blocks(prefix), max_tokens, persist=True)
            if res.get("is_error"):
                if self._is_limit(res):
                    raise SubscriptionLimit(res.get("result"))
                raise RuntimeError(f"primer failed: {res.get('result')}")
            self._account(res, tag=f"primer|{key}", model=model, prefix=None, system=system)
            with self.lock:
                d = self._primers()
                d[key] = res["session_id"]
                with open(self._primers_path(), "w") as f:
                    json.dump(d, f, indent=1)
            return res["session_id"]

    # ------------------------------------------------------------------ call
    def _account(self, res, tag, model, prefix, system, t0=None):
        u = res.get("usage") or {}
        cr = u.get("cache_read_input_tokens", 0) or 0
        cw = u.get("cache_creation_input_tokens", 0) or 0
        inp = u.get("input_tokens", 0) or 0
        usage = dict(input_tokens=inp + cr + cw, uncached_input=inp, output_tokens=u.get("output_tokens", 0) or 0,
                     cache_read=cr, cache_write=cw, cost=0.0,
                     notional_cost=res.get("total_cost_usd") or 0.0, billing="subscription")
        with self.lock:
            self.notional += usage["notional_cost"]
        self._log(dict(tag=tag, model=model, ok=not res.get("is_error"), stop=res.get("stop_reason") or res.get("subtype"),
                       usage=usage, elapsed=time.time() - t0 if t0 else res.get("duration_ms", 0) / 1e3,
                       prefix_hash=prefix_hash(system, prefix) if prefix else None, text=res.get("result")))
        return usage

    def call(self, model, system, prefix, query, max_tokens=16000, cache=True, tag=None, retries=4):
        """Same contract as LLMClient.call. Raises SubscriptionLimit when the usage limit is hit."""
        if self.limit_hit:
            raise SubscriptionLimit(self.limit_hit)
        t0 = time.time()
        err = None
        fresh = False
        for attempt in range(retries + 1):
            try:
                sid = self.primer(model, system, prefix, max_tokens, fresh=fresh) if prefix else None
                res = self._run(model, system, _blocks(query), max_tokens, resume=sid)
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                err = repr(e)
                if "No conversation found" in err:
                    fresh = True          # primer session was deleted: rebuild it
                    continue
                time.sleep(min(60, 4 * 2 ** attempt))
                continue
            if res.get("is_error"):
                err = str(res.get("result"))[:500]
                if self._is_limit(res):
                    self.limit_hit = err
                    self._account(res, tag, model, prefix, system, t0)
                    raise SubscriptionLimit(err)
                if "No conversation found" in err:
                    fresh = True
                    continue
                time.sleep(min(60, 4 * 2 ** attempt))
                continue
            usage = self._account(res, tag, model, prefix, system, t0)
            text = res.get("result")
            return dict(text=text, json=parse_json(text), usage=usage, ok=True,
                        stop=res.get("stop_reason") or res.get("subtype"), error=None)
        self._log(dict(tag=tag, model=model, ok=False, error=err, elapsed=time.time() - t0))
        return dict(text=None, json=None, usage=None, ok=False, error=err)

    def _log(self, rec):
        if not self.log_path:
            return
        with self.lock, open(self.log_path, "a") as f:
            f.write(json.dumps(rec) + "\n")
