# Jerzy MPC Installer 0.2

Windows 10/11 x64. Start the EXE from GitHub Actions. OpenSSH Client is required; Python is bundled in EXE. The console is retained for OpenSSH askpass stdout. Source: `python installer.py` (Python 3.9+, Tkinter).

MPC OS 3.10.1+, Enable Enhancements and External Plugin Support, Developer Mode (Preferences > Info: version 3 taps, serial 2, firmware version 1). Same trusted LAN. Enter MPC IPv4 or a private IPv4 in its /24 and choose Search SSH. The scan lists SSH candidates only; Connect verifies the model through the official SDK. First contact accepts a new host key; subsequent changes are rejected. No passwords or GitHub tokens are persisted. Last successful IP is saved.

Select drive, choose ZIP or fetch latest successful MX Delay artifact. GitHub artifact download may require a read-only token with Actions read access. SHA-256 must match GitHub metadata. Install refuses replacement; Update first exports all plugins on the chosen drive to local backups and then replaces matching plugins. Restart is explicit and requires saved MPC project. Disable Developer Mode after use.

Bundled official SDK remote tool: commit c2a720c87dd68cec2d95fe0382099f9b279c3707, MIT license in vendor/LICENSE. SDK checks file sizes after transfer. Never use on untrusted networks. Only install trusted plugins. Real MPC transfer and authentication must be tested on hardware; no claim of hardware acceptance.

## 0.3 — MPC One Gen 2
Detects /storage (internal user content), prefers writable executable internal storage; noexec on removable media is a warning, not a copy prohibition. Read-only remains blocked. ARM architecture is determined by uname through SDK, no mount changes. No unattended restart. Existing settings retained. Tests use captured mount layout without device identifiers. Physical acceptance pending.

## 0.4
Accepts GitHub Actions outer ZIP containing inner installable plugin ZIPs, bounded recursive unpacking, validates all inner archive paths and required architecture before copying. Logs and checksum sidecars are not treated as plugins. Direct ZIP remains supported.
