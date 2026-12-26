#!/usr/bin/env python3
"""
宿主机侧（Host-Side）仪表盘构建与壁纸打包工具。

设计目标：
1. 公开仓库默认零版权图片依赖：默认模式 (--mode default) 输出纯程序化 OLED 星空主题，Debian 13 端 0 图片内存开销。
2. 构建期壁纸注入（在宿主机制作 Debian 13 rootfs 或部署前完成解包/缩放/压缩，避免在 K40S 上做图片转码或占用额外内存）：
   - 支持本地图片 (--wallpaper path/to/img.jpg)
   - 支持 Steam Wallpaper Engine 场景包 (--we-pkg path/to/scene.pkg 或创意工坊目录)
   - 支持私有地址拉取 (--private-url https://... 或环境变量 WALLPAPER_PRIVATE_URL + WALLPAPER_AUTH_TOKEN)
   - 支持直接输出静态资源到 Debian 13 overlay 目录 (--inject-overlay ../kernel/overlay)，让壁纸走独立静态文件缓存而非挤占 Python 进程常驻堆内存。
"""
from __future__ import annotations

import argparse
import base64
import io
import os
import re
import struct
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_HTML = ROOT / "index.html"
DEFAULT_OUT = ROOT / "dist" / "k40s_debian13_dashboard.html"
CUSTOM_OUT = ROOT / "dist" / "k40s_debian13_dashboard.custom.html"


def extract_png_from_we_pkg(pkg_or_dir: Path) -> bytes:
    """从 Wallpaper Engine scene.pkg (PKGV*) 的 .tex 容器中提取原始图片字节流。"""
    pkg_path = pkg_or_dir / "scene.pkg" if pkg_or_dir.is_dir() else pkg_or_dir
    data = pkg_path.read_bytes()
    pos = 0

    def r_i32() -> int:
        nonlocal pos
        val = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        return val

    def r_str() -> str:
        nonlocal pos
        n = r_i32()
        s = data[pos : pos + n].decode("utf-8", errors="replace")
        pos += n
        return s

    magic = r_str()
    if not magic.startswith("PKGV"):
        raise ValueError(f"Unsupported pkg header: {magic}")
    count = r_i32()
    entries = [(r_str(), r_i32(), r_i32()) for _ in range(count)]
    base = pos

    for name, off, sz in entries:
        if name.endswith(".tex"):
            blob = data[base + off : base + off + sz]
            png_idx = blob.find(b"\x89PNG\r\n\x1a\n")
            if png_idx != -1:
                iend = blob.find(b"IEND", png_idx)
                return blob[png_idx : iend + 8] if iend != -1 else blob[png_idx:]
            jpg_idx = blob.find(b"\xff\xd8\xff")
            if jpg_idx != -1:
                return blob[jpg_idx:]
    raise FileNotFoundError(f"No embedded PNG/JPEG texture found in {pkg_path}")


def fetch_private_wallpaper(url: str, token: str = "") -> bytes:
    headers = {"User-Agent": "k40s-dashboard-builder/1.0"}
    if token:
        headers["Authorization"] = token if " " in token else f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def optimize_wallpaper_bytes(raw: bytes, max_w: int = 1366, max_h: int = 768, quality: int = 84) -> tuple[bytes, str]:
    """在宿主机将大图降采样压缩至 K40S 视网膜横屏最佳体积 (~130KB)，降低传输与浏览器显存占用。"""
    try:
        from PIL import Image

        im = Image.open(io.BytesIO(raw)).convert("RGB")
        im.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue(), "image/jpeg"
    except ImportError:
        # 宿主机未装 Pillow 时回退原字节流识别
        mime = "image/png" if raw.startswith(b"\x89PNG") else "image/jpeg"
        return raw, mime


def patch_html_texture(template_text: str, texture_url: str) -> str:
    patched, count = re.subn(
        r"(textureUrl:\s*)'[^']*'",
        lambda m: f"{m.group(1)}'{texture_url}'",
        template_text,
        count=1,
    )
    if count != 1:
        raise RuntimeError("Failed to locate ADAPTER_CONFIG.wallpaperEngine.textureUrl in index.html")
    return patched


def build_dashboard(
    mode: str = "default",
    wallpaper_path: Path | None = None,
    we_pkg_path: Path | None = None,
    private_url: str = "",
    auth_token: str = "",
    out_html: Path | None = None,
    inject_overlay: Path | None = None,
) -> Path:
    tpl = TEMPLATE_HTML.read_text(encoding="utf-8")
    raw_img: bytes | None = None

    if we_pkg_path:
        raw_img = extract_png_from_we_pkg(we_pkg_path)
        mode = "custom"
    elif wallpaper_path:
        raw_img = wallpaper_path.read_bytes()
        mode = "custom"
    elif private_url:
        raw_img = fetch_private_wallpaper(private_url, auth_token)
        mode = "custom"

    target = out_html or (CUSTOM_OUT if mode == "custom" else DEFAULT_OUT)
    target.parent.mkdir(parents=True, exist_ok=True)

    if mode == "default" or raw_img is None:
        html_out = patch_html_texture(tpl, "")
        target.write_bytes(html_out.encode("utf-8"))
        if inject_overlay:
            web_dir = inject_overlay / "usr" / "share" / "munch-dashboard"
            web_dir.mkdir(parents=True, exist_ok=True)
            (web_dir / "index.html").write_bytes(html_out.encode("utf-8"))
        return target

    opt_bytes, mime = optimize_wallpaper_bytes(raw_img)

    # 若指定注入 Debian 13 rootfs overlay，将图片拆为独立静态文件以减少后端常驻内存
    if inject_overlay:
        ext = "png" if mime == "image/png" else "jpg"
        web_dir = inject_overlay / "usr" / "share" / "munch-dashboard"
        web_dir.mkdir(parents=True, exist_ok=True)
        (web_dir / f"wallpaper.{ext}").write_bytes(opt_bytes)
        overlay_html = patch_html_texture(tpl, f"/static/wallpaper.{ext}")
        (web_dir / "index.html").write_bytes(overlay_html.encode("utf-8"))

    b64 = base64.b64encode(opt_bytes).decode("ascii")
    single_html = patch_html_texture(tpl, f"data:{mime};base64,{b64}")
    target.write_bytes(single_html.encode("utf-8"))
    return target


def _self_test() -> None:
    tpl = TEMPLATE_HTML.read_text(encoding="utf-8")
    p_def = patch_html_texture(tpl, "")
    assert "textureUrl: ''" in p_def
    p_cus = patch_html_texture(tpl, "/static/wallpaper.jpg")
    assert "textureUrl: '/static/wallpaper.jpg'" in p_cus

    # 构造最小 PKGV0017 虚拟包验证解包解析器
    fake_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x00IEND\xaeB`\x82"
    tex_blob = b"TEXV0005\x00" + fake_png
    entry_name = b"materials/test.tex"
    magic = b"PKGV0017"
    pkg = (
        struct.pack("<I", len(magic))
        + magic
        + struct.pack("<I", 1)
        + struct.pack("<I", len(entry_name))
        + entry_name
        + struct.pack("<II", 0, len(tex_blob))
        + tex_blob
    )
    tmp_pkg = ROOT / "dist" / "_selftest.pkg"
    tmp_pkg.parent.mkdir(parents=True, exist_ok=True)
    try:
        tmp_pkg.write_bytes(pkg)
        assert extract_png_from_we_pkg(tmp_pkg) == fake_png
    finally:
        tmp_pkg.unlink(missing_ok=True)
    print("build_dashboard self-test: PASS")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build K40S Debian 13 OLED Dashboard on Host PC")
    parser.add_argument("--mode", choices=["default", "custom"], default="default", help="default=零图片程序化星空; custom=注入自定义壁纸")
    parser.add_argument("--wallpaper", type=Path, help="本地自定义壁纸图片路径 (JPG/PNG/WebP)")
    parser.add_argument("--we-pkg", type=Path, help="Wallpaper Engine scene.pkg 文件或创意工坊目录路径")
    parser.add_argument("--private-url", default=os.environ.get("WALLPAPER_PRIVATE_URL", ""), help="私有壁纸下载地址 (或设环境变量 WALLPAPER_PRIVATE_URL)")
    parser.add_argument("--out", type=Path, help="指定输出 HTML 路径")
    parser.add_argument("--inject-overlay", type=Path, help="将静态产物直接写入 Debian 13 rootfs overlay 目录 (例如 ../kernel/overlay)")
    parser.add_argument("--self-test", action="store_true", help="运行构建器自检断言")
    args = parser.parse_args()

    if args.self_test:
        _self_test()
        return 0

    token = os.environ.get("WALLPAPER_AUTH_TOKEN", "")
    out = build_dashboard(
        mode=args.mode,
        wallpaper_path=args.wallpaper,
        we_pkg_path=args.we_pkg,
        private_url=args.private_url,
        auth_token=token,
        out_html=args.out,
        inject_overlay=args.inject_overlay,
    )
    print(f"Built dashboard ({out.stat().st_size:,} bytes) -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
