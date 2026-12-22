import re

import tableauserverclient as TSC
import tableauserverclient.server.request_factory as TSC_RF
from tableauserverclient import DatasourceItem


def test_generate_xml():
    datasource_item: TSC.DatasourceItem = TSC.DatasourceItem("name")
    datasource_item.name = "a ds"
    datasource_item.description = "described"
    datasource_item.use_remote_query_agent = False
    datasource_item.ask_data_enablement = DatasourceItem.AskDataEnablement.Enabled
    datasource_item.project_id = "testval"
    TSC_RF.RequestFactory.Datasource._generate_xml(datasource_item)


def test_generate_xml_revision_notes() -> None:
    datasource_item = TSC.DatasourceItem("project_id", "name")
    datasource_item.revision_notes = "Q4 targets"
    request = TSC_RF.RequestFactory.Datasource._generate_xml(datasource_item)
    assert re.search(rb'<datasource[^>]*revisionNotes="Q4 targets"', request)


def test_generate_xml_omits_revision_notes_when_unset() -> None:
    datasource_item = TSC.DatasourceItem("project_id", "name")
    request = TSC_RF.RequestFactory.Datasource._generate_xml(datasource_item)
    assert b"revisionNotes" not in request
