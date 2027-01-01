import os
import re
import requests_mock
import tempfile
from defusedxml.ElementTree import fromstring
from io import BytesIO
from pathlib import Path

import pytest

import tableauserverclient as TSC
from tableauserverclient.datetime_helpers import format_datetime, parse_datetime
from tableauserverclient.models import UserItem, GroupItem, PermissionsRule
from tableauserverclient.server.endpoint.exceptions import InternalServerError, UnsupportedAttributeError
from tableauserverclient.server.exceptions import EndpointUnavailableError
from tableauserverclient.server.request_factory import RequestFactory

TEST_ASSET_DIR = Path(__file__).parent / "assets"

ADD_TAGS_XML = TEST_ASSET_DIR / "workbook_add_tags.xml"
GET_BY_ID_XML = TEST_ASSET_DIR / "workbook_get_by_id.xml"
GET_BY_ID_XML_PERSONAL = TEST_ASSET_DIR / "workbook_get_by_id_personal.xml"
GET_EMPTY_XML = TEST_ASSET_DIR / "workbook_get_empty.xml"
GET_INVALID_DATE_XML = TEST_ASSET_DIR / "workbook_get_invalid_date.xml"
GET_XML = TEST_ASSET_DIR / "workbook_get.xml"
GET_XML_ALL_FIELDS = TEST_ASSET_DIR / "workbook_get_all_fields.xml"
ODATA_XML = TEST_ASSET_DIR / "odata_connection.xml"
POPULATE_CONNECTIONS_XML = TEST_ASSET_DIR / "workbook_populate_connections.xml"
POPULATE_PDF = TEST_ASSET_DIR / "populate_pdf.pdf"
POPULATE_POWERPOINT = TEST_ASSET_DIR / "populate_powerpoint.pptx"
POPULATE_PERMISSIONS_XML = TEST_ASSET_DIR / "workbook_populate_permissions.xml"
POPULATE_PREVIEW_IMAGE = TEST_ASSET_DIR / "RESTAPISample Image.png"
POPULATE_VIEWS_XML = TEST_ASSET_DIR / "workbook_populate_views.xml"
POPULATE_VIEWS_USAGE_XML = TEST_ASSET_DIR / "workbook_populate_views_usage.xml"
PUBLISH_XML = TEST_ASSET_DIR / "workbook_publish.xml"
PUBLISH_ASYNC_XML = TEST_ASSET_DIR / "workbook_publish_async.xml"
REFRESH_XML = TEST_ASSET_DIR / "workbook_refresh.xml"
WORKBOOK_REFRESH_DUPLICATE_XML = TEST_ASSET_DIR / "workbook_refresh_duplicate.xml"
REVISION_XML = TEST_ASSET_DIR / "workbook_revision.xml"
REVISION_METADATA_XML = TEST_ASSET_DIR / "workbook_revision_metadata.xml"
UPDATE_XML = TEST_ASSET_DIR / "workbook_update.xml"
UPDATE_PERMISSIONS = TEST_ASSET_DIR / "workbook_update_permissions.xml"
UPDATE_CONNECTIONS_XML = TEST_ASSET_DIR / "workbook_update_connections.xml"
UPDATE_CONNECTIONS_NO_AUTH_XML = TEST_ASSET_DIR / "workbook_update_connections_no_auth.xml"
UPDATE_CONNECTION_WIF_XML = TEST_ASSET_DIR / "workbook_update_connection_wif.xml"


@pytest.fixture(scope="function")
def server() -> TSC.Server:
    server = TSC.Server("http://test", False)

    # Fake sign in
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"

    return server


def test_get(server: TSC.Server) -> None:
    response_xml = GET_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl, text=response_xml)
        all_workbooks, pagination_item = server.workbooks.get()

    assert 2 == pagination_item.total_available
    assert "6d13b0ca-043d-4d42-8c9d-3f3313ea3a00" == all_workbooks[0].id
    assert "Superstore" == all_workbooks[0].name
    assert "Superstore" == all_workbooks[0].content_url
    assert not all_workbooks[0].show_tabs
    assert "http://tableauserver/#/workbooks/1/views" == all_workbooks[0].webpage_url
    assert 1 == all_workbooks[0].size
    assert "2016-08-03T20:34:04Z" == format_datetime(all_workbooks[0].created_at)
    assert "description for Superstore" == all_workbooks[0].description
    assert "2016-08-04T17:56:41Z" == format_datetime(all_workbooks[0].updated_at)
    assert "ee8c6e70-43b6-11e6-af4f-f7b0d8e20760" == all_workbooks[0].project_id
    assert "default" == all_workbooks[0].project_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == all_workbooks[0].owner_id

    assert "3cc6cd06-89ce-4fdc-b935-5294135d6d42" == all_workbooks[1].id
    assert "SafariSample" == all_workbooks[1].name
    assert "SafariSample" == all_workbooks[1].content_url
    assert "http://tableauserver/#/workbooks/2/views" == all_workbooks[1].webpage_url
    assert not all_workbooks[1].show_tabs
    assert 26 == all_workbooks[1].size
    assert "2016-07-26T20:34:56Z" == format_datetime(all_workbooks[1].created_at)
    assert "description for SafariSample" == all_workbooks[1].description
    assert "2016-07-26T20:35:05Z" == format_datetime(all_workbooks[1].updated_at)
    assert "ee8c6e70-43b6-11e6-af4f-f7b0d8e20760" == all_workbooks[1].project_id
    assert "default" == all_workbooks[1].project_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == all_workbooks[1].owner_id
    assert {"Safari", "Sample"} == all_workbooks[1].tags


def test_get_ignore_invalid_date(server: TSC.Server) -> None:
    response_xml = GET_INVALID_DATE_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl, text=response_xml)
        all_workbooks, pagination_item = server.workbooks.get()
    assert format_datetime(all_workbooks[0].created_at) is None
    assert "2016-08-04T17:56:41Z" == format_datetime(all_workbooks[0].updated_at)


def test_get_before_signin(server: TSC.Server) -> None:
    server._auth_token = None
    with pytest.raises(TSC.NotSignedInError):
        server.workbooks.get()


def test_get_empty(server: TSC.Server) -> None:
    response_xml = GET_EMPTY_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl, text=response_xml)
        all_workbooks, pagination_item = server.workbooks.get()

    assert 0 == pagination_item.total_available
    assert [] == all_workbooks


def test_get_by_id(server: TSC.Server) -> None:
    response_xml = GET_BY_ID_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d42", text=response_xml)
        single_workbook = server.workbooks.get_by_id("3cc6cd06-89ce-4fdc-b935-5294135d6d42")

    assert "3cc6cd06-89ce-4fdc-b935-5294135d6d42" == single_workbook.id
    assert "SafariSample" == single_workbook.name
    assert "SafariSample" == single_workbook.content_url
    assert "http://tableauserver/#/workbooks/2/views" == single_workbook.webpage_url
    assert not single_workbook.show_tabs
    assert 26 == single_workbook.size
    assert "2016-07-26T20:34:56Z" == format_datetime(single_workbook.created_at)
    assert "description for SafariSample" == single_workbook.description
    assert "2016-07-26T20:35:05Z" == format_datetime(single_workbook.updated_at)
    assert "ee8c6e70-43b6-11e6-af4f-f7b0d8e20760" == single_workbook.project_id
    assert "default" == single_workbook.project_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == single_workbook.owner_id
    assert {"Safari", "Sample"} == single_workbook.tags
    assert "d79634e1-6063-4ec9-95ff-50acbf609ff5" == single_workbook.views[0].id
    assert "ENDANGERED SAFARI" == single_workbook.views[0].name
    assert "SafariSample/sheets/ENDANGEREDSAFARI" == single_workbook.views[0].content_url


def test_get_by_id_personal(server: TSC.Server) -> None:
    # workbooks in personal space don't have project_id or project_name
    response_xml = GET_BY_ID_XML_PERSONAL.read_text()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d43", text=response_xml)
        single_workbook = server.workbooks.get_by_id("3cc6cd06-89ce-4fdc-b935-5294135d6d43")

    assert "3cc6cd06-89ce-4fdc-b935-5294135d6d43" == single_workbook.id
    assert "SafariSample" == single_workbook.name
    assert "SafariSample" == single_workbook.content_url
    assert "http://tableauserver/#/workbooks/2/views" == single_workbook.webpage_url
    assert not single_workbook.show_tabs
    assert 26 == single_workbook.size
    assert "2016-07-26T20:34:56Z" == format_datetime(single_workbook.created_at)
    assert "description for SafariSample" == single_workbook.description
    assert "2016-07-26T20:35:05Z" == format_datetime(single_workbook.updated_at)
    assert single_workbook.project_id
    assert single_workbook.project_name is None
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == single_workbook.owner_id
    assert {"Safari", "Sample"} == single_workbook.tags
    assert "d79634e1-6063-4ec9-95ff-50acbf609ff5" == single_workbook.views[0].id
    assert "ENDANGERED SAFARI" == single_workbook.views[0].name
    assert "SafariSample/sheets/ENDANGEREDSAFARI" == single_workbook.views[0].content_url


def test_get_by_id_missing_id(server: TSC.Server) -> None:
    with pytest.raises(ValueError):
        server.workbooks.get_by_id("")


def test_refresh_id(server: TSC.Server) -> None:
    server.version = "2.8"
    response_xml = REFRESH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(
            server.workbooks.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d42/refresh",
            status_code=202,
            text=response_xml,
        )
        server.workbooks.refresh("3cc6cd06-89ce-4fdc-b935-5294135d6d42")


def test_refresh_already_running(server: TSC.Server) -> None:
    server.version = "2.8"
    response_xml = WORKBOOK_REFRESH_DUPLICATE_XML.read_text()
    with requests_mock.mock() as m:
        m.post(
            server.workbooks.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d42/refresh",
            status_code=409,
            text=response_xml,
        )
        refresh_job = server.workbooks.refresh("3cc6cd06-89ce-4fdc-b935-5294135d6d42")
        assert refresh_job is None


def test_refresh_object(server: TSC.Server) -> None:
    server.version = "2.8"
    workbook = TSC.WorkbookItem("")
    workbook._id = "3cc6cd06-89ce-4fdc-b935-5294135d6d42"
    response_xml = REFRESH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(
            server.workbooks.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d42/refresh",
            status_code=202,
            text=response_xml,
        )
        server.workbooks.refresh(workbook)


def test_delete(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.delete(server.workbooks.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d42", status_code=204)
        server.workbooks.delete("3cc6cd06-89ce-4fdc-b935-5294135d6d42")


def test_delete_missing_id(server: TSC.Server) -> None:
    with pytest.raises(ValueError):
        server.workbooks.delete("")


def test_update(server: TSC.Server) -> None:
    response_xml = UPDATE_XML.read_text()
    with requests_mock.mock() as m:
        m.put(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2", text=response_xml)
        single_workbook = TSC.WorkbookItem("1d0304cd-3796-429f-b815-7258370b9b74", show_tabs=True)
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        single_workbook.owner_id = "dd2239f6-ddf1-4107-981a-4cf94e415794"
        single_workbook.name = "renamedWorkbook"
        single_workbook.data_acceleration_config = {
            "acceleration_enabled": True,
            "accelerate_now": False,
            "last_updated_at": None,
            "acceleration_status": None,
        }
        single_workbook = server.workbooks.update(single_workbook)

    assert "1f951daf-4061-451a-9df1-69a8062664f2" == single_workbook.id
    assert single_workbook.show_tabs
    assert "1d0304cd-3796-429f-b815-7258370b9b74" == single_workbook.project_id
    assert "dd2239f6-ddf1-4107-981a-4cf94e415794" == single_workbook.owner_id
    assert "renamedWorkbook" == single_workbook.name
    assert single_workbook.data_acceleration_config["acceleration_enabled"]
    assert not single_workbook.data_acceleration_config["accelerate_now"]


def test_update_excludes_data_acceleration_config_when_unset(server: TSC.Server) -> None:
    """dataAccelerationConfig should be omitted from the update request XML when never set."""
    response_xml = UPDATE_XML.read_text()
    with requests_mock.mock() as m:
        m.put(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2", text=response_xml)
        single_workbook = TSC.WorkbookItem("1d0304cd-3796-429f-b815-7258370b9b74", show_tabs=True)
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        server.workbooks.update(single_workbook)
        request_body = m.request_history[0].body
    xml_root = fromstring(request_body)
    assert xml_root.find(".//dataAccelerationConfig") is None


def test_update_description_in_request_xml(server: TSC.Server) -> None:
    """description should be included in the update request XML when server >= 3.21."""
    server.version = "3.21"
    response_xml = UPDATE_XML.read_text()
    with requests_mock.mock() as m:
        m.put(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2", text=response_xml)
        single_workbook = TSC.WorkbookItem("1d0304cd-3796-429f-b815-7258370b9b74", show_tabs=True)
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        single_workbook.description = "A great workbook"
        server.workbooks.update(single_workbook)
        request_body = m.request_history[0].body
    xml_root = fromstring(request_body)
    workbook_el = xml_root.find(".//workbook")
    assert workbook_el is not None
    assert workbook_el.get("description") == "A great workbook"


def test_update_description_excluded_below_v3_21(server: TSC.Server) -> None:
    """description should be excluded from the update request XML when server < 3.21."""
    server.version = "3.20"
    response_xml = UPDATE_XML.read_text()
    with requests_mock.mock() as m:
        m.put(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2", text=response_xml)
        single_workbook = TSC.WorkbookItem("1d0304cd-3796-429f-b815-7258370b9b74", show_tabs=True)
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        single_workbook.description = "A great workbook"
        server.workbooks.update(single_workbook)
        request_body = m.request_history[0].body
    xml_root = fromstring(request_body)
    workbook_el = xml_root.find(".//workbook")
    assert workbook_el is not None
    assert workbook_el.get("description") is None


def test_update_missing_id(server: TSC.Server) -> None:
    single_workbook = TSC.WorkbookItem("test")
    with pytest.raises(TSC.MissingRequiredFieldError):
        server.workbooks.update(single_workbook)


def test_update_copy_fields(server: TSC.Server) -> None:
    connection_xml = POPULATE_CONNECTIONS_XML.read_text()
    update_xml = UPDATE_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/connections", text=connection_xml)
        m.put(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2", text=update_xml)
        single_workbook = TSC.WorkbookItem("1d0304cd-3796-429f-b815-7258370b9b74")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        server.workbooks.populate_connections(single_workbook)
        updated_workbook = server.workbooks.update(single_workbook)

    assert single_workbook._connections == updated_workbook._connections
    assert single_workbook._views == updated_workbook._views
    assert single_workbook.tags == updated_workbook.tags
    assert single_workbook._initial_tags == updated_workbook._initial_tags
    assert single_workbook._preview_image == updated_workbook._preview_image


def test_update_tags(server: TSC.Server) -> None:
    add_tags_xml = ADD_TAGS_XML.read_text()
    update_xml = UPDATE_XML.read_text()
    with requests_mock.mock() as m:
        m.put(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/tags", text=add_tags_xml)
        m.delete(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/tags/b", status_code=204)
        m.delete(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/tags/d", status_code=204)
        m.put(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2", text=update_xml)
        single_workbook = TSC.WorkbookItem("1d0304cd-3796-429f-b815-7258370b9b74")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        single_workbook._initial_tags.update(["a", "b", "c", "d"])
        single_workbook.tags.update(["a", "c", "e"])
        updated_workbook = server.workbooks.update(single_workbook)

    assert single_workbook.tags == updated_workbook.tags
    assert single_workbook._initial_tags == updated_workbook._initial_tags


def test_download(server: TSC.Server, tmp_path: Path) -> None:
    with requests_mock.mock() as m:
        m.get(
            server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/content",
            headers={"Content-Disposition": 'name="tableau_workbook"; filename="RESTAPISample.twbx"'},
        )
        file_path = server.workbooks.download("1f951daf-4061-451a-9df1-69a8062664f2", filepath=tmp_path)
        assert os.path.exists(file_path)


def test_download_object(server: TSC.Server) -> None:
    with BytesIO() as file_object:
        with requests_mock.mock() as m:
            m.get(
                server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/content",
                headers={"Content-Disposition": 'name="tableau_workbook"; filename="RESTAPISample.twbx"'},
            )
            file_path = server.workbooks.download("1f951daf-4061-451a-9df1-69a8062664f2", filepath=file_object)
            assert isinstance(file_path, BytesIO)


def test_download_uses_configured_chunk_size(server: TSC.Server, tmp_path: Path, monkeypatch) -> None:
    # Regression guard: the shared DownloadableMixin._download_content path must
    # stream with config.DOWNLOAD_CHUNK_SIZE_MB * BYTES_PER_MB, not the pre-fix
    # 1024 bytes.
    from tableauserverclient.config import BYTES_PER_MB, config

    captured: list[int] = []
    real_iter_content = None

    def spy_iter_content(self, chunk_size=None, decode_unicode=False):
        captured.append(chunk_size)
        assert real_iter_content is not None
        # Pass chunk_size / decode_unicode by name so a signature reorder in
        # requests fails loudly here instead of silently binding to the wrong
        # parameter.
        return real_iter_content(self, chunk_size=chunk_size, decode_unicode=decode_unicode)

    import requests

    real_iter_content = requests.Response.iter_content
    monkeypatch.setattr(requests.Response, "iter_content", spy_iter_content)

    with requests_mock.mock() as m:
        m.get(
            server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/content",
            headers={"Content-Disposition": 'name="tableau_workbook"; filename="RESTAPISample.twbx"'},
        )
        server.workbooks.download("1f951daf-4061-451a-9df1-69a8062664f2", filepath=tmp_path)

    assert captured, "iter_content was never invoked"
    assert captured[0] == config.DOWNLOAD_CHUNK_SIZE_MB * BYTES_PER_MB


def test_download_sanitizes_name(server: TSC.Server, tmp_path: Path) -> None:
    filename = "Name,With,Commas.twbx"
    disposition = f'name="tableau_workbook"; filename="{filename}"'
    with requests_mock.mock() as m:
        m.get(
            server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/content",
            headers={"Content-Disposition": disposition},
        )
        file_path = server.workbooks.download("1f951daf-4061-451a-9df1-69a8062664f2", filepath=tmp_path)
        assert os.path.basename(file_path) == "NameWithCommas.twbx"
        assert os.path.exists(file_path)


def test_download_extract_only(server: TSC.Server, tmp_path: Path) -> None:
    # Pretend we're 2.5 for 'extract_only'
    server.version = "2.5"

    with requests_mock.mock() as m:
        m.get(
            server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/content?includeExtract=False",
            headers={"Content-Disposition": 'name="tableau_workbook"; filename="RESTAPISample.twbx"'},
            complete_qs=True,
        )
        # Technically this shouldn't download a twbx, but we are interested in the qs, not the file
        file_path = server.workbooks.download(
            "1f951daf-4061-451a-9df1-69a8062664f2", include_extract=False, filepath=tmp_path
        )
        assert os.path.exists(file_path)


def test_download_no_extract_emits_deprecation_warning(server: TSC.Server, tmp_path: Path) -> None:
    """no_extract=True should emit a DeprecationWarning and map to includeExtract=False."""
    server.version = "2.5"

    with requests_mock.mock() as m:
        m.get(
            server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/content?includeExtract=False",
            headers={"Content-Disposition": 'name="tableau_workbook"; filename="RESTAPISample.twbx"'},
            complete_qs=True,
        )
        with pytest.warns(DeprecationWarning, match="deprecated and will be removed"):
            file_path = server.workbooks.download(
                "1f951daf-4061-451a-9df1-69a8062664f2", no_extract=True, filepath=tmp_path
            )
        assert os.path.exists(file_path)


def test_download_missing_id(server: TSC.Server) -> None:
    with pytest.raises(ValueError):
        server.workbooks.download("")


def test_populate_views(server: TSC.Server) -> None:
    response_xml = POPULATE_VIEWS_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/views", text=response_xml)
        single_workbook = TSC.WorkbookItem("test")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        server.workbooks.populate_views(single_workbook)

        views_list = single_workbook.views
        assert "097dbe13-de89-445f-b2c3-02f28bd010c1" == views_list[0].id
        assert "GDP per capita" == views_list[0].name
        assert "RESTAPISample/sheets/GDPpercapita" == views_list[0].content_url

        assert "2c1ab9d7-8d64-4cc6-b495-52e40c60c330" == views_list[1].id
        assert "Country ranks" == views_list[1].name
        assert "RESTAPISample/sheets/Countryranks" == views_list[1].content_url

        assert "0599c28c-6d82-457e-a453-e52c1bdb00f5" == views_list[2].id
        assert "Interest rates" == views_list[2].name
        assert "RESTAPISample/sheets/Interestrates" == views_list[2].content_url


def test_populate_views_with_usage(server: TSC.Server) -> None:
    response_xml = POPULATE_VIEWS_USAGE_XML.read_text()
    with requests_mock.mock() as m:
        m.get(
            server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/views?includeUsageStatistics=true",
            text=response_xml,
        )
        single_workbook = TSC.WorkbookItem("test")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        server.workbooks.populate_views(single_workbook, usage=True)

        views_list = single_workbook.views
        assert "097dbe13-de89-445f-b2c3-02f28bd010c1" == views_list[0].id
        assert 2 == views_list[0].total_views
        assert "2c1ab9d7-8d64-4cc6-b495-52e40c60c330" == views_list[1].id
        assert 37 == views_list[1].total_views
        assert "0599c28c-6d82-457e-a453-e52c1bdb00f5" == views_list[2].id
        assert 0 == views_list[2].total_views


def test_populate_views_missing_id(server: TSC.Server) -> None:
    single_workbook = TSC.WorkbookItem("test")
    with pytest.raises(TSC.MissingRequiredFieldError):
        server.workbooks.populate_views(single_workbook)


def test_populate_connections(server: TSC.Server) -> None:
    response_xml = POPULATE_CONNECTIONS_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/connections", text=response_xml)
        single_workbook = TSC.WorkbookItem("test")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        server.workbooks.populate_connections(single_workbook)

        assert "37ca6ced-58d7-4dcf-99dc-f0a85223cbef" == single_workbook.connections[0].id
        assert "dataengine" == single_workbook.connections[0].connection_type
        assert "4506225a-0d32-4ab1-82d3-c24e85f7afba" == single_workbook.connections[0].datasource_id
        assert "World Indicators" == single_workbook.connections[0].datasource_name


def test_populate_permissions(server: TSC.Server) -> None:
    response_xml = POPULATE_PERMISSIONS_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl + "/21778de4-b7b9-44bc-a599-1506a2639ace/permissions", text=response_xml)
        single_workbook = TSC.WorkbookItem("test")
        single_workbook._id = "21778de4-b7b9-44bc-a599-1506a2639ace"

        server.workbooks.populate_permissions(single_workbook)
        permissions = single_workbook.permissions

        assert permissions[0].grantee.tag_name == "group"
        assert permissions[0].grantee.id == "5e5e1978-71fa-11e4-87dd-7382f5c437af"
        assert permissions[0].capabilities == {
            TSC.Permission.Capability.WebAuthoring: TSC.Permission.Mode.Allow,
            TSC.Permission.Capability.Read: TSC.Permission.Mode.Allow,
            TSC.Permission.Capability.Filter: TSC.Permission.Mode.Allow,
            TSC.Permission.Capability.AddComment: TSC.Permission.Mode.Allow,
        }

        assert permissions[1].grantee.tag_name == "user"
        assert permissions[1].grantee.id == "7c37ee24-c4b1-42b6-a154-eaeab7ee330a"
        assert permissions[1].capabilities == {
            TSC.Permission.Capability.ExportImage: TSC.Permission.Mode.Allow,
            TSC.Permission.Capability.ShareView: TSC.Permission.Mode.Allow,
            TSC.Permission.Capability.ExportData: TSC.Permission.Mode.Deny,
            TSC.Permission.Capability.ViewComments: TSC.Permission.Mode.Deny,
        }


def test_add_permissions(server: TSC.Server) -> None:
    response_xml = UPDATE_PERMISSIONS.read_text()

    single_workbook = TSC.WorkbookItem("test")
    single_workbook._id = "21778de4-b7b9-44bc-a599-1506a2639ace"

    bob = UserItem.as_reference("7c37ee24-c4b1-42b6-a154-eaeab7ee330a")
    group_of_people = GroupItem.as_reference("5e5e1978-71fa-11e4-87dd-7382f5c437af")

    new_permissions = [PermissionsRule(bob, {"Write": "Allow"}), PermissionsRule(group_of_people, {"Read": "Deny"})]

    with requests_mock.mock() as m:
        m.put(server.workbooks.baseurl + "/21778de4-b7b9-44bc-a599-1506a2639ace/permissions", text=response_xml)
        permissions = server.workbooks.update_permissions(single_workbook, new_permissions)

    assert permissions[0].grantee.tag_name == "group"
    assert permissions[0].grantee.id == "5e5e1978-71fa-11e4-87dd-7382f5c437af"
    assert permissions[0].capabilities == {TSC.Permission.Capability.Read: TSC.Permission.Mode.Deny}
    assert permissions[1].grantee.tag_name == "user"
    assert permissions[1].grantee.id == "7c37ee24-c4b1-42b6-a154-eaeab7ee330a"
    assert permissions[1].capabilities == {TSC.Permission.Capability.Write: TSC.Permission.Mode.Allow}


def test_populate_connections_missing_id(server: TSC.Server) -> None:
    single_workbook = TSC.WorkbookItem("test")
    with pytest.raises(TSC.MissingRequiredFieldError):
        server.workbooks.populate_connections(single_workbook)


def test_populate_pdf(server: TSC.Server) -> None:
    server.version = "3.4"
    response = POPULATE_PDF.read_bytes()
    with requests_mock.mock() as m:
        m.get(
            server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/pdf?type=a5&orientation=landscape",
            content=response,
        )
        single_workbook = TSC.WorkbookItem("test")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"

        type = TSC.PDFRequestOptions.PageType.A5
        orientation = TSC.PDFRequestOptions.Orientation.Landscape
        req_option = TSC.PDFRequestOptions(type, orientation)

        server.workbooks.populate_pdf(single_workbook, req_option)
        assert response == single_workbook.pdf


def test_populate_pdf_unsupported(server: TSC.Server) -> None:
    server.version = "3.4"
    with requests_mock.mock() as m:
        m.get(
            server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/pdf?type=a5&orientation=landscape",
            content=b"",
        )
        single_workbook = TSC.WorkbookItem("test")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"

        type = TSC.PDFRequestOptions.PageType.A5
        orientation = TSC.PDFRequestOptions.Orientation.Landscape
        req_option = TSC.PDFRequestOptions(type, orientation)
        req_option.vf("Region", "West")

        with pytest.raises(UnsupportedAttributeError):
            server.workbooks.populate_pdf(single_workbook, req_option)


def test_populate_pdf_vf_dims(server: TSC.Server) -> None:
    server.version = "3.23"
    response = POPULATE_PDF.read_bytes()
    with requests_mock.mock() as m:
        m.get(
            server.workbooks.baseurl
            + "/1f951daf-4061-451a-9df1-69a8062664f2/pdf?type=a5&orientation=landscape&vf_Region=West&vizWidth=1920&vizHeight=1080",
            content=response,
        )
        single_workbook = TSC.WorkbookItem("test")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"

        type = TSC.PDFRequestOptions.PageType.A5
        orientation = TSC.PDFRequestOptions.Orientation.Landscape
        req_option = TSC.PDFRequestOptions(type, orientation)
        req_option.vf("Region", "West")
        req_option.viz_width = 1920
        req_option.viz_height = 1080

        server.workbooks.populate_pdf(single_workbook, req_option)
        assert response == single_workbook.pdf


def test_populate_powerpoint(server: TSC.Server) -> None:
    server.version = "3.8"
    response = POPULATE_POWERPOINT.read_bytes()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/powerpoint?maxAge=1", content=response)
        single_workbook = TSC.WorkbookItem("test")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"

        ro = TSC.PPTXRequestOptions(maxage=1)

        server.workbooks.populate_powerpoint(single_workbook, ro)
        assert response == single_workbook.powerpoint


def test_populate_preview_image(server: TSC.Server) -> None:
    response = POPULATE_PREVIEW_IMAGE.read_bytes()
    with requests_mock.mock() as m:
        m.get(server.workbooks.baseurl + "/1f951daf-4061-451a-9df1-69a8062664f2/previewImage", content=response)
        single_workbook = TSC.WorkbookItem("test")
        single_workbook._id = "1f951daf-4061-451a-9df1-69a8062664f2"
        server.workbooks.populate_preview_image(single_workbook)

        assert response == single_workbook.preview_image


def test_populate_preview_image_missing_id(server: TSC.Server) -> None:
    single_workbook = TSC.WorkbookItem("test")
    with pytest.raises(TSC.MissingRequiredFieldError):
        server.workbooks.populate_preview_image(single_workbook)


def test_publish(server: TSC.Server) -> None:
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)

        new_workbook = TSC.WorkbookItem(
            name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760"
        )

        new_workbook.description = "REST API Testing"

        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        publish_mode = server.PublishMode.CreateNew

        new_workbook = server.workbooks.publish(new_workbook, sample_workbook, publish_mode)
    assert "a8076ca1-e9d8-495e-bae6-c684dbb55836" == new_workbook.id
    assert "RESTAPISample" == new_workbook.name
    assert "RESTAPISample_0" == new_workbook.content_url
    assert not new_workbook.show_tabs
    assert 1 == new_workbook.size
    assert "2016-08-18T18:33:24Z" == format_datetime(new_workbook.created_at)
    assert "2016-08-18T20:31:34Z" == format_datetime(new_workbook.updated_at)
    assert "ee8c6e70-43b6-11e6-af4f-f7b0d8e20760" == new_workbook.project_id
    assert "default" == new_workbook.project_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == new_workbook.owner_id
    assert "fe0b4e89-73f4-435e-952d-3a263fbfa56c" == new_workbook.views[0].id
    assert "GDP per capita" == new_workbook.views[0].name
    assert "RESTAPISample_0/sheets/GDPpercapita" == new_workbook.views[0].content_url
    assert "REST API Testing" == new_workbook.description


def test_publish_description_in_request_xml(server: TSC.Server) -> None:
    """description should be included in the publish request XML."""
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)
        new_workbook = TSC.WorkbookItem(
            name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760"
        )
        new_workbook.description = "A great workbook"
        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        server.workbooks.publish(new_workbook, sample_workbook, server.PublishMode.CreateNew)
        request_body = m._adapter.request_history[0]._request.body
    assert re.search(b'description=\\"A great workbook\\"', request_body)


def test_publish_sends_bridge_refresh_embedded_files(server: TSC.Server) -> None:
    """The opt-in set on the WorkbookItem must reach the publish request body."""
    server.version = "3.30"
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)
        new_workbook = TSC.WorkbookItem(
            name="Sample",
            show_tabs=False,
            project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760",
            bridge_refresh_embedded_files=True,
        )
        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        server.workbooks.publish(new_workbook, sample_workbook, server.PublishMode.CreateNew)
        request_body = m._adapter.request_history[0]._request.body
    assert re.search(rb'<workbook[^>]*bridgeRefreshEmbeddedFiles="true"', request_body)


def test_publish_bridge_refresh_embedded_files_requires_rest_3_30(server: TSC.Server) -> None:
    """Setting the opt-in against an older REST version raises before any request is made."""
    server.version = "3.29"
    with requests_mock.mock() as m:
        new_workbook = TSC.WorkbookItem(
            name="Sample",
            project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760",
            bridge_refresh_embedded_files=False,
        )
        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        with pytest.raises(EndpointUnavailableError, match="bridge_refresh_embedded_files"):
            server.workbooks.publish(new_workbook, sample_workbook, server.PublishMode.CreateNew)
        assert m.call_count == 0


def test_publish_revision_notes_requires_rest_3_30(server: TSC.Server) -> None:
    """Setting revision notes against an older REST version raises before any request is made."""
    server.version = "3.29"
    with requests_mock.mock() as m:
        new_workbook = TSC.WorkbookItem(
            name="Sample",
            project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760",
            revision_notes="Q4 targets",
        )
        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        with pytest.raises(EndpointUnavailableError, match="revision_notes"):
            server.workbooks.publish(new_workbook, sample_workbook, server.PublishMode.CreateNew)
        assert m.call_count == 0


def test_publish_revision_notes_on_rest_3_30(server: TSC.Server) -> None:
    """On 3.30 the version check passes and the notes reach the request body."""
    server.version = "3.30"
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=PUBLISH_XML.read_text())
        new_workbook = TSC.WorkbookItem(
            name="Sample",
            project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760",
            revision_notes="Q4 targets",
        )
        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        server.workbooks.publish(new_workbook, sample_workbook, server.PublishMode.CreateNew)
        assert b'revisionNotes="Q4 targets"' in m.last_request.body


def test_publish_without_bridge_refresh_embedded_files_needs_no_version_check(server: TSC.Server) -> None:
    """Leaving the opt-in unset must keep working on older REST versions."""
    server.version = "3.29"
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)
        new_workbook = TSC.WorkbookItem(name="Sample", project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760")
        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        server.workbooks.publish(new_workbook, sample_workbook, server.PublishMode.CreateNew)
        assert b"bridgeRefreshEmbeddedFiles" not in m._adapter.request_history[0]._request.body


def test_publish_a_packaged_file_object(server: TSC.Server) -> None:
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)

        new_workbook = TSC.WorkbookItem(
            name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760"
        )

        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")

        with open(sample_workbook, "rb") as fp:
            publish_mode = server.PublishMode.CreateNew

            new_workbook = server.workbooks.publish(new_workbook, fp, publish_mode)

    assert "a8076ca1-e9d8-495e-bae6-c684dbb55836" == new_workbook.id
    assert "RESTAPISample" == new_workbook.name
    assert "RESTAPISample_0" == new_workbook.content_url
    assert not new_workbook.show_tabs
    assert 1 == new_workbook.size
    assert "2016-08-18T18:33:24Z" == format_datetime(new_workbook.created_at)
    assert "2016-08-18T20:31:34Z" == format_datetime(new_workbook.updated_at)
    assert "ee8c6e70-43b6-11e6-af4f-f7b0d8e20760" == new_workbook.project_id
    assert "default" == new_workbook.project_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == new_workbook.owner_id
    assert "fe0b4e89-73f4-435e-952d-3a263fbfa56c" == new_workbook.views[0].id
    assert "GDP per capita" == new_workbook.views[0].name
    assert "RESTAPISample_0/sheets/GDPpercapita" == new_workbook.views[0].content_url


def test_publish_non_packeged_file_object(server: TSC.Server) -> None:
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)

        new_workbook = TSC.WorkbookItem(
            name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760"
        )

        sample_workbook = os.path.join(TEST_ASSET_DIR, "RESTAPISample.twb")

        with open(sample_workbook, "rb") as fp:
            publish_mode = server.PublishMode.CreateNew

            new_workbook = server.workbooks.publish(new_workbook, fp, publish_mode)

    assert "a8076ca1-e9d8-495e-bae6-c684dbb55836" == new_workbook.id
    assert "RESTAPISample" == new_workbook.name
    assert "RESTAPISample_0" == new_workbook.content_url
    assert not new_workbook.show_tabs
    assert 1 == new_workbook.size
    assert "2016-08-18T18:33:24Z" == format_datetime(new_workbook.created_at)
    assert "2016-08-18T20:31:34Z" == format_datetime(new_workbook.updated_at)
    assert "ee8c6e70-43b6-11e6-af4f-f7b0d8e20760" == new_workbook.project_id
    assert "default" == new_workbook.project_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == new_workbook.owner_id
    assert "fe0b4e89-73f4-435e-952d-3a263fbfa56c" == new_workbook.views[0].id
    assert "GDP per capita" == new_workbook.views[0].name
    assert "RESTAPISample_0/sheets/GDPpercapita" == new_workbook.views[0].content_url


def test_publish_path_object(server: TSC.Server) -> None:
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)

        new_workbook = TSC.WorkbookItem(
            name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760"
        )

        sample_workbook = Path(TEST_ASSET_DIR) / "SampleWB.twbx"
        publish_mode = server.PublishMode.CreateNew

        new_workbook = server.workbooks.publish(new_workbook, sample_workbook, publish_mode)

    assert "a8076ca1-e9d8-495e-bae6-c684dbb55836" == new_workbook.id
    assert "RESTAPISample" == new_workbook.name
    assert "RESTAPISample_0" == new_workbook.content_url
    assert not new_workbook.show_tabs
    assert 1 == new_workbook.size
    assert "2016-08-18T18:33:24Z" == format_datetime(new_workbook.created_at)
    assert "2016-08-18T20:31:34Z" == format_datetime(new_workbook.updated_at)
    assert "ee8c6e70-43b6-11e6-af4f-f7b0d8e20760" == new_workbook.project_id
    assert "default" == new_workbook.project_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == new_workbook.owner_id
    assert "fe0b4e89-73f4-435e-952d-3a263fbfa56c" == new_workbook.views[0].id
    assert "GDP per capita" == new_workbook.views[0].name
    assert "RESTAPISample_0/sheets/GDPpercapita" == new_workbook.views[0].content_url


def test_publish_with_hidden_views_on_workbook(server: TSC.Server) -> None:
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)

        new_workbook = TSC.WorkbookItem(
            name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760"
        )

        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        publish_mode = server.PublishMode.CreateNew

        new_workbook.hidden_views = ["GDP per capita"]
        new_workbook = server.workbooks.publish(new_workbook, sample_workbook, publish_mode)
        request_body = m._adapter.request_history[0]._request.body
        # order of attributes in xml is unspecified
        assert re.search(b'<views><view.*?hidden=\\"true\\".*?\\/><\\/views>', request_body)
        assert re.search(b'<views><view.*?name=\\"GDP per capita\\".*?\\/><\\/views>', request_body)


def test_publish_with_thumbnails_user_id(server: TSC.Server) -> None:
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)

        new_workbook = TSC.WorkbookItem(
            name="Sample",
            show_tabs=False,
            project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760",
            thumbnails_user_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20761",
        )

        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        publish_mode = server.PublishMode.CreateNew
        new_workbook = server.workbooks.publish(new_workbook, sample_workbook, publish_mode)
        request_body = m._adapter.request_history[0]._request.body
        # order of attributes in xml is unspecified
        assert re.search(b'thumbnailsUserId=\\"ee8c6e70-43b6-11e6-af4f-f7b0d8e20761\\"', request_body)


def test_publish_with_thumbnails_group_id(server: TSC.Server) -> None:
    response_xml = PUBLISH_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)

        new_workbook = TSC.WorkbookItem(
            name="Sample",
            show_tabs=False,
            project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760",
            thumbnails_group_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20762",
        )

        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        publish_mode = server.PublishMode.CreateNew
        new_workbook = server.workbooks.publish(new_workbook, sample_workbook, publish_mode)
        request_body = m._adapter.request_history[0]._request.body
        assert re.search(b'thumbnailsGroupId=\\"ee8c6e70-43b6-11e6-af4f-f7b0d8e20762\\"', request_body)


@pytest.mark.filterwarnings("ignore:'as_job' not available")
def test_publish_with_query_params(server: TSC.Server) -> None:
    response_xml = PUBLISH_ASYNC_XML.read_text()
    with requests_mock.mock() as m:
        m.post(server.workbooks.baseurl, text=response_xml)

        new_workbook = TSC.WorkbookItem(
            name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760"
        )

        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        publish_mode = server.PublishMode.CreateNew

        server.workbooks.publish(new_workbook, sample_workbook, publish_mode, as_job=True, skip_connection_check=True)

        request_query_params = m._adapter.request_history[0].qs
        assert "asjob" in request_query_params
        assert request_query_params["asjob"]
        assert "skipconnectioncheck" in request_query_params
        assert request_query_params["skipconnectioncheck"]


def test_publish_async(server: TSC.Server) -> None:
    server.version = "3.0"
    baseurl = server.workbooks.baseurl
    response_xml = PUBLISH_ASYNC_XML.read_text()
    with requests_mock.mock() as m:
        m.post(baseurl, text=response_xml)

        new_workbook = TSC.WorkbookItem(
            name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760"
        )

        sample_workbook = os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")
        publish_mode = server.PublishMode.CreateNew

        new_job = server.workbooks.publish(new_workbook, sample_workbook, publish_mode, as_job=True)

    assert "7c3d599e-949f-44c3-94a1-f30ba85757e4" == new_job.id
    assert "PublishWorkbook" == new_job.type
    assert "0" == new_job.progress
    assert "2018-06-29T23:22:32Z" == format_datetime(new_job.created_at)
    assert 1 == new_job.finish_code


def test_publish_invalid_file(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem("test", "ee8c6e70-43b6-11e6-af4f-f7b0d8e20760")
    with pytest.raises(IOError):
        server.workbooks.publish(new_workbook, ".", server.PublishMode.CreateNew)


def test_publish_invalid_file_type(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem("test", "ee8c6e70-43b6-11e6-af4f-f7b0d8e20760")
    with pytest.raises(ValueError):
        server.workbooks.publish(
            new_workbook, os.path.join(TEST_ASSET_DIR, "SampleDS.tds"), server.PublishMode.CreateNew
        )


def test_publish_unnamed_file_object(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem("test")

    with open(os.path.join(TEST_ASSET_DIR, "SampleWB.twbx"), "rb") as f:
        with pytest.raises(ValueError):
            server.workbooks.publish(new_workbook, f, server.PublishMode.CreateNew)


def test_publish_non_bytes_file_object(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem("test")

    with open(os.path.join(TEST_ASSET_DIR, "SampleWB.twbx")) as f:
        with pytest.raises(TypeError):
            server.workbooks.publish(new_workbook, f, server.PublishMode.CreateNew)


def test_publish_file_object_of_unknown_type_raises_exception(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem("test")
    with BytesIO() as file_object:
        file_object.write(bytes.fromhex("89504E470D0A1A0A"))
        file_object.seek(0)
        with pytest.raises(ValueError):
            server.workbooks.publish(new_workbook, file_object, server.PublishMode.CreateNew)


def test_publish_sends_encrypt_extracts_when_set(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem(name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760")
    omitted = RequestFactory.Workbook._generate_xml(new_workbook)
    assert "encryptExtracts" not in fromstring(omitted).find("workbook").attrib

    new_workbook.encrypt_extracts = True
    encrypted = RequestFactory.Workbook._generate_xml(new_workbook)
    assert fromstring(encrypted).find("workbook").get("encryptExtracts") == "true"

    new_workbook.encrypt_extracts = False
    plain = RequestFactory.Workbook._generate_xml(new_workbook)
    assert fromstring(plain).find("workbook").get("encryptExtracts") == "false"

    new_workbook.encrypt_extracts = None
    cleared = RequestFactory.Workbook._generate_xml(new_workbook)
    assert "encryptExtracts" not in fromstring(cleared).find("workbook").attrib

    with pytest.raises(ValueError):
        new_workbook.encrypt_extracts = "true"  # type: ignore[assignment]


def test_publish_does_not_send_encrypt_extracts_read_from_the_server(server: TSC.Server) -> None:
    response = """
    <tsResponse xmlns="http://tableau.com/api">
      <workbook id="wb-1" name="Sample" encryptExtracts="true">
        <project id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760"/>
      </workbook>
    </tsResponse>
    """
    fetched = TSC.WorkbookItem.from_response(response, server.namespace)[0]
    assert fetched.encrypt_extracts is True
    omitted = RequestFactory.Workbook._generate_xml(fetched)
    assert "encryptExtracts" not in fromstring(omitted).find("workbook").attrib

    fetched.encrypt_extracts = False
    chosen = RequestFactory.Workbook._generate_xml(fetched)
    assert fromstring(chosen).find("workbook").get("encryptExtracts") == "false"


def test_publish_multi_connection(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem(name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760")
    connection1 = TSC.ConnectionItem()
    connection1.server_address = "mysql.test.com"
    connection1.connection_credentials = TSC.ConnectionCredentials("test", "secret", True)
    connection2 = TSC.ConnectionItem()
    connection2.server_address = "pgsql.test.com"
    connection2.connection_credentials = TSC.ConnectionCredentials("test", "secret", True)

    response = RequestFactory.Workbook._generate_xml(new_workbook, connections=[connection1, connection2])
    # Can't use ConnectionItem parser due to xml namespace problems
    connection_results = fromstring(response).findall(".//connection")

    assert connection_results[0].get("serverAddress", None) == "mysql.test.com"
    assert connection_results[0].find("connectionCredentials").get("name", None) == "test"
    assert connection_results[1].get("serverAddress", None) == "pgsql.test.com"
    assert connection_results[1].find("connectionCredentials").get("password", None) == "secret"


def test_publish_multi_connection_flat(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem(name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760")
    connection1 = TSC.ConnectionItem()
    connection1.server_address = "mysql.test.com"
    connection1.username = "test"
    connection1.password = "secret"
    connection1.embed_password = True
    connection2 = TSC.ConnectionItem()
    connection2.server_address = "pgsql.test.com"
    connection2.username = "test"
    connection2.password = "secret"
    connection2.embed_password = True

    response = RequestFactory.Workbook._generate_xml(new_workbook, connections=[connection1, connection2])
    # Can't use ConnectionItem parser due to xml namespace problems
    connection_results = fromstring(response).findall(".//connection")

    assert connection_results[0].get("serverAddress", None) == "mysql.test.com"
    assert connection_results[0].find("connectionCredentials").get("name", None) == "test"
    assert connection_results[1].get("serverAddress", None) == "pgsql.test.com"
    assert connection_results[1].find("connectionCredentials").get("password", None) == "secret"


def test_publish_connection_password_without_a_name(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem(name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760")
    named = TSC.ConnectionItem()
    named.server_address = "sql.test.com"
    named.connection_credentials = TSC.ConnectionCredentials(None, "secret", True)
    unnamed = TSC.ConnectionItem()
    unnamed.server_address = "sql.test.com"
    unnamed.password = "secret"
    unnamed.embed_password = True

    for connection in (named, unnamed):
        response = RequestFactory.Workbook._generate_xml(new_workbook, connections=[connection])
        credentials = fromstring(response).find(".//connectionCredentials")
        assert credentials is not None
        assert "name" not in credentials.attrib
        assert credentials.get("password") == "secret"
        assert credentials.get("embed") == "true"

    blank = TSC.ConnectionItem()
    blank.server_address = "sql.test.com"
    blank.connection_credentials = TSC.ConnectionCredentials("", "secret", True)
    response = RequestFactory.Workbook._generate_xml(new_workbook, connections=[blank])
    credentials = fromstring(response).find(".//connectionCredentials")
    assert credentials is not None
    assert credentials.get("name") == ""


def test_publish_connection_credentials_require_a_password(server: TSC.Server) -> None:
    new_workbook = TSC.WorkbookItem(name="Sample", show_tabs=False, project_id="ee8c6e70-43b6-11e6-af4f-f7b0d8e20760")
    connection = TSC.ConnectionItem()
    connection.server_address = "sql.test.com"
    connection.connection_credentials = TSC.ConnectionCredentials("test", None, True)

    with pytest.raises(ValueError, match="must have a password"):
        RequestFactory.Workbook._generate_xml(new_workbook, connections=[connection])


def test_synchronous_publish_timeout_error(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.register_uri("POST", server.workbooks.baseurl, status_code=504)

        new_workbook = TSC.WorkbookItem(project_id="")
        publish_mode = server.PublishMode.CreateNew

        with pytest.raises(InternalServerError, match="Please use asynchronous publishing to avoid timeouts"):
            server.workbooks.publish(new_workbook, TEST_ASSET_DIR / "SampleWB.twbx", publish_mode)


def test_async_publish_timeout_error(server: TSC.Server) -> None:
    server.version = "3.0"

    with requests_mock.mock() as m:
        m.register_uri("POST", server.workbooks.baseurl, status_code=504)

        new_workbook = TSC.WorkbookItem(project_id="")
        publish_mode = server.PublishMode.CreateNew

        with pytest.raises(InternalServerError, match="TSC_CHUNK_SIZE_MB"):
            server.workbooks.publish(new_workbook, TEST_ASSET_DIR / "SampleWB.twbx", publish_mode, as_job=True)


def test_delete_extracts_all(server: TSC.Server) -> None:
    server.version = "3.10"

    response_xml = PUBLISH_ASYNC_XML.read_text()
    with requests_mock.mock() as m:
        m.post(
            server.workbooks.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d42/deleteExtract",
            status_code=200,
            text=response_xml,
        )
        server.workbooks.delete_extract("3cc6cd06-89ce-4fdc-b935-5294135d6d42")


def test_create_extracts_all(server: TSC.Server) -> None:
    server.version = "3.10"

    response_xml = PUBLISH_ASYNC_XML.read_text()
    with requests_mock.mock() as m:
        m.post(
            server.workbooks.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d42/createExtract",
            status_code=200,
            text=response_xml,
        )
        server.workbooks.create_extract("3cc6cd06-89ce-4fdc-b935-5294135d6d42")


def test_create_extracts_one(server: TSC.Server) -> None:
    server.version = "3.10"

    datasource = TSC.DatasourceItem("test")
    datasource._id = "1f951daf-4061-451a-9df1-69a8062664f2"

    response_xml = PUBLISH_ASYNC_XML.read_text()
    with requests_mock.mock() as m:
        m.post(
            server.workbooks.baseurl + "/3cc6cd06-89ce-4fdc-b935-5294135d6d42/createExtract",
            status_code=200,
            text=response_xml,
        )
        server.workbooks.create_extract("3cc6cd06-89ce-4fdc-b935-5294135d6d42", False, datasource)


def test_revisions(server: TSC.Server) -> None:
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"

    response_xml = REVISION_XML.read_text()
    with requests_mock.mock() as m:
        m.get(f"{server.workbooks.baseurl}/{workbook.id}/revisions", text=response_xml)
        server.workbooks.populate_revisions(workbook)
        revisions = workbook.revisions

    assert len(revisions) == 3
    assert "2016-07-26T20:34:56Z" == format_datetime(revisions[0].created_at)
    assert "2016-07-27T20:34:56Z" == format_datetime(revisions[1].created_at)
    assert "2016-07-28T20:34:56Z" == format_datetime(revisions[2].created_at)

    assert not revisions[0].deleted
    assert not revisions[0].current
    assert not revisions[1].deleted
    assert not revisions[1].current
    assert not revisions[2].deleted
    assert revisions[2].current

    assert "Cassie" == revisions[0].user_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == revisions[0].user_id
    assert revisions[1].user_name is None
    assert revisions[1].user_id is None
    assert "Cassie" == revisions[2].user_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == revisions[2].user_id

    assert "Initial publish" == revisions[0].notes
    assert revisions[1].notes is None
    assert 'Fixed "Profit & Loss" totals' == revisions[2].notes


def test_get_revision_metadata(server: TSC.Server) -> None:
    server.version = "3.30"
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"

    with requests_mock.mock() as m:
        m.get(
            f"{server.workbooks.baseurl}/{workbook.id}/revisions/3/metadata",
            text=REVISION_METADATA_XML.read_text(),
        )
        revision = server.workbooks.get_revision_metadata(workbook, "3")

    assert "3" == revision.revision_number
    assert "Fixed the profit calculation" == revision.notes
    assert "notes=Fixed the profit calculation" in repr(revision)
    assert revision.current
    assert not revision.deleted
    assert "2026-11-02T09:15:00Z" == format_datetime(revision.created_at)
    assert "Cassie" == revision.user_name
    assert "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7" == revision.user_id
    assert workbook.id == revision.resource_id
    assert "test" == revision.resource_name


def test_get_revision_metadata_before_3_30(server: TSC.Server) -> None:
    server.version = "3.29"
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"

    with requests_mock.mock() as m:
        with pytest.raises(EndpointUnavailableError):
            server.workbooks.get_revision_metadata(workbook, "3")
        assert not m.called


def test_get_revision_metadata_missing_id(server: TSC.Server) -> None:
    server.version = "3.30"
    workbook = TSC.WorkbookItem("project", "test")

    with pytest.raises(TSC.MissingRequiredFieldError):
        server.workbooks.get_revision_metadata(workbook, "3")


def test_get_revision_metadata_empty_response(server: TSC.Server) -> None:
    server.version = "3.30"
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"

    with requests_mock.mock() as m:
        m.get(
            f"{server.workbooks.baseurl}/{workbook.id}/revisions/3/metadata",
            text='<tsResponse xmlns="http://tableau.com/api"><revisions /></tsResponse>',
        )
        with pytest.raises(ValueError, match="No revision found in response"):
            server.workbooks.get_revision_metadata(workbook, "3")


def test_delete_revision(server: TSC.Server) -> None:
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"

    with requests_mock.mock() as m:
        m.delete(f"{server.workbooks.baseurl}/{workbook.id}/revisions/3")
        server.workbooks.delete_revision(workbook.id, "3")


def test_update_revision_metadata(server) -> None:
    server.version = "3.30"
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"

    with requests_mock.mock() as m:
        m.patch(f"{server.workbooks.baseurl}/{workbook.id}/revisions/3/metadata", status_code=204)
        server.workbooks.update_revision_metadata(workbook, "3", "Rolled back bad filter")

    assert m.last_request.json() == {"notes": "Rolled back bad filter"}
    assert m.last_request.headers["Content-Type"] == "application/json"


def test_download_revision(server: TSC.Server) -> None:
    with requests_mock.mock() as m, tempfile.TemporaryDirectory() as td:
        m.get(
            server.workbooks.baseurl + "/9dbd2263-16b5-46e1-9c43-a76bb8ab65fb/revisions/3/content",
            headers={"Content-Disposition": 'name="tableau_datasource"; filename="Sample datasource.tds"'},
        )
        file_path = server.workbooks.download_revision("9dbd2263-16b5-46e1-9c43-a76bb8ab65fb", "3", td)
        assert os.path.exists(file_path)


def test_bad_download_response(server: TSC.Server) -> None:
    with requests_mock.mock() as m, tempfile.TemporaryDirectory() as td:
        m.get(
            server.workbooks.baseurl + "/9dbd2263-16b5-46e1-9c43-a76bb8ab65fb/content",
            headers={"Content-Disposition": '''name="tableau_workbook"; filename*=UTF-8''"Sample workbook.twb"'''},
        )
        file_path = server.workbooks.download("9dbd2263-16b5-46e1-9c43-a76bb8ab65fb", td)
        assert os.path.exists(file_path)


def test_odata_connection(server: TSC.Server) -> None:
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"
    connection = TSC.ConnectionItem()
    url = "https://odata.website.com/TestODataEndpoint"
    connection.server_address = url
    connection._connection_type = "odata"
    connection._id = "17376070-64d1-4d17-acb4-a56e4b5b1768"

    creds = TSC.ConnectionCredentials("", "", True)
    connection.connection_credentials = creds
    response_xml = ODATA_XML.read_text()

    with requests_mock.mock() as m:
        m.put(f"{server.workbooks.baseurl}/{workbook.id}/connections/{connection.id}", text=response_xml)
        server.workbooks.update_connection(workbook, connection)

        history = m.request_history

    request = history[0]
    xml = fromstring(request.body)
    xml_connection = xml.find(".//connection")

    assert xml_connection is not None
    assert xml_connection.get("serverAddress") == url


@pytest.mark.parametrize(
    "workgroup_auth_mode, service_account, expected_mode, expected_sa",
    [
        (TSC.ConnectionItem.WorkgroupAuthMode.WIF, None, "workload-identity-federation", None),
        (
            TSC.ConnectionItem.WorkgroupAuthMode.WIF_IMPERSONATION,
            "sa@proj.iam.gserviceaccount.com",
            "workload-identity-federation-impersonation",
            "sa@proj.iam.gserviceaccount.com",
        ),
    ],
    ids=["direct", "impersonation"],
)
def test_update_connection_wif(
    server: TSC.Server,
    workgroup_auth_mode: str,
    service_account: str | None,
    expected_mode: str,
    expected_sa: str | None,
) -> None:
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"
    connection = TSC.ConnectionItem()
    connection._id = "17376070-64d1-4d17-acb4-a56e4b5b1768"
    connection.workgroup_auth_mode = workgroup_auth_mode
    if service_account is not None:
        connection.auth_federation_service_account = service_account
    response_xml = UPDATE_CONNECTION_WIF_XML.read_text()

    with requests_mock.mock() as m:
        m.put(f"{server.workbooks.baseurl}/{workbook.id}/connections/{connection.id}", text=response_xml)
        server.workbooks.update_connection(workbook, connection)

        request = m.request_history[0]

    xml_connection = fromstring(request.body).find(".//connection")
    assert xml_connection is not None
    assert xml_connection.get("workgroupAuthMode") == expected_mode
    assert xml_connection.get("authFederationServiceAccount") == expected_sa


def test_update_connection_wif_switch_from_oauth(server: TSC.Server) -> None:
    """OAuth -> WIF: WIF attrs ride alongside the existing auth_type."""
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"
    connection = TSC.ConnectionItem()
    connection._id = "17376070-64d1-4d17-acb4-a56e4b5b1768"
    connection.auth_type = "oauth"
    connection.workgroup_auth_mode = TSC.ConnectionItem.WorkgroupAuthMode.WIF_IMPERSONATION
    connection.auth_federation_service_account = "sa@proj.iam.gserviceaccount.com"
    response_xml = UPDATE_CONNECTION_WIF_XML.read_text()

    with requests_mock.mock() as m:
        m.put(f"{server.workbooks.baseurl}/{workbook.id}/connections/{connection.id}", text=response_xml)
        server.workbooks.update_connection(workbook, connection)

        request = m.request_history[0]

    xml_connection = fromstring(request.body).find(".//connection")
    assert xml_connection is not None
    assert xml_connection.get("authenticationType") == "oauth"
    assert xml_connection.get("workgroupAuthMode") == "workload-identity-federation-impersonation"
    assert xml_connection.get("authFederationServiceAccount") == "sa@proj.iam.gserviceaccount.com"


def test_update_connection_wif_cleared_fields_omit_attrs(server: TSC.Server) -> None:
    """With WIF fields unset, the request omits both WIF attributes.

    Reverting an existing WIF connection to OAuth is a server-side decision
    (REST reference: resend workgroupAuthMode on every WIF update); TSC
    simply does not emit the attribute when the ConnectionItem field is
    unset.
    """
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"
    connection = TSC.ConnectionItem()
    connection._id = "17376070-64d1-4d17-acb4-a56e4b5b1768"
    connection.auth_type = "oauth"
    response_xml = UPDATE_CONNECTION_WIF_XML.read_text()

    with requests_mock.mock() as m:
        m.put(f"{server.workbooks.baseurl}/{workbook.id}/connections/{connection.id}", text=response_xml)
        server.workbooks.update_connection(workbook, connection)

        request = m.request_history[0]

    xml_connection = fromstring(request.body).find(".//connection")
    assert xml_connection is not None
    assert xml_connection.get("authenticationType") == "oauth"
    assert xml_connection.get("workgroupAuthMode") is None
    assert xml_connection.get("authFederationServiceAccount") is None


def test_update_connection_wif_service_account_without_mode(server: TSC.Server) -> None:
    """TSC is permissive: a lone service account emits as-is and the server rejects it."""
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"
    connection = TSC.ConnectionItem()
    connection._id = "17376070-64d1-4d17-acb4-a56e4b5b1768"
    connection.auth_federation_service_account = "sa@proj.iam.gserviceaccount.com"
    response_xml = UPDATE_CONNECTION_WIF_XML.read_text()

    with requests_mock.mock() as m:
        m.put(f"{server.workbooks.baseurl}/{workbook.id}/connections/{connection.id}", text=response_xml)
        server.workbooks.update_connection(workbook, connection)

        request = m.request_history[0]

    xml_connection = fromstring(request.body).find(".//connection")
    assert xml_connection is not None
    assert xml_connection.get("workgroupAuthMode") is None
    assert xml_connection.get("authFederationServiceAccount") == "sa@proj.iam.gserviceaccount.com"


def test_update_connection_wif_from_response(server: TSC.Server) -> None:
    """If/when the server echoes WIF attrs, ConnectionItem.from_response surfaces them."""
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"
    connection = TSC.ConnectionItem()
    connection._id = "17376070-64d1-4d17-acb4-a56e4b5b1768"
    response_xml = UPDATE_CONNECTION_WIF_XML.read_text()

    with requests_mock.mock() as m:
        m.put(f"{server.workbooks.baseurl}/{workbook.id}/connections/{connection.id}", text=response_xml)
        updated = server.workbooks.update_connection(workbook, connection)

    assert updated is not None
    assert updated.workgroup_auth_mode == "workload-identity-federation"
    assert updated.auth_federation_service_account is None


def test_update_connection_wif_from_response_absent(server: TSC.Server) -> None:
    """Older servers (REST < 3.30) don't echo WIF attrs; from_response parses them as None."""
    workbook = TSC.WorkbookItem("project", "test")
    workbook._id = "06b944d2-959d-4604-9305-12323c95e70e"
    connection = TSC.ConnectionItem()
    connection._id = "17376070-64d1-4d17-acb4-a56e4b5b1768"
    response_xml = ODATA_XML.read_text()

    with requests_mock.mock() as m:
        m.put(f"{server.workbooks.baseurl}/{workbook.id}/connections/{connection.id}", text=response_xml)
        updated = server.workbooks.update_connection(workbook, connection)

    assert updated is not None
    assert updated.workgroup_auth_mode is None
    assert updated.auth_federation_service_account is None


@pytest.mark.parametrize(
    "workgroup_auth_mode, service_account, expected_mode, expected_sa",
    [
        (TSC.ConnectionItem.WorkgroupAuthMode.WIF, None, "workload-identity-federation", None),
        (
            TSC.ConnectionItem.WorkgroupAuthMode.WIF_IMPERSONATION,
            "sa@proj.iam.gserviceaccount.com",
            "workload-identity-federation-impersonation",
            "sa@proj.iam.gserviceaccount.com",
        ),
    ],
    ids=["direct", "impersonation"],
)
def test_update_workbook_connections_wif(
    server: TSC.Server,
    workgroup_auth_mode: str,
    service_account: str | None,
    expected_mode: str,
    expected_sa: str | None,
) -> None:
    """Bulk update_connections forwards WIF kwargs onto the single <connection> payload."""
    response_xml = UPDATE_CONNECTIONS_XML.read_text()

    with requests_mock.Mocker() as m:
        workbook_id = "1a2b3c4d-5e6f-7a8b-9c0d-112233445566"
        connection_luids = ["abc12345-def6-7890-gh12-ijklmnopqrst", "1234abcd-5678-efgh-ijkl-0987654321mn"]

        workbook = TSC.WorkbookItem(workbook_id)
        workbook._id = workbook_id
        server.version = "3.26"
        m.put(
            "http://test/api/3.26/sites/dad65087-b08b-4603-af4e-2887b8aafc67/workbooks/1a2b3c4d-5e6f-7a8b-9c0d-112233445566/connections",
            text=response_xml,
        )

        server.workbooks.update_connections(
            workbook_item=workbook,
            connection_luids=connection_luids,
            workgroup_auth_mode=workgroup_auth_mode,
            auth_federation_service_account=service_account,
        )

        request = m.request_history[0]

    xml_connection = fromstring(request.body).find(".//connection")
    assert xml_connection is not None
    assert xml_connection.get("workgroupAuthMode") == expected_mode
    assert xml_connection.get("authFederationServiceAccount") == expected_sa


def test_update_workbook_connections(server: TSC.Server) -> None:
    populate_xml = POPULATE_CONNECTIONS_XML.read_text()
    response_xml = UPDATE_CONNECTIONS_XML.read_text()

    with requests_mock.Mocker() as m:
        workbook_id = "1a2b3c4d-5e6f-7a8b-9c0d-112233445566"
        connection_luids = ["abc12345-def6-7890-gh12-ijklmnopqrst", "1234abcd-5678-efgh-ijkl-0987654321mn"]

        workbook = TSC.WorkbookItem(workbook_id)
        workbook._id = workbook_id
        server.version = "3.26"
        url = f"{server.baseurl}/{workbook_id}/connections"
        m.get(
            "http://test/api/3.26/sites/dad65087-b08b-4603-af4e-2887b8aafc67/workbooks/1a2b3c4d-5e6f-7a8b-9c0d-112233445566/connections",
            text=populate_xml,
        )
        m.put(
            "http://test/api/3.26/sites/dad65087-b08b-4603-af4e-2887b8aafc67/workbooks/1a2b3c4d-5e6f-7a8b-9c0d-112233445566/connections",
            text=response_xml,
        )

        connection_items = server.workbooks.update_connections(
            workbook_item=workbook,
            connection_luids=connection_luids,
            authentication_type="AD Service Principal",
            username="svc-client",
            password="secret-token",
            embed_password=True,
        )
        updated_ids = [conn.id for conn in connection_items]

        assert updated_ids == connection_luids
        assert "AD Service Principal" == connection_items[0].auth_type


def test_update_workbook_connections_without_auth_type(server: TSC.Server) -> None:
    """Test that update_connections works when authentication_type is not provided."""
    populate_xml = POPULATE_CONNECTIONS_XML.read_text()
    response_xml = UPDATE_CONNECTIONS_NO_AUTH_XML.read_text()

    with requests_mock.Mocker() as m:
        workbook_id = "1a2b3c4d-5e6f-7a8b-9c0d-112233445566"
        connection_luids = ["abc12345-def6-7890-gh12-ijklmnopqrst", "1234abcd-5678-efgh-ijkl-0987654321mn"]

        workbook = TSC.WorkbookItem(workbook_id)
        workbook._id = workbook_id
        server.version = "3.26"
        url = f"{server.baseurl}/{workbook_id}/connections"
        m.get(
            "http://test/api/3.26/sites/dad65087-b08b-4603-af4e-2887b8aafc67/workbooks/1a2b3c4d-5e6f-7a8b-9c0d-112233445566/connections",
            text=populate_xml,
        )
        m.put(
            "http://test/api/3.26/sites/dad65087-b08b-4603-af4e-2887b8aafc67/workbooks/1a2b3c4d-5e6f-7a8b-9c0d-112233445566/connections",
            text=response_xml,
        )

        # Update connections without specifying authentication_type
        connection_items = server.workbooks.update_connections(
            workbook_item=workbook,
            connection_luids=connection_luids,
            username="user1",
            embed_password=True,
        )
        updated_ids = [conn.id for conn in connection_items]

        assert updated_ids == connection_luids
        # Verify that the auth type from the response is preserved (UsernamePassword)
        assert connection_items[0].auth_type == "UsernamePassword"


def test_get_workbook_all_fields(server: TSC.Server) -> None:
    server.version = "3.21"
    baseurl = server.workbooks.baseurl

    response = GET_XML_ALL_FIELDS.read_text()

    ro = TSC.RequestOptions()
    ro.all_fields = True

    with requests_mock.mock() as m:
        m.get(f"{baseurl}?fields=_all_", text=response)
        workbooks, _ = server.workbooks.get(req_options=ro)

    assert workbooks[0].id == "9df3e2d1-070e-497a-9578-8cc557ced9df"
    assert workbooks[0].name == "Superstore"
    assert workbooks[0].content_url == "Superstore"
    assert workbooks[0].webpage_url == "https://10ax.online.tableau.com/#/site/exampledev/workbooks/265605"
    assert workbooks[0].show_tabs
    assert workbooks[0].size == 2
    assert workbooks[0].created_at == parse_datetime("2024-02-14T04:42:09Z")
    assert workbooks[0].updated_at == parse_datetime("2024-02-14T04:42:10Z")
    assert workbooks[0].sheet_count == 9
    assert not workbooks[0].has_extracts
    assert not workbooks[0].encrypt_extracts
    assert workbooks[0].default_view_id == "2bdcd787-dcc6-4a5d-bc61-2846f1ef4534"
    assert workbooks[0].share_description == "Superstore"
    assert workbooks[0].last_published_at == parse_datetime("2024-02-14T04:42:09Z")
    assert isinstance(workbooks[0].project, TSC.ProjectItem)
    assert workbooks[0].project.id == "669ca36b-492e-4ccf-bca1-3614fe6a9d7a"
    assert workbooks[0].project.name == "Samples"
    assert workbooks[0].project.description == "This project includes automatically uploaded samples."
    assert isinstance(workbooks[0].location, TSC.LocationItem)
    assert workbooks[0].location.id == "669ca36b-492e-4ccf-bca1-3614fe6a9d7a"
    assert workbooks[0].location.type == "Project"
    assert workbooks[0].location.name == "Samples"
    assert isinstance(workbooks[0].owner, TSC.UserItem)
    assert workbooks[0].owner.email == "bob@example.com"
    assert workbooks[0].owner.fullname == "Bob Smith"
    assert workbooks[0].owner.id == "ee8bc9ca-77fe-4ae0-8093-cf77f0ee67a9"
    assert workbooks[0].owner.last_login == parse_datetime("2025-02-04T06:39:20Z")
    assert workbooks[0].owner.name == "bob@example.com"
    assert workbooks[0].owner.site_role == "SiteAdministratorCreator"
    assert workbooks[1].id == "6693cb26-9507-4174-ad3e-9de81a18c971"
    assert workbooks[1].name == "World Indicators"
    assert workbooks[1].content_url == "WorldIndicators"
    assert workbooks[1].webpage_url == "https://10ax.online.tableau.com/#/site/exampledev/workbooks/265606"
    assert workbooks[1].show_tabs
    assert workbooks[1].size == 1
    assert workbooks[1].created_at == parse_datetime("2024-02-14T04:42:11Z")
    assert workbooks[1].updated_at == parse_datetime("2024-02-14T04:42:12Z")
    assert workbooks[1].sheet_count == 8
    assert not workbooks[1].has_extracts
    assert not workbooks[1].encrypt_extracts
    assert workbooks[1].default_view_id == "3d10dbcf-a206-47c7-91ba-ebab3ab33d7c"
    assert workbooks[1].share_description == "World Indicators"
    assert workbooks[1].last_published_at == parse_datetime("2024-02-14T04:42:11Z")
    assert isinstance(workbooks[1].project, TSC.ProjectItem)
    assert workbooks[1].project.id == "669ca36b-492e-4ccf-bca1-3614fe6a9d7a"
    assert workbooks[1].project.name == "Samples"
    assert workbooks[1].project.description == "This project includes automatically uploaded samples."
    assert isinstance(workbooks[1].location, TSC.LocationItem)
    assert workbooks[1].location.id == "669ca36b-492e-4ccf-bca1-3614fe6a9d7a"
    assert workbooks[1].location.type == "Project"
    assert workbooks[1].location.name == "Samples"
    assert isinstance(workbooks[1].owner, TSC.UserItem)
    assert workbooks[1].owner.email == "bob@example.com"
    assert workbooks[1].owner.fullname == "Bob Smith"
    assert workbooks[1].owner.id == "ee8bc9ca-77fe-4ae0-8093-cf77f0ee67a9"
    assert workbooks[1].owner.last_login == parse_datetime("2025-02-04T06:39:20Z")
    assert workbooks[1].owner.name == "bob@example.com"
    assert workbooks[1].owner.site_role == "SiteAdministratorCreator"
    assert workbooks[2].id == "dbc0f162-909f-4edf-8392-0d12a80af955"
    assert workbooks[2].name == "Superstore"
    assert workbooks[2].description == "This is a superstore workbook"
    assert workbooks[2].content_url == "Superstore_17078880698360"
    assert workbooks[2].webpage_url == "https://10ax.online.tableau.com/#/site/exampledev/workbooks/265621"
    assert not workbooks[2].show_tabs
    assert workbooks[2].size == 1
    assert workbooks[2].created_at == parse_datetime("2024-02-14T05:21:09Z")
    assert workbooks[2].updated_at == parse_datetime("2024-07-02T02:19:59Z")
    assert workbooks[2].sheet_count == 7
    assert workbooks[2].has_extracts
    assert not workbooks[2].encrypt_extracts
    assert workbooks[2].default_view_id == "8c4b1d3e-3f31-4d2a-8b9f-492b92f27987"
    assert workbooks[2].share_description == "Superstore"
    assert workbooks[2].last_published_at == parse_datetime("2024-07-02T02:19:58Z")
    assert isinstance(workbooks[2].project, TSC.ProjectItem)
    assert workbooks[2].project.id == "9836791c-9468-40f0-b7f3-d10b9562a046"
    assert workbooks[2].project.name == "default"
    assert workbooks[2].project.description == "The default project that was automatically created by Tableau."
    assert isinstance(workbooks[2].location, TSC.LocationItem)
    assert workbooks[2].location.id == "9836791c-9468-40f0-b7f3-d10b9562a046"
    assert workbooks[2].location.type == "Project"
    assert workbooks[2].location.name == "default"
    assert isinstance(workbooks[2].owner, TSC.UserItem)
    assert workbooks[2].owner.email == "bob@example.com"
    assert workbooks[2].owner.fullname == "Bob Smith"
    assert workbooks[2].owner.id == "ee8bc9ca-77fe-4ae0-8093-cf77f0ee67a9"
    assert workbooks[2].owner.last_login == parse_datetime("2025-02-04T06:39:20Z")
    assert workbooks[2].owner.name == "bob@example.com"
    assert workbooks[2].owner.site_role == "SiteAdministratorCreator"


WB_ID = "1f951daf-4061-451a-9df1-69a8062664f2"


def _mock_default_download(m, server: TSC.Server, filename: str) -> None:
    m.get(
        server.workbooks.baseurl + f"/{WB_ID}/content",
        headers={"Content-Disposition": f'name="tableau_workbook"; filename="{filename}"'},
        content=b"new content",
    )


def test_download_default_name_strips_relative_path(server: TSC.Server, tmp_path: Path, monkeypatch) -> None:
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    monkeypatch.chdir(work_dir)
    with requests_mock.mock() as m:
        _mock_default_download(m, server, "../x.twbx")
        file_path = server.workbooks.download(WB_ID)
    assert file_path == str(work_dir / "x.twbx")
    assert not (tmp_path / "x.twbx").exists()


def test_download_default_name_strips_absolute_path(server: TSC.Server, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "elsewhere" / "abs.twbx"
    with requests_mock.mock() as m:
        _mock_default_download(m, server, target.as_posix())
        file_path = server.workbooks.download(WB_ID)
    assert file_path == str(tmp_path / "abs.twbx")
    assert not target.exists()


def test_download_default_name_does_not_overwrite(server: TSC.Server, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    existing = tmp_path / "RESTAPISample.twbx"
    existing.write_bytes(b"original")
    with requests_mock.mock() as m:
        _mock_default_download(m, server, "RESTAPISample.twbx")
        file_path = server.workbooks.download(WB_ID)
    assert existing.read_bytes() == b"original"
    assert file_path == str(tmp_path / "RESTAPISample (1).twbx")
    assert Path(file_path).read_bytes() == b"new content"


def test_download_default_name_replaces_unexpected_extension(server: TSC.Server, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    with requests_mock.mock() as m:
        _mock_default_download(m, server, "sitecustomize.py")
        file_path = server.workbooks.download(WB_ID)
    assert file_path == str(tmp_path / "sitecustomize.twbx")
    assert not (tmp_path / "sitecustomize.py").exists()


def test_download_default_name_drops_leading_dots(server: TSC.Server, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    with requests_mock.mock() as m:
        _mock_default_download(m, server, ".env")
        file_path = server.workbooks.download(WB_ID)
    assert file_path == str(tmp_path / "env.twbx")


def test_download_explicit_filepath_still_overwrites(server: TSC.Server, tmp_path: Path) -> None:
    target = tmp_path / "out.twbx"
    target.write_bytes(b"original")
    with requests_mock.mock() as m:
        _mock_default_download(m, server, "RESTAPISample.twbx")
        file_path = server.workbooks.download(WB_ID, filepath=str(tmp_path / "out"))
    assert file_path == str(target)
    assert target.read_bytes() == b"new content"
