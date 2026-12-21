"""Use the project's owning account, never the visitor's account, for storage."""
from hashlib import sha256
from datetime import timezone


def filecloud_company(project):
    value = str(getattr(project, "auth_account_id", "") or "").strip()
    return sha256(value.encode()).hexdigest() if value else ""


def filecloud_metadata(project):
    from models.project_numbers import reference

    result = {}
    if company := filecloud_company(project):
        result["storage_company"] = company
    if number := reference(project):
        from services.project_service import _numbered_cost_center
        result["project_number"] = number
        result["cost_center"] = _numbered_cost_center(project, number)
        created = project.created_at
        if created:
            result["project_created_at"] = (created if created.tzinfo else created.replace(tzinfo=timezone.utc)).timestamp()
        result["city"] = str(project.city or "").strip()
    return result
