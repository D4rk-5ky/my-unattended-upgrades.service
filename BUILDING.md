# Build and use the Linux executable

Current version: **0.0.3**. Run these commands from the repository root.

## Requirements

Build on Linux with Python **3.10 or newer**, venv support, pip, and binutils (`objdump`, `objcopy`, `strip`). The published executable was built with Python 3.12.16 and the versions pinned in `dependencies.txt`. PyInstaller is a build dependency; paho-mqtt is the only third-party Python runtime dependency. The other app imports are part of Python's standard library.

On Debian/Ubuntu:

```bash
sudo apt update
sudo apt install python3 python3-venv binutils
```

The resulting executable bundles Python and paho-mqtt. It does not bundle the operating system's systemd, APT, unattended-upgrades, sendmail/Postfix, CA certificate store, or glibc. Install `unattended-upgrades` for the update service and `postfix` only when using the sendmail backend. The prebuilt executable targets **Linux x86_64 with glibc** and requires the system zlib runtime (`zlib1g` on Debian/Ubuntu). It is not a Windows, macOS, ARM, or Alpine/musl executable.

The shipped build's native-library symbol scan found a maximum GLIBC requirement of **2.17**. Tests passed on an x86_64 host with glibc 2.43; older distributions have not been independently tested. A build made with your distribution's Python may require that distribution's newer glibc. Build on your target system or the oldest supported system when distributing your own build. See [PyInstaller platform guidance](https://pyinstaller.org/en/stable/usage.html#making-gnu-linux-apps-forward-compatible).

## Create the Python 3 venv and install dependencies

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r dependencies.txt
python -m pip check
```

Use the venv's `python -m pip`, not `sudo pip`. The file pins the MQTT client, PyInstaller, and its Linux build dependencies. Pip supplies the installer itself. Nothing in this step installs or starts a system service.

## Build

```bash
PYINSTALLER_CONFIG_DIR="$PWD/build/cache" python -m PyInstaller \
  --clean --noconfirm --onefile --noupx --strip \
  --name mqtt-power-action \
  --distpath dist --workpath build/pyinstaller --specpath build \
  --hidden-import paho.mqtt.client --copy-metadata paho-mqtt \
  mqtt-power-action.py
```

Output: **`dist/mqtt-power-action`**. This is a single executable that extracts its bundled runtime to a temporary directory when started. The temporary filesystem must support execution and symbolic links. `--clean` refreshes PyInstaller's build cache; `--strip` removes native debug symbols; `--noupx` avoids an additional packer. Configs, secrets, and service files are not embedded. Always pass the external config using `-c`.

The build command overwrites only generated output under `build/` and `dist/`. Venvs, these directories, generated `.spec` files, and Python caches are excluded by `.gitignore`. Reviewed distributables under `binaries/` are intentionally tracked.

## Verify without using real services

```bash
python -m unittest discover -s tests -v
python -m py_compile mqtt-power-action.py
bash -n scripts/ua-shutdown-on-success.sh
./dist/mqtt-power-action --help
./dist/mqtt-power-action --version
MQTT_POWER_ACTION_EXECUTABLE="$PWD/dist/mqtt-power-action" \
  python -m unittest discover -s tests -v
```

The first test command runs the unit tests and skips the five binary tests. Setting `MQTT_POWER_ACTION_EXECUTABLE` enables those tests: they remove Python from the executable's `PATH`, run a loopback-only fake MQTT broker, substitute fake sendmail/systemctl commands, check dry-run and systemd-failure handling, and verify host-library environment restoration. They do not execute real power commands or deliver external email.

The shipped configs are also safe for a local notification-helper smoke test **while their defaults remain unchanged** (`action=none`, `dry_run=true`, both `send_on_dry_run=false`):

```bash
./dist/mqtt-power-action -c configs/example-config-postfix.cfg
./dist/mqtt-power-action -c configs/example-config-smtp.cfg
```

Do not use a production config for the smoke test. These commands do not start APT or the unattended-upgrade service. Full upgrade, shutdown/reboot, and real SMTP/MQTT integration remain deployment tests.

## Published executable and checksum

The Next branch contains:

- `binaries/linux-x86_64/mqtt-power-action`: tested executable.
- `binaries/linux-x86_64/SHA256SUMS`: checksum for that executable.
- `binaries/linux-x86_64/build-info.json`: version, source/dependency digests, toolchain, platform requirements, and validation results.
- `binaries/linux-x86_64/licenses/`: bundled Python, PyInstaller, and paho notices; paho's notices are also embedded in its package metadata.

Download the executable using GitHub's **Download raw file** button, or get all files by cloning/downloading the Next branch. Browser downloads may lose the executable permission:

```bash
cd binaries/linux-x86_64
sha256sum -c SHA256SUMS
chmod +x mqtt-power-action
./mqtt-power-action --version
cd ../..
```

For a new local build, publish only after the tests pass. Copy the executable to the appropriate architecture directory, regenerate its checksum, and update `build-info.json` with the actual toolchain, source digest, and test results. Recheck the binary for personal build paths before committing. Do not copy the venv or temporary build directory into Git.

```bash
mkdir -p "binaries/linux-$(uname -m)"
install -m 0755 dist/mqtt-power-action "binaries/linux-$(uname -m)/mqtt-power-action"
(cd "binaries/linux-$(uname -m)" && sha256sum mqtt-power-action > SHA256SUMS)
deactivate
```

Pinned Python package versions do not guarantee byte-for-byte identical binaries across Python versions, operating systems, or toolchains.

## Install with the existing systemd service

The service already calls `/usr/local/bin/mqtt-power-action.py`. Keep that path so existing callers continue to work:

```bash
sudo install -m 0755 binaries/linux-x86_64/mqtt-power-action /usr/local/bin/mqtt-power-action.py
/usr/local/bin/mqtt-power-action.py --version
```

Despite the retained `.py` filename, Linux executes the native binary normally. For a build made locally, substitute `dist/mqtt-power-action` as the install source. Continue with the README's external configuration and service/timer installation. Installing the executable alone does not enable or start the service.

The helper restores the host's library search path before launching systemctl or sendmail, as required for [external programs launched from a PyInstaller bundle](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html#launching-external-programs-from-the-frozen-application). This changes only the child-process environment in frozen Linux builds; the MQTT/mail sequencing, authentication settings, failure policies, and power safety gates are preserved.
