"""System page API: health, jobs, schedules, logs, and the metrics for Prometheus."""

import logging
from datetime import timedelta

import httpx
from fastapi import FastAPI

from audioarr.db.models import JobStatus
from audioarr.jobs.maintenance import PURGE_KIND
from audioarr.logging import register_secret


async def test_health(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/system/health")

    assert response.status_code == 200
    body = response.json()
    checks = {check["name"]: check for check in body["checks"]}
    assert checks["database"]["status"] == "ok"
    assert checks["prowlarr"] == {
        "name": "prowlarr",
        "status": "skipped",
        "message": "Nicht eingerichtet",
        "link": "/settings/connections#prowlarr-title",
        "version": None,
        "checked_at": None,
    }
    # The default library folder /data/books does not exist in the tests.
    assert checks["disk_library"]["status"] == "error"
    assert body["status"] == "error"

    again = await client.get("/api/v1/system/health")
    assert again.json()["checked_at"] == body["checked_at"]
    fresh = await client.get("/api/v1/system/health", params={"refresh": "true"})
    assert fresh.json()["checked_at"] != body["checked_at"]


async def test_jobs_list_cancel_and_retry(app: FastAPI, client: httpx.AsyncClient) -> None:
    job = await app.state.jobs.enqueue(PURGE_KIND, delay=timedelta(hours=1))

    listed = await client.get(
        "/api/v1/system/jobs", params={"status": "queued", "kind": PURGE_KIND}
    )
    assert [item["id"] for item in listed.json()] == [job.id]
    assert listed.json()[0]["kind"] == PURGE_KIND

    assert (await client.post(f"/api/v1/system/jobs/{job.id}/retry")).status_code == 409
    assert (await client.post(f"/api/v1/system/jobs/{job.id}/cancel")).status_code == 204
    assert (await client.post(f"/api/v1/system/jobs/{job.id}/cancel")).status_code == 409

    cancelled = await client.get(
        "/api/v1/system/jobs", params={"status": ["cancelled"], "kind": PURGE_KIND}
    )
    assert [item["id"] for item in cancelled.json()] == [job.id]

    retried = await client.post(f"/api/v1/system/jobs/{job.id}/retry")
    assert retried.status_code == 200
    assert retried.json()["status"] in (JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.SUCCEEDED)

    assert (await client.post("/api/v1/system/jobs/999/retry")).status_code == 404
    assert (await client.post("/api/v1/system/jobs/999/cancel")).status_code == 404


async def test_schedules(client: httpx.AsyncClient) -> None:
    listed = (await client.get("/api/v1/system/schedules")).json()
    names = [item["name"] for item in listed]
    assert PURGE_KIND in names
    purge = next(item for item in listed if item["name"] == PURGE_KIND)
    assert purge["interval_seconds"] == 86400
    assert purge["enabled"] is True

    changed = await client.patch(f"/api/v1/system/schedules/{PURGE_KIND}", json={"enabled": False})
    assert changed.status_code == 200
    assert changed.json()["enabled"] is False

    run = await client.post(f"/api/v1/system/schedules/{PURGE_KIND}/run")
    assert run.status_code == 202
    assert run.json()["schedule_name"] == PURGE_KIND

    assert (await client.post("/api/v1/system/schedules/nope/run")).status_code == 404
    unknown = await client.patch("/api/v1/system/schedules/nope", json={"enabled": True})
    assert unknown.status_code == 404


async def test_logs_are_masked_and_filtered(client: httpx.AsyncClient) -> None:
    register_secret("very-secret-token")
    logging.getLogger("audioarr.test").warning("Token very-secret-token rejected")
    logging.getLogger("audioarr.test").info("Just so")

    warnings = (await client.get("/api/v1/system/logs", params={"level": "WARNING"})).json()
    assert warnings[-1]["message"] == "Token *** rejected"
    assert all(line["level"] in ("WARNING", "ERROR", "CRITICAL") for line in warnings)

    everything = (await client.get("/api/v1/system/logs")).json()
    assert everything[-1]["message"] == "Just so"
    newer = await client.get("/api/v1/system/logs", params={"after": everything[-1]["id"]})
    assert newer.json() == []
    assert not any(line["logger"] == "uvicorn.access" for line in everything)


async def test_metrics_need_the_api_key(
    app: FastAPI, client: httpx.AsyncClient, anonymous_client: httpx.AsyncClient
) -> None:
    key = client.headers["X-Api-Key"]

    refused = await anonymous_client.get("/metrics")
    assert refused.status_code == 401
    assert refused.headers["www-authenticate"] == "Bearer"
    wrong = await anonymous_client.get("/metrics", headers={"Authorization": "Bearer nope"})
    assert wrong.status_code == 401

    response = await anonymous_client.get("/metrics", headers={"Authorization": f"Bearer {key}"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    text = response.text
    assert "# TYPE audioarr_wishes gauge" in text
    assert 'audioarr_wishes{status="pending"} 0' in text
    assert 'audioarr_check_status{check="database"} 0' in text
    assert 'audioarr_check_status{check="disk_library"} 2' in text
    assert 'check="prowlarr"' not in text  # not set up
    assert "audioarr_info{version=" in text

    with_header = await client.get("/metrics")
    assert with_header.status_code == 200
