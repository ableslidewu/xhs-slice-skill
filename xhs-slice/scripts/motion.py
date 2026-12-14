"""Frame selection and synchronized playback on a 30 fps timeline."""
import math
import subprocess
import cv2
import numpy as np
from scan import LOCAL

cv2.setNumThreads(1)
FPS, LENGTH = 30, 270
FF = "ffmpeg -hide_banner -nostdin -loglevel error -threads 3 -filter_threads 2".split()
ENCODE = "-an -c:v libx264 -pix_fmt yuv420p -threads 3 -preset veryfast -crf 12".split()


def decode(src, filters):
    return subprocess.check_output(
        FF + ["-i", str(src), "-an", "-vf", filters, "-f", "rawvideo", "-"]
    )


def layout(n):
    # Seven rows are exactly 270 px tall with 5 px separators.
    h = (1920 - (n - 1) * 5) // n // 2 * 2
    return h, [(1920 - n * h - 5 * (n - 1)) // 2 + j * (h + 5) for j in range(n)]


def normalize(src, dest, start, end, crop):
    vf = ["crop=" + ":".join(map(str, crop))] if crop else []
    vf += ["fps=30", "scale=2160:-2:flags=lanczos", "setsar=1", "format=yuv420p"]
    subprocess.run(
        FF
        + [
            *LOCAL,
            "-ss",
            str(start),
            "-i",
            str(src),
            "-map",
            "0:V:0",
            "-t",
            str(end - start),
            "-vf",
            ",".join(vf),
            *ENCODE,
            str(dest),
        ],
        check=True,
    )


def changed(a, b, threshold=8):
    return int(np.count_nonzero(cv2.absdiff(a, b) >= threshold))


def analyze(proxy, clip):
    pixels = np.frombuffer(
        decode(proxy, "scale=576:104:flags=area,format=gray"), np.uint8
    ).reshape(-1, 104, 576)
    n = len(pixels)
    if n < 4:
        raise ValueError("片段太短，至少需要四个不同画面")
    flat = pixels.reshape(n, -1)
    dif = cv2.absdiff(flat[1:], flat[:-1])
    count = np.count_nonzero(dif >= 8, axis=1)
    motion = np.maximum(dif.astype("float32") - 3, 0).mean(axis=1)
    light = flat.clip(0, 100).mean(axis=1)
    edge = np.mean(np.abs(np.diff(pixels.astype("float32"), axis=2)), axis=(1, 2))

    def norm(x, p=90):
        return np.clip(x / max(1e-6, np.percentile(x, p)), 0, 1)

    quality = 0.4 * norm(light) + 0.6 * norm(edge)
    clear = (quality > 0.095) & (light > 0.04) & (flat.std(axis=1) > 1.15)
    active = (
        (count >= np.clip(np.percentile(count, 95) * 0.008, 12, 54))
        & clear[:-1]
        & clear[1:]
    )
    transitions = np.flatnonzero(active)
    if len(transitions) < 3:
        raise ValueError("可用运动不足，请换用有效镜头或调整入出点")
    path = np.unique(np.r_[transitions, transitions + 1])
    # Long holds may have two identical boundary frames. Never let these dominate a cycle.
    kept = [int(path[0])]
    for p in path[1:]:
        if changed(pixels[kept[-1]], pixels[p]) >= 12:
            kept.append(int(p))
    if len(kept) < 4:
        raise ValueError("不同画面不足四帧")
    path = np.array(kept)
    weight = active * (norm(motion, 95) ** 0.44 + 0.12)
    s = np.r_[0, np.cumsum(weight)]
    s /= s[-1]

    def valid(i, others):
        return (
            0 <= i < n
            and clear[i]
            and all(changed(pixels[i], pixels[j]) >= 10 for j in others)
        )

    # Use accumulated visual change, with a preference for legibility and the settled frame.
    def select(total):
        if total > len(path):
            return []
        out = []
        for j, t in enumerate(np.linspace(0.04, 1, total)):
            allowed = path[
                (path > (out[-1] if out else -1)) & (path <= path[-(total - j)])
            ]
            cost = 4.2 * np.abs(s[allowed] - t) + 0.4 * (1 - quality[allowed])
            idx = next(
                (int(i) for i in allowed[np.argsort(cost)] if valid(i, out)), None
            )
            if idx is None:
                return []
            out.append(idx)
        return out

    picks = clip.get("picks")
    if picks is not None:
        if not (
            isinstance(picks, list)
            and 4 <= len(picks) <= 6
            and all(type(v) == int for v in picks)
            and sorted(set(picks)) == picks
            and all(valid(v, picks[:i]) for i, v in enumerate(picks))
        ):
            raise ValueError("picks 需为 4–6 个递增的 30 fps 片段帧号，避开空白与重复帧")
    else:
        for total in range(clip.get("frames", 6), 3, -1):
            picks = select(total)
            if picks:
                break
        if not picks:
            raise ValueError("分镜去重后不足四帧，请另选片段")
    return path, quality, picks


def storyboard(src, dst, picks):
    n = len(picks)
    gap = 6 if n == 6 else (5 if n == 5 else 8)
    h = (2880 - gap * (n - 1)) // n
    expr = "+".join(f"eq(n,{i})" for i in picks)
    vf = (
        f"select='{expr}',scale=2160:{h}:force_original_aspect_ratio=decrease:"
        "flags=lanczos:out_color_matrix=bt601:out_range=full,format=yuvj444p,"
        f"pad=2160:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,"
        f"tile=1x{n}:nb_frames={n}:padding={gap}:color=0x252328"
    )
    subprocess.run(
        FF + ["-i", str(src), "-vf", vf, "-frames:v", "1", "-q:v", "1", str(dst)],
        check=True,
    )
    img = cv2.imdecode(np.fromfile(dst, np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None or img.shape != (2880, 2160):
        raise ValueError("分镜尺寸错误")
    frames = [
        cv2.resize(
            img[i * (h + gap) : i * (h + gap) + h],
            (576, 128),
            interpolation=cv2.INTER_AREA,
        )
        for i in range(n)
    ]
    for i, f in enumerate(frames):
        if f.std() < 0.7 or any(changed(f, b) < 6 for b in frames[:i]):
            raise ValueError("分镜导出存在空白或近似帧，请调整 picks 或 frames")


def animate(src, dst, analysis, clip):
    path, quality, picks = analysis
    count = len(path)
    # Decode only the thin strip, even for the last group with fewer than seven rows.
    filt = "scale=1440:270:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,pad=1440:270:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p"
    scratch = dst.with_suffix(".yuv")
    with scratch.open("wb") as f:
        subprocess.run(
            FF + ["-i", str(src), "-an", "-vf", filt, "-f", "rawvideo", "-"],
            stdout=f,
            check=True,
        )
    x = np.memmap(scratch, dtype=np.uint8, mode="r", shape=(len(quality), 405, 1440))
    mode = clip.get("mode", "auto")
    forward = mode == "forward" or (mode == "auto" and count >= 184)
    # At least one new source frame every few output frames for short reveals.
    reps = max(1, min(27, round((230 if forward else 112) / count)))
    fade = min(10, count // 8) if forward else 0

    def sample(t):
        lo = int(t)
        a, b = path[lo], path[min(lo + 1, count - 1)]
        w = t - lo
        if w < 0.02 or b == a:
            return x[a]
        if w > 0.98:
            return x[b]
        if b - a > 2 or clip.get("sharp", False):
            return x[a if w < 0.5 else b]
        return cv2.addWeighted(x[a], 1 - w, x[b], w, 0)

    def position(i):
        u = (i * reps % LENGTH) / LENGTH
        return u * (count - fade) if forward else (1 - abs(2 * u - 1)) * (count - 1)

    def frame(i):
        pos = position(i)
        if forward and pos < fade:
            w = pos / fade
            w = w * w * (3 - 2 * w)
            return cv2.addWeighted(sample(count - fade + pos), 1 - w, sample(pos), w, 0)
        return sample(pos)

    def small(i):
        return cv2.resize(frame(i)[:270], (576, 108), interpolation=cv2.INTER_AREA)

    goal = clip.get("hero", picks[-2])
    if not (0 <= goal < len(quality)):
        raise ValueError("hero 帧号超出选段")
    scores = []
    for i in range(math.ceil(LENGTH / reps)):
        pos = position(i)
        if forward and pos < fade:
            continue
        j = path[min(count - 1, round(pos))]
        a = small(i)
        initial = changed(a, small(i + 1))
        if initial < 16:
            continue
        activity = changed(a, small(i + 4))
        score = quality[j] + 0.08 * math.log1p(initial) + 0.05 * math.log1p(activity)
        score -= abs(j - goal) / len(quality) * (3 if "hero" in clip else 0.54)
        scores.append((score, i))
    if not scores:
        raise ValueError("无法让前两帧同步变化，请调整选段")
    offset = max(scores)[1]
    cmd = FF + [
        "-f",
        "rawvideo",
        "-pix_fmt",
        "yuv420p",
        "-s",
        "1440x270",
        "-r",
        "30",
        "-i",
        "-",
        *ENCODE,
        str(dst),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        with proc.stdin:
            for i in range(LENGTH):
                proc.stdin.write(frame((i + offset) % LENGTH))
        if proc.wait():
            raise RuntimeError("横条编码失败")
    del x
    scratch.unlink()
    return int(path[min(count - 1, round(position(offset)))])


def stack(rows, dst):
    h, ys = layout(len(rows))
    ins = sum([["-threads", "2", "-i", str(f)] for f in rows], [])
    if len(rows) == 1:
        filters = "[0:v]pad=1440:1920:0:824:black[out]"
    else:
        layers = "".join(f"[{i}:v]" for i in range(len(rows)))
        coords = "|".join(f"0_{y+(h-270)//2}" for y in ys)
        filters = f"{layers}xstack=inputs={len(rows)}:layout={coords}:fill=black,pad=1440:1920:0:0:black"
        filters += (
            "".join(
                f",drawbox=x=0:y={y+h}:w=1440:h=5:color=0x211e22:t=fill"
                for y in ys[:-1]
            )
            + "[out]"
        )
    subprocess.run(
        FF
        + ins
        + [
            "-filter_complex_threads",
            "2",
            "-filter_complex",
            filters,
            "-map",
            "[out]",
            "-frames:v",
            str(LENGTH),
            *ENCODE,
            "-movflags",
            "+faststart",
            str(dst),
        ],
        check=True,
    )


def verify(src, n):
    # Per-row measurements are made on the decoded MP4, after the final compression.
    a = np.frombuffer(
        decode(src, "scale=576:768:flags=area,format=gray"), np.uint8
    ).reshape(-1, 768, 576)
    if len(a) != LENGTH:
        raise ValueError("主视频应有 270 帧")
    h, ys = layout(n)
    result = []
    for i, y in enumerate(ys):
        top = round((y + (h - 270) // 2) * 0.4)
        strip = a[:, top + 2 : top + 106, 2:-2]
        onset = changed(strip[0], strip[1])
        pivot = 0
        longest = 0
        for j in range(1, LENGTH):
            if (
                changed(strip[j], strip[pivot]) >= 12
                or changed(strip[j], strip[j - 1]) >= 12
            ):
                longest = max(longest, j - pivot)
                pivot = j
        longest = max(longest, LENGTH - pivot)
        if onset < 12 or longest >= 12:
            raise ValueError(
                f"第 {i+1} 条未通过同步检查，首两帧变化 {onset} 像素，最长停顿 {longest/FPS:.2f} 秒。缩短停顿或改变 mode 后重试。"
            )
        result.append((onset, longest / FPS))
    return result
