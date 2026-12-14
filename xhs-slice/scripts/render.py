#!/usr/bin/env python3
"""Render a reviewed local edit plan. Inputs remain untouched."""
import argparse
import csv
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_STORED

import cv2
import numpy as np

import motion
from scan import probe, MEDIA


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safe_name(text):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", text).strip(" .")
    return s[:46].rstrip(" .") or "分镜"


def plain(text):
    s = str(text)
    return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s


def label(i):
    return (label(i // 26 - 1) if i >= 26 else "") + chr(65 + i % 26)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_plan(path):
    plan = read_json(path)
    groups = plan["groups"]
    require(isinstance(groups, list) and groups, "没有选定任何上屏画面")
    require(isinstance(plan.get("title"), str) and plan["title"].strip(), "请填写项目标题")
    seen = set()
    for number, group in enumerate(groups):
        g = label(number)
        require(
            isinstance(group.get("name"), str) and group["name"].strip(), f"{g} 组缺少名称"
        )
        require(
            isinstance(group["clips"], list) and 1 <= len(group["clips"]) <= 7,
            f"{g} 组应有 1–7 条",
        )
        if group.get("master"):
            src = (path.parent / group["master"]).resolve(strict=True)
            require(src.is_file() and src.suffix.lower() == ".mp4", "保留的主视频需要为 MP4")
            info = probe(src)
            require(
                info["width"] == 1440
                and info["height"] == 1920
                and info["codec"] == "h264"
                and Fraction(info["fps"]) == 30
                and abs((info["duration"] or 0) - 9) < 0.02,
                "已有主片需为 1440×1920、30 fps、9 秒 H.264",
            )
            group["master"] = src
        for i, c in enumerate(group["clips"], 1):
            key = f"{g}{i:02}"
            require(c.get("reviewed") is True, f"{key} 需先查看画面并确认 reviewed")
            require(
                isinstance(c.get("title"), str)
                and c["title"].strip()
                and isinstance(c.get("who", ""), str),
                f"{key} 请检查标题和嘉宾字段",
            )
            src = (path.parent / c["file"]).resolve(strict=True)
            require(src.is_file() and src.suffix.lower() in MEDIA, f"{key} 需要本地视频")
            info = probe(src)
            require(
                info["codec"] != "gif" and src.suffix.lower() != ".gif",
                f"{key} 排除独立 GIF 素材",
            )
            crop = c.get("crop")
            if crop is not None:
                require(
                    isinstance(crop, list)
                    and len(crop) == 4
                    and all(type(v) == int and v >= 0 for v in crop),
                    f"{key} crop 应为 [宽,高,x,y]",
                )
                w, h, x, y = crop
                require(
                    h > 0
                    and w / h >= 3
                    and x + w <= info["width"]
                    and y + h <= info["height"],
                    f"{key} 裁切区域应为画面内的完整超宽屏",
                )
            else:
                require(info["display_ratio"] >= 3, f"{key} 非超宽屏，请确认来源或填写真实大屏区域 crop")
            start = float(c.get("start", 0))
            end = float(c.get("end", info["duration"]))
            require(
                math.isfinite(start)
                and math.isfinite(end)
                and start >= 0
                and 0 < end - start <= 60.000001,
                f"{key} 每段应在 0 到 60 秒之间",
            )
            require(
                not info["duration"] or end <= info["duration"] + 0.05, f"{key} 出点超过源视频"
            )
            pair = (src, round(start * 30), round(end * 30), tuple(crop or []))
            require(pair not in seen or c.get("reuse") is True, f"{key} 与已选片段重复")
            seen.add(pair)
            require(
                c.get("mode", "auto") in ("forward", "swing", "auto"), f"{key} mode 无效"
            )
            require(
                type(c.get("frames", 6)) == int and 4 <= c.get("frames", 6) <= 6,
                f"{key} frames 应为 4–6",
            )
            require(
                type(c.get("hero", 0)) == int and type(c.get("sharp", False)) == bool,
                f"{key} 请检查 hero、sharp",
            )
            require(
                isinstance(c.get("covers", []), list)
                and all(isinstance(v, str) for v in c.get("covers", [])),
                f"{key} covers 需为 ID 数组",
            )
            c.update(src=src, start=start, end=end, key=key)
    return plan


def overview(out, groups):
    cols = min(5, len(groups))
    rows = math.ceil(len(groups) / cols)
    w, h = 360, 480
    board = np.full(
        (rows * (h + 62) + 16, cols * (w + 18) + 18, 3), 246, dtype=np.uint8
    )
    for i, g in enumerate(groups):
        raw = subprocess.check_output(
            motion.FF
            + [
                "-i",
                str(out / g["mp4"]),
                "-frames:v",
                "1",
                "-vf",
                f"scale={w}:{h}:flags=lanczos,format=bgr24",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        x = 18 + (i % cols) * (w + 18)
        y = 16 + (i // cols) * (h + 62)
        board[y : y + h, x : x + w] = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
        cv2.putText(
            board,
            g["g"],
            (x, y + h + 36),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.78,
            (61, 30, 203),
            2,
            cv2.LINE_AA,
        )
        cv2.putText(
            board,
            f"01  /  {len(g['rows'])+1:02}",
            (x + w - 90, y + h + 34),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (82, 78, 76),
            1,
            cv2.LINE_AA,
        )
    cv2.imencode(".jpg", board, [cv2.IMWRITE_JPEG_QUALITY, 94])[1].tofile(
        out / "总览.jpg"
    )


def produce(group, g, out, work):
    folder = out / (g + "_" + safe_name(group["name"]))
    folder.mkdir()
    mp4 = folder / ("00_" + folder.name + ".mp4")
    rows = []
    for i, c in enumerate(group["clips"], 1):
        print(c["key"], c["title"], flush=True)
        proxy = work / (c["key"] + ".mp4")
        image = folder / (
            f"{i:02}_"
            + safe_name("_".join(v for v in [c.get("who"), c["title"]] if v))
            + ".jpg"
        )
        try:
            motion.normalize(c["src"], proxy, c["start"], c["end"], c.get("crop"))
            metrics = motion.analyze(proxy, c)
            picks = metrics[-1]
            motion.storyboard(proxy, image, picks)
            if not group.get("master"):
                row = work / (c["key"] + "_row.mp4")
                motion.animate(proxy, row, metrics, c)
                rows.append(row)
            c.update(picks=picks, image=image.relative_to(out).as_posix())
            proxy.unlink()
        except (ValueError, subprocess.CalledProcessError) as exc:
            raise ValueError(f"{c['key']} {c['title']} • {exc}") from exc
    if group.get("master"):
        shutil.copyfile(group["master"], mp4)
    else:
        motion.stack(rows, mp4)
    stats = motion.verify(mp4, len(group["clips"]))
    for c, (pixels, hold) in zip(group["clips"], stats):
        c.update(pixels=pixels, hold=hold)
    return dict(
        g=g,
        name=group["name"],
        mp4=mp4.relative_to(out).as_posix(),
        rows=[
            dict(
                title=c["title"],
                who=c.get("who", ""),
                file=c["image"],
                frames=len(c["picks"]),
            )
            for c in group["clips"]
        ],
    )


def write_files(plan, out, groups):
    overview(out, groups)
    payload = (
        json.dumps(dict(title=plan["title"], groups=groups), ensure_ascii=False)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    template = (
        Path(__file__).resolve().parents[1] / "assets" / "viewer.html"
    ).read_text(encoding="utf-8")
    require(template.count("__DATA__") == 1, "选片页模板异常")
    (out / "打开选片.html").write_text(
        template.replace("__DATA__", payload), encoding="utf-8"
    )
    with (out / "上屏动画与取帧清单.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "组别",
                "组名",
                "从上至下",
                "画面",
                "嘉宾",
                "源文件名",
                "入点秒",
                "出点秒",
                "片段帧号（30fps 从0开始）",
                "原片时间秒（约）",
                "对应清单编号",
                "首两帧变化像素",
                "最长停顿秒",
                "主视频",
                "分镜图",
            ]
        )
        for source, g in zip(plan["groups"], groups):
            for i, c in enumerate(source["clips"], 1):
                ids = [str(c.get("id", ""))] + c.get("covers", [])
                row = [
                    g["g"],
                    g["name"],
                    i,
                    c["title"],
                    c.get("who", ""),
                    c["src"].name,
                    c["start"],
                    c["end"],
                    " / ".join(map(str, c["picks"])),
                    " / ".join(f"{c['start']+p/30:.3f}" for p in c["picks"]),
                    " / ".join(dict.fromkeys(v for v in ids if v)),
                    c["pixels"],
                    round(c["hold"], 3),
                    g["mp4"],
                    c["image"],
                ]
                writer.writerow([plain(v) for v in row])


def run(plan_path, output, archive):
    package = output.with_name(output.name + ".zip")
    require(not output.exists() and not output.is_symlink(), "请指定新的输出目录，已有文件将保留")
    if archive:
        require(not package.exists() and not package.is_symlink(), "同名压缩包已存在，请换一个目录名")
    plan = check_plan(plan_path)
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent, prefix=".xhs-slice-") as staging:
        temp = Path(staging)
        out = temp / "album"
        out.mkdir()
        groups = []
        for i, group in enumerate(plan["groups"]):
            with TemporaryDirectory(dir=temp) as work:
                groups.append(produce(group, label(i), out, Path(work)))
        write_files(plan, out, groups)
        if archive:
            z = temp / "album.zip"
            with ZipFile(z, "x", compression=ZIP_STORED) as zp:
                for f in sorted(out.rglob("*")):
                    if f.is_file():
                        zp.write(f, (Path(output.name) / f.relative_to(out)).as_posix())
            with ZipFile(z) as zp:
                require(zp.testzip() is None, "压缩包校验失败")
        require(
            not output.exists() and (not archive or not package.exists()),
            "已有同名输出，请换新目录",
        )
        out.rename(output)
        if archive:
            z.rename(package)
    print(
        f"完成 {len(groups)} 组，{sum(len(g['rows']) for g in groups)} 张分镜。打开 {output/'打开选片.html'}"
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="从已复核的本地计划生成同步主视频、分镜和离线选片页。")
    ap.add_argument("plan", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--no-zip", action="store_true", help="跳过 ZIP 打包")
    args = ap.parse_args()
    try:
        require(
            shutil.which("ffmpeg") and shutil.which("ffprobe"),
            "请安装带 libx264 的 FFmpeg 和 ffprobe",
        )
        run(
            args.plan.expanduser().resolve(),
            args.output.expanduser().absolute(),
            not args.no_zip,
        )
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as err:
        ap.exit(1, f"未交付成片。{err}\n")
