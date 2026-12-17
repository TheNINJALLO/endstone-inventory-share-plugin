"""Bind both release wheels to their completed native-runtime evidence."""
import argparse
import configparser
import email.parser
import hashlib
import json
from pathlib import Path
import re
import tomllib
import zipfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--commit", required=True)
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    assert re.fullmatch(r"[0-9a-f]{40}", args.commit)
    assert args.run.isdigit()
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]
    assert project["version"] == "2.7.16"
    results = []
    for platform, library_name, magic in (("linux_x86_64", "inventory_sync.so", b"\x7fELF"),
                                          ("win_amd64", "inventory_sync.dll", b"MZ")):
        wheel = args.dist / f"endstone_inventory_share_plugin-2.7.16-cp310-abi3-{platform}.whl"
        evidence = json.loads((args.dist / f"inventory-share-runtime-{platform}.json").read_text("utf-8"))
        assert evidence["passed"] is True and evidence["clean_shutdown"] is True
        assert evidence["endstone"] == "0.11.18" and evidence["native_sdk"] == "0.11.18"
        assert evidence["bds"] == "1.26.71.1" and evidence["protocol"] == 2259
        for name in ("packaged_bridge_loaded", "exact_runtime_guard", "invalid_inventory_rejected"):
            assert evidence[name] is True, (platform, name)
        wheel_hash = hashlib.sha256(wheel.read_bytes()).hexdigest()
        assert evidence["wheel"] == wheel.name and evidence["wheel_sha256"] == wheel_hash
        with zipfile.ZipFile(wheel) as archive:
            assert archive.testzip() is None
            metadata_path = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
            metadata = email.parser.Parser().parsestr(archive.read(metadata_path).decode())
            assert metadata["Name"] == project["name"] and metadata["Version"] == project["version"]
            requirement = next(r for r in metadata.get_all("Requires-Dist", []) if r.startswith("endstone"))
            assert ">=0.11.18" in requirement and "<0.11.19" in requirement, requirement
            entries = configparser.ConfigParser()
            entries.read_string(archive.read(metadata_path.rsplit("/", 1)[0] + "/entry_points.txt").decode())
            assert dict(entries["endstone"]) == project["entry-points"]["endstone"]
            wheel_metadata = archive.read(metadata_path.rsplit("/", 1)[0] + "/WHEEL").decode()
            assert f"Tag: cp310-abi3-{platform}" in wheel_metadata
            binary = archive.read("endstone_inventory_share_plugin/_native/" + library_name)
            assert binary.startswith(magic)
            for source in (root / "src").rglob("*.py"):
                relative = source.relative_to(root / "src").as_posix()
                assert archive.read(relative).decode().replace("\r\n", "\n") == source.read_text("utf-8"), relative
        results.append({"platform": platform, "wheel": wheel.name, "wheel_sha256": wheel_hash,
                        "native_sha256": hashlib.sha256(binary).hexdigest(), "runtime": evidence})
    report = {"passed": True, "version": "2.7.16", "endstone": "0.11.18", "bds": "1.26.71.1",
              "protocol": 2259, "qualified_source_commit": args.commit,
              "workflow": "https://github.com/TheNINJALLO/endstone-inventory-share-plugin/actions/runs/" + args.run,
              "database_regression_python_versions": ["3.11", "3.13", "3.14"],
              "connected_client": False, "live_player_inventory_restore": False, "platforms": results}
    (args.dist / "QUALIFICATION.json").write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    print(json.dumps({"passed": True, "platforms": [r["platform"] for r in results], "qualified_source_commit": args.commit}))


if __name__ == "__main__":
    main()
