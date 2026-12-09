# AGENTS.md — Camry Hybrid diagnostics box

You (Claude, Codex or another agent) are on a **2015 Intel MacBook Pro booted from a
USB stick** running **Lubuntu 26.04.1 LTS (live, with persistence)**. The owner reaches
it over **Tailscale SSH** (`ssh lubuntu@camry-mac`). Its job: talk to the owner's
**Toyota Camry Hybrid** through a **Mini-VCI cable** and run a thorough, **read-only**
health check of every module that answers.

## The goal

Produce a full diagnostic report of the car: every ECU that responds, its stored /
pending / permanent fault codes, freeze-frame data where available, and key live data
(especially the hybrid system and HV battery). Save it under `~/reports/` with a
timestamp and summarise it for the owner in plain language.

## Hard safety rules

- **Read-only.** Only identification, read-DTC, read-freeze-frame and read-data
  requests (OBD-II modes 01/02/03/07/09/0A; KWP2000 `0x1A`, `0x13`/`0x18`, `0x12`,
  `0x21`; UDS `0x22`, `0x19`). Tester-present is fine.
- **Never, without the owner's explicit OK in chat for that specific action:**
  clear codes (mode 04, KWP `0x14`, UDS `0x14`), ECU reset (`0x11`), active tests /
  IO control (`0x30`, `0x2F`, `0x31` routines), writes (`0x2E`, `0x3B`), security
  access (`0x27`), programming / flashing, or anything that moves an actuator.
- The car must be **parked**, ideally in **READY** (hybrid system on) so all
  modules wake and the 12 V battery isn't drained. Ask the owner to confirm.
- If a request hangs or the cable wedges, stop and reset the cable (see traps); do
  not hammer an ECU with retries.

## Hardware

| Item | Details |
|---|---|
| Computer | MacBook Pro (2015, Intel, no T2). Lid-close and suspend are disabled. |
| Cable | MOYCHENG "Mini VCI" = XHorse **M-VCI** clone. FTDI **FT232R**, USB `0403:6001`, description `M-VCI`, firmware "J2534 MINI V1.03" (NXP LPC2119). |
| Device node | `/dev/serial/by-id/usb-XHorse_M-VCI_*-if00-port0` (also `/dev/ttyUSB0`), via the kernel `ftdi_sio` driver. User is in `dialout`; log out/in or use `sg dialout` if permission is denied. |
| Car | Toyota **Camry Hybrid**, model year **unknown — ask the owner**. All Camry Hybrids (2007+) use **CAN** for diagnostics on OBD pins 6/14. |

Toyota's own tool, Techstream, is Windows-only and is **not** installed here. You use
the open-source drivers below instead.

## Software on this machine

| Path | What it is |
|---|---|
| `~/rmvci` | **Primary.** [FletcherD/rmvci](https://github.com/FletcherD/rmvci): Rust driver for this exact cable, reverse-engineered from its firmware. CAN/ISO 15765 and K-line, native Rust API (`rmvci-core`), J2534 `.so` (`rmvci-j2534`), KWP2000/UDS clients (`rmvci-diag`). Built in `target/release`. Read its README first. |
| `~/libMVCI` | **Backup.** [aselafernando/libMVCI](https://github.com/aselafernando/libMVCI): C J2534 library (`build/libMVCI.so`). **K-line only, no CAN yet**, so it can't reach Camry Hybrid modules; useful only to cross-check the cable is alive. Port via `MVCI_PORT`. |
| `~/obd` | Python venv: `obd`, `python-can`, `udsoncan`, `can-isotp`, `pyserial`. Note: python-OBD expects an ELM327, so it will **not** drive the Mini-VCI directly. |
| `~/reports/` | Put reports and raw logs here. |
| `~/setup-mac.log` | Log of the setup script, including whether both builds passed. |
| `~/.cargo` | Rust toolchain (`. ~/.cargo/env`). |

## rmvci traps (from its README — they will bite)

- **Nothing is received until a filter is installed.** A channel without a filter
  looks exactly like a dead bus.
- **Use an exact `FF FF FF FF` mask** for a single CAN id (`CanFilter::exact` /
  `FlowControlFilter::exact`). The usual J2534 `0x7FF` mask matches nothing useful.
- **A filter replaces the previous one** (one live filter per id width). To talk to
  several ECUs, switch the filter per ECU.
- **Unknown SET_CONFIG params report success and do nothing.**
- **ProtocolIDs outside 1–6 wedge the cable**; recovery is reopening the port.
- **`READ_VBATT` always says 12000 mV** on this cable. It's not a measurement.
- **Firmware ISO-TP path:** fine for short requests, but ignores flow control and
  breaks above 255 bytes sent; long responses (~1500 bytes+) can corrupt adapter RAM.
  Use `IsoTpPath::Host` for long or flow-controlled transfers.
- Call `Device::close()` before reopening, or the tty can vanish until replugged.

## Suggested plan

1. Confirm with the owner: car parked, in READY, model year. Write the year here.
2. `ls /dev/serial/by-id`, `lsusb | grep 0403:6001`, `dmesg | tail` — the cable is seen.
3. `cd ~/rmvci && cargo test --workspace` passes (offline). Read `examples/` and the
   `rmvci-diag` sources to see the available clients.
4. **Generic OBD-II first** over CAN 500 kbit/s: functional request `0x7DF`, replies
   from `0x7E8`–`0x7EF`. Mode 01 PID 00/20/40… (supported PIDs), mode 03 / 07 / 0A
   (stored / pending / permanent DTCs), mode 09 (VIN, calibration IDs). This proves the
   whole chain and tells you which emissions ECUs exist.
5. **Toyota-specific modules.** Toyota uses request id `X`, response `X + 8`. Probe
   each candidate with a harmless identification/read-DTC request and record which
   answer. Commonly cited addresses — **verify, don't assume**; they vary by year:
   - `7E0` engine, `7E1` transmission (if any), `7E2` hybrid control (HV ECU),
     `7E3` HV battery or motor generator (varies)
   - `7B0` ABS / VSC / brake, `7A1` power steering (EPS), `780` airbag (SRS)
   - `7C0` combination meter, `7C4` A/C (air conditioning amplifier)
   - `750` body gateway with **extended addressing** (second byte = sub-ECU, e.g.
     `0x40` main body); rmvci supports this via `IsoTpConfig::with_ext_addr`
   - Toyota modules mostly speak **KWP2000 over CAN** (`0x13` read DTCs, `0x21` read
     data by local identifier, `0x1A` identification); some newer ones answer UDS.
6. Hybrid deep dive: HV battery block voltages, temperatures, SOC, internal
   resistance if exposed, inverter and motor-generator temperatures, any `P0A..` /
   `P3...` codes. Note readings that look out of range relative to the others.
7. Write `~/reports/camry-<date>.md` (findings first, raw data appended) and keep raw
   request/response logs next to it. Give the owner a short plain-language summary:
   what's healthy, what needs attention, what you couldn't read and why.

## Network and access

- Tailscale hostname: `camry-mac`, with Tailscale SSH enabled. `tailscale status`.
- Internet comes from Wi-Fi, a USB Ethernet adapter or phone tethering. The 2015
  MacBook Pro's Wi-Fi (Broadcom BCM43602) uses the built-in `brcmfmac` driver.
- Persistence: changes under `/` survive reboots on this stick (Ubuntu casper
  `writable` partition). Re-flashing the stick wipes everything.
- Setup can be re-run safely: `bash /cdrom/setup-mac.sh`.

## Status notes (update as you go)

- [ ] Camry Hybrid model year:
- [ ] rmvci build/tests on this Mac:
- [ ] Cable detected on the Mac:
- [ ] First successful OBD-II exchange:
- [ ] Modules found:
