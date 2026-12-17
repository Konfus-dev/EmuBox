# EmuBox

EmuBox turns a [Batocera](https://batocera.org) drive into something that feels like one console:
a green dashboard look with its own start-up film, apps you drive with the controller (Discord,
Apple Music, a web store browser), a quick menu on the Guide button, and an installer that also
puts your own BIOS files, games and menu sounds on the drive.

| | | |
| --- | --- | --- |
| ![Start-up film](docs/Images/boot.jpg) | ![Home screen](docs/Images/home.jpg) | ![Guide menu](docs/Images/guide.jpg) |
| Starting up | Home | The Guide menu |

Everything goes into Batocera's data folder (the `SHARE` partition), which Batocera's updates
leave alone. Nothing in Batocera itself is changed, and anything installed can be taken off again.

## Install

From a Linux PC, with the Batocera drive plugged in:

```sh
git clone https://github.com/Konfus-dev/EmuBox
cd EmuBox
./install
```

Or on Batocera itself (over SSH, or from a terminal):

```sh
cd /userdata/system
curl -L https://github.com/Konfus-dev/EmuBox/archive/HEAD.tar.gz | tar xz
EmuBox-*/install
```

The installer finds the drive, asks what you want, shows a summary and asks once more before
changing anything. When the PC has more than one Batocera drive (a USB stick and Batocera on the
PC's own disk, say) it lists them all and asks which; Enter takes the main one, set with
`tools/batocera-drive --main NUMBER` (see `tools/batocera-drive --list`). Run it again any time to add things or update: on a drive that has EmuBox already it asks one question, whether to update what is there with the same answers (your Wi-Fi, accounts and sound sets are read back from the drive, nothing is typed again; BIOS files and games are not copied again); answer n to choose again, with what is there as the defaults. `./install --list` shows what
there is; `./install --remove <name>` takes something off.

## What you get

- **Tidy game names**: "Pokémon Emerald Version", not "Pokemon - Emerald Version (USA, Europe) [!]";
  the discs of a multi-disc game show once. Only the names in the game lists change, never the files,
  and new games are tidied straight after Vault, itch.io or the Store installs them (others at the next
  start). To rename a game yourself on Batocera: highlight it,
  open its options and choose *Edit this game's metadata*; EmuBox will not change that name again.
- **Your PC's other disks stay untouched**: Batocera only offers USB drives as extra games drives and
  never mounts Windows, Linux or another Batocera drive; this keeps working through Batocera updates.
- **The look**: the theme, a start-up film, glass-pane menus, the systems on a wheel that turns
  round the orb on the home screen (each with its own console in its row), and the indicators at
  the top left (network, clock, space used and free, with the controllers in a row beneath).
- **Apps**, a section of their own on the home screen: Discord and Apple Music, set up for the
  controller and already downloaded onto the drive, plus a Terminal, Files, and Claude Code.
- **Store**: games (free games, Steam, Heroic, itch.io and **Vault**, your own list of store
  pages whose downloads go straight into your games, [more](docs/vault.md)) and apps (add
  YouTube, Twitch, Netflix and others, or anything from Flathub).
- **Sign in from your phone**: in the on-screen keyboard (click the left stick), click the left stick
  again, or choose PHONE: it shows a QR code; scan it and type on your phone. The keyboard's buttons
  are listed along its bottom edge.
- **The Guide menu**: quick settings, your apps, a Capture tab (take a screenshot, start or stop a
  recording), and bars along the bottom for a call or the music that is playing, each with its
  controls.
- **Captures** on the home screen: your screenshots and recordings, in two folders, opened with
  Batocera's own picture and video viewer.
- **Settings** in Batocera's own menu: Start > Game Settings > EmuBox (menu sounds, apps, and the
  lights on an HP OMEN PC and an IQUNIX keyboard).
- **Menu sounds and music**: sounds for moving, choosing and going back, with your own sound sets
  if you bring some, and menu music you can skip and pause.
- **Extras**: a ROM-hack patcher, sensible play settings, Wi-Fi and account set-up, Bluetooth
  controllers shared with the PC.

## More

- [Everything in detail](docs/details.md): each option, the buttons, BIOS and games libraries, sound sets, troubleshooting
- [Vault](docs/vault.md) · [Adding your own apps and components](docs/extending.md) · [Helper commands for the PC](tools/README.md)

EmuBox is not affiliated with Microsoft, Discord or Apple; it ships none of their artwork or software.
A tile's icon is the app's own: taken from the program once it is on the drive, or asked of Flathub or
the app's site when you install. Without a network the tiles keep EmuBox's own drawings.
