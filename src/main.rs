//! Lisan_MCP stdio MCP server entrypoint.
//! All logs go STRICTLY to stderr so stdout carries pure JSON-RPC 2.0.

use std::env;
use std::path::PathBuf;
use std::sync::Arc;

use anyhow::{Context, Result};
use rmcp::{transport::stdio, ServiceExt};

use lisan_mcp::brain_a::BrainA;
use lisan_mcp::db::LisanDb;
use lisan_mcp::morph::MorphAnalyzer;
use lisan_mcp::oov::load_glossary_toml;
use lisan_mcp::rules::RuleEngine;
use lisan_mcp::server::LisanServer;

struct CliArgs {
    db_path: PathBuf,
    classical_db: Option<PathBuf>,
    wiktionary_db: Option<PathBuf>,
    openiti_nc_db: Option<PathBuf>,
    wikidata_db: Option<PathBuf>,
    no_nc: bool,
    glossary_path: Option<PathBuf>,
}

fn parse_cli_args() -> CliArgs {
    let args: Vec<String> = env::args().skip(1).collect();
    let mut db_path: Option<PathBuf> = None;
    let mut classical_db: Option<PathBuf> = None;
    let mut wiktionary_db: Option<PathBuf> = None;
    let mut openiti_nc_db: Option<PathBuf> = None;
    let mut wikidata_db: Option<PathBuf> = None;
    let mut no_nc = false;
    let mut no_wikidata = false;
    let mut glossary_path: Option<PathBuf> = None;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--db" => {
                if let Some(p) = args.get(i + 1) {
                    db_path = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--classical-db" => {
                if let Some(p) = args.get(i + 1) {
                    classical_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--wiktionary-db" => {
                if let Some(p) = args.get(i + 1) {
                    wiktionary_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--openiti-nc-db" => {
                if let Some(p) = args.get(i + 1) {
                    openiti_nc_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--wikidata-db" => {
                if let Some(p) = args.get(i + 1) {
                    wikidata_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--no-nc" => {
                no_nc = true;
            }
            "--no-wikidata" => {
                no_wikidata = true;
            }
            "--glossary" => {
                if let Some(p) = args.get(i + 1) {
                    glossary_path = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            _ => {}
        }
        i += 1;
    }

    let resolved_db = db_path
        .or_else(|| {
            env::var("LISAN_DB_PATH")
                .ok()
                .filter(|s| !s.trim().is_empty())
                .map(PathBuf::from)
        })
        .unwrap_or_else(|| {
            let cwd_db = PathBuf::from("data").join("lisan_core.db");
            if cwd_db.exists() {
                return cwd_db;
            }
            if let Ok(exe) = env::current_exe() {
                if let Some(parent) = exe.parent() {
                    let beside = parent.join("lisan_core.db");
                    if beside.exists() {
                        return beside;
                    }
                    let repo_rel = parent.join("..").join("..").join("data").join("lisan_core.db");
                    if repo_rel.exists() {
                        return repo_rel;
                    }
                }
            }
            cwd_db
        });

    let packs_dir = resolved_db.parent().map(|p| p.join("packs"));
    let auto_pack = |name: &str| {
        packs_dir
            .as_ref()
            .map(|d| d.join(name))
            .filter(|p| p.exists())
    };

    let resolved_classical = classical_db.or_else(|| auto_pack("pack_classical.db"));
    let resolved_wiki = wiktionary_db.or_else(|| auto_pack("pack_arwiktionary.db"));
    let resolved_nc = if no_nc {
        None
    } else {
        openiti_nc_db.or_else(|| auto_pack("pack_openiti_nc.db"))
    };
    let resolved_wikidata = if no_wikidata {
        None
    } else {
        wikidata_db.or_else(|| auto_pack("pack_wikidata_ar.db"))
    };

    CliArgs {
        db_path: resolved_db,
        classical_db: resolved_classical,
        wiktionary_db: resolved_wiki,
        openiti_nc_db: resolved_nc,
        wikidata_db: resolved_wikidata,
        no_nc,
        glossary_path,
    }
}

fn resolved_brains_dir(db_path: &std::path::Path) -> Option<PathBuf> {
    let rel = db_path.parent().map(|p| p.join("models").join("brains_v2"));
    if let Some(d) = rel.filter(|p| p.join("brain_a_v2_pos.bin").exists()) {
        return Some(d);
    }
    let cwd = PathBuf::from("data").join("models").join("brains_v2");
    if cwd.join("brain_a_v2_pos.bin").exists() {
        return Some(cwd);
    }
    None
}

#[tokio::main]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_writer(std::io::stderr)
        .with_ansi(false)
        .init();

    let cli = parse_cli_args();
    let mut packs: Vec<(&str, &std::path::Path)> = Vec::new();
    if let Some(ref p) = cli.classical_db {
        packs.push(("classical", p.as_path()));
    }
    if let Some(ref p) = cli.wiktionary_db {
        packs.push(("wiktionary", p.as_path()));
    }
    if let Some(ref p) = cli.openiti_nc_db {
        packs.push(("openiti_nc", p.as_path()));
    }
    if let Some(ref p) = cli.wikidata_db {
        packs.push(("wikidata", p.as_path()));
    }

    let db = Arc::new(
        LisanDb::open_readonly_with_packs(&cli.db_path, &packs)
            .with_context(|| format!("Could not open DB at {}", cli.db_path.display()))?,
    );
    let rules = db.load_rules().context("Failed to load rules from DB")?;
    let rule_count = rules.len();
    let morph = Arc::new(db.load_morph_analyzer().unwrap_or_else(|_| MorphAnalyzer::empty()));
    let brains_dir = resolved_brains_dir(&cli.db_path);
    let brain_a = Arc::new(
        brains_dir
            .as_deref()
            .and_then(|d| BrainA::load_dir(d).ok())
            .unwrap_or_else(BrainA::empty),
    );
    let glossary = match cli.glossary_path {
        Some(ref gp) => load_glossary_toml(gp)?,
        None => Vec::new(),
    };
    let glossary_len = glossary.len();
    let engine = Arc::new(
        RuleEngine::from_rules(rules)
            .with_layer2(Arc::clone(&db), Arc::clone(&morph), glossary)
            .with_brain_a(Arc::clone(&brain_a)),
    );

    tracing::info!(
        "lisan-mcp {} started (db={}, packs={:?}, no_nc={}, rules={}, quran_ngrams={}, surface_hashes={}, morph={}, prefixes={}, suffixes={}, brain_a_heads={}, wikidata_entities={}, glossary={})",
        env!("CARGO_PKG_VERSION"),
        cli.db_path.display(),
        db.attached_pack_names(),
        cli.no_nc,
        rule_count,
        engine.quran_ngram_count(),
        engine.known_surface_count(),
        morph.is_enabled(),
        morph.prefix_count(),
        morph.suffix_count(),
        brain_a.head_count(),
        db.wikidata_entity_count(),
        glossary_len
    );

    let server = LisanServer::new(db, morph, brain_a, engine);
    let running = server.serve(stdio()).await?;
    running.waiting().await?;
    Ok(())
}
