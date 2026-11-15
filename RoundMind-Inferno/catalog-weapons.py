"""Index the local Valve weapon library and export the item models to glTF."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path, PurePosixPath
import re
import subprocess


ROOT = Path(__file__).resolve().parent
LIBRARY = ROOT / "assets" / "official" / "weapon-library"
VALVE_RESOURCES = "https://www.counter-strike.net/workshop/workshopresources"
VALVE_ZIP = "https://media.steampowered.com/apps/csgo/images/workshop/workshop/cs2_weapon_model_geometry.zip"
PREFIXES = ("weapons/models/", "materials/models/weapons/", "scripts/items/items_game.txt")


def index_local_files(vpk, cli):
    result = subprocess.run(
        [str(cli), "-i", str(vpk), "-l", "-f", ",".join(PREFIXES)],
        check=True, capture_output=True, encoding="utf-8", errors="replace",
    )
    entries = {}
    for name, crc, size in re.findall(r"^(.+) CRC:([0-9a-fA-F]+) size:(\d+)$", result.stdout, re.M):
        path = LIBRARY / "game-files" / PurePosixPath(name)
        if not path.is_file() or path.stat().st_size != int(size):
            raise ValueError(f"Missing or partial installed asset: {name}")
        entries[name] = {"crc32": crc, "bytes": int(size)}
    if "scripts/items/items_game.txt" not in entries:
        raise ValueError("The Valve item schema is missing")
    return entries


def paint_kits(schema):
    kits = {}
    for section in re.findall(r'^\t"paint_kits"\s*\{(.*?)^\t\}', schema, re.M | re.S):
        for ident, name in re.findall(r'^\t\t"(\d+)"\s*\{\s*"name"\s+"([^"]+)"', section, re.M):
            kits[ident] = name
    return kits


def export_item(cli, vpk, model):
    ident = PurePosixPath(model).stem
    directory = LIBRARY / "models" / ident
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "model.gltf"
    command = [
        str(cli), "-i", str(vpk), "-f", model, "-o", str(target),
        "--gltf_export_format", "gltf", "--gltf_textures_adapt",
    ]
    result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode or not target.is_file():
        print(f"Export failed: {model}\n{(result.stdout + result.stderr)[-1800:]}", flush=True)
        return model, None
    payload = json.loads(target.read_text(encoding="utf-8-sig"))
    dependencies = [entry["uri"] for group in ("buffers", "images") for entry in payload.get(group, ()) if "uri" in entry]
    if not payload.get("meshes") or not all((directory / uri).is_file() for uri in dependencies):
        print(f"Export incomplete: {model}", flush=True)
        return model, None
    return model, target.relative_to(LIBRARY).as_posix()


def main():
    arguments = argparse.ArgumentParser()
    arguments.add_argument("vpk", type=Path)
    args = arguments.parse_args()
    cli = ROOT / ".tools" / "vrf" / "Source2Viewer-CLI.exe"
    entries = index_local_files(args.vpk, cli)
    schema = (LIBRARY / "game-files" / "scripts" / "items" / "items_game.txt").read_text(encoding="utf-8-sig")
    models = sorted({path + "_c" for path in re.findall(r'"model_player"\s+"(weapons/models/[^"]+\.vmdl)"', schema)})
    missing = [model for model in models if model not in entries]
    if missing:
        raise ValueError(f"Item models missing from the installed VPK: {missing}")
    kits = paint_kits(schema)
    print(f"Verified {len(entries):,} local files, {len(models)} item models, {len(kits)} paint kit IDs.", flush=True)
    with ThreadPoolExecutor(max_workers=3) as executor:
        exports = dict(executor.map(lambda model: export_item(cli, args.vpk, model), models))
    content = {
        "source": {"valveWorkshop": VALVE_RESOURCES, "officialGeometryZip": VALVE_ZIP, "steamVpk": args.vpk.name},
        "rawFileCount": len(entries),
        "rawBytes": sum(entry["bytes"] for entry in entries.values()),
        "paintKits": kits,
        "models": exports,
        "rawFiles": entries,
    }
    (LIBRARY / "catalog.json").write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    success = sum(path is not None for path in exports.values())
    print(f"Exported and verified {success}/{len(exports)} glTF item models.", flush=True)
    if success != len(exports):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
