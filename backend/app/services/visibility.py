from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Opportunity, User, UserFeedback


def visible_query(db: Session, user: User):
    """Open listings this user hasn't hidden. Used by the dashboard and by the email digest."""
    q = select(Opportunity).where(Opportunity.status == "open")
    if not settings.show_sample_data:
        q = q.where(Opportunity.is_sample.is_(False))
    hidden = [c for c in db.scalars(select(UserFeedback.company).where(UserFeedback.user_id == user.id, UserFeedback.kind == "hide_company")) if c]
    irrelevant = [i for i in db.scalars(select(UserFeedback.opportunity_id).where(UserFeedback.user_id == user.id, UserFeedback.kind == "irrelevant")) if i]
    if hidden:
        q = q.where(Opportunity.company.notin_(hidden))
    if irrelevant:
        q = q.where(Opportunity.id.notin_(irrelevant))
    return q
