fn main() {
    let a: Vec<String> = std::env::args().collect();
    let datos = std::fs::read(&a[1]).unwrap();
    match combinador_wasm::combinar(datos, a.get(3).map(|m| m == "mitad").unwrap_or(true)) {
        Ok((pdf, h)) => { std::fs::write(&a[2], pdf).unwrap(); println!("OK {h} hojas"); }
        Err(e) => println!("ERROR: {e}"),
    }
}
