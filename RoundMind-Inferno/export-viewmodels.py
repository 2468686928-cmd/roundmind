"""Export CS2 first-person weapons, arms and their official animations with Source 2 Viewer.

Run on the Windows machine that has CS2 installed:

    python export-viewmodels.py            # uses steam:730 to find the game
    python export-viewmodels.py --vpk "D:/SteamLibrary/steamapps/common/Counter-Strike Global Offensive/game/csgo/pak01_dir.vpk"

The weapons' models carry the first-person skeleton and animation sequences (draw, idle, shoot, reload,
inspect, ...). The shared arms model is bone-merged onto that skeleton at runtime, which is how the game
draws the view model. The export lands in assets/official/viewmodels; run pack-viewmodels.py afterwards.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
CLI = ROOT / ".tools" / "vrf" / "Source2Viewer-CLI.exe"
LIBRARY = ROOT / "assets" / "official" / "weapon-library"
OUTPUT = ROOT / "assets" / "official" / "viewmodels"
ARMS = "weapons/models/shared/arms/weapon_arms.vmdl_c"


def model_paths():
    catalog = json.loads((LIBRARY / "catalog.json").read_text(encoding="utf-8"))
    return sorted({*catalog["models"], ARMS})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--vpk", default="steam:730/game/csgo/pak01_dir.vpk",
                        help="CS2 的 pak01_dir.vpk；默认通过 Steam 自动查找")
    parser.add_argument("--cli", type=Path, default=CLI, help="Source2Viewer-CLI.exe 路径")
    parser.add_argument("--threads", type=int, default=4)
    options = parser.parse_args()
    if not options.cli.is_file():
        sys.exit(f"找不到 {options.cli}。请从 https://s2v.app 下载 Source 2 Viewer CLI 放到该位置。")
    paths = model_paths()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    command = [
        str(options.cli), "-i", options.vpk, "-f", ",".join(paths), "-o", str(OUTPUT),
        "--gltf_export_format", "glb", "--gltf_export_animations", "--gltf_textures_adapt",
        "--threads", str(options.threads), "-q",
    ]
    print(f"导出 {len(paths)} 个第一人称模型（含官方动画）…", flush=True)
    subprocess.run(command, check=True)
    exported = sorted(OUTPUT.rglob("*.glb"))
    print(f"完成：{len(exported)} 个 glb。下一步运行 pack-viewmodels.py。")


if __name__ == "__main__":
    main()
