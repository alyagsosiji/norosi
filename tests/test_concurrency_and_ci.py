"""원자적 데이터 변경(mutate_data), 정적 락/UI 캐시 회귀, 관측성 테스트."""
from __future__ import annotations

import ast
import asyncio
import concurrent.futures
import pathlib
import unittest
from unittest.mock import MagicMock, patch

import core

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent


class TestConcurrencyAndObservability(unittest.TestCase):
    def setUp(self):
        with core._DATA_LOCK:
            self._prev_cache = core._DATA_CACHE
            core._DATA_CACHE = core.normalize_data({})

    def tearDown(self):
        with core._DATA_LOCK:
            core._DATA_CACHE = self._prev_cache

    def test_mutate_data_multithread_atomicity(self):
        with core._DATA_LOCK:
            d = core.get_cached_data()
            d["ci_atomic_counter"] = 0

        with patch.object(core, "save_data") as mock_save:
            def _worker(_):
                def _inc(data: dict) -> int:
                    cur = int(data.get("ci_atomic_counter", 0))
                    data["ci_atomic_counter"] = cur + 1
                    return cur + 1

                return core.mutate_data(_inc)

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                results = list(ex.map(_worker, range(100)))

            self.assertEqual(sorted(results), list(range(1, 101)))
            self.assertEqual(core.get_cached_data_ro().get("ci_atomic_counter"), 100)
            self.assertEqual(mock_save.call_count, 100)

    def test_async_mutate_data_skip_save_and_exception_rollback(self):
        with patch.object(core, "save_data") as mock_save:
            async def _run():
                res = await core.async_mutate_data(lambda _d: core.skip_save("no_change"))
                self.assertEqual(res, "no_change")
                self.assertEqual(mock_save.call_count, 0)

                def _boom(_d: dict):
                    raise RuntimeError("mutator boom")

                with self.assertRaises(RuntimeError):
                    await core.async_mutate_data(_boom)
                self.assertEqual(mock_save.call_count, 0)

                res_ok = await core.async_mutate_data(lambda d: d.setdefault("ci_flag", "ok"))
                self.assertEqual(res_ok, "ok")
                self.assertEqual(mock_save.call_count, 1)

            asyncio.run(_run())

        acquired = core._DATA_LOCK.acquire(blocking=False)
        self.assertTrue(acquired, "_DATA_LOCK must not remain held after mutator exception")
        if acquired:
            core._DATA_LOCK.release()

    def test_reconstruct_safe_view_records_restore_errors(self):
        class BrokenRestoreView(core.SafeView):
            def __init__(self):
                super().__init__(timeout=60)

            def _restore_from_message(self, _interaction):
                raise ValueError("restore broken")

        async def _run():
            inter = MagicMock()
            inter.message = MagicMock(embeds=[], components=[])
            prev_errors = list(core._OPS_RECENT_ERRORS)
            try:
                view = core.reconstruct_safe_view(BrokenRestoreView, inter)
                self.assertIsNotNone(view)
                recent = list(core._OPS_RECENT_ERRORS)
                self.assertGreater(len(recent), len(prev_errors))
                self.assertIn("BrokenRestoreView._restore_from_message", str(recent[-1].get("where", "")))
            finally:
                core._OPS_RECENT_ERRORS.clear()
                core._OPS_RECENT_ERRORS.extend(prev_errors)

        asyncio.run(_run())


class TestStaticArchitectureInvariants(unittest.TestCase):
    def test_zero_unlocked_to_thread_save_data(self):
        offenders: list[str] = []
        for p in sorted([BASE_DIR / "bot.py", BASE_DIR / "core.py"] + list((BASE_DIR / "cogs").glob("*.py"))):
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=p.name)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn_txt = ast.unparse(node.func)
                    if fn_txt.endswith("to_thread") and node.args:
                        arg0 = ast.unparse(node.args[0])
                        if arg0 in ("core.save_data", "save_data"):
                            offenders.append(f"{p.relative_to(BASE_DIR)}:{node.lineno}")
        self.assertEqual(offenders, [], f"Unlocked asyncio.to_thread(save_data) calls found: {offenders}")

    def test_zero_blocking_load_data_in_sync_ui_methods(self):
        ui_methods = {
            "build_embed",
            "_build",
            "_reload_state",
            "_refresh",
            "__init__",
            "_restore_from_message",
            "_get_filtered_items",
        }
        offenders: list[str] = []
        for p in sorted((BASE_DIR / "cogs").glob("*.py")):
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=p.name)
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    for item in node.body:
                        if isinstance(item, ast.FunctionDef) and item.name in ui_methods:
                            for sub in ast.walk(item):
                                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                                    if sub.func.attr == "load_data":
                                        offenders.append(f"{p.name}:{sub.lineno} ({node.name}.{item.name})")
        self.assertEqual(offenders, [], f"Sync UI methods calling blocking core.load_data(): {offenders}")


if __name__ == "__main__":
    unittest.main()
