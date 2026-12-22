import io
import zipfile
from datetime import UTC, date, datetime

import pytest
from pypdf import PdfWriter
from requests import Response

from ingest import reports

HTML = """
<a href="/documents/3/Trading_conduct_report_-_6_December_2026.pdf">6 December 2026</a>
<a href="/documents/2/Trading_Conduct_Report_29_November_2026.pdf">29 November 2026</a>
<a href="/documents/2/Trading_Conduct_Report_29_November_2026.pdf">29 November 2026</a>
<a href="/documents/9/Quarterly_Report_Q3_2025.pdf">Quarterly review</a>
<a href="/documents/8/2023_Trading_conduct_reports.zip">2023 reports</a>
"""


def report(name, available_at, content=b"%PDF"):
    return reports.Report(name, f"https://example.test/{name}", available_at, "test", content)


class OneResponse:
    def __init__(self, content, **headers):
        self.response = Response()
        self.response.status_code = 200
        self.response._content = content
        self.response.headers.update(headers)

    def get(self, url, timeout):
        return self.response


def test_only_weekly_pdfs_are_listed_once_and_in_order():
    assert reports.weekly_links(HTML) == [
        "https://www.ea.govt.nz/documents/3/Trading_conduct_report_-_6_December_2026.pdf",
        "https://www.ea.govt.nz/documents/2/Trading_Conduct_Report_29_November_2026.pdf",
    ]


def test_a_changed_page_layout_is_an_error():
    with pytest.raises(ValueError, match="layout"):
        reports.weekly_links("<html></html>")


def test_a_web_page_instead_of_a_pdf_is_an_error():
    session = OneResponse(b"<html>", **{"Last-Modified": "Tue, 15 Dec 2026 21:01:30 GMT"})
    with pytest.raises(ValueError, match="not a PDF"):
        reports.fetch_report(session, "https://example.test/documents/1/a.pdf")


def test_reports_in_a_zip_use_the_pdf_creation_time():
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.add_metadata({"/CreationDate": "D:20240814102504+12'00'"})
    pdf, archive = io.BytesIO(), io.BytesIO()
    writer.write(pdf)
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("2024/Trading conduct 4-10 August.pdf", pdf.getvalue())
        z.writestr("notes.txt", "not a report")

    found = reports.zip_reports(
        OneResponse(archive.getvalue()), "https://example.test/documents/7112/2024.zip"
    )
    assert [r.file_name for r in found] == ["7112_Trading_conduct_4-10_August.pdf"]
    assert found[0].available_at.astimezone(UTC) == datetime(2024, 8, 13, 22, 25, 4, tzinfo=UTC)


def test_a_report_created_on_the_replay_day_is_left_out():
    replayed = date(2024, 8, 14)
    found = [
        report("before", datetime(2024, 8, 6, 22, tzinfo=UTC)),
        # 10:25 am on 14 August in New Zealand, but still 13 August in UTC.
        report("same_day", datetime(2024, 8, 13, 22, 25, tzinfo=UTC)),
        report("after", datetime(2024, 8, 20, 22, tzinfo=UTC)),
    ]
    assert [r.file_name for r in reports.available_before(found, replayed)] == ["before"]


def test_a_report_is_saved_once_and_replaced_when_it_changes(conn):
    first = report("a.pdf", datetime(2026, 7, 8, 2, 44, 55, tzinfo=UTC))
    assert reports.save(conn, [first]) == 1
    assert reports.save(conn, [first]) == 0

    revised = report("a.pdf", datetime(2026, 7, 9, tzinfo=UTC), b"%PDF revised")
    assert reports.save(conn, [revised]) == 1
    rows = conn.query(
        "SELECT REPORT_FILE, AVAILABLE_AT FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE.REPORTS"
    )
    assert rows == [("a.pdf", datetime(2026, 7, 9))]
