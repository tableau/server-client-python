from defusedxml.ElementTree import fromstring
from typing import TypeVar

# Server error code for "extract refresh already queued" — treated as a
# non-fatal warning rather than an exception in refresh() methods.
DUPLICATE_EXTRACT_JOB_CODE = "409093"


def split_pascal_case(s: str) -> str:
    return "".join([f" {c}" if c.isupper() else c for c in s]).strip()


class TableauError(Exception):
    pass


T = TypeVar("T")


class XMLError(TableauError):
    def __init__(self, code: str, summary: str, detail: str, url: str | None = None) -> None:
        self.code = code
        self.summary = summary
        self.detail = detail
        self.url = url
        super().__init__(str(self))

    def __str__(self):
        return f"\n\n\t{self.code}: {self.summary}\n\t\t{self.detail}"

    @classmethod
    def from_response(cls, resp, ns, url):
        # Check elements exist before .text
        parsed_response = fromstring(resp)
        try:
            error_element = parsed_response.find("t:error", namespaces=ns)
            summary_element = parsed_response.find(".//t:summary", namespaces=ns)
            detail_element = parsed_response.find(".//t:detail", namespaces=ns)

            # Guard against responses that don't contain a t:error element
            if error_element is None:
                raw = resp.decode("utf-8", errors="replace") if isinstance(resp, bytes) else str(resp)
                error_response = cls("", raw, raw, url)
            else:
                error_response = cls(
                    error_element.get("code", ""),
                    summary_element.text if summary_element is not None else "",
                    detail_element.text if detail_element is not None else "",
                    url,
                )
        except Exception:
            raise NonXMLResponseError(resp)
        return error_response


class ServerResponseError(XMLError):
    pass


class InternalServerError(TableauError):
    def __init__(self, server_response, request_url: str | None = None):
        self.code = server_response.status_code
        self.content = server_response.content
        self.url = request_url or "server"

    def __str__(self):
        return f"\n\nInternal error {self.code} at {self.url}\n{self.content}"


class MissingRequiredFieldError(TableauError):
    pass


class DefaultViewAssignmentError(TableauError):
    """
    Raised by CustomViews.set_as_default_for_users(strict=True) when the server could not set the
    custom view as the default for one or more users. The server applies each user
    independently, so users not listed in `failures` have already been updated.

    Attributes
    ----------
    failures : list[UserDefaultViewAssignment]
        The per-user results that were not successful.
    """

    def __init__(self, failures: list) -> None:
        self.failures = failures
        super().__init__(str(self))

    def __str__(self):
        lines = []
        for f in self.failures:
            details = " ".join(part for part in (f.error_code, f.summary) if part) or "no error details"
            lines.append(f"\t{f.user_id or 'unknown user'}: {details}")
        return "\n\nCould not set the custom view as default for {} user(s):\n{}".format(len(lines), "\n".join(lines))


class NotSignedInError(TableauError):
    pass


class FailedSignInError(XMLError, NotSignedInError):
    def __str__(self):
        return f"{split_pascal_case(self.__class__.__name__)}: {super().__str__()}"


class ItemTypeNotAllowed(TableauError):
    pass


class NonXMLResponseError(TableauError):
    pass


class InvalidGraphQLQuery(TableauError):
    pass


class GraphQLError(TableauError):
    def __init__(self, error_payload):
        self.error = error_payload

    def __str__(self):
        from pprint import pformat

        return pformat(self.error)


class JobFailedException(TableauError):
    def __init__(self, job):
        self.notes = job.notes
        self.job = job

    def __str__(self):
        return f"Job {self.job.id} failed with notes {self.notes}"


class JobCancelledException(JobFailedException):
    pass


class FlowRunFailedException(TableauError):
    def __init__(self, flow_run):
        self.background_job_id = flow_run.background_job_id
        self.flow_run = flow_run

    def __str__(self):
        return f"FlowRun {self.flow_run.id} failed with job id {self.background_job_id}"


class FlowRunCancelledException(FlowRunFailedException):
    pass


class UnsupportedAttributeError(TableauError):
    pass


class RedirectError(TableauError):
    # Raised when a manual redirect can't be followed safely or at all.
    # Cases: missing Location header, HTTPS -> HTTP downgrade, redirect loop
    # exceeding session.max_redirects. See Endpoint._follow_redirect_if_any.
    pass
