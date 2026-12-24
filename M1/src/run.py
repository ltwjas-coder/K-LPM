"""Streaming client for one or multiple generated tokens. All stamps are monotonic ns."""
import json
import time
import urllib.request

CANCEL = False


def payload(x, count=1):
    if type(count) is not int or count < 1:
        raise ValueError("invalid maximum number of tokens")
    return json.dumps(dict(input_ids=x, stream=True, sampling_params=dict(
        temperature=0, max_new_tokens=count, ignore_eos=True)),
        separators=(',', ':')).encode()


def send(url, body, mark=None):
    if CANCEL:
        raise InterruptedError("stopping")
    req = urllib.request.Request(url.rstrip("/")+"/generate", data=body,
                                headers={"Content-Type":"application/json"})
    start = mark(0) if mark else time.monotonic_ns()
    result = None
    with urllib.request.urlopen(req, timeout=55) as resp:
        for line in resp:
            if CANCEL:
                raise InterruptedError("stopping")
            if not line.startswith(b"data:"):
                continue
            raw = line[5:].strip()
            if raw == b"[DONE]":
                break
            if not raw:
                continue
            data = json.loads(raw)
            if "error" in data:
                raise RuntimeError(str(data)[:300])
            info = data.get("meta_info", {})
            reason = info.get("finish_reason")
            if isinstance(reason, dict) and reason.get("type") in ("abort", "error"):
                raise RuntimeError(str(reason)[:300])
            count = info.get("completion_tokens")
            if count is None:
                continue
            if type(count) is not int or count < 0:
                raise ValueError("malformed completion count")
            if result is not None and count < result["completion_tokens"]:
                raise ValueError("completion count moved backwards")
            if not count:
                continue
            if result is None:
                stamp = mark(1) if mark else time.monotonic_ns()
                result = dict(start=start, first=stamp, ended=stamp, ms=(stamp-start)/1e6,
                              hit=info.get("cached_tokens"), n=info.get("prompt_tokens"),
                              first_tokens=count, completion_tokens=count)
            else:
                # A final duplicate SSE carrying metadata or the DONE marker
                # must not make the last-token timestamp later.
                if count > result["completion_tokens"]:
                    result.update(ended=time.monotonic_ns(), completion_tokens=count)
                for key, name in (("hit","cached_tokens"), ("n","prompt_tokens")):
                    value = info.get(name)
                    if value is not None and result[key] is None:
                        result[key] = value
    if result is None:
        raise RuntimeError("no first token in response")
    return result
