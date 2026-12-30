"""Guard that types.py public exports don't silently regress."""

import io
import typing

import tableauserverclient as TSC
from tableauserverclient import types as tsc_types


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
    # Endpoints accept file objects with isinstance(file, (io.BufferedReader, io.BytesIO)),
    # so the alias must not claim support for other binary streams.
    assert set(typing.get_args(tsc_types.FileObject)) == {io.BufferedReader, io.BytesIO}
