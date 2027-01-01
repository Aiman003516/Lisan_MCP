# Error Taxonomy & Confidence Levels

`Lisan_MCP` aligns rule IDs with:
- **ARETA** (Belkebir & Habash, CoNLL 2021, MIT): `OH`, `OT`, `OA`, `OW`, `OR`, `OM`, `MG`, `SP`, `PC`, `PT`, `PM`, `XT`, `XF`, `MI`, `SW`.
- **ArabiGEE** (hierarchical 4-dimension explanation path: `Orthography / Morphology / Syntax / Style > ...`).

## Writer-Facing Confidence Levels

| Level | Severity | Meaning | Allowed AI Action |
| :--- | :--- | :--- | :--- |
| `L1` | `error` | Undisputed deterministic orthography, punctuation, waw-spacing, or Unicode error | May apply when user requests editing |
| `L2` | `error` / `warning` | Morphology/grammar check (Layer 3–4, benchmark-gated) | Propose with explanation & source |
| `L3` | `style_advisory` / `warning` | Accepted Academy doublet, stylistic preference, duplicate word, or document consistency drift | Present as optional choice only |
| `L4` | advisory | Context-dependent / opt-in neural hint (Layer 6) | Human review only; never auto-apply |
