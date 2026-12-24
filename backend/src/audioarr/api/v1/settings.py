"""Settings edited in the web UI: read them, change them, test connections.

Only the sections in ``EXPOSED_SECTIONS`` are visible here. A new section stays hidden until
it is added to that list, so internal values (login, signing keys) can never become readable
or editable by accident.

Request and response models are built from the section classes in ``core/settings/schema.py``,
so a new field shows up in the API and its OpenAPI description without changes here.
"""

import asyncio
import os
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Body, HTTPException
from fastapi import status as http_status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, create_model

from audioarr.api.deps import (
    AdaptersDep,
    CurrentUserDep,
    JobsDep,
    MetadataDep,
    SettingsStoreDep,
)
from audioarr.api.security import KEY_NOT_ENOUGH
from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.ai.service import provider_chain, provider_label
from audioarr.core.auth import AuthMethod
from audioarr.core.downloads import client_setup, folder_in_library
from audioarr.core.hermes import test_payload as hermes_test_payload
from audioarr.core.settings import (
    AiSettings,
    AudiobookshelfSettings,
    DownloadClientSettings,
    EbookSettings,
    EmailSettings,
    FilmarrSettings,
    HardcoverSettings,
    HermesSettings,
    InvalidSettingError,
    MamSettings,
    MatrixSettings,
    NtfySettings,
    ProwlarrSettings,
    QbittorrentSettings,
    SabnzbdSettings,
    SearxngSettings,
    SettingsSection,
    SettingsStore,
    UpdatesSettings,
    WebhookSettings,
    email_list,
    section_classes,
)
from audioarr.core.settings.destinations import same_server
from audioarr.core.updates import classify, parse_releases
from audioarr.core.updates.checker import TIMEOUT as UPDATE_TIMEOUT
from audioarr.integrations.base import ConnectionTestResult, IntegrationError
from audioarr.integrations.github.releases import REPOSITORY
from audioarr.integrations.indexers.prowlarr import mam_indexers
from audioarr.integrations.notify.base import Category, Notification, Notifier
from audioarr.jobs.ebooks import ebook_folder_problem
from audioarr.jobs.kinds import queue_account_limits, queue_ebook_links, queue_request_tags

EXPOSED_SECTIONS: tuple[str, ...] = (
    "general",
    "library",
    "prowlarr",
    "qbittorrent",
    "sabnzbd",
    "audiobookshelf",
    "hardcover",
    "ai",
    "searxng",
    "search",
    "downloads",
    "myanonamouse",
    "portal",
    "upgrades",
    "notifications",
    "admin_push",
    "ntfy",
    "matrix",
    "webhook",
    "email",
    "m4b",
    "discover",
    "hermes",
    "adaptations",
    "filmarr",
    "dashboard",
    "settings_search",
    "updates",
    "ebooks",
)
"""Sections this API shows and changes. ``auth`` and ``oidc`` belong to the login API, the
token of the chat agent (``hermes_access``) to ``api/v1/hermes.py``."""

_KEEP_OR_REMOVE = (
    "New value. Leave the field out to keep the stored value; null or an empty string removes it."
)

router = APIRouter()


# --- Models --------------------------------------------------------------------------------


def _public_model(section_class: type[SettingsSection]) -> type[BaseModel]:
    """The section as ``public_dump()`` returns it: secrets replaced by ``<field>_set``."""
    secrets = section_class.secret_fields()
    fields: dict[str, Any] = {}
    for name, field in section_class.model_fields.items():
        if name in secrets:
            fields[f"{name}_set"] = (
                bool,
                Field(description=f"Whether {name} is stored. The value is never returned."),
            )
        else:
            fields[name] = (field.annotation, ...)
    return create_model(f"{section_class.__name__}Public", **fields)


def _changes_model(section_class: type[SettingsSection]) -> type[BaseModel]:
    """Every field optional: only the fields that are sent are changed.

    Values are checked again by the settings store, which knows the full rules (addresses,
    trimmed text). Its errors have the same shape as FastAPI's own validation errors.
    """
    secrets = section_class.secret_fields()
    fields: dict[str, Any] = {}
    for name, field in section_class.model_fields.items():
        if name in secrets:
            fields[name] = (str | None, Field(default=None, description=_KEEP_OR_REMOVE))
        else:
            # Left out means "unchanged", not "default", so no default is documented.
            fields[name] = (field.annotation, Field(default=None, json_schema_extra=_no_default))
    return create_model(
        f"{section_class.__name__}Changes",
        __config__=ConfigDict(extra="forbid"),
        **fields,
    )


def _no_default(schema: dict[str, Any]) -> None:
    schema.pop("default", None)


_SECTION_CLASSES = section_classes()
_PUBLIC_MODELS = {name: _public_model(_SECTION_CLASSES[name]) for name in EXPOSED_SECTIONS}
_CHANGES_MODELS = {name: _changes_model(_SECTION_CLASSES[name]) for name in EXPOSED_SECTIONS}

AllSettings = create_model(
    "AllSettings",
    **{name: (model, ...) for name, model in _PUBLIC_MODELS.items()},  # type: ignore[call-overload]
)


class ConnectionCheck(ConnectionTestResult):
    """Result of a connection test."""

    missing: list[str] = Field(default_factory=list)
    """Settings fields that have to be filled in before the test can run."""


class LibraryChoice(BaseModel):
    id: str
    name: str
    media_type: str
    folders: list[str]
    """Folders of the library as Audiobookshelf sees them."""


class ModelChoices(BaseModel):
    """Models the chosen AI provider offers, for the model field."""

    ok: bool
    message: str = ""
    missing: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)


class IndexerChoice(BaseModel):
    id: str
    name: str
    priority: int
    """Prowlarr's priority, lower comes first."""


class IndexerChoices(BaseModel):
    """MyAnonamouse indexers in Prowlarr, to choose the one AudioARR searches."""

    ok: bool
    message: str = ""
    missing: list[str] = Field(default_factory=list)
    indexers: list[IndexerChoice] = Field(default_factory=list)
    """Best priority first. Without a choice, AudioARR searches the first."""


class LibraryChoices(BaseModel):
    """Libraries offered by Audiobookshelf, to choose the one that shows the library folder."""

    ok: bool
    message: str = ""
    missing: list[str] = Field(default_factory=list)
    libraries: list[LibraryChoice] = Field(default_factory=list)


# --- Helpers -------------------------------------------------------------------------------


_ACCESS_FIELDS = frozenset({"tag_requesters", "requester_tag", "only_own_books"})
"""Fields of ``audiobookshelf`` that change the tags of books or what the accounts see."""
_EBOOK_LINK_FIELDS = {
    "audiobookshelf": frozenset({"url", "token"}),
    "ebooks": frozenset({"folder", "abs_library_id"}),
}
"""Fields after which the e-books have to be looked up in Audiobookshelf again."""


def _changes(body: BaseModel | None) -> dict[str, Any]:
    return {} if body is None else body.model_dump(exclude_unset=True)


def _not_configured(error: NotConfiguredError) -> ConnectionCheck:
    return ConnectionCheck(ok=False, message=str(error), missing=list(error.missing))


def _rejected(error: InvalidSettingError) -> RequestValidationError:
    """A store error as a 422 in the same shape as FastAPI's own, without the rejected value."""
    return RequestValidationError(
        [
            {"type": "value_error", "loc": ("body", *_location(field)), "msg": reason}
            for field, reason in error.errors.items()
        ]
    )


def _location(field: str) -> list[str | int]:
    return [int(part) if part.isdigit() else part for part in field.split(".")]


def _preview[T: SettingsSection](
    store: SettingsStore, section_class: type[T], changes: dict[str, Any]
) -> T:
    try:
        section = store.preview(section_class.section, changes)
    except InvalidSettingError as error:
        raise _rejected(error) from None
    if not isinstance(section, section_class):
        raise TypeError(f"settings section {section_class.section} has an unexpected type")
    return section


def _check_ebook_folder(store: SettingsStore, changes: dict[str, Any]) -> None:
    """E-books can only be switched on with a folder they can be filed into."""
    section = _preview(store, EbookSettings, changes)
    if not section.enabled:
        return
    settings = store.current.model_copy(update={"ebooks": section})
    problem = ebook_folder_problem(settings)
    if problem is None and not Path(section.folder).is_dir():
        problem = "Diesen Ordner gibt es nicht (im Container von AudioARR)"
    elif problem is None and not os.access(section.folder, os.W_OK):
        problem = "In diesen Ordner darf AudioARR nicht schreiben"
    if problem is not None:
        raise _rejected(InvalidSettingError("ebooks", {"folder": problem}))


def _check_api_key_may(store: SettingsStore, name: str, changes: dict[str, Any]) -> None:
    """Two switches that would give the API key more than it has: handing out this app's access
    data, and the server that decides who may log in with an Audiobookshelf account."""
    current = store.current
    shares = (
        name == "filmarr" and changes.get("share_settings") and not (current.filmarr.share_settings)
    )
    moves_login = (
        name == "audiobookshelf"
        and current.abs_login.enabled
        and "url" in changes
        and not same_server(current.audiobookshelf.url, changes["url"])
    )
    if shares or moves_login:
        raise HTTPException(http_status.HTTP_403_FORBIDDEN, KEY_NOT_ENOUGH)


# --- Read and change -----------------------------------------------------------------------


@router.get("", response_model=AllSettings)
async def get_all_settings(store: SettingsStoreDep) -> dict[str, Any]:
    """All sections the web UI edits. Secrets appear only as ``<field>_set``."""
    sections = store.current.sections()
    return {name: sections[name].public_dump() for name in EXPOSED_SECTIONS}


def _add_section_routes(name: str) -> None:
    public_model = _PUBLIC_MODELS[name]
    changes_model = _CHANGES_MODELS[name]

    async def read_section(store: SettingsStoreDep) -> dict[str, Any]:
        section: SettingsSection = getattr(store.current, name)
        return section.public_dump()

    async def change_section(
        store: SettingsStoreDep,
        jobs: JobsDep,
        user: CurrentUserDep,
        changes: Annotated[changes_model, Body()],  # type: ignore[valid-type]
    ) -> dict[str, Any]:
        values = _changes(changes)
        if user.method is AuthMethod.API_KEY:
            _check_api_key_may(store, name, values)
        if name == "ebooks":
            _check_ebook_folder(store, values)
        try:
            section = await store.update(name, values)
        except InvalidSettingError as error:
            raise _rejected(error) from None
        if name == "audiobookshelf" and _ACCESS_FIELDS & set(values):
            # Another text of the tag, or the accounts are to see only their books or all
            # again: the books and the accounts follow right away (``jobs/abs_access.py``).
            await queue_request_tags(jobs)
            await queue_account_limits(jobs)
        if _EBOOK_LINK_FIELDS.get(name, frozenset()) & set(values):
            await queue_ebook_links(jobs)
        return section.public_dump()

    read_section.__doc__ = f"The section ``{name}``. Secrets appear only as ``<field>_set``."
    change_section.__doc__ = (
        f"Change some fields of ``{name}``. Fields that are left out keep their value."
    )
    router.add_api_route(
        f"/{name}",
        read_section,
        methods=["GET"],
        response_model=public_model,
        name=f"get_{name}_settings",
    )
    router.add_api_route(
        f"/{name}",
        change_section,
        methods=["PATCH"],
        response_model=public_model,
        name=f"change_{name}_settings",
    )


for _name in EXPOSED_SECTIONS:
    _add_section_routes(_name)


# --- Connection tests ----------------------------------------------------------------------
#
# The body of a test holds the values of the form, saved or not. Fields that are left out
# (a secret that was not typed again) are taken from the stored settings. Nothing is saved.


type _Test = Callable[
    [SettingsStore, Adapters, dict[str, Any]], Coroutine[Any, Any, ConnectionCheck]
]


def _add_test_route(name: str, test: _Test, summary: str) -> None:
    changes_model = _CHANGES_MODELS[name]

    async def run_test(
        store: SettingsStoreDep,
        adapters: AdaptersDep,
        changes: Annotated[changes_model | None, Body()] = None,  # type: ignore[valid-type]
    ) -> ConnectionCheck:
        return await test(store, adapters, _changes(changes))

    run_test.__doc__ = summary
    router.add_api_route(
        f"/{name}/test",
        run_test,
        methods=["POST"],
        response_model=ConnectionCheck,
        name=f"test_{name}_connection",
    )


async def _test_prowlarr(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, ProwlarrSettings, changes)
    try:
        indexer = adapters.indexer(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    try:
        result = await indexer.test()
    finally:
        await indexer.aclose()
    if result.ok and settings.usenet and not store.current.sabnzbd.configured():
        result.message += ". SABnzbd ist noch nicht eingerichtet, erst dann wird im Usenet gesucht"
    return ConnectionCheck(**result.model_dump())


def _check_category_folder(
    check: ConnectionCheck, store: SettingsStore, settings: DownloadClientSettings
) -> ConnectionCheck:
    """A working client whose category folder is the library folder or lies in it fails the
    test: its downloads would show up in Audiobookshelf before they are checked."""
    root = store.current.library.root
    folder = folder_in_library(client_setup(settings), root)
    if not check.ok or folder is None:
        return check
    return check.model_copy(
        update={
            "ok": False,
            "message": (
                f"{check.message}, aber der Kategorie-Ordner {settings.save_path} liegt in der "
                f"Bibliothek ({root}): Downloads tauchen dann in Audiobookshelf auf, bevor "
                "AudioARR sie geprüft hat. Wähle einen Ordner außerhalb der Bibliothek, zum "
                "Beispiel im Download-Ordner"
            ),
        }
    )


async def _test_sabnzbd(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, SabnzbdSettings, changes)
    try:
        client = adapters.usenet_client(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    try:
        result = await client.test()
    finally:
        await client.aclose()
    return _check_category_folder(ConnectionCheck(**result.model_dump()), store, settings)


async def _test_qbittorrent(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, QbittorrentSettings, changes)
    try:
        client = adapters.download_client(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    try:
        result = await client.test()
    finally:
        await client.aclose()
    return _check_category_folder(ConnectionCheck(**result.model_dump()), store, settings)


async def _test_audiobookshelf(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, AudiobookshelfSettings, changes)
    try:
        target = adapters.library_target(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    try:
        result = await target.test()
        if not result.ok or not settings.library_id:
            return ConnectionCheck(**result.model_dump())
        try:
            libraries = await target.list_libraries()
        except IntegrationError as error:
            return ConnectionCheck(ok=False, message=str(error), version=result.version)
    finally:
        await target.aclose()
    if not any(
        library.id == settings.library_id and library.media_type == "book" for library in libraries
    ):
        return ConnectionCheck(
            ok=False,
            message="Audiobookshelf: die gewählte Bücherbibliothek gibt es nicht (mehr)",
            version=result.version,
        )
    return ConnectionCheck(**result.model_dump())


async def _test_ai(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    """The chosen provider, then every fallback in order (each needs its own key)."""
    settings = _preview(store, AiSettings, changes)
    results: list[ConnectionTestResult] = []
    for index, provider in enumerate(provider_chain(settings)):
        single = settings.model_copy(update={"provider": provider, "fallback_providers": ()})
        try:
            client = adapters.ai_client(single)
        except NotConfiguredError as error:
            if index == 0:
                return _not_configured(error)
            results.append(
                ConnectionTestResult(
                    ok=False,
                    message=f"{provider_label(provider)}: nicht eingerichtet, es fehlt "
                    f"{', '.join(error.missing)}",
                )
            )
            continue
        try:
            results.append(await client.test())
        finally:
            await client.aclose()
    if len(results) == 1:
        return ConnectionCheck(**results[0].model_dump())
    lines = [results[0].message] + [
        f"Ersatz {number}: {result.message}" for number, result in enumerate(results[1:], start=1)
    ]
    return ConnectionCheck(
        ok=all(result.ok for result in results),
        message="\n".join(lines),
        version=results[0].version,
    )


async def _test_searxng(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, SearxngSettings, changes)
    try:
        search = adapters.web_search(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    try:
        result = await search.test()
    finally:
        await search.aclose()
    return ConnectionCheck(**result.model_dump())


async def _test_hardcover(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, HardcoverSettings, changes)
    try:
        client = adapters.hardcover(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    async with client:
        result = await client.test()
    return ConnectionCheck(**result.model_dump())


async def _test_filmarr(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, FilmarrSettings, changes)
    try:
        client = adapters.filmarr(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    async with client:
        result = await client.test()
    return ConnectionCheck(**result.model_dump())


async def _test_updates(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, UpdatesSettings, changes)
    source = adapters.releases(settings)
    try:
        async with asyncio.timeout(UPDATE_TIMEOUT):
            releases = parse_releases(await source.list())
    except TimeoutError:
        return ConnectionCheck(ok=False, message="GitHub: keine Antwort (Zeitüberschreitung)")
    except IntegrationError as error:
        return ConnectionCheck(ok=False, message=classify(error, has_token=source.has_token)[1])
    finally:
        await source.aclose()
    if not releases:
        return ConnectionCheck(
            ok=True, message=f"GitHub: {REPOSITORY} gefunden, noch keine Version veröffentlicht"
        )
    return ConnectionCheck(
        ok=True,
        message=f"GitHub: {REPOSITORY} gefunden, neueste Version {releases[0].version}",
        version=releases[0].version,
    )


async def _test_mam(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, MamSettings, changes)
    try:
        client = adapters.mam(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    used = settings.session_id.get_secret_value() if settings.session_id else ""
    async with client:
        result = await client.test()
    if result.ok and client.session_id != used:
        # MyAnonamouse sent a new session id: from now on only that one is valid.
        await store.update("myanonamouse", {"session_id": client.session_id})
    return ConnectionCheck(**result.model_dump())


_add_test_route(
    "prowlarr",
    _test_prowlarr,
    "Check address and API key, and which MyAnonamouse indexer a search asks.",
)
_add_test_route("qbittorrent", _test_qbittorrent, "Check address and login of qBittorrent.")
_add_test_route("sabnzbd", _test_sabnzbd, "Check address and API key of SABnzbd (Usenet).")
_add_test_route(
    "audiobookshelf",
    _test_audiobookshelf,
    "Check address and token (admin rights), and that the chosen library exists.",
)
_add_test_route("hardcover", _test_hardcover, "Check the Hardcover token. Reads nothing else.")
_add_test_route("filmarr", _test_filmarr, "Check address and API key of Filmarr.")
_add_test_route(
    "updates",
    _test_updates,
    "Read the releases of AudioARR on GitHub with the token and name the newest one.",
)
_add_test_route(
    "myanonamouse",
    _test_mam,
    "Read the MyAnonamouse account with the session (mam_id), over the proxy if one is set.",
)
_add_test_route(
    "ai",
    _test_ai,
    "Check the chosen language model: address or API key, and that the model exists. "
    "For Ollama Cloud the answer names the remaining credit. Generates nothing.",
)
_add_test_route(
    "searxng",
    _test_searxng,
    "Check the SearXNG address with a test search (JSON answers must be switched on).",
)


TEST_MESSAGE = Notification(
    title="Testnachricht",
    message="AudioARR kann dir hier Nachrichten schicken.",
    category=Category.TEST,
)


async def _send_test(build: Callable[[], Notifier]) -> ConnectionCheck:
    try:
        notifier = build()
    except NotConfiguredError as error:
        return _not_configured(error)
    try:
        await notifier.send(TEST_MESSAGE)
    except IntegrationError as error:
        return ConnectionCheck(ok=False, message=str(error))
    finally:
        await notifier.aclose()
    return ConnectionCheck(ok=True, message=f"{notifier.name}: Testnachricht gesendet")


async def _test_ntfy(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, NtfySettings, changes)
    return await _send_test(lambda: adapters.ntfy(settings))


async def _test_matrix(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, MatrixSettings, changes)
    return await _send_test(lambda: adapters.matrix(settings))


async def _test_webhook(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, WebhookSettings, changes)
    return await _send_test(lambda: adapters.webhook(settings))


async def _test_email(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, EmailSettings, changes)
    try:
        mailer = adapters.mailer(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    to = email_list(settings.to)
    if not to:
        return ConnectionCheck(
            ok=False, message="E-mail: a test needs an admin address", missing=["to"]
        )
    try:
        await mailer.send_mail(to, f"AudioARR: {TEST_MESSAGE.title}", TEST_MESSAGE.message)
    except IntegrationError as error:
        return ConnectionCheck(ok=False, message=str(error))
    return ConnectionCheck(ok=True, message=f"E-mail: Testmail an {', '.join(to)} gesendet")


async def _test_hermes(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> ConnectionCheck:
    settings = _preview(store, HermesSettings, changes)
    try:
        webhook = adapters.hermes_webhook(settings)
    except NotConfiguredError as error:
        return _not_configured(error)
    try:
        # A new id each time: the agent drops a message whose id it saw in the last hour.
        await webhook.post(
            hermes_test_payload(settings), delivery_id=f"audioarr-test-{uuid4().hex}"
        )
    except IntegrationError as error:
        return ConnectionCheck(ok=False, message=str(error))
    finally:
        await webhook.aclose()
    return ConnectionCheck(ok=True, message=f"{webhook.name}: Testnachricht gesendet")


_add_test_route("ntfy", _test_ntfy, "Send a test message to the ntfy topic.")
_add_test_route(
    "matrix", _test_matrix, "Send a test message to the Matrix room (room ID or alias)."
)
_add_test_route("webhook", _test_webhook, "Post a test message to the webhook.")
_add_test_route(
    "email", _test_email, "Send a test mail to the admin addresses over the mail server."
)
_add_test_route(
    "hermes", _test_hermes, "Post a signed test message to the webhook of the chat agent."
)


async def _audiobookshelf_libraries(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> LibraryChoices:
    settings = _preview(store, AudiobookshelfSettings, changes)
    try:
        target = adapters.library_target(settings)
    except NotConfiguredError as error:
        return LibraryChoices(ok=False, message=str(error), missing=list(error.missing))
    try:
        libraries = await target.list_libraries()
    except IntegrationError as error:
        return LibraryChoices(ok=False, message=str(error))
    finally:
        await target.aclose()
    return LibraryChoices(
        ok=True,
        libraries=[
            LibraryChoice(
                id=library.id,
                name=library.name,
                media_type=library.media_type,
                folders=list(library.folders),
            )
            for library in libraries
            # Podcast libraries cannot hold audiobooks.
            if library.media_type == "book"
        ],
    )


def _add_libraries_route() -> None:
    changes_model = _CHANGES_MODELS["audiobookshelf"]

    async def list_libraries(
        store: SettingsStoreDep,
        adapters: AdaptersDep,
        changes: Annotated[changes_model | None, Body()] = None,  # type: ignore[valid-type]
    ) -> LibraryChoices:
        """The book libraries of Audiobookshelf, with the values of the form as for a test."""
        return await _audiobookshelf_libraries(store, adapters, _changes(changes))

    router.add_api_route(
        "/audiobookshelf/libraries",
        list_libraries,
        methods=["POST"],
        response_model=LibraryChoices,
        name="list_audiobookshelf_libraries",
    )


_add_libraries_route()


def _add_models_route() -> None:
    changes_model = _CHANGES_MODELS["ai"]

    async def list_models(
        store: SettingsStoreDep,
        adapters: AdaptersDep,
        changes: Annotated[changes_model | None, Body()] = None,  # type: ignore[valid-type]
    ) -> ModelChoices:
        """Models of the chosen AI provider, with the values of the form as for a test."""
        settings = _preview(store, AiSettings, _changes(changes))
        try:
            client = adapters.ai_client(settings)
        except NotConfiguredError as error:
            return ModelChoices(ok=False, message=str(error), missing=list(error.missing))
        try:
            models = await client.list_models()
        except IntegrationError as error:
            return ModelChoices(ok=False, message=str(error))
        finally:
            await client.aclose()
        return ModelChoices(ok=True, models=models)

    router.add_api_route(
        "/ai/models",
        list_models,
        methods=["POST"],
        response_model=ModelChoices,
        name="list_ai_models",
    )


_add_models_route()


async def _prowlarr_indexers(
    store: SettingsStore, adapters: Adapters, changes: dict[str, Any]
) -> IndexerChoices:
    settings = _preview(store, ProwlarrSettings, changes)
    try:
        indexer = adapters.indexer(settings)
    except NotConfiguredError as error:
        return IndexerChoices(ok=False, message=str(error), missing=list(error.missing))
    try:
        indexers = await indexer.list_indexers()
    except IntegrationError as error:
        return IndexerChoices(ok=False, message=str(error))
    finally:
        await indexer.aclose()
    return IndexerChoices(
        ok=True,
        indexers=[
            IndexerChoice(id=item.id, name=item.name, priority=item.priority)
            for item in mam_indexers(indexers)
        ],
    )


def _add_indexers_route() -> None:
    changes_model = _CHANGES_MODELS["prowlarr"]

    async def list_indexers(
        store: SettingsStoreDep,
        adapters: AdaptersDep,
        changes: Annotated[changes_model | None, Body()] = None,  # type: ignore[valid-type]
    ) -> IndexerChoices:
        """The MyAnonamouse indexers of Prowlarr, with the values of the form as for a test."""
        return await _prowlarr_indexers(store, adapters, _changes(changes))

    router.add_api_route(
        "/prowlarr/indexers",
        list_indexers,
        methods=["POST"],
        response_model=IndexerChoices,
        name="list_prowlarr_indexers",
    )


_add_indexers_route()


@router.post("/audible/test", response_model=ConnectionCheck)
async def test_audible_connection(metadata: MetadataDep) -> ConnectionCheck:
    """Check that the Audible catalog and Audnexus answer. Needs no settings."""
    result = await metadata.test()
    return ConnectionCheck(**result.model_dump())
