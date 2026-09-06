"""Тонкие роутеры по ресурсам; регистрируются в app.create_app()."""

from __future__ import annotations

from fastapi import APIRouter

from src.api.routers import duties, employees, health, me, reports, schedule, searches, seats, settings, sites, teams


def all_routers() -> list[APIRouter]:
    return [
        health.router,
        me.router,
        employees.router,
        teams.router,
        sites.router,
        schedule.router,
        duties.router,
        seats.router,
        searches.router,
        settings.router,
        reports.router,
    ]
