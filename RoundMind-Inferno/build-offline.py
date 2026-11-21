import base64
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent

# Modules in dependency order: (name, file, {import specifier: module name}).
MODULES = [
    ("core", "vendor/three.core.min.js", {}),
    ("three", "vendor/three.module.min.js", {"./three.core.min.js": "core"}),
    ("bufferUtils", "vendor/addons/utils/BufferGeometryUtils.js", {"three": "three"}),
    ("skeletonUtils", "vendor/addons/utils/SkeletonUtils.js", {"three": "three"}),
    ("gltf", "vendor/addons/loaders/GLTFLoader.js", {
        "three": "three", "../utils/BufferGeometryUtils.js": "bufferUtils", "../utils/SkeletonUtils.js": "skeletonUtils",
    }),
    ("collision", "collision.mjs", {"./vendor/three.module.min.js": "three"}),
    ("official", "official-map.mjs", {"three": "three", "./collision.mjs": "collision"}),
    ("weapons", "weapons.mjs", {"three": "three"}),
    ("textures", "fx-textures.mjs", {"three": "three"}),
    ("smoke", "smoke.mjs", {"three": "three"}),
    ("effects", "effects.mjs", {"three": "three", "./fx-textures.mjs": "textures", "./smoke.mjs": "smoke"}),
    ("compositor", "compositor.mjs", {"three": "three"}),
    ("viewmodel", "viewmodel.mjs", {
        "three": "three", "./vendor/addons/loaders/GLTFLoader.js": "gltf",
        "./vendor/addons/utils/SkeletonUtils.js": "skeletonUtils", "./fx-textures.mjs": "textures",
    }),
    ("replay", "replay.mjs", {"three": "three"}),
    ("scene", "scene.mjs", {
        "three": "three", "./collision.mjs": "collision", "./official-map.mjs": "official", "./replay.mjs": "replay",
        "./weapons.mjs": "weapons", "./viewmodel.mjs": "viewmodel", "./effects.mjs": "effects",
        "./compositor.mjs": "compositor",
    }),
]


def source(name):
    return (ROOT / name).read_text(encoding="utf-8")


def check_imports():
    """Fail the build when a module imports something the bootstrap would not rewrite."""
    for _, path, dependencies in MODULES:
        text = re.sub(r"/\*.*?\*/", "", source(path), flags=re.S)
        text = re.sub(r"(?m)^\s*//.*$", "", text)
        # Static imports and re-exports only: "import x from '...'", "} from '...'", "import '...'".
        found = set(re.findall(r"""\b(?:import|export)\b[^;"'`]*?\bfrom\s*["']([^"']+)["']""", text))
        found |= set(re.findall(r"""\bimport\s*["']([^"']+)["']""", text))
        missing = found - set(dependencies)
        if missing:
            raise SystemExit(f"{path} imports {sorted(missing)}; add them to MODULES in build-offline.py")


def main():
    check_imports()
    modules = {name: source(path) for name, path, _ in MODULES}
    order = [[name, dependencies] for name, _, dependencies in MODULES]
    serialized = json.dumps(modules, ensure_ascii=False).replace("</", "<\\/")
    pack = base64.b64encode((ROOT / "assets/de_inferno.mesh").read_bytes()).decode("ascii")
    license_text = source("vendor/LICENSE")
    bootstrap = f"""
<script id="packed-map" type="application/octet-stream">{pack}</script>
<script id="packed-spawns" type="application/json">{source('assets/spawns.json')}</script>
<script type="module">
const modules = {serialized};
const order = {json.dumps(order)};
const urls = {{}};
for (const [name, dependencies] of order) {{
  let code = modules[name];
  for (const [specifier, dependency] of Object.entries(dependencies)) {{
    for (const quote of ["'", '"']) code = code.replaceAll(quote + specifier + quote, quote + urls[dependency] + quote);
  }}
  urls[name] = URL.createObjectURL(new Blob([code], {{ type: 'text/javascript' }}));
}}
import(urls.scene).catch(error => {{
  document.querySelector('#asset').textContent = '无法启动场景：' + error.message;
}});
</script>"""
    html = source("index.html").replace(
        '<link rel="stylesheet" href="style.css">',
        f"<style>\n{source('style.css')}</style>",
    )
    html = re.sub(r'<script type="importmap">[^<]*</script>', "", html)
    radar = base64.b64encode((ROOT / "assets/inferno-radar.png").read_bytes()).decode("ascii")
    html = html.replace('src="assets/inferno-radar.png"', f'src="data:image/png;base64,{radar}"')
    html = html.replace('<script type="module" src="scene.mjs"></script>', bootstrap)
    (ROOT / "Inferno.html").write_text(
        html.replace("</body>", f"<!-- Three.js license\n{license_text}\n-->\n</body>"),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
