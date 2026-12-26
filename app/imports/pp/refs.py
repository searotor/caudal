"""Bounded resolver of XStream references (SPEC 6.1; THREAT_MODEL SUB-D4).

Portfolio Performance writes the object graph with XStream. Two reference styles exist
(``ClientFactory.XmlSerialization.makeXStream``):

* ``XPATH_RELATIVE_REFERENCES`` (default): ``reference="../../../securities/security[2]"``. The
  path starts at the element that carries the attribute: the first ``..`` is its parent. A name
  without ``[n]`` is the first child with that name.
* ``ID_REFERENCES`` (root ``<client id="1">``): ``id="7"`` on the target and ``reference="7"``.

The resolver is a small interpreter of that path grammar over the already parsed tree: it never
evaluates XPath, never follows anything outside the document, detects cycles and limits both the
length of a path and the number of references followed in a row.
"""

from __future__ import annotations

import re
from typing import Any, Final

from app.imports.pp.format import MAX_REF_DEPTH, MAX_REF_SEGMENTS
from app.imports.types import UnsupportedFile

Element = Any  # xml.etree is banned by the project; elements come from defusedxml

E_PP_FORMAT: Final = "E_PP_FORMAT"
_SEGMENT: Final = re.compile(r"(\.\.|\.|[A-Za-z][A-Za-z0-9_.-]{0,63})(?:\[([1-9][0-9]{0,8})\])?")
_ID: Final = re.compile(r"[0-9]{1,12}")


def _bad(detail: str) -> UnsupportedFile:
    return UnsupportedFile(E_PP_FORMAT, detail)


class RefResolver:
    """``deref(el)`` follows ``reference`` attributes until it reaches a defining element."""

    def __init__(
        self, parents: dict[Element, Element], ids: dict[str, Element], *, id_mode: bool
    ) -> None:
        self._parents = parents
        self._ids = ids
        self._id_mode = id_mode
        self._named: dict[tuple[Element, str], list[Element]] = {}

    def _children(self, parent: Element, name: str) -> list[Element]:
        key = (parent, name)
        found = self._named.get(key)
        if found is None:
            found = [c for c in parent if c.tag == name]
            self._named[key] = found
        return found

    def _by_path(self, start: Element, path: str) -> Element:
        segments = path.split("/")
        if len(segments) > MAX_REF_SEGMENTS:
            raise _bad("ref_path")
        current = start
        for text in segments:
            match = _SEGMENT.fullmatch(text)
            if match is None:
                raise _bad("ref_path")
            name, index = match.group(1), match.group(2)
            if name == "..":
                if index is not None:
                    raise _bad("ref_path")
                parent = self._parents.get(current)
                if parent is None:
                    raise _bad("ref_unresolved")
                current = parent
            elif name == ".":
                if index is not None:
                    raise _bad("ref_path")
            else:
                children = self._children(current, name)
                position = 0 if index is None else int(index) - 1
                if position >= len(children):
                    raise _bad("ref_unresolved")
                current = children[position]
        return current

    def _lookup(self, element: Element, reference: str) -> Element:
        if self._id_mode:
            if _ID.fullmatch(reference) is None:
                raise _bad("ref_path")
            target = self._ids.get(reference)
            if target is None:
                raise _bad("ref_unresolved")
            return target
        return self._by_path(element, reference)

    def deref(self, element: Element) -> Element:
        """The element that defines ``element`` (itself when it has no ``reference``)."""
        seen = {element}
        for _ in range(MAX_REF_DEPTH + 1):
            reference = element.get("reference")
            if reference is None:
                return element
            target = self._lookup(element, reference)
            if target in seen:
                raise _bad("ref_cycle")
            seen.add(target)
            element = target
        raise _bad("ref_depth")
