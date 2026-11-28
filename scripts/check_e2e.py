"""End-to-end check of a built Osprey Launcher: portable data next to the app, loading saved tabs and items,
writing the YAML backup, and restoring from that backup when the data file is broken, on made-up sample data.

It runs the real app (with Qt's offscreen platform, so no window is needed) and checks each step's effect on disk.
It only touches the copy of the app and the sample files it makes in the work folder. Standard library only,
so it runs on any test machine.

Usage:
  python scripts/check_e2e.py --app <built app> [--work <new empty folder>] [--wait <seconds>]
    --app   The built app: "Osprey Launcher.exe" (Windows), "Osprey Launcher.app" (macOS) or osprey-launcher (Linux)
    --work  New or empty work folder; default is a new temporary folder
    --wait  Seconds to wait for each start of the app; default 60
"""

# Template from the tariq-project-standards skill. Keep the helpers; replace the marked section with the app's checks.
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# --- Fill in for this app ----------------------------------------------------------------------------
APP_NAME = "Osprey Launcher"
DATA_DIR = "OspreyLauncher-data"
DATA_FILE = "launcher.json"
BACKUP_FILE = "osprey-backup.yaml"
# Made-up sample data only. Targets are relative to the app's folder, as the app stores them.
SAMPLE_FILES = {
    "Samples/notes.txt": "Made-up sample notes.\n",
    "Samples/Reports/q1.txt": "Made-up report.\n",
}
SAMPLE_DATA = {
    "schema": 1,
    "theme": "dark",
    "display": {"names": True, "types": False, "size": 2},
    "starred": ["item-notes"],
    "tabs": [
        {
            "id": "tab-work",
            "name": "Work",
            "items": [
                {
                    "id": "item-notes",
                    "kind": "file",
                    "name": "notes.txt",
                    "target": "Samples/notes.txt",
                    "custom_name": "Meeting notes",
                },
                {
                    "id": "item-reports",
                    "kind": "folder",
                    "name": "Reports",
                    "target": "Samples/Reports",
                    "custom_name": None,
                },
            ],
        },
        {
            "id": "tab-web",
            "name": "Web",
            "items": [
                {
                    "id": "item-site",
                    "kind": "link",
                    "name": "example.com",
                    "target": "https://example.com",
                    "custom_name": None,
                },
            ],
        },
    ],
}
# -----------------------------------------------------------------------------------------------------

failures = []


def check(name, ok, detail=""):
    """Print PASS or FAIL for one step and remember failures."""
    print(
        ("PASS " if ok else "FAIL ")
        + name
        + (f" -- {detail}" if detail and not ok else "")
    )
    if not ok:
        failures.append(name)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def make_work_folder(path):
    """Use a new temporary folder, or the given one only if it's new or empty, so real files are never touched."""
    if path is None:
        return Path(tempfile.mkdtemp(prefix="check_e2e_")).resolve()
    work = Path(path)
    if work.exists() and any(work.iterdir()):
        sys.exit(f"Work folder must be new or empty: {work}")
    work.mkdir(parents=True, exist_ok=True)
    return work.resolve()


parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument(
    "--app", required=True, help="The built app (.exe, .app or Linux executable)"
)
parser.add_argument(
    "--work", help="New or empty work folder; default is a new temporary folder"
)
parser.add_argument(
    "--wait", type=float, default=60, help="Seconds to wait for each start of the app"
)
args = parser.parse_args()

work = make_work_folder(args.work)
print(f"Work folder: {work}")

# --- App checks: replace with this app's steps -------------------------------------------------------
source = Path(args.app).resolve()
if not source.exists():
    sys.exit(f"App not found: {source}")
app_copy = work / source.name
if source.is_dir():
    shutil.copytree(source, app_copy, symlinks=True)
else:
    shutil.copy2(source, app_copy)
if app_copy.suffix == ".app":
    exe = app_copy / "Contents" / "MacOS" / APP_NAME
else:
    exe = app_copy
for rel, text in SAMPLE_FILES.items():
    (work / rel).parent.mkdir(parents=True, exist_ok=True)
    (work / rel).write_text(text, encoding="utf-8")
samples_before = {rel: sha(work / rel) for rel in SAMPLE_FILES}
data = work / DATA_DIR
env = dict(os.environ, QT_QPA_PLATFORM="offscreen")


def start():
    return subprocess.Popen(
        [str(exe)],
        cwd=str(work),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def stop(proc):
    if proc.poll() is None:
        if os.name == "nt":  # A one-file build runs as two processes; stop both.
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                check=False,
                capture_output=True,
            )
        else:
            proc.terminate()
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(15)


def wait_for(cond, proc):
    """Wait until cond() is true or the app exits. Returns True if cond() became true."""
    end = time.time() + args.wait
    while time.time() < end:
        if cond():
            return True
        if proc.poll() is not None:
            return cond()
        time.sleep(0.5)
    return False


def items_of(d):
    return [
        (
            t["name"],
            [
                (i["id"], i["kind"], i["name"], i["target"], i.get("custom_name"))
                for i in t["items"]
            ],
        )
        for t in d["tabs"]
    ]


# Step 1: first start with saved data. The app must load it, leave it as it is and write the backup beside it.
data.mkdir()
(data / DATA_FILE).write_text(json.dumps(SAMPLE_DATA, indent=2), encoding="utf-8")
data_before = sha(data / DATA_FILE)
proc = start()
got_backup = wait_for(lambda: (data / BACKUP_FILE).exists(), proc)
time.sleep(3)  # Let the window finish starting, so a crash after loading is caught too.
check(
    "App starts and keeps running with saved data",
    proc.poll() is None,
    f"exit code {proc.returncode}",
)
stop(proc)
check("Backup is written next to the app", got_backup)
check("Data file is unchanged by loading", sha(data / DATA_FILE) == data_before)
if got_backup:
    text = (data / BACKUP_FILE).read_text(encoding="utf-8")
    for t in SAMPLE_DATA["tabs"]:
        check(f'Backup holds tab "{t["name"]}"', f"tab: {t['name']}" in text)
        for i in t["items"]:
            full = i["target"] if i["kind"] == "link" else str(work / Path(i["target"]))
            check(
                f'Backup holds {i["kind"]} "{i["name"]}" at its full location',
                full in text,
                full,
            )
    check("Backup marks the starred item", "starred_position: 1" in text)
check(
    "Sample files are unchanged",
    {rel: sha(work / rel) for rel in SAMPLE_FILES} == samples_before,
)
stray = [
    p.name for p in work.iterdir() if p.name not in {app_copy.name, DATA_DIR, "Samples"}
]
check("Nothing else is written beside the app", not stray, stray)

# Step 2: broken data file. The app must keep the broken file and restore every tab and item from the backup.
broken_bytes = b'{"tabs": [ this is not valid JSON'
(data / DATA_FILE).write_bytes(broken_bytes)
proc = start()
restored = wait_for(
    lambda: any(data.glob(DATA_FILE + ".broken-*")) and (data / DATA_FILE).exists(),
    proc,
)
time.sleep(3)
check(
    "App starts and keeps running with a broken data file",
    proc.poll() is None,
    f"exit code {proc.returncode}",
)
stop(proc)
kept = list(data.glob(DATA_FILE + ".broken-*"))
check(
    "Broken data file is kept, byte for byte",
    len(kept) == 1 and kept[0].read_bytes() == broken_bytes,
)
try:
    new = json.loads((data / DATA_FILE).read_text(encoding="utf-8"))
except (OSError, ValueError) as e:
    new = None
    check("Restored data file is valid JSON", False, e)
if new is not None:
    # IDs are new after a restore, so compare everything else.
    want = [(t, [x[1:] for x in its]) for t, its in items_of(SAMPLE_DATA)]
    got = [(t, [x[1:] for x in its]) for t, its in items_of(new)]
    check(
        "Every tab and item is restored in order, with custom names", got == want, got
    )
    starred = [
        i["name"]
        for t in new["tabs"]
        for i in t["items"]
        if i["id"] in new.get("starred", [])
    ]
    check("Starred item is restored", starred == ["notes.txt"], starred)
check(
    "Sample files are still unchanged",
    {rel: sha(work / rel) for rel in SAMPLE_FILES} == samples_before,
)

# Step 3: first start with no data. The app must create its data folder next to itself.
shutil.rmtree(data)
proc = start()
made = wait_for(lambda: data.is_dir(), proc)
time.sleep(3)
check(
    "App starts and keeps running with no data",
    proc.poll() is None,
    f"exit code {proc.returncode}",
)
stop(proc)
check("Data folder is created next to the app", made)
# -----------------------------------------------------------------------------------------------------

print(f"RESULT: {'FAIL' if failures else 'PASS'} ({len(failures)} failed)")
sys.exit(1 if failures else 0)
