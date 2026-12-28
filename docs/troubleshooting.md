---
title: Troubleshooting
layout: docs
---

This page covers some common troubleshooting tips for using the TSC library.

<div class="alert alert-warning">
<span class="glyphicon glyphicon-warning-sign" aria-hidden="true"></span> Warning: Do not post any debug logs or REST API request/response contents anywhere on GitHub. The contents may include sensitive data or authentication secrets. Instead you can post just edited snippets of relevant content after sanitizing (removing any sensitive values).
</div>

* TOC
{:toc}

## 400000 Bad Request

It's not uncommon to receive a response error similar to the following:

    400000: Bad Request
            Payload is either malformed or incomplete

This type of response can be caused by several different problems communicating with the backend REST API. Try these steps to resolve the issue:

1. Update to the latest release of the TSC library
2. Adjust your code to always [use the latest REST API version supported by the server](versions#use-the-rest-api-version-supported-by-the-server)

If the problem still persists, you can post an Issue with details to see if others can help. It might also be helpful to capture the REST API requests and responses as described next.

## TLS 1.3 and post-quantum (ML-KEM) requirements

Tableau services are moving to post-quantum TLS, which requires TLS 1.3 and the ML-KEM key exchange. Tableau Cloud only supports TLS 1.3 and later, and will soon require ML-KEM. Tableau Server customers are also strongly encouraged to implement TLS 1.3+ with ML-KEM. The TSC library does not implement TLS itself. It relies on the Python Requests and urllib3 libraries and Python's built-in `ssl` module, so whether a connection succeeds depends on the OpenSSL version your Python is linked against. To connect to a service that requires ML-KEM, your Python must be built against **OpenSSL 3.5 or later**. The TSC library does not set a TLS version, cipher or key exchange group, so no TSC code changes are needed.

Python builds linked to older versions of OpenSSL, or to LibreSSL, cannot negotiate ML-KEM. One common example is the Python that ships with macOS, which uses LibreSSL. When connecting to a service that requires ML-KEM, these builds may fail with one of these symptoms:

* `ssl.SSLError` or `requests.exceptions.SSLError` during sign in
* Messages that mention a handshake failure, such as `SSLV3_ALERT_HANDSHAKE_FAILURE`
* Messages that mention a protocol version alert, such as `TLSV1_ALERT_PROTOCOL_VERSION`

### Check your Python's TLS support

Run the following to see which SSL library your Python is using and whether it supports TLS 1.3:

```py
import ssl

print(ssl.OPENSSL_VERSION)   # for example: OpenSSL 3.5.1 1 Jul 2025
print(ssl.HAS_TLSv1_3)       # should be True
```

If `ssl.OPENSSL_VERSION` reports LibreSSL or an OpenSSL version earlier than 3.5, or `ssl.HAS_TLSv1_3` is `False`, your Python cannot connect to services that require ML-KEM.

### Fix: use a Python built against OpenSSL 3.5 or later

Install a Python build that links to OpenSSL 3.5 or later, then re-run the check above to confirm. For example, use a current python.org installer, a recent Homebrew or other package manager build, or a recent official Python container image. Create a new virtual environment with that Python and reinstall the TSC library into it.

### Avoid custom SSL settings that limit TLS

If your code passes a custom `ssl.SSLContext` (for example through `Server.add_http_options({'verify': ssl_context})`), do not use settings that cap the TLS version or override the key exchange groups, such as setting `maximum_version` to TLS 1.2 or calling `set_groups()` with a list that leaves out `X25519MLKEM768`. These prevent the connection from using TLS 1.3 with ML-KEM. Unless you have a specific reason, leave these settings at their defaults.

Note that older Python or OpenSSL versions cannot be worked around with TSC options. If your environment uses a corporate proxy or TLS-inspecting device, contact your network administrator if connections still fail on a supported Python, since the larger ML-KEM handshake may not be handled correctly by some devices.

## Logging REST API communication with Tableau Server

There may be cases where it's helpful to inspect the REST API calls the TSC library is making and the responses coming back from Tableau Server. Some examples might be:

* The TSC library is throwing an error or the results are not coming through as expected
* The TSC library or the REST backend may have a bug which needs to be tracked down

To enable logging, add the following to your Python script ahead of making any TSC calls:

```py
import logging
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
                    filename="tsc.log", level="DEBUG")
```

Now when your script executes, you'll see a set of debug messages in the `tsc.log` file. Each API call to the REST API will be included along with the XML responses. Depending on the problem being investigated, you can compare these requests/responses to the [REST API documentation](https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api.htm) to track down the issue.

## Capture REST API communication with local proxy

Another approach for inspecting REST API traffic is to use a local debugging proxy server like [Fiddler Everywhere](https://www.telerik.com/fiddler). Fiddler Everywhere is free for basic use and has versions for Mac, Windows and Linux.

These are the steps to send the API traffic through to a local proxy like Fiddler:

1. Install Fiddler Everywhere and create a free account if needed
2. Launch the Fiddler app and click the settings (gear) icon to enable Capture HTTPS traffic. (Do not click Trust root certificate.)
3. Before running your script, set the following environment variables (on Windows, use SET commands instead):
```shell
export HTTP_PROXY=http://127.0.0.1:8866
export HTTPS_PROXY=http://127.0.0.1:8866
export CURL_CA_BUNDLE=""
export PYTHONWARNINGS="ignore:Unverified HTTPS request"
```
4. Run your script
5. Check Fiddler Everywhere for the results

The sample screenshot below shows the results of running a simple sign in/out sequence. The Capture pane includes one row for each HTTP request. Select the request to see the details on the right side: Request and Response.

![Fiddler Everywhere Screenshot](../assets/fiddler.png)

Proxy server applications other than Fiddler can be used as well. Just adjust the HTTP_PROXY and HTTPS_PROXY environment variables to use the proper IP address and port number.
