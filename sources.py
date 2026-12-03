"""Read-only adapters. Measurements from different sources are never added together."""

import csv
import json
import os
import selectors
import sqlite3
import subprocess
import time as monotonic_time
from copy import deepcopy
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


class SourceError(Exception):
    pass


class NeedsKey(SourceError):
    pass


@dataclass
class Stats:
    tokens: int | None = None
    costs: dict[str, Decimal] | None = None
    balances: dict[str, Decimal] | None = None
    details: list[tuple[str, str]] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    models: dict[str, int] = field(default_factory=dict)
    daily: dict[str, int | None] = field(default_factory=dict)
    daily_models: dict[str, dict[str, int]] = field(default_factory=dict)
    daily_costs: dict[str, dict[str, Decimal]] = field(default_factory=dict)
    model_costs: dict[str, dict[str, Decimal]] = field(default_factory=dict)
    limits: dict[str, dict] = field(default_factory=dict)
    providers: dict[str, dict] = field(default_factory=dict)
    cache_hits: int | None = None
    cache_misses: int | None = None
    cache_hit_rate: float | None = None
    # day -> {"hits": int, "misses": int, "reasons": {reason: tokens}}
    cache_daily: dict[str, dict] = field(default_factory=dict)
    # Recent individual misses with a best-effort cause attribution.
    cache_events: list[dict] = field(default_factory=list)
    plan_type: str | None = None
    plan_since: str | None = None


def retain_missing_stats(previous, current):
    """Keep the last usable groups when a refresh only partially succeeds."""
    if previous is None or current is None:
        return current
    if current.tokens is None and previous.tokens is not None:
        for field_name in (
            "tokens", "details", "models", "daily", "daily_models",
            "cache_hits", "cache_misses", "cache_hit_rate", "cache_daily",
            "cache_events",
        ):
            setattr(current, field_name, deepcopy(getattr(previous, field_name)))
    if current.costs is None and previous.costs is not None:
        for field_name in ("costs", "daily_costs", "model_costs"):
            setattr(current, field_name, deepcopy(getattr(previous, field_name)))
    if current.balances is None and previous.balances is not None:
        current.balances = deepcopy(previous.balances)
    return current


CACHE_REASON_COLD = "新会话冷启动"
CACHE_REASON_SWITCH = "模型或供应商切换"
CACHE_REASON_EXPIRED = "间隔过长，缓存过期"
CACHE_REASON_CONTEXT = "上下文变化（新输入/工具结果）"
CACHE_REASON_AGGREGATE = "供应商汇总，无逐次原因"

# LiteLLM records provider spend in USD. TokenCard presents proxy costs as a
# single Chinese-currency total so historical CNY exports and live usage do
# not appear as two unrelated amounts.
LITELLM_USD_TO_CNY = Decimal("7.20")

CACHE_REASON_ORDER = (
    CACHE_REASON_COLD, CACHE_REASON_SWITCH, CACHE_REASON_EXPIRED,
    CACHE_REASON_CONTEXT, CACHE_REASON_AGGREGATE,
)


def cache_ttl(provider):
    """Approximate prompt-cache lifetime per provider, in seconds."""
    name = str(provider or "").lower()
    if "anthropic" in name or "claude" in name:
        return 300
    if "deepseek" in name:
        return 3600
    if "google" in name or "gemini" in name:
        return 3600
    return 600


def cache_reason(previous, current, ttl):
    """Classify a miss from the previous model call in the same session."""
    if previous is None:
        return CACHE_REASON_COLD
    if (previous.get("provider"), previous.get("model")) != (current.get("provider"), current.get("model")):
        return CACHE_REASON_SWITCH
    gap = current["time"].timestamp() - previous["time"].timestamp()
    if gap > ttl:
        return CACHE_REASON_EXPIRED
    return CACHE_REASON_CONTEXT


def add_cache_day(target, day, hits=0, misses=0, reason=None, tokens=0):
    """Accumulate per-day cache counters in a JSON-friendly structure."""
    entry = target.setdefault(day, {"hits": 0, "misses": 0, "reasons": {}})
    entry["hits"] += int(hits or 0)
    entry["misses"] += int(misses or 0)
    if reason and tokens:
        entry["reasons"][reason] = entry["reasons"].get(reason, 0) + int(tokens)


def number(value):
    return f"{value:,}"


def money(value, currency):
    if not value:
        value = Decimal(0)  # Avoid displaying negative zero.
    symbol = {
        "USD": "$", "CNY": "¥", "RMB": "¥", "JPY": "¥",
        "EUR": "€", "GBP": "£",
    }.get(currency.upper(), currency)
    if 0 < abs(value) < Decimal("0.0001"):
        return f"{'−' if value < 0 else ''}{abs(value):.2E} {symbol}"
    places = 4 if abs(value) < Decimal("0.01") and value else 2
    return f"{value:,.{places}f} {symbol}"


def remaining(limit, used):
    return None if limit is None or used is None else max(0, limit - used)


def amount(value):
    value = Decimal(str(value))
    if not value.is_finite():
        raise ValueError("not a finite amount")
    return value


def opencode():
    days = datetime.now().day
    try:
        run = subprocess.run(
            ["opencode", "stats", "--days", str(days), "--cost", "--models", "--limit", "50", "--json"],
            cwd=os.path.expanduser("~"), capture_output=True, text=True, timeout=25, check=True,
        )
    except FileNotFoundError as error:
        raise SourceError("找不到 OpenCode CLI。") from error
    except (subprocess.SubprocessError, OSError) as error:
        raise SourceError("无法读取 OpenCode 统计，请检查 `opencode stats --json`。") from error
    data = json.loads(run.stdout, parse_float=Decimal)
    stats = parse_opencode(data)
    try:
        stats.daily = opencode_daily(data, stats.tokens)
        if any(value is None for value in stats.daily.values()):
            stats.messages.append("部分日期的 Token 统计未能读取。")
    except (KeyError, ValueError, OSError, TypeError, OverflowError):
        stats.messages.append("无法读取按日 Token 统计。")
    return stats


def opencode_day(start, end):
    query = urlencode({"from": start, "to": end, "tools": "none"})
    try:
        response = subprocess.run(
            ["opencode", "api", "get", f"/api/experimental/session/stats?{query}"],
            cwd=os.path.expanduser("~"), capture_output=True, text=True, timeout=12, check=True,
        )
        data = json.loads(response.stdout)["data"]
        if data["range"] != {"from": start, "to": end}:
            return None
        return data["tokens"]["input"] + data["tokens"]["output"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def opencode_daily(data, total, fetch_day=opencode_day):
    first = datetime.fromtimestamp(data["range"]["from"] / 1000).date()
    last = datetime.fromtimestamp(data["range"]["to"] / 1000).date()
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    active = {date.fromisoformat(row["date"]) for row in data["activity"] if row["steps"] > 0}
    # Activity contains step counts, not tokens. Use it to skip dates without steps.
    if not active.issubset(days) or (not active and total):
        return {day.isoformat(): None for day in days}
    if len(active) <= 1:
        return {day.isoformat(): total if day in active else 0 for day in days}
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {}
        for day in days:
            if day in active:
                start = int(datetime.combine(day, time.min).timestamp() * 1000)
                end = int(datetime.combine(day + timedelta(days=1), time.min).timestamp() * 1000) - 1
                jobs[day] = pool.submit(fetch_day, max(start, data["range"]["from"]), min(end, data["range"]["to"]))
        daily = {day.isoformat(): jobs[day].result() if day in jobs else 0 for day in days}
        if all(value is not None for value in daily.values()) and sum(daily.values()) != total:
            return {day.isoformat(): None if day in active else 0 for day in days}
        return daily


def parse_opencode(data):
    tokens = data["tokens"]
    stats = Stats(
        tokens=tokens["input"] + tokens["output"],
        # OpenCode is the free agent. Provider/model costs remain available in
        # stats.providers and are attributed to the corresponding provider UI.
        costs={"USD": Decimal(0)},
    )
    # OpenCode exposes cache reads and writes separately. A read is a hit;
    # input that was not read from cache and tokens newly written into the
    # cache are both misses for this display.
    cache_read = tokens["cache"]["read"]
    cache_write = tokens["cache"]["write"]
    stats.cache_hits = cache_read
    stats.cache_misses = tokens["input"] + cache_write
    cache_total = stats.cache_hits + stats.cache_misses
    stats.cache_hit_rate = stats.cache_hits / cache_total if cache_total else 0.0
    for name, count in (
        ("输入 Token", tokens["input"]), ("输出 Token", tokens["output"]),
        ("推理 Token（单列）", tokens["reasoning"]),
        ("缓存读取 Token（单列）", tokens["cache"]["read"]),
        ("缓存写入 Token（单列）", tokens["cache"]["write"]),
        ("会话", data["sessions"]), ("提示次数", data["prompts"]), ("执行步骤", data["steps"]),
    ):
        stats.details.append((name, number(count)))
    for row in data.get("models", []):
        model = row["model"]
        variant = model.get("variant")
        name = f"{model['providerID']}/{model['id']}" + (f" · {variant}" if variant else "")
        tokens = row["tokens"]
        stats.models[name] = tokens["input"] + tokens["output"]
        provider = model["providerID"].lower()
        aggregate = stats.providers.setdefault(provider, {"tokens": 0, "cost": Decimal(0), "models": {}})
        aggregate["tokens"] += stats.models[name]
        aggregate["cost"] += amount(row["cost"])
        aggregate["models"][name] = stats.models[name]
        stats.details.append((name, f"{number(stats.models[name])} Token  ·  {money(amount(row['cost']), 'USD')}"))
    return stats


def cache_log_path():
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return data / "tokencard" / "cache_misses.jsonl"


def opencode_cache_events(root=None, since=None):
    """Read per-assistant-message cache counters from OpenCode's local database.

    Only token counters and model names are inspected; prompts, responses and
    credentials are never read. The database is opened read-only.
    """
    root = Path(root) if root else Path(os.environ.get(
        "XDG_DATA_HOME", str(Path.home() / ".local" / "share")
    )) / "opencode"
    database = root / "opencode.db"
    if not database.is_file():
        return {}, []
    since = since or datetime.now().astimezone().replace(
        day=1, hour=0, minute=0, second=0, microsecond=0,
    )
    start_ms = int(since.timestamp() * 1000)
    daily = {}
    events = []
    uri = f"file:{database}?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=3)
    try:
        rows = connection.execute(
            "select id, session_id, time_created, data from session_message "
            "where type = 'assistant' and session_id in "
            "(select distinct session_id from session_message "
            " where type = 'assistant' and time_created >= ?) "
            "order by session_id, time_created",
            (start_ms,),
        )
        previous_by_session = {}
        for message_id, session_id, created, raw in rows:
            try:
                item = json.loads(raw)
            except (ValueError, TypeError):
                continue
            tokens = item.get("tokens") or {}
            cache = tokens.get("cache") or {}
            hits = int(cache.get("read") or 0)
            miss = int(tokens.get("input") or 0) + int(cache.get("write") or 0)
            instant = datetime.fromtimestamp(created / 1000).astimezone()
            if instant < since:
                # Keep it as context for the first current-month request.
                previous_by_session[session_id] = {
                    "time": instant,
                    "provider": (item.get("model") or {}).get("providerID"),
                    "model": (item.get("model") or {}).get("id"),
                }
                continue
            day = instant.date().isoformat()
            add_cache_day(daily, day, hits=hits, misses=miss)
            if miss:
                provider = (item.get("model") or {}).get("providerID") or "unknown"
                model = (item.get("model") or {}).get("id") or "unknown"
                current = {"time": instant, "provider": provider, "model": model}
                reason = cache_reason(
                    previous_by_session.get(session_id), current, cache_ttl(provider),
                )
                add_cache_day(daily, day, reason=reason, tokens=miss)
                events.append({
                    "key": f"opencode:{message_id}",
                    "time": instant.isoformat(timespec="seconds"),
                    "day": day,
                    "source": "opencode",
                    "provider": str(provider).upper(),
                    "model": model,
                    "tokens": miss,
                    "reason": reason,
                })
                previous_by_session[session_id] = current
            else:
                previous_by_session[session_id] = {
                    "time": instant,
                    "provider": (item.get("model") or {}).get("providerID"),
                    "model": (item.get("model") or {}).get("id"),
                }
    finally:
        connection.close()
    return daily, events


_CACHE_LOG_LOCK = Lock()


def record_cache_misses(events, path=None):
    """Append new miss events to a local JSONL log and return the retained log."""
    with _CACHE_LOG_LOCK:
        return _record_cache_misses(events, path)


def _record_cache_misses(events, path=None):
    path = Path(path) if path else cache_log_path()
    records = {}
    try:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    item = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(item, dict) and item.get("key"):
                    records[item["key"]] = item
    except OSError:
        pass
    changed = False
    for event in events:
        if event.get("key") and event["key"] not in records:
            records[event["key"]] = event
            changed = True
    if changed:
        cutoff = (datetime.now().astimezone() - timedelta(days=120)).isoformat(timespec="seconds")
        kept = sorted(
            (item for item in records.values() if str(item.get("time", "")) >= cutoff),
            key=lambda item: str(item.get("time", "")),
        )[-8000:]
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(
                "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in kept),
                encoding="utf-8",
            )
            temp.replace(path)
            records = {item["key"]: item for item in kept}
        except OSError:
            pass
    return sorted(records.values(), key=lambda item: str(item.get("time", "")))


def key_from_keyring(source, env_name):
    key = os.environ.get(env_name, "").strip()
    if key:
        return key
    try:
        run = subprocess.run(
            ["secret-tool", "lookup", "application", "tokencard", "source", source],
            capture_output=True, text=True, timeout=8,
        )
    except FileNotFoundError as error:
        raise NeedsKey("未连接：请安装 libsecret 或使用环境变量配置。") from error
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SourceError("无法读取桌面密钥环，请确认已解锁。") from error
    if run.returncode != 0 and run.stderr.strip():
        raise SourceError("无法读取桌面密钥环，请确认已解锁。")
    if run.returncode == 0 and run.stdout.strip():
        return run.stdout.strip()
    raise NeedsKey("未连接：没有在桌面密钥环配置密钥。")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(url, key):
    request = Request(url, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=10) as response:
            return json.load(response, parse_float=Decimal)
    except HTTPError as error:
        raise SourceError(f"接口返回 HTTP {error.code}。") from error
    except OSError as error:
        raise SourceError("网络不可用或请求超时。") from error


def openai_rows(endpoint, key, start, now, include_dates=False, **extra):
    cursor = None
    seen = set()
    for _ in range(10):
        params = dict(start_time=start, end_time=now, bucket_width="1d", limit=31, **extra)
        if cursor:
            params["page"] = cursor
        data = request_json(f"https://api.openai.com/v1/organization/{endpoint}?{urlencode(params)}", key)
        for bucket in data["data"]:
            if include_dates:
                day = datetime.fromtimestamp(bucket["start_time"], timezone.utc).date().isoformat()
                yield day, bucket["results"]
            else:
                yield from bucket["results"]
        if not data["has_more"]:
            return
        cursor = data.get("next_page")
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
    raise SourceError("分页未完成，未显示不完整的合计。")


def openai():
    key = key_from_keyring("openai", "OPENAI_ADMIN_KEY")
    now = datetime.now(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    times = int(start.timestamp()), max(int(start.timestamp()) + 1, int(now.timestamp()))
    stats = Stats()
    try:
        inputs = outputs = cached = requests = 0
        models = defaultdict(int)
        daily_models = defaultdict(lambda: defaultdict(int))
        cache_daily = {}
        daily = {(start.date() + timedelta(days=i)).isoformat(): None for i in range(now.day)}
        for day, rows in openai_rows("usage/completions", key, *times, include_dates=True, group_by="model"):
            daily[day] = 0 if daily.get(day) is None else daily[day]
            for row in rows:
                inputs += row["input_tokens"]
                outputs += row["output_tokens"]
                row_cached = row.get("input_cached_tokens") or 0
                cached += row_cached
                requests += row["num_model_requests"]
                total = row["input_tokens"] + row["output_tokens"]
                models[row.get("model") or "未知模型"] += total
                daily_models[day][row.get("model") or "未知模型"] += total
                daily[day] += total
                add_cache_day(
                    cache_daily, day,
                    hits=row_cached, misses=max(0, row["input_tokens"] - row_cached),
                    reason=CACHE_REASON_AGGREGATE, tokens=max(0, row["input_tokens"] - row_cached),
                )
        stats.tokens = inputs + outputs
        stats.models = dict(sorted(models.items(), key=lambda pair: -pair[1]))
        stats.daily = daily
        stats.daily_models = {day: dict(values) for day, values in daily_models.items()}
        stats.cache_daily = cache_daily
        stats.cache_hits = cached
        stats.cache_misses = max(0, inputs - cached)
        stats.cache_hit_rate = cached / inputs if inputs else 0.0
        stats.details.extend([
            ("输入 Token（含缓存）", number(inputs)), ("输出 Token", number(outputs)),
            ("缓存读取 Token（已包含在输入）", number(cached)), ("模型请求", number(requests)),
        ])
    except SourceError as error:
        stats.messages.append(f"Token：{error}")
    except (ValueError, KeyError, TypeError):
        stats.messages.append("Token：无法识别接口返回的数据。")
    try:
        costs = defaultdict(Decimal)
        daily_costs = defaultdict(lambda: defaultdict(Decimal))
        for day, rows in openai_rows("costs", key, *times, include_dates=True):
            for row in rows:
                currency = row["amount"]["currency"].upper()
                value = amount(row["amount"]["value"])
                costs[currency] += value
                daily_costs[day][currency] += value
        stats.costs = dict(costs) or {"USD": Decimal(0)}
        stats.daily_costs = {day: dict(values) for day, values in daily_costs.items()}
    except SourceError as error:
        stats.messages.append(f"费用：{error}")
    except (ValueError, KeyError, TypeError, ArithmeticError):
        stats.messages.append("费用：无法识别接口返回的数据。")
    return stats


def deepseek(proxy_url=None):
    exported = deepseek_export()
    stats = exported
    if proxy_url:
        try:
            rows = _litellm_rows(proxy_url)
            deepseek_rows = [row for row in rows if "deepseek" in " ".join((
                str(row.get("custom_llm_provider") or ""),
                str(row.get("api_base") or ""), str(row.get("model") or ""),
            )).lower()]
            live = parse_litellm_spend(deepseek_rows, provider_filter="deepseek")
            cutoff = min((_local_log_day(row) for row in deepseek_rows), default=None)
            exported = deepseek_export(before=cutoff)
            stats = merge_usage_stats(exported, live)
            stats.messages.append("用量来源：历史导出 + LiteLLM Proxy")
        except SourceError as error:
            exported.messages.append(f"LiteLLM：{error}；已回退到 Downloads 导出。")
    try:
        key = key_from_keyring("deepseek", "DEEPSEEK_API_KEY")
        balance = parse_deepseek(request_json("https://api.deepseek.com/user/balance", key))
        stats.balances = balance.balances
        stats.details = balance.details + stats.details
    except SourceError as error:
        if stats.tokens is None:
            raise
        stats.messages.append(f"余额：{error}")
    return stats


def litellm_deepseek(proxy_url, now=None):
    """Aggregate this month's DeepSeek requests from LiteLLM spend logs."""
    return parse_litellm_spend(_litellm_rows(proxy_url, now), provider_filter="deepseek")


def litellm(proxy_url, now=None):
    """Aggregate all providers recorded by a LiteLLM Proxy this month."""
    if not proxy_url:
        raise NeedsKey("未连接：请在设置中填写 LiteLLM Proxy 地址。")
    return parse_litellm_spend(_litellm_rows(proxy_url, now))


def _litellm_rows(proxy_url, now=None):
    base = str(proxy_url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise SourceError("Proxy 地址必须以 http:// 或 https:// 开头。")
    key = key_from_keyring("litellm", "LITELLM_API_KEY")
    now = now or datetime.now()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    params = {
        "start_date": start.strftime("%Y-%m-%d %H:%M:%S"),
        "end_date": now.strftime("%Y-%m-%d %H:%M:%S"),
        "page_size": 1000,
    }
    rows = []
    for page in range(1, 101):
        params["page"] = page
        payload = request_json(f"{base}/spend/logs/v2?{urlencode(params)}", key)
        page_rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(page_rows, list):
            raise SourceError("LiteLLM 返回的明细格式无效。")
        if not page_rows:
            break
        rows.extend(page_rows)
        if not payload.get("total_is_capped") and page >= int(payload.get("total_pages") or page):
            break
    else:
        raise SourceError("LiteLLM 明细超过 100 页，请缩短保留周期。")
    return rows


def parse_litellm_deepseek(rows):
    return parse_litellm_spend(rows, provider_filter="deepseek")


def _local_log_day(row):
    stamp = str(row.get("startTime") or row.get("start_time") or "")
    try:
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone()
        return parsed.date().isoformat()
    except ValueError:
        return stamp[:10] if len(stamp) >= 10 else ""


def merge_usage_stats(older, newer):
    """Add non-overlapping usage snapshots while retaining their currencies and models."""
    result = Stats()
    result.tokens = sum(value for value in (older.tokens, newer.tokens) if value is not None) or None
    for name in ("costs", "daily", "models"):
        merged = defaultdict(Decimal if name == "costs" else int)
        for source in (getattr(older, name) or {}, getattr(newer, name) or {}):
            for key, value in source.items():
                merged[key] += value
        setattr(result, name, dict(merged) or None if name == "costs" else dict(merged))
    for name in ("daily_models", "daily_costs", "model_costs"):
        merged = defaultdict(lambda: defaultdict(Decimal if "cost" in name else int))
        for source in (getattr(older, name), getattr(newer, name)):
            for outer, values in source.items():
                for inner, value in values.items():
                    merged[outer][inner] += value
        setattr(result, name, {key: dict(values) for key, values in merged.items()})
    result.cache_daily = {}
    for source in (older.cache_daily, newer.cache_daily):
        for day, values in source.items():
            for reason, tokens in values.get("reasons", {}).items():
                add_cache_day(result.cache_daily, day, reason=reason, tokens=tokens)
            add_cache_day(result.cache_daily, day, hits=values.get("hits"), misses=values.get("misses"))
    result.cache_hits = sum(value or 0 for value in (older.cache_hits, newer.cache_hits))
    result.cache_misses = sum(value or 0 for value in (older.cache_misses, newer.cache_misses))
    cache_total = result.cache_hits + result.cache_misses
    result.cache_hit_rate = result.cache_hits / cache_total if cache_total else None
    result.details = older.details + newer.details
    result.messages = older.messages + newer.messages
    result.providers = newer.providers
    return result


def parse_litellm_spend(rows, provider_filter=None):
    daily = defaultdict(int)
    daily_models = defaultdict(lambda: defaultdict(int))
    models = defaultdict(int)
    daily_costs = defaultdict(lambda: defaultdict(Decimal))
    model_costs = defaultdict(lambda: defaultdict(Decimal))
    cache_daily = {}
    total_cost = Decimal(0)
    cache_hits = cache_misses = requests = 0
    providers = defaultdict(lambda: {
        "tokens": 0, "cost": Decimal(0), "requests": 0,
        "input_tokens": 0, "output_tokens": 0,
    })

    for row in rows:
        if not isinstance(row, dict):
            continue
        model = str(row.get("model_group") or row.get("model") or "未知模型")
        provider = str(row.get("custom_llm_provider") or "").lower().strip()
        api_base = str(row.get("api_base") or "").lower()
        if not provider:
            provider = next((name for name in (
                "deepseek", "openai", "anthropic", "google", "gemini", "azure",
                "bedrock", "groq", "mistral", "ollama", "openrouter",
            ) if name in f"{api_base} {model.lower()}"), "other")
        # LiteLLM's ChatGPT subscription provider is still OpenAI traffic.
        # Normalize it so the OpenAI dashboard and provider totals include it.
        if provider in ("chatgpt", "openai_chatgpt", "openai-chatgpt"):
            provider = "openai"
        if provider_filter and provider_filter not in f"{provider} {api_base} {model.lower()}":
            continue
        day = _local_log_day(row)
        if len(day) != 10:
            continue
        prompt = int(row.get("prompt_tokens") or 0)
        completion = int(row.get("completion_tokens") or 0)
        tokens = int(row.get("total_tokens") or (prompt + completion))
        spend = amount(row.get("spend") or 0) * LITELLM_USD_TO_CNY
        metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        usage = metadata.get("usage_object") if isinstance(metadata.get("usage_object"), dict) else {}
        cached = int(usage.get("cache_read_input_tokens") or usage.get("cached_tokens") or 0)

        daily[day] += tokens
        display_model = model if provider_filter else f"{provider}/{model}"
        daily_models[day][display_model] += tokens
        models[display_model] += tokens
        total_cost += spend
        daily_costs[day]["CNY"] += spend
        model_costs[display_model]["CNY"] += spend
        providers[provider]["tokens"] += tokens
        providers[provider]["cost"] += spend
        providers[provider]["requests"] += 1
        providers[provider]["input_tokens"] += prompt
        providers[provider]["output_tokens"] += completion
        cache_hits += cached
        cache_misses += max(0, prompt - cached)
        add_cache_day(
            cache_daily, day, hits=cached, misses=max(0, prompt - cached),
            reason=CACHE_REASON_AGGREGATE, tokens=max(0, prompt - cached),
        )
        requests += 1

    stats = Stats(
        tokens=sum(daily.values()) if daily else None,
        costs={"CNY": total_cost} if requests else None,
        daily=dict(sorted(daily.items())),
        models=dict(sorted(models.items(), key=lambda item: -item[1])),
        daily_models={day: dict(values) for day, values in sorted(daily_models.items())},
        daily_costs={day: dict(values) for day, values in sorted(daily_costs.items())},
        model_costs={name: dict(values) for name, values in sorted(model_costs.items())},
        providers=dict(providers),
        cache_daily=cache_daily,
        cache_hits=cache_hits,
        cache_misses=cache_misses,
        cache_hit_rate=cache_hits / (cache_hits + cache_misses) if cache_hits + cache_misses else None,
    )
    stats.details.extend([
        ("LiteLLM 请求", number(requests)),
        ("LiteLLM 输入 Token", number(cache_hits + cache_misses)),
        ("美元折算人民币", f"1 USD = {LITELLM_USD_TO_CNY} CNY"),
    ])
    return stats


def deepseek_export(root=None, before=None):
    """Read the newest DeepSeek console CSV export without retaining key fields."""
    root = Path(root) if root else Path.home() / "Downloads"
    directories = sorted(
        (path for path in root.glob("usage_data_*") if path.is_dir()),
        key=lambda path: (path.stat().st_mtime, path.name), reverse=True,
    )
    if not directories:
        return Stats()
    directory = directories[0]
    amount_files = sorted(directory.glob("amount-*.csv"))
    cost_files = sorted(directory.glob("cost-*.csv"))
    if not amount_files and not cost_files:
        return Stats()

    daily = defaultdict(int)
    daily_models = defaultdict(lambda: defaultdict(int))
    models = defaultdict(int)
    costs = defaultdict(Decimal)
    daily_costs = defaultdict(lambda: defaultdict(Decimal))
    model_costs = defaultdict(lambda: defaultdict(Decimal))
    cache_daily = {}
    cache_hits = cache_misses = requests = outputs = 0

    for path in amount_files:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                kind = row.get("type", "")
                value = int(row.get("amount") or 0)
                day = (row.get("start_time_iso") or "")[:10]
                if before and day >= before:
                    continue
                if kind == "request_count":
                    requests += value
                    continue
                if not kind.endswith("_tokens"):
                    continue
                model = row.get("model") or row.get("name") or "未知模型"
                daily[day] += value
                daily_models[day][model] += value
                models[model] += value
                if kind == "input_cache_hit_tokens":
                    cache_hits += value
                    add_cache_day(cache_daily, day, hits=value)
                elif kind.startswith("input_"):
                    cache_misses += value
                    reason = CACHE_REASON_AGGREGATE
                    add_cache_day(cache_daily, day, misses=value, reason=reason, tokens=value)
                elif kind == "output_tokens":
                    outputs += value

    for path in cost_files:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                currency = (row.get("currency") or "CNY").upper()
                value = amount(row.get("cost") or 0)
                day = (row.get("start_time_iso") or "")[:10]
                if before and day >= before:
                    continue
                model = row.get("model") or row.get("name") or "未知模型"
                costs[currency] += value
                if day:
                    daily_costs[day][currency] += value
                model_costs[model][currency] += value

    stats = Stats(
        tokens=sum(daily.values()) if daily else None,
        costs=dict(costs) or None,
        daily=dict(sorted(daily.items())),
        models=dict(sorted(models.items(), key=lambda item: -item[1])),
        daily_models={day: dict(values) for day, values in sorted(daily_models.items())},
        daily_costs={day: dict(values) for day, values in sorted(daily_costs.items())},
        model_costs={name: dict(values) for name, values in sorted(model_costs.items())},
        cache_daily=cache_daily,
        cache_hits=cache_hits,
        cache_misses=cache_misses,
        cache_hit_rate=cache_hits / (cache_hits + cache_misses) if cache_hits + cache_misses else None,
    )
    stats.details.extend([
        ("导出目录", directory.name), ("请求数", number(requests)),
        ("缓存命中 Token", number(cache_hits)), ("缓存未命中 Token", number(cache_misses)),
        ("输出 Token", number(outputs)),
    ])
    return stats


def codex_plan():
    """Read the signed-in ChatGPT plan windows through the local Codex app-server."""
    try:
        process = subprocess.Popen(
            ["codex", "app-server", "--listen", "stdio://"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1,
        )
    except (FileNotFoundError, OSError) as error:
        raise SourceError("找不到 Codex CLI，请先安装并登录 Codex。") from error
    messages = (
        {"method": "initialize", "id": 1, "params": {"clientInfo": {
            "name": "tokencard", "title": "TokenCard", "version": "1.0.0",
        }}},
        {"method": "initialized", "params": {}},
        {"method": "account/rateLimits/read", "id": 2, "params": {}},
        {"method": "account/usage/read", "id": 3},
    )
    try:
        for message in messages:
            process.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
        process.stdin.flush()
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        deadline = monotonic_time.monotonic() + 12
        responses = {}
        while monotonic_time.monotonic() < deadline:
            if not selector.select(max(0, deadline - monotonic_time.monotonic())):
                break
            line = process.stdout.readline()
            if not line:
                break
            item = json.loads(line)
            if item.get("id") in (2, 3):
                responses[item["id"]] = item
                if len(responses) == 2:
                    break
        response = responses.get(2)
        if not response or "result" not in response:
            local_daily, local_models, cache_daily, cache_events, plan_type, plan_since = _codex_scan()
            if local_daily:
                return Stats(
                    tokens=sum(local_daily.values()), daily=local_daily,
                    models=_sum_daily_models(local_models), daily_models=local_models,
                    cache_daily=cache_daily, plan_type=plan_type, plan_since=plan_since,
                    cache_events=[],
                    messages=["Plan limits 暂不可用；Token 使用本机 Codex 会话自行统计。"],
                )
            raise SourceError("无法读取 Plan limits，请确认 Codex 已登录。")
        snapshot = response["result"].get("rateLimits") or {}
        plan_type = None
        plan_type = snapshot.get("planType") or snapshot.get("plan_type") or plan_type
        windows = {}
        for key, fallback in (("primary", "5 小时"), ("secondary", "每周")):
            window = snapshot.get(key)
            if not window:
                continue
            minutes = window.get("windowDurationMins")
            name = "5 小时" if minutes and minutes <= 360 else "每周" if minutes else fallback
            windows[key] = {
                "name": name,
                "used": max(0, min(100, int(window["usedPercent"]))),
                "resets_at": window.get("resetsAt"),
                "duration_minutes": minutes,
            }
        if not windows:
            raise SourceError("当前账户没有返回 Plan limits。")
        usage = responses.get(3, {}).get("result") or {}
        summary = usage.get("summary") or {}
        daily = {
            item["startDate"]: int(item["tokens"])
            for item in (usage.get("dailyUsageBuckets") or [])
        }
        # The remote usage summary may lag behind the active conversation.
        # Backfill it from Codex's local, append-only token_count events. Each
        # event's last_token_usage is one completed model call, so summing by
        # local calendar day does not expose or inspect conversation content.
        local_daily, local_models, cache_daily, cache_events, plan_type, plan_since = _codex_scan()
        for day, tokens in local_daily.items():
            daily[day] = max(daily.get(day, 0), tokens)
        stats = Stats(
            tokens=summary.get("lifetimeTokens"), daily=daily, limits=windows,
            models=_sum_daily_models(local_models), daily_models=local_models,
            cache_daily=cache_daily, plan_type=plan_type, plan_since=plan_since,
            cache_events=[],
        )
        stats.cache_hits = sum(item["hits"] for item in cache_daily.values())
        stats.cache_misses = sum(item["misses"] for item in cache_daily.values())
        total = stats.cache_hits + stats.cache_misses
        stats.cache_hit_rate = stats.cache_hits / total if total else None
        for window in windows.values():
            stats.details.append((f"{window['name']}额度", f"剩余 {100 - window['used']}% · 已用 {window['used']}%"))
        for title, field in (
            ("累计 Token", "lifetimeTokens"), ("单日峰值 Token", "peakDailyTokens"),
            ("当前连续使用天数", "currentStreakDays"), ("最长连续使用天数", "longestStreakDays"),
        ):
            if summary.get(field) is not None:
                stats.details.append((title, number(summary[field])))
        return stats
    except (BrokenPipeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise SourceError("无法识别 Codex 返回的 Plan limits。") from error
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()


def codex_local_daily(root=None):
    """Aggregate Codex model-call token counts from local session telemetry."""
    return codex_local_usage(root)[0]


def _sum_daily_models(daily_models):
    totals = defaultdict(int)
    for models in daily_models.values():
        for model, tokens in models.items():
            totals[model] += tokens
    return dict(sorted(totals.items(), key=lambda item: -item[1]))


def _codex_scan(root=None, since=None):
    """Return daily totals, model totals, cache days and miss events in one pass."""
    root = Path(root) if root else Path.home() / ".codex" / "sessions"
    daily = defaultdict(int)
    daily_models = defaultdict(lambda: defaultdict(int))
    cache_daily = {}
    events = []
    plan_type = None
    plan_since = None
    plan_seen = {}
    latest_plan_time = None
    if not root.is_dir():
        return {}, {}, {}, [], None, None
    since = since or datetime.now().astimezone().replace(
        day=1, hour=0, minute=0, second=0, microsecond=0,
    )
    for path in root.rglob("*.jsonl"):
        model = "Codex（模型未标注）"
        previous = None
        try:
            with path.open(encoding="utf-8") as stream:
                for line_number, line in enumerate(stream, 1):
                    if '"token_count"' not in line and '"model"' not in line:
                        continue
                    item = json.loads(line)
                    payload = item.get("payload") or {}
                    candidate = payload.get("model")
                    if isinstance(candidate, str) and candidate.strip():
                        model = candidate.strip()
                    if payload.get("type") != "token_count":
                        continue
                    usage = ((payload.get("info") or {}).get("last_token_usage") or {})
                    value = usage.get("total_tokens")
                    timestamp = item.get("timestamp")
                    if not isinstance(value, int) or value < 0 or not timestamp:
                        continue
                    instant = datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone()
                    rate_limits = payload.get("rate_limits") or {}
                    now_plan = rate_limits.get("plan_type")
                    if isinstance(now_plan, str):
                        plan_seen[now_plan] = min(plan_seen.get(now_plan, instant), instant)
                        if latest_plan_time is None or instant >= latest_plan_time:
                            latest_plan_time = instant
                            plan_type = now_plan
                    day = instant.date().isoformat()
                    daily[day] += value
                    daily_models[day][model] += value
                    if instant < since:
                        previous = {"time": instant, "provider": "codex", "model": model}
                        continue
                    input_tokens = int(usage.get("input_tokens") or 0)
                    cached = int(usage.get("cached_input_tokens") or 0)
                    miss = max(0, input_tokens - cached)
                    add_cache_day(cache_daily, day, hits=cached, misses=miss)
                    current = {"time": instant, "provider": "codex", "model": model}
                    if miss:
                        reason = cache_reason(previous, current, cache_ttl("openai"))
                        add_cache_day(cache_daily, day, reason=reason, tokens=miss)
                        events.append({
                            "key": f"codex:{path.stem}:{item.get('ordinal', line_number)}",
                            "time": instant.isoformat(timespec="seconds"),
                            "day": day,
                            "source": "chatgpt",
                            "provider": "CODEX",
                            "model": model,
                            "tokens": miss,
                            "reason": reason,
                        })
                    previous = current
        except (OSError, UnicodeError, ValueError, TypeError):
            continue
    return (
        dict(daily),
        {day: dict(models) for day, models in daily_models.items()},
        cache_daily,
        events,
        plan_type,
        plan_seen.get(plan_type).date().isoformat() if plan_type in plan_seen else None,
    )


def codex_local_usage(root=None):
    """Return exact local Codex totals by day and model without reading messages."""
    daily, models, _cache_daily, _events, _plan_type, _plan_since = _codex_scan(root)
    return daily, models


def codex_local_cache(root=None):
    """Return local Codex cache days and per-call miss events."""
    _daily, _models, cache_daily, events, _plan_type, _plan_since = _codex_scan(root)
    return cache_daily, events


def parse_deepseek(data):
    stats = Stats(balances={})
    stats.details.append(("可调用 API", "是" if data["is_available"] else "否"))
    for item in data["balance_infos"]:
        currency = item["currency"]
        stats.balances[currency] = amount(item["total_balance"])
        stats.details.extend([
            (f"{currency} · 充值余额", money(amount(item["topped_up_balance"]), currency)),
            (f"{currency} · 赠送余额", money(amount(item["granted_balance"]), currency)),
        ])
    return stats


SOURCES = {
    "chatgpt": ("ChatGPT Plan", "账户 · 实时限额", "Codex、Work、Workspace Agents 等共享；普通 ChatGPT 对话不计入。", codex_plan),
    "opencode": ("OpenCode", "本机 · 当月（本地时区）", "OpenCode Agent 自身免费；模型供应商费用按 provider 分配。Token 合计只加输入和输出。", opencode),
    "openai": ("OpenAI API", "组织 · 当月（UTC）", "Token 仅统计 Completions 用量；费用是组织成本，可能延迟。不是 ChatGPT 订阅。", openai),
    "deepseek": ("DeepSeek API", "LiteLLM 用量 + 官方余额", "用量优先来自 LiteLLM Proxy；不可用时回退到 Downloads 导出。", deepseek),
    "litellm": ("LiteLLM Proxy", "全部供应商 · 本月", "统一统计所有经过 LiteLLM Proxy 的模型请求、Token 与费用。", litellm),
}
