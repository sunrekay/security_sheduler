"""python -m src.cron.run <job> [--slug --name --timezone --owner-login | --path]."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from src.composition import AppContainer
from src.cron import jobs

log = logging.getLogger("shifts.cron")


async def _main(args: argparse.Namespace) -> None:
    container = await AppContainer.build()
    try:
        if args.job == "provision_organization":
            org_id, owner = await jobs.provision_organization(
                container,
                slug=args.slug,
                name=args.name,
                timezone=args.timezone,
                owner_login=args.owner_login,
                owner_name=args.owner_name,
                owner_password=args.owner_password,
            )
            log.info("organization provisioned", extra={"organization_id": str(org_id)})
            _emit_credentials([owner] if owner else [])
        elif args.job == "seed_demo":
            credentials = await jobs.seed_demo(
                container, slug=args.slug, name=args.name, timezone=args.timezone, password=args.demo_password
            )
            _emit_credentials(credentials)
        elif args.job == "load_calendar_norms":
            rows = await jobs.load_calendar_norms(container, path=args.path, country=args.country)
            log.info("calendar norms loaded", extra={"rows": rows})
        else:
            await jobs.run_job(container, args.job)
    finally:
        await container.aclose()


def _emit_credentials(items: list[jobs.Credentials]) -> None:
    """Пароли — только в stdout вызывающему, не в логи и не в файлы."""
    for item in items:
        sys.stdout.write(f"{item.username}\t{item.password}\n")


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="shifts-cron")
    parser.add_argument("job", choices=[*jobs.JOBS, "provision_organization", "seed_demo", "load_calendar_norms"])
    parser.add_argument("--slug")
    parser.add_argument("--name")
    parser.add_argument("--owner-login", help="логин владельца новой организации (без префикса slug)")
    parser.add_argument("--owner-name", default="Владелец")
    parser.add_argument("--owner-password", help="пароль владельца; без него — сгенерированный в stdout")
    parser.add_argument("--demo-password", default="demo2026", help="общий пароль демо-логинов seed_demo")
    parser.add_argument("--timezone", default="Europe/Moscow")
    parser.add_argument("--path")
    parser.add_argument("--country", default="RU")
    return parser.parse_args(argv)


if __name__ == "__main__":
    asyncio.run(_main(parse()))
