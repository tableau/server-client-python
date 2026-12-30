"""Guard that types.py public exports don't silently regress."""

import typing

import tableauserverclient as TSC
from tableauserverclient import types as tsc_types
from tableauserverclient.server.endpoint.custom_views_endpoint import io_types_r as custom_views_io_types_r
from tableauserverclient.server.endpoint.datasources_endpoint import io_types_r as datasources_io_types_r
from tableauserverclient.server.endpoint.flows_endpoint import io_types_r as flows_io_types_r
from tableauserverclient.server.endpoint.workbooks_endpoint import io_types_r as workbooks_io_types_r


def test_types_are_top_level_importable():
    for name in (
        "HyperAction",
        "HyperActionCondition",
        "HyperActionRow",
        "HyperActionTable",
        "FilePath",
        "FileObject",
        "FileObjectR",
        "FileObjectW",
        "PathOrFile",
        "PathOrFileR",
        "PathOrFileW",
        "AddResponse",
        "HasIdpConfigurationID",
        "IDPAttributes",
        "IDPProperty",
    ):
        assert hasattr(TSC, name), f"missing {name}"
        assert name in TSC.__all__, f"{name} not in __all__"


def test_add_response_shape():
    # namedtuple contract that samples/users depend on
    assert TSC.AddResponse._fields == ("result", "error", "warnings", "task_created")


def test_file_object_matches_runtime_checked_types():
    # Endpoints accept file objects with isinstance(file, io_types_r), so the alias
    # must not claim support for other binary streams.
    runtime_types = [
        set(custom_views_io_types_r),
        set(datasources_io_types_r),
        set(flows_io_types_r),
        set(workbooks_io_types_r),
    ]
    assert all(types == runtime_types[0] for types in runtime_types)
    assert set(typing.get_args(tsc_types.FileObject)) == runtime_types[0]
