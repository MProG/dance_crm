import asyncio
from typing import Annotated, Literal

import typer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dance_crm.database import async_session_maker
from dance_crm.models import User
from dance_crm.security import hash_password

app = typer.Typer(help="Administrative commands for Dance CRM", add_completion=False)

Role = Literal["manager", "trainer"]


@app.callback()
def main_callback() -> None:
    """Dance CRM administrative CLI."""


class CliError(Exception):
    """CLI error: user-friendly message and a non-zero exit code."""


async def create_user(
    session: AsyncSession,
    username: str,
    password: str,
    full_name: str,
    role: Role,
    email: str | None = None,
) -> User:
    email = email or None
    existing = await session.scalar(select(User.id).where(User.username == username))
    if existing is not None:
        raise CliError(f"Username '{username}' already exists")

    if email is not None:
        existing_email = await session.scalar(
            select(User.id).where(User.email == email)
        )
        if existing_email is not None:
            raise CliError(f"Email '{email}' already exists")

    user = User(
        username=username,
        password_hash=hash_password(password),
        full_name=full_name,
        role=role,
        email=email,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _run_create_user(
    username: str, password: str, full_name: str, role: Role, email: str | None
) -> User:
    async with async_session_maker() as session:
        return await create_user(session, username, password, full_name, role, email)


async def _run_deactivate_user(
    email: str,
) -> User:
    async with async_session_maker() as session:
        return await deactivate_user(session, email)


async def deactivate_user(session: AsyncSession, email: str) -> User:
    query = select(User).where(User.email == email)
    result = await session.execute(query)
    user = result.scalar_one_or_none()

    if user is None:
        raise CliError(f"User with email '{email}' not exists")

    user.is_active = False
    await session.commit()
    await session.refresh(user)
    return user


@app.command("create-user")
def create_user_command(
    username: Annotated[
        str, typer.Option("--username", "-u", help="Employee login", prompt=True)
    ],
    password: Annotated[
        str,
        typer.Option(
            "--password",
            "-p",
            prompt=True,
            hide_input=True,
            confirmation_prompt=True,
            help="Password (hidden when typed interactively)",
        ),
    ],
    full_name: Annotated[
        str, typer.Option("--full-name", help="Full name", prompt=True)
    ],
    role: Annotated[
        Role, typer.Option("--role", "-r", help="manager or trainer", prompt=True)
    ],
    email: Annotated[
        str,
        typer.Option(
            "--email",
            "-e",
            help="Email (press Enter to skip)",
            prompt=True,
            show_default=False,
        ),
    ] = "",
) -> None:
    """Create an employee (manager or trainer) with a password hash."""
    try:
        user = asyncio.run(_run_create_user(username, password, full_name, role, email))
    except CliError as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Employee '{user.username}' created, id={user.id}, role={user.role}")


@app.command("deactivate-user")
def deactivate_user_command(
    email: Annotated[str, typer.Option("--email", "-e", help="Email", prompt=True)],
) -> None:
    try:
        user = asyncio.run(_run_deactivate_user(email))
    except CliError as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Employee '{user.username}' deactivated")


if __name__ == "__main__":
    app()
