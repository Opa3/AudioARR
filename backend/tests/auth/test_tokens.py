import pytest

from audioarr.core.auth import AuthMethod, Principal, Role, TokenCodec
from audioarr.core.auth.tokens import (
    EXTERNAL_LOGIN_MAX_SECONDS,
    OIDC_FLOW_LIFETIME_SECONDS,
    SESSION_LIFETIME_SECONDS,
    SESSION_RENEW_AFTER_SECONDS,
    OidcFlow,
)

ALEX = Principal(name="alex", method=AuthMethod.OIDC, role=Role.USER, groups=("family",))


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def codec(clock: Clock) -> TokenCodec:
    return TokenCodec(TokenCodec.generate_key(), clock=clock)


def test_session_round_trip(codec: TokenCodec) -> None:
    session = codec.issue_session(ALEX)

    decoded = codec.decode_session(codec.encode_session(session))

    assert decoded == session
    assert len(session.csrf_token) >= 32


def test_session_expires_after_its_lifetime(codec: TokenCodec, clock: Clock) -> None:
    admin = Principal(name="admin", method=AuthMethod.LOCAL, role=Role.ADMIN)
    token = codec.encode_session(codec.issue_session(admin))

    clock.now += SESSION_LIFETIME_SECONDS - 1
    assert codec.decode_session(token) is not None
    clock.now += 2
    assert codec.decode_session(token) is None


def test_renewal_is_due_after_a_day(codec: TokenCodec, clock: Clock) -> None:
    session = codec.issue_session(ALEX)

    assert not session.needs_renewal(clock.now + SESSION_RENEW_AFTER_SECONDS - 1)
    assert session.needs_renewal(clock.now + SESSION_RENEW_AFTER_SECONDS)


@pytest.mark.parametrize("method", [AuthMethod.OIDC, AuthMethod.AUDIOBOOKSHELF])
def test_an_external_login_ends_a_week_after_it_however_often_it_is_renewed(
    codec: TokenCodec, clock: Clock, method: AuthMethod
) -> None:
    principal = Principal(name="alex", method=method, role=Role.USER, groups=("family",))
    first = codec.issue_session(principal)
    clock.now += EXTERNAL_LOGIN_MAX_SECONDS - 10
    renewed = codec.issue_session(
        principal, csrf_token=first.csrf_token, logged_in_at=first.logged_in_at
    )
    token = codec.encode_session(renewed)

    assert codec.decode_session(token) == renewed
    clock.now += 10
    assert codec.decode_session(token) is None


def test_the_local_admin_login_has_no_such_end(codec: TokenCodec, clock: Clock) -> None:
    principal = Principal(name="admin", method=AuthMethod.LOCAL, role=Role.ADMIN)
    session = codec.issue_session(
        principal, logged_in_at=int(clock.now) - 3 * EXTERNAL_LOGIN_MAX_SECONDS
    )

    assert codec.decode_session(codec.encode_session(session)) == session


def test_another_key_or_tampering_is_refused(codec: TokenCodec, clock: Clock) -> None:
    token = codec.encode_session(codec.issue_session(ALEX))
    other = TokenCodec(TokenCodec.generate_key(), clock=clock)

    assert other.decode_session(token) is None
    assert codec.decode_session(token[:-4] + "AAAA") is None
    assert codec.decode_session("not a token") is None


def test_flow_token_is_not_a_session_and_the_other_way_round(codec: TokenCodec) -> None:
    flow = OidcFlow(state="s", nonce="n", code_verifier="v", next_path="/wishes")
    flow_token = codec.encode_oidc_flow(flow)
    session_token = codec.encode_session(codec.issue_session(ALEX))

    assert codec.decode_session(flow_token) is None
    assert codec.decode_oidc_flow(session_token) is None
    assert codec.decode_oidc_flow(flow_token) == flow


def test_flow_token_lives_only_minutes(codec: TokenCodec, clock: Clock) -> None:
    token = codec.encode_oidc_flow(OidcFlow(state="s", nonce="n", code_verifier="v", next_path="/"))

    clock.now += OIDC_FLOW_LIFETIME_SECONDS + 1

    assert codec.decode_oidc_flow(token) is None


def test_no_sessions_for_the_api_key(codec: TokenCodec) -> None:
    with pytest.raises(ValueError, match="no sessions"):
        codec.issue_session(Principal(name="api", method=AuthMethod.API_KEY, role=Role.ADMIN))


def test_session_keeps_role_and_groups(codec: TokenCodec) -> None:
    decoded = codec.decode_session(codec.encode_session(codec.issue_session(ALEX)))

    assert decoded is not None
    assert decoded.principal.role is Role.USER
    assert decoded.principal.groups == ("family",)


def test_session_from_before_roles_is_an_admin_with_unknown_groups(
    codec: TokenCodec, clock: Clock
) -> None:
    old = codec._encode(
        {"typ": "session", "sub": "alex", "m": "oidc", "csrf": "x" * 32, "iat": int(clock.now)}
    )

    decoded = codec.decode_session(old)

    assert decoded is not None
    assert decoded.principal == Principal(name="alex", method=AuthMethod.OIDC, role=Role.ADMIN)
    assert decoded.principal.groups is None
