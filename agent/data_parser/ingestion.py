"""Multi-source biological data ingestion: File Upload, Secure URL Fetch, Public Database Connectors, and Combined Inputs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

import httpx

from backend.database.models import DataSource, Dataset, DatasetVersion
from backend.database.storage import get_storage
from security.audit.audit_logger import record_audit_event
from security.url_guard import UnsafeURLError, fetch_url_safely

SUPPORTED_EXTENSIONS = {
    ".csv": "csv",
    ".tsv": "tsv",
    ".txt": "txt",
    ".xlsx": "xlsx",
    ".h5ad": "h5ad",
    ".h5": "hdf5",
    ".hdf5": "hdf5",
    ".json": "json",
    ".fa": "fasta",
    ".fasta": "fasta",
    ".fna": "fasta",
    ".faa": "fasta",
    ".png": "image_png",
    ".tif": "image_tiff",
    ".tiff": "image_tiff",
    ".jpg": "image_jpg",
    ".jpeg": "image_jpg",
}


def detect_extension_format(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file format '{suffix}'. Supported formats: {sorted(SUPPORTED_EXTENSIONS.keys())}"
        )
    return SUPPORTED_EXTENSIONS[suffix]


def ingest_bytes_as_dataset(
    db: Session,
    *,
    owner_id: str,
    organization_id: Optional[str],
    comparison_id: Optional[str],
    filename: str,
    raw_bytes: bytes,
    source_type: str,
    source_name: str,
    origin_reference: Optional[str] = None,
    sensitivity: str = "INTERNAL",
    species: Optional[str] = None,
    assay_protocol: Optional[str] = None,
    reference_genome: Optional[str] = None,
    modality_hint: Optional[str] = None,
    user_annotations: Optional[Dict[str, Any]] = None,
) -> Dataset:
    """Persist immutable raw dataset bytes in object storage and register metadata + v1 DatasetVersion in PostgreSQL."""
    if not raw_bytes:
        raise ValueError("Uploaded dataset is empty (0 bytes).")

    file_format = detect_extension_format(filename)
    storage = get_storage()

    source = DataSource(
        source_type=source_type,
        source_name=source_name,
        origin_reference=origin_reference,
        connector_status="active",
        metadata_json={"user_annotations": user_annotations or {}},
    )
    db.add(source)
    db.flush()

    safe_name = Path(filename).name.replace(" ", "_")
    ds = Dataset(
        owner_id=owner_id,
        organization_id=organization_id,
        data_source_id=source.id,
        comparison_id=comparison_id,
        name=Path(filename).stem,
        original_filename=safe_name,
        file_format=file_format,
        modality=modality_hint or "unknown",
        sensitivity=sensitivity,
        species=species,
        assay_protocol=assay_protocol,
        reference_genome=reference_genome,
        file_size_bytes=len(raw_bytes),
        sha256_digest="pending",
        raw_storage_uri="pending",
        schema_summary_json={"user_annotations": user_annotations or {}},
    )
    db.add(ds)
    db.flush()

    rel_key = f"raw/{ds.id}/v1_{safe_name}"
    storage_uri, sha256_hex = storage.put_bytes(rel_key, raw_bytes)
    ds.raw_storage_uri = storage_uri
    ds.sha256_digest = sha256_hex

    version = DatasetVersion(
        dataset_id=ds.id,
        version_number=1,
        stage="raw_immutable",
        storage_uri=storage_uri,
        sha256_digest=sha256_hex,
        transformations_json=[{"step": "raw_ingestion", "source_type": source_type, "immutable": True}],
    )
    db.add(version)

    record_audit_event(
        db,
        actor_user_id=owner_id,
        actor_role="researcher",
        action="dataset_ingested",
        resource_type="dataset",
        resource_id=ds.id,
        outcome="ALLOWED",
        details={"source_type": source_type, "file_format": file_format, "bytes": len(raw_bytes), "sha256": sha256_hex[:12]},
    )
    db.flush()
    return ds


def ingest_from_url(
    db: Session,
    *,
    owner_id: str,
    organization_id: Optional[str],
    comparison_id: Optional[str],
    url: str,
    sensitivity: str = "PUBLIC",
    species: Optional[str] = None,
    assay_protocol: Optional[str] = None,
    modality_hint: Optional[str] = None,
    user_annotations: Optional[Dict[str, Any]] = None,
) -> Dataset:
    """Safely download and ingest a dataset from a remote URL after strict SSRF & MIME validation."""
    try:
        fetched = fetch_url_safely(url)
    except UnsafeURLError as exc:
        record_audit_event(
            db,
            actor_user_id=owner_id,
            actor_role="researcher",
            action="url_ingestion_blocked",
            resource_type="url",
            resource_id=None,
            outcome="DENIED",
            details={"reason": str(exc)},
        )
        raise

    return ingest_bytes_as_dataset(
        db,
        owner_id=owner_id,
        organization_id=organization_id,
        comparison_id=comparison_id,
        filename=fetched.filename,
        raw_bytes=fetched.content,
        source_type="url",
        source_name=f"URL:{fetched.sanitized_domain}",
        origin_reference=f"domain:{fetched.sanitized_domain}",
        sensitivity=sensitivity,
        species=species,
        assay_protocol=assay_protocol,
        modality_hint=modality_hint,
        user_annotations=user_annotations,
    )


class PublicDatabaseConnectors:
    """Independent public biological database connector adapters with documented requirements."""

    CONNECTOR_CATALOG: List[Dict[str, Any]] = [
        {
            "id": "ncbi_geo",
            "name": "NCBI GEO / E-utilities",
            "endpoint": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/",
            "auth_required": False,
            "optional_env_var": "NCBI_API_KEY",
            "status": "active_public_read",
            "supports": ["GSE accession metadata lookup", "GEO series matrix reference"],
        },
        {
            "id": "ensembl",
            "name": "Ensembl REST API",
            "endpoint": "https://rest.ensembl.org",
            "auth_required": False,
            "optional_env_var": None,
            "status": "active_public_read",
            "supports": ["Gene symbol lookup", "Ensembl ID translation", "Species ortholog metadata"],
        },
        {
            "id": "uniprot",
            "name": "UniProtKB REST API",
            "endpoint": "https://rest.uniprot.org",
            "auth_required": False,
            "optional_env_var": None,
            "status": "active_public_read",
            "supports": ["Protein accession lookup", "Functional annotations", "Subcellular location"],
        },
        {
            "id": "reactome",
            "name": "Reactome Content & Analysis Service",
            "endpoint": "https://reactome.org/ContentService",
            "auth_required": False,
            "optional_env_var": None,
            "status": "active_public_read",
            "supports": ["Pathway metadata", "Human pathway gene membership"],
        },
        {
            "id": "sra_ena",
            "name": "SRA / European Nucleotide Archive (ENA)",
            "endpoint": "https://www.ebi.ac.uk/ena/portal/api/",
            "auth_required": False,
            "optional_env_var": None,
            "status": "adapter_ready_metadata_only",
            "supports": ["Study run metadata (FASTQ alignment requires external pipeline)"],
        },
        {
            "id": "expression_atlas",
            "name": "EMBL-EBI Expression Atlas",
            "endpoint": "https://www.ebi.ac.uk/gxa/json/experiments",
            "auth_required": False,
            "optional_env_var": None,
            "status": "adapter_ready_metadata_only",
            "supports": ["Baseline & differential atlas experiment lookup"],
        },
    ]

    @classmethod
    def lookup(cls, connector_id: str, query: str, timeout: float = 8.0) -> Dict[str, Any]:
        """Query a live public biological database REST API with graceful error reporting (never fabricates records)."""
        q = query.strip()
        if not q:
            raise ValueError("Database query cannot be empty.")

        try:
            with httpx.Client(timeout=timeout, headers={"Accept": "application/json", "User-Agent": "UCCA/1.0"}) as client:
                if connector_id == "ncbi_geo":
                    r = client.get(
                        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                        params={"db": "gds", "term": q, "retmode": "json", "retmax": 5},
                    )
                    r.raise_for_status()
                    ids = r.json().get("esearchresult", {}).get("idlist", [])
                    summaries = []
                    if ids:
                        s = client.get(
                            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
                            params={"db": "gds", "id": ",".join(ids), "retmode": "json"},
                        )
                        s.raise_for_status()
                        res = s.json().get("result", {})
                        for gid in ids:
                            item = res.get(gid, {})
                            summaries.append(
                                {
                                    "accession": item.get("accession", gid),
                                    "title": item.get("title", ""),
                                    "taxon": item.get("taxon", ""),
                                    "n_samples": item.get("n_samples", 0),
                                    "gdsType": item.get("gdstype", ""),
                                }
                            )
                    return {"connector": connector_id, "query": q, "live": True, "records": summaries}

                if connector_id == "uniprot":
                    r = client.get(
                        "https://rest.uniprot.org/uniprotkb/search",
                        params={"query": q, "format": "json", "size": 5},
                    )
                    r.raise_for_status()
                    records = []
                    for item in r.json().get("results", []):
                        records.append(
                            {
                                "accession": item.get("primaryAccession"),
                                "id": item.get("uniProtkbId"),
                                "organism": item.get("organism", {}).get("scientificName"),
                                "protein_name": item.get("proteinDescription", {})
                                .get("recommendedName", {})
                                .get("fullName", {})
                                .get("value"),
                            }
                        )
                    return {"connector": connector_id, "query": q, "live": True, "records": records}

                if connector_id == "ensembl":
                    r = client.get(f"https://rest.ensembl.org/xrefs/symbol/homo_sapiens/{q}", params={"content-type": "application/json"})
                    r.raise_for_status()
                    return {"connector": connector_id, "query": q, "live": True, "records": r.json()[:5]}

                if connector_id == "reactome":
                    r = client.get(
                        "https://reactome.org/ContentService/search/query",
                        params={"query": q, "species": "Homo sapiens", "types": "Pathway"},
                    )
                    r.raise_for_status()
                    groups = r.json().get("results", [])
                    entries = []
                    for g in groups:
                        for e in g.get("entries", [])[:5]:
                            entries.append({"stId": e.get("stId"), "name": e.get("name"), "species": e.get("species")})
                    return {"connector": connector_id, "query": q, "live": True, "records": entries[:5]}

                return {
                    "connector": connector_id,
                    "query": q,
                    "live": False,
                    "status": "adapter_metadata_only",
                    "note": "Direct binary matrix download for this connector requires dataset URL or file upload.",
                    "records": [],
                }
        except Exception as exc:
            return {
                "connector": connector_id,
                "query": q,
                "live": False,
                "error": f"External database lookup unavailable: {exc.__class__.__name__}: {exc}",
                "records": [],
            }
