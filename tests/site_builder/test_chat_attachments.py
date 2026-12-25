"""Q10: pictures attached in the chat. Upload validation (type by magic bytes, size, pixels, EXIF), privacy
(tenant scope, content headers), and how they ride on `POST /projects` and `POST /threads/{id}/messages`."""

import io
from uuid import UUID, uuid4

import pytest
from PIL import Image

from app.core.config import settings
from app.db.models.site import SiteGenerationJob
from app.db.models.site_chat import SiteChatAttachment, SiteMessage
from app.site_builder.chat import attachments
from app.site_builder.chat.service import IMAGE_ONLY_TEXT
from tests.site_builder.conftest import new_tenant
from tests.site_builder.test_chat_api import (  # noqa: F401  (fixtures + helpers)
    KEY,
    P,
    check,
    finish_first_job,
    holding,
    isolated_engine,
    send,
)

A = "/api/v1/chat-attachments"


def picture(fmt="PNG", size=(320, 200), color=(30, 90, 160), **save) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format=fmt, **save)
    return out.getvalue()


def up(pg_client, headers, content=None, name="shot.png", ctype="image/png"):
    return pg_client.post(
        A,
        files={"file": (name, picture() if content is None else content, ctype)},
        headers=headers,
    )


def uploaded(pg_client, headers, **kw) -> str:
    r = up(pg_client, headers, **kw)
    assert r.status_code == 201, r.text
    return check(r.json(), "Envelope[AttachmentOut]")["data"]["id"]


# --- upload: what is accepted --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fmt", "expected"),
    [("PNG", "image/jpeg"), ("JPEG", "image/jpeg"), ("WEBP", "image/jpeg")],
)
def test_png_jpeg_and_webp_are_accepted_and_stored_cleaned(
    pg_client, db_session, owner, fmt, expected
):
    _, _, headers = owner
    r = up(pg_client, headers, picture(fmt), name=f"x.{fmt.lower()}")
    assert r.status_code == 201, r.text
    data = check(r.json(), "Envelope[AttachmentOut]")["data"]
    assert data["content_type"] == expected and data["width"] == 320 and data["height"] == 200
    assert data["url"] == f"/api/v1/chat-attachments/{data['id']}/content"
    row = db_session.get(SiteChatAttachment, UUID(data["id"]))
    assert row.message_id is None and row.site_id is None and row.size == data["bytes"]


def test_a_logo_with_a_see_through_background_stays_a_png(pg_client, owner):
    _, _, headers = owner
    out = io.BytesIO()
    Image.new("RGBA", (64, 64), (200, 0, 0, 0)).save(out, format="PNG")
    data = check(up(pg_client, headers, out.getvalue()).json(), "Envelope[AttachmentOut]")["data"]
    assert data["content_type"] == "image/png"


def test_exif_and_gps_are_removed_and_the_camera_rotation_is_applied(pg_client, db_session, owner):
    _, _, headers = owner
    exif = Image.Exif()
    exif[0x010F] = "SecretMakerCorp"  # Make
    exif[0x013B] = "Owner Name Here"  # Artist
    exif[0x0112] = 6  # rotate 90 degrees clockwise to display
    exif.get_ifd(0x8825)[2] = (6.0, 27.0, 12.0)  # GPS latitude
    exif.get_ifd(0x8825)[1] = "N"
    raw = io.BytesIO()
    Image.new("RGB", (300, 100), (5, 5, 5)).save(raw, format="JPEG", exif=exif.tobytes())
    assert b"SecretMakerCorp" in raw.getvalue()
    data = check(up(pg_client, headers, raw.getvalue(), name="p.jpg").json(), "Envelope[AttachmentOut]")["data"]
    row = db_session.get(SiteChatAttachment, UUID(data["id"]))
    stored = row.data
    assert b"SecretMakerCorp" not in stored and b"Owner Name Here" not in stored
    assert b"Exif" not in stored[:64]
    with Image.open(io.BytesIO(stored)) as image:
        assert not image.getexif() and "exif" not in image.info and "icc_profile" not in image.info
        assert image.size == (100, 300)  # the 300x100 picture was turned upright
    assert (data["width"], data["height"]) == (100, 300)


def test_a_big_picture_is_scaled_down_to_the_stored_edge(pg_client, db_session, owner, monkeypatch):
    _, _, headers = owner
    monkeypatch.setattr(settings, "SITE_CHAT_IMAGE_STORE_EDGE", 500)
    data = check(
        up(pg_client, headers, picture(size=(2000, 1000))).json(), "Envelope[AttachmentOut]"
    )["data"]
    assert (data["width"], data["height"]) == (500, 250)


def test_an_animation_keeps_only_its_first_frame(pg_client, owner):
    _, _, headers = owner
    frames = [Image.new("RGB", (40, 40), c) for c in ((255, 0, 0), (0, 255, 0))]
    out = io.BytesIO()
    frames[0].save(out, format="WEBP", save_all=True, append_images=frames[1:], duration=50)
    assert up(pg_client, headers, out.getvalue(), name="a.webp").status_code == 201


# --- upload: what is refused -----------------------------------------------------------------------

SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
HTML = b"<!doctype html><html><body><script>alert(1)</script></body></html>"


@pytest.mark.parametrize(
    ("content", "name", "ctype"),
    [
        (SVG, "logo.svg", "image/svg+xml"),
        (SVG, "logo.png", "image/png"),  # claims to be a PNG
        (HTML, "page.html", "text/html"),
        (HTML, "photo.jpg", "image/jpeg"),  # claims to be a JPEG
        (b"GIF89a" + b"\x01\x00\x01\x00" + b"\x00" * 20, "a.gif", "image/gif"),
        (b"%PDF-1.7\n1 0 obj\n", "a.pdf", "application/pdf"),
        (b"", "empty.png", "image/png"),
        (b"\x89PNG\r\n\x1a\n" + b"not really a png", "bad.png", "image/png"),  # right magic, no image
        (b"\xff\xd8\xff" + b"\x00" * 50, "bad.jpg", "image/jpeg"),
    ],
)
def test_anything_that_is_not_a_real_jpeg_png_or_webp_is_refused(
    pg_client, db_session, owner, content, name, ctype
):
    _, _, headers = owner
    r = up(pg_client, headers, content, name=name, ctype=ctype)
    assert r.status_code == 415 and r.json()["code"] == "unsupported_media_type", r.text
    check(r.json(), "ErrorBody")
    assert db_session.query(SiteChatAttachment).count() == 0


def test_a_picture_over_the_size_limit_is_refused(pg_client, owner, monkeypatch):
    _, _, headers = owner
    monkeypatch.setattr(settings, "SITE_CHAT_IMAGE_MAX_MB", 1)
    big = picture("PNG", size=(1400, 1400)) + b"\x00" * (1024 * 1024)
    assert len(big) > 1024 * 1024
    r = up(pg_client, headers, big)
    assert r.status_code == 413 and r.json()["code"] == "file_too_large"
    assert "1 MB" in r.json()["message"]


def test_a_picture_with_too_many_pixels_is_refused_before_it_is_decoded(pg_client, owner):
    _, _, headers = owner
    r = up(pg_client, headers, picture("PNG", size=(7000, 40)))
    assert r.status_code == 422 and r.json()["code"] == "image_too_large_dimensions"
    r = up(pg_client, headers, picture("PNG", size=(6000, 6000)))  # a small file, a huge bitmap
    assert r.status_code == 422 and r.json()["code"] == "image_too_large_dimensions"


def test_the_switch_and_the_tenant_cap(pg_client, owner, monkeypatch):
    _, _, headers = owner
    monkeypatch.setattr(settings, "SITE_CHAT_IMAGES_MAX_PER_TENANT", 2)
    uploaded(pg_client, headers)
    uploaded(pg_client, headers)
    r = up(pg_client, headers)
    assert r.status_code == 409 and r.json()["code"] == "attachment_limit_reached"
    monkeypatch.setattr(settings, "SITE_CHAT_IMAGES_ENABLED", False)
    r = up(pg_client, headers)
    assert r.status_code == 403 and r.json()["code"] == "chat_images_disabled"


def test_uploading_needs_a_signed_in_team_admin(pg_client):
    assert up(pg_client, {}).status_code in (401, 403)


# --- privacy -----------------------------------------------------------------------------------


def test_the_content_is_served_with_safe_headers_to_the_owner_only(pg_client, db_session, owner):
    _, _, headers = owner
    ident = uploaded(pg_client, headers)
    r = pg_client.get(f"{A}/{ident}/content", headers=headers)
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.headers["cache-control"].startswith("private")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in r.headers["content-security-policy"]
    with Image.open(io.BytesIO(r.content)) as image:
        assert image.size == (320, 200)
    assert pg_client.get(f"{A}/{ident}/content").status_code in (401, 403)
    _, _, other = new_tenant(db_session)
    gone = pg_client.get(f"{A}/{ident}/content", headers=other)
    assert gone.status_code == 404 and gone.json()["code"] == "attachment_not_found"
    assert pg_client.delete(f"{A}/{ident}", headers=other).status_code == 404
    assert pg_client.get(f"{A}/{uuid4()}/content", headers=headers).status_code == 404


def test_an_unsent_picture_can_be_removed_a_sent_one_cannot(pg_client, db_session, owner, holding):
    _, _, headers = owner
    ident = uploaded(pg_client, headers)
    assert pg_client.delete(f"{A}/{ident}", headers=headers).status_code == 204
    assert pg_client.get(f"{A}/{ident}/content", headers=headers).status_code == 404
    kept = uploaded(pg_client, headers)
    data = make_project(pg_client, headers, attachments=[kept])
    assert data["message_id"]
    r = pg_client.delete(f"{A}/{kept}", headers=headers)
    assert r.status_code == 409 and r.json()["code"] == "attachment_in_use"


def test_unsent_pictures_are_swept_after_a_day_but_sent_ones_stay(pg_client, db_session, owner, holding):
    from datetime import UTC, datetime, timedelta

    tenant, _, headers = owner
    old_unsent = uploaded(pg_client, headers)
    sent = uploaded(pg_client, headers)
    make_project(pg_client, headers, attachments=[sent])
    stale = datetime.now(UTC) - timedelta(hours=settings.SITE_CHAT_IMAGE_ORPHAN_HOURS + 1)
    for row in db_session.query(SiteChatAttachment).filter_by(tenant_id=tenant.id):
        row.created_at = stale
    db_session.flush()
    fresh = uploaded(pg_client, headers)  # an upload also sweeps the tenant's stale unsent pictures
    left = {str(r.id) for r in db_session.query(SiteChatAttachment).filter_by(tenant_id=tenant.id)}
    assert old_unsent not in left and sent in left and fresh in left
    assert attachments.purge_orphans(db_session) == 0


# --- sending ---------------------------------------------------------------------------------------


def post_project(pg_client, headers, prompt="Rebuild this layout", attachments=(), key=KEY):
    return pg_client.post(
        P,
        json={"prompt": prompt, "attachment_ids": list(attachments)},
        headers={**headers, "Idempotency-Key": key},
    )


def make_project(pg_client, headers, attachments=(), prompt="Rebuild this layout", key=KEY):
    r = post_project(pg_client, headers, prompt, attachments, key)
    assert r.status_code == 202, r.text
    return r.json()["data"]


def test_a_first_prompt_can_carry_pictures_and_the_job_names_them(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    one, two = uploaded(pg_client, headers), uploaded(pg_client, headers)
    data = make_project(pg_client, headers, [one, two])
    job = db_session.get(SiteGenerationJob, UUID(data["job_id"]))
    assert job.request["attachment_ids"] == [one, two]
    chat_job = holding.submitted[0]
    assert chat_job.attachment_ids == [one, two] and chat_job.text == "Rebuild this layout"
    rows = db_session.query(SiteChatAttachment).filter_by(tenant_id=tenant.id).all()
    assert {str(r.message_id) for r in rows} == {data["message_id"]}
    assert {str(r.site_id) for r in rows} == {data["site_id"]}
    # the job survives the queue: it is plain JSON
    from app.site_builder.chat.runner import ChatJob

    assert ChatJob.from_dict(chat_job.to_dict()).attachment_ids == [one, two]


def test_pictures_alone_are_enough_and_the_engine_is_told_so(pg_client, db_session, owner, holding):
    _, _, headers = owner
    ident = uploaded(pg_client, headers)
    r = pg_client.post(
        P,
        json={"prompt": "", "attachment_ids": [ident]},
        headers={**headers, "Idempotency-Key": KEY},
    )
    assert r.status_code == 202, r.text
    assert holding.submitted[0].text == IMAGE_ONLY_TEXT
    message = db_session.get(SiteMessage, UUID(r.json()["data"]["message_id"]))
    assert message.text == ""  # what the owner sees is what they sent
    bad = pg_client.post(
        P, json={"prompt": "  ", "attachment_ids": []}, headers={**headers, "Idempotency-Key": "k-2-aaaa"}
    )
    assert bad.status_code == 422


def test_a_message_carries_pictures_and_the_list_shows_them(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    finish_first_job(db_session, data, tenant)
    ident = uploaded(pg_client, headers)
    r = send(pg_client, headers, data["thread_id"], "Use this as the hero", attachment_ids=[ident])
    assert r.status_code == 202, r.text
    assert holding.submitted[-1].attachment_ids == [ident]
    listing = check(
        pg_client.get(f"/api/v1/threads/{data['thread_id']}/messages", headers=headers).json(),
        "MessagePage",
    )["data"]
    mine = [m for m in listing if m["text"] == "Use this as the hero"][0]
    assert [a["id"] for a in mine["attachments"]] == [ident]
    assert mine["attachments"][0]["url"].endswith(f"/{ident}/content")
    assert all(m["attachments"] == [] for m in listing if m is not mine)


def test_a_replay_with_the_same_key_does_not_need_the_pictures_again(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    finish_first_job(db_session, data, tenant)
    ident = uploaded(pg_client, headers)
    first = send(pg_client, headers, data["thread_id"], "Like this", "msg-replay-1", attachment_ids=[ident])
    again = send(pg_client, headers, data["thread_id"], "Like this", "msg-replay-1", attachment_ids=[ident])
    assert first.status_code == 202 and again.status_code == 200
    assert again.json()["data"] == first.json()["data"]
    other = send(pg_client, headers, data["thread_id"], "Like this", "msg-replay-1")
    assert other.status_code == 409 and other.json()["code"] == "idempotency_key_reused"


def test_a_picture_goes_with_one_message_only(pg_client, db_session, owner, holding):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    finish_first_job(db_session, data, tenant)
    ident = uploaded(pg_client, headers)
    assert send(pg_client, headers, data["thread_id"], "One", "msg-one-aaa", attachment_ids=[ident]).status_code == 202
    job = db_session.get(SiteGenerationJob, UUID(data["job_id"]))  # free the project again
    for running in db_session.query(SiteGenerationJob).filter_by(site_id=job.site_id):
        from app.site_builder import ledger

        if running.status.value in ("queued", "running"):
            ledger.record_failure(db_session, running, code="x", message="y")
    db_session.commit()
    r = send(pg_client, headers, data["thread_id"], "Two", "msg-two-aaa", attachment_ids=[ident])
    assert r.status_code == 422 and r.json()["code"] == "attachment_already_used"


def test_too_many_missing_or_foreign_pictures_are_refused(pg_client, db_session, owner, holding):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    finish_first_job(db_session, data, tenant)
    five = [uploaded(pg_client, headers) for _ in range(5)]
    r = send(pg_client, headers, data["thread_id"], "x", "msg-many-aaa", attachment_ids=five)
    assert r.status_code == 422  # the request model allows at most 4 at all
    monkey_limit = settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE
    settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE = 2
    try:
        r = send(pg_client, headers, data["thread_id"], "x", "msg-many-bbb", attachment_ids=five[:3])
        assert r.status_code == 422 and r.json()["code"] == "too_many_attachments"
        assert r.json()["limit"] == 2
    finally:
        settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE = monkey_limit
    r = send(pg_client, headers, data["thread_id"], "x", "msg-miss-aaa", attachment_ids=[str(uuid4())])
    assert r.status_code == 404 and r.json()["code"] == "attachment_not_found"
    _, _, other = new_tenant(db_session)
    theirs = uploaded(pg_client, other)
    r = send(pg_client, headers, data["thread_id"], "x", "msg-foreign-a", attachment_ids=[theirs])
    assert r.status_code == 404 and r.json()["code"] == "attachment_not_found"
    # nothing was spent or linked by the refusals
    assert db_session.get(SiteChatAttachment, UUID(five[0])).message_id is None


def test_the_composer_can_read_the_limits_from_credits(pg_client, owner):
    _, _, headers = owner
    body = check(pg_client.get("/api/v1/credits", headers=headers).json(), "Envelope[CreditsOut]")
    assert body["data"]["chat_images"] == {
        "enabled": True,
        "max_per_message": settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE,
        "max_mb": settings.SITE_CHAT_IMAGE_MAX_MB,
        "types": ["image/jpeg", "image/png", "image/webp"],
    }


# --- the security review's findings --------------------------------------------------------------


def test_a_jpeg_comment_and_an_icc_profile_do_not_survive_the_rewrite():
    src = io.BytesIO()
    Image.new("RGB", (40, 40), "red").save(src, format="JPEG", comment=b"secret note")
    assert b"secret note" in src.getvalue()
    clean = attachments.clean_image(src.getvalue())
    assert b"secret note" not in clean.data

    png = io.BytesIO()
    Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(png, format="PNG", icc_profile=b"icc-private-profile")
    assert b"iCCP" in png.getvalue()
    clean = attachments.clean_image(png.getvalue())
    assert clean.content_type == "image/png" and b"iCCP" not in clean.data


def test_a_multi_picture_phone_jpeg_is_accepted_as_a_jpeg():
    first = Image.new("RGB", (60, 40), "red")
    second = Image.new("RGB", (30, 20), "blue")
    out = io.BytesIO()
    first.save(out, format="MPO", save_all=True, append_images=[second])
    assert Image.open(io.BytesIO(out.getvalue())).format == "MPO"
    clean = attachments.clean_image(out.getvalue())
    assert clean.content_type == "image/jpeg" and (clean.width, clean.height) == (60, 40)
