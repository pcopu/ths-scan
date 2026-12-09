//! SAFETY: every request goes through `allowed()`, a whitelist of read-only
//! services. Clear-codes, resets, sessions, security, writes, IO control and
//! routines are refused in code and never reach the bus.
//!
//! ths-scan — read-only Toyota Hybrid System (THS) diagnostics over the Mini-VCI.
//! (also installed as `camry-scan` for older scripts)
//!
//! Usage: ths-scan <command> [port] [flags]      (`ths-scan --help` for log/pack flags)
//!   commands: log | pack-new | pack-show | obd | modules | hybrid | retry | all
//!   log and pack-new are driven by vehicle data packs (packs/*.json).
//!   log: continuous read-only recording (HV block voltages, speed, rpm, load, temps...).
//!        Runs until killed, or for --minutes N. Lines are prefixed with T<unix-ms>.
//! Output: one line per exchange:  <tx>[/ext] <rx> REQ <hex> -> <RSP hex | ERR msg>
use rmvci_core::{CanId, Device, IsoTp, IsoTpConfig, IsoTpPath};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

fn allowed(req: &[u8]) -> bool {
    match req.first() {
        // OBD-II: current data, freeze frame, stored/pending/permanent DTCs, vehicle info
        Some(0x01 | 0x02 | 0x03 | 0x07 | 0x09 | 0x0A) => true,
        // KWP2000: read DTCs, read status of DTC, read DTC by status, read ECU id,
        // read data by local id / by common id, tester present
        Some(0x12 | 0x13 | 0x17 | 0x18 | 0x1A | 0x21 | 0x22 | 0x3E) => true,
        // UDS ReadDTCInformation: every sub-function is a read
        Some(0x19) => true,
        _ => false,
    }
}

fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02X}")).collect::<Vec<_>>().join(" ")
}

struct Scan {
    port: String,
    dev: Option<Device>,
    tp: Option<IsoTp>,
    cur: (u16, u16, Option<u8>),
    /// Log mode: timestamp every line and never give up on a lost cable/ECU.
    live: bool,
}

fn now_ms() -> u128 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0)
}

/// Does `rsp` answer `req`? Positive: SID+0x40 (and, for OBD modes 01/09 and
/// KWP 21/1A, the same PID/LID). Negative: 7F <SID> <NRC>.
fn matches_req(req: &[u8], rsp: &[u8]) -> bool {
    match rsp.first() {
        Some(0x7F) => rsp.get(1) == req.first(),
        Some(&sid) if sid == req[0].wrapping_add(0x40) => match req[0] {
            0x01 | 0x09 | 0x21 | 0x1A | 0x22 => rsp.get(1) == req.get(1),
            _ => true,
        },
        _ => false,
    }
}

impl Scan {
    fn open(&mut self) -> bool {
        self.tp = None;
        if let Some(d) = self.dev.take() {
            d.close();
        }
        for attempt in 1..=3 {
            match Device::open(self.port.clone()) {
                Ok(d) => {
                    let cfg = IsoTpConfig::new(CanId::Std(self.cur.0), CanId::Std(self.cur.1));
                    let cfg = match self.cur.2 {
                        Some(a) => cfg.with_ext_addr(a),
                        None => cfg,
                    };
                    match IsoTp::new(&d, cfg, IsoTpPath::Host) {
                        Ok(t) => {
                            self.tp = Some(t);
                            self.dev = Some(d);
                            return true;
                        }
                        Err(e) => {
                            println!("REOPEN can-connect fail (try {attempt}): {e}");
                            d.close();
                        }
                    }
                }
                Err(e) => println!("REOPEN open fail (try {attempt}): {e}"),
            }
            std::thread::sleep(Duration::from_millis(500));
        }
        false
    }

    fn resync(&mut self, why: &str) {
        println!("{}RESYNC ({why})", self.pre());
        while !self.open() {
            if !self.live {
                println!("FATAL cable could not be reopened");
                std::process::exit(2);
            }
            println!("{}WAIT cable not reopening; retry in 5 s", self.pre());
            std::thread::sleep(Duration::from_secs(5));
        }
    }

    fn pre(&self) -> String {
        if self.live { format!("T{} ", now_ms()) } else { String::new() }
    }

    fn tp(&mut self) -> &mut IsoTp {
        self.tp.as_mut().expect("channel open")
    }

    fn point(&mut self, tx: u16, rx: u16, ext: Option<u8>) -> bool {
        if self.cur == (tx, rx, ext) {
            return true;
        }
        for attempt in 0..2 {
            match self.tp().set_endpoints(CanId::Std(tx), CanId::Std(rx), ext) {
                Ok(()) => {
                    self.cur = (tx, rx, ext);
                    return true;
                }
                Err(e) => {
                    println!("{tx:03X} {rx:03X} SETFILTER-ERR {e}");
                    if attempt == 0 {
                        self.resync("set filter failed");
                    }
                }
            }
        }
        false
    }

    /// One read-only exchange; prints it and returns the response.
    fn ask(&mut self, tx: u16, rx: u16, ext: Option<u8>, req: &[u8], ms: u64) -> Option<Vec<u8>> {
        if !allowed(req) {
            println!("REFUSED non-read-only request {}", hex(req));
            return None;
        }
        if !self.point(tx, rx, ext) {
            return None;
        }
        let tag = match ext {
            Some(a) => format!("{}{tx:03X}/{a:02X} {rx:03X}", self.pre()),
            None => format!("{}{tx:03X} {rx:03X}", self.pre()),
        };
        match self.tp().request(req, Duration::from_millis(ms)) {
            Ok(r) if matches_req(req, &r) => {
                println!("{tag} REQ {} -> RSP {}", hex(req), hex(&r));
                Some(r)
            }
            Ok(r) => {
                // An answer to some other question: the link is out of step.
                println!("{tag} REQ {} -> MISMATCH {} (discarded)", hex(req), hex(&r));
                self.resync("mismatched reply");
                None
            }
            Err(e) => {
                let msg = e.to_string();
                println!("{tag} REQ {} -> ERR {msg}", hex(req));
                // A silent ECU is normal; an adapter-level fault means the
                // cable protocol may be out of step, so reset it.
                if msg.contains("malformed") || msg.contains("too long") || msg.contains("declared wedged") {
                    self.resync("adapter fault");
                }
                None
            }
        }
    }
}

fn positive(r: &Option<Vec<u8>>, req0: u8) -> bool {
    matches!(r, Some(v) if v.first() == Some(&(req0 + 0x40)))
}
fn answered(r: &Option<Vec<u8>>) -> bool {
    r.is_some()
}

fn phase_obd(s: &mut Scan) {
    println!("## PHASE obd");
    for (tx, rx) in [(0x7E0u16, 0x7E8u16), (0x7E1, 0x7E9), (0x7E2, 0x7EA), (0x7E3, 0x7EB)] {
        // Supported-PID bitmaps: 01 00, 01 20, ... each says which of the next 32 exist
        let mut supported = std::collections::BTreeSet::new();
        let mut base = 0x00u8;
        loop {
            let r = s.ask(tx, rx, None, &[0x01, base], 800);
            let Some(v) = r.filter(|v| v.len() >= 6 && v[0] == 0x41) else { break };
            let bits = u32::from_be_bytes([v[2], v[3], v[4], v[5]]);
            for i in 0..32u32 {
                if bits & (1 << (31 - i)) != 0 {
                    supported.insert(base as u32 + i + 1);
                }
            }
            if bits & 1 == 0 || base >= 0xC0 {
                break;
            }
            base += 0x20;
        }
        if supported.is_empty() {
            continue;
        }
        println!("{tx:03X} SUPPORTED-PIDS {}", supported.iter().map(|p| format!("{p:02X}")).collect::<Vec<_>>().join(","));
        // Every supported current-data PID (skip the bitmap PIDs themselves)
        for &p in supported.iter().filter(|p| *p % 0x20 != 0) {
            s.ask(tx, rx, None, &[0x01, p as u8], 800);
        }
        s.ask(tx, rx, None, &[0x03], 1500); // stored DTCs
        s.ask(tx, rx, None, &[0x07], 1500); // pending DTCs
        s.ask(tx, rx, None, &[0x0A], 1500); // permanent DTCs
        if supported.contains(&0x02) {
            s.ask(tx, rx, None, &[0x02, 0x02, 0x00], 800); // freeze-frame DTC
        }
        // Mode 09: only the info types the ECU says it has
        if let Some(v) = s.ask(tx, rx, None, &[0x09, 0x00], 1500).filter(|v| v.len() >= 6 && v[0] == 0x49) {
            let bits = u32::from_be_bytes([v[2], v[3], v[4], v[5]]);
            for p in [0x02u8, 0x04, 0x06, 0x0A] {
                if bits & (1 << (32 - p as u32)) != 0 {
                    s.ask(tx, rx, None, &[0x09, p], 2000);
                }
            }
        }
    }
}

fn kwp_dtcs(s: &mut Scan, tx: u16, rx: u16, ext: Option<u8>) {
    let r = s.ask(tx, rx, ext, &[0x13], 1200);
    let unsupported = matches!(&r, Some(v) if v.len() >= 3 && v[0] == 0x7F && v[2] == 0x11);
    s.ask(tx, rx, ext, &[0x18, 0x00, 0xFF, 0x00], 1200);
    if unsupported || !positive(&r, 0x13) {
        s.ask(tx, rx, ext, &[0x19, 0x02, 0xFF], 1200); // UDS fallback
    }
    s.ask(tx, rx, ext, &[0x1A, 0x80], 800); // ECU identification
}

fn phase_modules(s: &mut Scan) {
    println!("## PHASE modules");
    // Known Toyota diagnostic request IDs (response = request + 8)
    let ids: [u16; 26] = [
        0x7E0, 0x7E1, 0x7E2, 0x7E3, 0x7E4, 0x7E5, 0x7E6, 0x7E7, 0x7B0, 0x7B2, 0x7B4, 0x7A0,
        0x7A1, 0x7A2, 0x780, 0x781, 0x782, 0x783, 0x790, 0x791, 0x7C0, 0x7C4, 0x7C6, 0x7D0,
        0x7D2, 0x7C8,
    ];
    let mut found = vec![];
    for tx in ids {
        let rx = tx + 8;
        let r = s.ask(tx, rx, None, &[0x3E], 300);
        let r = if answered(&r) { r } else { s.ask(tx, rx, None, &[0x13], 400) };
        if answered(&r) {
            found.push(tx);
            println!("FOUND {tx:03X}");
            kwp_dtcs(s, tx, rx, None);
        }
    }
    // Body gateway 0x750 with extended addressing: sweep sub-addresses
    println!("## gateway 750 ext-address sweep");
    for a in 0x00u8..=0xFF {
        let r = s.ask(0x750, 0x758, Some(a), &[0x3E], 150);
        if answered(&r) {
            println!("FOUND 750/{a:02X}");
            kwp_dtcs(s, 0x750, 0x758, Some(a));
        }
    }
    println!("FOUND-LIST {}", found.iter().map(|x| format!("{x:03X}")).collect::<Vec<_>>().join(","));
}

fn phase_hybrid(s: &mut Scan) {
    println!("## PHASE hybrid");
    // Toyota local-identifier data on hybrid control, battery and engine ECUs
    for (tx, rx) in [(0x7E2u16, 0x7EAu16), (0x7E3, 0x7EB), (0x7E0, 0x7E8)] {
        if !answered(&s.ask(tx, rx, None, &[0x3E], 400)) && !answered(&s.ask(tx, rx, None, &[0x21, 0x01], 600)) {
            continue;
        }
        for lid in 0x01u8..=0xFF {
            s.ask(tx, rx, None, &[0x21, lid], 500);
        }
    }
}

/// Retry chosen 0x21 LIDs slowly. Spec: "7E2:CE,CF;7E3:01,CE" (rx = tx + 8).
fn phase_retry(s: &mut Scan, spec: &str) {
    println!("## PHASE retry {spec}");
    for part in spec.split(';').filter(|p| !p.is_empty()) {
        let Some((tx, lids)) = part.split_once(':') else { continue };
        let Ok(tx) = u16::from_str_radix(tx, 16) else { continue };
        for lid in lids.split(',').filter_map(|l| u8::from_str_radix(l, 16).ok()) {
            for _ in 0..3 {
                if answered(&s.ask(tx, tx + 8, None, &[0x21, lid], 1500)) {
                    break;
                }
            }
        }
    }
}

/// One thing to read: (request id, optional extended address, request bytes).
#[derive(Clone, PartialEq)]
struct Item {
    tx: u16,
    ext: Option<u8>,
    req: Vec<u8>,
}

impl Item {
    fn rx(&self) -> u16 {
        if self.tx == 0x750 { 0x758 } else { self.tx + 8 }
    }
    fn key(&self) -> String {
        let id = match self.ext {
            Some(a) => format!("{:03X}/{a:02X}", self.tx),
            None => format!("{:03X}", self.tx),
        };
        format!("{id} {}", self.req.iter().map(|b| format!("{b:02X}")).collect::<String>())
    }
    /// Parse "7E2 21CE" or "750/40 2101".
    fn parse(line: &str) -> Option<Item> {
        let (id, req) = line.trim().split_once(' ')?;
        let (tx, ext) = match id.split_once('/') {
            Some((t, a)) => (u16::from_str_radix(t, 16).ok()?, Some(u8::from_str_radix(a, 16).ok()?)),
            None => (u16::from_str_radix(id, 16).ok()?, None),
        };
        let req: Vec<u8> = (0..req.len() / 2).filter_map(|i| u8::from_str_radix(&req[2 * i..2 * i + 2], 16).ok()).collect();
        if req.is_empty() || !allowed(&req) { return None; }
        Some(Item { tx, ext, req })
    }
}

// ---------------------------------------------------------------------------------------------
// Vehicle data packs (JSON, see packs/README.md). A pack lists the ECUs, the items to read and
// how often (tier: every | frequent | rotation), what to probe for new items, and which ECUs to
// read fault codes from. Decoding rules in the same file are used by tools/ingest.py.
// ---------------------------------------------------------------------------------------------

/// Working folder on the scan computer: $THS_HOME, default ~/camry. Holds packs/ and garage/.
fn ths_home() -> std::path::PathBuf {
    std::env::var("THS_HOME")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|_| std::path::PathBuf::from(format!("{}/camry", std::env::var("HOME").unwrap_or_default())))
}

fn packs_dir() -> std::path::PathBuf {
    std::env::var("THS_PACKS").map(std::path::PathBuf::from).unwrap_or_else(|_| ths_home().join("packs"))
}

// ---------------------------------------------------------------------------------------------
// Per-vehicle journal: $THS_HOME/garage/<VIN>/journal.md, one untracked Markdown file per VIN.
// Same layout as the PC's garage (`python -m ths`); `ths pull` merges these lines into the PC copy.
// ---------------------------------------------------------------------------------------------

const JOURNAL_TEMPLATE: &str = "# Vehicle journal — {vin}

Untracked: one file per VIN. Append notes with `python -m ths journal add \"...\"`; `ths-scan` and
`ths ingest` add automatic lines. Say what is evidence and what is inference; cite the log.

# Vehicle

- VIN: {vin}
- Data pack: {pack}
- Model, mileage, history:

# Findings

| # | Finding | Status | Evidence |
|---|---|---|---|

# Sessions

";

fn local_stamp() -> String {
    std::process::Command::new("date")
        .arg("+%Y-%m-%d %H:%M")
        .output()
        .ok()
        .and_then(|o| String::from_utf8(o.stdout).ok())
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| format!("unix-ms {}", now_ms()))
}

/// Append one line to the vehicle's journal, creating the file (and garage folder) if needed.
fn journal_add(vin: &str, pack: &std::path::Path, text: &str) {
    use std::io::Write;
    let dir = ths_home().join("garage").join(vin);
    let p = dir.join("journal.md");
    if !p.exists() {
        let _ = std::fs::create_dir_all(&dir);
        let name = pack.file_stem().map(|x| x.to_string_lossy().to_string()).unwrap_or_default();
        let _ = std::fs::write(&p, JOURNAL_TEMPLATE.replace("{vin}", vin).replace("{pack}", &name));
    }
    if let Ok(mut f) = std::fs::OpenOptions::new().append(true).open(&p) {
        let _ = writeln!(f, "- {} [ths-scan] {text}", local_stamp());
    }
}

/// The log file this run writes to (the start script sets THS_LOG), for journal entries.
fn log_name() -> String {
    std::env::var("THS_LOG")
        .ok()
        .and_then(|p| std::path::Path::new(&p).file_name().map(|x| x.to_string_lossy().to_string()))
        .unwrap_or("stdout".into())
}

fn stem(p: &std::path::Path) -> String {
    p.file_stem().map(|x| x.to_string_lossy().to_string()).unwrap_or_default()
}

/// Pack name ("toyota-camry-hybrid-2008"), path, or None for packs/default.txt.
fn pack_path(name: Option<&str>) -> std::path::PathBuf {
    let name = match name {
        Some(n) => n.to_string(),
        None => std::fs::read_to_string(packs_dir().join("default.txt")).map(|s| s.trim().to_string()).unwrap_or_else(|_| "obd2-generic".into()),
    };
    if name.contains('/') || name.ends_with(".json") {
        name.into()
    } else {
        packs_dir().join(format!("{name}.json"))
    }
}

fn read_pack(p: &std::path::Path) -> serde_json::Value {
    let txt = std::fs::read_to_string(p).unwrap_or_else(|e| {
        println!("PACK-FAIL cannot read {}: {e}", p.display());
        std::process::exit(2)
    });
    serde_json::from_str(&txt).unwrap_or_else(|e| {
        println!("PACK-FAIL {} is not valid JSON: {e}", p.display());
        std::process::exit(2)
    })
}

fn write_pack(p: &std::path::Path, v: &serde_json::Value) {
    let tmp = p.with_extension("json.tmp");
    if std::fs::write(&tmp, serde_json::to_string_pretty(v).unwrap() + "\n").is_ok() {
        let _ = std::fs::rename(&tmp, p);
    }
}

fn str_list(v: &serde_json::Value) -> Vec<String> {
    v.as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default()
}

/// Items with their tier from the pack's "items" array.
fn pack_items(v: &serde_json::Value) -> Vec<(Item, String)> {
    let mut seen = std::collections::HashSet::new();
    v["items"]
        .as_array()
        .map(|a| {
            a.iter()
                .filter_map(|x| {
                    let i = Item::parse(&format!("{} {}", x["ecu"].as_str()?, x["req"].as_str()?))?;
                    seen.insert(i.key()).then(|| (i, x["tier"].as_str().unwrap_or("rotation").to_string()))
                })
                .collect()
        })
        .unwrap_or_default()
}

/// Append a discovered item to the pack file (re-read first so nothing else is lost).
fn pack_add_item(p: &std::path::Path, i: &Item, tier: &str) {
    let mut v = read_pack(p);
    let (id, req) = {
        let k = i.key();
        let (a, b) = k.split_once(' ').unwrap();
        (a.to_string(), b.to_string())
    };
    if !v["items"].is_array() {
        v["items"] = serde_json::json!([]);
    }
    if v["items"].as_array().unwrap().iter().any(|x| x["ecu"] == id.as_str() && x["req"] == req.as_str()) {
        return;
    }
    v["items"].as_array_mut().unwrap().push(serde_json::json!({"ecu": id, "req": req, "tier": tier, "found_ms": now_ms() as u64}));
    write_pack(p, &v);
}

/// Read the VIN (OBD 09 02) from the engine ECU, or None.
fn read_vin(s: &mut Scan) -> Option<String> {
    let r = s.ask(0x7E0, 0x7E8, None, &[0x09, 0x02], 2000)?;
    if r.first() != Some(&0x49) || r.len() < 20 {
        return None;
    }
    let vin: String = r[3..].iter().filter(|b| b.is_ascii_alphanumeric()).map(|&b| b as char).collect();
    (vin.len() >= 17).then(|| vin[vin.len() - 17..].to_string())
}

/// The pack whose match.vin_prefix fits this VIN, if any.
fn match_pack(vin: &str) -> Option<std::path::PathBuf> {
    for e in std::fs::read_dir(packs_dir()).ok()?.flatten() {
        let p = e.path();
        if p.extension().is_some_and(|x| x == "json") {
            if let Ok(v) = serde_json::from_str::<serde_json::Value>(&std::fs::read_to_string(&p).unwrap_or_default()) {
                if str_list(&v["match"]["vin_prefix"]).iter().any(|pre| vin.starts_with(pre.as_str())) {
                    return Some(p);
                }
            }
        }
    }
    None
}

/// Options for `ths-scan log` (see `--help`).
struct LogOpts {
    minutes: Option<f64>,
    full: bool,
    ecus: Option<Vec<(u16, Option<u8>)>>,
    items: Option<Vec<Item>>,
    probe: bool,
    core: bool,
    dtc_every: u64,
    pack: std::path::PathBuf,
    auto_pack: bool,
}

const LOG_HELP: &str = "ths-scan log [port] [flags]   (read-only continuous recording, driven by a vehicle data pack)
  --pack NAME|PATH   data pack to use (default: packs/default.txt); `--pack auto` = pick by the car's VIN
  --minutes N        stop after N minutes (default: run until killed)
  --full             read EVERY selected item EVERY cycle (no rotation)
  --ecus LIST        only these ECUs, e.g. 7B0,7C0,7A1 or 750/40 (items and discovery)
  --items SPEC       read exactly these items every cycle, e.g. \"7B0:2101,2104;7E2:21CE,21CF;7E0:010D\"
  --no-probe         no discovery of new items (by default new finds are saved into the pack)
  --no-core          drop the pack's 'every' tier (e.g. HV blocks, speed, rpm, load)
  --dtc-every N      read DTCs every N cycles (default 300, 0 = never)
  --list             print the plan (what would be read, how often) and exit without touching the cable
Tiers in the pack: every = each cycle, frequent = every 3rd cycle, rotation = 2 items per cycle.
Examples:
  ths-scan log --ecus 7B0,7C0,7A1 --full          # ABS + gauge cluster + steering, every item every cycle
  ths-scan log --items \"7B0:2101,2103\" --no-core   # just two ABS items, as fast as possible
  ths-scan log --pack auto                        # choose the pack from the VIN
Other commands:
  ths-scan pack-new OUT.json [--name TEXT] [--ids 700-7F7] [--gateway 750] [--lids 01-FF] [--quick]
                    build a new data pack by scanning this car (read-only; ~15-40 min)
  ths-scan pack-show [--pack NAME]   summary of a pack (no cable)";

fn parse_ecu(s: &str) -> Option<(u16, Option<u8>)> {
    match s.trim().split_once('/') {
        Some((t, a)) => Some((u16::from_str_radix(t, 16).ok()?, Some(u8::from_str_radix(a, 16).ok()?))),
        None => Some((u16::from_str_radix(s.trim(), 16).ok()?, None)),
    }
}

/// "7B0:2101,2104;750/40:2101" -> items (read-only whitelist enforced by Item::parse)
fn parse_items(spec: &str) -> Vec<Item> {
    let mut out = vec![];
    for part in spec.split(';').filter(|p| !p.trim().is_empty()) {
        let Some((id, reqs)) = part.split_once(':') else { continue };
        for r in reqs.split(',') {
            match Item::parse(&format!("{} {}", id.trim(), r.trim())) {
                Some(i) => out.push(i),
                None => println!("SKIP item {}:{} (bad or not read-only)", id.trim(), r.trim()),
            }
        }
    }
    out
}

struct Plan {
    every: Vec<Item>,
    frequent: Vec<Item>,
    rr: Vec<Item>,
    probes: std::collections::VecDeque<Item>,
    dtc: Vec<Item>,
}

fn build_plan(o: &LogOpts) -> Plan {
    let pv = read_pack(&o.pack);
    let mut known = pack_items(&pv);
    if let Some(e) = &o.ecus {
        known.retain(|(i, _)| e.contains(&(i.tx, i.ext)));
    }
    let seen: std::collections::HashSet<String> = pack_items(&pv).iter().map(|(i, _)| i.key()).collect();
    let tier = |t: &str| known.iter().filter(|(_, x)| x == t).map(|(i, _)| i.clone()).collect::<Vec<_>>();
    let core = if o.core { tier("every") } else { vec![] };
    let (mut every, mut frequent, mut rr) = (core.clone(), vec![], vec![]);
    if let Some(items) = &o.items {
        every.extend(items.iter().filter(|i| !core.contains(i)).cloned());
    } else if o.full {
        every.extend(known.iter().filter(|(i, t)| t != "every" && !core.contains(i)).map(|(i, _)| i.clone()));
    } else {
        frequent = tier("frequent");
        rr = tier("rotation");
    }
    let mut probes = std::collections::VecDeque::new();
    if o.probe && o.items.is_none() {
        let d = &pv["discover"];
        let svc = u8::from_str_radix(d["service"].as_str().unwrap_or("21"), 16).unwrap_or(0x21);
        let from = u8::from_str_radix(d["from"].as_str().unwrap_or("01"), 16).unwrap_or(1);
        let to = u8::from_str_radix(d["to"].as_str().unwrap_or("FF"), 16).unwrap_or(0xFF);
        let scope: Vec<(u16, Option<u8>)> =
            o.ecus.clone().unwrap_or_else(|| str_list(&d["ecus"]).iter().filter_map(|e| parse_ecu(e)).collect());
        for &(tx, ext) in &scope {
            for lid in from..=to {
                let i = Item { tx, ext, req: vec![svc, lid] };
                if allowed(&i.req) && !seen.contains(&i.key()) {
                    probes.push_back(i);
                }
            }
        }
    }
    let dreq: Vec<u8> = pv["dtc"]["req"].as_str().and_then(|r| (0..r.len() / 2).map(|k| u8::from_str_radix(&r[2 * k..2 * k + 2], 16).ok()).collect()).unwrap_or(vec![0x13]);
    let dtc: Vec<Item> = if o.dtc_every == 0 || !allowed(&dreq) {
        vec![]
    } else {
        let ecus: Vec<(u16, Option<u8>)> = o.ecus.clone().unwrap_or_else(|| str_list(&pv["dtc"]["ecus"]).iter().filter_map(|e| parse_ecu(e)).collect());
        ecus.iter().map(|&(tx, ext)| Item { tx, ext, req: dreq.clone() }).collect()
    };
    Plan { every, frequent, rr, probes, dtc }
}

fn print_plan(pre: &str, o: &LogOpts, p: &Plan) {
    // ~0.115 s per answered item on this cable (measured 2026-12-08: ~520 replies/min)
    let per_cycle = p.every.len() as f64 + p.frequent.len() as f64 / 3.0 + 2.0f64.min(p.rr.len() as f64) + if p.probes.is_empty() { 0.0 } else { 3.0 };
    println!("{pre}LOG-PLAN pack={} every-cycle={} frequent-every-3rd={} rotation={} probes={} dtc-ecus={} est-cycle={:.1}s",
        o.pack.display(), p.every.len(), p.frequent.len(), p.rr.len(), p.probes.len(), p.dtc.len(), per_cycle * 0.115);
    let mut by: std::collections::BTreeMap<String, Vec<String>> = Default::default();
    for (tier, v) in [("every", &p.every), ("frequent", &p.frequent), ("rotation", &p.rr)] {
        for i in v.iter() {
            let k = i.key();
            let (id, req) = k.split_once(' ').unwrap_or((&k, ""));
            by.entry(format!("{id} {tier}")).or_default().push(req.to_string());
        }
    }
    for (k, v) in by {
        println!("{pre}LOG-PLAN {k} ({}): {}", v.len(), v.join(","));
    }
}

/// Continuous read-only recording. See LOG_HELP for tiers and flags.
fn phase_log(s: &mut Scan, o: &mut LogOpts) {
    let vin = read_vin(s);
    match &vin {
        Some(v) => println!("{}VIN {v}", s.pre()),
        None => println!("{}VIN unknown (no reply to 09 02); no journal entry", s.pre()),
    }
    if o.auto_pack {
        match vin.as_deref().and_then(match_pack) {
            Some(p) => o.pack = p,
            None => println!("{}PACK no pack matches this VIN; using {}", s.pre(), o.pack.display()),
        }
    }
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let Some(v) = &vin {
        journal_add(v, &o.pack, &format!("log started -> `{}` (pack {}, args: {})", log_name(), stem(&o.pack), args.join(" ")));
    }
    println!("{}## PHASE log minutes={} full={} probe={} core={} pack={}", s.pre(),
        o.minutes.map(|m| m.to_string()).unwrap_or("unlimited".into()), o.full, o.probe, o.core, o.pack.display());
    let plan = build_plan(o);
    print_plan(&s.pre(), o, &plan);
    let Plan { mut every, frequent, mut rr, mut probes, dtc } = plan;
    let start = Instant::now();
    let mut cycle: u64 = 0;
    let mut rr_pos = 0usize;
    let mut misses: std::collections::HashMap<String, u8> = Default::default();
    let mut found = 0u32;
    loop {
        if let Some(m) = o.minutes {
            if start.elapsed().as_secs_f64() >= m * 60.0 {
                if let Some(v) = &vin {
                    journal_add(v, &o.pack, &format!("log finished -> `{}`: {cycle} cycles in {m} min, {found} new items saved to the pack", log_name()));
                }
                break;
            }
        }
        let mut ok = 0;
        let mut todo: Vec<Item> = every.clone();
        if cycle % 3 == 0 {
            todo.extend(frequent.iter().cloned());
        }
        for _ in 0..2 {
            if !rr.is_empty() {
                todo.push(rr[rr_pos % rr.len()].clone());
                rr_pos += 1;
            }
        }
        if o.dtc_every > 0 && cycle % o.dtc_every == 0 {
            todo.extend(dtc.iter().cloned());
        }
        for i in &todo {
            if s.ask(i.tx, i.rx(), i.ext, &i.req, 800).is_some() {
                ok += 1;
            }
        }
        if ok == 0 && !todo.is_empty() {
            println!("{}IDLE no replies this cycle; retry in 3 s", s.pre());
            std::thread::sleep(Duration::from_secs(3));
            cycle += 1;
            continue;
        }
        // Discovery: one probe per cycle (three when nothing else is being read); two chances each.
        for _ in 0..if todo.is_empty() { 3 } else { 1 } {
            let Some(p) = probes.pop_front() else { break };
            let r = s.ask(p.tx, p.rx(), p.ext, &p.req, 300); // ECUs answer in <100 ms
            if positive(&r, p.req[0]) {
                println!("{}FOUND-ITEM {}", s.pre(), p.key());
                found += 1;
                pack_add_item(&o.pack, &p, "rotation");
                if o.full { every.push(p) } else { rr.push(p) }
            } else if !matches!(&r, Some(v) if v.first() == Some(&0x7F)) {
                let n = misses.entry(p.key()).or_insert(0);
                *n += 1;
                if *n < 2 {
                    probes.push_back(p);
                }
            }
            if probes.is_empty() {
                println!("{}PROBES-DONE every={} rotation={}", s.pre(), every.len(), rr.len());
            }
        }
        cycle += 1;
    }
}

/// `ths-scan pack-new`: build a data pack for an unknown car by scanning it (read-only).
struct PackNewOpts {
    out: std::path::PathBuf,
    name: String,
    ids: Vec<u16>,
    gateway: Option<u16>,
    lids: (u8, u8),
}

fn parse_range16(s: &str) -> Vec<u16> {
    let mut v = vec![];
    for part in s.split(',') {
        match part.split_once('-') {
            Some((a, b)) => {
                if let (Ok(a), Ok(b)) = (u16::from_str_radix(a, 16), u16::from_str_radix(b, 16)) {
                    v.extend(a..=b);
                }
            }
            None => v.extend(u16::from_str_radix(part, 16).ok()),
        }
    }
    v
}

fn phase_pack_new(s: &mut Scan, o: &PackNewOpts) {
    println!("{}## PHASE pack-new out={} ids={} gateway={:?}", s.pre(), o.out.display(), o.ids.len(), o.gateway);
    let vin = read_vin(s);
    println!("{}PACK-NEW VIN {}", s.pre(), vin.as_deref().unwrap_or("?"));
    // 1. Which request IDs answer at all (tester present, read DTCs, OBD bitmap)?
    let mut ecus: Vec<(u16, Option<u8>)> = vec![];
    let mut dtc_ecus = vec![];
    for &tx in &o.ids {
        let rx = tx + 8;
        let mut hit = false;
        for req in [&[0x3E][..], &[0x13][..], &[0x01, 0x00][..]] {
            if let Some(r) = s.ask(tx, rx, None, req, 250) {
                hit = true;
                if req[0] == 0x13 && r.first() == Some(&0x53) {
                    dtc_ecus.push(format!("{tx:03X}"));
                }
                break;
            }
        }
        if hit {
            println!("{}PACK-NEW ECU {tx:03X}", s.pre());
            ecus.push((tx, None));
            if !dtc_ecus.contains(&format!("{tx:03X}")) && s.ask(tx, rx, None, &[0x13], 600).is_some_and(|r| r.first() == Some(&0x53)) {
                dtc_ecus.push(format!("{tx:03X}"));
            }
        }
    }
    if let Some(gw) = o.gateway {
        for a in 0x00u8..=0xFF {
            if s.ask(gw, gw + 8, Some(a), &[0x3E], 150).is_some() {
                println!("{}PACK-NEW ECU {gw:03X}/{a:02X}", s.pre());
                ecus.push((gw, Some(a)));
                if s.ask(gw, gw + 8, Some(a), &[0x13], 600).is_some_and(|r| r.first() == Some(&0x53)) {
                    dtc_ecus.push(format!("{gw:03X}/{a:02X}"));
                }
            }
        }
    }
    // 2. Items: supported OBD PIDs, then every 0x21 local id that answers (two tries each).
    let mut items: Vec<serde_json::Value> = vec![];
    let mut core_done = false;
    for &(tx, ext) in &ecus {
        let id = match ext { Some(a) => format!("{tx:03X}/{a:02X}"), None => format!("{tx:03X}") };
        if ext.is_none() {
            let mut base = 0u8;
            let mut pids = vec![];
            while let Some(v) = s.ask(tx, tx + 8, None, &[0x01, base], 800).filter(|v| v.len() >= 6 && v[0] == 0x41) {
                let bits = u32::from_be_bytes([v[2], v[3], v[4], v[5]]);
                pids.extend((0..32u32).filter(|i| bits & (1 << (31 - i)) != 0).map(|i| base as u32 + i + 1).filter(|p| p % 0x20 != 0));
                if bits & 1 == 0 || base >= 0xC0 { break }
                base += 0x20;
            }
            let is_core = !core_done && pids.contains(&0x0D) && pids.contains(&0x0C);
            for p in &pids {
                let tier = if is_core && [0x0D, 0x0C, 0x04].contains(p) { "every" } else { "rotation" };
                items.push(serde_json::json!({"ecu": id, "req": format!("01{p:02X}"), "tier": tier}));
            }
            core_done |= is_core;
            println!("{}PACK-NEW {id} OBD PIDs {}", s.pre(), pids.len());
        }
        let mut found = 0;
        for lid in o.lids.0..=o.lids.1 {
            for _ in 0..2 {
                let r = s.ask(tx, tx + 8, ext, &[0x21, lid], 300);
                if positive(&r, 0x21) {
                    items.push(serde_json::json!({"ecu": id, "req": format!("21{lid:02X}"), "tier": "rotation"}));
                    found += 1;
                    break;
                }
                if matches!(&r, Some(v) if v.first() == Some(&0x7F)) { break }
            }
        }
        println!("{}PACK-NEW {id} 0x21 items {found}", s.pre());
    }
    let ecu_ids: Vec<String> = ecus.iter().map(|&(t, e)| match e { Some(a) => format!("{t:03X}/{a:02X}"), None => format!("{t:03X}") }).collect();
    let slug = o.out.file_stem().map(|x| x.to_string_lossy().to_string()).unwrap_or("new-pack".into());
    let pack = serde_json::json!({
        "pack": slug,
        "name": o.name,
        "version": 1,
        "created_ms": now_ms() as u64,
        "notes": "Generated by `ths-scan pack-new`. Add decoding rules to `signals`/`derived` as you learn them (see packs/README.md).",
        "include": ["obd2-generic"],
        "match": {"vin_prefix": vin.as_ref().map(|v| vec![v[..8].to_string()]).unwrap_or_default()},
        "vin": vin,
        "bus": {"protocol": "iso15765", "bitrate": 500000, "id_bits": 11, "rx_offset": 8},
        "ecus": ecu_ids.iter().map(|e| serde_json::json!({"id": e, "name": ""})).collect::<Vec<_>>(),
        "dtc": {"req": "13", "ecus": dtc_ecus},
        "discover": {"service": "21", "from": format!("{:02X}", o.lids.0), "to": format!("{:02X}", o.lids.1), "ecus": ecu_ids},
        "mirror": [],
        "raw_dump": ["21", "22"],
        "items": items,
        "signals": [],
        "derived": [],
        "dtc_text": {}
    });
    write_pack(&o.out, &pack);
    if let Some(v) = &vin {
        let n = pack["items"].as_array().map(|a| a.len()).unwrap_or(0);
        journal_add(v, &o.out, &format!("pack-new wrote `{}`: {} ECUs, {n} items -> `{}`", stem(&o.out), ecu_ids.len(), log_name()));
    }
    println!("{}PACK-NEW wrote {} ({} ECUs, {} items)", s.pre(), o.out.display(), ecu_ids.len(), pack["items"].as_array().map(|a| a.len()).unwrap_or(0));
}

fn pack_show(p: &std::path::Path) {
    let v = read_pack(p);
    let items = pack_items(&v);
    println!("pack {} — {}", v["pack"].as_str().unwrap_or("?"), v["name"].as_str().unwrap_or(""));
    println!("file {}", p.display());
    println!("match VIN prefix {:?}; includes {:?}", str_list(&v["match"]["vin_prefix"]), str_list(&v["include"]));
    let mut by: std::collections::BTreeMap<String, [usize; 3]> = Default::default();
    for (i, t) in &items {
        let k = i.key();
        let e = by.entry(k.split_once(' ').unwrap().0.to_string()).or_default();
        e[match t.as_str() { "every" => 0, "frequent" => 1, _ => 2 }] += 1;
    }
    let names: std::collections::HashMap<String, String> = v["ecus"].as_array().map(|a| a.iter().filter_map(|e| Some((e["id"].as_str()?.to_string(), e["name"].as_str().unwrap_or("").to_string()))).collect()).unwrap_or_default();
    println!("ECU      every frequent rotation  name");
    for (k, c) in by {
        println!("{k:8} {:5} {:8} {:8}  {}", c[0], c[1], c[2], names.get(&k).cloned().unwrap_or_default());
    }
    println!("decoding rules: {} signals, {} derived; DTC ECUs {:?}; discovery {} {}..{} on {:?}",
        v["signals"].as_array().map(|a| a.len()).unwrap_or(0), v["derived"].as_array().map(|a| a.len()).unwrap_or(0),
        str_list(&v["dtc"]["ecus"]), v["discover"]["service"], v["discover"]["from"], v["discover"]["to"], str_list(&v["discover"]["ecus"]));
}

fn main() {
    let all: Vec<String> = std::env::args().skip(1).collect();
    let mut o = LogOpts {
        minutes: None, full: false, ecus: None, items: None, probe: true, core: true, dtc_every: 300,
        pack: pack_path(None), auto_pack: false,
    };
    let mut pn = PackNewOpts {
        out: "new-pack.json".into(), name: "Unnamed vehicle".into(),
        ids: parse_range16("700-7F7"), gateway: Some(0x750), lids: (0x01, 0xFF),
    };
    let mut list = false;
    let mut pos = vec![];
    let mut args_it = all.iter();
    while let Some(a) = args_it.next() {
        match a.as_str() {
            "--minutes" => o.minutes = args_it.next().and_then(|v| v.parse().ok()).filter(|m: &f64| *m > 0.0),
            "--full" => o.full = true,
            "--ecus" => o.ecus = args_it.next().map(|v| v.split(',').filter_map(parse_ecu).collect()),
            "--items" => o.items = args_it.next().map(|v| parse_items(v)),
            "--no-probe" => o.probe = false,
            "--no-core" => o.core = false,
            "--dtc-every" => o.dtc_every = args_it.next().and_then(|v| v.parse().ok()).unwrap_or(300),
            "--list" => list = true,
            "--pack" => match args_it.next().map(String::as_str) {
                Some("auto") => o.auto_pack = true,
                n => o.pack = pack_path(n),
            },
            "--name" => pn.name = args_it.next().cloned().unwrap_or_default(),
            "--ids" => pn.ids = args_it.next().map(|v| parse_range16(v)).unwrap_or_default(),
            "--gateway" => pn.gateway = args_it.next().and_then(|v| u16::from_str_radix(v, 16).ok()),
            "--no-gateway" => pn.gateway = None,
            "--lids" => {
                if let Some(r) = args_it.next().map(|v| parse_range16(v)) {
                    if let (Some(&a), Some(&b)) = (r.first(), r.last()) {
                        pn.lids = (a as u8, b as u8);
                    }
                }
            }
            "--quick" => pn.ids = parse_range16("7E0-7E7,7B0,7B2,7B4,7A0-7A2,780-783,790,791,7C0,7C4,7C6,7C8,7D0,7D2"),
            "--help" | "-h" => {
                println!("{LOG_HELP}");
                return;
            }
            f if f.starts_with("--") => {
                println!("unknown flag {f}\n{LOG_HELP}");
                std::process::exit(2);
            }
            _ => pos.push(a.clone()),
        }
    }
    if pos.first().map(String::as_str) == Some("pack-show") {
        pack_show(&o.pack);
        return;
    }
    if list {
        print_plan("", &o, &build_plan(&o));
        return;
    }
    if pos.first().map(String::as_str) == Some("pack-new") {
        // pack-new OUT.json [port]
        if pos.len() < 2 {
            println!("usage: ths-scan pack-new OUT.json [port] [--name TEXT] [--ids 700-7F7] [--gateway 750|--no-gateway] [--lids 01-FF] [--quick]");
            std::process::exit(2);
        }
        let out = pos.remove(1);
        pn.out = if out.contains('/') { out.into() } else { packs_dir().join(if out.ends_with(".json") { out } else { format!("{out}.json") }) };
    }
    let mut args = pos.into_iter();
    let phase = args.next().unwrap_or_else(|| "all".into());
    let port = args.next().unwrap_or_else(|| {
        std::fs::read_dir("/dev")
            .ok()
            .and_then(|rd| {
                rd.filter_map(|e| e.ok())
                    .map(|e| e.file_name().to_string_lossy().into_owned())
                    .find(|n| n.starts_with("cu.usbserial-") || n.starts_with("ttyUSB"))
            })
            .map(|n| format!("/dev/{n}"))
            .unwrap_or_else(|| "/dev/ttyUSB0".into())
    });
    println!("port {port} phase {phase}");
    let dev = match Device::open(port.clone()) {
        Ok(d) => d,
        Err(e) => {
            println!("CABLE-FAIL {e}");
            std::process::exit(1);
        }
    };
    println!("firmware {}", dev.firmware_version().unwrap_or_else(|e| format!("? ({e})")));
    dev.close();
    let mut s = Scan { port, dev: None, tp: None, cur: (0x7E0, 0x7E8, None), live: phase == "log" || phase == "pack-new" };
    while !s.open() {
        if !s.live {
            println!("CAN-CONNECT-FAIL");
            std::process::exit(1);
        }
        println!("{}WAIT CAN connect failed; retry in 5 s", s.pre());
        std::thread::sleep(Duration::from_secs(5));
    }
    match phase.as_str() {
        "obd" => phase_obd(&mut s),
        "modules" => phase_modules(&mut s),
        "hybrid" => phase_hybrid(&mut s),
        "log" => phase_log(&mut s, &mut o),
        "pack-new" => phase_pack_new(&mut s, &pn),
        "retry" => phase_retry(&mut s, &std::env::var("RETRY").unwrap_or_default()),
        _ => {
            phase_obd(&mut s);
            phase_modules(&mut s);
            phase_hybrid(&mut s);
        }
    }
    s.tp = None;
    if let Some(d) = s.dev.take() {
        d.close();
    }
    println!("SCAN-DONE {phase}");
}
