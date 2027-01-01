# Redmi K40S (`munch`) Debian 13 动态时钟与 OLED 监控仪表盘

> 专为 **Redmi K40S / POCO F4（骁龙 870，主线 Linux / Debian 13 `trixie`）** `20:9` 横屏触控副屏设计的 **动态月轨时钟 + 系统监控仪表盘**。
>
> **隐私、版权与低内存架构**：本公开仓库**不包含任何第三方版权壁纸原图**，开箱提供**零图片内存占用的「程序化 OLED 月夜星轨」默认主题**；同时提供宿主机侧构建工具 [`scripts/build_dashboard.py`](./scripts/build_dashboard.py)，在**宿主机打包写入 Debian 13 镜像前**按需注入你的本地壁纸、Steam Wallpaper Engine `scene.pkg` 或私有 URL 壁纸——所有图片解包与降采样均在宿主机完成，不占用 K40S Debian 主机的运行内存与算力。

---

## 一、目录结构

```text
k40s-dashboard/
├── README.md                              # 架构说明、构建指南与后端接口契约
├── PROMPT.md                              # 定稿版完整 AI 开发提示词规格书
├── index.html                             # 前端源码（默认启用零图片内存开销的程序化月夜星轨主题）
├── scripts/
│   └── build_dashboard.py                 # 宿主机侧壁纸编译与 Debian 13 overlay 注入脚本
├── tests/
│   └── test_dashboard.py                  # 标准库离线单测
├── dist/
│   ├── k40s_debian13_dashboard.html       # 【公开默认构建】零外部依赖的程序化星空单文件成品
│   └── *.custom.html                      # 【本地私有构建，已 gitignore】注入自定义壁纸后的成品
└── materials/                             # 【本地私有原料，已 gitignore】存放本地原图或 WE scene.pkg
```

---

## 二、核心设计与 K40S 硬件适配特性

1. **K40S `20:9` 横屏一屏布局与 2.76mm 居中前摄挖孔避让**
   - 按 `873 × 393 px`（物理 `2400 × 1080`）逻辑视口定制，全局锁定 `100vw × 100vh` 零外层滚动条。
   - 支持**左挖孔（按键朝上，90°）**与**右挖孔（翻转 180°，270°）**一键切换：在挖孔侧自动留出 `30px`（叠合 `env(safe-area-inset-*)`）纯黑 `#000000` 安全走廊。
2. **双模式动态背景（默认程序化星空 / 自定义 Wallpaper Engine 5 路粒子还原）**
   - **默认模式（`--mode default`）**：纯 Canvas 程序化绘制满月、闪烁星群、夜城剪影、流星与尾焰耀斑，**0 KB 位图解码开销**。
   - **自定义壁纸模式（`--wallpaper` / `--we-pkg` / `--private-url`）**：支持在宿主机自动解包 Wallpaper Engine `scene.pkg`（`.tex` 纹理）并叠加双发射器流星、火箭呼吸耀斑、尾焰火星、烟头微光与窗前飘烟；默认限帧 `30 FPS`，屏幕熄屏（`document.hidden`）自动挂起零功耗。
3. **五个桌面视图**
   - **时钟**：60fps 毫秒级平滑扫描月轨秒针环 + 翻页发光 `HH:MM` + 由 **CPU 占用率与 5G 实时吞吐**驱动的 24 段动态频谱条 + 一键「纯享壁纸」无边模式。
   - **总览**：单屏展示 `CPU + SoC 温度`、`Adreno 650 GPU + 温度`、`内存 + ZRAM`、`BMS 电量 / 充放电功率(W) / 电池温度`、`UFS 存储` 及 `5G / Wi-Fi / USB` 三通道实时上下行速率与双色波形。
   - **容器**：Docker 运行中容器实时 CPU%、内存条、网络 I/O，支持「运行中 / 全部容器」筛选。
   - **网络**：`5G (rmnet_data0)`、`Wi-Fi (wlan0)`、`USB (usb0)` 与虚拟组网接口（`tailscale0` / `wg0` / `docker0`）只读防失联详情 + 点击一键复制 IP。
   - **伴侣**提供个人名片、月历待办和播放器。点击日期可筛选当前清单并预填新任务的截止日，再点一次可清除筛选。工具栏的「清理」会删除当前清单中所有已完成任务，包括筛选范围外的任务。
4. **多重 AMOLED 防烧屏保护**
   - 纯黑 `#000000` 基底 + 每 60 秒 `±2px` 8 步环形**像素微移（Pixel Shift）** + 夜间极暗微光开关 + `Screen Wake Lock` 常亮请求 + 闲置自动切回动态时钟（`idleAutoClockSec`）。
   - 时钟页将秒针和背景画布独立合成，其余视图保留背景静帧。控制中心会忽略写入过程中及写入成功后 2.5 秒内发起的旧控制快照。

---

## 三、宿主机侧构建与写入 Debian 13 指南（零目标机内存负担）

选择「默认主题」还是「自定义私有壁纸」均**在宿主机制作镜像或部署阶段完成**：

### 选项 A：使用默认程序化月夜主题（零图片内存占用）
```bash
python3 scripts/build_dashboard.py --mode default
# 产物：dist/k40s_debian13_dashboard.html
python3 -m unittest discover -s tests -v
```

### 选项 B：在宿主机注入本地图片或 Wallpaper Engine `scene.pkg`
```bash
# 1. 从本地图片构建（宿主机若装有 Pillow 会自动降采样至 1366×768 ~130KB JPEG）
python3 scripts/build_dashboard.py --wallpaper ./materials/my_wallpaper.jpg

# 2. 直接解包本地 Steam Wallpaper Engine 创意工坊目录或 scene.pkg
python3 scripts/build_dashboard.py --we-pkg ./materials/wallpaper_engine_2868848122
# 产物：dist/k40s_debian13_dashboard.custom.html（已被 .gitignore 忽略，不会误推公开仓）
```

### 选项 C：从私有仓库 / 私有对象存储 URL 拉取构建（适合 GitHub Actions CI）
在 CI Secrets 或宿主机环境变量中配置私有壁纸地址与鉴权 Token，构建期自动拉取并编译：
```bash
export WALLPAPER_PRIVATE_URL="https://private-storage.example.com/k40s/wallpaper.jpg"
export WALLPAPER_AUTH_TOKEN="ghp_xxxxxxxxxxxxxxxxxxxx"
python3 scripts/build_dashboard.py --inject-overlay ../kernel/overlay
```
> **内存优化细节**：传入 `--inject-overlay ../kernel/overlay` 时，构建器会将压缩后的壁纸拆分为独立静态文件 `/usr/share/munch-dashboard/wallpaper.jpg` 写入 Debian 13 `overlay/`，使壁纸直接走内核 Page Cache 静态文件流而非驻留在 Python 后端进程堆内存中。

---

## 四、后端可替换数据接口契约 (`ADAPTER_CONFIG`)

前端所有数据接入逻辑均解耦在 [`index.html`](./index.html) 顶部的 `ADAPTER_CONFIG` 与 `DashboardDataAdapter`：
- 对接 [`k40s-mainline-linux`](https://github.com/David-lu-cy/k40s-mainline-linux) 的 `munch-dashboard.py`（`:8090`）时，其零外部 CDN 结构原生满足 `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:;` 严格 CSP 策略。
- `GET /api/stats` 中的 `screen.flipped` 可直接绑定 `setHoleSide(flipped ? 'right' : 'left')`，与 Wayland `wlr-randr` 90°/270° 旋转自动联动挖孔安全区。
- 控制中心的「USB 5G 共享网卡」通过 `POST /api/control` 写入 `usb_tethering`。默认关闭，保留电脑的 Wi-Fi 网关。开启后通过 USB 共享 5G。网络页使用 `usb_net` 显示模式和队列信息，缺少模式时回退到开关状态。
- 伴侣页在初始化、切入页面和每 15 秒通过同源 `GET /api/gtasks` 获取清单。编辑、同步和连接操作使用 `POST /api/gtasks`。点击齿轮可复制授权链接、填入回调链接或 Refresh Token，也可复制宿主机桥接命令。
- 直接打开 HTML 文件会进入本地预览。任务和清单选择保存在浏览器的 `localStorage` 中，授权流程仅作模拟。请勿在预览中填入真实凭据。
