# -*- coding: utf-8 -*-
"""生成《环带斗牌记牌器》多端图标（PC icon.ico/icon.png 与 Android 各密度 mipmap）。

风格贴合应用与游戏视觉：工业暗色圆角底 (#15181D) + 双叠扑克牌（洋红王牌角标 + 荧光黄绿主牌面）
+ 简洁计数横条，保证在 32px 任务栏与 48dp 手机桌面上都清晰锐利。

用法：
    python tools/make_icon.py
"""
from __future__ import annotations

import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(ROOT, "assets")
RES_DIR = os.path.join(ROOT, "android", "app", "src", "main", "res")

SIZE = 1024

BG_DARK = (21, 24, 29, 255)         # #15181D
BG_INNER = (31, 36, 44, 255)        # #1F242C
ACCENT_YEL = (215, 232, 60, 255)    # #D7E83C
ACCENT_RED = (255, 79, 147, 255)    # #FF4F93
WHITE = (244, 246, 250, 255)
INK_DARK = (24, 27, 34, 255)
GRID_LINE = (50, 58, 70, 255)


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\consolab.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for p in candidates:
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _draw_diamond(draw: ImageDraw.ImageDraw, cx: float, cy: float, rx: float, ry: float, fill) -> None:
    pts = [(cx, cy - ry), (cx + rx, cy), (cx, cy + ry), (cx - rx, cy)]
    draw.polygon(pts, fill=fill)


def render_master() -> Image.Image:
    # 2x 超采样抗锯齿（2048 -> 1024）
    s = 2
    W = SIZE * s
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 1) 外圆角暗色工业底板 + 细描边
    pad = int(48 * s)
    rad = int(220 * s)
    d.rounded_rectangle([pad, pad, W - pad, W - pad], radius=rad, fill=BG_DARK, outline=GRID_LINE, width=int(18 * s))

    # 2) 内层微亮面板 + 工业斜角亮黄绿装饰角标
    in_pad = int(96 * s)
    d.rounded_rectangle([in_pad, in_pad, W - in_pad, W - in_pad], radius=int(172 * s), fill=BG_INNER)

    # 左上角与右下角工业点缀条
    d.rounded_rectangle([int(156 * s), int(146 * s), int(340 * s), int(172 * s)], radius=int(12 * s), fill=ACCENT_YEL)
    d.ellipse([int(364 * s), int(144 * s), int(394 * s), int(174 * s)], fill=ACCENT_RED)

    # 3) 后层牌（微左倾、洋红点缀）
    back_w, back_h = int(410 * s), int(540 * s)
    back = Image.new("RGBA", (back_w, back_h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(back)
    bd.rounded_rectangle([0, 0, back_w - 1, back_h - 1], radius=int(48 * s), fill=ACCENT_RED, outline=BG_DARK, width=int(14 * s))
    # 内白边装饰
    bd.rounded_rectangle(
        [int(28 * s), int(28 * s), back_w - int(28 * s), back_h - int(28 * s)],
        radius=int(28 * s),
        outline=(255, 255, 255, 190),
        width=int(8 * s),
    )
    back_rot = back.rotate(14, resample=Image.BICUBIC, expand=True)
    img.alpha_composite(back_rot, (int(195 * s), int(185 * s)))

    # 4) 前层主牌（微右倾、洁白牌面 + 荧光黄绿底边 + 大黑 "A" 与菱形）
    front_w, front_h = int(430 * s), int(565 * s)
    front = Image.new("RGBA", (front_w, front_h), (0, 0, 0, 0))
    fd = ImageDraw.Draw(front)
    # 投影
    fd.rounded_rectangle([0, 0, front_w - 1, front_h - 1], radius=int(50 * s), fill=WHITE, outline=BG_DARK, width=int(16 * s))
    # 底部记牌进度荧光黄绿装饰条
    fd.rounded_rectangle(
        [int(44 * s), front_h - int(88 * s), front_w - int(44 * s), front_h - int(42 * s)],
        radius=int(18 * s),
        fill=ACCENT_YEL,
    )
    # 左上角清晰 "A" + 洋红菱形
    font_a = _load_bold_font(int(215 * s))
    fd.text((int(56 * s), int(34 * s)), "A", font=font_a, fill=INK_DARK)
    _draw_diamond(fd, front_w * 0.62, front_h * 0.49, 64 * s, 82 * s, ACCENT_RED)
    # 左下角小菱形平衡构图
    _draw_diamond(fd, int(92 * s), int(315 * s), 26 * s, 34 * s, INK_DARK)
    # 右上角荧光计数小方点（代表 4 张计数格）
    for idx in range(3):
        bx = front_w - int((76 + idx * 46) * s)
        col = ACCENT_YEL if idx == 0 else (INK_DARK if idx == 1 else ACCENT_RED)
        fd.rounded_rectangle([bx, int(62 * s), bx + int(32 * s), int(94 * s)], radius=int(7 * s), fill=col)

    front_rot = front.rotate(-7, resample=Image.BICUBIC, expand=True)
    img.alpha_composite(front_rot, (int(330 * s), int(195 * s)))

    # 5) 底部紧凑记牌格徽条（3 个高对比数字格：代表「记牌器」）
    bar_y1, bar_y2 = int(762 * s), int(874 * s)
    bar_x1, bar_x2 = int(172 * s), int(852 * s)
    d.rounded_rectangle([bar_x1, bar_y1, bar_x2, bar_y2], radius=int(32 * s), fill=BG_DARK, outline=ACCENT_YEL, width=int(10 * s))
    slot_colors = [ACCENT_RED, ACCENT_YEL, WHITE]
    slot_labels = ["1", "4", "2"]
    slot_w = (bar_x2 - bar_x1 - int(64 * s)) // 3
    font_n = _load_bold_font(int(70 * s))
    for i in range(3):
        sx1 = bar_x1 + int(20 * s) + i * (slot_w + int(12 * s))
        sx2 = sx1 + slot_w
        sy1 = bar_y1 + int(14 * s)
        sy2 = bar_y2 - int(14 * s)
        d.rounded_rectangle([sx1, sy1, sx2, sy2], radius=int(18 * s), fill=BG_INNER)
        tw_box = d.textbbox((0, 0), slot_labels[i], font=font_n)
        tw = tw_box[2] - tw_box[0]
        th = tw_box[3] - tw_box[1]
        tx = (sx1 + sx2 - tw) / 2
        ty = (sy1 + sy2 - th) / 2 - tw_box[1]
        d.text((tx, ty), slot_labels[i], font=font_n, fill=slot_colors[i])

    return img.resize((SIZE, SIZE), resample=Image.LANCZOS)


def main() -> None:
    os.makedirs(ASSETS_DIR, exist_ok=True)
    master = render_master()

    png_path = os.path.join(ASSETS_DIR, "icon.png")
    master.save(png_path, "PNG")
    print("Saved:", png_path)

    ico_path = os.path.join(ASSETS_DIR, "icon.ico")
    master.save(
        ico_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print("Saved:", ico_path)

    mipmaps = {
        "mipmap-mdpi": 48,
        "mipmap-hdpi": 72,
        "mipmap-xhdpi": 96,
        "mipmap-xxhdpi": 144,
        "mipmap-xxxhdpi": 192,
    }
    for folder, px in mipmaps.items():
        out_dir = os.path.join(RES_DIR, folder)
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, "ic_launcher.png")
        master.resize((px, px), resample=Image.LANCZOS).save(out, "PNG")
        print(f"Saved: {out} ({px}x{px})")


if __name__ == "__main__":
    main()
