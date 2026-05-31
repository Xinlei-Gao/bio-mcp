"""Map friendly species names to the conventions each database expects.

NCBI Entrez wants a binomial organism name ("Homo sapiens"), while the Ensembl
REST API wants a lowercased, underscored production name ("homo_sapiens").
Users of the MCP tools should be able to say "human" and have it just work.
"""

from __future__ import annotations

# friendly name -> (NCBI organism name, Ensembl production name)
_SPECIES = {
    "human": ("Homo sapiens", "homo_sapiens"),
    "mouse": ("Mus musculus", "mus_musculus"),
    "rat": ("Rattus norvegicus", "rattus_norvegicus"),
    "zebrafish": ("Danio rerio", "danio_rerio"),
    "fruitfly": ("Drosophila melanogaster", "drosophila_melanogaster"),
    "fly": ("Drosophila melanogaster", "drosophila_melanogaster"),
    "worm": ("Caenorhabditis elegans", "caenorhabditis_elegans"),
    "yeast": ("Saccharomyces cerevisiae", "saccharomyces_cerevisiae"),
    "chicken": ("Gallus gallus", "gallus_gallus"),
    "cow": ("Bos taurus", "bos_taurus"),
    "pig": ("Sus scrofa", "sus_scrofa"),
    "dog": ("Canis lupus familiaris", "canis_lupus_familiaris"),
}


def ncbi_organism(species: str) -> str:
    """Return the NCBI organism name for a friendly or binomial species string."""
    key = species.strip().lower()
    if key in _SPECIES:
        return _SPECIES[key][0]
    # Fall back to whatever the caller gave us (e.g. an explicit binomial).
    return species.strip()


def ensembl_species(species: str) -> str:
    """Return the Ensembl production name for a friendly or binomial species string."""
    key = species.strip().lower()
    if key in _SPECIES:
        return _SPECIES[key][1]
    # Best effort: "Homo sapiens" / "Homo_sapiens" -> "homo_sapiens".
    return key.replace(" ", "_")
