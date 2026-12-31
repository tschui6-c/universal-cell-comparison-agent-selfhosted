"""Seed PostgreSQL with default organization, dev/researcher accounts (dev mode only), skill registry, and config baselines."""

from __future__ import annotations

from sqlalchemy.orm import Session

from agent.orchestrator.engine import get_runtime_tool_versions
from backend.authentication.auth_service import hash_password
from backend.database.config import get_settings
from backend.database.models import (
    ExecutionEnvironmentRecord,
    Organization,
    SkillRegistryEntry,
    ToolVersion,
    User,
)
from backend.database.session import session_scope
from execution_router.router import PrivacyAwareExecutionRouter
from monitoring.suggestion_engine.engine import ensure_initial_config_versions
from skills.registry import get_skill_registry


def seed_database(db: Session) -> None:
    settings = get_settings()

    org = db.query(Organization).filter(Organization.slug == "ucca-research-lab").first()
    if not org:
        org = Organization(
            name="UCCA Computational Biology Lab",
            slug="ucca-research-lab",
            default_execution_env="user_local",
            privacy_policy_json={"default_sensitivity": "INTERNAL", "fail_closed_external_api": True},
        )
        db.add(org)
        db.flush()

    if settings.seed_demo_users:
        default_users = [
            ("researcher@ucca.local", "Dr. Lin Wei (Researcher)", "ResearcherPass123!", "researcher"),
            ("developer@ucca.local", "Alex Chen (Agent Developer)", "DeveloperPass123!", "developer"),
            ("admin@ucca.local", "Platform SysAdmin", "SysAdminPass123!", "sysadmin"),
        ]
        for email, full_name, pwd, role in default_users:
            if not db.query(User).filter(User.email == email).first():
                db.add(
                    User(
                        organization_id=org.id,
                        email=email,
                        full_name=full_name,
                        password_hash=hash_password(pwd),
                        role=role,
                    )
                )

    # Sync Skill Registry entries
    registry = get_skill_registry()
    for skill in registry.all_skills():
        m = skill.manifest
        entry = db.query(SkillRegistryEntry).filter(SkillRegistryEntry.name == m.name).first()
        if not entry:
            entry = SkillRegistryEntry(
                name=m.name,
                version=m.version,
                category=m.category,
                description=m.description,
                supported_input_types_json=m.supported_input_types,
                data_requirements_json=m.data_requirements,
                dependencies_json=m.dependencies,
                compute_requirements_json=m.compute_requirements,
                privacy_manifest_json=m.privacy_manifest,
            )
            db.add(entry)
        else:
            entry.version = m.version
            entry.description = m.description

    # Sync runtime Tool Versions
    for tname, tver in get_runtime_tool_versions().items():
        if not db.query(ToolVersion).filter(ToolVersion.tool_name == tname, ToolVersion.version == tver).first():
            db.add(ToolVersion(tool_name=tname, version=tver, category="python_scientific", availability_status="installed"))

    # Sync Execution Environment Snapshots
    router = PrivacyAwareExecutionRouter()
    for snap in router.get_all_provider_snapshots():
        env_rec = db.query(ExecutionEnvironmentRecord).filter(ExecutionEnvironmentRecord.name == snap["provider_name"]).first()
        if not env_rec:
            db.add(
                ExecutionEnvironmentRecord(
                    name=snap["provider_name"],
                    env_type=snap["env_type"],
                    provider_status=snap["status"],
                    capabilities_json=snap,
                    cost_budget_usd=snap.get("budget_limit_usd"),
                )
            )
        else:
            env_rec.provider_status = snap["status"]
            env_rec.capabilities_json = snap

    ensure_initial_config_versions(db)
    db.flush()


if __name__ == "__main__":
    with session_scope() as db:
        seed_database(db)
    print("Database seeded successfully.")
