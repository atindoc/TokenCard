import unittest
import json
import tempfile
from decimal import Decimal
from unittest.mock import patch

from datetime import datetime, timedelta, timezone

from sources import (
    CACHE_REASON_COLD, CACHE_REASON_CONTEXT, CACHE_REASON_EXPIRED, CACHE_REASON_SWITCH,
    SourceError, Stats, cache_reason, codex_local_daily, codex_local_usage, codex_plan, deepseek_export,
    openai, openai_rows, opencode_cache_events, opencode_daily, parse_deepseek,
    parse_litellm_deepseek, parse_litellm_spend, parse_opencode,
    merge_usage_stats, record_cache_misses, retain_missing_stats,
)


class SourcesTest(unittest.TestCase):
    def test_refresh_retains_previous_openai_groups_when_partial_requests_fail(self):
        previous = Stats(
            tokens=123, costs={"USD": Decimal("1.25")}, daily={"2026-11-29": 123},
            models={"gpt-test": 123}, daily_costs={"2026-11-29": {"USD": Decimal("1.25")}},
        )
        token_failure = Stats(costs={"USD": Decimal("2")}, messages=["Token：请求超时"])
        merged = retain_missing_stats(previous, token_failure)
        self.assertEqual(merged.tokens, 123)
        self.assertEqual(merged.daily, {"2026-11-29": 123})
        self.assertEqual(merged.models, {"gpt-test": 123})
        self.assertEqual(merged.costs, {"USD": Decimal("2")})

        cost_failure = Stats(tokens=456, daily={"2026-11-29": 456}, messages=["费用：请求超时"])
        merged = retain_missing_stats(previous, cost_failure)
        self.assertEqual(merged.tokens, 456)
        self.assertEqual(merged.costs, {"USD": Decimal("1.25")})
        self.assertEqual(merged.daily_costs, {"2026-11-29": {"USD": Decimal("1.25")}})

    def test_litellm_deepseek_aggregates_only_deepseek_rows(self):
        stats = parse_litellm_deepseek([
            {
                "startTime": "2026-11-28T10:00:00Z", "model": "deepseek-chat",
                "custom_llm_provider": "deepseek", "prompt_tokens": 100,
                "completion_tokens": 20, "total_tokens": 120, "spend": "0.012",
                "metadata": {"usage_object": {"cache_read_input_tokens": 40}},
            },
            {
                "startTime": "2026-11-28T11:00:00Z", "model": "gpt-test",
                "custom_llm_provider": "openai", "total_tokens": 999, "spend": "9",
            },
        ])
        self.assertEqual(stats.tokens, 120)
        self.assertEqual(stats.daily, {"2026-11-28": 120})
        self.assertEqual(stats.models, {"deepseek-chat": 120})
        self.assertEqual(stats.costs, {"CNY": Decimal("0.08640")})
        self.assertEqual(stats.cache_hits, 40)
        self.assertEqual(stats.cache_misses, 60)
        self.assertEqual(stats.providers["deepseek"]["requests"], 1)
        self.assertEqual(stats.providers["deepseek"]["input_tokens"], 100)
        self.assertEqual(stats.providers["deepseek"]["output_tokens"], 20)

    def test_litellm_spend_groups_all_providers(self):
        stats = parse_litellm_spend([
            {"startTime": "2026-11-28T10:00:00Z", "model": "deepseek-chat",
             "custom_llm_provider": "deepseek", "total_tokens": 120, "spend": "0.01"},
            {"startTime": "2026-11-28T11:00:00Z", "model": "gpt-test",
             "custom_llm_provider": "openai", "total_tokens": 80, "spend": "0.02"},
        ])
        self.assertEqual(stats.tokens, 200)
        self.assertEqual(stats.models, {"deepseek/deepseek-chat": 120, "openai/gpt-test": 80})
        self.assertEqual(stats.providers["deepseek"]["tokens"], 120)
        self.assertEqual(stats.providers["openai"]["cost"], Decimal("0.1440"))
        self.assertEqual(stats.providers["deepseek"]["requests"], 1)

    def test_litellm_uses_local_day_for_utc_timestamps(self):
        stats = parse_litellm_deepseek([{
            "startTime": "2026-11-28T20:13:00+00:00", "model": "deepseek-chat",
            "custom_llm_provider": "deepseek", "total_tokens": 10,
        }])
        self.assertEqual(stats.daily, {"2026-11-29": 10})

    def test_litellm_chatgpt_subscription_is_grouped_under_openai(self):
        stats = parse_litellm_spend([{
            "startTime": "2026-11-29T10:00:00+08:00",
            "model": "gpt-test", "custom_llm_provider": "chatgpt",
            "prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100,
            "spend": 0,
        }])
        self.assertEqual(stats.providers["openai"]["tokens"], 100)
        self.assertEqual(stats.providers["openai"]["requests"], 1)
        self.assertEqual(stats.models, {"openai/gpt-test": 100})

    def test_deepseek_export_reads_daily_models_tokens_and_cost(self):
        with tempfile.TemporaryDirectory() as directory:
            root = __import__("pathlib").Path(directory)
            export = root / "usage_data_2026-11-01_2026-11-02"
            export.mkdir()
            (export / "amount-test.csv").write_text(
                "start_time_iso,model,name,type,amount\n"
                "2026-11-01T00:00:00+08:00,deepseek-chat,deepseek-chat,input_cache_hit_tokens,100\n"
                "2026-11-01T00:00:00+08:00,deepseek-chat,deepseek-chat,output_tokens,20\n"
                "2026-11-01T00:00:00+08:00,deepseek-chat,deepseek-chat,request_count,2\n",
                encoding="utf-8",
            )
            (export / "cost-test.csv").write_text(
                "start_time_iso,model,cost,currency\n"
                "2026-11-01T00:00:00+08:00,deepseek-chat,1.25,CNY\n",
                encoding="utf-8",
            )
            stats = deepseek_export(root)
            self.assertEqual(stats.tokens, 120)
            self.assertEqual(stats.daily["2026-11-01"], 120)
            self.assertEqual(stats.models["deepseek-chat"], 120)
            self.assertEqual(stats.costs["CNY"], Decimal("1.25"))
            self.assertEqual(stats.daily_costs["2026-11-01"]["CNY"], Decimal("1.25"))
            self.assertEqual(stats.model_costs["deepseek-chat"]["CNY"], Decimal("1.25"))

            older = deepseek_export(root, before="2026-11-01")
            self.assertIsNone(older.tokens)

    def test_merge_usage_stats_keeps_history_and_live_usage(self):
        older = Stats(tokens=100, costs={"CNY": Decimal("1")}, daily={"2026-11-28": 100})
        newer = Stats(tokens=20, costs={"USD": Decimal(".01")}, daily={"2026-11-29": 20})
        merged = merge_usage_stats(older, newer)
        self.assertEqual(merged.tokens, 120)
        self.assertEqual(merged.daily, {"2026-11-28": 100, "2026-11-29": 20})
        self.assertEqual(merged.costs, {"CNY": Decimal("1"), "USD": Decimal(".01")})

    def test_codex_local_daily_sums_model_calls_without_reading_content(self):
        with tempfile.TemporaryDirectory() as directory:
            path = __import__("pathlib").Path(directory) / "session.jsonl"
            rows = [
                {"timestamp": "2026-11-27T16:01:00Z", "payload": {"type": "token_count", "info": {"last_token_usage": {"total_tokens": 120}}}},
                {"timestamp": "2026-11-27T16:02:00Z", "payload": {"type": "token_count", "info": {"last_token_usage": {"total_tokens": 80}}}},
                {"timestamp": "2026-11-27T16:03:00Z", "payload": {"type": "message", "text": "ignored"}},
            ]
            path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            self.assertEqual(sum(codex_local_daily(directory).values()), 200)

    def test_codex_local_usage_attributes_calls_to_session_model(self):
        with tempfile.TemporaryDirectory() as directory:
            path = __import__("pathlib").Path(directory) / "session.jsonl"
            rows = [
                {"timestamp": "2026-11-28T01:00:00Z", "payload": {"type": "turn_context", "model": "gpt-5.1-codex"}},
                {"timestamp": "2026-11-28T01:01:00Z", "payload": {"type": "token_count", "info": {"last_token_usage": {"total_tokens": 321}}}},
            ]
            path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            daily, models = codex_local_usage(directory)
            day = next(iter(daily))
            self.assertEqual(daily[day], 321)
            self.assertEqual(models[day], {"gpt-5.1-codex": 321})

    def test_codex_plan_initializes_plan_type_before_snapshot_fallback(self):
        import inspect

        source = inspect.getsource(codex_plan)
        initialization = source.index("plan_type = None")
        fallback = source.index('snapshot.get("planType")')
        self.assertLess(initialization, fallback)

    def test_opencode_keeps_cache_and_reasoning_separate(self):
        tokens = {"input": 7, "output": 3, "reasoning": 2, "cache": {"read": 20, "write": 4}}
        stats = parse_opencode({
            "tokens": tokens, "cost": 0, "sessions": 1, "prompts": 2, "steps": 3,
            "models": [{"model": {"providerID": "test", "id": "example"}, "tokens": tokens, "cost": 0}],
        })
        self.assertEqual(stats.tokens, 10)
        self.assertEqual(stats.costs, {"USD": Decimal(0)})
        self.assertEqual(stats.providers["test"]["tokens"], 10)
        self.assertEqual(stats.providers["test"]["cost"], Decimal(0))
        self.assertEqual(dict(stats.details)["缓存读取 Token（单列）"], "20")
        self.assertEqual(stats.cache_hits, 20)
        self.assertEqual(stats.cache_misses, 11)
        self.assertAlmostEqual(stats.cache_hit_rate, 20 / 31)

    def test_opencode_agent_is_free_but_provider_cost_is_preserved(self):
        tokens = {"input": 70, "output": 30, "reasoning": 0, "cache": {"read": 0, "write": 0}}
        stats = parse_opencode({
            "tokens": tokens, "cost": "4.25", "sessions": 1, "prompts": 1, "steps": 1,
            "models": [{
                "model": {"providerID": "deepseek", "id": "deepseek-chat"},
                "tokens": tokens, "cost": "4.25",
            }],
        })
        self.assertEqual(stats.costs, {"USD": Decimal(0)})
        self.assertEqual(stats.providers["deepseek"]["cost"], Decimal("4.25"))

    @patch("sources.request_json")
    def test_openai_pagination(self, request):
        request.side_effect = [
            {"data": [{"results": [1]}], "has_more": True, "next_page": "next"},
            {"data": [{"results": [2, 3]}], "has_more": False},
        ]
        self.assertEqual(list(openai_rows("usage/completions", "stub", 1, 2)), [1, 2, 3])
        self.assertIn("page=next", request.call_args.args[0])

    @patch("sources.request_json")
    def test_openai_rejects_a_repeated_cursor(self, request):
        request.return_value = {"data": [], "has_more": True, "next_page": "repeated"}
        with self.assertRaises(SourceError):
            list(openai_rows("costs", "stub", 1, 2))

    @patch("sources.key_from_keyring", return_value="stub")
    @patch("sources.openai_rows")
    def test_openai_partial_result_is_not_a_zero_cost(self, rows, _key):
        day = datetime.now(timezone.utc).date().replace(day=1).isoformat()
        rows.side_effect = [
            [(day, [{"input_tokens": 10, "output_tokens": 2, "input_cached_tokens": 6, "num_model_requests": 1, "model": "test"}])],
            SourceError("test error"),
        ]
        stats = openai()
        self.assertEqual(stats.tokens, 12)
        self.assertEqual(stats.models, {"test": 12})
        self.assertEqual(stats.daily[day], 12)
        self.assertEqual(stats.daily_models[day], {"test": 12})
        self.assertEqual(stats.cache_hits, 6)
        self.assertEqual(stats.cache_misses, 4)
        self.assertEqual(stats.cache_hit_rate, .6)
        self.assertEqual(stats.cache_daily[day]["hits"], 6)
        self.assertEqual(stats.cache_daily[day]["misses"], 4)
        self.assertIsNone(stats.costs)
        self.assertTrue(stats.messages)

    def test_deepseek_export_keeps_daily_cache_counters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = __import__("pathlib").Path(directory)
            export = root / "usage_data_2026-11-01_2026-11-02"
            export.mkdir()
            (export / "amount-test.csv").write_text(
                "start_time_iso,model,type,amount\n"
                "2026-11-01T00:00:00+08:00,deepseek-chat,input_cache_hit_tokens,100\n"
                "2026-11-01T00:00:00+08:00,deepseek-chat,input_cache_miss_tokens,30\n"
                "2026-11-01T00:00:00+08:00,deepseek-chat,output_tokens,20\n",
                encoding="utf-8",
            )
            stats = deepseek_export(root)
            self.assertEqual(stats.cache_daily["2026-11-01"]["hits"], 100)
            self.assertEqual(stats.cache_daily["2026-11-01"]["misses"], 30)
            self.assertEqual(stats.cache_hits, 100)
            self.assertEqual(stats.cache_misses, 30)

    def test_cache_reason_distinguishes_cold_switch_expiry_and_context(self):
        base = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)
        previous = {"time": base, "provider": "deepseek", "model": "chat"}
        current = {"time": base + timedelta(seconds=30), "provider": "deepseek", "model": "chat"}
        self.assertEqual(cache_reason(None, current, 600), CACHE_REASON_COLD)
        self.assertEqual(cache_reason(previous, current, 600), CACHE_REASON_CONTEXT)
        switched = dict(current, model="other")
        self.assertEqual(cache_reason(previous, switched, 600), CACHE_REASON_SWITCH)
        late = dict(current, time=base + timedelta(seconds=601))
        self.assertEqual(cache_reason(previous, late, 600), CACHE_REASON_EXPIRED)

    def test_cache_log_deduplicates_events(self):
        with tempfile.TemporaryDirectory() as directory:
            path = __import__("pathlib").Path(directory) / "cache.jsonl"
            event = {
                "key": "opencode:msg_1", "time": "2026-11-01T12:00:00+08:00",
                "day": "2026-11-01", "source": "opencode", "provider": "DEEPSEEK",
                "model": "chat", "tokens": 30, "reason": CACHE_REASON_CONTEXT,
            }
            self.assertEqual(len(record_cache_misses([event], path)), 1)
            self.assertEqual(len(record_cache_misses([event], path)), 1)

    def test_opencode_cache_events_reads_only_usage_counters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = __import__("pathlib").Path(directory)
            database = root / "opencode.db"
            connection = __import__("sqlite3").connect(database)
            connection.execute(
                "create table session_message (id text, session_id text, type text, "
                "time_created integer, data text)"
            )
            base = int(datetime.now(timezone.utc).timestamp() * 1000)
            rows = [
                ("m1", 100, 0, "deepseek", "chat", base),
                ("m2", 50, 900, "deepseek", "chat", base + 60000),
                ("m3", 20, 0, "openai", "gpt", base + 120000),
            ]
            for message_id, miss, hit, provider, model, created in rows:
                data = {
                    "model": {"providerID": provider, "id": model},
                    "tokens": {"input": miss, "output": 1, "reasoning": 0,
                               "cache": {"read": hit, "write": 0}},
                }
                connection.execute(
                    "insert into session_message values (?, 's1', 'assistant', ?, ?)",
                    (message_id, created, json.dumps(data)),
                )
            connection.commit()
            connection.close()
            daily, events = opencode_cache_events(root)
            self.assertEqual(sum(item["hits"] for item in daily.values()), 900)
            self.assertEqual(sum(item["misses"] for item in daily.values()), 170)
            self.assertEqual([event["reason"] for event in events], [
                CACHE_REASON_COLD, CACHE_REASON_CONTEXT, CACHE_REASON_SWITCH,
            ])

    def test_opencode_daily_uses_token_totals_not_activity_steps(self):
        start = datetime(2026, 11, 1)
        days = [(start + timedelta(days=i)).isoformat()[:10] for i in range(3)]
        monthly = {"range": {"from": int(start.timestamp() * 1000), "to": int((start + timedelta(days=2, hours=1)).timestamp() * 1000)},
                   "activity": [{"date": days[0], "steps": 2}, {"date": days[2], "steps": 9}]}
        values = opencode_daily(monthly, 44, lambda first, _last: 33 if first == monthly["range"]["from"] else 11)
        self.assertEqual(values, dict(zip(days, [33, 0, 11])))
        self.assertEqual(list(opencode_daily(monthly, 43, lambda *_: 22).values()), [None, 0, None])

    def test_deepseek_does_not_convert_balance_to_tokens(self):
        stats = parse_deepseek({"is_available": True, "balance_infos": [
            {"currency": "CNY", "total_balance": "8.30", "topped_up_balance": "7.01", "granted_balance": "1.29"},
        ]})
        self.assertEqual(stats.balances, {"CNY": Decimal("8.30")})
        self.assertEqual(dict(stats.details)["CNY · 充值余额"], "7.01 ¥")
        self.assertIsNone(stats.tokens)


class DisplayTest(unittest.TestCase):
    def test_failed_refresh_keeps_last_renderable_data(self):
        from app import TokenCard

        previous = Stats(tokens=321, costs={"USD": Decimal("1")})
        class CardState:
            pass

        card = CardState()
        card.pending = {"openai", "another-source"}
        card.data = {"openai": previous}
        card.status = {}
        TokenCard.on_result(card, "openai", None, "网络不可用或请求超时。")
        self.assertIs(card.data["openai"], previous)
        self.assertIn("继续显示上次数据", card.status["openai"])

    def test_application_css_has_no_gtk_parse_errors(self):
        import gi
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk
        from app import STYLE

        errors = []
        provider = Gtk.CssProvider()
        provider.connect("parsing-error", lambda _provider, _section, error: errors.append(error.message))
        provider.load_from_data(STYLE)
        self.assertEqual(errors, [])

    def test_deepseek_provider_has_global_blue_style(self):
        from app import STYLE

        self.assertIn(
            b".comic-app .provider-deepseek { background: #246bfd; color: #ffffff; }",
            STYLE,
        )

    def test_model_names_expand_on_click_and_collapse_on_leave(self):
        import inspect
        from app import TokenCard

        source = inspect.getsource(TokenCard.model_label)
        self.assertIn('state = {"expanded": False}', source)
        self.assertIn("Pango.EllipsizeMode.END", source)
        self.assertIn("Pango.EllipsizeMode.NONE", source)
        self.assertIn("set_max_width_chars(20)", source)
        self.assertNotIn("48 if expanded", source)
        self.assertIn("Gtk.EventControllerMotion()", source)
        self.assertIn('motion.connect("leave"', source)

    def test_card_single_click_refreshes_and_double_click_opens_details(self):
        import inspect
        from app import TokenCard

        source = inspect.getsource(TokenCard.install_gestures)
        self.assertIn("if count == 2:", source)
        self.assertIn("self.show_details()", source)
        self.assertIn("elif count == 1:", source)
        self.assertIn("self.refresh()", source)

    def test_missing_and_zero_are_distinct(self):
        from app import measure

        self.assertEqual(measure(Stats(), Decimal(5), 10)["budget"], "—")
        stats = Stats(tokens=0, costs={"USD": Decimal(0)})
        self.assertEqual(measure(stats, Decimal(5), 10)["budget"], "5.00 $")
        self.assertEqual(measure(stats, Decimal(5), 10)["tokens"], "0")

    def test_budget_clamps_at_zero(self):
        from app import measure

        stats = Stats(tokens=678, costs={"USD": Decimal("8.3")})
        values = measure(stats, Decimal(5), 50)
        self.assertEqual(values["budget"], "0.00 $")
        self.assertEqual(values["quota"], "0")
