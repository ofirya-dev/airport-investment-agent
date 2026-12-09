use anyhow::Result;
use airport_v3::model::Ctx;

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let ctx = Ctx::load(None)?;
    match args.first().map(String::as_str) {
        Some("brief") => print!("{}", airport_v3::brief::brief(&ctx)?),
        Some("chat") | None => airport_v3::agent::chat(&ctx)?,
        Some(other) => anyhow::bail!("unknown command `{other}`; use `brief` or `chat`"),
    }
    Ok(())
}
