"""Prepare compact browser models from the local official weapon library."""

import io
import json
from pathlib import Path
import re
import runpy
import struct
import unicodedata

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "assets" / "official"
LIBRARY = SOURCE / "weapon-library"
OUTPUT = ROOT / "assets" / "weapons"
map_tools = runpy.run_path(str(ROOT / "pack-map.py"))
Export = map_tools["Export"]
extract_part = map_tools["extract_part"]
agent_skins = map_tools["agent_skins"]


def normalized(value):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", value).lower())


def properties(block):
    return dict(re.findall(r'^\t{3}"([^"]+)"[ \t]+"([^"\r\n]*)"', block, re.M))


def item_aliases():
    schema = (LIBRARY / "game-files/scripts/items/items_game.txt").read_text(encoding="utf-8-sig")
    localization_file = ROOT / ".tools/resource/csgo_english.txt"
    raw = localization_file.read_bytes()
    language = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
    translated = {key.lower(): value for key, value in re.findall(r'^\s*"([^"\r\n]+)"[ \t]+"([^"\r\n]+)"', language, re.M)}
    sections = re.findall(r'^\t"(?:items|prefabs)"\s*\{(.*?)^\t\}', schema, re.M | re.S)
    records = dict(re.findall(r'^\t{2}"([^"\r\n]+)"\s*\{(.*?)^\t{2}\}', "\n".join(sections), re.M | re.S))
    blocks = {name: properties(block) for name, block in records.items()}
    matches = {}
    for item in blocks.values():
        inherited = {}
        for prefab in item.get("prefab", "").split():
            inherited.update(blocks.get(prefab, {}))
        inherited.update(item)
        path = inherited.get("model_player", "")
        if not path.startswith("weapons/models/"):
            continue
        ident = Path(path).stem
        token = inherited.get("item_name", "").lstrip("#")
        candidates = [item.get("name", ""), inherited.get("item_class", ""), translated.get(token.lower(), "")]
        for candidate in candidates:
            if candidate:
                matches.setdefault(normalized(candidate), ident)
    matches.update({
        "knife": "team-knife", "defaultknife": "team-knife",
        "m9bayonet": "weapon_knife_m9", "c4explosive": "weapon_c4",
        "highexplosivegrenade": "weapon_hegrenade", "hegrenade": "weapon_hegrenade",
        "smokegrenade": "weapon_smokegrenade", "decoygrenade": "weapon_decoy",
        "flashbang": "weapon_flashbang",
        "molotov": "weapon_molotov",
    })
    return matches


def hand_anchors():
    result = {}
    for team in ("T", "CT"):
        agent = Export(SOURCE / "agents" / team / "agent.gltf")
        skin = agent.data["skins"][0]
        nodes = agent.data["nodes"]
        joint = next(
            i for i, node in enumerate(skin["joints"])
            if nodes[node]["name"] == "finger_middle_meta_R"
        )
        inv = agent.accessor(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
        standing, crouched = agent_skins(agent, 0)
        foot = float("inf")
        for node, transform in agent.nodes():
            if ".thirdperson_body" not in node["name"]:
                continue
            for part in agent.data["meshes"][node["mesh"]]["primitives"]:
                foot = min(foot, float(extract_part(agent, part, transform, False, standing)[0][:, 2].min()))
        result[team] = []
        for pose in (standing, crouched):
            joint_position = (pose[joint] @ np.linalg.inv(inv[joint]))[[2, 0, 1], 3] / .0254
            joint_position[2] -= foot
            result[team].append(joint_position.tolist())
    return result


def pack_weapon(model, ident, source_path):
    asset = Export(model)
    data = bytearray()

    def add(raw):
        data.extend(b"\0" * (-len(data) % 4))
        span = [len(data), len(raw)]
        data.extend(raw)
        return span

    texture_spans = {}

    def texture(entry, alpha):
        if not entry:
            return None
        image_index = asset.data["textures"][entry["index"]]["source"]
        key = (image_index, alpha)
        if key not in texture_spans:
            image = asset.directory / asset.data["images"][image_index]["uri"]
            with Image.open(image) as source:
                image = source.convert("RGBA" if alpha else "RGB")
                image.thumbnail((768, 768), Image.Resampling.LANCZOS)
                encoded = io.BytesIO()
                image.save(encoded, format="WEBP", quality=89)
            texture_spans[key] = add(encoded.getvalue())
        return texture_spans[key]

    parts = []
    materials = {}
    nodes = list(asset.nodes())
    has_hd = any(".body_hd" in node["name"] for node, _ in nodes)
    for node, transform in nodes:
        if has_hd and ".body_legacy" in node["name"]:
            continue
        for part in asset.data["meshes"][node["mesh"]]["primitives"]:
            if part.get("mode", 4) != 4:
                continue
            positions, normals, uv, indices, _ = extract_part(asset, part, transform, False)
            index = part.get("material", -1)
            if index not in materials:
                definition = asset.data["materials"][index] if index >= 0 else {}
                pbr = definition.get("pbrMetallicRoughness", {})
                alpha = definition.get("alphaMode", "OPAQUE")
                materials[index] = {
                    "color": pbr.get("baseColorFactor", [1, 1, 1, 1]),
                    "map": texture(pbr.get("baseColorTexture"), alpha != "OPAQUE"),
                    "normal": texture(definition.get("normalTexture"), False),
                    "alpha": alpha, "cutoff": definition.get("alphaCutoff", .5),
                    "double": definition.get("doubleSided", False),
                }
            parts.append({
                "material": index, "vertices": len(positions), "count": len(indices),
                "position": add(positions.tobytes()), "normal": add(normals.tobytes()),
                "uv": add(uv.tobytes()), "index": add(indices.astype("<u4").tobytes()),
            })
    if not parts:
        raise ValueError(f"No visible geometry exported for {ident}")
    category = "knife" if "knife_" in ident else "pistol" if "_pist_" in ident else "grenade" if (
        "/grenade/" in source_path or ident in {"weapon_c4", "weapon_healthshot"}
    ) else "long"
    header = json.dumps({"parts": parts, "materials": materials}, separators=(",", ":")).encode()
    with (OUTPUT / f"{ident}.rmwp").open("wb") as file:
        file.write(struct.pack("<4sI", b"RMWP", len(header)))
        file.write(header)
        file.write(b"\0" * (-file.tell() % 4))
        file.write(data)
    return category


if __name__ == "__main__":
    OUTPUT.mkdir(exist_ok=True)
    library = json.loads((LIBRARY / "catalog.json").read_text(encoding="utf-8"))
    models = {}
    for name, relative in library["models"].items():
        ident = Path(name.removesuffix("_c")).stem
        models[ident] = pack_weapon(LIBRARY / relative, ident, name)
    arms = LIBRARY / "models" / "weapon_arms" / "model.gltf"
    if arms.is_file():
        models["weapon_arms"] = pack_weapon(arms, "weapon_arms", "weapons/models/shared/arms")
        models["weapon_arms"] = "arms"
    aliases = {name: value for name, value in item_aliases().items() if value in models or value == "team-knife"}
    (OUTPUT / "catalog.json").write_text(json.dumps({
        "models": models, "aliases": aliases, "anchors": hand_anchors(),
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Packed {len(models)} official models and mapped {len(aliases)} names.")
