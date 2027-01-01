import csv
import logging
from unittest.mock import *
import io

import pytest

import tableauserverclient as TSC


def test_invalid_auth_setting():
    user = TSC.UserItem("me", TSC.UserItem.Roles.Publisher)
    with pytest.raises(ValueError):
        user.auth_setting = "Hello"


def test_invalid_site_role():
    user = TSC.UserItem("me", TSC.UserItem.Roles.Publisher)
    with pytest.raises(ValueError):
        user.site_role = "Hello"


logger = logging.getLogger("UserModelTest")


role_inputs = [
    ["creator", "system", "yes", "SiteAdministrator"],
    ["None", "system", "no", "SiteAdministrator"],
    ["explorer", "SysTEm", "no", "SiteAdministrator"],
    ["creator", "site", "yes", "SiteAdministratorCreator"],
    ["explorer", "site", "yes", "SiteAdministratorExplorer"],
    ["creator", "SITE", "no", "SiteAdministratorCreator"],
    ["creator", "none", "yes", "Creator"],
    ["explorer", "none", "yes", "ExplorerCanPublish"],
    ["viewer", "None", "no", "Viewer"],
    ["explorer", "no", "yes", "ExplorerCanPublish"],
    ["EXPLORER", "noNO", "yes", "ExplorerCanPublish"],
    ["explorer", "no", "no", "Explorer"],
    ["unlicensed", "none", "no", "Unlicensed"],
    ["Chef", "none", "yes", "Unlicensed"],
    ["yes", "yes", "yes", "Unlicensed"],
]

valid_import_content = [
    "username, pword, fname, creator, site, yes, email",
    "username, pword, fname, explorer, none, no, email",
    "",
    "u",
    "p",
]

valid_username_content = ["jfitzgerald@tableau.com"]

usernames = [
    "valid",
    "valid@email.com",
    "domain/valid",
    "domain/valid@tmail.com",
    "va!@#$%^&*()lid",
    "in@v@lid",
    "in valid",
    "",
]


def test_validate_usernames() -> None:
    TSC.UserItem.validate_username_or_throw(usernames[0])
    TSC.UserItem.validate_username_or_throw(usernames[1])
    TSC.UserItem.validate_username_or_throw(usernames[2])
    TSC.UserItem.validate_username_or_throw(usernames[3])
    TSC.UserItem.validate_username_or_throw(usernames[4])
    with pytest.raises(AttributeError):
        TSC.UserItem.validate_username_or_throw(usernames[5])
    with pytest.raises(AttributeError):
        TSC.UserItem.validate_username_or_throw(usernames[6])


def test_evaluate_role() -> None:
    for line in role_inputs:
        actual = TSC.UserItem.CSVImport._evaluate_site_role(line[0], line[1], line[2])
        assert actual == line[3], line + [actual]


# The CSV format allows blank columns. A blank license is always Unlicensed. A blank admin
# value counts as none and a blank publisher value as no.
@pytest.mark.parametrize("blank", ["", None])
@pytest.mark.parametrize(
    "license_level, admin_level, publisher, expected",
    [
        ("viewer", None, None, "Viewer"),
        ("explorer", None, None, "Explorer"),
        ("creator", None, None, "Explorer"),
        ("creator", None, "yes", "Creator"),
        ("explorer", None, "yes", "ExplorerCanPublish"),
        ("explorer", "none", None, "Explorer"),
        ("creator", "site", None, "SiteAdministratorCreator"),
        ("creator", "system", None, "SiteAdministrator"),
        (None, "site", None, "Unlicensed"),
        (None, "site", "yes", "Unlicensed"),
        (None, "system", None, "Unlicensed"),
        (None, "system", "yes", "Unlicensed"),
        (None, "none", "yes", "Unlicensed"),
        (None, None, "yes", "Unlicensed"),
        (None, None, None, "Unlicensed"),
    ],
)
def test_evaluate_role_with_blank_columns(license_level, admin_level, publisher, expected, blank) -> None:
    columns = [blank if value is None else value for value in (license_level, admin_level, publisher)]
    assert TSC.UserItem.CSVImport._evaluate_site_role(*columns) == expected


# _decompose_site_role writes CSV rows that the server (and TSC's own
# _evaluate_site_role) parse back into a site role. This parametrized test
# pins the round-trip so a change in either direction can't drift silently.
# The two documented asymmetries are the ServerAdministrator/SiteAdministrator
# label pair and the legacy-role fold; both are captured explicitly below.
@pytest.mark.parametrize(
    "role, expected",
    [
        # Canonical current-model roles round-trip identity.
        ("SiteAdministratorCreator", "SiteAdministratorCreator"),
        ("SiteAdministratorExplorer", "SiteAdministratorExplorer"),
        ("Creator", "Creator"),
        ("ExplorerCanPublish", "ExplorerCanPublish"),
        ("Explorer", "Explorer"),
        ("Viewer", "Viewer"),
        ("Unlicensed", "Unlicensed"),
        # admin="System" always evaluates back to the legacy "SiteAdministrator"
        # label -- that's the only label _evaluate_site_role emits for System.
        ("ServerAdministrator", "SiteAdministrator"),
        # Legacy roles fold into their modern equivalents on the way through.
        # Documented in _decompose_site_role's docstring.
        ("SiteAdministrator", "SiteAdministratorExplorer"),
        ("ReadOnly", "Viewer"),
        ("Publisher", "ExplorerCanPublish"),
        ("Interactor", "Explorer"),
    ],
)
def test_decompose_then_evaluate_round_trips(role: str, expected: str) -> None:
    license_level, admin_level, publish = TSC.UserItem.CSVImport._decompose_site_role(role)
    actual = TSC.UserItem.CSVImport._evaluate_site_role(license_level, admin_level, publish)
    assert actual == expected, (role, license_level, admin_level, publish, actual)


def test_get_user_detail_empty_line() -> None:
    test_line = ""
    test_user = TSC.UserItem.CSVImport.create_user_from_line(test_line)
    assert test_user is None


def test_get_user_detail_standard() -> None:
    test_line = "username, pword, fname, license, admin, pub, email"
    test_user = TSC.UserItem.CSVImport.create_user_from_line(test_line)
    assert test_user is not None
    assert test_user.name == "username", test_user.name
    assert test_user.fullname == "fname", test_user.fullname
    assert test_user.site_role == "Unlicensed", test_user.site_role
    assert test_user.email == "email", test_user.email


def test_get_user_details_only_username() -> None:
    test_line = "username"
    test_user = TSC.UserItem.CSVImport.create_user_from_line(test_line)


def test_populate_user_details_only_some() -> None:
    values = "username, , , creator, admin"
    user = TSC.UserItem.CSVImport.create_user_from_line(values)
    assert user is not None
    assert user.name == "username"


@pytest.mark.parametrize(
    "line, expected",
    [
        ("username,,,viewer", "Viewer"),
        ("username,,,viewer,,,", "Viewer"),
        ("username,,,creator,,yes,email", "Creator"),
        ("username,pword,fname", "Unlicensed"),
        ("username,,,,site", "Unlicensed"),
        ("username,,,,system", "Unlicensed"),
    ],
)
def test_create_user_from_line_with_blank_role_columns(line: str, expected: str) -> None:
    user = TSC.UserItem.CSVImport.create_user_from_line(line)
    assert user is not None
    assert user.site_role == expected


def test_validate_user_detail_standard() -> None:
    test_line = "username, pword, fname, creator, site, 1, email"
    TSC.UserItem.CSVImport._validate_import_line_or_throw(test_line, logger)
    TSC.UserItem.CSVImport.create_user_from_line(test_line)


# for file handling
def _mock_file_content(content: list[str]) -> io.TextIOWrapper:
    # the empty string represents EOF
    # the tests run through the file twice, first to validate then to fetch
    mock = MagicMock(io.TextIOWrapper)
    content.append("")  # EOF
    mock.readline.side_effect = content
    mock.name = "file-mock"
    return mock


def test_validate_import_file() -> None:
    test_data = _mock_file_content(valid_import_content)
    valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(test_data, logger)
    assert valid == 2, f"Expected two lines to be parsed, got {valid}"
    assert invalid == [], f"Expected no failures, got {invalid}"


def test_validate_usernames_file() -> None:
    test_data = _mock_file_content(usernames)
    valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(test_data, logger)
    assert valid == 5, f"Exactly 5 of the lines were valid, counted {valid + len(invalid)}"


def _mask_present(records: list) -> bool:
    combined = "\n".join(record.getMessage() for record in records)
    return "PASS" in combined and "***" in combined


def test_password_not_logged_at_debug(caplog: pytest.LogCaptureFixture) -> None:
    """Regression test for #1829: passwords must not appear in DEBUG logs."""
    secret = "hunter2SUPERSECRET"
    line = f"jsmith,{secret},John Smith,creator,site,yes,jsmith@example.com"
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        TSC.UserItem.CSVImport._validate_import_line_or_throw(line, logger)
    combined = "\n".join(record.getMessage() for record in caplog.records)
    assert secret not in combined, f"Password leaked into logs: {combined!r}"
    # Positive assertion: something references the PASS column and something is
    # masked as ***, so a "fix" that only removed the log line would not pass.
    assert _mask_present(caplog.records), f"Expected masked PASS log line; got: {combined!r}"


def test_password_not_logged_when_line_invalid(caplog: pytest.LogCaptureFixture) -> None:
    """Regression test for #1829: passwords must not appear when a row fails to validate."""
    secret = "hunter2SUPERSECRET"
    line = f"jsmith,{secret},John Smith,not-a-real-license,site,yes,jsmith@example.com"
    test_data = _mock_file_content([line])
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(test_data, logger)
    assert valid == 0
    assert invalid == ["jsmith,***,***,not-a-real-license,site,yes,jsmith@example.com"]
    combined = "\n".join(record.getMessage() for record in caplog.records)
    assert secret not in combined, f"Password leaked into logs on invalid row: {combined!r}"


def test_quoted_comma_password_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    """A quoted comma in a password must not reach the logs; the invalid row is returned as written."""
    line = 'jsmith,"hunter2,SECRETTAIL",John Smith,not-a-real-license,site,yes,jsmith@example.com'
    test_data = _mock_file_content([line])
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(test_data, logger)
    assert valid == 0
    assert invalid == ["jsmith,***,***,not-a-real-license,site,yes,jsmith@example.com"]
    combined = "\n".join(record.getMessage() for record in caplog.records)
    assert "hunter2" not in combined
    assert "SECRETTAIL" not in combined
    assert _mask_present(caplog.records)


def test_quoted_newline_password_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    """A quoted password that contains a newline is one record; its second line must not be read as a username."""
    first = 'jsmith,"hunter2\n'
    second = 'SECRETTAIL",John Smith,not-a-real-license,site,yes,jsmith@example.com\n'
    good = "other,pw,Other Person,creator,system,yes,other@example.com\n"
    test_data = _mock_file_content([first, second, good])
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(test_data, logger)
    assert valid == 1
    assert len(invalid) == 1
    assert invalid[0].startswith("jsmith,***,***,")
    combined = "\n".join(record.getMessage() for record in caplog.records)
    assert "hunter2" not in combined
    assert "SECRETTAIL" not in combined
    assert "hunter2" not in invalid[0]
    assert "SECRETTAIL" not in invalid[0]


def test_unterminated_quote_at_end_of_file_is_one_record(caplog: pytest.LogCaptureFixture) -> None:
    lines = ['jsmith,"hunter2\n', "SECRETTAIL,John Smith,creator,system,yes,jsmith@example.com\n"]
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(_mock_file_content(lines), logger)
    # The unterminated quote swallows the rest of the file into one record, as an unmatched quote
    # always has (see test_unmatched_quote_row_still_parses); the second line is never read as a username.
    assert valid + len(invalid) == 1
    combined = "\n".join(record.getMessage() for record in caplog.records)
    assert "SECRETTAIL" not in combined
    assert "hunter2" not in combined


def test_unterminated_quote_masks_every_later_password_in_invalid_lines() -> None:
    lines = ['a,"x\n', "b,SECRET2,n,bad,s,y,e\n", "c,SECRET3,n,bad,s,y,e\n"]
    valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(_mock_file_content(lines), logger)
    assert valid == 0
    assert len(invalid) == 1
    assert invalid[0].startswith("a,***")
    assert "SECRET2" not in invalid[0]
    assert "SECRET3" not in invalid[0]


def test_record_over_the_csv_field_limit_is_reported_not_raised() -> None:
    original_limit = csv.field_size_limit()
    csv.field_size_limit(50)
    try:
        lines = ['a,"x\n'] + ["b,SECRET2,n,bad,s,y,e\n"] * 10
        # The reader itself raises on this input, so the handler in validate_file_for_import is what is tested.
        with pytest.raises(csv.Error):
            list(csv.reader(lines))
        valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(_mock_file_content(lines), logger)
    finally:
        csv.field_size_limit(original_limit)
    assert valid == 0
    assert len(invalid) == 1
    assert invalid[0].startswith("a,***")
    assert "SECRET2" not in invalid[0]


def test_include_passwords_returns_invalid_lines_verbatim() -> None:
    line = "jsmith,hunter2,John Smith,not-a-real-license,site,yes,jsmith@example.com\n"
    valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(
        _mock_file_content([line]), logger, include_passwords=True
    )
    assert valid == 0
    assert invalid == [line]


def test_mask_password_columns_helper() -> None:
    mask = TSC.UserItem.CSVImport._mask_password_columns
    assert mask("jsmith,hunter2,fname,creator\n") == "jsmith,***,***,creator\n"
    assert mask("jsmith,hunter2,fname,creator\r\n") == "jsmith,***,***,creator\r\n"
    assert mask("jsmith,hunter2,fname") == "jsmith,***,***"
    assert mask("jsmith,hunter2\r\n") == "jsmith,***\r\n"
    assert mask("jsmith,,fname") == "jsmith,***,***"
    assert mask("jsmith,") == "jsmith,***"
    assert mask('jsmith,"pass,word",fname,creator') == "jsmith,***,***,creator"
    # No password column: returned unchanged
    assert mask("jsmith") == "jsmith"
    assert mask("jsmith\n") == "jsmith\n"


def test_unmatched_quote_row_still_parses() -> None:
    """A row that is not well-formed CSV is split on commas instead of aborting the import."""
    user = TSC.UserItem.CSVImport.create_user_from_line('username,pa"ss,fname,creator,none,yes,email')
    assert user is not None
    assert user.fullname == "fname"
    user = TSC.UserItem.CSVImport.create_user_from_line('username,"unterminated,fname,creator,none,yes,email')
    assert user is not None
    assert user.fullname == "fname"


def test_shifted_password_fragment_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    """An unquoted comma shifts password fragments into later columns; they must not reach the logs."""
    line = "jsmith,hunter2,SECRETTAIL,TAILFRAGMENT,site,yes,jsmith@example.com"
    test_data = _mock_file_content([line])
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        valid, invalid = TSC.UserItem.CSVImport.validate_file_for_import(test_data, logger)
    assert valid == 0
    # Only two columns are masked, so a fragment past an unquoted second comma stays in the returned row.
    assert invalid == ["jsmith,***,***,TAILFRAGMENT,site,yes,jsmith@example.com"]
    combined = " ".join(record.getMessage() for record in caplog.records).lower()
    assert "tailfragment" not in combined
    assert "secrettail" not in combined
    assert "column license" in combined


def test_password_not_in_validate_attribute_value_error(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression test: _validate_import_line_or_throw must never call
    _validate_attribute_value for the PASS column. Today PASS has an empty
    allowlist so the validator returns early, but if a future PR adds
    password-format checks (length, complexity, banned chars) the raw password
    would leak through ValueError("Invalid value {item} for {column_type}").
    Guarantee the invariant at the caller so it doesn't depend on the allowlist
    staying empty."""
    secret = "hunter2SUPERSECRET"
    line = f"jsmith,{secret},John Smith,creator,site,yes,jsmith@example.com"

    # Spy that records every call and simulates a future PR that added a
    # non-empty allowlist to PASS (any value not in the allowlist raises).
    calls: list[tuple] = []
    original = TSC.UserItem.CSVImport._validate_attribute_value

    def spy(item: str, possible_values: list, column_type) -> None:
        calls.append((item, column_type))
        if column_type == TSC.UserItem.CSVImport.ColumnType.PASS:
            # Simulate a hypothetical password-format check.
            raise ValueError(f"Invalid value {item} for {column_type}")
        return original(item, possible_values, column_type)

    monkeypatch.setattr(TSC.UserItem.CSVImport, "_validate_attribute_value", spy)

    with caplog.at_level(logging.DEBUG, logger=logger.name):
        # If PASS were passed to the validator, the spy would raise with the
        # raw secret embedded in the ValueError. It must not raise.
        TSC.UserItem.CSVImport._validate_import_line_or_throw(line, logger)

    pass_calls = [c for c in calls if c[1] == TSC.UserItem.CSVImport.ColumnType.PASS]
    assert not pass_calls, f"_validate_attribute_value was called for PASS: {pass_calls!r}"

    combined = "\n".join(record.getMessage() for record in caplog.records)
    assert secret not in combined, f"Password leaked into logs: {combined!r}"


def test_validate_mixed_case_license() -> None:
    # Regression: issue #1809 - 'Viewer' (capital V) was rejected by case-sensitive check
    TSC.UserItem.CSVImport._validate_import_line_or_throw("username, pword, fname, Viewer, None, no, email", logger)
    TSC.UserItem.CSVImport._validate_import_line_or_throw("username, pword, fname, Creator, Site, yes, email", logger)
    TSC.UserItem.CSVImport._validate_import_line_or_throw("username, pword, fname, EXPLORER, NONE, YES, email", logger)


def test_validate_tableauid_with_mfa_auth() -> None:
    # TableauIDWithMFA is a valid auth value and must not be rejected
    TSC.UserItem.CSVImport._validate_import_line_or_throw(
        "username, pword, fname, creator, none, yes, email, TableauIDWithMFA", logger
    )


def test_create_user_preserves_username_case() -> None:
    # Username must not be lowercased - case matters for LDAP and email-format usernames
    user = TSC.UserItem.CSVImport.create_user_from_line("JSmith, pword, John Smith, creator, none, yes, j@example.com")
    assert user is not None
    assert user.name == "JSmith", f"Username was lowercased: {user.name}"


def test_create_user_with_auth_column() -> None:
    # AUTH column (position 7) must be parsed - was broken by MAX=7 off-by-one
    user = TSC.UserItem.CSVImport.create_user_from_line("username, pword, fname, creator, none, yes, email, SAML")
    assert user is not None
    assert user.auth_setting == "SAML", f"Expected SAML, got {user.auth_setting}"


def test_create_user_with_comma_in_password() -> None:
    user = TSC.UserItem.CSVImport.create_user_from_line('username,"pass,word",fname,creator,none,yes,email')
    assert user is not None
    assert user.fullname == "fname"


def test_too_many_columns_raises() -> None:
    with pytest.raises(ValueError):
        TSC.UserItem.CSVImport.create_user_from_line("u, p, n, creator, none, yes, email, SAML, extra")


def test_create_user_with_unknown_auth_passes_through_with_warning() -> None:
    # Unknown AUTH values pass through with a UserWarning rather than raising.
    # TSC's _AUTH_CANONICAL is a hardcoded list that lags server-side auth-type
    # additions; refusing would block CSV imports against newer servers as
    # soon as Tableau ships a new auth type. If the value really is a typo,
    # the server rejects the row when the request posts.
    unknown_auth = "password-fragment"
    with pytest.warns(UserWarning, match="Unknown AUTH column value") as warning:
        user = TSC.UserItem.CSVImport.create_user_from_line(
            f"username, pword, fname, creator, none, yes, email, {unknown_auth}"
        )
    assert unknown_auth not in str(warning[0].message)
    assert user is not None
    assert user.auth_setting == unknown_auth


def test_create_user_with_lowercase_auth_accepted() -> None:
    # AUTH values are canonicalized case-insensitively - 'saml' should produce 'SAML'.
    user = TSC.UserItem.CSVImport.create_user_from_line("username, pword, fname, creator, none, yes, email, saml")
    assert user is not None
    assert user.auth_setting == "SAML"


def test_validate_import_line_warns_on_unknown_auth() -> None:
    # _validate_import_line_or_throw matches create_user_from_line's warn-and-
    # pass behavior on unknown auth values: the same row shouldn't be accepted
    # by one path and rejected by the other.
    unknown_auth = "password-fragment"
    with pytest.warns(UserWarning, match="Unknown AUTH column value") as warning:
        TSC.UserItem.CSVImport._validate_import_line_or_throw(
            f"username, pword, fname, creator, none, yes, email, {unknown_auth}",
            logger,
        )
    assert unknown_auth not in str(warning[0].message)
