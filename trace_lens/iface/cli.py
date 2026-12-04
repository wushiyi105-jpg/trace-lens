import typer
import uvicorn

app = typer.Typer(no_args_is_help=True)


@app.command()
def serve(port: int = 8043, host: str = '127.0.0.1'):
    """Start the local Trace Lens workbench."""
    uvicorn.run('trace_lens.iface.web:create_app', factory=True, host=host, port=port)


@app.command()
def doctor():
    """Show the local startup contract; does not call a model."""
    typer.echo('Trace Lens · localhost port 8043 · configure BYOK in /app/settings/ai')
