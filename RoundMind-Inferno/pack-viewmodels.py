"""Pack the exported first-person glb files for the browser.

Input:  assets/official/viewmodels/**/*.glb  (from export-viewmodels.py)
Output: assets/viewmodels/<model>.glb and assets/viewmodels/catalog.json

Geometry, skeletons and animation tracks are copied unchanged, so the animation timing is the game's.
Textures are re-encoded as WebP (EXT_texture_webp) to keep each weapon small. Every animation is kept;
catalog.json lists which clips play for draw / idle / shoot / reload / inspect / throw and so on.
"""

import io
import json
from pathlib import Path
import re
import struct

from PIL import Image


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "assets" / "official" / "viewmodels"
OUTPUT = ROOT / "assets" / "viewmodels"
COLOR_SIZE = 1024
DATA_SIZE = 1024

# Clip roles. The first pattern that matches a clip name wins. CS2 names clips like
# "ak47_draw", "ak47_idle", "ak47_shoot1", "ak47_reload", "ak47_lookat01", "knife_light_attack_01".
ROLES = [
    ("inspect", r"lookat|inspect"),
    ("silencer_on", r"silencer.*(on|attach)|attach.*silencer"),
    ("silencer_off", r"silencer.*(off|detach)|detach.*silencer"),
    ("reload_start", r"reload.*start"),
    ("reload_loop", r"reload.*(loop|insert)"),
    ("reload_end", r"reload.*end"),
    ("reload", r"reload"),
    ("pullpin", r"pull.?pin|pin_pull"),
    ("throw", r"throw"),
    ("heavy", r"heavy|stab"),
    ("shoot_last", r"(shoot|fire).*(last|empty)|dryfire"),
    ("shoot", r"shoot|fire|attack|light|swing|plant"),
    ("draw", r"draw|deploy"),
    ("idle", r"idle"),
]


def read_glb(path):
    raw = path.read_bytes()
    magic, version, length = struct.unpack_from("<III", raw)
    if magic != 0x46546C67 or version != 2:
        raise ValueError(f"{path} is not glTF 2.0 binary")
    offset, document, binary = 12, None, b""
    while offset < length:
        size, kind = struct.unpack_from("<II", raw, offset)
        chunk = raw[offset + 8:offset + 8 + size]
        if kind == 0x4E4F534A:
            document = json.loads(chunk)
        elif kind == 0x004E4942:
            binary = bytes(chunk)
        offset += 8 + size
    if document is None:
        raise ValueError(f"{path} has no JSON chunk")
    return document, binary


def write_glb(path, document, binary):
    payload = json.dumps(document, separators=(",", ":")).encode()
    payload += b" " * (-len(payload) % 4)
    binary += b"\0" * (-len(binary) % 4)
    total = 12 + 8 + len(payload) + 8 + len(binary)
    with path.open("wb") as handle:
        handle.write(struct.pack("<III", 0x46546C67, 2, total))
        handle.write(struct.pack("<II", len(payload), 0x4E4F534A) + payload)
        handle.write(struct.pack("<II", len(binary), 0x004E4942) + binary)


def texture_roles(document):
    """Which images are colour textures (sRGB, kept large) versus data maps."""
    color = set()
    for material in document.get("materials", ()):
        texture = material.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if texture is not None:
            source = document["textures"][texture["index"]].get("source")
            if source is not None:
                color.add(source)
    return color


def repack(document, binary, directory):
    views = document.get("bufferViews", [])
    images = document.get("images", [])
    color = texture_roles(document)
    image_views = {image["bufferView"] for image in images if "bufferView" in image}
    output = bytearray()
    remap = {}
    for index, view in enumerate(views):
        if index in image_views:
            continue
        output.extend(b"\0" * (-len(output) % 4))
        start = view.get("byteOffset", 0)
        remap[index] = len(output)
        output.extend(binary[start:start + view["byteLength"]])
    for index, view in enumerate(views):
        if index in remap:
            view["byteOffset"] = remap[index]
            view["buffer"] = 0
    for index, image in enumerate(images):
        if "bufferView" in image:
            view = views[image["bufferView"]]
            start = view.get("byteOffset", 0)
            data = binary[start:start + view["byteLength"]]
        else:
            data = (directory / image["uri"]).read_bytes()
        with Image.open(io.BytesIO(data)) as source:
            alpha = source.mode in ("RGBA", "LA") or "transparency" in source.info
            picture = source.convert("RGBA" if alpha else "RGB")
            limit = COLOR_SIZE if index in color else DATA_SIZE
            picture.thumbnail((limit, limit), Image.Resampling.LANCZOS)
            encoded = io.BytesIO()
            # Data maps (normal, metal/rough, occlusion) must not be chroma subsampled.
            picture.save(encoded, format="WEBP", quality=92 if index in color else 100,
                         lossless=index not in color and max(picture.size) <= 512, method=5)
        output.extend(b"\0" * (-len(output) % 4))
        views.append({"buffer": 0, "byteOffset": len(output), "byteLength": len(encoded.getvalue())})
        output.extend(encoded.getvalue())
        image.pop("uri", None)
        image["bufferView"] = len(views) - 1
        image["mimeType"] = "image/webp"
    # The original image views are no longer referenced; keep tiny placeholders so the indices stay valid
    # (glTF requires byteLength >= 1).
    for index in image_views:
        views[index] = {"buffer": 0, "byteOffset": 0, "byteLength": 4}
    for texture in document.get("textures", ()):
        if "source" in texture:
            texture.setdefault("extensions", {})["EXT_texture_webp"] = {"source": texture.pop("source")}
    if images:
        for key in ("extensionsUsed", "extensionsRequired"):
            document[key] = sorted({*document.get(key, ()), "EXT_texture_webp"})
    document["buffers"] = [{"byteLength": len(output) + (-len(output) % 4)}]
    return bytes(output)


def clip_roles(names):
    roles = {}
    for name in names:
        lowered = name.lower()
        for role, pattern in ROLES:
            if re.search(pattern, lowered):
                roles.setdefault(role, []).append(name)
                break
    for clips in roles.values():
        clips.sort(key=lambda clip: (len(clip), clip))
    return roles


# Display names in demos that do not match the model file name.
DISPLAY_NAMES = {
    "m4a4": "m4a4", "m4a1s": "m4a1_silencer", "m4a1silencer": "m4a1_silencer", "usps": "usp_silencer",
    "uspsilencer": "usp_silencer", "p2000": "hkp2000", "cz75auto": "cz75a", "deserteagle": "deagle", "r8revolver": "revolver",
    "dualberettas": "elite", "sg553": "sg556", "galilar": "galilar", "ppbizon": "bizon", "zeusx27": "taser",
    "m249": "m249", "c4explosive": "c4", "highexplosivegrenade": "hegrenade", "decoygrenade": "decoy",
    "incendiarygrenade": "incendiarygrenade", "smokegrenade": "smokegrenade", "flashbang": "flashbang",
    "molotov": "molotov", "glock18": "glock", "fiveseven": "fiveseven", "tec9": "tec9", "mac10": "mac10",
    "mp5sd": "mp5sd", "ssg08": "ssg08", "scar20": "scar20", "g3sg1": "g3sg1", "xm1014": "xm1014",
    "mag7": "mag7", "sawedoff": "sawedoff", "ump45": "ump45",
}


def normalized(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


def aliases(models):
    """Map demo weapon names (display names and item names) to packed model names."""
    result = {}
    weapons_catalog = ROOT / "assets" / "weapons" / "catalog.json"
    if weapons_catalog.is_file():
        # Built from the game's item definitions and localisation by pack-weapons.py: the most precise source.
        for name, ident in json.loads(weapons_catalog.read_text(encoding="utf-8")).get("aliases", {}).items():
            if ident in models or ident == "team-knife":
                result[name] = ident
    # Fallback: the token after the category prefix, e.g. weapon_rif_ak47 -> ak47, weapon_pist_hkp2000 -> hkp2000.
    tokens = {}
    for ident in models:
        token = re.sub(r"^weapon_(?:rif|snip|pist|smg|shot|mach|eq|knife)?_?", "", ident)
        tokens.setdefault(normalized(token), ident)
        tokens.setdefault(normalized(ident.removeprefix("weapon_")), ident)
    for key, ident in tokens.items():
        result.setdefault(key, ident)
    for display, token in DISPLAY_NAMES.items():
        ident = tokens.get(normalized(token))
        if ident:
            result.setdefault(display, ident)
    for name in ("knife", "defaultknife", "knifet", "knifect"):
        result.setdefault(name, "team-knife")
    return result


def category(ident):
    if ident == "weapon_arms":
        return "arms"
    if "knife" in ident or "bayonet" in ident:
        return "knife"
    if "_pist_" in ident or ident in {"weapon_taser"}:
        return "pistol"
    if ident in {"weapon_c4", "weapon_healthshot"} or "grenade" in ident or ident in {
        "weapon_flashbang", "weapon_molotov", "weapon_incendiarygrenade", "weapon_decoy",
    }:
        return "grenade"
    return "long"


def main():
    exports = sorted(SOURCE.rglob("*.glb"))
    if not exports:
        raise SystemExit("没有找到导出的 glb，请先运行 export-viewmodels.py")
    OUTPUT.mkdir(exist_ok=True)
    models = {}
    for path in exports:
        ident = path.stem
        document, binary = read_glb(path)
        packed = repack(document, binary, path.parent)
        write_glb(OUTPUT / f"{ident}.glb", document, packed)
        names = [animation.get("name", "") for animation in document.get("animations", ())]
        models[ident] = {"category": category(ident), "clips": clip_roles(names), "animations": len(names)}
        print(f"{ident}: {len(names)} 个动画, {(OUTPUT / f'{ident}.glb').stat().st_size / 1e6:.1f} MB", flush=True)
    (OUTPUT / "catalog.json").write_text(json.dumps(
        {"version": 1, "arms": "weapon_arms" if "weapon_arms" in models else None, "models": models,
         "aliases": aliases(models)},
        ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"已打包 {len(models)} 个第一人称模型。")


if __name__ == "__main__":
    main()
