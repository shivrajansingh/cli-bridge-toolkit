"""Small SDK-backed CLI for the Google Antigravity Agent.

This complements the external ``agy`` command-line tool: it uses the official
``google-antigravity`` Python SDK and a ``GEMINI_API_KEY`` instead of a local
``agy`` login. Commands are intentionally thin wrappers around the SDK.
"""

from __future__ import annotations

import asyncio
import importlib
import os
from typing import Any

import click

from . import config as settings


def _load_sdk() -> tuple[Any, Any]:
    try:
        sdk = importlib.import_module("google.antigravity")
    except ImportError as exc:
        raise click.ClickException(
            "google-antigravity is not installed. Reinstall the package with: "
            "pip install 'cli-bridge-toolkit'"
        ) from exc
    return sdk.Agent, sdk.LocalAgentConfig


def _warn_if_no_key() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        click.echo(
            click.style(
                "WARNING: GEMINI_API_KEY is not set. Set it in the environment or "
                "in a .env file (see .env.example) before sending prompts.",
                fg="yellow",
            ),
            err=True,
        )


async def _echo_response(response: Any, *, thoughts: bool) -> None:
    if thoughts:
        click.echo(click.style("Thoughts:", fg="magenta"))
        async for token in response.thoughts:
            click.echo(token, nl=False)
        click.echo("\n" + click.style("Response:", fg="cyan"))
    async for token in response:
        click.echo(token, nl=False)
    click.echo()


@click.group()
def cli() -> None:
    """CLI Bridge Toolkit: Google Antigravity SDK commands."""


@cli.command()
@click.option(
    "--model",
    default=None,
    help="Model identifier to use (defaults to the SDK default model).",
)
@click.option(
    "--system-instructions",
    default=None,
    help="System instructions or persona for the agent.",
)
@click.option(
    "--thoughts/--no-thoughts",
    default=False,
    help="Also show internal model thoughts/reasoning before each answer.",
)
def chat(model: str, system_instructions: str, thoughts: bool) -> None:
    """Start an interactive chat session with the Antigravity agent."""
    _warn_if_no_key()
    agent_cls, config_cls = _load_sdk()

    async def run_chat() -> None:
        agent_config = config_cls(model=model, system_instructions=system_instructions)
        async with agent_cls(config=agent_config) as agent:
            click.echo(
                click.style(
                    "Starting interactive Antigravity loop. Type 'exit' or press Ctrl+D to quit.",
                    fg="cyan",
                )
            )
            while True:
                try:
                    prompt = (await asyncio.to_thread(input, "You> ")).strip()
                except (EOFError, KeyboardInterrupt):
                    click.echo()
                    break
                if not prompt:
                    continue
                if prompt.lower() in {"exit", "quit"}:
                    break
                try:
                    response = await agent.chat(prompt)
                    await _echo_response(response, thoughts=thoughts)
                except KeyboardInterrupt:
                    click.echo("\nInterrupted.")
                except Exception as exc:
                    click.echo(f"Error: {exc}", err=True)

    try:
        asyncio.run(run_chat())
    except KeyboardInterrupt:
        click.echo("\nGoodbye!")


@cli.command()
@click.argument("prompt")
@click.option(
    "--model",
    default=None,
    help="Model identifier to use (defaults to the SDK default model).",
)
@click.option(
    "--thoughts/--no-thoughts",
    default=False,
    help="Stream internal model thoughts/reasoning before the final answer.",
)
def ask(prompt: str, model: str, thoughts: bool) -> None:
    """Send a single prompt to the agent and stream the response."""
    _warn_if_no_key()
    agent_cls, config_cls = _load_sdk()

    async def run_ask() -> None:
        agent_config = config_cls(model=model)
        async with agent_cls(config=agent_config) as agent:
            response = await agent.chat(prompt)
            await _echo_response(response, thoughts=thoughts)

    try:
        asyncio.run(run_ask())
    except KeyboardInterrupt:
        click.echo("\nInterrupted.")


@cli.command()
def info() -> None:
    """Show credential presence, SDK availability, and bridge configuration."""
    key = os.environ.get("GEMINI_API_KEY")
    try:
        importlib.import_module("google.antigravity")
        sdk_state = "installed"
    except ImportError:
        sdk_state = "not installed"

    click.echo(click.style("--- CLI Bridge Toolkit configuration ---", fg="cyan"))
    click.echo(f"GEMINI_API_KEY: {'configured' if key else 'not set'}")
    click.echo(f"google-antigravity SDK: {sdk_state}")
    try:
        click.echo(f"Antigravity CLI binary: {settings.get_agy_bin()}")
        click.echo(f"API bind address: {settings.get_api_host()}:{settings.get_api_port()}")
        click.echo(f"API key: {'configured' if settings.get_api_key() else 'not set'}")
    except ValueError as exc:
        click.echo(f"Configuration error: {exc}")
    click.echo(f"Working directory: {os.getcwd()}")


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    cli()


if __name__ == "__main__":
    main()
