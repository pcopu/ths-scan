LUBUNTU USB STICK FOR THE 2015 MAC  (Tailscale SSH + OBD-II)
=============================================================

Files in this folder
  lubuntu-26.04.1-desktop-amd64.iso   Lubuntu 26.04.1 LTS (checksum verified)
  rufus-4.16p.exe                     Rufus portable (signed by Akeo Consulting)
  setup-mac.sh                        One-time setup to run on the Mac


1) WRITE THE STICK (on this Windows PC; this ERASES the stick)
   - Plug in the SanDisk Cruzer Glide (labelled "W").
   - Double-click rufus-4.16p.exe and click Yes on the admin prompt.
   - Device: SanDisk Cruzer Glide (check it is the 32 GB stick!)
   - Boot selection: SELECT -> lubuntu-26.04.1-desktop-amd64.iso
   - Persistent partition size: drag to about 20 GB
   - Partition scheme: GPT, Target system: UEFI
   - START. If asked, choose "Write in ISO Image mode". Confirm the erase.
   - When done, copy setup-mac.sh onto the stick's main partition.

1b) OPTIONAL: TAILSCALE ALREADY LOGGED IN (no login link on the Mac)
   - Go to https://login.tailscale.com/admin/settings/keys
     -> Generate auth key. Tick "Pre-approved"; leave "Reusable" off.
   - Paste the key (tskey-auth-...) into a plain text file named
     tailscale-authkey.txt and save it on the stick next to setup-mac.sh.
   - setup-mac.sh logs in with it, then deletes the key file.
   - Afterwards, in the Tailscale admin Machines page, open camry-mac ->
     "Disable key expiry" so it stays logged in for good.
   Persistence keeps the login across reboots. Re-flashing the stick does not.

2) BOOT THE MAC
   - Plug the stick into the Mac, power on and hold the Option key.
   - Pick the yellow "EFI Boot" drive.
   - Choose "Try Lubuntu" (do NOT install).
   - No Wi-Fi? Use a USB Ethernet adapter or tether a phone over USB.

3) ONE-TIME SETUP ON THE MAC
   - Open a terminal (Ctrl+Alt+T) and run:
       bash /cdrom/setup-mac.sh
     It sets up Tailscale first, then builds rmvci and libMVCI and puts
     AGENTS.md on the Desktop (the briefing for Claude/Codex).
   - Open the Tailscale login link it prints and approve the Mac.
   - Because the stick has persistence, all of this survives reboots.

4) CONNECT
   - From any device on your tailnet:   ssh lubuntu@camry-mac
   - Plug the OBD cable into the Mac and the car (ignition ON / READY).
   - Run lsusb to see the cable, then ask Claude to take it from there.
     OBD Python tools live in ~/obd  (activate: source ~/obd/bin/activate)

NOTE ON THE CABLE
   Your cable is a MOYCHENG Mini-VCI (XHorse M-VCI clone, FTDI FT232R).
   Techstream itself is Windows-only, but setup-mac.sh builds rmvci
   (https://github.com/FletcherD/rmvci), an open-source Linux driver for this
   exact cable that speaks CAN and K-line (KWP2000/UDS). It lands in ~/rmvci.
   When plugged into the Mac it shows up as
   /dev/serial/by-id/usb-XHorse_M-VCI_...  (check with: ls /dev/serial/by-id)
   Scans are read-only: fault codes and live data. No active tests or writes.
