"""Async-friendly client for NCBI Entrez via Biopython.

Biopython's ``Bio.Entrez`` is synchronous and uses module-level globals for
configuration (email, api_key, tool). We configure those once and run each
blocking call in a worker thread with ``asyncio.to_thread`` so the MCP event
loop is never blocked.

Each public coroutine returns plain dict/list data; rendering to human-readable
text is left to the server layer.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from Bio import Entrez, SeqIO

from . import config
from .species import ncbi_organism

_configured = False


def _configure() -> None:
    """Apply Entrez global configuration exactly once."""
    global _configured
    if _configured:
        return
    if not config.NCBI_EMAIL:
        raise RuntimeError(
            "NCBI_EMAIL is not set. NCBI's E-utilities require an email address. "
            "Set it in the environment or a .env file (see .env.example)."
        )
    Entrez.email = config.NCBI_EMAIL
    Entrez.tool = config.NCBI_TOOL
    if config.NCBI_API_KEY:
        Entrez.api_key = config.NCBI_API_KEY
    _configured = True


async def _run(fn, *args, **kwargs):
    """Run a blocking Entrez function in a worker thread."""
    _configure()
    return await asyncio.to_thread(fn, *args, **kwargs)


# --------------------------------------------------------------------------- #
# Gene search
# --------------------------------------------------------------------------- #
def _search_gene_sync(symbol: str, species: str) -> dict[str, Any]:
    organism = ncbi_organism(species)
    term = f"{symbol}[Gene Name] AND {organism}[Organism]"
    handle = Entrez.esearch(db="gene", term=term, retmax=1)
    search = Entrez.read(handle)
    handle.close()

    ids = search.get("IdList", [])
    if not ids:
        raise LookupError(
            f"No gene found for symbol '{symbol}' in {organism}."
        )
    gene_id = ids[0]

    handle = Entrez.esummary(db="gene", id=gene_id)
    summary = Entrez.read(handle)
    handle.close()
    doc = summary["DocumentSummarySet"]["DocumentSummary"][0]

    genomic = doc.get("GenomicInfo") or [{}]
    g0 = genomic[0] if genomic else {}
    organism_info = doc.get("Organism") or {}

    return {
        "gene_id": gene_id,
        "symbol": doc.get("Name") or symbol,
        "description": doc.get("Description"),
        "summary": doc.get("Summary") or "",
        "chromosome": doc.get("Chromosome"),
        "map_location": doc.get("MapLocation"),
        "aliases": doc.get("OtherAliases"),
        "organism": organism_info.get("ScientificName"),
        "tax_id": organism_info.get("TaxID"),
        "genomic_accession": g0.get("ChrAccVer"),
        "genomic_start": g0.get("ChrStart"),
        "genomic_stop": g0.get("ChrStop"),
        "url": f"https://www.ncbi.nlm.nih.gov/gene/{gene_id}",
    }


async def search_gene(symbol: str, species: str = "human") -> dict[str, Any]:
    return await _run(_search_gene_sync, symbol, species)


async def _resolve_gene_id(identifier: str, species: str) -> str:
    """Map a gene symbol to its NCBI Gene ID (numeric identifiers pass through)."""
    if identifier.isdigit():
        return identifier
    info = await search_gene(identifier, species)
    return info["gene_id"]


# --------------------------------------------------------------------------- #
# Sequence fetch
# --------------------------------------------------------------------------- #
# RefSeq / GenBank accessions look like "NM_000546", "NP_001394193.1", "X00351".
_ACCESSION_RE = re.compile(r"^[A-Z]{1,2}_?\d+(\.\d+)?$")

_SEQTYPE_DB = {
    "nucleotide": ("nuccore", "gene_nuccore_refseqrna"),
    "nuc": ("nuccore", "gene_nuccore_refseqrna"),
    "mrna": ("nuccore", "gene_nuccore_refseqrna"),
    "rna": ("nuccore", "gene_nuccore_refseqrna"),
    "dna": ("nuccore", "gene_nuccore_refseqrna"),
    "protein": ("protein", "gene_protein_refseq"),
    "aa": ("protein", "gene_protein_refseq"),
}


def _looks_like_accession(identifier: str) -> bool:
    # An underscore or version dot is a strong RefSeq/GenBank signal; a bare
    # token like "TP53" should be treated as a gene symbol instead.
    if "_" in identifier or "." in identifier:
        return bool(_ACCESSION_RE.match(identifier))
    return False


def _fetch_fasta_sync(db: str, uid: str) -> dict[str, Any]:
    handle = Entrez.efetch(db=db, id=uid, rettype="fasta", retmode="text")
    record = next(SeqIO.parse(handle, "fasta"))
    handle.close()
    seq = str(record.seq)
    # Biopython's description repeats the id as its first token; drop it so the
    # accession isn't shown twice when we rebuild the FASTA header.
    description = record.description
    if description.startswith(record.id):
        description = description[len(record.id) :].strip()
    return {
        "accession": record.id,
        "description": description,
        "length": len(seq),
        "sequence": seq,
        "database": db,
    }


def _elink_first_sync(gene_id: str, db: str, linkname: str) -> str | None:
    handle = Entrez.elink(dbfrom="gene", db=db, id=gene_id, linkname=linkname)
    result = Entrez.read(handle)
    handle.close()
    linksets = result[0].get("LinkSetDb", []) if result else []
    if not linksets:
        return None
    links = linksets[0].get("Link", [])
    return links[0]["Id"] if links else None


async def fetch_sequence(
    gene_id: str,
    sequence_type: str = "nucleotide",
    species: str = "human",
) -> dict[str, Any]:
    """Fetch an mRNA/DNA or protein sequence.

    ``gene_id`` may be an NCBI Gene ID, a gene symbol, or a RefSeq/GenBank
    accession. For gene IDs and symbols the representative RefSeq record is
    selected via elink.
    """
    seqtype = sequence_type.strip().lower()
    if seqtype not in _SEQTYPE_DB:
        raise ValueError(
            f"Unknown sequence_type '{sequence_type}'. "
            "Use 'nucleotide' (mRNA/DNA) or 'protein'."
        )
    db, linkname = _SEQTYPE_DB[seqtype]

    identifier = gene_id.strip()

    # Direct accession fetch.
    if _looks_like_accession(identifier):
        result = await _run(_fetch_fasta_sync, db, identifier)
        result["resolved_from"] = "accession"
        return result

    # Resolve symbol -> gene id, then link gene -> RefSeq record.
    numeric_gene_id = await _resolve_gene_id(identifier, species)
    uid = await _run(_elink_first_sync, numeric_gene_id, db, linkname)
    if uid is None:
        raise LookupError(
            f"No RefSeq {('protein' if db == 'protein' else 'transcript')} "
            f"linked to gene {numeric_gene_id} ({identifier})."
        )
    result = await _run(_fetch_fasta_sync, db, uid)
    result["resolved_from"] = f"gene {numeric_gene_id}"
    result["gene_id"] = numeric_gene_id
    return result


# --------------------------------------------------------------------------- #
# Literature search (PubMed)
# --------------------------------------------------------------------------- #
def _join_abstract(abstract_text: Any) -> str:
    """PubMed abstracts may be a list of labelled sections or a single string."""
    if abstract_text is None:
        return ""
    if isinstance(abstract_text, list):
        parts = []
        for chunk in abstract_text:
            label = getattr(chunk, "attributes", {}).get("Label")
            text = str(chunk)
            parts.append(f"{label}: {text}" if label else text)
        return "\n".join(parts)
    return str(abstract_text)


def _format_authors(author_list: Any) -> list[str]:
    names = []
    for author in author_list or []:
        last = author.get("LastName")
        initials = author.get("Initials")
        if last and initials:
            names.append(f"{last} {initials}")
        elif last:
            names.append(last)
        elif author.get("CollectiveName"):
            names.append(str(author["CollectiveName"]))
    return names


def _pub_year(journal_issue: dict[str, Any]) -> str | None:
    pub_date = journal_issue.get("PubDate", {})
    if "Year" in pub_date:
        return str(pub_date["Year"])
    # Some records only carry a free-text MedlineDate like "2021 Jan-Feb".
    medline = pub_date.get("MedlineDate")
    if medline:
        return str(medline).split(" ")[0]
    return None


def _search_literature_sync(query: str, max_results: int) -> list[dict[str, Any]]:
    handle = Entrez.esearch(
        db="pubmed", term=query, retmax=max_results, sort="relevance"
    )
    search = Entrez.read(handle)
    handle.close()
    ids = search.get("IdList", [])
    if not ids:
        return []

    handle = Entrez.efetch(
        db="pubmed", id=",".join(ids), rettype="abstract", retmode="xml"
    )
    records = Entrez.read(handle)
    handle.close()

    articles = []
    for entry in records.get("PubmedArticle", []):
        citation = entry["MedlineCitation"]
        article = citation["Article"]
        pmid = str(citation["PMID"])
        journal = article.get("Journal", {})
        articles.append(
            {
                "pmid": pmid,
                "title": str(article.get("ArticleTitle", "")).rstrip("."),
                "authors": _format_authors(article.get("AuthorList")),
                "journal": journal.get("Title"),
                "year": _pub_year(journal.get("JournalIssue", {})),
                "abstract": _join_abstract(
                    article.get("Abstract", {}).get("AbstractText")
                ),
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            }
        )
    return articles


async def search_literature(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    max_results = max(1, min(int(max_results), 50))
    return await _run(_search_literature_sync, query, max_results)


# --------------------------------------------------------------------------- #
# Variant info (dbSNP)
# --------------------------------------------------------------------------- #
def _parse_spdi_alleles(spdi: str) -> tuple[str | None, list[str]]:
    """Parse a dbSNP SPDI string into a reference allele and alternate alleles.

    SPDI looks like "NC_000011.10:5227001:T:A,...:T:C" — fields are
    sequence:position:deletion(ref):insertion(alt).
    """
    ref: str | None = None
    alts: list[str] = []
    for entry in (spdi or "").split(","):
        fields = entry.split(":")
        if len(fields) == 4:
            ref = fields[2] or ref
            if fields[3]:
                alts.append(fields[3])
    return ref, alts


def _get_variant_sync(rsid: str) -> dict[str, Any]:
    numeric = rsid.lower().lstrip("rs")
    if not numeric.isdigit():
        raise ValueError(f"Invalid rsID '{rsid}'. Expected something like 'rs334'.")

    handle = Entrez.esummary(db="snp", id=numeric)
    summary = Entrez.read(handle)
    handle.close()
    docs = summary["DocumentSummarySet"]["DocumentSummary"]
    if not docs:
        raise LookupError(f"No dbSNP record found for rs{numeric}.")
    doc = docs[0]

    chrpos = doc.get("CHRPOS") or ""
    chrom, _, position = chrpos.partition(":")
    ref, alts = _parse_spdi_alleles(doc.get("SPDI", ""))

    clinical = [
        c.strip()
        for c in (doc.get("CLINICAL_SIGNIFICANCE") or "").split(",")
        if c.strip()
    ]
    genes = [
        {"symbol": g.get("NAME"), "gene_id": g.get("GENE_ID")}
        for g in (doc.get("GENES") or [])
    ]
    mafs = [
        {"study": m.get("STUDY"), "freq": m.get("FREQ")}
        for m in (doc.get("GLOBAL_MAFS") or [])
    ]

    rs = f"rs{numeric}"
    return {
        "rsid": rs,
        "chromosome": chrom or None,
        "position": position or None,
        "assembly": "GRCh38" if chrpos else None,
        "variant_class": doc.get("SNP_CLASS"),
        "reference_allele": ref,
        "alternate_alleles": alts,
        "functional_class": [
            f.strip() for f in (doc.get("FXN_CLASS") or "").split(",") if f.strip()
        ],
        "clinical_significance": clinical,
        "genes": genes,
        "global_mafs": mafs,
        "dbsnp_url": f"https://www.ncbi.nlm.nih.gov/snp/{rs}",
        "clinvar_url": (
            f"https://www.ncbi.nlm.nih.gov/clinvar/?term={rs}"
            if clinical
            else None
        ),
    }


async def get_variant_info(rsid: str) -> dict[str, Any]:
    return await _run(_get_variant_sync, rsid)
