"""Installer tests: run against a pretend Batocera drive in a temporary folder.

    python3 -m unittest discover tests
"""
import os
os.environ["EMUBOX_OFFLINE"] = "1"   # no icons fetched from the network while testing
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from installer import cli, components  # noqa: E402
from installer.fetch import without_secrets  # noqa: E402
from installer.library import Library  # noqa: E402
from installer.prompts import parse_numbers  # noqa: E402
from installer import target as target_module  # noqa: E402
from installer.target import Target  # noqa: E402


os.environ["EMUBOX_DOWNLOAD_LATER"] = "1"   # the tests never fetch programs from Flathub
os.environ["EMUBOX_SOUNDS"] = "none"        # nor pick up sound sets that happen to sit beside the repository
COMPONENT_QUESTIONS = 15   # asked on a PC without the OMEN lights or the IQUNIX keyboard


def make_drive(root: Path) -> Target:
    (root / "system").mkdir(parents=True)
    (root / "roms" / "ports").mkdir(parents=True)
    (root / "system" / "batocera.conf").write_text("audio.volume=45\nsystem.services=old_one console_apps\n")
    return Target(root)


def make_file(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def run(drive: Path, *args: str, answers: str = "") -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch("sys.stdin", io.StringIO(answers)), mock.patch("sys.stdout", out), \
            mock.patch.object(cli.Host, "usb_devices", return_value=set()), \
            mock.patch.object(cli.Host, "paired_bluetooth_devices", return_value=[]):
        code = cli.main(["--target", str(drive), *args])
    return code, out.getvalue()


class Drive(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "SHARE"
        self.target = make_drive(self.root)


class TargetTests(Drive):
    def test_conf_set_replaces_or_adds(self):
        self.target.conf_set("audio.volume", "60")
        self.target.conf_set("nes.rewind", "1")
        self.assertEqual(self.target.conf_get("audio.volume"), "60")
        self.assertEqual(self.target.conf_get("nes.rewind"), "1")

    def test_services_are_added_once_and_removed(self):
        self.target.enable_service("emubox")
        self.target.enable_service("emubox")
        self.assertEqual(self.target.services(), ["old_one", "console_apps", "emubox"])
        self.target.disable_service("console_apps")
        self.assertEqual(self.target.services(), ["old_one", "emubox"])

    def test_es_setting_is_created_then_replaced(self):
        self.target.es_setting("ThemeSet", "one")
        self.target.es_setting("ThemeSet", "two")
        text = (self.root / "system/configs/emulationstation/es_settings.cfg").read_text()
        self.assertEqual(text.count("ThemeSet"), 1)
        self.assertIn('value="two"', text)

    def test_paths_cannot_leave_the_drive(self):
        with self.assertRaises(ValueError):
            self.target.path("../outside")


class ComponentTests(Drive):
    def test_every_component_file_exists(self):
        for component in components.discover(REPO).values():
            for item in component.spec.get("files", []):
                self.assertTrue((component.folder / item["from"]).exists(), f"{component.id}: {item['from']}")
            for port in component.spec.get("ports", []):
                for key in ("script", "image"):
                    if key in port:
                        self.assertTrue((component.folder / port[key]).exists(), f"{component.id}: {port[key]}")

    def test_apps_pull_in_the_console_tools(self):
        everything = components.discover(REPO)
        self.assertEqual(components.with_requirements(["discord"], everything),
                         ["console", "discord", "browser", "claude", "files", "terminal"])   # the last four come with the console tools

    def test_install_everything_then_remove_an_app(self):
        code, out = run(self.root, "--yes", "--with", "look,discord,apple-music,rom-patcher,tweaks,store,vault")
        self.assertEqual(code, 0, out)
        for path in ("themes/emubox/theme.xml", "system/emubox/bin/emubox-app", "system/emubox/lib/pad.py",
                     "system/emubox/apps/discord/app.json", "roms/apps/Discord.sh", "roms/apps/images/Apple Music.png", "system/configs/emulationstation/es_systems_apps.cfg",
                     "system/services/emubox", "system/emubox/tools/apply-patches.py",
                     "roms/store/Games/Steam.sh", "roms/store/images/Free Games.png", "roms/store/Games/Vault.sh", "roms/store/Games/itch.io.sh",
                     "roms/store/Apps/Flathub.sh", "roms/store/images/itch.io.png",
                     "system/emubox/bin/vault", "system/emubox/lib/vault.py", "system/emubox/lib/webview.py", "system/emubox/lib/webnav.js", "system/emubox/apps/heroic/app.json",
                     "system/configs/emulationstation/es_systems_store.cfg"):
            self.assertTrue((self.root / path).is_file(), path)
        self.assertIn("emubox-app open discord --wait", (self.root / "roms/apps/Discord.sh").read_text())
        self.assertEqual(self.target.services(), ["old_one", "emubox", "rom_patcher", "tidy_folders"])
        entries = (self.root / "system/configs/emulationstation/es_features_emubox.cfg").read_text()
        self.assertIn('submenu="MENU SOUNDS"', entries)     # EmuBox's settings are in Batocera's menu from the first start
        self.assertEqual(self.target.conf_get("global.shaderset"), "zfast")
        self.assertEqual((self.root / "roms/apps/gamelist.xml").read_text().count("<game>"), 6)   # two chosen, and Browser, Claude, Files and Terminal
        self.assertEqual((self.root / "roms/store/gamelist.xml").read_text().count("<game>"), 6)
        store = (self.root / "roms/store/gamelist.xml").read_text()                 # its two folders have pictures and words
        self.assertEqual((store.count("<folder>"), "<path>./Games</path>" in store), (2, True))
        self.assertTrue((self.root / "roms/store/images/Apps.png").is_file())
        self.assertIn('name="store.FolderViewMode" value="always"', self.target.path("system/configs/emulationstation/es_settings.cfg").read_text())

        code, out = run(self.root, "--remove", "discord")
        self.assertEqual(code, 0, out)
        self.assertFalse((self.root / "roms/apps/Discord.sh").exists())
        self.assertFalse((self.root / "system/emubox/apps/discord").exists())
        self.assertTrue((self.root / "system/emubox/bin/emubox-app").exists())   # Apple Music still needs it
        menu = self.root / "system/configs/controlcenter/controlcenter.xml"   # as built on Batocera at boot
        make_file(menu).write_text("<features><!-- emubox apps --></features>")
        code, out = run(self.root, "--remove", "apple-music", "store", "vault")
        self.assertFalse((self.root / "roms/store/Games/Steam.sh").exists())
        self.assertFalse((self.root / "roms/store/Games").exists())      # an emptied sub-section goes too
        self.assertFalse((self.root / "system/emubox/bin").exists())
        self.assertFalse(menu.exists())
        self.assertNotIn("emubox", self.target.services())

    def test_a_drive_installed_under_the_old_name_is_moved_over(self):
        old = {
            "sources": {"games": "/somewhere/games"},
            "components": {
                "look": {"title": "Xbox-style look", "files": ["themes/retrobox/theme.xml"], "services": [], "ports": []},
                "console": {"title": "Console tools", "services": ["retrobox"], "ports": [],
                            "files": ["system/retrobox/bin/retrobox-app", "system/services/retrobox"],
                            "generated": [{"path": "system/configs/controlcenter/controlcenter.xml",
                                           "contains": "<!-- retrobox apps -->"}]},
                "discord": {"title": "Discord", "services": [], "ports": ["Discord"],
                            "files": ["system/retrobox/apps/discord/app.json", "roms/ports/Discord.sh"]},
            },
        }
        for entry in old["components"].values():
            for file in entry["files"]:
                make_file(self.root / file).write_text("old")
        make_file(self.root / "system/retrobox/installed.json").write_text(json.dumps(old))
        make_file(self.root / "system/configs/controlcenter/controlcenter.xml").write_text("<!-- retrobox apps -->")
        make_file(self.root / "roms/ports/My Own Port.sh").write_text("mine")
        self.target.enable_service("retrobox")

        code, out = run(self.root, "--yes", "--with", "look")
        self.assertEqual(code, 0, out)
        self.assertIn("Taken off: Console tools, Discord, Xbox-style look", out)
        self.assertIn("no longer installed: Console tools, Discord", out)
        for gone in ("system/retrobox", "themes/retrobox", "system/services/retrobox", "roms/ports/Discord.sh",
                     "system/configs/controlcenter/controlcenter.xml"):
            self.assertFalse((self.root / gone).exists(), gone)
        self.assertNotIn("retrobox", self.target.services())
        self.assertTrue((self.root / "themes/emubox/theme.xml").is_file())
        self.assertTrue((self.root / "roms/ports/My Own Port.sh").is_file())
        manifest = self.target.manifest()
        self.assertEqual((list(manifest["components"]), manifest["sources"]), (["look"], {"games": "/somewhere/games"}))

    def test_a_program_an_app_no_longer_uses_is_taken_off_the_drive(self):
        from installer import flatpak
        make_file(self.root / "saves/flatpak/binaries/app/com.example.Old/current/active/metadata")
        calls = []

        def run(command, env=None, check=False):
            calls.append((command[1:], env.get("FLATPAK_USER_DIR")))
            return mock.Mock(returncode=0)

        with mock.patch.object(flatpak.shutil, "which", return_value="/usr/bin/flatpak"):
            gone = flatpak.retire(self.target, ["com.example.Old", "com.example.NeverThere"], lambda _words: None, run)
        self.assertEqual(gone, ["com.example.Old"])
        self.assertEqual(calls, [(["uninstall", "--user", "-y", "--noninteractive", "com.example.Old"],
                                  str(self.root / "saves/flatpak/binaries"))])     # on the drive, not on this PC

    def test_an_apps_program_is_fetched_onto_the_drive_with_batoceras_driver(self):
        from installer import flatpak
        refs = self.root / "saves/flatpak/binaries/repo/refs/remotes/flathub/runtime"
        (refs / "org.freedesktop.Platform.GL.nvidia-590-48-01/x86_64/1.4").mkdir(parents=True)
        (refs / "org.freedesktop.Platform.GL.default/x86_64/25.08").mkdir(parents=True)
        self.assertEqual(flatpak.wanted_drivers(self.target), [("nvidia-590-48-01", "1.4")])
        calls, said = [], []

        def run(command, env, check):
            calls.append((command[1:], env.get("FLATPAK_USER_DIR"), env.get("FLATPAK_GL_DRIVERS")))
            if command[-1] == "com.example.Works":
                make_file(self.root / "saves/flatpak/binaries/app/com.example.Works/current/active/metadata").write_text(
                    "[Application]\nruntime=org.example.Platform/x86_64/1\n")
            return mock.Mock(returncode=0 if command[-1] != "com.example.Fails" else 1)

        with mock.patch.object(flatpak.shutil, "which", return_value="/usr/bin/flatpak"), \
             mock.patch.object(flatpak.shutil, "disk_usage", return_value=mock.Mock(free=50 * 1024 ** 3)):
            done = flatpak.preinstall(self.target, ["com.example.Works", "com.example.Fails"], said.append, run)
            self.assertEqual(done, ["com.example.Works"])
            self.assertEqual(calls[0][0], ["remote-add", "--user", "--if-not-exists", "flathub", flatpak.FLATHUB])
            self.assertEqual(calls[1][0][-1], "runtime/org.freedesktop.Platform.GL.nvidia-590-48-01/x86_64/1.4")
            self.assertEqual(calls[2], (["install", "--user", "-y", "--noninteractive", "flathub", "com.example.Works"],
                                        str(self.root / "saves/flatpak/binaries"), "nvidia-590-48-01:default"))
            self.assertTrue(any("first time it is opened" in line for line in said))
            self.assertEqual(calls[-2][0][-1], "runtime/org.example.Platform/x86_64/1")   # asked for by name
            self.assertEqual(calls[-1][0], ["update", "--user", "-y", "--noninteractive"])   # drivers and the rest
            # flatpak forgets a driver it removed; the note beside the programs does not
            import shutil as real_shutil
            real_shutil.rmtree(refs / "org.freedesktop.Platform.GL.nvidia-590-48-01")
            self.assertEqual(flatpak.wanted_drivers(self.target), [("nvidia-590-48-01", "1.4")])
        with mock.patch.object(flatpak.shutil, "which", return_value=None):
            self.assertEqual(flatpak.preinstall(self.target, ["com.example.Other"], said.append, run), [])

    def test_your_own_sound_sets_are_copied_and_named_files_decide_what_does_what(self):
        with tempfile.TemporaryDirectory() as folder:
            mine = Path(folder) / "Sounds"
            make_file(mine / "My Set" / "select.wav")
            make_file(mine / "My Set" / "boot.wav")
            make_file(mine / "My Set" / "notes.txt")
            (mine / "Empty").mkdir()
            films = []

            def make_film(sound, out):
                films.append(sound.name)
                out.write_text("film")
                return True
            self.assertEqual(cli.copy_sound_sets(self.target, mine, make_film=make_film), [])   # nothing there to play them yet
            make_file(self.root / "system/emubox/lib/menusounds.py")
            self.assertEqual(cli.copy_sound_sets(self.target, mine, make_film=make_film), ["My Set"])
            on_drive = self.root / "system/configs/emubox/sounds/My Set"
            self.assertEqual(sorted(p.name for p in on_drive.iterdir()), ["boot.mp4", "select.wav"])   # the film is made from boot.wav
            cli.copy_sound_sets(self.target, mine, make_film=make_film)
            self.assertEqual(films, ["boot.wav"])                         # and not made again while the sound is unchanged
            said = []
            (on_drive / "boot.mp4").unlink()
            cli.copy_sound_sets(self.target, mine, said.append, make_film=lambda sound, out: False)
            self.assertIn("keeps EmuBox's own film", said[-1])

    def test_a_setup_file_answers_everything(self):
        with tempfile.TemporaryDirectory() as folder:
            make_file(Path(folder) / "mine/Arcade/select.wav")
            setup = Path(folder) / "setups/me.json"
            make_file(setup).write_text(json.dumps({
                "with": ["discord", "store", "vault"], "sounds": "../mine", "download_later": True,
                "vault_pages": [{"name": "Indie", "url": "https://itch.io/games/free"}]}))
            for _ in range(2):   # a second run adds nothing twice
                code, out = run(self.root, "--setup", str(setup))
                self.assertEqual(code, 0, out)
            self.assertTrue((self.root / "roms/apps/Discord.sh").is_file())
            self.assertFalse((self.root / "roms/apps/Apple Music.sh").exists())
            self.assertTrue((self.root / "system/configs/emubox/sounds/Arcade/select.wav").is_file())   # relative to the file
            pages = json.loads((self.root / "system/vault/vault.json").read_text())["pages"]
            self.assertEqual(pages, [{"name": "Indie", "url": "https://itch.io/games/free"}])
            setup.write_text(json.dumps({"with": ["discord"], "sounds": "../moved-away", "download_later": True}))
            code, out = run(self.root, "--setup", str(setup))   # a folder that is not on this PC is no reason to stop
            self.assertEqual(code, 0, out)
            self.assertIn("moved-away is not here; left out", out)
            # A library the file does not mention is asked for, and the answer kept in the file.
            make_file(Path(folder) / "bios/psx/scph5501.bin")
            setup.write_text(json.dumps({"with": ["discord"], "download_later": True}))
            code, out = run(self.root, "--setup", str(setup), answers=f"/no/such/place\n{folder}/bios\n\n")
            self.assertEqual(code, 0, out)
            self.assertIn("/no/such/place is not a folder", out)
            self.assertTrue((self.root / "bios/scph5501.bin").is_file())
            self.assertEqual((json.loads(setup.read_text())["bios"], json.loads(setup.read_text())["games"]), (f"{folder}/bios", ""))
            code, out = run(self.root, "--setup", str(setup))            # nothing left to ask
            self.assertEqual(code, 0, out)
            self.assertNotIn("Where are they?", out)
            setup.write_text('{"wiht": []}')
            code, out = run(self.root, "--setup", str(setup))
            self.assertEqual(code, 1)
            self.assertIn("not understood: wiht", out)

    def test_the_chosen_sets_film_is_put_in_place_at_install(self):
        from installer import cli
        make_file(self.root / "splash/emubox.mp4").write_bytes(b"emubox's own")
        make_file(self.root / "system/emubox/splash/emubox.mp4").write_bytes(b"emubox's own")
        make_file(self.root / "system/configs/emubox/sounds/OG Xbox/boot.mp4").write_bytes(b"the set's own")
        make_file(self.root / "system/configs/emubox/sounds/Other/select.wav")
        self.assertTrue(cli.put_start_up_film(self.target))         # nothing chosen: the Xbox set
        self.assertEqual((self.root / "splash/emubox.mp4").read_bytes(), b"the set's own")
        make_file(self.root / "system/configs/emubox/settings.conf").write_text("ui.sound_set=EmuBox\n")
        self.assertTrue(cli.put_start_up_film(self.target))         # EmuBox's own chosen: back it goes
        self.assertEqual((self.root / "splash/emubox.mp4").read_bytes(), b"emubox's own")

    def test_the_installer_asks_for_your_sounds_and_remembers_the_folder(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict("os.environ", {"EMUBOX_SOUNDS": ""}), \
             mock.patch.object(cli, "SOUNDS_BESIDE", Path(folder) / "nowhere"):
            make_file(Path(folder) / "mine" / "Arcade" / "scroll.wav")
            # look n, apple-music n, discord y, seven more n, bios n, games n, sounds y + folder, go ahead y
            code, out = run(self.root, answers="n\nn\ny\n" + "n\n" * 12 + "n\nn\ny\n" + f"{folder}/mine\ny\n")
            self.assertEqual(code, 0, out)
            self.assertIn("scroll.wav", out)      # the names are explained when asked
            self.assertIn("Arcade", out)
            self.assertTrue((self.root / "system/configs/emubox/sounds/Arcade/scroll.wav").is_file())
            self.assertEqual(self.target.manifest()["sources"]["sounds"], f"{folder}/mine")
            code, out = run(self.root, "--yes", "--with", "discord")      # next time it is used without asking
            self.assertIn("Arcade", out)

    def test_the_test_vms_pad_layout_is_taken_off_real_drives(self):
        # It made every face button of the real pad wrong (Batocera falls back to a name match);
        # it is added at start-up inside the VM only (lib/vmpads.py).
        file = self.root / "system/configs/emulationstation/es_input.cfg"
        run(self.root, "--yes", "--with", "discord")
        self.assertFalse(file.exists() and "220b000023050000" in file.read_text())
        old = (self.repo_vmpads().with_layout(
            '<?xml version="1.0"?>\n<inputList>\n\t<inputConfig deviceName="Mine" deviceGUID="abc" />\n</inputList>\n'))
        file.write_text(old)
        run(self.root, "--yes", "--with", "discord")
        text = file.read_text()
        self.assertIn('deviceName="Mine"', text)                 # yours stay
        self.assertNotIn("220b000023050000", text)
        import xml.etree.ElementTree as ET
        self.assertEqual(len(ET.fromstring(text)), 1)

    def test_frontend_music_becomes_emuboxs_music_switch_once(self):
        es = self.root / "system/configs/emulationstation/es_settings.cfg"
        run(self.root, "--yes", "--with", "discord")
        self.assertIn('name="audio.bgmusic" value="true"', es.read_text())   # was forced off before
        text = es.read_text().replace('name="audio.bgmusic" value="true"', 'name="audio.bgmusic" value="false"')
        es.write_text(text)                                                  # you turn it off
        run(self.root, "--yes", "--with", "discord")
        self.assertIn('name="audio.bgmusic" value="false"', es.read_text())  # and it stays off

    def test_starting_choices_are_set_once_and_your_changes_stay(self):
        es = self.root / "system/configs/emulationstation/es_settings.cfg"
        conf = self.root / "system/batocera.conf"
        run(self.root, "--yes", "--with", "look,tweaks")
        self.assertIn('name="EnableSounds" value="true"', es.read_text())
        self.assertIn("global.autosave=1", conf.read_text())
        es.write_text(es.read_text().replace('name="EnableSounds" value="true"', 'name="EnableSounds" value="false"'))
        conf.write_text(conf.read_text().replace("global.autosave=1", "global.autosave=0"))
        run(self.root, "--yes", "--with", "look,tweaks")
        self.assertIn('name="EnableSounds" value="false"', es.read_text())
        self.assertIn("global.autosave=0", conf.read_text())

    def test_rpg_maker_games_get_a_controller_mapping_and_full_screen(self):
        game = self.root / "roms/windows/Fan Game.pc"
        make_file(game / "Game.ini").write_text("[Game]\nLibrary=RGSS102J.dll\n")
        make_file(game / "Game.exe").write_bytes(b"MZ... mkxp.json ...")
        other = self.root / "roms/windows/Other.pc"
        make_file(other / "Game.ini").write_text("[Game]\nLibrary=RGSS104E.dll\n")
        make_file(other / "padto.keys").write_text("mine")              # the user's own: kept
        make_file(self.root / "roms/windows/Not RPG Maker.pc/game.exe")
        run(self.root, "--yes", "--with", "discord")
        import json as _json
        keys = _json.loads((game / "padto.keys").read_text())["actions_player1"]
        by = {k["trigger"]: k["target"] for k in keys}
        self.assertEqual((by["b"], by["a"], by["y"]), ("KEY_ENTER", "KEY_ESC", "KEY_LEFTSHIFT"))   # Xbox A, B, X
        self.assertTrue(_json.loads((game / "mkxp.json").read_text())["fullscreen"])
        self.assertEqual((other / "padto.keys").read_text(), "mine")
        self.assertFalse((other / "mkxp.json").exists())                   # RPG Maker's own player
        self.assertFalse((self.root / "roms/windows/Not RPG Maker.pc/padto.keys").exists())
        # A game with its own mkxp.json (comments, a soundfont): only full screen is switched on.
        third = self.root / "roms/windows/Third.pc"
        make_file(third / "Game.ini").write_text("[Game]\nLibrary=RGSS104E.dll\n")
        make_file(third / "Game.exe").write_bytes(b"MZ mkxp.json")
        original = '{\n    // comment\n    // "fullscreen": false,\n    "midiSoundFont": "soundfont.sf2",\n}\n'
        make_file(third / "mkxp.json").write_text(original)
        run(self.root, "--yes", "--with", "discord")
        text = (third / "mkxp.json").read_text()
        self.assertIn('"fullscreen": true', text)
        self.assertIn('"midiSoundFont": "soundfont.sf2"', text)
        self.assertEqual((third / "mkxp.json.before-emubox").read_text(), original)
        run(self.root, "--yes", "--with", "discord")
        self.assertEqual((third / "mkxp.json").read_text(), text)         # once

    def test_mkxp_games_start_with_glx(self):
        """Wine's EGL finds no pixel format on an NVIDIA card (XWayland), so the game never opens."""
        game = self.root / "roms/windows/Fan Game.pc"
        make_file(game / "Game.ini").write_text("[Game]\nLibrary=RGSS102J.dll\n")
        make_file(game / "Game.exe").write_bytes(b"MZ... mkxp.json ...")
        make_file(game / "autorun.cmd").write_text("CMD=Game.exe\n")
        bare = self.root / "roms/windows/Bare.pc"                          # no autorun.cmd yet
        make_file(bare / "Game.ini").write_text("[Game]\nLibrary=RGSS104E.dll\n")
        make_file(bare / "Game.exe").write_bytes(b"MZ mkxp.json")
        moved = self.root / "roms/windows/Moved.pc"                        # starts elsewhere: left alone
        make_file(moved / "Game.ini").write_text("[Game]\nLibrary=RGSS104E.dll\n")
        make_file(moved / "Game.exe").write_bytes(b"MZ mkxp.json")
        make_file(moved / "autorun.cmd").write_text("DIR=bin\nCMD=Other.exe\n")
        plain = self.root / "roms/windows/Plain.pc"                        # RPG Maker's own player: no OpenGL
        make_file(plain / "Game.ini").write_text("[Game]\nLibrary=RGSS104E.dll\n")
        make_file(plain / "Game.exe").write_bytes(b"MZ")
        make_file(plain / "autorun.cmd").write_text("CMD=Game.exe\n")
        run(self.root, "--yes", "--with", "discord")
        self.assertEqual((game / "autorun.cmd").read_text(), "CMD=cmd /c emubox-start.bat\n")
        self.assertEqual((game / "autorun.cmd.before-emubox").read_text(), "CMD=Game.exe\n")
        bat = (game / "emubox-start.bat").read_bytes().decode()
        self.assertIn('reg add "HKCU\\Software\\Wine\\X11 Driver" /v UseEGL /t REG_SZ /d N /f >nul\r\n', bat)
        self.assertTrue(bat.endswith("\r\nGame.exe\r\n"))
        self.assertEqual((bare / "autorun.cmd").read_text(), "CMD=cmd /c emubox-start.bat\n")
        self.assertFalse((bare / "autorun.cmd.before-emubox").exists())
        self.assertTrue((bare / "emubox-start.bat").read_bytes().decode().endswith("\r\nGame.exe\r\n"))
        self.assertEqual((moved / "autorun.cmd").read_text(), "DIR=bin\nCMD=Other.exe\n")
        self.assertFalse((moved / "emubox-start.bat").exists())
        self.assertEqual((plain / "autorun.cmd").read_text(), "CMD=Game.exe\n")
        self.assertFalse((plain / "emubox-start.bat").exists())
        # The game's own reading of the controller is switched off: it took A as cancel while the
        # mapping sent Enter, so every press was both.
        self.assertIn('reg add "HKLM\\System\\CurrentControlSet\\Services\\winebus" /v DisableInput /t REG_DWORD /d 1 /f >nul\r\n', bat)
        self.assertIn('reg add "HKLM\\System\\CurrentControlSet\\Services\\winebus" /v "Enable SDL" /t REG_DWORD /d 0 /f >nul\r\n', bat)
        run(self.root, "--yes", "--with", "discord")                       # once
        self.assertEqual((game / "autorun.cmd.before-emubox").read_text(), "CMD=Game.exe\n")
        self.assertEqual((game / "emubox-start.bat").read_bytes().decode(), bat)
        # An older start file (GLX only, another program) is brought up to date, its command kept.
        (game / "emubox-start.bat").write_bytes(b"@echo off\r\nrem old\r\nPlay.exe -x\r\n")
        run(self.root, "--yes", "--with", "discord")
        renewed = (game / "emubox-start.bat").read_bytes().decode()
        self.assertIn("winebus", renewed)
        self.assertTrue(renewed.endswith("\r\nPlay.exe -x\r\n"))
        self.assertEqual((game / "autorun.cmd").read_text(), "CMD=cmd /c emubox-start.bat\n")

    def test_xbox_labels_in_nintendo_games(self):
        conf = self.root / "system/batocera.conf"
        run(self.root, "--yes", "--with", "button-labels")
        text = conf.read_text()
        # Xbox A (Batocera binds it as the RetroPad's B) reaches a Game Boy game as A (id 8)
        self.assertIn("gb.retroarch.input_player1_btn_b=8", text)
        self.assertIn("gba.retroarch.input_player1_btn_a=0", text)
        self.assertIn("snes.retroarch.input_player4_btn_y=9", text)
        self.assertNotIn("psx.retroarch", text)                     # PlayStation stays by position
        conf.write_text(text.replace("gb.retroarch.input_player1_btn_b=8", "gb.retroarch.input_player1_btn_b=0"))
        run(self.root, "--yes", "--with", "button-labels")
        self.assertIn("gb.retroarch.input_player1_btn_b=0", conf.read_text())   # your change stays

    def test_snappier_game_boy_controls(self):
        conf = self.root / "system/batocera.conf"
        run(self.root, "--yes", "--with", "handheld-feel")
        text = conf.read_text()
        self.assertIn("gba.runahead=1", text)
        self.assertIn("gb.retroarch.input_player1_btn_r2=0", text)          # RT is B: hold to run
        self.assertNotIn("snes.runahead", text)
        import json as _json
        keys = _json.loads((self.root / "system/configs/evmapy/gba.keys").read_text())["actions_player1"]
        self.assertEqual((keys[0]["trigger"], keys[0]["target"]), ("l2", "KEY_F12"))   # LT: hold fast-forward

    @staticmethod
    def repo_vmpads():
        import importlib.util
        path = Path(__file__).parent.parent / "components/console/files/lib/vmpads.py"
        spec = importlib.util.spec_from_file_location("vmpads", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_installing_twice_changes_nothing_more(self):
        run(self.root, "--yes", "--with", "discord")
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        run(self.root, "--yes", "--with", "discord")
        self.assertEqual(before, sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")))
        self.assertEqual((self.root / "roms/apps/gamelist.xml").read_text().count("<game>"), 5)   # the one chosen, and Browser, Claude, Files and Terminal

    def test_lights_are_not_offered_without_the_hardware(self):
        code, out = run(self.root, "--yes", "--with", "rgb-hub")
        self.assertEqual(code, 1)
        self.assertIn("Not available here", out)
        _code, out = run(self.root, answers="n\n" * 20)
        self.assertNotIn("RGB Hub", out)

    def test_the_lights_program_is_found_beside_emubox_under_either_name(self):
        spec = importlib.util.spec_from_file_location("rgbhub_component", REPO / "components/rgb-hub/component.py")
        component = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(component)
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder) / "Batocera" / "EmuBox"
            repo.mkdir(parents=True)
            self.assertIsNone(component._local_checkout(repo, "RGB-Hub"))
            old = make_file(Path(folder) / "OmenRGB-Controller" / component.INSTALLER)
            self.assertEqual(component._local_checkout(repo, "RGB-Hub"), old)          # not renamed yet
            new = make_file(Path(folder) / "RGB-Hub" / component.INSTALLER)
            self.assertEqual(component._local_checkout(repo, "RGB-Hub"), new)          # the new name first

    def test_questions_are_asked_and_answered(self):
        # look n, apple-music n, discord y, seven more n, bios n, games n, go ahead y
        code, out = run(self.root, answers="n\nn\ny\n" + "n\n" * 12 + "n\nn\ny\n")
        self.assertEqual(code, 0, out)
        self.assertTrue((self.root / "roms/apps/Discord.sh").exists())
        self.assertFalse((self.root / "themes/emubox").exists())


class TypedAnswerTests(Drive):
    def test_wifi_is_asked_for_and_written(self):
        # look, apple-music, discord, store, vault n; wifi y + name + password; four more n; bios n, games n; go ahead y
        code, out = run(self.root, answers="n\nn\nn\nn\nn\ny\nHome Net\np@ss {word}\n" + "n\n" * 9 + "n\nn\ny\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.target.conf_get("wifi.ssid"), "Home Net")
        self.assertEqual(self.target.conf_get("wifi.key"), "p@ss {word}")
        self.assertEqual(self.target.conf_get("wifi.enabled"), "1")
        self.assertNotIn("p@ss", (self.root / "system/emubox/installed.json").read_text())

    def test_answers_can_be_given_ahead(self):
        with mock.patch.dict("os.environ", {"EMUBOX_SCRAPER_PASSWORD": "s3cret"}):
            code, out = run(self.root, "--yes", "--with", "scraper", "--set", "scraper.user=me")
        self.assertEqual(code, 0, out)
        settings = (self.root / "system/configs/emulationstation/es_settings.cfg").read_text()
        self.assertIn('<string name="ScreenScraperUser" value="me" />', settings)
        self.assertIn('<string name="ScreenScraperPass" value="s3cret" />', settings)
        self.assertIn('<bool name="ScrapeVideos" value="true" />', settings)

    def test_missing_answers_stop_an_unattended_run(self):
        code, out = run(self.root, "--yes", "--with", "achievements")
        self.assertEqual(code, 1)
        self.assertIsNone(self.target.conf_get("global.retroachievements"))

    def test_a_password_batocera_cannot_store_is_refused(self):
        code, out = run(self.root, "--yes", "--with", "wifi", "--set", "wifi.ssid=Home", "--set", "wifi.key=a\\b")
        self.assertEqual(code, 1)
        self.assertIn("backslash", out)


class ReinstallTests(Drive):
    """Installing over an earlier install asks nothing that the drive already answers."""

    def install_first(self):
        code, out = run(self.root, "--yes", "--with", "discord,wifi", "--set", "wifi.ssid=Home Net", "--set", "wifi.key=p@ss")
        self.assertEqual(code, 0, out)

    def test_enter_updates_everything_with_the_same_answers(self):
        self.install_first()
        code, out = run(self.root, answers="\n")   # one question: update it?
        self.assertEqual(code, 0, out)
        self.assertIn("EmuBox is on this drive already: Discord, Wi-Fi.", out)
        self.assertIn("Network name: Home Net (kept from the drive)", out)
        self.assertNotIn("Go ahead?", out)
        self.assertNotIn("p@ss", out)
        self.assertEqual(self.target.conf_get("wifi.ssid"), "Home Net")
        self.assertEqual(self.target.conf_get("wifi.key"), "p@ss")
        self.assertTrue((self.root / "roms/apps/Discord.sh").exists())
        self.assertFalse((self.root / "themes/emubox").exists())   # nothing new was added

    def test_choosing_again_starts_from_what_is_there(self):
        self.install_first()
        code, out = run(self.root, answers="n\n" + "\n" * 40)   # n, then Enter to everything
        self.assertEqual(code, 0, out)
        self.assertIn("Network name [Home Net]:", out)
        self.assertIn("Enter keeps the saved one", out)
        self.assertEqual(self.target.conf_get("wifi.key"), "p@ss")
        self.assertTrue((self.root / "roms/apps/Discord.sh").exists())
        self.assertFalse((self.root / "themes/emubox").exists())   # not there before, so Enter is no

    def test_an_account_set_in_batoceras_menus_is_used(self):
        self.target.es_setting("ScreenScraperUser", "me & you")
        self.target.es_setting("ScreenScraperPass", "s3cret")
        code, out = run(self.root, "--yes", "--with", "scraper")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.target.es_get("ScreenScraperUser"), "me & you")
        self.assertEqual(self.target.es_get("ScreenScraperPass"), "s3cret")
        self.assertNotIn("s3cret", out)


class LibraryTests(Drive):
    def setUp(self):
        super().setUp()
        self.games = Path(self.tmp.name) / "games"
        make_file(self.games / "psx/Quest (USA) (Disc 1).chd", 300)
        make_file(self.games / "psx/Quest (USA) (Disc 2).chd", 300)
        make_file(self.games / "psx/Quest (USA).m3u", 20)
        make_file(self.games / "psx/Racer.chd", 100)
        make_file(self.games / "psx/images/Racer-image.png", 5)
        make_file(self.games / "psx/images/Quest (USA)-image.png", 5)
        make_file(self.games / "snes/Platformer.sfc", 50)
        make_file(self.games / "empty/_info.txt")
        (self.games / "psx/gamelist.xml").write_text(
            "<gameList><game><path>./Racer.chd</path><name>Racer</name></game>"
            "<game><path>./Quest (USA).m3u</path><name>Quest</name></game></gameList>")
        self.bios = Path(self.tmp.name) / "bios"
        make_file(self.bios / "psx/scph5501.bin")
        make_file(self.bios / "ps2/ps2/bios.bin")

    def test_discs_and_playlist_are_one_game(self):
        psx = {s.id: s for s in Library(self.games, "games").systems()}["psx"]
        self.assertEqual([g.name for g in psx.items], ["Quest (USA)", "Racer"])
        self.assertEqual(len(psx.items[0].files), 3)

    def test_empty_systems_are_not_listed(self):
        self.assertEqual([s.id for s in Library(self.games, "games").systems()], ["psx", "snes"])

    def test_one_game_brings_its_picture_and_list_entry(self):
        # no to every component, bios n, games y, where, system 1 (psx), all games n, game 2 (Racer), go ahead y
        code, out = run(self.root, answers="n\n" * COMPONENT_QUESTIONS + f"n\ny\n{self.games}\n1\nn\n2\ny\n")
        self.assertEqual(code, 0, out)
        self.assertTrue((self.root / "roms/psx/Racer.chd").exists())
        self.assertTrue((self.root / "roms/psx/images/Racer-image.png").exists())
        self.assertFalse((self.root / "roms/psx/Quest (USA).m3u").exists())
        self.assertFalse((self.root / "roms/snes").exists())
        listed = (self.root / "roms/psx/gamelist.xml").read_text()
        self.assertIn("Racer", listed)
        self.assertNotIn("Quest", listed)

    def test_bios_keeps_each_systems_layout(self):
        code, out = run(self.root, "--yes", "--with", "", "--bios", str(self.bios), "--bios-systems", "ps2")
        self.assertEqual(code, 0, out)
        self.assertTrue((self.root / "bios/ps2/bios.bin").exists())
        self.assertFalse((self.root / "bios/scph5501.bin").exists())

    def test_a_batocera_drive_works_as_a_games_library(self):
        other = Path(self.tmp.name) / "other"
        make_drive(other)
        make_file(other / "roms/snes/Game.sfc")
        self.assertEqual([s.id for s in Library(other, "games").systems()], ["snes"])

    def test_backup_writes_an_index(self):
        make_file(self.root / "roms/snes/Game.sfc", 40)
        make_file(self.root / "roms/snes/images/Game-image.png", 4)
        destination = Path(self.tmp.name) / "backup"
        code, out = run(self.root, "--yes", "--backup-games", str(destination))
        self.assertEqual(code, 0, out)
        self.assertTrue((destination / "snes/images/Game-image.png").exists())
        rows = (destination / "MANIFEST.tsv").read_text().splitlines()
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1].endswith("\tsnes/Game.sfc"))

    def test_not_enough_space_is_refused_before_copying(self):
        with mock.patch.object(Target, "free_bytes", return_value=10):
            code, out = run(self.root, "--yes", "--with", "", "--games", str(self.games))
        self.assertEqual(code, 1)
        self.assertIn("free", out)
        self.assertFalse((self.root / "roms/psx/Racer.chd").exists())


class DrivePicking(unittest.TestCase):
    """Which Batocera drive the installer uses when the PC has more than one."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.stick, self.disk = make_drive(base / "stick").root, make_drive(base / "disk").root
        self.main_file = base / "config" / "main-drive"
        self.found = lambda: [
            target_module.Drive(self.disk, "/dev/nvme0n1p7", "disk-id", "90G", False),
            target_module.Drive(self.stick, "/dev/sda2", "stick-id", "20G", True),
        ]

    def pick(self, answers: str = "", main: str = "", yes: bool = False) -> tuple[Path, str]:
        if main:
            self.main_file.parent.mkdir(parents=True, exist_ok=True)
            self.main_file.write_text(f"{main}  # comment\n")
        out = io.StringIO()
        args = cli.parser().parse_args(["--yes"] if yes else [])
        with mock.patch("sys.stdin", io.StringIO(answers)), mock.patch("sys.stdout", out), \
                mock.patch.object(target_module, "MAIN_DRIVE_FILE", self.main_file), \
                mock.patch.object(cli, "target_drives", side_effect=self.found), \
                mock.patch.object(cli, "LIVE_ROOT", Path(self.tmp.name) / "no-userdata"):
            target = cli.find_target(args, cli.Prompts(assume_defaults=yes))
        return target.root, out.getvalue()

    def test_every_drive_is_offered_and_enter_takes_the_main_one(self):
        root, said = self.pick("\n", main="stick-id")
        self.assertEqual(root, self.stick.resolve())
        self.assertIn("This PC's own disk (nvme0n1p7, 90G)", said)
        self.assertIn("USB / removable drive (sda2, 20G), at", said)
        self.assertIn("<- main", said)

    def test_a_number_picks_another_drive(self):
        root, _ = self.pick("2\n", main="disk-id")
        self.assertEqual(root, self.stick.resolve())

    def test_without_questions_the_main_drive_is_used(self):
        root, _ = self.pick(main="stick-id", yes=True)
        self.assertEqual(root, self.stick.resolve())

    def test_main_drive_file_round_trip(self):
        with mock.patch.object(target_module, "MAIN_DRIVE_FILE", self.main_file):
            self.assertEqual(target_module.main_drive(), "")
            target_module.set_main_drive("abc")
            self.assertEqual(target_module.main_drive(), "abc")
            target_module.set_main_drive("")
            self.assertEqual(target_module.main_drive(), "")

    def test_choose_one_retries_until_a_number_fits(self):
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO("9\nx\n2\n")), mock.patch("sys.stdout", out):
            self.assertEqual(cli.Prompts().pick_one("Pick:", ["a", "b"], 0), 1)
        self.assertEqual(out.getvalue().count("Type a number from 1 to 2."), 2)


class NiceNames(unittest.TestCase):
    """Tidy game names: what the menus show, never the files."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("nicenames", REPO / "components/names/files/nicenames.py")
        self.nn = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.nn)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        make_drive(self.root / "drive")
        self.root = self.root / "drive"

    def names(self, system: str) -> dict:
        import xml.etree.ElementTree as ET
        top = ET.parse(self.root / "roms" / system / "gamelist.xml").getroot()
        return {g.findtext("path"): g.findtext("name") for g in top.findall("game")}

    def test_titles(self):
        for raw, nice in [("Pokemon - Emerald Version (USA, Europe)", "Pokémon Emerald Version"),
                          ("Legend of Zelda, The - A Link to the Past (U) (V1.1) [!]", "The Legend of Zelda: A Link to the Past"),
                          ("GS Vitro[1.2.1]", "GS Vitro"), ("Final Fantasy VII (USA) (Disc 2)", "Final Fantasy VII (Disc 2)"),
                          ("super_mario_world", "Super Mario World"), ("Mario Kart 64 (USA) (Rev A)", "Mario Kart 64"),
                          ("Castlevania - Symphony of the Night v1.1", "Castlevania: Symphony of the Night"),
                          ("Apple Music", "Apple Music")]:
            self.assertEqual(self.nn.tidy(raw), nice)

    def test_names_are_written_but_files_stay(self):
        make_file(self.root / "roms/gba/Pokemon - Emerald Version (USA, Europe).gba")
        make_file(self.root / "roms/windows/GS Vitro[1.2.1].pc/Game.exe")
        make_file(self.root / "roms/gba/images/x.png")
        self.assertEqual(self.nn.run(self.root, say=lambda _: None), 2)
        self.assertEqual(self.names("gba"), {"./Pokemon - Emerald Version (USA, Europe).gba": "Pokémon Emerald Version"})
        self.assertEqual(self.names("windows"), {"./GS Vitro[1.2.1].pc": "GS Vitro"})
        self.assertTrue((self.root / "roms/gba/Pokemon - Emerald Version (USA, Europe).gba").exists())
        self.assertEqual(self.nn.run(self.root, say=lambda _: None), 0)    # nothing left to do

    def test_your_own_names_are_kept(self):
        make_file(self.root / "roms/snes/Super Metroid (USA).sfc")
        make_file(self.root / "roms/snes/Chrono Trigger (USA).sfc")
        self.nn.run(self.root, say=lambda _: None)
        list_file = self.root / "roms/snes/gamelist.xml"   # renamed on Batocera itself
        list_file.write_text(list_file.read_text().replace(">Super Metroid<", ">Metroid 3<"))
        self.nn.set_name(self.root, "snes", "Chrono Trigger (USA).sfc", "chrono trigger!!")
        self.assertEqual(self.nn.run(self.root, say=lambda _: None), 0)
        self.assertEqual(self.names("snes"), {"./Super Metroid (USA).sfc": "Metroid 3",
                                              "./Chrono Trigger (USA).sfc": "chrono trigger!!"})

    def test_discs_behind_a_playlist_are_hidden(self):
        make_file(self.root / "roms/gamecube/Tales (USA) (Disc 1).ciso")
        make_file(self.root / "roms/gamecube/Tales (USA) (Disc 2).ciso")
        (self.root / "roms/gamecube/Tales (USA).m3u").write_text("Tales (USA) (Disc 1).ciso\nTales (USA) (Disc 2).ciso\n")
        self.nn.run(self.root, say=lambda _: None)
        import xml.etree.ElementTree as ET
        top = ET.parse(self.root / "roms/gamecube/gamelist.xml").getroot()
        hidden = {g.findtext("path") for g in top.findall("game") if g.findtext("hidden") == "true"}
        self.assertEqual(hidden, {"./Tales (USA) (Disc 1).ciso", "./Tales (USA) (Disc 2).ciso"})
        self.assertEqual(self.names("gamecube")["./Tales (USA).m3u"], "Tales")
        self.assertEqual(self.nn.run(self.root, say=lambda _: None), 0)

    def test_clean_scraped_names_and_emubox_tiles_are_left_alone(self):
        make_file(self.root / "roms/psx/Crash (USA).chd")
        (self.root / "roms/psx/gamelist.xml").write_text(
            '<gameList><game><path>./Crash (USA).chd</path><name>Crash Bandicoot</name></game></gameList>')
        make_file(self.root / "roms/apps/Apple_Music.sh")
        self.assertEqual(self.nn.run(self.root, say=lambda _: None), 0)
        self.assertFalse((self.root / "roms/apps/gamelist.xml").exists())


class CapturesTests(Drive):
    def test_captures_folders_titles_and_hidden_screenshots_entry(self):
        (self.root / "roms/captures").mkdir(parents=True)
        os.symlink("/userdata/screenshots", self.root / "roms/captures/Screenshots")   # an earlier layout
        code, out = run(self.root, "--yes", "--with", "captures")
        self.assertEqual(code, 0, out)
        for name in ("Shots", "Clips"):
            self.assertTrue((self.root / "roms/captures" / name).is_dir())
        self.assertFalse(os.path.lexists(self.root / "roms/captures/Screenshots"))
        listed = (self.root / "roms/captures/gamelist.xml").read_text()
        self.assertIn("<name>Screenshots</name>", listed)
        self.assertIn("<name>Recordings</name>", listed)
        settings = (self.root / "system/configs/emulationstation/es_settings.cfg").read_text()
        self.assertIn('name="HiddenSystems" value="imageviewer"', settings)


class SmallThings(unittest.TestCase):
    def test_number_ranges(self):
        self.assertEqual(parse_numbers("1, 3-4", 5), [0, 2, 3])
        for bad in ("0", "6", "x", "3-2"):
            with self.assertRaises(ValueError):
                parse_numbers(bad, 5)

    def test_tokens_are_not_remembered(self):
        self.assertEqual(without_secrets("https://secret@github.com/me/games"), "https://github.com/me/games")

    def test_app_files_are_complete(self):
        for path in (REPO / "apps").glob("*/app.json"):
            app = json.loads(path.read_text())
            self.assertIn("name", app, path)
            self.assertIn("description", app, path)
            if app.get("web"):       # a site in EmuBox's own web view, which has its own buttons
                continue
            for key in ("window", "pad"):
                self.assertIn(key, app, f"{path}: {key}")
            # A Flathub program with its arguments, or a program Batocera already has.
            self.assertTrue(("flatpak" in app and "args" in app) != ("command" in app), path)
            # The buttons every app shares, so the controller always behaves the same way.
            for button, action in (("a", ["KEY_ENTER"]), ("guide", "menu"), ("l3", "osk"),
                                   ("select+b", "back"), ("select+start", "close")):
                self.assertEqual(app["pad"].get(button), action, f"{path}: {button}")
            self.assertTrue((path.parent / "tile.png").exists())


if __name__ == "__main__":
    unittest.main()


class BluetoothSharing(Drive):
    def test_pairings_are_merged_into_batoceras_archive(self):
        import importlib.util
        import io
        import tarfile
        spec = importlib.util.spec_from_file_location("bt", REPO / "components/bluetooth/component.py")
        bt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bt)

        host = Path(self.tmp.name) / "host"
        pad = host / "AA:AA:AA:AA:AA:AA" / "11:11:11:11:11:11"
        make_file(pad / "info").write_text(
            "[General]\nName=Pad\nTrusted=false\nServices=00001812-0000-1000-8000-00805f9b34fb;\n\n[LongTermKey]\nKey=NEWKEY\n")
        make_file(host / "AA:AA:AA:AA:AA:AA" / "22:22:22:22:22:22" / "info").write_text(
            "[General]\nName=Speaker\nServices=0000110b-0000-1000-8000-00805f9b34fb;\n\n[LinkKey]\nKey=SPK\n")

        archive = self.root / "system/bluetooth/bluetooth.tar"
        archive.parent.mkdir(parents=True)
        with tarfile.open(archive, "w") as old:
            for name, text in (("bluetooth/AA:AA:AA:AA:AA:AA/11:11:11:11:11:11/info", "Key=OLDKEY\n"),
                               ("bluetooth/AA:AA:AA:AA:AA:AA/33:33:33:33:33:33/info", "Key=OTHER\n")):
                entry = tarfile.TarInfo(name)
                entry.size = len(text)
                old.addfile(entry, io.BytesIO(text.encode()))

        said = []
        env = components.Env(target=self.target, repo=REPO, host=None, fetch=None, say=said.append)
        with mock.patch.object(bt, "HOST_PAIRINGS", host):
            bt.install(env)

        with tarfile.open(archive) as new:
            names = new.getnames()
            info = new.extractfile("bluetooth/AA:AA:AA:AA:AA:AA/11:11:11:11:11:11/info").read().decode()
        self.assertIn("Key=NEWKEY", info)                       # this PC's pairing replaced the stale one
        self.assertIn("Trusted=true", info)
        self.assertIn("bluetooth/AA:AA:AA:AA:AA:AA/33:33:33:33:33:33/info", names)   # Batocera's others are kept
        self.assertFalse(any("22:22:22" in n for n in names))   # a speaker is not an input device
        self.assertEqual(names.count("bluetooth/AA:AA:AA:AA:AA:AA/11:11:11:11:11:11/info"), 1)
        self.assertFalse(any("KEY" in line for line in said))   # keys are never printed
