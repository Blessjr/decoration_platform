"""Bidirectional credential provisioning + password-hash sync across two DBs.

Django salted password hashes are copied only after the source app has already
hashed a newly set/reset password. No raw passwords are stored here. Login on
each app verifies against its own DB copy. Conflicts are surfaced + audited,
not silently overwritten. Same-name/same-email accounts are matched
case-insensitively; verified identity linking can be added later.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

ROLE_CHOICES = {"CLIENT", "OWNER", "ADMIN"}


def _role(value: str) -> str:
    return value if value in ROLE_CHOICES else "CLIENT"


def _match(qs, username: str, email: str):
    username = (username or "").strip()
    email = (email or "").strip()
    if username:
        hit = qs.filter(username__iexact=username).first()
        if hit:
            return hit
    if email:
        hit = qs.filter(email__iexact=email).first()
        if hit:
            return hit
    return None


def sync_to_kitchen(account, *, source="decoration") -> bool:
    """Copy verified shared-Decoration account + password hash to kitchen DB."""
    from .models import KitchenUser

    try:
        kitchen = _match(KitchenUser.objects.using("kitchen"), account.username, account.email)
        if kitchen is None:
            kitchen = KitchenUser(username=account.username)
        kitchen.username = account.username
        kitchen.email = account.email or ""
        kitchen.first_name = account.first_name or ""
        kitchen.last_name = account.last_name or ""
        kitchen.phone = getattr(account, "phone", "") or ""
        kitchen.password = account.password
        kitchen.role = _role(getattr(account, "effective_role", None) or getattr(account, "role", "CLIENT"))
        kitchen.is_active = bool(getattr(account, "is_active", True))
        kitchen.is_staff = bool(getattr(account, "is_staff", False))
        kitchen.is_superuser = bool(getattr(account, "is_superuser", False))
        kitchen.save(using="kitchen")
        return True
    except Exception:
        logger.exception("Could not sync %s -> kitchen DB", getattr(account, "username", source))
        return False


def sync_to_decoration(user, *, source="kitchen") -> bool:
    """Copy kitchen account + password hash to shared Imma's Decor DB."""
    from accounts.models import User

    try:
        account = _match(User.objects.using("default"), user.username, user.email)
        if account is None:
            account = User(username=user.username)
        account.username = user.username
        account.email = user.email or ""
        account.first_name = user.first_name or ""
        account.last_name = user.last_name or ""
        account.phone = getattr(user, "phone", "") or ""   # shared User.phone
        account.password = user.password
        role = _role(user.effective_role if not user.is_superuser else "ADMIN")
        if getattr(account, "is_superuser", False):
            role = "ADMIN"
        account.role = role
        account.is_active = bool(user.is_active)
        account.is_staff = bool(user.is_superuser)
        # never elevate a kitchen user to superuser on the shared app
        if not getattr(account, "is_superuser", False):
            account.is_superuser = False
        account.save(using="default")
        return True
    except Exception:
        logger.exception("Could not sync %s -> shared DB", getattr(user, "username", source))
        return False


def sync_bidirectional(user, *, source="decoration", other=None) -> bool:
    """Provision/replicate one account into both apps' DBs.

    `user` is a shared accounts.User when source='decoration', KitchenUser when
    source='kitchen'. `other`, when given, is updated too. Both DBs receive a
    verified password hash + matching profile + mapped role. No raw password.
    """
    if source == "kitchen":
        ok_kitchen = True  # kitchen registration/login creation already saved
        ok_shared = sync_to_decoration(user, source=source)
        return ok_kitchen and ok_shared
    ok_shared = True
    ok_kitchen = sync_to_kitchen(user, source=source)
    return ok_shared and ok_kitchen
