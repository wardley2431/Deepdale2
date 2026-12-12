"""Atomic account provisioning with temporary secrets held only in memory."""

from io import BytesIO
import secrets
from xml.sax.saxutils import escape

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction

from accounts.permissions import assign_role
from audit.services import record
from training.models import Course


ROLES = {"Trainee", "Instructor", "Administrator"}


def _administrator(actor):
    if not actor or not actor.is_authenticated or not actor.pk:
        raise PermissionDenied("Administrator access is required.")
    try:
        current = get_user_model().objects.select_for_update(of=("self",)).get(pk=actor.pk)
    except get_user_model().DoesNotExist:
        raise PermissionDenied("Administrator access is required.")
    if not current.is_active or not current.is_administrator:
        raise PermissionDenied("Administrator access is required.")
    return current


def _temporary_password(used=None):
    used = used if used is not None else set()
    for _ in range(100):
        password = secrets.token_urlsafe(15)
        if password not in used:
            used.add(password)
            return password
    raise ValidationError("Unable to generate a unique temporary password. Please retry.")


def _provision(data, actor, password, course=None):
    role = data.get("role") or "Trainee"
    if role not in ROLES:
        raise ValidationError("Select a valid application role.")
    allowed = {"username", "first_name", "last_name", "rank", "current_course", "is_active", "email"}
    values = {key: value for key, value in data.items() if key in allowed}
    if course is not None:
        values["current_course"] = course
    user = get_user_model()(**values, must_change_password=True)
    user.set_password(password)
    user.full_clean()
    try:
        user.save()
    except IntegrityError as exc:
        # full_clean handles ordinary validation; a concurrent administrator can
        # still claim the same username between validation and INSERT.
        raise ValidationError("The username or selected account configuration is no longer available. Refresh and try again.") from exc
    assign_role(user, role)
    record(actor, "user.created", user, after={"username": user.username, "role": role, "course": str(user.current_course) if user.current_course_id else "", "active": user.is_active, "must_change_password": True})
    return user


@transaction.atomic
def create_course_with_trainees(course_data, rows, actor):
    actor = _administrator(actor)
    allowed = {"name", "description", "start_date", "end_date", "active"}
    course = Course(**{key: value for key, value in course_data.items() if key in allowed})
    course.full_clean()
    try:
        course.save()
    except IntegrityError as exc:
        raise ValidationError("This course name or selected configuration is no longer available. Refresh and try again.") from exc
    record(actor, "course.created", course, after={"name": course.name, "active": course.active})
    credentials = []
    used = set()
    for row in rows:
        if row.get("DELETE") or not row.get("username"):
            continue
        # The course bulk workflow always creates trainees, regardless of supplied
        # browser role values. Instructor/admin accounts use the account workflow.
        data = dict(row, role="Trainee")
        password = _temporary_password(used)
        user = _provision(data, actor, password, course=course)
        credentials.append((user, password))
    return course, credential_pdf(credentials, course=course)


@transaction.atomic
def create_user(data, actor):
    actor = _administrator(actor)
    password = _temporary_password()
    user = _provision(data, actor, password)
    return user, credential_pdf([(user, password)])


@transaction.atomic
def reset_password(user, actor):
    # Reset involves two accounts. Match destructive workflows' stable account
    # order rather than locking the actor and target in opposite request orders.
    list(get_user_model().objects.select_for_update(of=("self",)).order_by("pk").values_list("pk", flat=True))
    actor = _administrator(actor)
    current = get_user_model().objects.select_for_update(of=("self",)).get(pk=user.pk)
    password = _temporary_password()
    current.set_password(password)
    current.must_change_password = True
    current.save(update_fields=["password", "must_change_password"])
    record(actor, "user.password_reset", current, after={"must_change_password": True})
    return credential_pdf([(current, password)])


def credential_pdf(entries, course=None):
    """Create one printable A4 credential page per account, without persistence."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=(210 * mm, 297 * mm), rightMargin=23 * mm, leftMargin=23 * mm, topMargin=29 * mm, bottomMargin=25 * mm, title="DEEPDALE 2 account credentials", author="DEEPDALE 2")
    styles = getSampleStyleSheet()
    heading = ParagraphStyle("CredentialHeading", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=23, leading=29, textColor=colors.HexColor("#142b42"), spaceAfter=9 * mm)
    subheading = ParagraphStyle("CredentialSubheading", parent=styles["Heading2"], fontSize=13, leading=18, textColor=colors.HexColor("#274b63"), spaceAfter=6 * mm)
    body = ParagraphStyle("CredentialBody", parent=styles["BodyText"], fontSize=11, leading=17, spaceAfter=5 * mm)
    label = ParagraphStyle("CredentialLabel", parent=body, fontSize=9, leading=13, textColor=colors.HexColor("#44566b"), spaceAfter=0)
    value = ParagraphStyle("CredentialValue", parent=body, fontName="Helvetica-Bold", fontSize=14, leading=21, spaceAfter=0, wordWrap="CJK", alignment=TA_LEFT)
    credential = ParagraphStyle("CredentialSecret", parent=value, fontName="Courier-Bold")
    story = []

    def footer(canvas, doc):
        canvas.setStrokeColor(colors.HexColor("#d3dde6"))
        canvas.line(23 * mm, 22 * mm, 187 * mm, 22 * mm)
        canvas.setFillColor(colors.HexColor("#627286"))
        canvas.setFont("Helvetica", 8)
        canvas.drawString(23 * mm, 17 * mm, "DEEPDALE 2 | Training and assessment")
        canvas.drawRightString(187 * mm, 17 * mm, "Personal account credentials")

    for index, (user, password) in enumerate(entries):
        if index:
            story.append(PageBreak())
        full_name = " ".join(part for part in [str(user.rank) if user.rank_id else "", user.first_name, user.last_name] if part) or user.username
        course_name = str(user.current_course) if user.current_course_id else "No course alignment"
        story.extend([
            Paragraph("DEEPDALE 2", heading),
            Paragraph("Your training account", subheading),
            Paragraph(escape(course_name), body),
            Paragraph(escape(full_name), value),
            Spacer(1, 14 * mm),
        ])
        card = Table([
            [Paragraph("USERNAME", label)],
            [Paragraph(escape(user.username), credential)],
            [Paragraph("TEMPORARY PASSWORD", label)],
            [Paragraph(escape(password), credential)],
        ], colWidths=[164 * mm])
        card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f5f8")),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#ccd9e3")),
            ("LEFTPADDING", (0, 0), (-1, -1), 8 * mm),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8 * mm),
            ("TOPPADDING", (0, 0), (-1, -1), 3 * mm),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3 * mm),
        ]))
        story.extend([
            card,
            Spacer(1, 12 * mm),
            Paragraph("At your first login, you will be required to change this temporary password before accessing your training tasks.", body),
            Paragraph("Keep this sheet private. Enter the username and password exactly as printed. Your instructor will provide the local DEEPDALE 2 web address.", body),
        ])
    if not entries:
        story.extend([Paragraph("DEEPDALE 2", heading), Paragraph("Course created", subheading), Paragraph(escape(str(course)) if course else "No account credentials were generated.", body), Paragraph("No trainee rows were supplied. Accounts can be added through the Users page.", body)])
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
