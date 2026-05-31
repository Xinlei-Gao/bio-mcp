# bio-mcp

A Python [Model Context Protocol](https://modelcontextprotocol.io) server that
connects Claude to live bioinformatics databases — **NCBI Entrez** and the
**Ensembl REST API** — so Claude can answer genomics questions by querying real
public data instead of relying on memorized facts.

Ask things like:

- *"What are the known pathogenic variants of BRCA1?"*
- *"Find recent PubMed papers on m6A RNA modification in cancer."*
- *"Fetch the protein sequence for TP53 in humans."*
- *"What genes are located near rs334 on chromosome 11?"*

## Tools

| Tool | Database | What it returns |
|------|----------|-----------------|
| `search_gene(symbol, species="human")` | NCBI Gene + Ensembl | Gene ID, full name, functional summary, chromosomal location, aliases, and the matching Ensembl gene ID. |
| `fetch_sequence(gene_id, sequence_type="nucleotide", species="human")` | NCBI Nucleotide / Protein | RefSeq mRNA/DNA or protein sequence with accession and length. Accepts a gene symbol, NCBI Gene ID, or accession. |
| `search_literature(query, max_results=5)` | PubMed | Title, authors, journal, year, PMID, and abstract for each hit. |
| `get_variant_info(rsid)` | NCBI dbSNP + Ensembl | Chromosomal position, alleles, variant class, functional consequence, clinical significance, mapped genes, allele frequencies, ClinVar link, and nearby genes (±10 kb). |

## Requirements

- Python 3.11+
- An email address for NCBI E-utilities (required by NCBI; no account needed).
- Network access to `eutils.ncbi.nlm.nih.gov` and `rest.ensembl.org`.
- No API keys and no paid services. (An optional free NCBI API key raises the
  rate limit from 3 to 10 requests/second.)

## Installation

This project uses [`uv`](https://docs.astral.sh/uv/), but plain `pip` works too.

```bash
# with uv
uv venv
uv pip install -e .

# or with pip
python -m venv .venv && source .venv/bin/activate
pip install -e .
```

## Configuration

NCBI requires you to identify yourself with an email address. Copy the example
env file and fill it in:

```bash
cp .env.example .env
# edit .env and set NCBI_EMAIL=you@example.com
```

| Variable | Required | Purpose |
|----------|----------|---------|
| `NCBI_EMAIL` | **yes** | Email reported to NCBI E-utilities. |
| `NCBI_API_KEY` | no | Raises the NCBI rate limit to 10 req/s. |
| `NCBI_TOOL` | no | Tool name reported to NCBI (default `bio-mcp`). |
| `BIO_MCP_HTTP_TIMEOUT` | no | HTTP timeout in seconds (default `30`). |

## Running

The server speaks MCP over stdio:

```bash
NCBI_EMAIL=you@example.com bio-mcp
```

### Use with Claude Desktop

Add this to your `claude_desktop_config.json`
(*Settings → Developer → Edit Config*):

```json
{
  "mcpServers": {
    "bio-mcp": {
      "command": "/absolute/path/to/bio-mcp/.venv/bin/bio-mcp",
      "env": { "NCBI_EMAIL": "you@example.com" }
    }
  }
}
```

If you prefer not to hard-code the venv path, use `uv`:

```json
{
  "mcpServers": {
    "bio-mcp": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/bio-mcp", "run", "bio-mcp"],
      "env": { "NCBI_EMAIL": "you@example.com" }
    }
  }
}
```

### Use with Claude Code

```bash
claude mcp add bio-mcp --env NCBI_EMAIL=you@example.com -- /absolute/path/to/bio-mcp/.venv/bin/bio-mcp
```

## Project layout

```
bio-mcp/
├── pyproject.toml
├── .env.example
├── src/bio_mcp/
│   ├── server.py     # FastMCP server + the 4 tool definitions
│   ├── ncbi.py       # NCBI Entrez client (Biopython, run in threads)
│   ├── ensembl.py    # Ensembl REST client (async httpx)
│   ├── species.py    # friendly <-> NCBI/Ensembl species-name mapping
│   └── config.py     # environment-driven configuration
└── tests/
    ├── test_unit.py         # offline parser/helper tests
    └── test_integration.py  # live API tests (need NCBI_EMAIL + network)
```

## Design notes

- **NCBI access** uses Biopython's `Bio.Entrez`. Because it is synchronous, each
  call runs in a worker thread via `asyncio.to_thread` so the MCP event loop is
  never blocked.
- **Ensembl access** uses an async `httpx` client whose connection pool is
  reused across calls (and rebuilt if the event loop changes).
- `search_gene` and `get_variant_info` combine both databases — NCBI for the
  authoritative record, Ensembl for the stable gene ID and neighboring genes.
- Tools return readable Markdown rather than raw JSON, which is friendlier for
  the model to summarize and cite.

## Testing

```bash
# offline unit tests
pytest tests/test_unit.py

# everything, including live API calls
NCBI_EMAIL=you@example.com pytest
```

## License

See [LICENSE](LICENSE).
