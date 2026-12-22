"""원자적 데이터 변경(mutate_data), 정적 락/UI 캐시 회귀, 관측성 테스트."""
from __future__ import annotations

import ast
import asyncio
import concurrent.futures
import json
import pathlib
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import core

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent


class TestConcurrencyAndObservability(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._prev_data_file = core.DATA_FILE
        core.DATA_FILE = str(pathlib.Path(self._tmpdir.name) / "ddays_data.json")
        with core._DATA_LOCK:
            self._prev_cache = core._DATA_CACHE
            core._DATA_CACHE = core.normalize_data({})

    def tearDown(self):
        core.flush_and_wait_persist(timeout=3.0)
        core.DATA_FILE = self._prev_data_file
        with core._DATA_LOCK:
            core._DATA_CACHE = self._prev_cache
        self._tmpdir.cleanup()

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

    def test_concurrent_save_data_and_flush_wait_atomic(self):
        def _writer(i: int):
            with core._DATA_LOCK:
                d = core.get_cached_data()
                d.setdefault("stress_items", {})[str(i)] = i
                core.save_data(d)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(_writer, range(60)))

        core.flush_and_wait_persist(timeout=5.0)
        db_path = pathlib.Path(core.DATA_FILE)
        self.assertTrue(db_path.exists())
        loaded = json.loads(db_path.read_text(encoding="utf-8"))
        self.assertEqual(len(loaded.get("stress_items", {})), 60)
        tmp_leftovers = [p for p in db_path.parent.iterdir() if ".tmp" in p.name]
        self.assertEqual(tmp_leftovers, [], f"Stray temp files left behind: {tmp_leftovers}")

    def test_requests_compat_post_and_put_payloads(self):
        captured = []

        class _FakeResp:
            status = 200

            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        def _fake_urlopen(req, timeout=5):
            captured.append((req.get_method(), req.full_url, req.data, req.get_header("Content-type")))
            return _FakeResp()

        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            r1 = core._RequestsCompat.post("https://example.com/a", json={"x": 1})
            r2 = core._RequestsCompat.put("https://example.com/b", json={"y": 2})
            r3 = core._RequestsCompat.put("https://example.com/c", data="raw-body", headers={"Content-Type": "text/plain"})

        self.assertEqual((r1.status_code, r2.status_code, r3.status_code), (200, 200, 200))
        self.assertEqual(captured[0][0], "POST")
        self.assertEqual(json.loads(captured[0][2].decode("utf-8")), {"x": 1})
        self.assertEqual(captured[0][3], "application/json")
        self.assertEqual(captured[1][0], "PUT")
        self.assertEqual(json.loads(captured[1][2].decode("utf-8")), {"y": 2})
        self.assertEqual(captured[1][3], "application/json")
        self.assertEqual(captured[2][0], "PUT")
        self.assertEqual(captured[2][2], b"raw-body")
        self.assertEqual(captured[2][3], "text/plain")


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
