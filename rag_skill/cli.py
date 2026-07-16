import typer

app = typer.Typer(help="Turn documentation sources into Agent Skills.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """rag-skill: documentation → Agent Skill."""


if __name__ == "__main__":
    app()
