"""End-to-end PostgreSQL + FastAPI integration tests covering the complete UCCA Researcher & Developer lifecycles."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.api.main import app


def _login(client: TestClient, email: str, password: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_full_researcher_and_developer_lifecycle_e2e():
    with TestClient(app) as client:
        # 1. Health & Prometheus metrics
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["database"] == "connected"

        res_hdr = _login(client, "researcher@ucca.local", "ResearcherPass123!")
        dev_hdr = _login(client, "developer@ucca.local", "DeveloperPass123!")

        # 2. RBAC separation verification: Researcher blocked from /developer, Developer blocked from researcher datasets/comparisons
        assert client.get("/api/v1/developer/overview", headers=res_hdr).status_code == 403
        assert client.get("/api/v1/datasets", headers=dev_hdr).status_code == 403
        assert client.get("/api/v1/comparisons", headers=dev_hdr).status_code == 403

        # 3. Create comparison + load Bulk RNA-seq ground-truth benchmark
        comp_res = client.post(
            "/api/v1/comparisons",
            headers=res_hdr,
            json={
                "title": "Integration Test: Fibroblast vs Myofibroblast",
                "research_objective": "End-to-end validation of UCCA checkpoints, Bulk DE, pathways, report PDF, and Track B feedback.",
                "selection_mode": "hybrid",
                "execution_env": "user_local",
            },
        )
        assert comp_res.status_code == 201
        comp_id = comp_res.json()["id"]

        # Verify SSRF URL endpoint blocks localhost
        ssrf = client.post(
            f"/api/v1/comparisons/{comp_id}/datasets/url",
            headers=res_hdr,
            json={"url": "http://127.0.0.1:8000/health"},
        )
        assert ssrf.status_code == 400

        # Load reference benchmark
        bm = client.post(
            f"/api/v1/comparisons/{comp_id}/datasets/benchmark",
            headers=res_hdr,
            json={"benchmark_key": "bulk_rnaseq", "sensitivity": "INTERNAL"},
        )
        assert bm.status_code == 201
        ds_id = bm.json()["datasets"][0]["id"]

        # Developer MUST be blocked from downloading researcher's raw file
        assert client.get(f"/api/v1/datasets/{ds_id}/download", headers=dev_hdr).status_code == 403
        # Owner CAN download raw file
        dl = client.get(f"/api/v1/datasets/{ds_id}/download", headers=res_hdr)
        assert dl.status_code == 200
        assert b"ACTA2" in dl.content

        # 4. Optimize data & Resolve Checkpoint 1
        opt = client.post(f"/api/v1/comparisons/{comp_id}/optimize-data", headers=res_hdr, json={})
        assert opt.status_code == 200
        assert opt.json()["reports"][0]["detected_data_type"] == "bulk_rnaseq"

        cp1 = client.post(
            f"/api/v1/comparisons/{comp_id}/checkpoints/cp1/resolve",
            headers=res_hdr,
            json={"approved": True, "comment": "Verified gene_symbol & counts"},
        )
        assert cp1.status_code == 200

        # 5. Identify targets & Confirm Checkpoint 2
        ident = client.post(f"/api/v1/comparisons/{comp_id}/identify", headers=res_hdr, json={"selection_mode": "automatic"})
        assert ident.status_code == 200
        cands = ident.json()["candidates"]
        assert len(cands) == 2

        decisions = [
            {
                "candidate_id": c["id"],
                "action": "confirm",
                "selected_label": c["proposed_label"],
                "entity_level": c["entity_level"],
            }
            for c in cands
        ]
        conf_t = client.post(
            f"/api/v1/comparisons/{comp_id}/confirm-targets",
            headers=res_hdr,
            json={"decisions": decisions, "save_cell_profiles": True},
        )
        assert conf_t.status_code == 200
        assert len(conf_t.json()["targets"]) == 2

        # 6. Generate Plan & Confirm Checkpoint 3 (verifying unavailable skill cannot be force-enabled)
        plan = client.post(f"/api/v1/comparisons/{comp_id}/plan", headers=res_hdr)
        assert plan.status_code == 200
        illegal = client.post(
            f"/api/v1/comparisons/{comp_id}/plan/confirm",
            headers=res_hdr,
            json={"skill_edits": [{"skill_name": "morphology", "user_enabled": True}]},
        )
        assert illegal.status_code == 400  # Cannot bypass missing-modality guardrail!

        conf_p = client.post(f"/api/v1/comparisons/{comp_id}/plan/confirm", headers=res_hdr, json={"skill_edits": []})
        assert conf_p.status_code == 200

        # 7. Execute real scientific computations & Verify 16-section report + PDF + HTML
        ex = client.post(f"/api/v1/comparisons/{comp_id}/execute", headers=res_hdr)
        assert ex.status_code == 200
        assert ex.json()["comparison_status"] == "COMPLETED"

        results = client.get(f"/api/v1/comparisons/{comp_id}/results", headers=res_hdr).json()["results"]
        skill_names = {r["skill_name"] for r in results}
        assert "gene_expression" in skill_names
        assert "pathway_analysis" in skill_names

        rpt = client.get(f"/api/v1/comparisons/{comp_id}/report", headers=res_hdr)
        assert rpt.status_code == 200
        assert len(rpt.json()["report"]["sections"]) == 16

        pdf = client.get(f"/api/v1/comparisons/{comp_id}/report/pdf", headers=res_hdr)
        assert pdf.status_code == 200
        assert pdf.content.startswith(b"%PDF-")

        html = client.get(f"/api/v1/comparisons/{comp_id}/report/html", headers=res_hdr)
        assert html.status_code == 200
        assert "Universal Cell Comparison Agent" in html.text

        # 8. Submit Checkpoint 4 Feedback (with email/path to verify sanitization) -> Developer Suggestion -> Approve -> Rollback
        fb = client.post(
            f"/api/v1/comparisons/{comp_id}/feedback",
            headers=res_hdr,
            json={
                "checkpoint_type": "CP4_RESULT_FEEDBACK",
                "rating": 3,
                "issue_category": "statistical_method",
                "affected_skill": "pathway_analysis",
                "comment": "Contact researcher@lab.org about /home/secret/file.csv GSEA depth.",
            },
        )
        assert fb.status_code == 201
        assert "researcher@lab.org" not in fb.json()["sanitized_comment"]
        assert "/home/secret" not in fb.json()["sanitized_comment"]

        # Developer views Metadata-Only overview & suggestions
        ov = client.get("/api/v1/developer/overview", headers=dev_hdr)
        assert ov.status_code == 200
        ov_data = ov.json()
        assert ov_data["metrics"]["privacy_mode"] == "METADATA_ONLY_ISOLATED"
        assert ov_data["metrics"]["total_tasks"] >= 1
        assert "researcher@lab.org" not in str(ov_data)

        sugs = client.get("/api/v1/developer/suggestions", headers=dev_hdr).json()["suggestions"]
        pending = [s for s in sugs if s["status"] == "PENDING_REVIEW"]
        assert len(pending) >= 1
        prop_id = pending[0]["id"]

        # Approve & release new config version, then immediately rollback to baseline v1.0.0!
        app_res = client.post(
            f"/api/v1/developer/suggestions/{prop_id}/approve",
            headers=dev_hdr,
            json={"comment": "Staging tests verified; approving."},
        )
        assert app_res.status_code == 200
        assert app_res.json()["released_version"]["is_active"] is True

        rb = client.post(
            "/api/v1/developer/configurations/rollback",
            headers=dev_hdr,
            json={"target_version_tag": "agent_config-v1.0.0", "reason": "Test rollback"},
        )
        assert rb.status_code == 200
        assert rb.json()["is_active"] is True

        # Prometheus metrics endpoint works
        prom = client.get("/metrics")
        assert prom.status_code == 200
        assert "ucca_comparisons_total" in prom.text
