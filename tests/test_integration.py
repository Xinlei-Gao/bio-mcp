"""Live integration tests against NCBI and Ensembl.

These hit the public APIs and so require network access and a configured
NCBI_EMAIL. They are skipped automatically when NCBI_EMAIL is not set, so the
default ``pytest`` run on CI without credentials still passes.

Run them explicitly with:  NCBI_EMAIL=you@example.com pytest -m integration
"""

import os

import pytest

from bio_mcp import ensembl, ncbi

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("NCBI_EMAIL"),
        reason="NCBI_EMAIL not set; skipping live API tests.",
    ),
]


async def test_search_gene_brca1():
    gene = await ncbi.search_gene("BRCA1", "human")
    assert gene["gene_id"] == "672"
    assert gene["chromosome"] == "17"
    assert "DNA repair" in (gene["description"] or "")


async def test_ensembl_gene_id():
    assert await ensembl.ensembl_gene_id("BRCA1", "human") == "ENSG00000012048"


async def test_fetch_sequence_by_accession():
    seq = await ncbi.fetch_sequence("NM_000546", "nucleotide")
    assert seq["accession"].startswith("NM_000546")
    assert seq["length"] > 1000
    assert set(seq["sequence"]) <= set("ACGTUN")


async def test_fetch_protein_by_symbol():
    seq = await ncbi.fetch_sequence("TP53", "protein")
    assert seq["sequence"].startswith("M")  # proteins start with Met
    assert seq["database"] == "protein"


async def test_search_literature():
    articles = await ncbi.search_literature("CRISPR base editing", max_results=3)
    assert 1 <= len(articles) <= 3
    assert all(a["pmid"].isdigit() for a in articles)


async def test_get_variant_info_rs334():
    var = await ncbi.get_variant_info("rs334")
    assert var["chromosome"] == "11"
    assert var["reference_allele"] == "T"
    assert "pathogenic" in var["clinical_significance"]
    assert any(g["symbol"] == "HBB" for g in var["genes"])


async def test_genes_in_region():
    genes = await ensembl.genes_in_region("human", "11", 5226002, 5228002)
    assert any(g["symbol"] == "HBB" for g in genes)
