"""bio-mcp MCP server.

Exposes four tools that let Claude query live bioinformatics databases:

* ``search_gene``       — NCBI Gene (+ Ensembl gene ID)
* ``fetch_sequence``    — NCBI Nucleotide / Protein RefSeq sequences
* ``search_literature`` — PubMed
* ``get_variant_info``  — NCBI dbSNP (+ nearby genes from Ensembl)

Run with ``bio-mcp`` (stdio transport) once installed.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
from mcp.server.fastmcp import FastMCP

from . import ensembl, ncbi


@asynccontextmanager
async def _lifespan(_server: FastMCP):
    try:
        yield {}
    finally:
        # Release the shared Ensembl HTTP connection pool on shutdown.
        await ensembl.aclose()


mcp = FastMCP(
    "bio-mcp",
    instructions=(
        "Query live bioinformatics databases (NCBI Entrez and Ensembl) to answer "
        "genomics questions: gene lookups, DNA/protein sequences, PubMed "
        "literature, and variant (dbSNP) annotations."
    ),
    lifespan=_lifespan,
)


def _error(exc: Exception) -> str:
    """Render an exception as a concise, user-facing message."""
    if isinstance(exc, httpx.HTTPError):
        return f"Network error contacting an external API: {exc}"
    return f"{type(exc).__name__}: {exc}"


# --------------------------------------------------------------------------- #
# Tool 1: search_gene
# --------------------------------------------------------------------------- #
@mcp.tool()
async def search_gene(symbol: str, species: str = "human") -> str:
    """Look up a gene by its symbol in the NCBI Gene database.

    Returns the NCBI Gene ID, official full name, a functional summary,
    chromosomal location, aliases, and the matching Ensembl gene ID when one
    exists.

    Args:
        symbol: Official gene symbol, e.g. "BRCA1", "TP53", "HBB".
        species: Common name ("human", "mouse", ...) or a binomial like
            "Homo sapiens". Defaults to "human".
    """
    try:
        gene = await ncbi.search_gene(symbol, species)
    except Exception as exc:  # noqa: BLE001 - surface a readable message to Claude
        return _error(exc)

    ensembl_id = await ensembl.ensembl_gene_id(gene["symbol"], species)

    lines = [
        f"# {gene['symbol']} — {gene.get('description') or 'gene'}",
        "",
        f"- **NCBI Gene ID:** {gene['gene_id']}",
    ]
    if ensembl_id:
        lines.append(f"- **Ensembl gene ID:** {ensembl_id}")
    if gene.get("organism"):
        lines.append(f"- **Organism:** {gene['organism']} (taxid {gene.get('tax_id')})")
    loc = gene.get("map_location") or gene.get("chromosome")
    if loc:
        lines.append(f"- **Location:** chromosome {gene.get('chromosome')} ({loc})")
    if gene.get("genomic_accession"):
        span = ""
        if gene.get("genomic_start") and gene.get("genomic_stop"):
            span = f": {gene['genomic_start']}–{gene['genomic_stop']}"
        lines.append(f"- **Genomic accession:** {gene['genomic_accession']}{span}")
    if gene.get("aliases"):
        lines.append(f"- **Aliases:** {gene['aliases']}")
    lines.append(f"- **NCBI link:** {gene['url']}")
    if gene.get("summary"):
        lines += ["", "## Summary", gene["summary"]]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Tool 2: fetch_sequence
# --------------------------------------------------------------------------- #
@mcp.tool()
async def fetch_sequence(
    gene_id: str,
    sequence_type: str = "nucleotide",
    species: str = "human",
) -> str:
    """Fetch a DNA/mRNA or protein sequence from NCBI RefSeq.

    Accepts an NCBI Gene ID, a gene symbol, or a RefSeq/GenBank accession. For
    gene IDs and symbols the representative RefSeq transcript/protein is chosen
    automatically.

    Args:
        gene_id: Gene symbol ("TP53"), NCBI Gene ID ("7157"), or accession
            ("NM_000546", "NP_001394193").
        sequence_type: "nucleotide" (mRNA/DNA) or "protein". Defaults to
            "nucleotide".
        species: Used only when resolving a gene symbol. Defaults to "human".
    """
    try:
        seq = await ncbi.fetch_sequence(gene_id, sequence_type, species)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)

    units = "aa" if seq["database"] == "protein" else "bp"
    body = seq["sequence"]
    # Wrap the sequence at 70 columns, FASTA-style, for readability.
    wrapped = "\n".join(body[i : i + 70] for i in range(0, len(body), 70))
    return (
        f"**Accession:** {seq['accession']}\n"
        f"**Description:** {seq['description']}\n"
        f"**Length:** {seq['length']} {units}\n"
        f"**Resolved from:** {seq['resolved_from']}\n\n"
        f"```\n>{seq['accession']} {seq['description']}\n{wrapped}\n```"
    )


# --------------------------------------------------------------------------- #
# Tool 3: search_literature
# --------------------------------------------------------------------------- #
@mcp.tool()
async def search_literature(query: str, max_results: int = 5) -> str:
    """Search PubMed for biomedical literature.

    Supports any PubMed query: gene names, diseases, techniques, author names,
    or boolean expressions. Returns title, authors, journal, year, PMID, and
    abstract for each hit, ranked by relevance.

    Args:
        query: A PubMed search string, e.g. "m6A RNA modification cancer".
        max_results: Number of articles to return (1–50). Defaults to 5.
    """
    try:
        articles = await ncbi.search_literature(query, max_results)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)

    if not articles:
        return f"No PubMed results for: {query}"

    blocks = [f"Found {len(articles)} PubMed article(s) for: **{query}**\n"]
    for i, a in enumerate(articles, 1):
        authors = ", ".join(a["authors"][:5])
        if len(a["authors"]) > 5:
            authors += ", et al."
        venue = " ".join(
            part for part in [a.get("journal"), a.get("year")] if part
        )
        blocks.append(
            f"## {i}. {a['title']}\n"
            f"- **Authors:** {authors or 'n/a'}\n"
            f"- **Journal:** {venue or 'n/a'}\n"
            f"- **PMID:** {a['pmid']} — {a['url']}\n\n"
            f"{a['abstract'] or '_No abstract available._'}"
        )
    return "\n\n".join(blocks)


# --------------------------------------------------------------------------- #
# Tool 4: get_variant_info
# --------------------------------------------------------------------------- #
@mcp.tool()
async def get_variant_info(rsid: str) -> str:
    """Look up a genetic variant by dbSNP rsID.

    Returns chromosomal position, reference/alternate alleles, variant class,
    functional consequence, clinical significance, the gene(s) the variant maps
    to, allele frequencies, and links to dbSNP and ClinVar. Also lists genes
    located near the variant (±10 kb) using the Ensembl REST API.

    Args:
        rsid: A dbSNP reference SNP ID, e.g. "rs334" or "334".
    """
    try:
        var = await ncbi.get_variant_info(rsid)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)

    lines = [f"# {var['rsid']}"]
    if var.get("chromosome") and var.get("position"):
        asm = f" ({var['assembly']})" if var.get("assembly") else ""
        lines.append(
            f"- **Position:** chr{var['chromosome']}:{var['position']}{asm}"
        )
    if var.get("variant_class"):
        lines.append(f"- **Variant class:** {var['variant_class']}")
    if var.get("reference_allele") or var.get("alternate_alleles"):
        alts = "/".join(var.get("alternate_alleles") or []) or "?"
        lines.append(
            f"- **Alleles:** {var.get('reference_allele') or '?'} → {alts}"
        )
    if var.get("functional_class"):
        lines.append(
            f"- **Functional consequence:** {', '.join(var['functional_class'])}"
        )
    if var.get("clinical_significance"):
        lines.append(
            f"- **Clinical significance:** {', '.join(var['clinical_significance'])}"
        )
    if var.get("genes"):
        gene_strs = [
            f"{g['symbol']} (Gene ID {g['gene_id']})" for g in var["genes"]
        ]
        lines.append(f"- **Mapped gene(s):** {', '.join(gene_strs)}")
    lines.append(f"- **dbSNP:** {var['dbsnp_url']}")
    if var.get("clinvar_url"):
        lines.append(f"- **ClinVar:** {var['clinvar_url']}")

    if var.get("global_mafs"):
        lines.append("\n## Allele frequencies")
        for maf in var["global_mafs"][:6]:
            lines.append(f"- {maf['study']}: {maf['freq']}")

    # Enrich with nearby genes from Ensembl when we have coordinates.
    if var.get("chromosome") and var.get("position"):
        try:
            pos = int(var["position"])
            nearby = await ensembl.genes_in_region(
                "human", var["chromosome"], pos - 10_000, pos + 10_000
            )
        except (ValueError, httpx.HTTPError):
            nearby = []
        if nearby:
            lines.append("\n## Genes within ±10 kb (Ensembl)")
            for g in nearby:
                name = g.get("symbol") or g.get("ensembl_id")
                lines.append(f"- {name} [{g.get('biotype')}] — {g.get('ensembl_id')}")

    return "\n".join(lines)


def main() -> None:
    """Console-script entry point: serve over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
