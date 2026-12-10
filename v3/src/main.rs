use airport_v3::model::Ctx;
use anyhow::Result;

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        // Rebuilds the API tables from the public sources; needs no loaded snapshot.
        #[cfg(feature = "refresh")]
        Some("refresh") => airport_v3::refresh::run(&args[1..])?,
        #[cfg(not(feature = "refresh"))]
        Some("refresh") => {
            anyhow::bail!("`refresh` is not in this build; rebuild with `cargo build --release --features refresh`")
        }
        Some("brief") => print!("{}", airport_v3::brief::brief(&Ctx::load(None)?)?),
        Some("serve") => airport_v3::server::serve(&Ctx::load(None)?, &args[1..])?,
        Some("eval") => {
            let keyless = std::env::var("OPENAI_API_KEY").map_or(true, |key| key.trim().is_empty());
            if keyless && !args.iter().any(|a| a == "--offline") {
                anyhow::bail!(
                    "the live eval needs OPENAI_API_KEY; run `airport eval --offline` to check the set without one"
                );
            }
            airport_v3::eval::run(&args[1..])?
        }
        Some("chat") | None => airport_v3::agent::chat(&Ctx::load(None)?)?,
        Some(other) => {
            anyhow::bail!(
                "unknown command `{other}`; use `brief`, `chat`, `serve [--port 8080]`, `eval [--offline] [--out FILE]` or `refresh [--check] [--out DIR]`"
            )
        }
    }
    Ok(())
}
