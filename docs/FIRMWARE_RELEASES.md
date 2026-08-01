# Automatic firmware releases

The repository builds precompiled ESP32 firmware in two ways:

- every pull request builds all firmware and validates creation of a merged
  image;
- every semantic tag matching `vX.Y.Z` creates a public GitHub Release.

## Release assets

Each firmware receives three assets:

- `<project>-<version>-complete.bin`: one image containing the bootloader,
  partition table, and application; flash it at address `0x0`;
- `<project>-<version>.zip`: the merged image, individual components,
  `manifest.json`, checksums, and instructions;
- `<project>-<version>-SHA256SUMS.txt`: SHA-256 hashes for the direct download
  and ZIP archive.

The supported release projects are:

| Slug | Source |
| --- | --- |
| `motion-tinyml` | `projects/motion-tinyml/firmware` |
| `multi-room-node` | `projects/multi-room/node-firmware` |
| `respiration-experiment` | `projects/respiration-experiment/firmware` |

## Publishing a release

After the desired commit is on `main`, create and push a semantic version tag:

```powershell
git tag -a v1.1.0 -m "WiFi Sensing Lab v1.1.0"
git push origin v1.1.0
```

`.github/workflows/release.yml` builds from the tagged commit. The release is
only published if all three builds and package steps succeed.

The same workflow can be started manually from the Actions tab. A manual run
creates downloadable workflow artifacts but intentionally does not create a
GitHub Release.

## Flashing a merged image

```powershell
py -m pip install esptool
py -m esptool --chip esp32 --port COM5 write_flash 0x0 PROJECT-complete.bin
```

Replace `COM5` and the filename. These release images target classic ESP32. Do
not flash them to another chip family. Project-specific network configuration
is documented in each project README.

## Reproducibility and integrity

- builds use the pinned `espressif/idf:release-v5.4` container;
- package layout comes from ESP-IDF's generated `flasher_args.json` instead of
  hard-coded offsets;
- the packager rejects paths that escape the build directory;
- every release provides SHA-256 checksums;
- GitHub Actions uses the repository's tagged source and the minimum required
  write permission is limited to the publishing job.
