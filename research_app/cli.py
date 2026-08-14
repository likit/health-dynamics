from __future__ import annotations

import click

from config import Config

from research_app.research_app import ViewMode, launch_research_cli


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.option(
    "--dataset",
    type=click.Choice(["real", "synthetic"], case_sensitive=False),
    default="real",
    show_default=True,
    help="Choose which configured SQLite database to inspect.",
)
@click.option(
    "--mode",
    type=click.Choice(["summary", "participation", "all"], case_sensitive=False),
    default="summary",
    show_default=True,
    help="Choose whether to print the dataset summary, participation analysis, or both.",
)
@click.option("--previous-year", type=int, default=None, help="Previous year for participation analysis.")
@click.option("--current-year", type=int, default=None, help="Current year for participation analysis.")
@click.option("--department", type=str, default=None, help="Optional department filter.")
def cli(
    dataset: str,
    mode: ViewMode,
    previous_year: int | None,
    current_year: int | None,
    department: str | None,
) -> None:
    """Run the standalone research CLI."""

    app = launch_research_cli(
        config={
            "REAL_DATABASE_PATH": Config.REAL_DATABASE_PATH,
            "SYNTHETIC_DATABASE_PATH": Config.SYNTHETIC_DATABASE_PATH,
            "REAL_DATASET_NAME": Config.REAL_DATASET_NAME,
            "SYNTHETIC_DATASET_NAME": Config.SYNTHETIC_DATASET_NAME,
            "MIN_CELL_SIZE": Config.MIN_CELL_SIZE,
        },
        dataset=dataset,
        mode=mode,
        previous_year=previous_year,
        current_year=current_year,
        department=department,
    )
    click.echo(app.render_screen())


def main() -> None:
    cli.main(standalone_mode=True)


if __name__ == "__main__":
    main()
