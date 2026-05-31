"""Async client for the Ensembl REST API (https://rest.ensembl.org).

No authentication is required. We keep a module-level httpx.AsyncClient so
connections are reused across tool calls within the server process.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from . import config
from .species import ensembl_species

_JSON_HEADERS = {"Content-Type": "application/json", "Accept": "application/json"}

_client: httpx.AsyncClient | None = None
_client_loop: asyncio.AbstractEventLoop | None = None


def _get_client() -> httpx.AsyncClient:
    """Return a shared AsyncClient, rebuilding it if the event loop changed.

    An httpx.AsyncClient is bound to the loop it was created on; reusing one
    across loops (as happens with per-test event loops) raises "Event loop is
    closed". Keying the client on the running loop keeps it safe everywhere.
    """
    global _client, _client_loop
    loop = asyncio.get_running_loop()
    if _client is None or _client.is_closed or _client_loop is not loop:
        _client = httpx.AsyncClient(
            base_url=config.ENSEMBL_BASE,
            headers=_JSON_HEADERS,
            timeout=config.HTTP_TIMEOUT,
        )
        _client_loop = loop
    return _client


async def aclose() -> None:
    """Close the shared client (called on server shutdown)."""
    global _client, _client_loop
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None
    _client_loop = None


async def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    client = _get_client()
    resp = await client.get(path, params=params or {})
    resp.raise_for_status()
    return resp.json()


async def ensembl_gene_id(symbol: str, species: str) -> str | None:
    """Look up the Ensembl gene ID (ENSG...) for a gene symbol.

    Uses the xrefs/symbol endpoint and returns the first object typed as a gene.
    Returns None if no Ensembl gene cross-reference exists.
    """
    sp = ensembl_species(species)
    try:
        results = await _get(f"/xrefs/symbol/{sp}/{symbol}")
    except httpx.HTTPStatusError:
        return None
    for entry in results or []:
        if entry.get("type") == "gene":
            return entry.get("id")
    # Fall back to the first hit if none is explicitly typed "gene".
    if results:
        return results[0].get("id")
    return None


async def genes_in_region(
    species: str, chrom: str, start: int, end: int
) -> list[dict[str, Any]]:
    """Return protein-coding-or-otherwise genes overlapping a genomic region."""
    sp = ensembl_species(species)
    region = f"{chrom}:{start}-{end}"
    try:
        results = await _get(
            f"/overlap/region/{sp}/{region}", params={"feature": "gene"}
        )
    except httpx.HTTPStatusError:
        return []
    genes = []
    for g in results or []:
        genes.append(
            {
                "ensembl_id": g.get("id"),
                "symbol": g.get("external_name"),
                "biotype": g.get("biotype"),
                "start": g.get("start"),
                "end": g.get("end"),
                "strand": g.get("strand"),
                "description": g.get("description"),
            }
        )
    return genes
