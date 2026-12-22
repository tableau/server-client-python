from contextlib import ExitStack
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
import requests_mock

import tableauserverclient as TSC
from tableauserverclient.config import BYTES_PER_MB
from tableauserverclient.datetime_helpers import format_datetime

TEST_ASSET_DIR = Path(__file__).parent / "assets"

GET_XML = TEST_ASSET_DIR / "custom_view_get.xml"
GET_XML_ID = TEST_ASSET_DIR / "custom_view_get_id.xml"
POPULATE_PREVIEW_IMAGE = TEST_ASSET_DIR / "Sample View Image.png"
CUSTOM_VIEW_UPDATE_XML = TEST_ASSET_DIR / "custom_view_update.xml"
CUSTOM_VIEW_POPULATE_PDF = TEST_ASSET_DIR / "populate_pdf.pdf"
CUSTOM_VIEW_POPULATE_CSV = TEST_ASSET_DIR / "populate_csv.csv"
CUSTOM_VIEW_DOWNLOAD = TEST_ASSET_DIR / "custom_view_download.json"
DEFAULT_USERS_XML = TEST_ASSET_DIR / "custom_view_default_users.xml"
SET_AS_DEFAULT_FOR_USERS_XML = TEST_ASSET_DIR / "custom_view_set_as_default_for_users.xml"
SET_AS_DEFAULT_FOR_USERS_PARTIAL_XML = TEST_ASSET_DIR / "custom_view_set_as_default_for_users_partial.xml"
FILE_UPLOAD_INIT = TEST_ASSET_DIR / "fileupload_initialize.xml"
FILE_UPLOAD_APPEND = TEST_ASSET_DIR / "fileupload_append.xml"


@pytest.fixture(scope="function")
def server() -> TSC.Server:
    server = TSC.Server("http://test", False)
    server.version = "3.21"  # custom views only introduced in 3.19

    # Fake sign in
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"

    return server


def test_get(server: TSC.Server) -> None:
    response_xml = GET_XML.read_text()
    print(response_xml)
    with requests_mock.mock() as m:
        m.get(server.custom_views.baseurl, text=response_xml)
        all_views, pagination_item = server.custom_views.get()

    assert 2 == pagination_item.total_available
    assert "d79634e1-6063-4ec9-95ff-50acbf609ff5" == all_views[0].id
    assert "ENDANGERED SAFARI" == all_views[0].name
    assert "SafariSample/sheets/ENDANGEREDSAFARI" == all_views[0].content_url
    assert "3cc6cd06-89ce-4fdc-b935-5294135d6d42" == all_views[0].workbook.id
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == all_views[0].owner.id
    assert all_views[0].created_at is None
    assert all_views[0].updated_at is None
    assert not all_views[0].shared

    assert "fd252f73-593c-4c4e-8584-c032b8022adc" == all_views[1].id
    assert "Overview" == all_views[1].name
    assert "6d13b0ca-043d-4d42-8c9d-3f3313ea3a00" == all_views[1].workbook.id
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == all_views[1].owner.id
    assert "2002-05-30T09:00:00Z" == format_datetime(all_views[1].created_at)
    assert "2002-06-05T08:00:59Z" == format_datetime(all_views[1].updated_at)
    assert all_views[1].shared


def test_get_by_id(server: TSC.Server) -> None:
    response_xml = GET_XML_ID.read_text()
    with requests_mock.mock() as m:
        m.get(server.custom_views.baseurl + "/d79634e1-6063-4ec9-95ff-50acbf609ff5", text=response_xml)
        view: TSC.CustomViewItem = server.custom_views.get_by_id("d79634e1-6063-4ec9-95ff-50acbf609ff5")

    assert "d79634e1-6063-4ec9-95ff-50acbf609ff5" == view.id
    assert "ENDANGERED SAFARI" == view.name
    assert "SafariSample/sheets/ENDANGEREDSAFARI" == view.content_url
    if view.workbook:
        assert "3cc6cd06-89ce-4fdc-b935-5294135d6d42" == view.workbook.id
    if view.owner:
        assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == view.owner.id
    if view.view:
        assert "5241e88d-d384-4fd7-9c2f-648b5247efc5" == view.view.id
    assert "2002-05-30T09:00:00Z" == format_datetime(view.created_at)
    assert "2002-06-05T08:00:59Z" == format_datetime(view.updated_at)


def test_get_by_id_missing_id(server: TSC.Server) -> None:
    with pytest.raises(TSC.MissingRequiredFieldError):
        server.custom_views.get_by_id(None)


def test_get_before_signin(server: TSC.Server) -> None:
    server._auth_token = None
    with pytest.raises(TSC.NotSignedInError):
        server.custom_views.get()


def test_populate_image(server: TSC.Server) -> None:
    response = POPULATE_PREVIEW_IMAGE.read_bytes()
    with requests_mock.mock() as m:
        m.get(server.custom_views.baseurl + "/d79634e1-6063-4ec9-95ff-50acbf609ff5/image", content=response)
        single_view = TSC.CustomViewItem()
        single_view._id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
        server.custom_views.populate_image(single_view)
        assert response == single_view.image


def test_populate_image_with_options(server: TSC.Server) -> None:
    response = POPULATE_PREVIEW_IMAGE.read_bytes()
    with requests_mock.mock() as m:
        m.get(
            server.custom_views.baseurl + "/d79634e1-6063-4ec9-95ff-50acbf609ff5/image?resolution=high&maxAge=10",
            content=response,
        )
        single_view = TSC.CustomViewItem()
        single_view._id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
        req_option = TSC.ImageRequestOptions(imageresolution=TSC.ImageRequestOptions.Resolution.High, maxage=10)
        server.custom_views.populate_image(single_view, req_option)
        assert response == single_view.image


def test_populate_image_svg_format(server: TSC.Server) -> None:
    server.version = "3.29"
    response = b"<svg>test</svg>"
    with requests_mock.mock() as m:
        m.get(
            server.custom_views.baseurl + "/d79634e1-6063-4ec9-95ff-50acbf609ff5/image?format=SVG",
            content=response,
        )
        single_view = TSC.CustomViewItem()
        single_view._id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
        req_option = TSC.ImageRequestOptions(format=TSC.ImageRequestOptions.Format.SVG)
        server.custom_views.populate_image(single_view, req_option)
        assert response == single_view.image


def test_populate_image_png_format(server: TSC.Server) -> None:
    server.version = "3.29"
    response = POPULATE_PREVIEW_IMAGE.read_bytes()
    with requests_mock.mock() as m:
        m.get(
            server.custom_views.baseurl + "/d79634e1-6063-4ec9-95ff-50acbf609ff5/image?format=PNG",
            content=response,
        )
        single_view = TSC.CustomViewItem()
        single_view._id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
        req_option = TSC.ImageRequestOptions(format=TSC.ImageRequestOptions.Format.PNG)
        server.custom_views.populate_image(single_view, req_option)
        assert response == single_view.image


def test_populate_image_format_unsupported_version(server: TSC.Server) -> None:
    from tableauserverclient.server.endpoint.exceptions import UnsupportedAttributeError

    server.version = "3.28"
    response = POPULATE_PREVIEW_IMAGE.read_bytes()
    with requests_mock.mock() as m:
        m.get(
            server.custom_views.baseurl + "/d79634e1-6063-4ec9-95ff-50acbf609ff5/image?format=SVG",
            content=response,
        )
        single_view = TSC.CustomViewItem()
        single_view._id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
        req_option = TSC.ImageRequestOptions(format=TSC.ImageRequestOptions.Format.SVG)

        with pytest.raises(UnsupportedAttributeError):
            server.custom_views.populate_image(single_view, req_option)


def test_populate_image_missing_id(server: TSC.Server) -> None:
    single_view = TSC.CustomViewItem()
    single_view._id = None
    with pytest.raises(TSC.MissingRequiredFieldError):
        server.custom_views.populate_image(single_view)


def test_delete(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.delete(server.custom_views.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d42", status_code=204)
        server.custom_views.delete("3cc6cd06-89ce-4fdc-b935-5294135d6d42")


def test_delete_missing_id(server: TSC.Server) -> None:
    with pytest.raises(ValueError):
        server.custom_views.delete("")


def test_update(server: TSC.Server) -> None:
    response_xml = CUSTOM_VIEW_UPDATE_XML.read_text()
    with requests_mock.mock() as m:
        m.put(server.custom_views.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2", text=response_xml)
        the_custom_view = TSC.CustomViewItem("1d0304cd-3796-429f-b815-7258370b9b74", name="Best test ever")
        the_custom_view._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        the_custom_view.owner = TSC.UserItem()
        assert the_custom_view.owner is not None  # for mypy
        the_custom_view.owner.id = "dd2239f6-ddf1-4107-981a-4cf94e415794"
        the_custom_view = server.custom_views.update(the_custom_view)

    assert isinstance(the_custom_view, TSC.CustomViewItem)
    assert "1f951daf-4061-451a-9df1-69a8062664f2" == the_custom_view.id
    if the_custom_view.owner:
        assert "dd2239f6-ddf1-4107-981a-4cf94e415794" == the_custom_view.owner.id
    assert "Best test ever" == the_custom_view.name


def test_update_missing_id(server: TSC.Server) -> None:
    cv = TSC.CustomViewItem(name="test")
    with pytest.raises(TSC.MissingRequiredFieldError):
        server.custom_views.update(cv)


def test_download(server: TSC.Server) -> None:
    cv = TSC.CustomViewItem(name="test")
    cv._id = "1f951daf-4061-451a-9df1-69a8062664f2"
    content = CUSTOM_VIEW_DOWNLOAD.read_bytes()
    data = io.BytesIO()
    with requests_mock.mock() as m:
        m.get(f"{server.custom_views.expurl}/1f951daf-4061-451a-9df1-69a8062664f2/content", content=content)
        server.custom_views.download(cv, data)

    assert data.getvalue() == content


def test_publish_filepath(server: TSC.Server) -> None:
    cv = TSC.CustomViewItem(name="test")
    cv._owner = TSC.UserItem()
    cv._owner._id = "dd2239f6-ddf1-4107-981a-4cf94e415794"
    cv.workbook = TSC.WorkbookItem()
    assert cv.workbook is not None
    cv.workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
    with requests_mock.mock() as m:
        m.post(server.custom_views.expurl, status_code=201, text=GET_XML.read_text())
        view = server.custom_views.publish(cv, CUSTOM_VIEW_DOWNLOAD)

    assert view is not None
    assert isinstance(view, TSC.CustomViewItem)
    assert view.id is not None
    assert view.name is not None


def test_publish_file_str(server: TSC.Server) -> None:
    cv = TSC.CustomViewItem(name="test")
    cv._owner = TSC.UserItem()
    cv._owner._id = "dd2239f6-ddf1-4107-981a-4cf94e415794"
    cv.workbook = TSC.WorkbookItem()
    assert cv.workbook is not None
    cv.workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
    with requests_mock.mock() as m:
        m.post(server.custom_views.expurl, status_code=201, text=GET_XML.read_text())
        view = server.custom_views.publish(cv, str(CUSTOM_VIEW_DOWNLOAD))

    assert view is not None
    assert isinstance(view, TSC.CustomViewItem)
    assert view.id is not None
    assert view.name is not None


def test_publish_file_io(server: TSC.Server) -> None:
    cv = TSC.CustomViewItem(name="test")
    cv._owner = TSC.UserItem()
    cv._owner._id = "dd2239f6-ddf1-4107-981a-4cf94e415794"
    cv.workbook = TSC.WorkbookItem()
    assert cv.workbook is not None
    cv.workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
    data = io.BytesIO(CUSTOM_VIEW_DOWNLOAD.read_bytes())
    with requests_mock.mock() as m:
        m.post(server.custom_views.expurl, status_code=201, text=GET_XML.read_text())
        view = server.custom_views.publish(cv, data)

    assert view is not None
    assert isinstance(view, TSC.CustomViewItem)
    assert view.id is not None
    assert view.name is not None


def test_publish_missing_owner_id(server: TSC.Server) -> None:
    cv = TSC.CustomViewItem(name="test")
    cv._owner = TSC.UserItem()
    cv.workbook = TSC.WorkbookItem()
    assert cv.workbook is not None
    cv.workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
    with requests_mock.mock() as m:
        m.post(server.custom_views.expurl, status_code=201, text=GET_XML.read_text())
        with pytest.raises(ValueError):
            server.custom_views.publish(cv, CUSTOM_VIEW_DOWNLOAD)


def test_publish_missing_wb_id(server: TSC.Server) -> None:
    cv = TSC.CustomViewItem(name="test")
    cv._owner = TSC.UserItem()
    cv._owner._id = "dd2239f6-ddf1-4107-981a-4cf94e415794"
    cv.workbook = TSC.WorkbookItem()
    with requests_mock.mock() as m:
        m.post(server.custom_views.expurl, status_code=201, text=GET_XML.read_text())
        with pytest.raises(ValueError):
            server.custom_views.publish(cv, CUSTOM_VIEW_DOWNLOAD)


def test_large_publish(server: TSC.Server):
    cv = TSC.CustomViewItem(name="test")
    cv._owner = TSC.UserItem()
    cv._owner._id = "dd2239f6-ddf1-4107-981a-4cf94e415794"
    cv.workbook = TSC.WorkbookItem()
    assert cv.workbook is not None
    cv.workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
    with ExitStack() as stack:
        temp_dir = stack.enter_context(TemporaryDirectory())
        file_path = Path(temp_dir) / "test_file"
        file_path.write_bytes(os.urandom(65 * BYTES_PER_MB))
        mock = stack.enter_context(requests_mock.mock())
        # Mock initializing upload
        mock.post(server.fileuploads.baseurl, status_code=201, text=FILE_UPLOAD_INIT.read_text())
        # Mock the upload
        mock.put(
            f"{server.fileuploads.baseurl}/7720:170fe6b1c1c7422dadff20f944d58a52-1:0",
            text=FILE_UPLOAD_APPEND.read_text(),
        )
        # Mock the publish
        mock.post(server.custom_views.expurl, status_code=201, text=GET_XML.read_text())

        view = server.custom_views.publish(cv, file_path)

    assert view is not None
    assert isinstance(view, TSC.CustomViewItem)
    assert view.id is not None
    assert view.name is not None


def test_populate_pdf(server: TSC.Server) -> None:
    server.version = "3.23"
    response = CUSTOM_VIEW_POPULATE_PDF.read_bytes()
    with requests_mock.mock() as m:
        m.get(
            server.custom_views.baseurl
            + "/d79634e1-6063-4ec9-95ff-50acbf609ff5/pdf?type=letter&orientation=portrait&maxAge=5",
            content=response,
        )
        custom_view = TSC.CustomViewItem()
        custom_view._id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"

        size = TSC.PDFRequestOptions.PageType.Letter
        orientation = TSC.PDFRequestOptions.Orientation.Portrait
        req_option = TSC.PDFRequestOptions(size, orientation, 5)

        server.custom_views.populate_pdf(custom_view, req_option)
        assert response == custom_view.pdf


def test_populate_csv(server: TSC.Server) -> None:
    server.version = "3.23"
    response = CUSTOM_VIEW_POPULATE_CSV.read_bytes()
    with requests_mock.mock() as m:
        m.get(server.custom_views.baseurl + "/d79634e1-6063-4ec9-95ff-50acbf609ff5/data?maxAge=1", content=response)
        custom_view = TSC.CustomViewItem()
        custom_view._id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
        request_option = TSC.CSVRequestOptions(maxage=1)
        server.custom_views.populate_csv(custom_view, request_option)

        csv_file = b"".join(custom_view.csv)
        assert response == csv_file


def test_populate_csv_default_maxage(server: TSC.Server) -> None:
    server.version = "3.23"
    response = CUSTOM_VIEW_POPULATE_CSV.read_bytes()
    with requests_mock.mock() as m:
        m.get(server.custom_views.baseurl + "/d79634e1-6063-4ec9-95ff-50acbf609ff5/data", content=response)
        custom_view = TSC.CustomViewItem()
        custom_view._id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
        server.custom_views.populate_csv(custom_view)

        csv_file = b"".join(custom_view.csv)
        assert response == csv_file


def test_pdf_height(server: TSC.Server) -> None:
    server.version = "3.23"
    response = CUSTOM_VIEW_POPULATE_PDF.read_bytes()
    with requests_mock.mock() as m:
        m.get(
            server.custom_views.baseurl + "/d79634e1-6063-4ec9-95ff-50acbf609ff5/pdf?vizHeight=1080&vizWidth=1920",
            content=response,
        )
        custom_view = TSC.CustomViewItem()
        custom_view._id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"

        req_option = TSC.PDFRequestOptions(
            viz_height=1080,
            viz_width=1920,
        )

        server.custom_views.populate_pdf(custom_view, req_option)
        assert response == custom_view.pdf


def test_get_users_with_default(server: TSC.Server) -> None:
    view_id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
    with requests_mock.mock() as m:
        m.get(f"{server.custom_views.baseurl}/{view_id}/default/users", text=DEFAULT_USERS_XML.read_text())
        users, pagination_item = server.custom_views.get_users_with_default(view_id)

    assert 2 == pagination_item.total_available
    assert ["5c9a81df-7ec0-4752-a057-82cd2bb22c44", "2a1d5dd2-6a64-4c3b-a4a9-2e5a8f8f0d11"] == [u.id for u in users]


def test_get_users_with_default_accepts_view_item(server: TSC.Server) -> None:
    view = TSC.CustomViewItem(id="d79634e1-6063-4ec9-95ff-50acbf609ff5")
    with requests_mock.mock() as m:
        m.get(f"{server.custom_views.baseurl}/{view.id}/default/users", text=DEFAULT_USERS_XML.read_text())
        users, _ = server.custom_views.get_users_with_default(view)

    assert 2 == len(users)


def test_get_users_with_default_passes_pagination(server: TSC.Server) -> None:
    view_id = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
    with requests_mock.mock() as m:
        m.get(f"{server.custom_views.baseurl}/{view_id}/default/users", text=DEFAULT_USERS_XML.read_text())
        server.custom_views.get_users_with_default(view_id, TSC.RequestOptions(pagesize=50, pagenumber=2))

    assert "pagesize=50" in m.request_history[0].query
    assert "pagenumber=2" in m.request_history[0].query


def test_get_users_with_default_missing_id(server: TSC.Server) -> None:
    with pytest.raises(TSC.MissingRequiredFieldError):
        server.custom_views.get_users_with_default("")
    with pytest.raises(TSC.MissingRequiredFieldError):
        server.custom_views.get_users_with_default(TSC.CustomViewItem())


def test_get_users_with_default_unavailable_before_3_21(server: TSC.Server) -> None:
    server.version = "3.20"
    with requests_mock.mock() as m:
        with pytest.raises(TSC.server.exceptions.EndpointUnavailableError):
            server.custom_views.get_users_with_default("d79634e1-6063-4ec9-95ff-50acbf609ff5")
        assert m.call_count == 0


VIEW_ID = "d79634e1-6063-4ec9-95ff-50acbf609ff5"
USER_A = "5c9a81df-7ec0-4752-a057-82cd2bb22c44"
USER_B = "2a1d5dd2-6a64-4c3b-a4a9-2e5a8f8f0d11"


def test_set_as_default_for_users(server: TSC.Server) -> None:
    user_b = TSC.UserItem()
    user_b._id = USER_B
    with requests_mock.mock() as m:
        m.post(
            f"{server.custom_views.baseurl}/{VIEW_ID}/default/users",
            text=SET_AS_DEFAULT_FOR_USERS_XML.read_text(),
            status_code=207,
        )
        results = server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A, user_b])

    assert f'<user id="{USER_A}" />' in m.request_history[0].text
    assert f'<user id="{USER_B}" />' in m.request_history[0].text
    assert [USER_A, USER_B] == [r.user_id for r in results]
    assert all(r.success for r in results)
    assert all(r.error_code is None and r.summary is None for r in results)


def test_set_as_default_for_users_partial_failure_is_reported(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.post(
            f"{server.custom_views.baseurl}/{VIEW_ID}/default/users",
            text=SET_AS_DEFAULT_FOR_USERS_PARTIAL_XML.read_text(),
            status_code=207,
        )
        results = server.custom_views.set_as_default_for_users(TSC.CustomViewItem(id=VIEW_ID), [USER_A, USER_B])

    assert [True, False] == [r.success for r in results]
    assert "403167" == results[1].error_code
    assert results[1].summary is not None and "insufficient permission" in results[1].summary


def test_set_as_default_for_users_strict_raises_on_failure(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.post(
            f"{server.custom_views.baseurl}/{VIEW_ID}/default/users",
            text=SET_AS_DEFAULT_FOR_USERS_PARTIAL_XML.read_text(),
            status_code=207,
        )
        with pytest.raises(TSC.DefaultViewAssignmentError) as excinfo:
            server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A, USER_B], strict=True)

    assert [USER_B] == [f.user_id for f in excinfo.value.failures]
    assert "403167" in str(excinfo.value)


def test_set_as_default_for_users_strict_passes_when_all_succeed(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.post(
            f"{server.custom_views.baseurl}/{VIEW_ID}/default/users",
            text=SET_AS_DEFAULT_FOR_USERS_XML.read_text(),
            status_code=207,
        )
        results = server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A, USER_B], strict=True)

    assert 2 == len(results)


def test_set_as_default_for_users_accepts_200(server: TSC.Server) -> None:
    # the REST docs list 200 for this call; the server source declares 207 (Multi-Status)
    with requests_mock.mock() as m:
        m.post(
            f"{server.custom_views.baseurl}/{VIEW_ID}/default/users",
            text=SET_AS_DEFAULT_FOR_USERS_XML.read_text(),
            status_code=200,
        )
        results = server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A, USER_B])

    assert 2 == len(results)


@pytest.mark.parametrize("code", [200, 201, 204, 207, 299])
def test_set_as_default_for_users_2xx_status_is_success(server: TSC.Server, code: int) -> None:
    with requests_mock.mock() as m:
        m.post(
            f"{server.custom_views.baseurl}/{VIEW_ID}/default/users",
            text=SET_AS_DEFAULT_FOR_USERS_XML.read_text(),
            status_code=code,
        )
        results = server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A, USER_B])

    assert 2 == len(results)


@pytest.mark.parametrize("code", [400, 404, 409])
def test_set_as_default_for_users_non_2xx_status_raises(server: TSC.Server, code: int) -> None:
    error_xml = (
        '<tsResponse xmlns="http://tableau.com/api"><error code="400000">'
        "<summary>Bad Request</summary><detail>Rejected.</detail></error></tsResponse>"
    )
    with requests_mock.mock() as m:
        m.post(f"{server.custom_views.baseurl}/{VIEW_ID}/default/users", text=error_xml, status_code=code)
        with pytest.raises(TSC.ServerResponseError):
            server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A])


def test_set_as_default_for_users_result_without_user_or_error_details(server: TSC.Server) -> None:
    body = (
        '<tsResponse xmlns="http://tableau.com/api"><customViewAsUserDefaultResults>'
        '<customViewAsUserDefaultViewResult success="false" />'
        "</customViewAsUserDefaultResults></tsResponse>"
    )
    with requests_mock.mock() as m:
        m.post(f"{server.custom_views.baseurl}/{VIEW_ID}/default/users", text=body, status_code=207)
        results = server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A])
        with pytest.raises(TSC.DefaultViewAssignmentError) as excinfo:
            server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A], strict=True)

    assert [(None, False, None, None)] == [(r.user_id, r.success, r.error_code, r.summary) for r in results]
    assert "unknown user: no error details" in str(excinfo.value)
    assert "None" not in str(excinfo.value)


def test_set_as_default_for_users_success_missing_attribute_is_failure(server: TSC.Server) -> None:
    body = (
        '<tsResponse xmlns="http://tableau.com/api"><customViewAsUserDefaultResults>'
        f'<customViewAsUserDefaultViewResult><user id="{USER_A}" /></customViewAsUserDefaultViewResult>'
        "</customViewAsUserDefaultResults></tsResponse>"
    )
    with requests_mock.mock() as m:
        m.post(f"{server.custom_views.baseurl}/{VIEW_ID}/default/users", text=body, status_code=207)
        results = server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A])

    assert [(USER_A, False)] == [(r.user_id, r.success) for r in results]


def test_set_as_default_for_users_empty_results_warns(server: TSC.Server, caplog: pytest.LogCaptureFixture) -> None:
    body = '<tsResponse xmlns="http://tableau.com/api"><customViewAsUserDefaultResults /></tsResponse>'
    with requests_mock.mock() as m:
        m.post(f"{server.custom_views.baseurl}/{VIEW_ID}/default/users", text=body, status_code=207)
        with caplog.at_level("WARNING"):
            results = server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A, USER_B])

    assert [] == results
    assert "server reported 0 result(s)" in caplog.text


def test_set_as_default_for_users_strict_raises_on_empty_results(server: TSC.Server) -> None:
    body = '<tsResponse xmlns="http://tableau.com/api"><customViewAsUserDefaultResults /></tsResponse>'
    with requests_mock.mock() as m:
        m.post(f"{server.custom_views.baseurl}/{VIEW_ID}/default/users", text=body, status_code=207)
        with pytest.raises(TSC.DefaultViewAssignmentError) as excinfo:
            server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A, USER_B], strict=True)

    assert [USER_A, USER_B] == [f.user_id for f in excinfo.value.failures]
    assert "The server reported no result" in str(excinfo.value)


def test_set_as_default_for_users_strict_raises_on_missing_user_result(server: TSC.Server) -> None:
    body = (
        '<tsResponse xmlns="http://tableau.com/api"><customViewAsUserDefaultResults>'
        f'<customViewAsUserDefaultViewResult success="true"><user id="{USER_A}" /></customViewAsUserDefaultViewResult>'
        "</customViewAsUserDefaultResults></tsResponse>"
    )
    with requests_mock.mock() as m:
        m.post(f"{server.custom_views.baseurl}/{VIEW_ID}/default/users", text=body, status_code=207)
        results = server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A, USER_B])
        with pytest.raises(TSC.DefaultViewAssignmentError) as excinfo:
            server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A, USER_B], strict=True)

    assert [USER_A] == [r.user_id for r in results]
    assert [USER_B] == [f.user_id for f in excinfo.value.failures]


@pytest.mark.parametrize("code", [200, 207])
def test_set_as_default_for_users_error_body_in_2xx_raises(server: TSC.Server, code: int) -> None:
    error_xml = (
        '<tsResponse xmlns="http://tableau.com/api"><error code="400000">'
        "<summary>Bad Request</summary><detail>Rejected.</detail></error></tsResponse>"
    )
    with requests_mock.mock() as m:
        m.post(f"{server.custom_views.baseurl}/{VIEW_ID}/default/users", text=error_xml, status_code=code)
        with pytest.raises(TSC.ServerResponseError):
            server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A])


def test_set_as_default_for_users_forbidden_raises_server_error(server: TSC.Server) -> None:
    error_xml = (
        '<tsResponse xmlns="http://tableau.com/api"><error code="403162">'
        "<summary>Forbidden</summary><detail>Not an administrator.</detail></error></tsResponse>"
    )
    with requests_mock.mock() as m:
        m.post(f"{server.custom_views.baseurl}/{VIEW_ID}/default/users", text=error_xml, status_code=403)
        with pytest.raises(TSC.ServerResponseError):
            server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A])


def test_set_as_default_for_users_validates_input(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        with pytest.raises(TSC.MissingRequiredFieldError):
            server.custom_views.set_as_default_for_users("", [USER_A])
        with pytest.raises(ValueError):
            server.custom_views.set_as_default_for_users(VIEW_ID, [])
        with pytest.raises(ValueError):
            server.custom_views.set_as_default_for_users(VIEW_ID, [f"user-{i}" for i in range(101)])
        with pytest.raises(ValueError):
            server.custom_views.set_as_default_for_users(VIEW_ID, [TSC.UserItem()])
        with pytest.raises(TypeError):
            server.custom_views.set_as_default_for_users(VIEW_ID, USER_A)
        assert m.call_count == 0


def test_set_as_default_for_users_allows_100_users(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.post(
            f"{server.custom_views.baseurl}/{VIEW_ID}/default/users",
            text=SET_AS_DEFAULT_FOR_USERS_XML.read_text(),
            status_code=207,
        )
        server.custom_views.set_as_default_for_users(VIEW_ID, [f"user-{i}" for i in range(100)])

        assert m.call_count == 1


def test_set_as_default_for_users_unavailable_before_3_21(server: TSC.Server) -> None:
    server.version = "3.20"
    with requests_mock.mock() as m:
        with pytest.raises(TSC.server.exceptions.EndpointUnavailableError):
            server.custom_views.set_as_default_for_users(VIEW_ID, [USER_A])
        assert m.call_count == 0
