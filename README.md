# 小红书切片SKILL

把大会、发布会的超宽屏动画整理成适合小红书的竖版作品集。每组第一项是七条画面同步播放的主视频，后面七张图按从上到下的顺序，逐条展示动画过程。

![原创示例，左侧为七条主视频的首帧，中间与右侧分别为第 1、4 条的六帧分镜](docs/preview.jpg)

左图是主视频的首帧，中图和右图分别是第 1、4 条动画的分镜。示例由仓库中的脚本生成。处理在本地完成，无需上传项目或登录小红书。

## 在 Codex 中安装

复制这一句到 Codex。

> 请用 skill-installer 从 https://github.com/ableslidewu/xhs-slice-skill/tree/main/xhs-slice 安装「小红书切片SKILL」，检查 Python、FFmpeg 和 Python 依赖，用自带的 demo.py 生成样例并跑通一次。

安装后重新启动 Codex。在新对话中附上本地项目目录或文件，发送下面的指令。

> 用 $xhs-slice 把这个项目的所有上屏动画切成小红书作品集。先做构图丰富的，保留已确认的组，把剩余动态也跑完。每组一条七屏同步视频，后面七张分镜，每张取六帧。排除单独的实拍、录屏和参考素材。

也可以从 [Releases](https://github.com/ableslidewu/xhs-slice-skill/releases/latest) 下载 `xhs-slice.zip`，将其中的 `xhs-slice` 文件夹放入 Codex 的技能目录，通常为 `~/.codex/skills/`。确认其中直接包含 `SKILL.md`。已存在同名技能时先检查版本和个人改动。

## 会得到什么

| 文件 | 内容 |
| --- | --- |
| 每组的 `00_*.mp4` | 1440 × 1920，30 fps，9 秒，H.264，默认无声 |
| 每组的 `01` 至 `07` JPG | 2160 × 2880，每张按时间顺序放 4–6 个真实关键帧 |
| `打开选片.html` | 本地离线浏览，点击任意横条查看分镜，支持键盘和触屏 |
| `总览.jpg` 和 CSV | 各组首帧、来源文件名、取帧时间和同步检查结果 |
| 同名 ZIP | 完整交付包，先解压再打开选片页 |

尾组按实际数量排版。若一条完整动画由多个局部视频叠成，优先使用最后的整屏导出。只有演示文稿时，建议同时提供已导出的上屏视频，便于找回 Keynote 或 PowerPoint 原生转场。

## 直接用命令行

需要 Python 3.10+、FFmpeg 和 ffprobe，FFmpeg 需带 libx264。Python 依赖为 NumPy 与 OpenCV。以下从仓库根目录运行。示例使用 macOS 或 Linux 的终端，Windows 可用 `py -3` 创建环境，并用 `.venv\Scripts\python.exe` 替代激活环境后的 `python`。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r xhs-slice/requirements.txt
ffmpeg -version
ffprobe -version
python xhs-slice/scripts/demo.py build/demo
python xhs-slice/scripts/render.py build/demo/plan.json build/sample
```

打开 `build/sample/打开选片.html` 即可查看。自带样例有两条特意保留了静止片头，用来检查同步效果。重新运行时指定新输出目录即可保留上次结果。

### 换成自己的项目

1. 扫描素材目录或单个文件。可读取常见视频、Keynote 包和 PPTX 内嵌媒体。

```bash
python xhs-slice/scripts/scan.py "/path/to/project" build/review --previews
```

2. 让 Codex 对照预览、长片和最终演示逐段选片，或自行编辑 `build/review/plan.json`。只给确认过的完整上屏片段设置 `reviewed` 为 `true`。参考 [计划字段、取帧和覆盖核对](xhs-slice/references/plan.md)。
3. 全量整理时核对所有来源的去向，再渲染到新目录。

```bash
python xhs-slice/scripts/audit.py build/review/catalog.json build/review/plan.json
python xhs-slice/scripts/render.py build/review/plan.json build/final
```

脚本会停在存在空白、近似帧、起播延迟或长停顿的组，报出条号供调整。选片、文字清晰度和完整上屏范围仍需目视核对。输出清单含源文件名，向他人发送项目成片前请检查内容和使用权限。
