import base64

import pytest

from audioarr.integrations.base import IntegrationAuthError, IntegrationUnavailableError
from audioarr.integrations.identity import IdentityTokenError, OidcProvider
from tests.auth.keycloak import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeKeycloak

REDIRECT = "https://audioarr.test/api/v1/auth/oidc/callback"


def provider(keycloak: FakeKeycloak, *, secret: str | None = CLIENT_SECRET) -> OidcProvider:
    return OidcProvider(ISSUER, CLIENT_ID, secret, transport=keycloak.transport)


async def login(keycloak: FakeKeycloak, oidc: OidcProvider) -> object:
    request = await oidc.authorization_request(REDIRECT)
    code, state = keycloak.authorize(request.url)
    assert state == request.state
    return await oidc.complete(
        code=code, redirect_uri=REDIRECT, nonce=request.nonce, code_verifier=request.code_verifier
    )


async def test_full_login_returns_verified_claims() -> None:
    keycloak = FakeKeycloak()
    async with provider(keycloak) as oidc:
        claims = await login(keycloak, oidc)

    assert claims.model_dump() == {  # type: ignore[attr-defined]
        "subject": "c0ffee00-0000-4000-8000-000000000001",
        "username": "alex",
        "email": "alex@example.test",
        "groups": ("audioarr", "family"),
        "roles": (),
        "name": None,
        "picture": None,
    }
    header = keycloak.token_requests[0].headers["authorization"]
    assert (
        base64.b64decode(header.removeprefix("Basic ")).decode() == f"{CLIENT_ID}:{CLIENT_SECRET}"
    )


async def test_secret_goes_into_the_form_if_basic_auth_is_not_offered() -> None:
    keycloak = FakeKeycloak(auth_methods=("client_secret_post",))
    async with provider(keycloak) as oidc:
        await login(keycloak, oidc)

    body = keycloak.token_requests[0].content.decode()
    assert "client_secret=" in body
    assert "authorization" not in keycloak.token_requests[0].headers


async def test_public_client_sends_only_its_id() -> None:
    keycloak = FakeKeycloak()
    async with provider(keycloak, secret=None) as oidc:
        await login(keycloak, oidc)

    assert "client_secret" not in keycloak.token_requests[0].content.decode()


async def test_username_falls_back_to_email_and_sub() -> None:
    keycloak = FakeKeycloak(claims={"sub": "only-sub", "email": "e@example.test"})
    async with provider(keycloak) as oidc:
        claims = await login(keycloak, oidc)
    assert claims.username == "e@example.test"  # type: ignore[attr-defined]

    keycloak = FakeKeycloak(claims={"sub": "only-sub"})
    async with provider(keycloak) as oidc:
        claims = await login(keycloak, oidc)
    assert claims.username == "only-sub"  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("keycloak", "message"),
    [
        (FakeKeycloak(nonce_override="replayed"), "another login"),
        (FakeKeycloak(audience="other-client"), "Audience"),
        (FakeKeycloak(audience=[CLIENT_ID, "other"]), "another client"),
        (FakeKeycloak(issuer_in_token="https://evil.test/realms/home"), "issuer"),
        (FakeKeycloak(expires_in=-3600), "expired"),
        (FakeKeycloak(algorithm="HS256"), "HS256"),
        (FakeKeycloak(algorithm="none"), "none"),
        (FakeKeycloak(sign_with_other_key=True), "signature"),
        (FakeKeycloak(claims={"preferred_username": "no-sub"}), "sub"),
    ],
    ids=[
        "nonce",
        "audience",
        "azp-missing",
        "issuer",
        "expired",
        "symmetric-alg",
        "alg-none",
        "wrong-key",
        "sub-missing",
    ],
)
async def test_bad_id_tokens_are_refused(keycloak: FakeKeycloak, message: str) -> None:
    async with provider(keycloak) as oidc:
        with pytest.raises(IdentityTokenError, match=message):
            await login(keycloak, oidc)


async def test_metadata_must_name_the_configured_issuer() -> None:
    keycloak = FakeKeycloak(issuer_in_metadata="https://elsewhere.test/realms/home")
    async with provider(keycloak) as oidc:
        with pytest.raises(IdentityTokenError, match="different address"):
            await oidc.authorization_request(REDIRECT)
        result = await oidc.test()
    assert not result.ok


async def test_wrong_client_secret_is_an_auth_error() -> None:
    keycloak = FakeKeycloak()
    async with provider(keycloak, secret="wrong-secret") as oidc:
        with pytest.raises(IntegrationAuthError):
            await login(keycloak, oidc)


async def test_connection_test() -> None:
    async with provider(FakeKeycloak()) as oidc:
        result = await oidc.test()

    assert result.ok
    assert ISSUER in result.message


async def test_unreachable_issuer() -> None:
    import httpx

    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with OidcProvider(ISSUER, CLIENT_ID, transport=httpx.MockTransport(fail)) as oidc:
        with pytest.raises(IntegrationUnavailableError):
            await oidc.authorization_request(REDIRECT)
        assert not (await oidc.test()).ok
