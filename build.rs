fn main() {
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut res = winresource::WindowsResource::new();
        res.set_icon("windows/agent.ico");
        res.set("ProductName", "Agent");
        res.set("FileDescription", "Agent");
        if let Err(e) = res.compile() {
            println!("cargo:warning=could not add the program icon: {}", e);
        }
    }
}
