# CLAUDE.md

Guidance for working in this repository.

## What this is

`bio-mcp` is a Model Context Protocol (MCP) server that connects Claude to live
bioinformatics databases — **NCBI Entrez** (via Biopython) and the **Ensembl
REST API** (via httpx). It exposes four tools: `search_gene`, `fetch_sequence`,
`search_literature`, and `get_variant_info`. See `README.md` for user-facing
docs and Claude Desktop/Code setup.

## Commands

```bash
uv venv && uv pip install -e ".[dev]"   # set up env + dev deps
pytest tests/test_unit.py               # offline tests (no network)
NCBI_EMAIL=you@example.com pytest       # full suite incl. live API tests
NCBI_EMAIL=you@example.com bio-mcp      # run the server (stdio transport)
```

`NCBI_EMAIL` is **required** at runtime — NCBI E-utilities reject anonymous
access and `ncbi._configure()` raises if it's unset. Integration tests are
skipped automatically when it's missing.

### Editable-install gotcha

If `import bio_mcp` fails after `uv pip install -e .`, re-run with
`uv pip install -e . --reinstall`. A cached "audit" install can skip generating
the `_editable_impl_bio_mcp.pth` path file, leaving the package unimportable.

## Architecture

Source lives in `src/bio_mcp/` (src-layout, hatchling build):

- **`server.py`** — the `FastMCP` instance and the four `@mcp.tool()` functions.
  This is the only layer that formats output (Markdown) and orchestrates calls
  across both databases. `main()` is the `bio-mcp` console-script entry point.
- **`ncbi.py`** — all NCBI Entrez access. Returns plain dicts/lists; no
  formatting. See conventions below.
- **`ensembl.py`** — async Ensembl REST client.
- **`species.py`** — maps friendly names ("human") to NCBI ("Homo sapiens") and
  Ensembl ("homo_sapiens") conventions.
- **`config.py`** — env-driven settings, read once; loads `.env` if present.

### Key conventions

- **NCBI is synchronous; never block the event loop.** `Bio.Entrez` is
  blocking, so every NCBI call goes through `ncbi._run()` which dispatches to
  `asyncio.to_thread`. Add new NCBI work as a `_*_sync` function and wrap it the
  same way — don't call Entrez directly from a coroutine.
- **Separation of concerns:** client modules (`ncbi`, `ensembl`) return data
  structures; `server.py` does all rendering and cross-database orchestration
  (e.g. `search_gene` merges the Ensembl gene ID; `get_variant_info` appends
  nearby Ensembl genes). Keep formatting out of the client modules.
- **Ensembl client is loop-aware.** `_get_client()` rebuilds the shared
  `httpx.AsyncClient` if the running event loop changed, so it survives
  per-test loops. Don't cache it in a way that assumes a single loop.
- **Tools degrade gracefully.** Each tool wraps its body and returns `_error()`
  text instead of raising, so Claude gets a readable message. Preserve this.
- **Tool docstrings are the public API description** the model sees — keep the
  Args sections accurate and useful.

## Testing

- `tests/test_unit.py` — pure parsers/helpers, no network. Add coverage here for
  any new parsing logic (it's the easy-to-break part).
- `tests/test_integration.py` — live NCBI/Ensembl calls, marked `integration`
  and gated on `NCBI_EMAIL`. Assertions use stable facts (e.g. BRCA1 = Gene ID
  672, rs334 ref allele = T); prefer similarly stable expectations.

## Conventions for changes

- Match the existing style: `from __future__ import annotations`, type hints,
  module-level docstrings, and the `_*_sync` + `_run` pattern for NCBI.
- This is a shared Slurm cluster (see org policy). The server itself is light
  and runs fine on the head node; don't add heavy local compute.
