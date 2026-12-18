"""Open/reload one report dashboard in the existing matching Ego browser space."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile
import json
import re
from report_checkpoint import root_key
import hashlib
from dashboard_service import ensure_service


def open_dashboard(root, day=None, *, keep_control=False):
    document = root / "工作报告看板.html"
    if not document.exists():
        raise ValueError("请先生成工作报告看板。")
    if not shutil.which("ego-browser"):
        raise RuntimeError("ego-browser 暂不可用；请在当前看板标签页刷新，或用可用的应用浏览器工具打开一次。")
    template = (Path(__file__).resolve().parent / "open_dashboard.mjs").read_text(encoding="utf-8")
    service = ensure_service(root)
    config = {"url": service['origin'] + '/dashboard?key=' + service['token'], "fileUrl": document.resolve().as_uri(), "day": day, "finish": not keep_control,
              "spaceName": "project-reports-" + hashlib.sha256(root_key(root).encode()).hexdigest()[:12]}
    payload = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', document.read_text(encoding="utf-8"), re.S)
    if payload is None:
        raise ValueError("看板数据缺失，请重新生成。")
    config["dataHash"] = hashlib.sha256(payload[1].encode("utf-8")).hexdigest()
    folder = Path.home() / ".codex/tmp/project-report-browser"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".mjs", dir=folder, delete=False) as file:
        script = Path(file.name)
        config["receipt"] = str(script.with_suffix(".json"))
        file.write("const config = " + json.dumps(config,ensure_ascii=False) + ";\n" + template)
    command = f"await import('{script.as_uri()}')"
    result = subprocess.run(["ego-browser", "nodejs", "-e", command], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    receipt = Path(config["receipt"])
    if not receipt.exists():
        raise RuntimeError("浏览器命令已返回，但打开结果尚待核对，请检查同一工作空间。")
    opened = json.loads(receipt.read_text(encoding="utf-8"))
    print(json.dumps(opened, ensure_ascii=False))
    return opened


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path.home()/"Documents"/"项目工作报告")
    parser.add_argument("--date")
    parser.add_argument("--keep-control",action="store_true",help="Keep the selected space for visual verification in this same task")
    args=parser.parse_args()
    open_dashboard(args.root,args.date,keep_control=args.keep_control)
