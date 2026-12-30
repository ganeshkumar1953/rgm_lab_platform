"""In-app notification creation and event trigger helpers."""

from typing import Optional

from sqlalchemy.orm import Session

from models import Batch, Experiment, Lab, Notification, StudentEnrollment, Submission


def create_notification(
    db: Session,
    *,
    recipient_id: int,
    notif_type: str,
    title: str,
    message: str,
    related_entity_type: Optional[str] = None,
    related_entity_id: Optional[int] = None,
    dedupe_key: Optional[str] = None,
) -> Optional[Notification]:
    """Queue a notification in the current DB session, skipping duplicates."""
    if dedupe_key is not None:
        existing = (
            db.query(Notification.id)
            .filter(
                Notification.recipient_id == recipient_id,
                Notification.dedupe_key == dedupe_key,
            )
            .first()
        )
        if existing is not None:
            return None

    notif = Notification(
        recipient_id=recipient_id,
        type=notif_type,
        title=title,
        message=message,
        related_entity_type=related_entity_type,
        related_entity_id=related_entity_id,
        dedupe_key=dedupe_key,
    )
    db.add(notif)
    return notif


def notify_experiment_published(db: Session, exp: Experiment) -> int:
    """Notify all active enrolled students in the experiment's batch."""
    if exp.lab_id is None or exp.batch_id is None:
        return 0
    student_ids = [
        row[0]
        for row in db.query(StudentEnrollment.student_id)
        .filter(
            StudentEnrollment.batch_id == exp.batch_id,
            StudentEnrollment.is_active.is_(True),
        )
        .all()
    ]
    created = 0
    for sid in student_ids:
        res = create_notification(
            db,
            recipient_id=sid,
            notif_type="experiment_published",
            title=f"New Experiment: Exp {exp.number} - {exp.title}",
            message=f"Experiment {exp.number} ({exp.title}) has been published for your batch.",
            related_entity_type="experiment",
            related_entity_id=exp.id,
            dedupe_key=f"exp_pub:{exp.id}:batch:{exp.batch_id}",
        )
        if res is not None:
            created += 1
    return created


def notify_submission_reviewed(
    db: Session,
    sub: Submission,
    exp: Experiment,
) -> Optional[Notification]:
    """Notify the submitting student when faculty approves or requests changes."""
    if sub.status == "approved":
        title = f"Submission Approved: Exp {exp.number}"
        base_msg = f"Your submission for Experiment {exp.number} ({exp.title}) was approved."
    else:
        title = f"Changes Requested: Exp {exp.number}"
        base_msg = (
            f"Faculty requested changes on your submission for Experiment {exp.number} ({exp.title})."
        )
    if sub.faculty_comment:
        base_msg += f" Comment: {sub.faculty_comment}"

    stamp = sub.reviewed_at.isoformat() if sub.reviewed_at else ""
    return create_notification(
        db,
        recipient_id=sub.student_id,
        notif_type="submission_reviewed",
        title=title,
        message=base_msg,
        related_entity_type="submission",
        related_entity_id=sub.id,
        dedupe_key=f"sub_rev:{sub.id}:{sub.status}:{stamp}",
    )


def notify_registration_decision(
    db: Session,
    student_id: int,
    approved: bool,
    reason: str = "",
) -> Optional[Notification]:
    """Notify a student of registration approval or rejection."""
    status_label = "approved" if approved else "rejected"
    title = "Registration Approved" if approved else "Registration Rejected"
    message = (
        "Your student registration has been approved."
        if approved
        else "Your student registration was rejected."
    )
    if reason.strip():
        message += f" Reason: {reason.strip()}"
    return create_notification(
        db,
        recipient_id=student_id,
        notif_type="registration_status",
        title=title,
        message=message,
        related_entity_type="user",
        related_entity_id=student_id,
        dedupe_key=f"reg_decision:{student_id}:{status_label}",
    )


def notify_enrollment_change(
    db: Session,
    student_id: int,
    batch: Batch,
    action: str,
    enrollment_id: Optional[int] = None,
) -> Optional[Notification]:
    """Notify a student about a batch enrollment addition, update, or removal."""
    titles = {
        "enrolled": f"Enrolled in {batch.name}",
        "updated": f"Enrollment Updated: {batch.name}",
        "deactivated": f"Enrollment Deactivated: {batch.name}",
        "reactivated": f"Enrollment Reactivated: {batch.name}",
        "removed": f"Removed from {batch.name}",
    }
    messages = {
        "enrolled": f"You have been enrolled in batch '{batch.name}' ({batch.academic_year}).",
        "updated": f"Your batch enrollment was updated to '{batch.name}' ({batch.academic_year}).",
        "deactivated": f"Your enrollment in batch '{batch.name}' ({batch.academic_year}) was deactivated.",
        "reactivated": f"Your enrollment in batch '{batch.name}' ({batch.academic_year}) was reactivated.",
        "removed": f"You have been removed from batch '{batch.name}' ({batch.academic_year}).",
    }
    return create_notification(
        db,
        recipient_id=student_id,
        notif_type="enrollment_changed",
        title=titles.get(action, f"Enrollment Changed: {batch.name}"),
        message=messages.get(action, f"Your enrollment in '{batch.name}' was updated."),
        related_entity_type="enrollment",
        related_entity_id=enrollment_id,
    )


def notify_allocation_change(
    db: Session,
    faculty_id: int,
    lab: Lab,
    batch: Batch,
    action: str,
    assignment_id: Optional[int] = None,
) -> Optional[Notification]:
    """Notify a faculty member about a lab/batch assignment change."""
    titles = {
        "assigned": f"Assigned to {lab.code} ({batch.name})",
        "updated": f"Assignment Updated: {lab.code} ({batch.name})",
        "deactivated": f"Assignment Deactivated: {lab.code} ({batch.name})",
        "reactivated": f"Assignment Reactivated: {lab.code} ({batch.name})",
        "removed": f"Assignment Removed: {lab.code} ({batch.name})",
    }
    messages = {
        "assigned": f"You have been assigned to {lab.code} - {lab.name} for batch '{batch.name}'.",
        "updated": f"Your assignment was updated to {lab.code} - {lab.name} for batch '{batch.name}'.",
        "deactivated": f"Your assignment for {lab.code} ({batch.name}) was deactivated.",
        "reactivated": f"Your assignment for {lab.code} ({batch.name}) was reactivated.",
        "removed": f"Your assignment for {lab.code} ({batch.name}) was removed.",
    }
    return create_notification(
        db,
        recipient_id=faculty_id,
        notif_type="allocation_changed",
        title=titles.get(action, f"Allocation Changed: {lab.code}"),
        message=messages.get(action, f"Your assignment for {lab.code} ({batch.name}) was updated."),
        related_entity_type="assignment",
        related_entity_id=assignment_id,
    )
