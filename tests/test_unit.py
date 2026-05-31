"""Offline unit tests — no network required.

These cover the pure-Python parsing/helper logic that's easy to get wrong.
Live API behaviour is exercised separately in test_integration.py.
"""

from bio_mcp import ncbi, species


def test_species_mapping():
    assert species.ncbi_organism("human") == "Homo sapiens"
    assert species.ensembl_species("human") == "homo_sapiens"
    assert species.ncbi_organism("mouse") == "Mus musculus"
    # Unknown friendly name falls back to a best-effort Ensembl name.
    assert species.ensembl_species("Homo sapiens") == "homo_sapiens"
    # An explicit binomial passes through for NCBI.
    assert species.ncbi_organism("Gorilla gorilla") == "Gorilla gorilla"


def test_looks_like_accession():
    assert ncbi._looks_like_accession("NM_000546")
    assert ncbi._looks_like_accession("NP_001394193.1")
    assert ncbi._looks_like_accession("X00351.1")
    # Bare gene symbols are not accessions.
    assert not ncbi._looks_like_accession("TP53")
    assert not ncbi._looks_like_accession("BRCA1")
    assert not ncbi._looks_like_accession("7157")


def test_parse_spdi_alleles():
    spdi = "NC_000011.10:5227001:T:A,NC_000011.10:5227001:T:C,NC_000011.10:5227001:T:G"
    ref, alts = ncbi._parse_spdi_alleles(spdi)
    assert ref == "T"
    assert alts == ["A", "C", "G"]


def test_parse_spdi_empty():
    ref, alts = ncbi._parse_spdi_alleles("")
    assert ref is None
    assert alts == []


def test_join_abstract_list_with_labels():
    class Labelled(str):
        attributes = {"Label": "BACKGROUND"}

    chunk = Labelled("Some text.")
    out = ncbi._join_abstract([chunk])
    assert out == "BACKGROUND: Some text."


def test_join_abstract_plain_string():
    assert ncbi._join_abstract("Just an abstract.") == "Just an abstract."
    assert ncbi._join_abstract(None) == ""


def test_pub_year_from_year():
    assert ncbi._pub_year({"PubDate": {"Year": "2022"}}) == "2022"


def test_pub_year_from_medline_date():
    assert ncbi._pub_year({"PubDate": {"MedlineDate": "2021 Jan-Feb"}}) == "2021"


def test_format_authors():
    authors = [
        {"LastName": "Doe", "Initials": "J"},
        {"CollectiveName": "The Consortium"},
    ]
    assert ncbi._format_authors(authors) == ["Doe J", "The Consortium"]
