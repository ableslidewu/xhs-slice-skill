#!/usr/bin/env python3
"""Discover local animation assets and make a review-only draft. Python 3.10+."""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import stat
import subprocess
import zipfile
import zlib
from collections import Counter
from fractions import Fraction
from pathlib import Path, PurePosixPath, PureWindowsPath

MEDIA = set(
    ".mov .mp4 .m4v .avi .mkv .webm .mpg .mpeg .vob .ts .m2ts .mts .mxf "
    ".ogv .3gp .3g2 .wmv .asf .flv .f4v .rm .rmvb .dv .gif".split()
)
DECKS = (".key", ".key.larkcache", ".pptx")
# Do not treat playlists or other files disguised as video as instructions.
LOCAL = [
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,asf,avi,flv,dv,mpeg,mpegts,"
    "mpegvideo,mxf,ogg,rm,gif",
]
REF = re.compile(r"参考|参照|对标|(?<![a-z])ref(?:erences?)?(?![a-z])", re.I)
RECORD = re.compile(
    r"录屏|屏录|屏幕录[制像]|屏幕记录|录播|实拍|现场录像|" r"screen[ _-]?(?:record|capture)|screencast", re.I
)
MAX_FILE = 8 * 1024**3
MAX_TOTAL = 32 * 1024**3
READ_ERRORS = (
    OSError,
    ValueError,
    RuntimeError,
    EOFError,
    zipfile.BadZipFile,
    zlib.error,
)


def probe(file):
    args = [
        "ffprobe",
        "-v",
        "error",
        *LOCAL,
        "-select_streams",
        "V:0",
        "-show_entries",
        "format=duration:stream=codec_name,width,height,"
        "duration,sample_aspect_ratio,avg_frame_rate:stream_tags=rotate:"
        "stream_side_data=rotation",
        "-of",
        "json",
        str(file),
    ]
    result = subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=45, check=True
    )
    data = json.loads(result.stdout)
    streams = data.get("streams", [])
    if not streams:
        raise ValueError("no video")
    video = streams[0]
    w, h = int(video["width"]), int(video["height"])
    if w <= 0 or h <= 0:
        raise ValueError("invalid dimensions")
    rotation = next(
        (x["rotation"] for x in video.get("side_data_list", []) if "rotation" in x),
        video.get("tags", {}).get("rotate", 0),
    )
    rotation = int(float(rotation)) % 360
    try:
        sar = float(Fraction(video.get("sample_aspect_ratio", "1:1").replace(":", "/")))
    except (ValueError, ZeroDivisionError):
        sar = 1
    ratio = (w / h) * (sar if sar > 0 else 1)
    if rotation in (90, 270):
        ratio = 1 / ratio
        w, h = h, w
    duration = None
    for info in (video, data.get("format", {})):
        try:
            seconds = float(info.get("duration", ""))
        except (TypeError, ValueError):
            continue
        if math.isfinite(seconds) and seconds > 0:
            duration = seconds
            break
    return dict(
        width=w,
        height=h,
        rotation=rotation,
        display_ratio=round(ratio, 6),
        duration=duration,
        codec=video.get("codec_name"),
        fps=video.get("avg_frame_rate"),
    )


def preview(file, duration, target):
    """Use input seeks, not a full decode. Fall back to one still for hard-to-seek files."""
    times = [round(duration * t, 6) for t in (0.1, 0.5, 0.9)] if duration else []
    for samples in [times, [0]] if times else [[0]]:
        args = ["ffmpeg", "-v", "error", "-nostdin"]
        filters = []
        for i, seconds in enumerate(samples):
            args += [*LOCAL, "-threads", "1", "-ss", f"{seconds:.6f}", "-i", str(file)]
            filters.append(
                f"[{i}:V:0]trim=end_frame=1,setpts=PTS-STARTPTS,"
                "scale=w='max(1,min(440,round(200*dar)))':"
                "h='max(1,min(200,round(440/dar)))',setsar=1,"
                f"pad=440:200:(ow-iw)/2:(oh-ih)/2:color=0x292929[v{i}]"
            )
        if len(samples) > 1:
            filters.append("[v0][v1][v2]hstack=inputs=3:shortest=1[out]")
        args += [
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[out]" if len(samples) > 1 else "[v0]",
            "-frames:v",
            "1",
            "-c:v",
            "mjpeg",
            "-q:v",
            "3",
            "-f",
            "image2pipe",
            "pipe:1",
        ]
        try:
            result = subprocess.run(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=40,
                check=True,
            )
        except subprocess.SubprocessError:
            continue
        if result.stdout.startswith(b"\xff\xd8"):
            with target.open("xb") as f:
                f.write(result.stdout)
            return samples
    return []


def classify(item, name):
    flags = []
    if REF.search(name):
        flags.append("reference")
    if RECORD.search(name):
        flags.append("recording")
    if item["file"].lower().endswith(".gif") or item.get("codec") == "gif":
        flags.append("gif")
    excluded = bool(flags)
    if not item["width"]:
        return "error", flags + ["probe_failed"]
    if item["display_ratio"] < 1:
        flags.append("portrait")
    elif item["display_ratio"] < 3:
        flags.append("not_ultrawide")
    if item["rotation"] % 90:
        flags.append("unusual_rotation")
    if item["duration"] is None:
        flags.append("unknown_duration")
    elif item["duration"] > 60:
        flags.append("long")
    if excluded:
        return "excluded", flags
    return ("review" if flags else "candidate"), flags


def safe_member(info):
    path = PurePosixPath(info.filename)
    kind = stat.S_IFMT(info.external_attr >> 16)
    return (
        not path.is_absolute()
        and not PureWindowsPath(info.filename).drive
        and ".." not in path.parts
        and "\\" not in info.filename
        and info.filename == info.orig_filename
        and kind in (0, stat.S_IFREG)
        and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
        and not info.flag_bits & 1
        and info.file_size <= 500 * max(1, info.compress_size)
    )


def copy_media(stream, target, size):
    # The destination is always a locally generated ID, never an archive path.
    with target.open("xb") as dst:
        try:
            remaining = size
            while remaining:
                chunk = stream.read(min(remaining, 1024**2))
                if not chunk:
                    raise ValueError("short read")
                dst.write(chunk)
                remaining -= len(chunk)
            if stream.read(1):
                raise ValueError("size mismatch")
        except BaseException:
            dst.close()
            target.unlink(missing_ok=True)
            raise


def scan(root, out, previews):
    items, issues, seen = [], [], set()
    total = 0
    base = (
        root if root.is_dir() and not root.name.lower().endswith(DECKS) else root.parent
    )

    def relative(path):
        return Path(os.path.relpath(path, out)).as_posix()

    def issue(source, reason, member=None):
        issues.append(dict(source=relative(source), member=member, reason=reason))

    def add(source, member=None, archive=None, info=None):
        nonlocal total
        key = source.relative_to(base).as_posix() + "\0" + (member or "")
        uid = hashlib.sha256(os.fsencode(key)).hexdigest()[:20]
        if uid in seen:
            issue(source, "duplicate_entry", member)
            return
        seen.add(uid)
        file = source
        if member:
            target = out / "media" / (uid + Path(member).suffix.lower())
            size = info.file_size if info else (source / member).stat().st_size
            if not (0 < size <= MAX_FILE) or total + size > MAX_TOTAL:
                issue(source, "size_limit", member)
                return
            if size + 256 * 1024**2 > shutil.disk_usage(out).free:
                issue(source, "disk_space", member)
                return
            total += size
            with (
                archive.open(info) if archive else (source / member).open("rb")
            ) as stream:
                copy_media(stream, target, size)
            file = target
        item = dict(
            id=uid,
            file=relative(file),
            source=relative(source),
            member=member,
            title=Path(member or source.name).stem,
            width=None,
            height=None,
            duration=None,
            preview=None,
            reviewed=False,
        )
        try:
            item.update(probe(file))
        except (
            subprocess.SubprocessError,
            OSError,
            ValueError,
            KeyError,
            OverflowError,
        ):
            issue(source, "probe_failed", member)
        name = (root.name + "/" if root == base else "") + key.replace("\0", "/")
        item["status"], item["flags"] = classify(item, name)
        items.append(item)
        if previews and item["width"]:
            target = out / "previews" / (uid + ".jpg")
            samples = preview(file, item["duration"], target)
            if samples:
                item.update(preview=relative(target), preview_seconds=samples)
            else:
                issue(source, "preview_failed", member)

    def deck(source):
        with zipfile.ZipFile(source) as archive:
            if len(archive.infolist()) > 100_000:
                issue(source, "too_many_entries")
                return
            for info in sorted(archive.infolist(), key=lambda e: e.filename):
                member = info.filename
                if info.is_dir() or Path(member).suffix.lower() not in MEDIA:
                    continue
                if not safe_member(info):
                    issue(source, "unsafe_or_unsupported_entry", member)
                    continue
                if source.suffix.lower() == ".pptx" and not member.lower().startswith(
                    "ppt/media/"
                ):
                    continue
                try:
                    add(source, member, archive, info)
                except READ_ERRORS:
                    issue(source, "extract_failed", member)

    def visit(path, package=None):
        if path == out or path.is_symlink():
            return
        try:
            if path.is_dir():
                if path.name.lower().endswith(DECKS):
                    package = path
                for child in sorted(path.iterdir()):
                    if child.name != "__MACOSX" and not child.name.startswith("._"):
                        visit(child, package)
            elif path.is_file():
                if path.name.lower().endswith(DECKS):
                    deck(path)
                elif path.suffix.lower() in MEDIA:
                    if package:
                        add(package, path.relative_to(package).as_posix())
                    else:
                        add(path)
        except READ_ERRORS:
            issue(path, "read_failed")

    visit(root)
    clips = [
        dict(
            file=i["file"],
            title=i["title"],
            id=i["id"],
            start=0,
            end=i["duration"],
            reviewed=False,
        )
        for i in items
        if i["status"] == "candidate"
    ]
    groups = [
        dict(name=f"待复核 {n // 7 + 1:02}", clips=clips[n : n + 7])
        for n in range(0, len(clips), 7)
    ]
    summary = dict(
        total=len(items), issues=len(issues), **Counter(i["status"] for i in items)
    )
    catalog = dict(input=relative(root), summary=summary, items=items, issues=issues)
    plan = dict(title="大屏动态与分镜", groups=groups)
    for name, data in (("catalog.json", catalog), ("plan.json", plan)):
        with (out / name).open("x", encoding="utf-8", errors="backslashreplace") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
    print(json.dumps(summary, ensure_ascii=False))
    print("请逐条核对画面、标题和入出点。仅在 plan.json 中将已确认的片段设为 reviewed=true。")


def main():
    parser = argparse.ArgumentParser(description="扫描本地视频及演示文稿，生成清单与待复核草案。")
    parser.add_argument("input", type=Path, metavar="INPUT")
    parser.add_argument("output", type=Path, metavar="OUTPUT")
    parser.add_argument("--previews", action="store_true", help="为可读视频生成抽帧拼图")
    args = parser.parse_args()
    for command in ["ffprobe", "ffmpeg"] if args.previews else ["ffprobe"]:
        if not shutil.which(command):
            parser.error(f"未找到 {command}，请先安装 FFmpeg。")
    src, dst = args.input.expanduser(), args.output.expanduser()
    if src.is_symlink() or not (src.is_file() or src.is_dir()):
        parser.error("输入必须是普通文件或目录，不能为软链接。")
    if (
        src.is_file()
        and src.suffix.lower() not in MEDIA
        and not src.name.lower().endswith(DECKS)
    ):
        parser.error("不支持此文件类型。")
    if dst.is_symlink() or dst.exists() and (not dst.is_dir() or any(dst.iterdir())):
        parser.error("输出位置必须是新目录或空目录，不能为软链接。")
    src, dst = src.resolve(), dst.resolve()
    if src == dst or src.is_relative_to(dst):
        parser.error("请单独指定输出目录。")
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "media").mkdir()
    if args.previews:
        (dst / "previews").mkdir()
    scan(src, dst, args.previews)


if __name__ == "__main__":
    main()
