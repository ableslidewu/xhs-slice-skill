#!/usr/bin/env python3
"""Make seven original, silent, ultrawide motion studies. Run demo.py OUTPUT."""
import argparse
import json
import shutil
import subprocess
from math import cos, pi, sin, tau
from pathlib import Path

import cv2
import numpy as np

W, H, FPS = 1440, 270, 30
X = np.linspace(-4, W + 4, 500)
PINK, GOLD, VIOLET = (255, 12, 90), (255, 115, 12), (126, 18, 229)
IVORY = (255, 226, 185)
STARS = np.random.default_rng(151).random((370, 3))


def mix(a, b, t):
    return tuple(round(x * (1 - t) + y * t) for x, y in zip(a, b))


def dim(color, t):
    return mix((0, 0, 0), color, min(1, max(t, 0)))


def line(img, x, y, color, width=1):
    points = np.rint(np.column_stack([x, y]) * 16).astype(np.int32)
    cv2.polylines(img, [points], False, color, width, cv2.LINE_AA, shift=4)


def dot(img, x, y, r, color):
    cv2.circle(
        img,
        (round(x * 16), round(y * 16)),
        round(r * 16),
        color,
        -1,
        cv2.LINE_AA,
        shift=4,
    )


def flare(img, x, y, color, s=1):
    for k in (1, 0.5, 0.2):
        tint = mix(color, IVORY, (1 - k) ** 2)
        line(img, [x - 76 * k * s, x + 76 * k * s], [y, y], tint)
        line(img, [x, x], [y - 18 * k * s, y + 18 * k * s], tint)
    dot(img, x, y, 6 * s, color)
    dot(img, x, y, 3.4 * s, IVORY)


def eclipse(img, p):
    # An illuminated limb and a family of glancing satellite paths.
    cx, cy = 665 + 90 * cos(p), 864 + 18 * sin(p)
    for i in reversed(range(20)):
        r = 790 + 0.32 * i * i
        v = 0.013 + 0.81 * np.exp(-i / 2.8)
        dot(img, cx, cy, r, dim(mix(GOLD, PINK, i / 19), v))
    dot(img, cx, cy, 787, (8, 2, 12))
    for i in range(16):
        dot(img, cx, cy, 786 - 5 * i, dim(PINK, 0.24 * np.exp(-i / 3)))
    for i in reversed(range(11)):
        t = i / 10
        u = X - 700 - 60 * sin(p)
        y = 235 - 135 * t + 0.14 * u - 0.00037 * u * u + 0.000034 * i * u * u
        color = mix(GOLD, PINK, t)
        line(img, X, y, dim(color, 0.33 + 0.58 * (i % 4 == 0)), 2 if i == 4 else 1)
        if i % 2 == 0:
            a = (p / tau + 0.4 + t * 0.73) % 1
            n = int(a * len(X))
            flare(img, X[n], y[n], color, 1 if i == 4 else 0.48)
    flare(
        img, cx + 145 * sin(p), cy - np.sqrt(790**2 - (145 * sin(p)) ** 2), GOLD, 1.8
    )


def currents(img, p):
    for i in range(61):
        t = i / 60
        a = X / 156 - p
        b = X / 327 + p + (t - 0.5) * 2.5
        y = (
            135
            + 77 * np.sin(a - 2.8 * t) * np.cos(b)
            + 39 * np.sin(2 * b)
            + 40 * (t - 0.5)
        )
        tint = mix(VIOLET, PINK, t * 2) if t < 0.5 else mix(PINK, GOLD, t * 2 - 1)
        bright = i % 15 == 0
        line(img, X, y, dim(tint, 0.92 if bright else 0.36), 2 if bright else 1)
        if i % 5 == 0:
            n = int((p / tau + t * 1.65) % 1 * len(X))
            dot(img, X[n], y[n], 2.2, IVORY)


def instrument(img, p):
    # Each dial has its own axis of rotation, angular speed and phase.
    for i in range(-3, 4):
        cx, cy = 720 + 214 * i, 135
        r = 117 if i == 0 else 82 + 12 * cos(p - i)
        color = mix(PINK, GOLD, 0.5 + 0.48 * sin(p - i * 0.8))
        for j in range(6):
            a = i + j + p * (1 + j % 2) * (-1) ** j
            radial = r * (1 - j * 0.142)
            sweep = 2.4 + 2.7 * (0.5 + 0.5 * cos(j + i))
            u = np.linspace(a, a + sweep, 160)
            line(
                img,
                cx + radial * np.cos(u),
                cy + radial * np.sin(u),
                dim(color, 0.95 if j in (1, 4) else 0.52),
                (1, 4, 1, 1, 6, 2)[j],
            )
            if j == 1:
                dot(img, cx + radial * cos(a), cy + radial * sin(a), 4, IVORY)
        for j in range(48):
            a = j * tau / 48 + p
            radial = np.array([r * 1.04, r * 1.04 + (7 if j % 4 == 0 else 2)])
            line(img, cx + radial * cos(a), cy + radial * sin(a), dim(color, 0.74))
        dot(img, cx, cy, 6 + 3 * sin(p + i), IVORY)


def facets(img, p):
    # Rotating triangular cross sections produce a twisting faceted beam.
    n = 46
    u = np.linspace(-0.04, 1.04, n)
    a = u * 12 - 2 * p + 0.55 * np.sin(u * 8 + p)
    y = 133 + 21 * np.sin(u * 10 - p)
    r = 88 + 24 * np.cos(u * 17 - 2 * p)
    faces = []
    for j in range(3):
        b = a + tau * j / 3
        c = b + tau / 3
        left = np.column_stack((u * W + r * 0.54 * np.cos(b), y + r * np.sin(b)))
        right = np.column_stack((u * W + r * 0.54 * np.cos(c), y + r * np.sin(c)))
        for i in range(n - 1):
            depth = cos(b[i] + pi / 3)
            pts = np.array([left[i], right[i], right[i + 1], left[i + 1]])
            color = mix(PINK, GOLD, 0.5 + 0.5 * sin(b[i] + p))
            faces.append((depth, pts, color))
    for z, pts, color in sorted(faces, key=lambda f: f[0]):
        bright = max(0, z)
        for j in (0, 2):
            tri = np.roll(pts, j, axis=0)[:3]
            shade = 0.022 + bright**4 * (0.23 if j else 0.6)
            cv2.fillConvexPoly(
                img,
                np.rint(tri * 16).astype(np.int32),
                dim(color, shade),
                cv2.LINE_AA,
                shift=4,
            )
        line(img, pts[:, 0], pts[:, 1], dim(color, 0.3 + 0.65 * bright))
        line(img, pts[2:, 0], pts[2:, 1], mix(color, IVORY, bright**12 * 0.7), 2)


def tunnel(img, p):
    cx, cy = 720 + 170 * sin(p), 135 + 16 * cos(p)
    for i in range(64):
        a = tau * i / 64
        dist = np.array([43, 1180])
        line(img, cx + dist * cos(a), cy + dist * 0.26 * sin(a), dim(PINK, 0.12))
    advance = p / tau * 6
    for i in range(26):
        t = (i + advance % 1) / 26
        fade = min(t * 5, 1, (1 - t) * 7)
        major = (i - int(advance)) % 3 == 0
        r = 35 * 26**t
        color = mix(PINK, GOLD, 0.5 + 0.5 * sin(t * 9 + p))
        tilt = 0.135 * sin(6 * t + p)
        u = np.linspace(0, tau, 210)
        x = r * np.cos(u)
        y = r * 0.235 * np.sin(u)
        line(
            img,
            cx + x * cos(tilt) - y * sin(tilt),
            cy + x * sin(tilt) + y * cos(tilt),
            dim(color, fade * (0.9 if major else 0.45)),
            2 if major else 1,
        )
        if major:
            a = p + t * 7
            for d in (-1, 1):
                dot(
                    img,
                    cx + d * r * (cos(a) * cos(tilt) - 0.235 * sin(a) * sin(tilt)),
                    cy + d * r * (cos(a) * sin(tilt) + 0.235 * sin(a) * cos(tilt)),
                    2,
                    dim(IVORY, fade),
                )
    flare(img, cx, cy, PINK, 1.2)


def dunes(img, p):
    for i in range(52):
        t = i / 51
        x = (X - 720) / (1.2 + 1.7 * t)
        y = (
            112
            + t * 164
            + 47 * np.cos(x / 99 - 5 * t - p)
            + 22 * np.sin(x / 52 + 11 * t - 2 * p)
            + 12 * np.cos(x / 21 - 7 * t + p)
        )
        color = mix(PINK, GOLD, t)
        pts = np.rint(np.column_stack((X, y)) * 16).astype(np.int32)
        poly = np.vstack([pts, [[W * 16, H * 16], [0, H * 16]]]).astype(np.int32)
        cv2.fillPoly(img, [poly], (4, 1, 7), shift=4)
        line(img, X, y, dim(color, 0.48 + 0.48 * (i % 7 == 0)), 2 if i % 7 == 0 else 1)


def pulse(img, p):
    # Five custom strokes on a 6 x 8 unit grid.
    shapes = (
        [(0, 8), (0, 0), (5, 0), (6, 1), (6, 3), (5, 4), (0, 4)],
        [(0, 0), (0, 7), (1, 8), (5, 8), (6, 7), (6, 0)],
        [(0, 0), (0, 8), (6, 8)],
        [
            (6, 0),
            (1, 0),
            (0, 1),
            (0, 3),
            (1, 4),
            (5, 4),
            (6, 5),
            (6, 7),
            (5, 8),
            (0, 8),
        ],
        [(6, 0), (0, 0), (0, 4), (5, 4), (0, 4), (0, 8), (6, 8)],
    )
    for i in range(1, 21):
        for sign in (-1, 1):
            x = 720 + sign * (411 + i * 15)
            a = 0.5 + 0.5 * cos(i * 0.41 + p * 2)
            h = 5 + 68 * a**3
            line(img, [x - 4, x + 4], [135 + h, 135 - h], mix(PINK, GOLD, a), 2)
    for j, shape in enumerate(shapes):
        u, v = np.array(shape).T
        a = p - j * 0.62
        x = 720 + (j - 2) * 161 + (u - 3) * 19 - (v - 4) * 3
        y = 135 + (v - 4) * (16 + 2 * sin(a)) + 15 * cos(a)
        color = mix(PINK, GOLD, 0.5 + 0.5 * cos(a))
        for i in range(5, 0, -1):
            line(
                img,
                x + 4 * i * sin(a),
                y + 7 * i * cos(a),
                dim(color, 0.72 - i * 0.09),
                3,
            )
        line(img, x, y, color, 9)
        line(img, x, y, mix(color, IVORY, 0.8), 3)


# Frame counts include holds. Both 02 and 06 have 0.4 s at either end.
STUDIES = [
    ("星体与轨道", eclipse, 120, 0),
    ("交织的光流", currents, 144, 12),
    ("旋转刻度", instrument, 108, 0),
    ("折面扭转", facets, 126, 0),
    ("穿越光环", tunnel, 96, 0),
    ("起伏的等高线", dunes, 132, 12),
    ("脉冲字形", pulse, 120, 0),
]


def frame(scene, p):
    img = np.full((H, W, 3), (3, 1, 6), dtype=np.uint8)
    for x, y, z in STARS:
        dot(
            img,
            (x * W + 17 * sin(p) * z) % W,
            y * H,
            0.35 + 0.7 * z,
            dim(IVORY, 0.48 * z),
        )
    scene(img, p)
    # Two scales of bloom keep the fine edges legible after downsampling.
    small = cv2.resize(img, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    glow = cv2.GaussianBlur(small, (0, 0), 1.35)
    haze = cv2.GaussianBlur(small, (0, 0), 6)
    glow = cv2.addWeighted(glow, 0.89, haze, 1.1, -6)
    return cv2.add(img, cv2.resize(glow, (W, H)))


def encode(path, scene, frames, hold):
    args = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{W}x{H}",
        "-r",
        str(FPS),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(path),
    ]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
        count = frames - hold * 2
        with proc.stdin as stream:
            for i in range(count):
                pixels = frame(scene, tau * i / count).tobytes()
                repeats = hold + 1 if i in (0, count - 1) else 1
                for _ in range(repeats):
                    stream.write(pixels)
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, args)


def main():
    parser = argparse.ArgumentParser(description="生成七条原创几何动效及对应的计划文件。")
    parser.add_argument("output", type=Path, metavar="OUTPUT")
    args = parser.parse_args()
    if not shutil.which("ffmpeg"):
        parser.error("请先安装带 libx264 编码器的 FFmpeg。")
    out = args.output.expanduser()
    if out.is_symlink() or out.exists() and (not out.is_dir() or any(out.iterdir())):
        parser.error("输出位置必须是新目录或空目录，不能为软链接。")
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(1)
    clips = []
    for i, (title, scene, frames, hold) in enumerate(STUDIES, 1):
        name = f"{i:02}.mp4"
        print(f"{name}  {title}", flush=True)
        encode(out / name, scene, frames, hold)
        clips.append(dict(file=name, title=title, reviewed=True))
    plan = dict(title="七条同步示例", groups=[dict(name="光线与轨迹", clips=clips)])
    with (out / "plan.json").open("x", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(out / "plan.json")


if __name__ == "__main__":
    main()
