"""Check a packaged bridge inside a new disposable official BDS process."""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import urllib.request
import zipfile

import endstone
from importlib_metadata import distribution


PROFILES = {
    "linux": ("https://www.minecraft.net/bedrockdedicatedserver/bin-linux/bedrock-server-1.26.71.1.zip",
              "dfc2a3ff333d486442b774afac16ea1ef45bdb6f52bdd894add89573fbba2bb6",
              "bedrock_server", "e8acca93e468e523677c2958c9c93c1aab8e26e85c38a7cced9aa1c85514c765"),
    "win32": ("https://www.minecraft.net/bedrockdedicatedserver/bin-win/bedrock-server-1.26.71.1.zip",
              "eb4e3845b3d4bb31b4bbb520fa0c102e4106e2f94df3dd9b17dc57273d2d29ed",
              "bedrock_server.exe", "b291c6ad67f821e3fedef46a0b6f11a18c9168de7b4f321c7db8d69ad3680cd0"),
}


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--bds-archive", type=Path)
    args = parser.parse_args()
    assert endstone.__version__ == "0.11.18", endstone.__version__
    platform_tag = "win_amd64" if os.name == "nt" else "linux_x86_64"
    wheels = list(args.wheel_dir.glob(f"endstone_inventory_share_plugin-2.7.16-*-{platform_tag}.whl"))
    assert len(wheels) == 1, wheels
    wheel = wheels[0].resolve()
    output = args.output.resolve()
    assert "scratch" in output.parts and not output.exists(), "Use a new scratch directory"
    output.mkdir(parents=True)
    server = output / "server"
    server.mkdir()
    url, archive_hash, executable_name, executable_hash = PROFILES[sys.platform]
    archive = args.bds_archive.resolve() if args.bds_archive else output / "bds.zip"
    if not args.bds_archive:
        request = urllib.request.Request(url, headers={"User-Agent": "Endstone-Inventory-Share-qualification"})
        with urllib.request.urlopen(request, timeout=120) as source, archive.open("wb") as target:
            shutil.copyfileobj(source, target)
    assert digest(archive) == archive_hash, "Unexpected BDS archive"
    with zipfile.ZipFile(archive) as package:
        for name in package.namelist():
            assert (server / name).resolve().is_relative_to(server)
        package.extractall(server)
    assert digest(server / executable_name) == executable_hash
    if os.name != "nt":
        (server / executable_name).chmod(0o755)
    (server / "plugins").mkdir(exist_ok=True)
    (server / "server.properties").write_text(
        "server-name=Inventory Share native qualification\nlevel-name=Native test\nlevel-type=FLAT\n"
        "server-port=39871\nserver-portv6=39872\nonline-mode=false\nallow-cheats=true\n"
        "enable-lan-visibility=false\nview-distance=4\ntick-distance=4\nemit-server-telemetry=false\n", "utf-8")
    (server / "endstone.toml").write_text("[settings]\n", "utf-8")
    packages = server / "probe-packages"
    packages.mkdir()
    with zipfile.ZipFile(wheel) as package:
        assert package.testzip() is None
        # Register only the probe, leaving the SQL-dependent plugin disabled.
        for name in package.namelist():
            if name.startswith("endstone_inventory_share_plugin/"):
                assert (packages / name).resolve().is_relative_to(packages)
                package.extract(name, packages)
    probe = packages / "inventory_share_native_probe.py"
    probe.write_text('''import json, os
from pathlib import Path
from endstone.plugin import Plugin
from endstone_inventory_share_plugin.native_sync import ensure_native

class Probe(Plugin):
    api_version = "0.11"
    version = "1.0.0"

    def on_enable(self):
        bridge = ensure_native()
        assert bridge.invshare_endstone_version() == b"0.11.18"
        try:
            bridge.invshare_refresh(None)
        except Exception:
            pass
        else:
            raise AssertionError("Native inventory bridge accepted an invalid object")
        Path(os.environ["INVSHARE_NATIVE_RESULT"]).write_text(json.dumps({
            "native_sdk": "0.11.18", "exact_runtime_guard": True,
            "packaged_bridge_loaded": True, "invalid_inventory_rejected": True,
        }))
        self.logger.info("INVSHARE_NATIVE_RUNTIME_PASSED")
''', "utf-8")
    entry_name = "invshare-native-probe"
    distribution_name = "endstone-" + entry_name
    info = packages / (distribution_name.replace("-", "_") + "-1.0.0.dist-info")
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {distribution_name}\nVersion: 1.0.0\n", "utf-8")
    (info / "entry_points.txt").write_text(f"[endstone]\n{entry_name} = inventory_share_native_probe:Probe\n", "utf-8")
    # Exercise the SDK's actual distribution/entry-point/description validation
    # before starting the native server. The probe is not enabled here.
    from endstone.plugin.plugin_loader import PythonPluginLoader
    sys.path.insert(0, str(packages))
    loader = SimpleNamespace(server=SimpleNamespace(logger=logging.getLogger("native-probe-preflight")),
                             SUPPORTED_API=PythonPluginLoader.SUPPORTED_API, _plugins=[])
    entry = next(iter(distribution(distribution_name).entry_points.select(group="endstone")))
    assert PythonPluginLoader._load_plugin_from_ep(loader, entry) is not None
    sys.path.remove(str(packages))
    if os.name == "nt":
        from endstone.cli.windows import WindowsBootstrap as Bootstrap, PopenWithDll
        process_class = PopenWithDll
    else:
        from endstone.cli.linux import LinuxBootstrap as Bootstrap
        process_class = subprocess.Popen
    bootstrap = Bootstrap(str(server), True, "", False)
    env = bootstrap._endstone_runtime_env.copy()
    env.update(PYTHONPATH=str(packages) + os.pathsep + env["PYTHONPATH"], PYTHONNOUSERSITE="1",
               INVSHARE_NATIVE_RESULT=str(output / "probe.json"))
    options = {"dll_names": str(bootstrap._endstone_runtime_path), "creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    process = process_class([str(bootstrap.executable_path)], cwd=server, env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", **options)
    lines = []

    def reader():
        for line in process.stdout:
            lines.append(line)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    result = {"passed": False, "endstone": "0.11.18", "bds": "1.26.71.1", "protocol": 2259,
              "platform": platform_tag, "python": sys.version.split()[0], "wheel": wheel.name,
              "wheel_sha256": digest(wheel), "bds_executable_sha256": executable_hash,
              "connected_client": False, "live_player_inventory_restore": False}
    try:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if any(token in "".join(lines) for token in ("Error occurred when trying to load plugin", "Error occurred while enabling")):
                raise AssertionError("Native probe failed to load: " + "".join(lines[-30:]))
            if any("Server started" in line for line in lines) and (output / "probe.json").exists():
                break
            if process.poll() is not None:
                raise AssertionError("Server exited before qualification: " + "".join(lines[-30:]))
            time.sleep(0.1)
        else:
            raise AssertionError("Native probe timed out: " + "".join(lines[-30:]))
        result.update(json.loads((output / "probe.json").read_text("utf-8")))
        assert not any(token in "".join(lines) for token in ("Traceback (most recent call last)", "Error occurred while enabling"))
        process.stdin.write("stop\n")
        process.stdin.flush()
        assert process.wait(timeout=45) == 0
        result.update(passed=True, clean_shutdown=True)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=20)
        thread.join(timeout=10)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, indent=2) + "\n", "utf-8")
        args.report.with_suffix(".log").write_text("".join(lines), "utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
