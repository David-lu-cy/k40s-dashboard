"""Offline checks for the single-file dashboard and its default build."""

import datetime
import json
import os
import re
import shutil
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
                for selector in ("#page-hub.active", ".calendar-card", ".gtasks-dialog", ".schedule-dialog"):
                    self.assertIn("minmax(0,1fr)", page.style(selector)["grid-template-rows"].replace(" ", ""))
                for selector in ("#gtasksList", "#gtasksSettings", "#courseList", "#pickupList", "#scheduleEditorList"):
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

    def test_hub_cards_dom_and_privacy_hooks(self):
        required = {
            "hubSideModes", "profilePanel", "schedulePanel", "pickupPanel", "pickupCount",
            "courseBanner", "courseStateTag", "courseCountdown", "courseMainTitle", "courseMainMeta",
            "courseWeekdays", "courseList", "editScheduleBtn", "scheduleModalLayer", "scheduleForm",
            "scheduleEditorList", "pickupList", "pickupStatus", "albumArt", "albumCover",
            "trackState", "trackPercent",
        }
        for page in self.pages:
            with self.subTest(file=page.path.name):
                self.assertFalse(required - page.ids.keys())
                self.assertEqual(page.ids["albumCover"][0], "img")
                self.assertIn("hidden", page.ids["albumCover"][1])
                self.assertIn("isSmsAuthorized()", page.text)
                self.assertIn("extractPickupCodes(sms", page.text)
                self.assertIn("encodeCoursesToHubEvents(", page.text)
                self.assertIn("decodeCoursesFromHub(", page.text)
                self.assertIn("computeCourseStatus(", page.text)
                self.assertIn("computePlayerSnapshot(", page.text)

    def _run_pure_js(self, js_body: str):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is required to execute embedded JS pure-function tests")
        source = TEMPLATE.read_text(encoding="utf-8")
        pure = source.split("/* PURE_HUB_CARDS_START */", 1)[1].split("/* PURE_HUB_CARDS_END */", 1)[0]
        harness = f"{pure}\nconst __result = (() => {{\n{js_body}\n}})();\nprocess.stdout.write(JSON.stringify(__result));\n"
        result = subprocess.run(
            [node, "-e", harness],
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_pickup_code_extraction_and_privacy_boundary(self):
        data = self._run_pure_js(r"""
            const samples = [
              { from: '10690001', time: '2027-01-02 09:10', text: '【菜鸟驿站】您的圆通包裹已到西门菜鸟驿站，凭取件码 12-3-4567 领取，营业时间09:00-21:00。' },
              { from: '10690002', time: '2027-01-02 09:15', text: '【丰巢】您的顺丰快递已存入A区丰巢快递柜，取件码839201，请在24小时内领取。' },
              { from: '10690003', time: '2027-01-02 09:20', text: '【兔喜生活】您的包裹已到达东门兔喜超市，提货码：A2048，请及时取件。' },
              { from: '10690004', time: '2027-01-02 09:25', text: '【速递易】您的EMS包裹已放入3号箱，提取码 659214，请尽快取走。' },
              { from: '10690005', time: '2027-01-02 09:30', text: '【近邻宝】您的包裹已到学生公寓3号楼近邻宝，取件码：B-102-34，请凭码取件。' },
              { from: '10690006', time: '2027-01-02 09:35', text: '【菜鸟】您的2个包裹已到校内菜鸟驿站，取件码：5-2-3019、5-2-3020，请及时领取。' },
              { from: '10690007', time: '2027-01-02 09:40', text: '【菜鸟驿站】凭6-1-2045取件，地址：南区2栋楼下，联系13800138000' },
              { from: '10690008', time: '2027-01-02 09:45', text: '【妈妈驿站】请凭取货码：7-4-882 到妈妈驿站取件' },
              { from: '10690009', time: '2027-01-02 09:50', text: '【京东快递】您的包裹已放至京东快递柜，开柜码：592831' },
              { from: '10690010', time: '2027-01-02 09:55', text: '[14:22] 【圆通速递】快件已放货架号 15-2-08，请今日取走' },
              { from: '10690011', time: '2027-01-02 09:58', text: '【顺丰速运】请凭提货码 SF8291 到网点领取' },
              // Duplicate should be deduplicated
              { from: '10690002', time: '2027-01-02 09:59', text: '【丰巢】提醒：取件码839201，请尽快取出。' },
              // False positives that MUST be ignored
              { from: '10690090', time: '2027-01-02 10:00', text: '[12:34] 您的验证码为 482910，5 分钟内有效，请勿向他人透露。' },
              { from: '10690091', time: '2027-01-02 10:01', text: 'Your login code is A7K2P9. Do not share it.' },
              { from: '10010', time: '2027-01-02 10:02', text: '[10:06] 本月套餐流量剩余 18.6 GB。' },
              { from: '10690092', time: '2027-01-02 10:03', text: '【顺丰速运】您的快件运单号 SF1234567890 正在派送中，联系电话 13912345678' },
              { from: '10690093', time: '2027-01-02 10:04', text: '【银行】您尾号 8821 的卡于 2027-01-02 12:34 消费 128 元，凭动态码 662910 确认' },
              { from: '10690094', time: '2027-01-02 10:05', text: '【某网盘】您分享的文件下载链接提取码：k9a2' }
            ];
            return {
              authorized: extractPickupCodes(samples, { authorized: true }),
              unauthorized: extractPickupCodes(samples, { authorized: false })
            };
        """)
        self.assertEqual(data["unauthorized"], [])
        codes = [item["code"] for item in data["authorized"]]
        self.assertEqual(
            codes,
            [
                "12-3-4567", "839201", "A2048", "659214", "B-102-34",
                "5-2-3019", "5-2-3020", "6-1-2045", "7-4-882", "592831",
                "15-2-08", "SF8291",
            ],
        )
        self.assertEqual(data["authorized"][0]["station"], "菜鸟驿站")
        self.assertIn("西门菜鸟驿站", data["authorized"][0]["location"])
        self.assertEqual(data["authorized"][1]["station"], "丰巢")

    def test_course_schedule_countdown_and_hub_roundtrip(self):
        data = self._run_pure_js(r"""
            const existingEvents = [
              { id: 'ev-1', title: '高等数学期末考试', date: '2027-01-12', tag: 'EXAM' },
              { id: 'ev-2', title: 'C 语言大作业', date: '2027-01-05', tag: 'DDL' }
            ];
            const courses = [
              { id: 'cls-1', day: 1, slot: '1-2', start: '08:00', end: '09:35', name: '高等数学', room: '教A-201' },
              { id: 'cls-2', day: 1, slot: '3-4', start: '10:00', end: '11:35', name: '数据结构', room: '教B-305' },
              { id: 'cls-3', day: 7, slot: '9-10', start: '19:00', end: '20:35', name: '操作系统研讨', room: '实验楼-405' }
            ];
            const encoded = encodeCoursesToHubEvents(courses, existingEvents);
            const decoded = decodeCoursesFromHub({ events: encoded });
            return {
              encoded,
              decoded,
              directDecoded: decodeCoursesFromHub({ courses }),
              empty: computeCourseStatus([], { day: 1, minutes: 500 }),
              inClass: computeCourseStatus(decoded, { day: 1, minutes: 8 * 60 + 40 }),
              between: computeCourseStatus(decoded, { day: 1, minutes: 9 * 60 + 42 }),
              wrapWeek: computeCourseStatus(decoded, { day: 7, minutes: 21 * 60 }),
              labels: [
                formatCourseCountdown(0.2),
                formatCourseCountdown(18),
                formatCourseCountdown(90),
                formatCourseCountdown(1500)
              ]
            };
        """)
        # Verify strict /api/hub events schema compatibility (munch_hub.py contract)
        self.assertEqual(len(data["encoded"]), 5)
        for ev in data["encoded"]:
            self.assertEqual(set(ev.keys()), {"id", "title", "date", "tag"})
            self.assertLessEqual(len(ev["id"]), 64)
            self.assertLessEqual(len(ev["title"]), 160)
            self.assertLessEqual(len(ev["tag"]), 32)
            self.assertEqual(datetime.date.fromisoformat(ev["date"]).isoformat(), ev["date"])
        # Non-course events preserved
        preserved_ids = [ev["id"] for ev in data["encoded"] if not ev["tag"].startswith("COURSE|")]
        self.assertEqual(preserved_ids, ["ev-1", "ev-2"])
        # Round-trip course data intact
        self.assertEqual([c["name"] for c in data["decoded"]], ["高等数学", "数据结构", "操作系统研讨"])
        self.assertEqual(data["decoded"][0]["room"], "教A-201")
        self.assertEqual(len(data["directDecoded"]), 3)
        # Status & countdown calculations
        self.assertIsNone(data["empty"]["current"])
        self.assertIsNone(data["empty"]["next"])
        self.assertEqual(data["inClass"]["current"]["name"], "高等数学")
        self.assertEqual(data["inClass"]["currentRemainingMin"], 55)
        self.assertEqual(data["inClass"]["next"]["name"], "数据结构")
        self.assertEqual(data["inClass"]["nextInMin"], 80)
        self.assertIsNone(data["between"]["current"])
        self.assertEqual(data["between"]["next"]["name"], "数据结构")
        self.assertEqual(data["between"]["nextDaysAhead"], 0)
        self.assertEqual(data["between"]["nextInMin"], 18)
        self.assertIsNone(data["wrapWeek"]["current"])
        self.assertEqual(data["wrapWeek"]["next"]["name"], "高等数学")
        self.assertEqual(data["wrapWeek"]["nextDaysAhead"], 1)
        self.assertEqual(data["wrapWeek"]["nextInMin"], 11 * 60)
        self.assertEqual(data["labels"], ["1分", "18分", "1小时30分", "1天1小时"])

    def test_music_cover_sanitization_and_player_snapshot(self):
        data = self._run_pure_js(r"""
            const pngUri = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=';
            return {
              validData: sanitizeCoverUrl(pngUri),
              validLocal: sanitizeCoverUrl('/static/cover.jpg'),
              validHttps: sanitizeCoverUrl('https:' + '//cdn.example.com/art.jpg'),
              rejectJs: sanitizeCoverUrl('javascript:alert(1)'),
              rejectHtmlData: sanitizeCoverUrl('data:text/html;base64,PHNjcmlwdD4='),
              rejectProtocolRel: sanitizeCoverUrl('//evil.example.com/x.png'),
              lrcFallback: resolvePlayerCover({ title: 'T', lrc: '[cover:/static/cover.jpg]\n[00:00.00]Hi' }),
              directPreferred: resolvePlayerCover({ title: 'T', cover: pngUri, lrc: '[cover:/static/other.jpg]' }),
              missingCover: resolvePlayerCover({ title: 'T', artist: 'A' }),
              snapPlaying: computePlayerSnapshot(
                { title: 'Track', artist: 'Artist', album: 'Album', cover: pngUri },
                { host: true, duration: 200, position: 50, playing: true, paused: false }
              ),
              snapPausedHost: computePlayerSnapshot(
                { title: 'Track', artist: 'Artist' },
                { host: true, duration: 0, position: 0, playing: false, paused: true }
              ),
              snapFocusDone: computePlayerSnapshot(
                { title: '专注时间', artist: 'Pomodoro' },
                { focus: true, duration: 1500, position: 1500, playing: false, paused: true }
              )
            };
        """)
        self.assertTrue(data["validData"].startswith("data:image/png;base64,"))
        self.assertEqual(data["validLocal"], "/static/cover.jpg")
        self.assertTrue(data["validHttps"].endswith("/art.jpg"))
        self.assertEqual(data["rejectJs"], "")
        self.assertEqual(data["rejectHtmlData"], "")
        self.assertEqual(data["rejectProtocolRel"], "")
        self.assertEqual(data["lrcFallback"], "/static/cover.jpg")
        self.assertEqual(data["directPreferred"], data["validData"])
        self.assertEqual(data["missingCover"], "")
        self.assertEqual(data["snapPlaying"]["subtitle"], "Artist · Album")
        self.assertEqual(data["snapPlaying"]["stateText"], "播放中")
        self.assertEqual(data["snapPlaying"]["stateKey"], "playing")
        self.assertEqual(data["snapPlaying"]["progressPctText"], "25%")
        self.assertEqual(data["snapPausedHost"]["stateText"], "同步暂停")
        self.assertEqual(data["snapPausedHost"]["progressPctText"], "--")
        self.assertEqual(data["snapFocusDone"]["stateText"], "已完成")
        self.assertEqual(data["snapFocusDone"]["stateKey"], "done")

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
