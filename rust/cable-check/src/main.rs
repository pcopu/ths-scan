//! Cable-only check for the Mini-VCI: reset + DES handshake, then read the
//! firmware identity. Sends nothing to the car (no channel is opened).
//! Usage: cable-check [port]   (default: first /dev/cu.usbserial-* or /dev/ttyUSB0)
use rmvci_core::Device;

fn default_port() -> String {
    if let Ok(rd) = std::fs::read_dir("/dev") {
        let mut v: Vec<String> = rd
            .filter_map(|e| e.ok())
            .map(|e| e.file_name().to_string_lossy().into_owned())
            .filter(|n| n.starts_with("cu.usbserial-"))
            .map(|n| format!("/dev/{n}"))
            .collect();
        v.sort();
        if let Some(p) = v.into_iter().next() {
            return p;
        }
    }
    "/dev/ttyUSB0".into()
}

fn main() {
    let port = std::env::args().nth(1).unwrap_or_else(default_port);
    println!("port: {port}");
    let dev = match Device::open(port.clone()) {
        Ok(d) => d,
        Err(e) => {
            println!("CABLE-FAIL open/handshake: {e}");
            std::process::exit(1);
        }
    };
    println!("handshake: OK (session key established)");
    match dev.firmware_version() {
        Ok(v) => println!("firmware: {v}"),
        Err(e) => println!("firmware read failed: {e}"),
    }
    let released = dev.close();
    println!("port released: {released}");
    println!("CABLE-OK");
}
