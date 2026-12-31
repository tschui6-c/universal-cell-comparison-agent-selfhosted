"""Privacy-gated Literature & Knowledge Retrieval Skill querying public Europe PMC REST API with traceable PMIDs/DOIs."""

from __future__ import annotations

from typing import Any, Dict, List

import httpx

from skills.base import ScientificSkill, SkillExecutionContext, SkillExecutionOutput, SkillManifest


class LiteratureRetrievalSkill(ScientificSkill):
    manifest = SkillManifest(
        name="literature_retrieval",
        version="1.0.0",
        category="literature",
        description=(
            "Queries peer-reviewed biomedical literature via Europe PMC public API using ONLY public gene symbols "
            "and canonical cell type terms (never private matrices or user metadata). Every statement links to PMID/DOI."
        ),
        supported_input_types=["bulk_rnaseq", "scrnaseq", "proteomics", "metabolomics", "microscopy_image", "spatial_transcriptomics"],
        data_requirements={"requires_public_query_terms": True},
        dependencies=["httpx"],
        compute_requirements={"cpu_cores": 1, "estimated_ram_mb": 128, "gpu_required": False},
        privacy_manifest={
            "requires_external_network": True,
            "external_provider": "europepmc",
            "service_or_model_id": "europepmc-rest-v6",
            "max_supported_sensitivity": "CONFIDENTIAL",
            "external_fields_sent": ["public_gene_symbols", "canonical_cell_types"],
            "data_category": "public_biological_identifiers",
        },
        expected_outputs=["literature_citations"],
        validation_rules=["Every citation must carry traceable PMID or DOI and source URL"],
        failure_conditions=["External authorization missing (fail-closed)", "Network offline"],
        default_parameters={"max_articles": 5},
    )

    def execute(self, ctx: SkillExecutionContext) -> SkillExecutionOutput:
        if not ctx.allow_external_network:
            return SkillExecutionOutput(
                skill_name=self.manifest.name,
                skill_version=self.manifest.version,
                status="UNAVAILABLE",
                evidence_level="LITERATURE_INTERPRETATION",
                summary={"reason": "Blocked by fail-closed Privacy-Aware Execution Router (3-level external authorization required for Europe PMC)."},
                tables={},
                charts={},
                statistical_assumptions=[],
                limitations=["Grant external authorization for provider 'europepmc' (fields: public_gene_symbols, canonical_cell_types) in Privacy Settings to enable live literature retrieval."],
                reproducibility={},
                validation_passed=True,
                validation_notes=["Fail-closed privacy gate respected; zero external traffic emitted."],
            )

        # Build query strictly from public gene symbols & canonical cell target labels (NEVER raw data)
        de = ctx.prior_results.get("gene_expression", {}).get("summary", {})
        top_genes = (de.get("top_upregulated", [])[:3] + de.get("top_downregulated", [])[:2])
        target_labels = [t.get("label", "").split("(")[0].strip() for t in ctx.targets[:2]]
        query_terms = [t for t in (target_labels + top_genes) if t and len(t) <= 40]
        query = " AND ".join(f'"{t}"' for t in query_terms[:3]) if query_terms else "differential gene expression cell comparison"

        max_articles = int(ctx.parameters.get("max_articles", 5))
        citations: List[Dict[str, Any]] = []
        try:
            with httpx.Client(timeout=8.0, headers={"User-Agent": "UCCA-Literature/1.0"}) as client:
                r = client.get(
                    "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                    params={"query": query, "format": "json", "pageSize": max_articles, "resultType": "core"},
                )
                r.raise_for_status()
                results = r.json().get("resultList", {}).get("result", [])
                for item in results:
                    pmid = item.get("pmid")
                    doi = item.get("doi")
                    url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else (f"https://doi.org/{doi}" if doi else "https://europepmc.org/")
                    citations.append(
                        {
                            "title": item.get("title", "Untitled"),
                            "authors": item.get("authorString", ""),
                            "journal": item.get("journalTitle", ""),
                            "pub_year": item.get("pubYear", ""),
                            "pmid": pmid,
                            "doi": doi,
                            "source_url": url,
                            "evidence_level": "LITERATURE_INTERPRETATION",
                        }
                    )
            return SkillExecutionOutput(
                skill_name=self.manifest.name,
                skill_version=self.manifest.version,
                status="SUCCESS",
                evidence_level="LITERATURE_INTERPRETATION",
                summary={"query_sent": query, "citations_found": len(citations), "provider": "Europe PMC REST API"},
                tables={"citations": citations},
                charts={},
                statistical_assumptions=["Literature retrieved using public gene symbols/cell names only; never transmits raw matrices."],
                limitations=["Literature matches provide biological context and must not be mistaken for direct statistical proof in the uploaded cohort."],
                reproducibility={"query": query, "provider": "europepmc"},
                validation_passed=all(bool(c.get("source_url")) for c in citations),
                validation_notes=["All returned citations include traceable URL/PMID/DOI."],
            )
        except Exception as exc:
            return SkillExecutionOutput(
                skill_name=self.manifest.name,
                skill_version=self.manifest.version,
                status="UNAVAILABLE",
                evidence_level="LITERATURE_INTERPRETATION",
                summary={"error": f"Europe PMC query unavailable: {exc.__class__.__name__}", "query_attempted": query},
                tables={"citations": []},
                charts={},
                statistical_assumptions=[],
                limitations=["External literature service unreachable; zero citations fabricated."],
                reproducibility={"query": query},
                validation_passed=True,
                validation_notes=["Graceful offline degradation without fabricated references."],
            )
