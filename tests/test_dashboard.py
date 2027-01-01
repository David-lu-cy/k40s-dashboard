"""Offline checks for the single-file dashboard and its default build."""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "build_dashboard.py"
TEMPLATE = ROOT / "index.html"
DIST = ROOT / "dist" / "k40s_debian13_dashboard.html"


class Dashboard(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.raw = path.read_bytes()
        self.text = self.raw.decode("utf-8")
        self.tags = []
        self.feed(self.text)
        self.close()
        self.ids = {attrs["id"]: (tag, attrs) for tag, attrs in self.tags if "id" in attrs}
        css = self.text.split("<style>", 1)[1].split("</style>", 1)[0]
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        self.rules = re.findall(r"([^{}]+)\{([^{}]*)\}", css)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def style(self, selector):
        properties = {}
        for selectors, declarations in self.rules:
            if selector not in (part.strip() for part in selectors.split(",")):
                continue
            for declaration in declarations.split(";"):
                key, _, value = declaration.partition(":")
                if key.strip():
                    properties[key.strip()] = value.strip()
        return properties


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = [Dashboard(path) for path in (TEMPLATE, DIST)]

    def test_lf_and_safe_dom(self):
        for page in self.pages:
            with self.subTest(file=page.path.name):
                self.assertNotIn(b"\r", page.raw)
                self.assertTrue(page.raw.endswith(b"\n"))
                self.assertNotIn("innerHTML", page.text)
                self.assertEqual(len(page.ids), sum("id" in attrs for _, attrs in page.tags))

    def test_default_wallpaper_and_offline_csp(self):
        for page in self.pages:
            with self.subTest(file=page.path.name):
                self.assertRegex(page.text, r"wallpaperEngine:\s*\{\s*textureUrl: ''")
                policy = next(a["content"] for tag, a in page.tags if tag == "meta"
                              and a.get("http-equiv") == "Content-Security-Policy")
                directives = {item.strip() for item in policy.split(";")}
                self.assertTrue({"default-src 'none'", "connect-src 'self'", "img-src 'self' data:",
                                 "script-src 'unsafe-inline'", "style-src 'unsafe-inline'"} <= directives)
                for _, attrs in page.tags:
                    for name in ("src", "href", "xlink:href", "srcset", "poster", "action", "data"):
                        self.assertNotRegex(attrs.get(name) or "", r"(?i)(?:https?:)?//")
                self.assertNotRegex(page.text, r"""(?i)(?:url\(|@import\s+)\s*['"]?(?:https?:)?//""")
                # The two addresses in form fields are display/copy examples only.
                script = page.text.split("<script>", 1)[1]
                self.assertNotRegex(script, r"(?i)https?://")

    def test_fixed_viewport_and_internal_scrolling(self):
        for page in self.pages:
            with self.subTest(file=page.path.name):
                dash = page.style(".oled-dashboard")
                self.assertEqual((dash["width"], dash["height"], dash["overflow"]), ("873px", "393px", "hidden"))
                self.assertEqual(page.style("body.fullscreen-device")["overflow"], "hidden")
                self.assertEqual(page.style(".shift-viewport")["overflow"], "clip")
                self.assertRegex(page.text, r'class="shift-viewport">\s*<div class="pixel-shift-stage"')
                self.assertEqual(page.style(".tab-page.active")["min-height"], "0")
                self.assertEqual(page.style(".tab-page.active")["overflow"], "hidden")
                for selector in ("#page-hub.active", ".calendar-card", ".gtasks-dialog"):
                    self.assertIn("minmax(0,1fr)", page.style(selector)["grid-template-rows"].replace(" ", ""))
                for selector in ("#gtasksList", "#gtasksSettings"):
                    style = page.style(selector)
                    self.assertEqual((style["min-height"], style["overflow-y"]), ("0", "auto"))

    def test_punch_hole_and_flip_margins(self):
        for page in self.pages:
            with self.subTest(file=page.path.name):
                hole = page.style(".k40s-punch-hole")
                self.assertEqual((hole["width"], hole["height"], hole["background"]), ("30px", "30px", "#000000"))
                mask = page.style(".oled-dashboard::after")
                self.assertEqual((mask["width"], mask["background"]), ("var(--safe)", "#000000"))
                for side in ("left", "right"):
                    selector = f'.oled-dashboard[data-hole="{side}"]'
                    self.assertIn("30px", page.style(selector)["--safe"])
                    self.assertIn(f"safe-area-inset-{side}", page.style(selector)["--safe"])
                    self.assertIn("var(--safe)", page.style(selector + " .pixel-shift-stage")["padding-" + side])
                    layer = page.style(f'[data-hole="{side}"] .inbox-layer')
                    self.assertIn("var(--safe)", layer["padding-" + side])

    def test_compositing_and_integer_shift(self):
        for page in self.pages:
            with self.subTest(file=page.path.name):
                for selector in (".we-canvas-layer", "#weLiveCanvas", ".orbital-dial", ".album", ".live-spectrum"):
                    style = page.style(selector)
                    self.assertEqual(style["contain"], "layout paint")
                    self.assertEqual(style["backface-visibility"], "hidden")
                    self.assertEqual(style["transform"], "translateZ(0)")
                    self.assertNotIn("filter", style)
                for selectors, declarations in page.rules:
                    if ".orbital-dial" in selectors:
                        self.assertNotIn("backdrop-filter", declarations)
                self.assertIn("radial-gradient", page.style(".orbital-dial")["background"])
                for selector in (".clock-main-col", ".clock-bottom-dock"):
                    self.assertEqual(page.style(selector)["backdrop-filter"], "var(--material)")
                self.assertNotIn("drop-shadow", page.text)
                self.assertNotIn("transition", page.style(".pixel-shift-stage"))
                self.assertIn("translate3d(${Math.round(dx)}px, ${Math.round(dy)}px, 0)", page.text)

    def test_control_poll_protection(self):
        for page in self.pages:
            with self.subTest(file=page.path.name):
                poll = page.text.split("async _pollOnce()", 1)[1].split("_startMock()", 1)[0]
                self.assertLess(poll.index("const pollStarted"), poll.index("await dashboardRequest"))
                for guard in ("revision !== controlRevision", "controlQueue.length", "adjustingBrightness",
                              "pollStarted < controlProtectedUntil"):
                    self.assertIn(guard, poll)
                self.assertIn("mapped.control = null", poll)
                write = page.text.split("async function changeControl", 1)[1].split("brightness.oninput", 1)[0]
                self.assertLess(write.index("await DashboardDataAdapter.writeControl"),
                                write.index("controlProtectedUntil = performance.now() + 2500"))
                self.assertIn("tethering: confirmedControl.usb_tethering", write)

    def test_task_panel_and_settings(self):
        required = {
            "page-hub", "monthTitle", "monthPrev", "monthToday", "monthNext", "monthGrid",
            "gtasksBadge", "gtasksListSelect", "gtasksSyncBtn", "gtasksClearBtn", "gtasksSettingsBtn",
            "gtasksList", "gtasksQuickForm", "gtasksFilter", "gtasksModalLayer", "gtasksSettings",
            "gtasksAuthUrl", "gtasksBuildUrl", "gtasksConnect", "gtasksDisconnect", "gtasksBridge",
        }
        for page in self.pages:
            with self.subTest(file=page.path.name):
                self.assertFalse(required - page.ids.keys())
                self.assertEqual(page.ids["gtasksListSelect"][0], "select")
                self.assertEqual(page.ids["gtasksListSelect"][1]["aria-label"], "任务列表")
                inputs = {a["name"]: a for tag, a in page.tags if tag == "input" and "name" in a}
                self.assertEqual(inputs["due"]["type"], "date")
                for name in ("client_secret", "code", "refresh_token"):
                    self.assertEqual(inputs[name]["type"], "password")
                self.assertIn("readonly", page.ids["gtasksAuthUrl"][1])
                self.assertIn("sync_google_tasks.py --k40s-url", page.ids["gtasksBridge"][1]["value"])
                self.assertIn("task.due === selectedDate", page.text)
                self.assertIn("marked.set(task.due", page.text)

    def test_task_api_and_mock(self):
        actions = {"add_task", "toggle_task", "delete_task", "clear_completed", "select_list",
                   "sync", "build_auth_url", "configure_oauth", "disconnect"}
        for page in self.pages:
            with self.subTest(file=page.path.name):
                self.assertIn("gtasksUrl: '/api/gtasks'", page.text)
                self.assertIn("dashboardRequest(ADAPTER_CONFIG.gtasksUrl, body)", page.text)
                self.assertIn("await DashboardDataAdapter.requestGTasks()", page.text)
                self.assertIn("await DashboardDataAdapter.requestGTasks(body)", page.text)
                self.assertIn("pollGTasks(); }, 15000)", page.text)
                self.assertTrue(actions <= set(re.findall(r"action:\s*'(\w+)'", page.text)))
                mock = page.text.split("function requestMockGTasks", 1)[1].split("const DashboardDataAdapter", 1)[0]
                self.assertTrue(actions <= set(re.findall(r"case '(\w+)'", mock)))
                self.assertIn("localStorage.getItem(mockTasksKey)", page.text)
                self.assertIn("localStorage.setItem(mockTasksKey", mock)
                self.assertNotRegex(mock, r"client_secret|refresh_token")

    def test_usb_control_and_telemetry(self):
        for page in self.pages:
            with self.subTest(file=page.path.name):
                self.assertIn("usb_tethering: false", page.text)
                self.assertTrue(any(tag == "button" and a.get("data-switch") == "usb_tethering"
                                    for tag, a in page.tags))
                for marker in ("raw.usb_net", "control.usb_tethering", "n.iface === 'usb0'",
                               "WINNCM · 免抢网关", "USB 5G 共享 NAT", "usbNet.qdisc", "usbNet.rps_cpus"):
                    self.assertIn(marker, page.text)

    def run_builder(self, *args):
        result = subprocess.run([sys.executable, str(BUILDER), *args], cwd=ROOT,
                                env={**os.environ, "WALLPAPER_PRIVATE_URL": ""},
                                capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_build_self_test(self):
        self.assertIn("self-test: PASS", self.run_builder("--self-test"))

    def test_default_build_matches_template_and_overlay(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "dist") as temp:
            target = Path(temp) / "build.html"
            overlay = Path(temp) / "overlay"
            self.run_builder("--mode", "default", "--out", str(target), "--inject-overlay", str(overlay))
            for path in (TEMPLATE, DIST, overlay / "usr/share/munch-dashboard/index.html"):
                self.assertEqual(target.read_bytes(), path.read_bytes(), str(path))


if __name__ == "__main__":
    unittest.main()
