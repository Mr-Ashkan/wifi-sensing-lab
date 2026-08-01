"""Create a single-image ESP32 firmware package from an ESP-IDF build."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile


SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(value: str) -> str:
    cleaned = SAFE_NAME.sub("-", value.strip()).strip("-.")
    if not cleaned:
        raise ValueError("name cannot be empty")
    return cleaned


def load_flash_layout(build_dir: Path) -> tuple[dict[str, str], dict[str, str]]:
    manifest_path = build_dir / "flasher_args.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    flash_files = data.get("flash_files")
    flash_settings = data.get("flash_settings", {})
    if not isinstance(flash_files, dict) or not flash_files:
        raise ValueError("flasher_args.json has no flash_files map")
    if not isinstance(flash_settings, dict):
        raise ValueError("flasher_args.json has an invalid flash_settings map")

    resolved_build = build_dir.resolve()
    for offset, relative in flash_files.items():
        int(offset, 0)
        source = (build_dir / relative).resolve()
        if source != resolved_build and resolved_build not in source.parents:
            raise ValueError(f"flash file escapes build directory: {relative}")
        if not source.is_file():
            raise FileNotFoundError(source)
    return flash_files, flash_settings


def build_merge_command(
    build_dir: Path,
    output: Path,
    target: str,
    flash_files: dict[str, str],
    flash_settings: dict[str, str],
) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "esptool",
        "--chip",
        target,
        "merge_bin",
        "-o",
        str(output),
    ]
    setting_flags = {
        "flash_mode": "--flash_mode",
        "flash_freq": "--flash_freq",
        "flash_size": "--flash_size",
    }
    for setting, flag in setting_flags.items():
        value = flash_settings.get(setting)
        if value and value != "keep":
            command.extend([flag, str(value)])
    for offset, relative in sorted(
        flash_files.items(), key=lambda item: int(item[0], 0)
    ):
        command.extend([offset, str((build_dir / relative).resolve())])
    return command


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_extras(extra_dir: Path | None, package_dir: Path) -> None:
    if extra_dir is None:
        return
    if not extra_dir.is_dir():
        raise FileNotFoundError(extra_dir)
    for source in extra_dir.rglob("*"):
        if source.is_file():
            relative = source.relative_to(extra_dir)
            destination = package_dir / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)


def write_flash_readme(
    destination: Path, slug: str, version: str, target: str
) -> None:
    binary = f"{slug}-{version}-complete.bin"
    destination.write_text(
        "ESP32 prebuilt firmware\n"
        "=======================\n\n"
        "This merged image contains the bootloader, partition table, and app.\n"
        "No source compilation is required.\n\n"
        "1. Install the official flashing utility:\n"
        "   py -m pip install esptool\n\n"
        "2. Connect the board and replace COM5 with its serial port:\n"
        f"   py -m esptool --chip {target} --port COM5 write_flash 0x0 {binary}\n\n"
        "3. Read the project's README for first-boot configuration.\n\n"
        "Warning: verify the board target before flashing. This image is for "
        f"{target} only.\n",
        encoding="utf-8",
    )


def create_package(
    *,
    build_dir: Path,
    output_dir: Path,
    slug: str,
    version: str,
    target: str,
    project_path: str,
    extra_dir: Path | None,
) -> tuple[Path, Path, Path]:
    slug = safe_name(slug)
    version = safe_name(version)
    target = safe_name(target)
    output_dir.mkdir(parents=True, exist_ok=True)
    package_name = f"{slug}-{version}"
    package_dir = output_dir / package_name
    if package_dir.exists():
        raise FileExistsError(package_dir)
    package_dir.mkdir()

    flash_files, flash_settings = load_flash_layout(build_dir)
    complete_name = f"{package_name}-complete.bin"
    complete_path = package_dir / complete_name
    subprocess.run(
        build_merge_command(
            build_dir,
            complete_path,
            target,
            flash_files,
            flash_settings,
        ),
        check=True,
    )

    component_dir = package_dir / "components"
    component_dir.mkdir()
    packaged_files: dict[str, str] = {}
    for offset, relative in sorted(
        flash_files.items(), key=lambda item: int(item[0], 0)
    ):
        source = (build_dir / relative).resolve()
        destination_name = f"{int(offset, 0):08x}-{source.name}"
        destination = component_dir / destination_name
        shutil.copy2(source, destination)
        packaged_files[offset] = f"components/{destination_name}"

    manifest = {
        "schema": 1,
        "project": slug,
        "version": version,
        "target": target,
        "source_path": project_path,
        "merged_image": complete_name,
        "merged_image_offset": "0x0",
        "flash_files": packaged_files,
        "flash_settings": flash_settings,
    }
    (package_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    write_flash_readme(
        package_dir / "README-FLASH.txt", slug, version, target
    )
    copy_extras(extra_dir, package_dir)

    checksum_paths = sorted(
        path for path in package_dir.rglob("*") if path.is_file()
    )
    checksum_text = "".join(
        f"{sha256(path)}  {path.relative_to(package_dir).as_posix()}\n"
        for path in checksum_paths
    )
    (package_dir / "SHA256SUMS.txt").write_text(
        checksum_text, encoding="utf-8"
    )

    zip_path = output_dir / f"{package_name}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(package_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(package_dir).as_posix())

    standalone_bin = output_dir / complete_name
    shutil.copy2(complete_path, standalone_bin)
    external_checksums = output_dir / f"{package_name}-SHA256SUMS.txt"
    external_checksums.write_text(
        f"{sha256(standalone_bin)}  {standalone_bin.name}\n"
        f"{sha256(zip_path)}  {zip_path.name}\n",
        encoding="utf-8",
    )
    return zip_path, standalone_bin, external_checksums


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--target", default="esp32")
    parser.add_argument("--project-path", required=True)
    parser.add_argument("--extra-dir", type=Path)
    args = parser.parse_args()

    outputs = create_package(
        build_dir=args.build_dir,
        output_dir=args.output_dir,
        slug=args.slug,
        version=args.version,
        target=args.target,
        project_path=args.project_path,
        extra_dir=args.extra_dir,
    )
    for output in outputs:
        print(output)


if __name__ == "__main__":
    main()
