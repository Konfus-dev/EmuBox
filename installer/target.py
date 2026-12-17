"""The Batocera data folder we install into, and the few files of it we edit.

Inside Batocera it is /userdata; from another PC it is wherever the drive's
SHARE partition is mounted. Everything EmuBox installs lives here, which
is the part Batocera's own updates leave alone.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import quoteattr

LIVE_ROOT = Path("/userdata")
# The drive to use when there is more than one: the filesystem id of its SHARE partition.
# Set with `batocera-drive --main`. One line; a '#' starts a comment.
MAIN_DRIVE_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "emubox" / "main-drive"
MOUNT_PARENTS = ("/run/media", "/media", "/mnt")
MANIFEST = "system/emubox/installed.json"
OLD_MANIFESTS = ["system/retrobox/installed.json"]   # from when the project was called RetroBox


@dataclass
class Drive:
    """A Batocera data partition this PC can see, or a plain folder that holds Batocera's data."""
    path: Path | None          # where it is mounted; None while it is not
    device: str = ""           # /dev/nvme0n1p7; empty for a folder that is not a partition
    uuid: str = ""
    size: str = ""
    removable: bool = False

    @property
    def internal(self) -> bool:
        return bool(self.device) and not self.removable

    def describe(self, main: bool = False) -> str:
        if not self.device:
            words = f"Folder {self.path}"
        else:
            kind = "USB / removable drive" if self.removable else "This PC's own disk"
            words = f"{kind} ({Path(self.device).name}, {self.size})"
            words += f", at {self.path}" if self.path else ", not opened yet"
        return words + ("  <- main" if main else "")

    def mount(self) -> Path:
        """Open the partition (the desktop's way, so it may ask for a password) and return the folder."""
        if self.path:
            return self.path
        subprocess.run(["udisksctl", "mount", "--block-device", self.device], capture_output=True, text=True)
        for found in partitions():
            if found["path"] == self.device and found["mounts"]:
                self.path = Path(found["mounts"][0])
                return self.path
        raise OSError(f"Could not open {self.device}.")


def partitions() -> list[dict]:
    """Every partition lsblk knows: path, uuid, label, fstype, size, removable, mount points."""
    try:
        listed = json.loads(subprocess.run(
            ["lsblk", "-J", "-o", "PATH,UUID,LABEL,FSTYPE,SIZE,RM,MOUNTPOINTS"],
            capture_output=True, text=True).stdout)
    except (OSError, ValueError):
        return []
    found, queue = [], [(device, False) for device in listed.get("blockdevices", [])]
    while queue:
        device, parent_removable = queue.pop()
        removable = bool(device.get("rm")) or parent_removable
        found.append({"path": device.get("path") or "", "uuid": device.get("uuid") or "",
                      "label": device.get("label") or "", "fstype": device.get("fstype") or "",
                      "size": device.get("size") or "", "removable": removable,
                      "mounts": [m for m in device.get("mountpoints") or [] if m]})
        queue += [(child, removable) for child in device.get("children", [])]
    return found


# Batocera finds its data partition by this label. Renamed (it happened once, to "GAMES"), it
# took the partition for a second drive: it merged /userdata over it, moved every game into
# .roms_base and wrote mergerfs.roms into batocera-boot.conf, and the menus showed no games.
# EmuBox never renames or relabels anything; it refuses to work on a data partition so labelled.
DATA_LABEL = "SHARE"


def backing_partition(folder: Path, parts: list[dict] | None = None) -> dict | None:
    """The partition mounted exactly at this folder (the drive itself, not a folder inside one);
    None for a plain folder or when lsblk cannot say."""
    try:
        folder = Path(folder).resolve()
    except OSError:
        return None
    for part in partitions() if parts is None else parts:
        if any(Path(m).resolve() == folder for m in part["mounts"]):
            return part
    return None


def label_problem(folder: Path, parts: list[dict] | None = None) -> str:
    """Why this Batocera data folder must not be used, when its partition is not labelled SHARE;
    '' when it is fine, or a plain folder whose label cannot be seen."""
    part = backing_partition(folder, parts)
    if part is None or part["label"] == DATA_LABEL:
        return ""
    label = f"labelled {part['label']}" if part["label"] else "without a label"
    return (f"{part['path']} holds Batocera's data but is {label}, not {DATA_LABEL}. Batocera then takes it for "
            f"a second drive and moves every game out of sight (into .roms_base). Nothing was changed. "
            f"Its label has to be {DATA_LABEL} again before EmuBox works on it.")


def device_bytes(device: str) -> int:
    """The size the kernel gives a disk or partition, in bytes; 0 when it cannot be told."""
    try:
        listed = subprocess.run(["lsblk", "-bdno", "SIZE", device], capture_output=True, text=True).stdout
        return int(listed.split()[0])
    except (OSError, ValueError, IndexError):
        return 0


def size_problem(folder: Path, parts: list[dict] | None = None) -> str:
    """Why the drive's sizes cannot be trusted, or ''. A filesystem larger than its partition, or a
    partition reaching past the end of its disk, means writes land where there is nothing (a drive
    copied from a larger one, or a fake-capacity stick, which nearly cost data once): files then
    come back damaged. Whether a stick only pretends to be large cannot be told without writing it
    full; this catches the cases where the numbers disagree."""
    part = backing_partition(folder, parts)
    if part is None:
        return ""
    part_bytes = device_bytes(part["path"])
    try:
        info = os.statvfs(folder)
        fs_bytes = info.f_blocks * info.f_frsize
    except OSError:
        fs_bytes = 0
    if part_bytes and fs_bytes > part_bytes * 1.01:
        return (f"The filesystem on {part['path']} says it is {fs_bytes // 2**20} MB, but the partition is only "
                f"{part_bytes // 2**20} MB: what is written past the end is lost.")
    disk = subprocess.run(["lsblk", "-no", "PKNAME", part["path"]], capture_output=True, text=True).stdout.split() \
        if part["path"] else []
    disk_bytes = device_bytes(f"/dev/{disk[0]}") if disk else 0
    if disk_bytes and part_bytes > disk_bytes:
        return (f"{part['path']} is {part_bytes // 2**20} MB, more than its whole disk ({disk_bytes // 2**20} MB): "
                f"what is written past the end is lost.")
    return ""


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def verified_copy(source: Path, destination: Path) -> None:
    """Copy a file so that nothing is lost on the way: it is written beside the destination under a
    temporary name, flushed to the drive and read back from it (not from memory: a drive that only
    pretends to be large hands back other data), and only when size and checksum match the
    original does it take the destination's place. Until then a file already there is untouched,
    and the source is only ever read. Raises OSError when the copy does not check out."""
    source, destination = Path(source), Path(destination)
    part = destination.with_name(f".{destination.name}.emubox-part")
    digest, size = hashlib.sha256(), 0
    try:
        with open(source, "rb") as reading, open(part, "wb") as writing:
            while chunk := reading.read(1 << 20):
                digest.update(chunk)
                size += len(chunk)
                writing.write(chunk)
            writing.flush()
            os.fsync(writing.fileno())
            if hasattr(os, "posix_fadvise"):   # forget the cached copy, so it is read back from the drive
                os.posix_fadvise(writing.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        if part.stat().st_size != size or _sha256_of(part) != digest.hexdigest():
            raise OSError(f"{destination.name}: the copy did not match the original (the drive may be failing); "
                          "nothing was replaced")
        try:
            shutil.copystat(source, part)       # its date, as a plain copy keeps it
        except OSError:
            pass
        os.replace(part, destination)
    finally:
        part.unlink(missing_ok=True)


def main_drive() -> str:
    """The filesystem id set as the main drive, or ''."""
    try:
        text = MAIN_DRIVE_FILE.read_text()
    except OSError:
        return ""
    return next((line.split("#")[0].strip() for line in text.splitlines() if line.split("#")[0].strip()), "")


def set_main_drive(uuid: str) -> None:
    if not uuid:
        MAIN_DRIVE_FILE.unlink(missing_ok=True)
        return
    MAIN_DRIVE_FILE.parent.mkdir(parents=True, exist_ok=True)
    MAIN_DRIVE_FILE.write_text(f"{uuid}  # filesystem id of the Batocera drive EmuBox uses first\n")


def drives() -> list[Drive]:
    """Batocera drives this PC can see, the main one first, then this PC's own disks, then the rest.

    Mounted folders that hold Batocera's data count, and so do partitions labelled SHARE
    that are not mounted yet (an internal disk is not opened on its own)."""
    parts = partitions()
    found: list[Drive] = []
    for part in parts:
        mounted = next((Path(m) for m in part["mounts"] if Target.looks_right(Path(m))), None)
        if mounted or (part["label"] == "SHARE" and not part["mounts"] and part["fstype"].startswith("ext")):
            found.append(Drive(mounted, part["path"], part["uuid"], part["size"], part["removable"]))
    known = {d.path for d in found if d.path}
    for parent in MOUNT_PARENTS:   # folders lsblk does not know (a network share, say)
        for pattern in ("*", "*/*"):
            for folder in sorted(Path(parent).glob(pattern)):
                if Target.looks_right(folder) and folder.resolve() not in {k.resolve() for k in known}:
                    found.append(Drive(folder))
                    known.add(folder)
    main = main_drive()
    return sorted(found, key=lambda d: (d.uuid != main or not main, not d.internal, d.device, str(d.path)))


class Target:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self._owner_cache: dict[Path, tuple[int, int]] = {}

    # --- finding it ---------------------------------------------------------------

    @staticmethod
    def looks_right(path: Path) -> bool:
        return (path / "system" / "batocera.conf").is_file() and (path / "roms").is_dir()

    @classmethod
    def find(cls) -> list[Path]:
        """Batocera data folders on this machine: /userdata itself, or mounted drives."""
        if cls.looks_right(LIVE_ROOT):
            return [LIVE_ROOT]
        found = [Path(line) for line in cls._mount_points() if cls.looks_right(Path(line))]   # any disk, USB or internal
        for parent in MOUNT_PARENTS:
            for pattern in ("*", "*/*"):
                found += [p for p in sorted(Path(parent).glob(pattern)) if cls.looks_right(p)]
        return list(dict.fromkeys(found))

    @staticmethod
    def _mount_points() -> list[str]:
        try:
            listed = subprocess.run(["lsblk", "-rno", "MOUNTPOINT"], capture_output=True, text=True).stdout
        except OSError:
            return []
        return [line.replace("\\x20", " ") for line in listed.splitlines() if line.startswith("/") and line != "/"]

    @property
    def live(self) -> bool:
        """True when we are running on Batocera itself, not preparing a drive."""
        return self.root == LIVE_ROOT and Path("/usr/bin/batocera-info").exists()

    def writable(self) -> bool:
        return os.access(self.root / "system", os.W_OK) and os.access(self.root / "roms", os.W_OK)

    def free_bytes(self) -> int:
        return shutil.disk_usage(self.root).free

    # --- files ----------------------------------------------------------------------

    def path(self, relative: str) -> Path:
        full = (self.root / relative).resolve()
        if full != self.root and self.root not in full.parents:
            raise ValueError(f"{relative} is outside the Batocera folder")
        return full

    def _adopt(self, path: Path) -> None:
        """Give a new file the owner of the folder it joined (drives are often not root's)."""
        if os.geteuid() != 0:
            return
        parent = path.parent
        if parent not in self._owner_cache:
            info = parent.stat()
            self._owner_cache[parent] = (info.st_uid, info.st_gid)
        os.chown(path, *self._owner_cache[parent])

    def make_dir(self, path: Path) -> None:
        missing = []
        while not path.exists():
            missing.append(path)
            path = path.parent
        for folder in reversed(missing):
            folder.mkdir()
            self._adopt(folder)

    def copy_file(self, source: Path, relative: str, mode: int | None = None) -> str:
        """Copy one file in. Returns the relative path, for the record of what we installed."""
        destination = self.path(relative)
        self.make_dir(destination.parent)
        shutil.copyfile(source, destination)
        os.chmod(destination, mode if mode is not None else 0o644)
        self._adopt(destination)
        return relative

    def copy_verified(self, source: Path, relative: str) -> str:
        """Copy one of your files in (a game, a BIOS file): checked before it replaces anything."""
        destination = self.path(relative)
        self.make_dir(destination.parent)
        verified_copy(source, destination)
        os.chmod(destination, 0o644)
        self._adopt(destination)
        return relative

    def copy(self, source: Path, relative: str, mode: int | None = None) -> list[str]:
        """Copy a file or a whole folder in."""
        if source.is_file():
            return [self.copy_file(source, relative, mode)]
        written = []
        for item in sorted(source.rglob("*")):
            if item.is_file() and "__pycache__" not in item.parts:
                written.append(self.copy_file(item, f"{relative}/{item.relative_to(source).as_posix()}", mode))
        return written

    def write_text(self, relative: str, text: str, mode: int = 0o644) -> str:
        destination = self.path(relative)
        self.make_dir(destination.parent)
        destination.write_text(text)
        os.chmod(destination, mode)
        self._adopt(destination)
        return relative

    # Folders that hold what a person cannot get back (games, saves, BIOS files, their own media),
    # and the drive itself: never removed whole, whatever a component's record says.
    PROTECTED = ("roms", "saves", "bios", "system", "music", "screenshots", "recordings", "themes",
                 "splash", "cheats", "decorations", "kodi", "library", "shaders", "patches")

    def protected(self, path: Path) -> bool:
        """Is this the drive itself, one of the PROTECTED folders, a whole system's games folder
        (roms/<system>), or a folder that holds one of them?"""
        keep = [self.root] + [self.root / name for name in self.PROTECTED]
        if (self.root / "roms").is_dir():
            keep += [p for p in (self.root / "roms").iterdir() if p.is_dir()]
        return any(path == k or path in k.parents for k in keep)

    def remove(self, relative: str) -> bool:
        path = self.path(relative)
        if path.is_dir() and not path.is_symlink() and self.protected(path):
            raise ValueError(f"refusing to remove {relative or 'the whole drive'}: it holds games or other things of yours")
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
        else:
            return False
        return True

    # --- batocera.conf ----------------------------------------------------------------

    @property
    def _conf(self) -> Path:
        return self.root / "system" / "batocera.conf"

    def conf_get(self, key: str) -> str | None:
        value = None
        for line in self._conf.read_text().splitlines():
            if line.startswith(f"{key}="):
                value = line.split("=", 1)[1]   # the last one wins, as in Batocera
        return value

    def conf_set(self, key: str, value: str) -> None:
        lines = self._conf.read_text().splitlines()
        seen = False
        for index, line in enumerate(lines):
            if line.startswith(f"{key}="):
                lines[index] = f"{key}={value}"
                seen = True
        if not seen:
            lines.append(f"{key}={value}")
        self._conf.write_text("\n".join(lines) + "\n")

    def services(self) -> list[str]:
        return (self.conf_get("system.services") or "").split()

    def enable_service(self, name: str) -> None:
        """Switch a service on, as Main menu > System Settings > Services would."""
        if name not in self.services():
            self.conf_set("system.services", " ".join([*self.services(), name]))
        if self.live:
            subprocess.run(["batocera-services", "start", name], check=False)

    def disable_service(self, name: str) -> None:
        if name in self.services():
            if self.live:
                subprocess.run(["batocera-services", "stop", name], check=False)
            self.conf_set("system.services", " ".join(s for s in self.services() if s != name))

    # --- EmulationStation settings ------------------------------------------------------

    def es_get(self, name: str) -> str | None:
        """A setting of the menu program as it is now, or None when it is not set."""
        path = self.path("system/configs/emulationstation/es_settings.cfg")
        try:
            config = ElementTree.fromstring(path.read_text())
        except (OSError, ElementTree.ParseError):
            return None
        for item in config:
            if item.get("name") == name:
                return item.get("value")
        return None

    def es_setting(self, name: str, value: str | bool | int) -> None:
        """Set a setting of the menu program (the theme, the scraper account...)."""
        path = self.path("system/configs/emulationstation/es_settings.cfg")
        kind = "bool" if isinstance(value, bool) else "int" if isinstance(value, int) else "string"
        shown = str(value).lower() if isinstance(value, bool) else str(value)
        line = f"\t<{kind} name={quoteattr(name)} value={quoteattr(shown)} />"
        if path.exists():
            text = path.read_text()
        else:
            self.make_dir(path.parent)
            text = '<?xml version="1.0"?>\n<config>\n</config>\n'
        pattern = re.compile(rf'^[ \t]*<\w+ name="{re.escape(name)}" .*$', re.MULTILINE)
        if pattern.search(text):
            text = pattern.sub(lambda _: line, text)
        else:
            text = text.replace("</config>", f"{line}\n</config>")
        path.write_text(text)
        self._adopt(path)

    # --- our own record of what is installed ----------------------------------------------

    def manifest(self) -> dict:
        path = self.path(MANIFEST)
        return json.loads(path.read_text()) if path.exists() else {"components": {}}

    def save_manifest(self, manifest: dict) -> None:
        self.write_text(MANIFEST, json.dumps(manifest, indent=2, sort_keys=True) + "\n")
