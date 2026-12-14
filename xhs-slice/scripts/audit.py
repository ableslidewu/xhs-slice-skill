#!/usr/bin/env python3
"""Account for scanned sources when the user asks for exhaustive coverage."""
import argparse
import json
from pathlib import Path


def audit(catalog, plan, catalog_dir, plan_dir):
    records = {r["id"]: r for r in catalog["items"]}
    used = set()
    errors = []
    for group in plan["groups"]:
        for clip in group["clips"]:
            if clip.get("reviewed") is not True:
                errors.append(f"待复核选段 {clip.get('title','')}")
                continue
            ids = ([clip["id"]] if clip.get("id") else []) + clip.get("covers", [])
            primary = clip.get("id")
            if primary in records:
                source = (plan_dir / clip["file"]).resolve()
                expected = (catalog_dir / records[primary]["file"]).resolve()
                if source != expected or not source.is_file():
                    errors.append(f"文件路径与来源编号不符或文件缺失 {primary}")
            if not primary:
                errors.append(f"缺少来源编号 {clip.get('title','')}")
            for i in ids:
                if i not in records:
                    errors.append(f"未知编号 {i}")
                else:
                    used.add(i)
    skipped = plan.get("skipped", {})
    for i, reason in skipped.items():
        if (
            i not in records
            or i in used
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            errors.append(f"排除记录有冲突、缺少说明或编号未知 {i}")
    for i, r in records.items():
        if i not in used and i not in skipped:
            errors.append(f"未归类 {i}  {r['title']}  {r['status']}")
    for issue in catalog.get("issues", []):
        errors.append(f"扫描异常 {issue['source']}  {issue['reason']}")
    return dict(total=len(records), used=len(used), skipped=len(skipped), issues=errors)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="核对扫描清单与剪辑计划中的编号。")
    p.add_argument("catalog", type=Path)
    p.add_argument("plan", type=Path)
    a = p.parse_args()
    result = audit(
        *(json.loads(x.read_text(encoding="utf-8-sig")) for x in [a.catalog, a.plan]),
        a.catalog.resolve().parent,
        a.plan.resolve().parent,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(1 if result["issues"] else 0)
