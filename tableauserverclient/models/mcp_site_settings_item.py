from collections.abc import ItemsView, Iterator, KeysView, ValuesView
from typing import Optional, TypeVar, overload

from defusedxml.ElementTree import fromstring

_T = TypeVar("_T")


class McpSiteSettingsItem:
    """MCP site settings represented as key-value pairs with dict-like access.

    Settings are string key-value pairs managed at the site level. Use dict-like
    syntax to get/set values. For update operations, use mark_for_removal() to
    indicate keys that should be deleted server-side.
    """

    def __init__(self, settings: Optional[dict[str, str]] = None) -> None:
        self._settings: dict[str, str] = dict(settings) if settings else {}
        self._keys_to_remove: set[str] = set()

    # --- Dict-like interface ---

    def __getitem__(self, key: str) -> str:
        return self._settings[key]

    def __setitem__(self, key: str, value: str) -> None:
        self._settings[key] = value
        # If previously marked for removal, un-mark it
        self._keys_to_remove.discard(key)

    def __delitem__(self, key: str) -> None:
        del self._settings[key]
        self._keys_to_remove.add(key)

    def __contains__(self, key: object) -> bool:
        return key in self._settings

    def __iter__(self) -> Iterator[str]:
        return iter(self._settings)

    def __len__(self) -> int:
        return len(self._settings)

    def __repr__(self) -> str:
        if self._keys_to_remove:
            return f"McpSiteSettingsItem({self._settings!r}, keys_to_remove={sorted(self._keys_to_remove)!r})"
        return f"McpSiteSettingsItem({self._settings!r})"

    def keys(self) -> KeysView[str]:
        return self._settings.keys()

    def values(self) -> ValuesView[str]:
        return self._settings.values()

    def items(self) -> ItemsView[str, str]:
        return self._settings.items()

    @overload
    def get(self, key: str) -> str | None: ...

    @overload
    def get(self, key: str, default: _T) -> str | _T: ...

    def get(self, key: str, default: _T | None = None) -> str | _T | None:
        return self._settings.get(key, default)

    # --- Update semantics ---

    def mark_for_removal(self, key: str) -> None:
        """Mark a key for removal during an update call.

        When passed to the update() endpoint method, keys marked for removal
        are sent without a value element, which tells the server to delete them.
        """
        self._keys_to_remove.add(key)
        self._settings.pop(key, None)

    @property
    def keys_to_remove(self) -> set[str]:
        """Keys that will be removed on the next update call."""
        return set(self._keys_to_remove)

    # --- Serialization ---

    @classmethod
    def from_response(cls, resp: bytes, ns: dict[str, str]) -> "McpSiteSettingsItem":
        """Parse tsResponse XML into McpSiteSettingsItem.

        Expected XML structure:
        <tsResponse>
          <mcpSiteSettings>
            <settings>
              <key>X</key>
              <value>Y</value>
            </settings>
          </mcpSiteSettings>
        </tsResponse>
        """
        parsed_response = fromstring(resp)
        mcp_site_settings = parsed_response.find(".//t:mcpSiteSettings", namespaces=ns)
        if mcp_site_settings is None:
            raise ValueError("Missing mcpSiteSettings element in response")

        settings: dict[str, str] = {}
        for settings_element in mcp_site_settings.findall("t:settings", namespaces=ns):
            key_element = settings_element.find("t:key", namespaces=ns)
            value_element = settings_element.find("t:value", namespaces=ns)
            if key_element is None or key_element.text is None or value_element is None:
                continue
            settings[key_element.text] = value_element.text or ""

        return cls(settings)
