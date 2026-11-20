"""Authenticated reference-data maintenance, separate from imported facts."""
import hmac
import json
import math
import secrets
from functools import wraps

import click
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from app.models import AdminUser, DimCampus, DimOrganization, OrganizationCampusMapping, ReferenceDataAudit

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def csrf_token():
    if "admin_csrf" not in session:
        session["admin_csrf"] = secrets.token_urlsafe(32)
    return session["admin_csrf"]


@admin_bp.context_processor
def admin_context():
    return {"admin_csrf": csrf_token}


@admin_bp.before_request
def protect_posts():
    if current_app.secret_key == "dev-secret-key" or not current_app.secret_key:
        abort(503, description="Configure a private SECRET_KEY before using the admin area.")
    if request.method == "POST":
        expected = session.get("admin_csrf", "")
        if not expected or not hmac.compare_digest(expected, request.form.get("csrf_token", "")):
            abort(400, description="The form expired. Reload the page and try again.")


@admin_bp.after_request
def prevent_admin_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def authenticated(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = db.session.get(AdminUser, session.get("admin_key")) if session.get("admin_key") else None
        if user is None:
            return redirect(url_for("admin.login"))
        return view(user, *args, **kwargs)
    return wrapped


@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        user = AdminUser.query.filter_by(username=request.form.get("username", "")).first()
        # Perform a password hash check even when the account does not exist.
        password_hash = user.password_hash if user else generate_password_hash(secrets.token_urlsafe(32))
        valid = check_password_hash(password_hash, request.form.get("password", ""))
        if user and valid:
            locale = session.get("locale")
            session.clear()
            session.update(admin_key=user.admin_key, locale=locale)
            return redirect(url_for("admin.index"))
        error = "Invalid username or password."
    return render_template("admin/login.html", error=error)


@admin_bp.post("/logout")
@authenticated
def logout(user):
    session.pop("admin_key", None)
    session.pop("admin_csrf", None)
    return redirect(url_for("admin.login"))


def audit(user, entity, key, before, after):
    db.session.add(ReferenceDataAudit(username=user.username, entity=entity, record_key=key,
        before_json=json.dumps(before, ensure_ascii=False) if before is not None else None,
        after_json=json.dumps(after, ensure_ascii=False) if after is not None else None))


def campus_values(campus):
    return dict(name=campus.name, latitude=campus.latitude, longitude=campus.longitude)


@admin_bp.get("/")
@authenticated
def index(user):
    return render_template("admin/index.html", campuses=DimCampus.query.order_by(DimCampus.name).all(),
        mappings=OrganizationCampusMapping.query.order_by(OrganizationCampusMapping.mapping_key).all(),
        organizations=DimOrganization.query.order_by(DimOrganization.name).all(),
        audits=ReferenceDataAudit.query.order_by(ReferenceDataAudit.audit_key.desc()).limit(50).all(), user=user)


@admin_bp.route("/campuses/new", methods=["GET", "POST"])
@admin_bp.route("/campuses/<int:key>/edit", methods=["GET", "POST"])
@authenticated
def campus_edit(user, key=None):
    campus = db.session.get(DimCampus, key) if key is not None else DimCampus()
    if campus is None:
        abort(404)
    error = None
    values = campus_values(campus)
    if request.method == "POST":
        values = {field: request.form.get(field, "").strip() for field in values}
        try:
            if not values['name'] or len(values['name']) > 255:
                raise ValueError("Enter a campus name of at most 255 characters.")
            lat = float(values['latitude']) if values['latitude'] else None
            lon = float(values['longitude']) if values['longitude'] else None
            if (lat is None) != (lon is None):
                raise ValueError("Enter both coordinates, or leave both empty.")
            if lat is not None and not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("Latitude must be between -90 and 90; longitude between -180 and 180.")
            before = campus_values(campus) if key is not None else None
            campus.name, campus.latitude, campus.longitude = values['name'], lat, lon
            db.session.add(campus)
            db.session.flush()
            audit(user, "campus", campus.campus_key, before, campus_values(campus))
            db.session.commit()
            flash("Campus saved.")
            return redirect(url_for("admin.index"))
        except ValueError as exc:
            error = str(exc)
    return render_template("admin/campus.html", campus=campus, values=values, error=error)


@admin_bp.post("/mappings")
@authenticated
def add_mapping(user):
    try:
        org = next((org for org in DimOrganization.query.all()
                    if f'{org.name} ({org.organization_code})' == request.form.get('organization', '')), None)
        campus = db.session.get(DimCampus, int(request.form.get('campus_key', '')))
    except ValueError:
        abort(400)
    if org is None or campus is None:
        abort(400, description="Choose an existing organization and campus.")
    mapping = OrganizationCampusMapping(organization=org, campus=campus)
    db.session.add(mapping)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        flash("That mapping already exists.")
        return redirect(url_for("admin.index"))
    audit(user, "organization_campus_mapping", mapping.mapping_key, None,
          dict(organization_key=org.organization_key, campus_key=campus.campus_key))
    db.session.commit()
    flash("Mapping saved. Checkup assignments were not changed.")
    return redirect(url_for("admin.index"))


@admin_bp.post("/mappings/<int:key>/remove")
@authenticated
def remove_mapping(user, key):
    mapping = db.session.get(OrganizationCampusMapping, key)
    if mapping is None:
        abort(404)
    audit(user, "organization_campus_mapping", key,
          dict(organization_key=mapping.organization_key, campus_key=mapping.campus_key), None)
    db.session.delete(mapping)
    db.session.commit()
    flash("Mapping removed.")
    return redirect(url_for("admin.index"))


def register_admin(app):
    app.register_blueprint(admin_bp)

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin(username, password):
        """Create an administrator (run init-db first)."""
        if not username.strip() or len(username) > 100:
            raise click.ClickException("Use a username of 1–100 characters.")
        if len(password) < 12:
            raise click.ClickException("Use a password of at least 12 characters.")
        if AdminUser.query.filter_by(username=username).first():
            raise click.ClickException("That administrator already exists.")
        db.session.add(AdminUser(username=username, password_hash=generate_password_hash(password)))
        db.session.commit()
        click.echo("Administrator created.")
