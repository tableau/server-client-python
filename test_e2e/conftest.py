import os
import warnings
import pytest
import tableauserverclient as TSC


def pytest_configure(config):
    config.addinivalue_line("markers", "e2e: mark test as end-to-end (requires a real Tableau server)")
    config.addinivalue_line("markers", "e2e_admin: mark test as end-to-end requiring SiteAdmin credentials")
    _force_sequential(config)


def _force_sequential(config):
    """Run e2e tests in a single process.

    The project-level pytest addopts includes ``-n auto`` (pytest-xdist),
    which parallelises test execution. Our e2e tests share module-scoped
    server fixtures, use fixed content names and mutate the same live site, so
    parallel workers cause races (409 conflicts, one worker's teardown deleting
    content another worker uses).

    xdist reads ``dist`` when it configures, after this conftest's own
    pytest_configure runs, so switching it off here keeps ``pytest test_e2e``
    serial without extra flags.
    """
    if getattr(config.option, "numprocesses", None) not in (None, 0):
        config.option.numprocesses = 0
    if getattr(config.option, "dist", None) not in (None, "no"):
        config.option.dist = "no"


def _http_options() -> dict:
    verify = os.environ.get("TABLEAU_VERIFY_SSL", "true").lower() != "false"
    if not verify:
        warnings.warn(
            "TABLEAU_VERIFY_SSL=false — TLS certificate verification is disabled for e2e tests.",
            stacklevel=2,
        )
    return {"verify": verify}


@pytest.fixture(scope="session")
def server():
    """
    Authenticated TSC server session for e2e tests.

    Required environment variables:
        TABLEAU_SERVER   — server URL, e.g. https://10ax.online.tableau.com
        TABLEAU_SITE     — site content URL
        TABLEAU_TOKEN    — personal access token value
        TABLEAU_TOKEN_NAME — personal access token name
    """
    url = os.environ.get("TABLEAU_SERVER")
    site = os.environ.get("TABLEAU_SITE", "")
    token = os.environ.get("TABLEAU_TOKEN")
    token_name = os.environ.get("TABLEAU_TOKEN_NAME")

    if not all([url, token, token_name]):
        pytest.skip("E2E tests require TABLEAU_SERVER, TABLEAU_TOKEN, and TABLEAU_TOKEN_NAME env vars")

    server = TSC.Server(url, use_server_version=True, http_options=_http_options())
    auth = TSC.PersonalAccessTokenAuth(token_name, token, site)
    with server.auth.sign_in(auth):
        yield server


@pytest.fixture(scope="session")
def server_admin():
    """Authenticated TSC session using SiteAdmin credentials."""
    url = os.environ.get("TABLEAU_SERVER")
    site = os.environ.get("TABLEAU_SITE", "")
    token = os.environ.get("TABLEAU_SITEADMIN_TOKEN")
    token_name = os.environ.get("TABLEAU_SITEADMIN_TOKEN_NAME")

    if not all([url, token, token_name]):
        pytest.skip(
            "Admin e2e tests require TABLEAU_SERVER, TABLEAU_SITEADMIN_TOKEN, and TABLEAU_SITEADMIN_TOKEN_NAME env vars"
        )

    server = TSC.Server(url, use_server_version=True, http_options=_http_options())
    auth = TSC.PersonalAccessTokenAuth(token_name, token, site)
    with server.auth.sign_in(auth):
        yield server


def _resolve_project(srv):
    """Return the project e2e tests publish into, using the given signed-in server.

    Uses TABLEAU_PROJECT env var if set (default: "Default"). Falls back to
    "Personal Work" then the first available project.
    """
    project_name = os.environ.get("TABLEAU_PROJECT", "Default")
    opts = TSC.RequestOptions()
    opts.filter.add(TSC.Filter(TSC.RequestOptions.Field.Name, TSC.RequestOptions.Operator.Equals, project_name))
    projects, _ = srv.projects.get(opts)
    if projects:
        return projects[0]

    for fallback in ("Personal Work",):
        opts2 = TSC.RequestOptions()
        opts2.filter.add(TSC.Filter(TSC.RequestOptions.Field.Name, TSC.RequestOptions.Operator.Equals, fallback))
        fallback_projects, _ = srv.projects.get(opts2)
        if fallback_projects:
            return fallback_projects[0]

    all_projects, _ = srv.projects.get()
    if all_projects:
        return all_projects[0]

    pytest.skip(f"Project {project_name!r} not found — set TABLEAU_PROJECT env var")


@pytest.fixture(scope="session")
def default_project(server):
    """Return a project to publish into, shared across all test modules."""
    return _resolve_project(server)


@pytest.fixture(scope="session")
def project_id(default_project):
    """Convenience fixture returning just the project ID string."""
    return default_project.id


@pytest.fixture(scope="session")
def admin_project(server_admin):
    """Like default_project, but resolved with the SiteAdmin session so admin tests need no publisher token."""
    return _resolve_project(server_admin)


@pytest.fixture(scope="session")
def admin_project_id(admin_project):
    """Convenience fixture returning just the admin-resolved project ID string."""
    return admin_project.id
