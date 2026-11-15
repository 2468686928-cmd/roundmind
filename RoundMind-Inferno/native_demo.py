"""Open a local recording in Steam's CS2 demo player on Windows."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parent
DEMO_MAGIC = b"PBDEMS2\0"


def steam_executable():
    import winreg

    locations = [
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
    ]
    for hive, key, field in locations:
        try:
            with winreg.OpenKey(hive, key) as registry:
                path = Path(winreg.QueryValueEx(registry, field)[0])
        except FileNotFoundError:
            continue
        executable = path if field == "SteamExe" else path / "steam.exe"
        if executable.is_file():
            return executable
    raise FileNotFoundError("找不到 Steam，请先确认 Steam 已安装。")


def staged_demo(source, directory):
    if source.suffix.lower() != ".dem":
        raise ValueError("请选择 .dem 录像文件。")
    with source.open("rb") as handle:
        if handle.read(8) != DEMO_MAGIC:
            raise ValueError("该文件不是有效的 CS2 .dem 录像。")
        handle.seek(0)
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
        destination = directory / f"{digest}.dem"
        if destination.is_file() and destination.stat().st_size == source.stat().st_size:
            return destination
        directory.mkdir(parents=True, exist_ok=True)
        handle.seek(0)
        with tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as output:
            temporary = Path(output.name)
            try:
                shutil.copyfileobj(handle, output, length=2 * 1024 * 1024)
            except BaseException:
                output.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        return destination


def cs2_running():
    result = subprocess.run(
        ["tasklist.exe", "/FI", "IMAGENAME eq cs2.exe", "/FO", "CSV", "/NH"],
        check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return any(line.lower().startswith(b'"cs2.exe",') for line in result.stdout.splitlines())


def steam_arguments(steam, demo):
    return [str(steam), "-applaunch", "730", "+playdemo", demo.as_posix()]


def open_native(source):
    from tkinter import Tk, filedialog, messagebox

    root = Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if source is None:
            selected = filedialog.askopenfilename(
                parent=root, title="用 CS2 原生播放器打开 Demo",
                initialdir=ROOT.parent / "demos", filetypes=[("CS2 Demo", "*.dem")],
            )
            if not selected:
                return
            source = Path(selected)
        steam = steam_executable()
        demo = staged_demo(source.resolve(strict=True), Path(tempfile.gettempdir()) / "RoundMindCS2")
        if cs2_running():
            command = f'playdemo "{demo.as_posix()}"'
            root.clipboard_clear()
            root.clipboard_append(command)
            root.update()
            messagebox.showinfo(
                "CS2 已在运行",
                "已复制回放命令。结束当前游戏并回到 CS2 主菜单后，打开游戏控制台，粘贴命令并回车。",
                parent=root,
            )
            return
        subprocess.Popen(steam_arguments(steam, demo), cwd=steam.parent)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        messagebox.showerror("无法打开 CS2 Demo", str(error), parent=root)
    finally:
        root.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("demo", type=Path, nargs="?")
    open_native(parser.parse_args().demo)
