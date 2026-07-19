import unittest
from types import SimpleNamespace

from core import api_server


class BrowserLoginWaitTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_wait_stays_nonterminal_past_five_minutes_and_tracks_popups(self):
        wait_for_login = getattr(api_server, "_wait_for_browser_login", None)
        self.assertTrue(callable(wait_for_login), "browser login wait helper is missing")
        if not callable(wait_for_login):
            return

        phases = []
        popup_discoveries = []
        sleeps = []
        logs = []

        class Runner:
            def __init__(self):
                self.calls = 0

            async def evaluate(self, _source):
                self.calls += 1
                return SimpleNamespace(
                    success=True,
                    meta={"logged_in": self.calls >= 302},
                    data=[],
                )

            async def _discover_owned_child_targets(self, kind):
                popup_discoveries.append(kind)
                return []

        runner = Runner()

        async def wait_for_control(payload):
            phases.append(payload)

        async def no_delay(seconds):
            sleeps.append(seconds)

        await wait_for_login(
            runner=runner,
            auth_source="auth-check",
            wait_for_control=wait_for_control,
            platform_name="Temu",
            log=logs.append,
            sleep=no_delay,
        )

        self.assertEqual(runner.calls, 302)
        self.assertEqual(len(phases), 302)
        self.assertTrue(all(item.get("phase") == "require_login" for item in phases))
        self.assertEqual(popup_discoveries, ["popup"] * 302)
        self.assertEqual(sleeps, [1] * 301)
        self.assertTrue(any("300" in message for message in logs))


if __name__ == "__main__":
    unittest.main()
