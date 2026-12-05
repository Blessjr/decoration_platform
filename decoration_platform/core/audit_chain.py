"""Verification of the audit log's hash chain.

Entries are written in id order, each carrying the previous entry's digest and a
digest of its own canonical payload. Recomputing the chain detects an edited
field, a forged row inserted without rehashing, and a deleted row that left a
gap. It cannot detect someone who rewrites the whole chain with database access
— that is what off-site log shipping is for — but it does catch a quiet edit of
one row, which is the realistic tampering case.
"""
from __future__ import annotations

from dataclasses import dataclass

from core.models import AuditLog


@dataclass(frozen=True)
class ChainCheck:
    ok: bool
    checked: int
    broken_id: int | None = None
    reason: str = ""


def verify_audit_chain(queryset=None, *, since_id: int = 0) -> ChainCheck:
    """Walk the chain in id order and report the first inconsistency.

    ``since_id`` continues from an entry verified earlier: the first row checked
    must still point at the digest of the row before it, so a break is never
    hidden by starting mid-chain.
    """
    qs = (queryset if queryset is not None else AuditLog.objects.all()).order_by("id")
    if since_id:
        qs = qs.filter(id__gt=since_id)
        previous = (
            AuditLog.objects.filter(id=since_id).values_list("entry_hash", flat=True).first()
        )
        if previous is None:
            return ChainCheck(False, 0, since_id, f"entry {since_id} does not exist")
    else:
        previous = ""

    checked = 0
    for entry in qs.iterator(chunk_size=500):
        checked += 1
        if entry.entry_hash != entry.compute_hash(entry.prev_hash):
            return ChainCheck(
                False, checked, entry.id, "entry does not match its own recorded digest"
            )
        if entry.prev_hash != previous:
            return ChainCheck(False, checked, entry.id, "entry does not link to the previous digest")
        previous = entry.entry_hash
    return ChainCheck(True, checked)


def chain_is_intact() -> bool:
    return verify_audit_chain().ok
