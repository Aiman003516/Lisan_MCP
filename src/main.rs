//! Lisan_MCP stdio MCP server entrypoint.
//! All logs go STRICTLY to stderr so stdout carries pure JSON-RPC 2.0.

use std::env;
use std::path::PathBuf;
use std::sync::Arc;

use anyhow::{Context, Result};
use rmcp::{transport::stdio, ServiceExt};

use lisan_mcp::brain_a::BrainA;
use lisan_mcp::db::{LicensePolicy, LisanDb};
use lisan_mcp::fasttext::FastText;
use lisan_mcp::layers::build_default_pipeline;
use lisan_mcp::morph::MorphAnalyzer;
use lisan_mcp::oov::load_glossary_toml;
use lisan_mcp::server::LisanServer;

struct CliArgs {
    db_path: PathBuf,
    classical_db: Option<PathBuf>,
    wiktionary_db: Option<PathBuf>,
    openiti_nc_db: Option<PathBuf>,
    wikidata_db: Option<PathBuf>,
    geonames_db: Option<PathBuf>,
    camel_freq_db: Option<PathBuf>,
    conceptnet_db: Option<PathBuf>,
    gulf_db: Option<PathBuf>,
    arwiki_db: Option<PathBuf>,
    heritage_db: Option<PathBuf>,
    fasttext_bin: Option<PathBuf>,
    policy: LicensePolicy,
    glossary_path: Option<PathBuf>,
}

fn parse_cli_args() -> CliArgs {
    let args: Vec<String> = env::args().skip(1).collect();
    let mut db_path: Option<PathBuf> = None;
    let mut classical_db: Option<PathBuf> = None;
    let mut wiktionary_db: Option<PathBuf> = None;
    let mut openiti_nc_db: Option<PathBuf> = None;
    let mut wikidata_db: Option<PathBuf> = None;
    let mut geonames_db: Option<PathBuf> = None;
    let mut camel_freq_db: Option<PathBuf> = None;
    let mut conceptnet_db: Option<PathBuf> = None;
    let mut gulf_db: Option<PathBuf> = None;
    let mut arwiki_db: Option<PathBuf> = None;
    let mut heritage_db: Option<PathBuf> = None;
    let mut fasttext_bin: Option<PathBuf> = None;
    let mut policy = LicensePolicy::default();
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
            "--geonames-db" => {
                if let Some(p) = args.get(i + 1) {
                    geonames_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--camel-freq-db" => {
                if let Some(p) = args.get(i + 1) {
                    camel_freq_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--conceptnet-db" => {
                if let Some(p) = args.get(i + 1) {
                    conceptnet_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--gulf-db" => {
                if let Some(p) = args.get(i + 1) {
                    gulf_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--arwiki-db" => {
                if let Some(p) = args.get(i + 1) {
                    arwiki_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--heritage-db" => {
                if let Some(p) = args.get(i + 1) {
                    heritage_db = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--fasttext-bin" => {
                if let Some(p) = args.get(i + 1) {
                    fasttext_bin = Some(PathBuf::from(p));
                    i += 1;
                }
            }
            "--no-nc" => policy.no_nc = true,
            "--no-gpl" => policy.no_gpl = true,
            "--no-sa" => policy.no_sa = true,
            "--commercial-strict" => {
                policy.no_nc = true;
                policy.no_gpl = true;
            }
            "--no-wikidata" => no_wikidata = true,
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

    let resolved_fasttext = if policy.no_sa {
        None
    } else {
        fasttext_bin.or_else(|| {
            resolved_db
                .parent()
                .map(|p| {
                    p.join("models")
                        .join("fasttext_w2")
                        .join("fasttext_ar_150k_128d_int8.bin")
                })
                .filter(|p| p.exists())
        })
    };

    CliArgs {
        db_path: resolved_db,
        classical_db: classical_db.or_else(|| auto_pack("pack_classical.db")),
        wiktionary_db: wiktionary_db.or_else(|| auto_pack("pack_arwiktionary.db")),
        openiti_nc_db: openiti_nc_db.or_else(|| auto_pack("pack_openiti_nc.db")),
        wikidata_db: if no_wikidata {
            None
        } else {
            wikidata_db.or_else(|| auto_pack("pack_wikidata_ar.db"))
        },
        geonames_db: geonames_db.or_else(|| auto_pack("pack_geonames_ar.db")),
        camel_freq_db: camel_freq_db.or_else(|| auto_pack("pack_camel_freq_sa.db")),
        conceptnet_db: conceptnet_db.or_else(|| auto_pack("pack_conceptnet_ar_sa.db")),
        gulf_db: gulf_db.or_else(|| auto_pack("pack_gulf_dialect.db")),
        arwiki_db: arwiki_db.or_else(|| auto_pack("pack_arwiki_pmi_sa.db")),
        heritage_db: heritage_db.or_else(|| auto_pack("pack_heritage_core.db")),
        fasttext_bin: resolved_fasttext,
        policy,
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
    for (alias, opt) in [
        ("classical", &cli.classical_db),
        ("wiktionary", &cli.wiktionary_db),
        ("openiti_nc", &cli.openiti_nc_db),
        ("wikidata", &cli.wikidata_db),
        ("geonames", &cli.geonames_db),
        ("camel_freq", &cli.camel_freq_db),
        ("conceptnet", &cli.conceptnet_db),
        ("gulf", &cli.gulf_db),
        ("arwiki", &cli.arwiki_db),
        ("heritage", &cli.heritage_db),
    ] {
        if let Some(ref p) = opt {
            packs.push((alias, p.as_path()));
        }
    }

    let db = Arc::new(
        LisanDb::open_readonly_with_policy(&cli.db_path, &packs, cli.policy)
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
    let fasttext = Arc::new(
        cli.fasttext_bin
            .as_deref()
            .and_then(|p| FastText::load_file(p).ok())
            .unwrap_or_else(FastText::empty),
    );
    let pipeline = Arc::new(build_default_pipeline(
        rules,
        Some(Arc::clone(&db)),
        Arc::clone(&morph),
        Arc::clone(&brain_a),
        Arc::clone(&fasttext),
        glossary,
    ));

    tracing::info!(
        "lisan-mcp {} started (db={}, packs={:?}, no_nc={}, no_gpl={}, no_sa={}, layers={:?}, rules={}, quran_ngrams={}, surface_hashes={}, morph={}, prefixes={}, suffixes={}, brain_a_heads={}, fasttext_vocab={}, wikidata_entities={}, glossary={})",
        env!("CARGO_PKG_VERSION"),
        cli.db_path.display(),
        db.attached_pack_names(),
        cli.policy.no_nc,
        cli.policy.no_gpl,
        cli.policy.no_sa,
        pipeline.layer_ids(),
        rule_count,
        pipeline.quran_ngram_count(),
        pipeline.known_surface_count(),
        morph.is_enabled(),
        morph.prefix_count(),
        morph.suffix_count(),
        brain_a.head_count(),
        fasttext.vocab_len(),
        db.wikidata_entity_count(),
        glossary_len
    );

    let server = LisanServer::new(db, morph, brain_a, pipeline);
    let running = server.serve(stdio()).await?;
    running.waiting().await?;
    Ok(())
}
