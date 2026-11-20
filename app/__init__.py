import click
from dotenv import load_dotenv
from flask import Flask, before_render_template, g, request, session
from flask_sqlalchemy import SQLAlchemy

from app.health_dynamics.localization import (
    DEFAULT_LOCALE,
    LOCALE_COOKIE_NAME,
    build_base_copy,
    build_locale_url,
    build_participation_copy,
    localized_metric_label,
    normalize_locale,
    translate,
)

load_dotenv()

db = SQLAlchemy()


def add_debug_template_name(sender, template, context, **extra):
    if sender.debug:
        context["debug_template_name"] = template.name


def create_app(config_object: str = "config.Config") -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object)
    before_render_template.connect(add_debug_template_name, sender=app)

    db.init_app(app)
    from app import models
    from app.views import main_bp

    app.register_blueprint(main_bp)
    from app.admin import register_admin

    register_admin(app)
    register_commands(app)
    register_locale_hooks(app)

    return app


def register_locale_hooks(app: Flask) -> None:
    @app.before_request
    def load_request_locale() -> None:
        requested_locale = request.args.get("lang")
        cookie_locale = request.cookies.get(LOCALE_COOKIE_NAME)
        session_locale = session.get("locale")
        locale = normalize_locale(requested_locale or cookie_locale or session_locale or DEFAULT_LOCALE)
        g.current_locale = locale
        if requested_locale:
            session["locale"] = locale

    @app.after_request
    def persist_request_locale(response):
        locale = getattr(g, "current_locale", DEFAULT_LOCALE)
        response.set_cookie(
            LOCALE_COOKIE_NAME,
            locale,
            max_age=60 * 60 * 24 * 365,
            samesite="Lax",
        )
        return response

    @app.context_processor
    def inject_locale_helpers():
        locale = getattr(g, "current_locale", DEFAULT_LOCALE)
        return {
            "current_locale": locale,
            "available_locales": ("en", "th"),
            "base_copy": build_base_copy(locale=locale),
            "participation_copy": build_participation_copy(locale=locale),
            "t": lambda key, **kwargs: translate(key, locale=locale, **kwargs),
            "language_switch_url": build_locale_url,
            "metric_label": localized_metric_label,
        }


def register_commands(app: Flask) -> None:
    @app.cli.command("rebuild-analytics")
    def rebuild_analytics_command() -> None:
        from analytics.pipeline import rebuild_analytics

        for name, stats in rebuild_analytics().items():
            click.echo(f"{name}: {stats}")

    @app.cli.command("init-db")
    def init_db_command() -> None:
        from etl.organization_schema import upgrade_organization_schema

        upgrade_organization_schema()
        click.echo("Initialized the database.")
