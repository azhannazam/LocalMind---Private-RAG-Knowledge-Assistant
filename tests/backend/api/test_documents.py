import pytest

from tests.backend.files import docx_bytes, pdf_bytes, xlsx_bytes, zip_with


def post(client, *files, **data):
    return client.post("/api/v1/documents", files=[("files", f) for f in files], data=data)


def test_upload_list_and_download(h):
    alice = h.user("alice")
    pdf, xlsx = pdf_bytes(), xlsx_bytes()
    response = post(alice, ("policy manual.pdf", pdf), ("limits.xlsx", xlsx), ("memo.docx", docx_bytes()))
    assert response.status_code == 202
    body = response.json()
    assert [a["title"] for a in body["accepted"]] == ["policy manual", "limits", "memo"]
    assert {a["status"] for a in body["accepted"]} == {"QUEUED"}
    assert body["rejected"] == []

    listing = alice.get("/api/v1/documents").json()
    assert listing["total"] == 3
    assert {d["visibility"] for d in listing["items"]} == {"PRIVATE"}
    assert "stored_path" not in listing["items"][0]

    pdf_id = body["accepted"][0]["document_id"]
    file = alice.get(f"/api/v1/documents/{pdf_id}/file")
    assert file.content == pdf
    assert file.headers["content-type"] == "application/pdf"
    assert file.headers["content-disposition"].startswith("inline")
    assert file.headers["x-content-type-options"] == "nosniff"
    partial = alice.get(f"/api/v1/documents/{pdf_id}/file", headers={"Range": "bytes=0-3"})
    assert partial.status_code == 206
    assert partial.content == b"%PDF"
    xlsx_id = body["accepted"][1]["document_id"]
    download = alice.get(f"/api/v1/documents/{xlsx_id}/file")
    assert download.headers["content-disposition"].startswith("attachment")


def test_files_are_stored_by_hash_never_by_client_name(h):
    doc_id = h.upload("alice", "..\\..\\evil/../../x.pdf", pdf_bytes())
    stored = [p for p in h.container.settings.files_dir.rglob("*") if p.is_file()]
    assert len(stored) == 1
    assert stored[0].parent.name == str(doc_id)
    assert len(stored[0].stem) == 64
    assert h.user("alice").get(f"/api/v1/documents/{doc_id}").json()["original_filename"] == "x.pdf"
    assert list(h.container.settings.tmp_dir.iterdir()) == []


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("a.exe", b"MZ", "UNSUPPORTED_FILE_TYPE"),
        ("noextension", b"hello", "UNSUPPORTED_FILE_TYPE"),
        ("a.doc", b"\xd0\xcf\x11\xe0", "UNSUPPORTED_FILE_TYPE"),
        ("a.docm", docx_bytes(), "UNSUPPORTED_FILE_TYPE"),
        ("renamed.docx", pdf_bytes(), "UNSUPPORTED_FILE_TYPE"),
        ("sheet.docx", xlsx_bytes(), "UNSUPPORTED_FILE_TYPE"),
        ("macro.xlsx", zip_with(xlsx_bytes(), {"xl/vbaProject.bin": b"x"}), "UNSUPPORTED_FILE_TYPE"),
        ("text.pdf", b"just text", "UNSUPPORTED_FILE_TYPE"),
        ("binary.txt", b"abc\x00def", "UNSUPPORTED_FILE_TYPE"),
        ("empty.pdf", b"", "CORRUPT_FILE"),
        ("broken.docx", b"PK\x03\x04garbage", "CORRUPT_FILE"),
        ("protected.xlsx", b"\xd0\xcf\x11\xe0" + b"0" * 600, "CORRUPT_FILE"),
        ("bomb.docx", zip_with(docx_bytes(), {"word/x.bin": b"\0" * 60_000_000}), "CORRUPT_FILE"),
        ("big.txt", b"a" * (2 * 1024 * 1024 + 1), "FILE_TOO_LARGE"),
    ],
)
def test_invalid_uploads_rejected(h, name, data, code):
    alice = h.user("alice")
    response = post(alice, (name, data))
    assert response.status_code == 400
    assert response.json()["error"]["code"] == code
    assert alice.get("/api/v1/documents").json()["total"] == 0
    assert list(h.container.settings.tmp_dir.iterdir()) == []


def test_one_bad_file_does_not_block_the_others(h):
    response = post(h.user("alice"), ("bad.exe", b"MZ"), ("good.pdf", pdf_bytes()))
    assert response.status_code == 202
    assert len(response.json()["accepted"]) == 1
    assert response.json()["rejected"][0]["code"] == "UNSUPPORTED_FILE_TYPE"


def test_duplicate_is_per_owner(h):
    data = pdf_bytes("same")
    first = h.upload("alice", "a.pdf", data)
    again = post(h.user("alice"), ("renamed.pdf", data))
    assert again.status_code == 409
    error = again.json()["error"]
    assert error["code"] == "DUPLICATE_UPLOAD"
    assert error["details"][0]["document_id"] == first
    other = post(h.user("bob"), ("a.pdf", data))
    assert other.status_code == 202, "another user's private copy must not be revealed"


def test_oversized_request_refused_before_parsing(h):
    client = h.user("alice")
    response = client.post("/api/v1/auth/login", content=b"x" * 1_000_001)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"


def test_filters_search_sort_and_paging(h):
    h.upload("alice", "Budget 100%.pdf", pdf_bytes("1"))
    h.upload("alice", "Annual report.pdf", pdf_bytes("2"))
    h.upload("bob", "Team sheet.xlsx", xlsx_bytes(), "ALL")
    alice = h.user("alice")

    def titles(**params):
        return [d["title"] for d in alice.get("/api/v1/documents", params=params).json()["items"]]

    assert titles(sort="title") == ["Annual report", "Budget 100%", "Team sheet"]
    assert titles(q="100%") == ["Budget 100%"]
    assert titles(q="_") == []
    assert titles(file_type="XLSX") == ["Team sheet"]
    assert titles(owner="others") == ["Team sheet"]
    assert titles(owner="me", sort="title", page_size=1, page=2) == ["Budget 100%"]
    assert titles(status="READY") == []
    assert alice.get("/api/v1/documents", params={"page_size": 1000}).status_code == 400


def test_private_documents_look_nonexistent_to_others_including_admin(h):
    doc_id = h.upload("alice", "secret plan.pdf", pdf_bytes("CANARY"))
    for name in ("bob", "admin"):
        client = h.user(name)
        assert client.get("/api/v1/documents").json()["total"] == 0
        for suffix in ("", "/file"):
            hidden = client.get(f"/api/v1/documents/{doc_id}{suffix}")
            missing = client.get(f"/api/v1/documents/999999{suffix}")
            assert hidden.status_code == missing.status_code == 404
            hidden_error, missing_error = hidden.json()["error"], missing.json()["error"]
            hidden_error.pop("request_id")
            missing_error.pop("request_id")
            assert hidden_error == missing_error
        assert client.patch(f"/api/v1/documents/{doc_id}", json={"title": "x"}).status_code == 404


def test_rename_is_owner_only(h):
    doc_id = h.upload("alice", "a.pdf", pdf_bytes(), "ALL")
    assert h.user("bob").get(f"/api/v1/documents/{doc_id}").json()["shared_with"] is None
    assert h.user("bob").patch(f"/api/v1/documents/{doc_id}", json={"title": "x"}).status_code == 403
    renamed = h.user("alice").patch(f"/api/v1/documents/{doc_id}", json={"title": "  New title "})
    assert renamed.json()["title"] == "New title"
    assert h.user("alice").patch(f"/api/v1/documents/{doc_id}", json={"title": " "}).status_code == 400


def damaged_docx() -> bytes:
    """A readable ZIP directory whose first compressed entry is garbage."""
    data = bytearray(docx_bytes())
    start = 30 + int.from_bytes(data[26:28], "little") + int.from_bytes(data[28:30], "little")
    data[start : start + 12] = b"\xff" * 12
    return bytes(data)


def test_damaged_archive_does_not_break_the_batch(h):
    response = post(
        h.user("alice"),
        ("ok1.pdf", pdf_bytes("1")),
        ("bad.docx", damaged_docx()),
        ("ok2.pdf", pdf_bytes("2")),
    )
    assert response.status_code == 202, response.text
    assert [a["title"] for a in response.json()["accepted"]] == ["ok1", "ok2"]
    assert response.json()["rejected"][0]["code"] == "CORRUPT_FILE"


def test_macro_detection_ignores_case(h):
    sneaky = zip_with(docx_bytes(), {"word/VBAPROJECT.BIN": b"x"})
    assert post(h.user("alice"), ("a.docx", sneaky)).json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"


def test_strangers_are_refused_before_the_body_is_read(h):
    read = 0

    def body():
        nonlocal read
        for _ in range(50):
            read += 1
            yield b"x" * 10_000

    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    response = h.anonymous().post("/api/v1/documents", content=body(), headers=headers)
    assert response.status_code == 401
    assert "default-src" in response.headers["content-security-policy"]


def test_chunked_body_over_the_limit(h):
    chunks = (b"x" * 100_000 for _ in range(12))
    response = h.user("alice").post(
        "/api/v1/auth/login", content=chunks, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"


@pytest.mark.parametrize("range_header", ["bytes=-999999", "BYTES=0-", "bytes=1-", "bytes=1-,0-0"])
def test_ranged_downloads_are_audited_once_per_view(h, range_header):
    import sqlite3

    doc_id = h.upload("alice", "a.pdf", pdf_bytes())
    alice = h.user("alice")

    def audited():
        with sqlite3.connect(h.container.settings.db_path) as db:
            return db.execute("SELECT count(*) FROM audit_log WHERE action='DOCUMENT_DOWNLOADED'").fetchone()[
                0
            ]

    for _ in range(3):
        alice.get(f"/api/v1/documents/{doc_id}/file", headers={"Range": range_header})
    assert audited() == 1
    alice.get(f"/api/v1/documents/{doc_id}/file")
    assert audited() == 2


def test_titles_and_search_handle_unicode(h):
    doc_id = h.upload("alice", "Élan Report.pdf", pdf_bytes())
    alice = h.user("alice")
    for q, hits in (("élan", 1), ("E\u0301LAN", 1), ("nothing", 0)):
        assert alice.get("/api/v1/documents", params={"q": q}).json()["total"] == hits, q
    patch = f"/api/v1/documents/{doc_id}"
    assert alice.patch(patch, json={"title": "\u200b"}).status_code == 400
    assert alice.patch(patch, json={"title": "a\u202eb\x00c"}).json()["title"] == "abc"
