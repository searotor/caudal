"""Route modules. Importing a module registers its routes in ``app.api.routing.ROUTES``."""

from __future__ import annotations


def load_all() -> None:
    # First: `/budget/recurring` has to be registered before `/budget/{month}`.
    import app.api.routes.recurring_routes  # noqa: F401
    from app.api.routes import (  # noqa: F401 - the import is the registration
        advances_routes,
        auth_routes,
        backup_routes,
        budget_routes,
        cashflow_routes,
        charts,
        counterparties_routes,
        deposits_routes,
        forecast_routes,
        grid_routes,
        imports_routes,
        instruments,
        masters,
        matches_routes,
        movements,
        portfolio_routes,
        prices_routes,
        profiles_routes,
        reconciliation_routes,
        reports_routes,
        review_routes,
        settings_routes,
        system,
        wealth_routes,
    )
