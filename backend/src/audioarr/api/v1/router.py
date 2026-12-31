from fastapi import APIRouter, Depends, Security

from audioarr.api.deps import api_key_scheme
from audioarr.api.roles import enforce_role
from audioarr.api.v1 import (
    ai,
    auth,
    blocklist,
    catalog,
    catalog_edit,
    chapters,
    companion,
    dashboard,
    discover,
    downloads,
    ebooks,
    events,
    gaps,
    hardcover,
    hermes,
    history,
    imports,
    inventory,
    library,
    library_duplicates,
    library_full_check,
    library_moves,
    library_review,
    library_swipe,
    links,
    lists,
    m4b,
    mam,
    monitoring,
    notifications,
    overview,
    own_books,
    personal,
    quality_profiles,
    questions,
    recap,
    releases,
    reports,
    roles,
    settings,
    settings_search,
    stats,
    system,
    unlocks,
    upgrades,
    users,
    watchlist,
    wishes,
)

# Login is enforced for all of /api by audioarr.api.security.AuthMiddleware. The first
# dependency only documents the API key in OpenAPI, so "Authorize" in /api/docs works for every
# route. The second keeps portal users out of every route not marked with @for_users.
router = APIRouter(dependencies=[Security(api_key_scheme), Depends(enforce_role)])
router.include_router(system.router, prefix="/system", tags=["system"])
router.include_router(auth.router, prefix="/auth", tags=["auth"])
router.include_router(catalog.router, tags=["catalog"])
router.include_router(catalog_edit.router, tags=["catalog"])
router.include_router(wishes.router, prefix="/wishes", tags=["wishes"])
router.include_router(questions.router, prefix="/questions", tags=["wishes"])
router.include_router(releases.router, tags=["releases"])
router.include_router(
    quality_profiles.router, prefix="/quality-profiles", tags=["quality profiles"]
)
router.include_router(settings.router, prefix="/settings", tags=["settings"])
router.include_router(downloads.router, prefix="/downloads", tags=["downloads"])
router.include_router(ebooks.router, prefix="/ebooks", tags=["ebooks"])
router.include_router(history.router, prefix="/history", tags=["history"])
router.include_router(imports.router, prefix="/imports", tags=["imports"])
router.include_router(blocklist.router, prefix="/blocklist", tags=["blocklist"])
router.include_router(inventory.router, prefix="/inventory", tags=["inventory"])
router.include_router(own_books.router, prefix="/inventory", tags=["inventory"])
router.include_router(library_review.router, prefix="/library/review", tags=["library"])
router.include_router(library_moves.router, prefix="/library/moves", tags=["library"])
router.include_router(library_swipe.router, prefix="/library/swipe", tags=["library"])
router.include_router(library_duplicates.router, prefix="/library/duplicates", tags=["library"])
router.include_router(chapters.router, prefix="/library/chapters", tags=["library"])
router.include_router(library_full_check.router, prefix="/library/full-check", tags=["library"])
router.include_router(library.router, prefix="/library", tags=["library"])
router.include_router(gaps.router, prefix="/gaps", tags=["library"])
router.include_router(users.router, prefix="/users", tags=["users"])
router.include_router(roles.router, prefix="/roles", tags=["users"])
router.include_router(notifications.router, prefix="/notifications", tags=["notifications"])
router.include_router(ai.router, prefix="/ai", tags=["ai"])
router.include_router(m4b.router, prefix="/m4b", tags=["m4b"])
router.include_router(mam.router, prefix="/mam", tags=["myanonamouse"])
router.include_router(monitoring.router, tags=["monitoring"])
router.include_router(events.router, prefix="/events", tags=["events"])
router.include_router(hardcover.router, tags=["hardcover"])
router.include_router(discover.router, prefix="/discover", tags=["discover"])
router.include_router(personal.router, tags=["notifications"])
router.include_router(recap.router, tags=["recap"])
router.include_router(reports.router, prefix="/reports", tags=["reports"])
router.include_router(watchlist.router, prefix="/watchlist", tags=["watchlist"])
router.include_router(unlocks.router, prefix="/unlocks", tags=["watchlist"])
router.include_router(links.router, prefix="/links", tags=["links"])
router.include_router(lists.router, prefix="/lists", tags=["lists"])
router.include_router(stats.router, prefix="/stats", tags=["stats"])
router.include_router(overview.router, prefix="/overview", tags=["overview"])
router.include_router(hermes.router, prefix="/hermes", tags=["hermes"])
router.include_router(upgrades.router, prefix="/upgrades", tags=["upgrades"])
router.include_router(dashboard.router, prefix="/dashboard", tags=["dashboard"])
router.include_router(companion.router, prefix="/companion", tags=["companion"])
router.include_router(settings_search.router, prefix="/settings-search", tags=["settings"])
