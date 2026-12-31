"""Tenant isolation and resource ownership access-control helpers."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from backend.database.models import Comparison, Dataset, User


def assert_comparison_access(db: Session, comparison_id: str, user: User) -> Comparison:
    comp = db.query(Comparison).filter(Comparison.id == comparison_id).first()
    if not comp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comparison not found")
    if user.role == "developer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Developer role has metadata-only monitoring access and cannot inspect raw researcher comparisons.",
        )
    if user.role != "sysadmin" and comp.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied: comparison belongs to another user")
    return comp


def assert_dataset_access(db: Session, dataset_id: str, user: User) -> Dataset:
    ds = db.query(Dataset).filter(Dataset.id == dataset_id).first()
    if not ds:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    if user.role == "developer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Developer role is blocked from accessing raw biological datasets (Metadata Privacy Filter).",
        )
    if user.role != "sysadmin" and ds.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied: dataset belongs to another user")
    return ds
