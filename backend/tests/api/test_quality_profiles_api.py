import httpx


async def test_migration_brings_a_default_profile(client: httpx.AsyncClient) -> None:
    profiles = (await client.get("/api/v1/quality-profiles")).json()

    assert len(profiles) == 1
    assert profiles[0]["is_default"] is True
    assert profiles[0]["formats"] == ["m4b", "m4a", "mp3"]


async def test_create_update_and_switch_default(client: httpx.AsyncClient) -> None:
    created = await client.post(
        "/api/v1/quality-profiles",
        json={
            "name": "Hörspiele",
            "preferred_kind": "audio_drama",
            "formats": ["m4b", "mp3"],
            "is_default": True,
        },
    )
    assert created.status_code == 201, created.text
    profile = created.json()
    assert profile["preferred_kind"] == "audio_drama"

    profiles = (await client.get("/api/v1/quality-profiles")).json()
    assert [(p["name"], p["is_default"]) for p in profiles] == [
        ("Hörspiele", True),
        ("Standard", False),
    ]

    changed = await client.patch(
        f"/api/v1/quality-profiles/{profile['id']}", json={"min_bitrate_kbps": 64}
    )
    assert changed.status_code == 200
    assert changed.json()["min_bitrate_kbps"] == 64
    assert changed.json()["formats"] == ["m4b", "mp3"]


async def test_contradicting_changes_are_refused(client: httpx.AsyncClient) -> None:
    default = (await client.get("/api/v1/quality-profiles")).json()[0]

    reject_mp3 = await client.patch(
        f"/api/v1/quality-profiles/{default['id']}", json={"mp3_policy": "reject"}
    )
    repeated = await client.patch(
        f"/api/v1/quality-profiles/{default['id']}", json={"formats": ["m4b", "m4b"]}
    )
    empty_name = await client.patch(f"/api/v1/quality-profiles/{default['id']}", json={"name": ""})
    null_flag = await client.patch(
        f"/api/v1/quality-profiles/{default['id']}", json={"prefer_unabridged": None}
    )

    assert [r.status_code for r in (reject_mp3, repeated, empty_name, null_flag)] == [422] * 4


async def test_names_are_unique(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/quality-profiles", json={"name": "Standard"})

    assert response.status_code == 409


async def test_default_profile_stays(client: httpx.AsyncClient) -> None:
    default = (await client.get("/api/v1/quality-profiles")).json()[0]
    other = (await client.post("/api/v1/quality-profiles", json={"name": "Englisch"})).json()

    unset = await client.patch(
        f"/api/v1/quality-profiles/{default['id']}", json={"is_default": False}
    )
    delete_default = await client.delete(f"/api/v1/quality-profiles/{default['id']}")
    delete_other = await client.delete(f"/api/v1/quality-profiles/{other['id']}")

    assert unset.status_code == 409
    assert delete_default.status_code == 409
    assert delete_other.status_code == 204
    assert (await client.get(f"/api/v1/quality-profiles/{other['id']}")).status_code == 404


async def test_the_cutoff_for_upgrades(client: httpx.AsyncClient) -> None:
    default = (await client.get("/api/v1/quality-profiles")).json()[0]
    assert (default["upgrade_until_format"], default["upgrade_until_bitrate_kbps"]) == (None, None)
    url = f"/api/v1/quality-profiles/{default['id']}"

    changed = await client.patch(
        url, json={"upgrade_until_format": "m4a", "upgrade_until_bitrate_kbps": 96}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["upgrade_until_format"] == "m4a"
    assert changed.json()["upgrade_until_bitrate_kbps"] == 96

    # Only a format the profile takes can be good enough.
    foreign = await client.patch(url, json={"upgrade_until_format": "flac"})
    too_low = await client.patch(url, json={"upgrade_until_bitrate_kbps": 1})
    created = await client.post(
        "/api/v1/quality-profiles",
        json={"name": "Nur M4B", "formats": ["m4b"], "upgrade_until_format": "mp3"},
    )
    assert [r.status_code for r in (foreign, too_low, created)] == [422] * 3

    # The format leaves the list: the cutoff falls back to the first format.
    narrowed = await client.patch(url, json={"formats": ["m4b", "mp3"]})
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()["upgrade_until_format"] is None
    assert narrowed.json()["upgrade_until_bitrate_kbps"] == 96

    cleared = await client.patch(url, json={"upgrade_until_bitrate_kbps": None})
    assert cleared.json()["upgrade_until_bitrate_kbps"] is None
