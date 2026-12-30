import os

ALLOWED_FILE_EXTENSIONS = ["tds", "tdsx", "tde", "hyper", "parquet"]

BYTES_PER_MB = 1024 * 1024

DELAY_SLEEP_SECONDS = 0.1


class Config:
    """Runtime configuration for TSC, controllable via environment variables."""

    # The maximum size of a file that can be published in a single request is 64MB
    @property
    def FILESIZE_LIMIT_MB(self):
        """Maximum single-request publish size in MB (env: TSC_FILESIZE_LIMIT_MB, capped at 64)."""
        return min(int(os.getenv("TSC_FILESIZE_LIMIT_MB", 64)), 64)

    # For when a datasource is over 64MB, break it into 5MB(standard chunk size) chunks
    # Applies to *upload* / chunked publish. Downloads use DOWNLOAD_CHUNK_SIZE_MB.
    @property
    def CHUNK_SIZE_MB(self):
        """Chunk size in MB for multipart publish requests (env: TSC_CHUNK_SIZE_MB, default 50)."""
        return int(os.getenv("TSC_CHUNK_SIZE_MB", 5 * 10))  # 5MB felt too slow, upped it to 50

    # Chunk size for streaming *downloads* (view CSV / Excel, workbook /
    # datasource / flow downloads). Kept separate from the upload knob because
    # a large read chunk delays the first-byte yield on slow connections --
    # requests.iter_content buffers up to chunk_size before yielding, so on a
    # 1 Mbps link a 50 MB chunk means ~7 minutes before the first yield.
    # 1 MB is empirically a reasonable balance between per-chunk overhead and
    # progressive-yield latency; callers who want larger chunks can raise it
    # via TSC_DOWNLOAD_CHUNK_SIZE_MB.
    #
    # No upper bound is enforced, but very large values (thousands of MB) will
    # OOM on constrained hosts because each chunk is buffered in memory before
    # it is written or yielded. Keep this under ~100 MB unless the caller has
    # specifically measured a benefit at higher values.
    #
    # Bounds: the setting is a whole number of megabytes and 1 MB is the minimum.
    # A value below 1, or one that is not an integer (for example 0.5 or "abc"),
    # is read as 1 MB. A zero or negative chunk size would silently corrupt the
    # output because iter_content interprets it as "read all".
    _DOWNLOAD_CHUNK_SIZE_MB_DEFAULT = 1

    @property
    def DOWNLOAD_CHUNK_SIZE_MB(self) -> int:
        raw = os.getenv("TSC_DOWNLOAD_CHUNK_SIZE_MB", str(self._DOWNLOAD_CHUNK_SIZE_MB_DEFAULT))
        try:
            value = int(raw)
        except ValueError:
            # invalid env value; fall back to default
            value = self._DOWNLOAD_CHUNK_SIZE_MB_DEFAULT
        return max(1, value)

    # Default page size
    @property
    def PAGE_SIZE(self):
        """Default page size for paginated API requests (env: TSC_PAGE_SIZE, default 100)."""
        return int(os.getenv("TSC_PAGE_SIZE", 100))


config = Config()
